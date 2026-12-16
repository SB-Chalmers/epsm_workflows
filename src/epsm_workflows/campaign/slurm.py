# SPDX-License-Identifier: MIT
"""Slurm array submission with live array-size, quota and file-count gates."""
from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import duckdb

from .._quota import parse_c3se_quota, quota_capacity  # noqa: F401 - used below and by callers
from ..io import atomic_json, exclusive_lock, read_json
from .store import plan_info, prepare_production_tasks, status

STORAGE_ENTRY_LIMIT = 50000
FILE_HEADROOM = 5000
BYTE_HEADROOM = 500 * 1024**3


def walltime(seconds):
    minutes = (int(seconds) + 59) // 60
    return f"{minutes // 60:02d}:{minutes % 60:02d}:00"


def array_spec(indices):
    """Compact sorted task indices into Slurm ranges to avoid command-size limits."""
    if not indices:
        raise ValueError("An array submission requires at least one task index")
    values = sorted(set(indices))
    ranges, start, previous = [], values[0], values[0]
    for value in values[1:]:
        if value == previous + 1:
            previous = value
            continue
        ranges.append(str(start) if start == previous else f"{start}-{previous}")
        start = previous = value
    ranges.append(str(start) if start == previous else f"{start}-{previous}")
    return ",".join(ranges)


def max_array_tasks():
    if not shutil.which("scontrol"):
        return 5000
    result = subprocess.run(["scontrol", "show", "config"], capture_output=True, text=True, check=False)
    match = re.search(r"^MaxArraySize\s*=\s*(\d+)", result.stdout, re.MULTILINE)
    return max(1, int(match.group(1)) - 1) if match else 5000


def job_active(job_id):
    if not job_id or not shutil.which("squeue"):
        return False
    result = subprocess.run(["squeue", "-h", "-j", str(job_id)], capture_output=True, text=True, check=False)
    return bool(result.stdout.strip())


def finished_task(root, task_id):
    receipt = Path(root) / "receipts" / f"{task_id}.json"
    if not receipt.exists():
        return False
    data = read_json(receipt)
    return data["complete"] + data.get("excluded", 0) >= data["assigned"]


def worker_command(root, phase, energyplus, *, python=None, launcher=None):
    """The array element command; the index comes from Slurm at run time.

    With ``launcher`` (the package's ``vera.sh``), each array task starts through
    it, so the task unpacks the Python environment and EnergyPlus archives on
    its own node before it runs. ``python`` and ``energyplus`` are then the
    launcher's to choose.
    """
    if launcher:
        return shlex.join(["bash", str(launcher), str(root), "task", str(launcher), phase])
    return (
        "OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 "
        f"{python or sys.executable} -m epsm_workflows.campaign worker {root} --phase {phase} "
        f'--index "$SLURM_ARRAY_TASK_ID" --energyplus {energyplus}'
    )


