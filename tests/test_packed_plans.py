# SPDX-License-Identifier: MIT
"""A packed plan keeps a few archives and one record file per worker run."""

import json
import os
import shlex
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

from epsm_workflows import PreparedEvaluation, VeraExecutor, _packed, execution, prepare
from epsm_workflows.execution import Plan, read_attempts, read_results, run_case, run_local

HANDLER = "test_packed_plans:evaluate"


def evaluate(payload):
    """Write a run folder and a saved bundle the way the EPSM handlers do."""
    context = payload["_execution"]
    root = Path(context["directory"])
    folder = root / "artifacts" / context["case_id"] / context["attempt_id"]
    (folder / "run").mkdir(parents=True)
    for name in ("eplusout.err", "eplusout.sql", "model.epJSON"):
        (folder / "run" / name).write_text(f"{name} of case {payload['x']}")
    if payload.get("fail"):
        raise ValueError("the engine stopped")
    (folder / "bundle").mkdir()
    (folder / "bundle" / "manifest.json").write_text(json.dumps({"x": payload["x"]}))
    weather = Path(payload["weather"]).read_text() if "weather" in payload else None
    return {
        "format": "epsm-evaluation-reference/1",
        "path": (folder / "bundle").relative_to(root).as_posix(),
        "weather": weather,
        "x": payload["x"],
    }


def files(root):
    """Every file under ``root`` except the two lock files a plan may hold."""
    found = (p.relative_to(root).as_posix() for p in Path(root).rglob("*") if p.is_file())
    return sorted(set(found) - {".prepare.lock", "claims.lock", ".retrieve.lock"})


def cases(tmp_path, count=6, *, fail=()):
    weather = tmp_path / "site.epw"
    weather.write_text("weather content")
    return [
        PreparedEvaluation(
            {"x": i, "fail": i in fail, "weather": {"$asset": "weather"}},
            files={"weather": weather},
        )
        for i in range(count)
    ]


def test_packed_plan_has_the_same_identity_and_results_with_far_fewer_files(tmp_path):
    separate, packed = tmp_path / "files", tmp_path / "packed"
    first = prepare(separate, cases(tmp_path), handler=HANDLER)
    second = prepare(packed, cases(tmp_path), handler=HANDLER, layout="packed")
    assert first == second
    assert files(packed) == ["assets.zip", "cases.zip", "manifest.json"]
    assert execution.inspect_plan(packed) == execution.inspect_plan(separate)

    assert run_local(separate)["succeeded"] == 6
    # Two worker runs of three cases each, as two Slurm array tasks would be.
    run_local(packed, indices=range(0, 3))
    assert run_local(packed, indices=range(3, 6), workers=2) == execution.status(separate)

    def content(rows):
        # The attempt identity is new on every run, and it is part of the bundle path.
        return [
            (row["case_id"], row["index"], row["result"]["x"], row["result"]["weather"])
            for row in rows
        ]

    assert content(read_results(packed)) == content(read_results(separate))
    assert len(read_attempts(packed)) == 6
    # Files grow with worker runs, not cases: a record file and an archive each.
    written = set(files(packed)) - {"assets.zip", "cases.zip", "manifest.json"}
    assert len(written) == 4
    assert {Path(name).parent.name for name in written} == {"records", "artifacts"}
    assert len(files(separate)) == 2 + 6 * 8


def test_packed_worker_keeps_only_bundles_and_failed_attempts(tmp_path):
    plan = tmp_path / "plan"
    prepare(plan, cases(tmp_path, 2, fail={1}), handler=HANDLER, layout="packed")
    assert run_local(plan) == {
        "plan_id": execution.status(plan)["plan_id"],
        "total": 2, "succeeded": 1, "failed": 1, "unfinished": 0,
    }
    good, bad = read_results(plan, require_success=False)
    assert good["result"]["weather"] == "weather content"
    (archive,) = (plan / "artifacts").glob("*.tar")
    with tarfile.open(archive) as stored:
        names = stored.getnames()
    assert f"{good['result']['path']}/manifest.json" in names
    assert not any("eplusout" in name for name in names)
    kept = bad["error"]["artifacts"]
    assert kept["archive"] == archive.relative_to(plan).as_posix() and kept["path"] in names
    # The run folders were on scratch and are gone; nothing was unpacked in the plan.
    assert not list(_packed.scratch(plan).glob("artifacts/*/*"))
    assert not (plan / good["result"]["path"]).exists()

    assert Plan(plan).unpack() == 2
    assert json.loads((plan / good["result"]["path"] / "manifest.json").read_text()) == {"x": 0}
    with tarfile.open(plan / kept["path"]) as failure:
        assert "run/eplusout.err" in failure.getnames()
    assert Plan(plan).unpack() == 0


