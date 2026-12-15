# Package studies at scale

`epsm.Portfolio.evaluate` compares renovation packages, staged ones included, for
a handful of buildings in one Python session. This page is for when that is not
enough: hundreds of buildings, runs that take hours, a run that must survive a
crash, or a study on Vera. Workflows runs the same calculation as one prepared
case per building and joins the rows back into the same results object, so
everything in the [EPSM tutorial](https://github.com/SB-Chalmers/epsm/blob/dev/docs/tutorial.md)
still applies to the output.

The local example on this page runs as a test
(`tests/test_package_studies_doc.py`). The Vera example needs a cluster account
and is not run.

## When to use what

| You have | Use |
| --- | --- |
| A few buildings, minutes of runtime | `portfolio.evaluate(...)` in EPSM |
| Many buildings, or a run you want to resume | `evaluate_portfolio(...)` on this machine |
| More buildings than one machine handles | The same plan on Vera through Slurm |
| Training data for a surrogate model, thousands of sampled designs | [Vera campaigns](campaigns.md) |
| A question you want to state once and answer the same way every time | `PackageComparison` in [EPSM Studies](https://github.com/SB-Chalmers/epsm_studies/blob/dev/docs/package-comparison.md) |

## On this machine

```python
import epsm
from epsm_core import Footprint, Weather
from epsm_workflows.portfolio import evaluate_portfolio

weather = Weather.from_epw("gothenburg.epw")
portfolio = epsm.Portfolio.from_archetypes(
    [
        {"identifier": "house", "footprint": Footprint.rectangle(12, 9),
         "category": "single_family", "construction_year": 1975, "storeys": 2},
        {"identifier": "block", "footprint": Footprint.rectangle(30, 12),
         "category": "multi_family", "construction_year": 1955, "storeys": 3},
    ],
    weather=weather,
    storey_height_m=2.8,
)

envelope = epsm.RenovationPackage.standard("envelope")
heat_pump = epsm.RenovationPackage.standard("heat_pump")
staged = epsm.StagedPackage(
    "Envelope, then heat pump", [(2027, envelope), (2035, heat_pump)]
)

choices = dict(
    period=(2027, 2076),
    factors={"district_heat": 0.056, "electricity": 0.037},
    prices={"district_heat": 1.10, "electricity": 1.80},
)
results = evaluate_portfolio(
    "outputs/portfolio", portfolio, [envelope, staged], workers=2, **choices
)
results.table()
```

`evaluate_portfolio` does three things:

1. It writes a **plan** to `outputs/portfolio`: one case per building, holding
   the building, the packages, the choices and a copy of the weather file.
2. It runs the cases, `workers` at a time.
3. It joins the rows.

The result is the `PortfolioResults` that `portfolio.evaluate` would give for
the same inputs, so `table()`, `plot()`, `export()` and `to_dataframe()` work
as in the tutorial. The choices are the keywords of `Portfolio.evaluate`
(`engine`, `period`, `factors`, `prices`, `discount_rate`, `replacements`,
`currency`, `design_outdoor_temperature_c`, `engine_options` and `assessment`).
They must be plain JSON values, because the plan stores them.

Packages must name catalogue measure IDs. A measure you authored in Python is
refused until it is in a renovation catalogue, because a case has to be rebuilt
from its stored form on another machine.

## From a workflow file

A workflow file can ask for the same comparison with a `renovation` section, so
a study that EPSM Studio or another tool wrote runs through this route without
Python. The section replaces `parameters` and `scenarios`: a workflow either
samples inputs or compares packages, never both.

```json
"renovation": {
  "packages": [
    {"kind": "standard", "package_id": "envelope"},
    {"kind": "measures", "name": "Walls only",
     "measures": ["insulate_wall.stone_wool_200"]},
    {"kind": "staged", "name": "Walls now, heat pump later", "stages": [
      {"year": 2027, "package": {"kind": "measures", "name": "Walls",
                                 "measures": ["insulate_wall.stone_wool_200"]}},
      {"year": 2035, "package": {"kind": "standard", "package_id": "heat_pump"}}
    ]}
  ],
  "period_years": 30,
  "start_year": 2027,
  "discount_rate": 0.03
}
```

- `packages`: one to eight. `standard` names a catalogue package,
  `measures` names catalogue measure IDs, `staged` puts single packages in
  years (at least two stages, years increasing).
- `period_years` (1 to 100, default 50) is the assessment period. With a
  staged package or a `start_year`, the period runs from `start_year` (or
  the first stage year) for `period_years` years. Without either it starts in
  2027, the first year of `Portfolio.evaluate`'s default period, so a study
  with the default settings gives the same rows as `Portfolio.evaluate`.
- `discount_rate` (0 to 0.2, default 0.03) is the real rate for costs.

`WorkflowSpec.prepare(directory)` writes one portfolio case per building,
weather file and engine, with the engine's `engine_settings`.
`run_local(directory)` runs them and `read_portfolio_results(directory)`
joins the rows into the `PortfolioResults` described above (#106).

## Stopping and resuming

A plan never changes once written. Each case's result and every attempt are
kept on disk. If the run stops, for whatever reason, call the same thing again:

```python
again = evaluate_portfolio(
    "outputs/portfolio", portfolio, [envelope, staged], workers=2, **choices
)
assert again.rows == results.rows
```

Finished buildings are read back, not rerun, and only unfinished ones run. To
see where a plan stands, or to retry buildings that failed:

```python
from epsm_workflows.execution import run_local, status

print(status("outputs/portfolio"))  # total, succeeded, failed, unfinished
run_local("outputs/portfolio", retry_failed=True)
```

A failed building keeps its traceback under `attempts/`, and failures are not
retried unless you ask. `evaluate_portfolio` raises when a building failed, and
names the folder to look in. `cancel(directory)` lets running cases finish and
starts no new ones. `resume(directory)` allows dispatch again.

## Changing your mind

The same folder with different inputs is refused:

```python
try:
    evaluate_portfolio("outputs/portfolio", portfolio, [envelope, staged],
                       **choices, discount_rate=0.0)
except ValueError as error:
    print(error)  # An existing prepared plan is immutable
```

Use a new folder for a new question. This is on purpose: a plan's results are
only comparable with each other if every case ran with the same building,
packages, weather, choices and package versions. See
[Why results are not merged](#why-results-are-not-merged).

## On Vera

Prepare the plan on your machine, then send it to Vera. Each Slurm array task
runs one building. Vera needs the same EPSM package versions as your machine,
and EnergyPlus if you choose that engine. This step is not run here:

<!-- not run: needs a Vera account -->
```python
from epsm_workflows import VeraExecutor, prepare
from epsm_workflows.portfolio import (
    PORTFOLIO_HANDLER, portfolio_cases, read_portfolio_results)

prepare("outputs/vera-portfolio",
        portfolio_cases(portfolio, [envelope, staged], **choices),
        handler=PORTFOLIO_HANDLER,
        environment={"revision": "the commit you reviewed"})

vera = VeraExecutor("vera1.c3se.chalmers.se", "/absolute/scratch/portfolio",
                    python="/absolute/environment/bin/python")
vera.stage("outputs/vera-portfolio")
receipt = vera.submit("outputs/vera-portfolio", account="your-project",
                      max_concurrent=20)
# Later:
vera.status(receipt["job_id"])
vera.retrieve("outputs/vera-portfolio")
results = read_portfolio_results("outputs/vera-portfolio")
```

The weather file travels inside the plan and is checked before every run, so
Vera uses the same bytes. Resuming works as on your machine: submitting the
plan again runs only the unfinished cases, and `vera.resume(directory)` clears
a remote cancellation. See
[Bounded execution](vera-batches.md) for running part of a plan and for remote
cancel and resume.

## Ground heat transfer

The ground is the largest modelling difference between the engines, so know
which model your results used.

- **RC** (the default engine) uses `epsm_rc.RCEngine()`'s defaults: the
  ISO 13370 ground with the slab-edge loss. It falls back to a ground
  conductance multiplier only for a foundation ISO 13370 cannot resolve. Each
  row's `assumptions` names the engine and its ground policy.
- **EnergyPlus** uses Core's default Kiva foundation and soil.
- **Vera campaigns** run RC with the same defaults and record the method each
  building used (`rc_diagnostics.ground_method`) and the policy label of each
  shard (`epsm_rc_defaults_iso13370_v1`). See
  [Vera campaigns](campaigns.md).

RC's ground timing is still being refined
([epsm_rc#180](https://github.com/SB-Chalmers/epsm_rc/issues/180)). When it
changes, the annual ground loss stays the same but monthly results move, so
keep results made before and after apart (see the next section). See
[How the results were checked](https://github.com/SB-Chalmers/epsm/blob/dev/docs/validation.md)
for how RC and EnergyPlus compare.

## Why results are not merged

Results from different settings can look alike and still not be comparable.
Workflows refuses to combine them rather than leave you to find out later:

- **A prepared plan is immutable.** Preparing the same folder with other
  buildings, packages, weather or choices raises an error. Repeating an
  identical preparation is harmless.
- **One plan, one set of settings.** `read_portfolio_results` refuses a plan
  whose cases ran with different settings.
- **Campaign shards keep their RC policy.** `finalize` refuses to merge shards
  with different RC policy labels. For example, shards from the earlier
  ISO 13790 5R1C model with multiplier ground (`epsm_rc_5r1c_v1`) are never
  merged with the current ISO 13370 default.
- **Plan formats are versioned.** A plan written by an older Workflows format is
  rejected, not rewritten. Prepare it again with the current release.
- **Edited studies are new studies.** A campaign's identity is the digest of its
  study file, so a changed file gives a new campaign.

To compare a study before and after a model change, run both and compare the
two results side by side, for example with `compare_packages` in EPSM Studies.
Do not append the rows of one to the other. The settings sheet of each export
records the engine, its options and the package versions, so you can tell them
apart later.