def submission(
    root, study, phase, energyplus, *, account, concurrency=None, python=None, max_tasks=None, launcher=None
):
    """Build the sbatch command and receipt for every unfinished task of a phase.

    Pure apart from reading the plan: callers decide whether to execute it.
    """
    root = Path(root).resolve()
    execution = study.execution
    db = duckdb.connect(str(root / "plan.duckdb"), read_only=True)
    try:
        rows = db.execute(
            "SELECT task_index,task_id,walltime_seconds FROM tasks WHERE phase=? ORDER BY task_index", [phase]
        ).fetchall()
        expected_runs = db.execute("SELECT count(*) FROM runs").fetchone()[0]
    finally:
        db.close()
    missing = [row for row in rows if not finished_task(root, row[1])]
    if not missing:
        return None
    limit = max_tasks or max_array_tasks()
    if len(rows) > limit:
        raise ValueError(f"{len(rows)} tasks exceed the array capacity {limit}")
    # Shard, lock and receipt per task, plus WAL and an atomic receipt temporary.
    # All tasks of a submission share one log.
    projected_files = 5 * len(rows) + 50
    storage_base = Path(os.environ.get("EPSM_STORAGE_BASE", str(root))).resolve()
    root.relative_to(storage_base)
    existing_entries = sum(len(d) + len(f) for _, d, f in os.walk(storage_base))
    hourly_bytes = expected_runs * 5 * 8760 * 8
    projected_bytes = 2 * hourly_bytes + (root / "plan.duckdb").stat().st_size + 5 * 1024**3
    capacity = quota_capacity(root)
    files_ok = capacity["free_files"] < 0 or capacity["free_files"] >= projected_files + FILE_HEADROOM
    quota = {
        **capacity,
        "projected_files": projected_files,
        "conservative_projected_bytes": projected_bytes,
        "storage_entries": existing_entries,
        "storage_entry_limit": STORAGE_ENTRY_LIMIT,
        "max_array_tasks": limit,
    }
    if not (capacity["free_bytes"] >= projected_bytes + BYTE_HEADROOM and files_ok) or (
        existing_entries + projected_files + FILE_HEADROOM > STORAGE_ENTRY_LIMIT
    ):
        raise ValueError(f"Submission would violate the storage headroom: {quota}")
    cap = min(
        concurrency or (execution.pilot_concurrency if phase == "pilot" else execution.production_concurrency),
        64 if phase == "pilot" else 512,
    )
    command = [
        "sbatch",
        "--parsable",
        f"--account={account}",
        f"--job-name=epsm-{study.name}-{phase}",
        "--nodes=1",
        "--ntasks=1",
        "--cpus-per-task=1",
        "--mem-per-cpu=4G",
        "--hint=nomultithread",
        "--signal=B:USR1@120",
        f"--time={walltime(max(row[2] for row in missing))}",
        f"--array={array_spec([row[0] for row in missing])}%{cap}",
        "--export=ALL",
        f"--chdir={root}",
        f"--output={root}/logs/{phase}-%A.log",
        "--open-mode=append",
    ]
    if execution.notification_email:
        command[8:8] = [f"--mail-user={execution.notification_email}", "--mail-type=END,FAIL"]
    if execution.excluded_nodes:
        command.insert(command.index("--export=ALL"), f"--exclude={','.join(execution.excluded_nodes)}")
    command += ["--wrap", worker_command(root, phase, energyplus, python=python, launcher=launcher)]
    receipt = {
        "phase": phase,
        "submitted": len(missing),
        "concurrency": cap,
        "walltime_seconds": max(row[2] for row in missing),
        "task_indices": [row[0] for row in missing],
        "excluded_nodes": list(execution.excluded_nodes),
        "quota": quota,
    }
    return command, receipt


def submit(
    root, study, phase, energyplus, *, account, concurrency=None, python=None, launcher=None, run=subprocess.run
):
    """Submit the unfinished tasks of ``phase``; production is sized from the pilot first."""
    root = Path(root).resolve()
    with exclusive_lock(root / "locks" / f"submit-{phase}.lock"):
        if (root / "PAUSE").exists():
            raise ValueError("Campaign is paused")
        if phase == "production":
            prepare_production_tasks(root, study, max_tasks=max_array_tasks())
        record_path = root / "submissions" / f"{phase}.json"
        if record_path.exists() and job_active(read_json(record_path).get("job_id")):
            raise ValueError(f"An active {phase} submission already exists")
        built = submission(
            root, study, phase, energyplus, account=account, concurrency=concurrency, python=python, launcher=launcher
        )
        if built is None:
            return {"phase": phase, "submitted": 0, "message": "already complete"}
        command, receipt = built
        (root / "logs").mkdir(exist_ok=True)
        result = run(command, capture_output=True, text=True, check=True)
        receipt["job_id"] = result.stdout.strip().split(";")[0]
        atomic_json(record_path, receipt)
        return receipt


def pause(root):
    root = Path(root)
    atomic_json(root / "PAUSE", {"reason": "operator request"})
    held = []
    submissions = root / "submissions"
    for record in submissions.glob("*.json") if submissions.exists() else ():
        job = read_json(record).get("job_id")
        if job and job_active(job):
            subprocess.run(["scontrol", "hold", str(job)], check=False)
            held.append(job)
    return {"paused": True, "held_jobs": held, "status": status(root)}


def resume(root):
    """Clear a pause and cancel its held submissions so the next submit covers the rest.

    Failed tasks never wrote a complete receipt, so ``submit`` (or the ``production``
    stage of ``vera.sh``) resubmits exactly the unfinished ones; excluded cases are
    skipped by the worker.
    """
    root = Path(root)
    (root / "PAUSE").unlink(missing_ok=True)
    cancelled = []
    submissions = root / "submissions"
    for record in submissions.glob("*.json") if submissions.exists() else ():
        job = read_json(record).get("job_id")
        if job and job_active(job):
            subprocess.run(["scancel", str(job)], check=False)
            cancelled.append(job)
    return {"resumed": True, "cancelled_jobs": cancelled, "status": status(root)}


def plan_summary(root):
    return {**plan_info(root), **status(root)}