def test_running_worker_keeps_its_cases_and_a_stopped_one_frees_them(tmp_path):
    plan = tmp_path / "plan"
    manifest = prepare(plan, cases(tmp_path, 4), handler=HANDLER, layout="packed")
    other = _packed.claim(plan, manifest["id"], lambda: [0, 1])
    assert execution.pending(plan) == [2, 3]
    with pytest.raises(RuntimeError, match="Already running"):
        run_case(plan, 0)
    # A batch that overlaps the running worker runs only the free cases.
    assert run_local(plan, indices=[1, 2])["succeeded"] == 1
    other.append(
        {
            "id": "0" * 32, "plan_id": manifest["id"], "index": 0, "status": "running",
            "case_id": manifest["case_ids"][0],
            "runtime_sha256": execution.digest(manifest["runtime"]),
            "started_at": "2026-01-01T00:00:00+00:00",
        }
    )
    other.close()
    # The stopped worker's unfinished attempt stays visible and its cases are free again.
    assert [row["status"] for row in read_attempts(plan)][0] == "running"
    assert execution.pending(plan) == [0, 1, 3]
    assert run_case(plan, 0)["status"] == "succeeded"
    assert run_local(plan)["succeeded"] == 4
    assert len(read_attempts(plan)) == 5
    assert run_local(plan, indices=[])["succeeded"] == 4


def test_packed_plan_retries_cancels_and_rejects_changed_inputs(tmp_path, monkeypatch):
    plan = tmp_path / "plan"
    prepare(plan, cases(tmp_path, 3, fail={2}), handler=HANDLER, layout="packed")
    execution.cancel(plan)
    assert run_local(plan)["unfinished"] == 3
    execution.resume(plan)
    assert run_local(plan)["failed"] == 1
    failed = read_results(plan, require_success=False)[2]
    assert run_local(plan)["failed"] == 1
    assert read_results(plan, require_success=False)[2] == failed
    monkeypatch.setattr(execution, "_handler", lambda _: lambda payload: {"x": payload["x"]})
    assert run_local(plan, retry_failed=True)["succeeded"] == 3
    assert [row["status"] for row in read_attempts(plan) if row["index"] == 2] == [
        "failed", "succeeded",
    ]
    # A record that was changed after it was written is refused.
    record = sorted((plan / "records").glob("*.jsonl"))[0]
    record.write_text(record.read_text().replace('"x":0', '"x":9'))
    with pytest.raises(ValueError, match="changed or is incomplete"):
        execution.status(plan)


def test_packed_assets_are_checked_before_any_case_runs(tmp_path):
    plan = tmp_path / "plan"
    prepare(plan, cases(tmp_path, 1), handler=HANDLER, layout="packed")
    other = tmp_path / "other"
    weather = tmp_path / "site.epw"
    weather.write_text("changed")
    prepare(other, [PreparedEvaluation({"x": 0}, files={"weather": weather})],
            handler=HANDLER, layout="packed")
    name = next(iter(execution.inspect_plan(plan)["cases"][0]["assets"].values()))["path"]
    from zipfile import ZipFile

    with ZipFile(plan / "assets.zip", "w") as archive:
        archive.writestr(name.removeprefix("assets/"), "changed")
    with pytest.raises(ValueError, match="Prepared asset changed"):
        run_local(plan)
    assert not (plan / "records").exists()


def test_command_line_runs_one_case_or_a_range_of_a_packed_plan(tmp_path):
    plan = tmp_path / "plan"
    prepare(plan, cases(tmp_path, 4), handler=HANDLER, layout="packed")
    environment = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}
    base = [sys.executable, "-m", "epsm_workflows.execution"]
    subprocess.run(base + ["run", str(plan), "--index", "1"], check=True, env=environment,
                   capture_output=True)
    done = subprocess.run(base + ["run", str(plan), "--start", "0", "--stop", "4"], check=True,
                          env=environment, capture_output=True, text=True)
    assert json.loads(done.stdout)["succeeded"] == 4
    assert len(list((plan / "records").glob("*.jsonl"))) == 2
    unpacked = subprocess.run(base + ["unpack", str(plan)], check=True, env=environment,
                              capture_output=True, text=True)
    assert json.loads(unpacked.stdout) == {"unpacked_files": 4}


