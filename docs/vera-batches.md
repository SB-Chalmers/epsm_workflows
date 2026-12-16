# Bounded execution

Prepared plans keep their existing schema, case identities and attempt records.
Use the same plan for local and remote execution. Keep installed package code and
engine files fixed while any batch is running.

## Run part of a prepared plan

The public executor accepts an optional selection of zero-based case indices:

```python
from epsm_workflows.execution import run_local

outcome = run_local("outputs/study", indices=range(0, 32))
```

This example needs an already prepared plan with at least 32 cases, its captured
worker environment and any engine prerequisites. It executes the selected cases;
it does not change the scientific specification. Omitting `indices` resumes all
pending cases as before. Lists and generators are also accepted. Indices must be
unique integers inside the plan. An empty selection runs no cases.

The complete plan, assets and runtime are verified once per invocation. A change
to an unselected input still blocks dispatch. Each selected case and its assets
are checked again immediately before execution. Completed successful cases are
reused. Failed cases are retained unless `retry_failed=True` is explicitly set.
Case locks also protect overlapping batches from duplicate execution.

The return value retains the existing status format and describes the **whole
plan**, including cases outside the selected batch. A single worker dispatches
selected cases in the supplied order; multiple workers may finish in a different
order. Graceful cancellation stops new case attempts and preserves completed
outcomes. Call the existing `resume` operation before dispatching again.

The command-line equivalent uses an inclusive start and exclusive stop:

```sh
epsm-evaluations run outputs/study --start 0 --stop 32
```

Supply both boundaries, inside the plan. They cannot be combined with `--index`.
The command prints whole-plan status using the existing exit-code rules, including
failure counts from cases outside the selected batch. No new archive or prepared
format is introduced.

## Submit bounded Vera tasks

Use an already staged plan and the same pinned remote Python environment:

```python
from epsm_workflows import VeraExecutor

vera = VeraExecutor("vera1.c3se.chalmers.se", "/absolute/scratch/study")
receipt = vera.submit(
    "outputs/study", account="your-project", cases_per_task=64,
    max_concurrent=20, array_size_limit=1000,
)
```

The resource account and array limit above are examples; supply the values for
your project and cluster. This call submits a real job. It still uses one Slurm
array and does not create a separate scheduler. An array task runs its contiguous
range sequentially using the bounded local executor. Only task groups containing
pending cases are submitted. Existing successes and retained failures inside a
group are skipped using the ordinary retry rules. The final group stops at the
last prepared case. `max_concurrent` limits active **tasks**, not individual case
indices. Time and memory requests apply to an entire task, so choose enough time
for its sequential cases. Increasing `cpus` does not turn the batch into parallel
case execution.

For 60,000 prepared cases, batches of 64 require 938 task indices. Each batch
still verifies the complete plan at startup; it then checks individual cases and
assets before their execution. This reduces repeated verification rather than
weakening integrity checks. It does not establish 60,000-case engine performance.

`array_size_limit` means the largest permitted task index plus one. For a limit
of 1000, indices must be in `0..999`, including when only a few high indices are
pending. An oversized request fails before `sbatch`; increase `cases_per_task`
or supply the correct limit. The library does not discover cluster policy or
automatically submit multiple jobs. Existing array and job quotas still apply.

The default `cases_per_task=1` retains the existing command and receipt fields.
Opting into larger batches adds `cases_per_task`, `task_count` and `task_indices`
to the receipt. `submitted` and `indices` continue to describe pending **cases**,
while `job_id` continues to identify one Slurm job. Receipts are retained under
`submissions/` as before. Scientific inputs, plan identities and attempt formats
do not change.

## Files on the cluster

Cephyr at C3SE limits the **number** of files a group may keep, and that limit
is reached long before the space limit. A plan with one file per case does not
fit: one EnergyPlus case leaves about 120 files and folders (its case, lock,
attempt and result records, the EnergyPlus run folder and the saved bundle with
one array file per hourly series).

`VeraExecutor` therefore keeps the remote plan in the **packed** layout:

| On the cluster | Files |
| --- | --- |
| `manifest.json`, `cases.zip`, `assets.zip`, `claims.lock` | 4, whatever the number of cases or weather files |
| `records/<first>-<last>-<id>.jsonl` | 1 per array task that ran a case |
| `artifacts/<first>-<last>-<id>.tar` | at most 1 per array task |
| `logs/<job id>.out` | 1 per submission |

So 60,000 cases in batches of 64 leave about 1,900 files instead of several
million. Each task works in `$TMPDIR` on its node. It unpacks the weather file
it needs there, runs EnergyPlus there, and removes the run folder when the case
ends. What it keeps goes into the task's one archive: the saved bundle of a
successful case, and the run folder of a failed case as one `.tar.gz` (files
above 2 MB are left out and named in the attempt's `error.artifacts`).

`stage`, `submit` and `retrieve` are called as before, and nothing changes in
the local plan. `retrieve` writes the remote records as the local plan's own
`results/`, `attempts/` and `artifacts/` files, so a result's bundle is at the
path its record names. Before `sbatch`, `submit` asks the remote side whether
the files it will write fit the free file count (`C3SE_quota`), and raises
`ValueError` if they do not. The default `cases_per_task=1` writes two files
per case, so choose a larger batch for a large plan.

A plan that was already staged with one file per case keeps that layout until
it is finished, and every reader still reads it.

To keep a plan packed on your own machine as well, prepare it that way:

```python
from epsm_workflows.execution import Plan, prepare

prepare("outputs/study", cases, layout="packed")   # or WorkflowSpec.prepare(..., layout="packed")
plan = Plan("outputs/study")
plan.run(indices=range(0, 64))   # one record file and one archive for this run
plan.results()                   # the same records as the files layout
plan.unpack()                    # write the kept bundles where the results point
```

`plan.results()`, `plan.attempts()`, `plan.status()`, cancel and resume work
the same in both layouts, and the plan identity and case identities are equal.
A worker that is running holds a lock on its own record file. Another worker
skips the cases it has claimed, and takes them over if that worker has stopped.
`epsm-evaluations unpack outputs/study` is the command-line form of
`plan.unpack()`; run it where files are not limited.

## Gracefully pause remote dispatch

```python
outcome = vera.cancel("outputs/study")
# Active evaluations finish; no new case attempts start.
outcome = vera.resume("outputs/study")
```

These operations check the remote plan identity before calling the same
`cancel`/`resume` controls used locally. They do not kill Slurm jobs, remove
attempts or submit new work. Already exited workers need a subsequent explicit
`submit`. Resume only after any earlier submission has settled when you intend
to keep dispatch paused until a new submission. Repeated or overlapping batches
remain protected by case locks and completed-result reuse.

Offline tests execute generated worker commands against tiny prepared plans and
exercise quoting, range boundaries, retry, cancellation and retained identities.
They do not connect to Vera or establish live Slurm behavior.

## Measure local dispatch overhead

The repository includes a reusable offline benchmark harness:

```sh
PYTHONPATH=src python tests/test_execution_benchmark.py \
  --output /tmp/epsm-dispatch-check --sizes 128 512 --batch-size 32
```

Use a new output directory and a Python environment with the Workflows
dependencies. Keep installed source files fixed until it finishes. The harness
prepares unique tiny payloads with the built-in Python `dict` handler, copies
that immutable plan, and runs the same case identities by both dispatch routes.
It retains complete results, attempts, timings, runtime fingerprints and
`benchmark.json`. It uses real filesystem reads and real package/runtime checks;
observational wrappers count full-plan verifications and case-file reads without
replacing those checks. The test suite also runs an eight-case version to check
the harness and retained outcomes. It sets no machine-dependent timing threshold.

This measures local preparation and dispatch overhead. It does not measure
building preparation, numerical engines, weather, remote filesystems or Slurm
scheduling, and must not be presented as a 60,000-simulation performance test.

The [22 October 2026 verification receipt](verification/2026-10-22-prepared-dispatch.json)
records the captured source hashes and the 128/512-case observations. With batches
of 32, full-plan verifications fell from 128 to 4 and from 512 to 16 respectively.
All cases retained their original identities and expected stub outputs. The
128-case elapsed time was slightly higher for batching; the 512-case run reduced
observed dispatch time. These single-run timings are evidence about local
overhead, not a performance guarantee.