def remote_transport(remote, manifest):
    """Run the remote side's commands and transfers on this machine."""
    calls = []

    def command(args, **kwargs):
        calls.append(args)
        output = ""
        if args[0] == "rsync":
            source, target = args[-2], args[-1]
            if ":" in target:
                target = Path(target.split(":", 1)[1])
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
            else:
                shutil.copytree(source.split(":", 1)[1], target, dirs_exist_ok=True)
        else:
            parts = shlex.split(args[-1])
            if "sbatch" in parts:
                output = "777;test-cluster\n"
            elif "epsm_workflows.execution" in parts:
                output = subprocess.run(
                    parts, check=True, text=True, capture_output=True,
                    env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)},
                ).stdout
            else:
                Path(remote, "logs").mkdir(parents=True, exist_ok=True)
        return subprocess.CompletedProcess(args, 0, stdout=output, stderr="")

    return command, calls


@pytest.mark.parametrize("layout", ["files", "packed"])
def test_vera_keeps_the_remote_plan_packed_and_retrieves_into_the_local_layout(tmp_path, layout):
    local, remote = tmp_path / "local", tmp_path / "remote"
    manifest = prepare(local, cases(tmp_path, 5, fail={4}), handler=HANDLER, layout=layout)
    command, calls = remote_transport(remote, manifest)
    vera = VeraExecutor("test-host", str(remote), python=sys.executable, command=command)
    vera.stage(local)
    assert files(remote) == ["assets.zip", "cases.zip", "manifest.json"]
    receipt = vera.submit(local, account="research", cases_per_task=2)
    assert receipt["task_indices"] == [0, 1, 2]
    sbatch = next(shlex.split(args[-1]) for args in calls if "sbatch" in args[-1])
    assert f"--output={remote}/logs/%A.out" in sbatch and "--open-mode=append" in sbatch
    for task in receipt["task_indices"]:
        subprocess.run(
            ["sh", "-c", sbatch[-1]], check=False, capture_output=True,
            env={**os.environ, "SLURM_ARRAY_TASK_ID": str(task),
                 "PYTHONPATH": os.pathsep.join(sys.path)},
        )
    # Three tasks left three record files and three archives for five cases.
    assert len(files(remote)) == 3 + 3 + 3
    assert vera.retrieve(local)["succeeded"] == 4
    rows = read_results(local, require_success=False)
    assert [row["status"] for row in rows] == ["succeeded"] * 4 + ["failed"]
    assert rows == read_results(remote, require_success=False)
    assert len(read_attempts(local)) == 5
    if layout == "files":
        assert len(list((local / "results").glob("*.json"))) == 5
        assert len(list((local / "attempts").glob("*/*.json"))) == 5
    else:
        Plan(local).unpack()
    for row in rows[:4]:
        assert (local / row["result"]["path"] / "manifest.json").is_file()
    assert (local / rows[4]["error"]["artifacts"]["path"]).is_file()
    # Retrieving again changes nothing.
    before = files(local)
    assert vera.retrieve(local)["succeeded"] == 4
    assert files(local) == before


def test_submit_refuses_when_the_file_quota_would_be_exceeded(tmp_path, monkeypatch):
    local, remote = tmp_path / "local", tmp_path / "remote"
    manifest = prepare(local, cases(tmp_path, 4), handler=HANDLER)
    command, calls = remote_transport(remote, manifest)
    vera = VeraExecutor("test-host", str(remote), python=sys.executable, command=command)
    vera.stage(local)
    capacity = execution.file_capacity(remote, tasks=4)
    assert capacity["layout"] == "packed" and capacity["projected_files"] == 9

    def short(args, **kwargs):
        if "capacity" in args[-1]:
            value = {**capacity, "free_files": 500, "source": "C3SE_quota", "enough": False}
            return subprocess.CompletedProcess(args, 0, stdout=json.dumps(value), stderr="")
        return command(args, **kwargs)

    vera.command = short
    with pytest.raises(ValueError, match="only 500 are free"):
        vera.submit(local, account="research")
    assert not any("sbatch" in args[-1] for args in calls)

    from epsm_workflows import _quota

    monkeypatch.setattr(
        _quota, "quota_capacity",
        lambda root: {"quota_path": str(root), "free_bytes": 1, "free_files": 1000,
                      "source": "C3SE_quota"},
    )
    assert execution.file_capacity(remote, tasks=4)["enough"] is False
    assert execution.file_capacity(local, tasks=4)["projected_files"] == 4 * execution.FILES_PER_CASE
