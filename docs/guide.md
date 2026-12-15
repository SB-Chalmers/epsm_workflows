# epsm_workflows guide

Run commands from the repository root unless stated otherwise.

Reusable parametric designs, global sensitivity, renovation-tree optimisation and
local/Vera execution for EPSM. Workflows prepares inputs, explores alternatives and
records execution. Scientific energy and LCA calculations remain in their packages.

## Study authoring in 0.4.0

```python
from epsm_workflows import WorkflowSpec
from epsm_workflows.distributions import normal

workflow = WorkflowSpec.template("monte_carlo", samples=20, seed=7)
workflow.vary("facade.wwr", min=0.1, max=0.4,
              distribution=normal(mean=0.25, std=0.05), baseline=0.2)
workflow.check()     # ready or not, with the subjects and weather still required
```

Use `add_subject`, `add_weather`, `set` and `add_scenario` to author complete
experiments. `check()` says whether the study is ready and what is missing, without
running engines. `run(directory)` then prepares the cases and runs them on this
machine:

```python
plan = workflow.run("outputs/study", workers=2)
plan              # Plan(directory='outputs/study', total=20, succeeded=20, ...)
plan.results()    # one verified result per case, in prepared order
```

A stopped run continues where it left off: call `workflow.run(...)` again, or
`Plan("outputs/study").run()`. `plan.status()`, `plan.cancel()` and `plan.resume()`
work on the same directory. `check(cases=False)` lists authoring requirements only, `preview`
also returns the expanded cases, and `prepare` freezes the cases without running
them, for the Vera executor.
The same typed definitions generate template JSON, `WorkflowSpec.schema()` and
input discovery. Studies owns the outer `Study` and permanent results archive.
Existing callback designs below remain supported.

### Schema and templates for browser clients

Each GitHub release carries `workflow.schema.json` (the output of
`WorkflowSpec.schema()`, stamped with `x-epsm-workflows-version` and an `$id`
that names the release), `workflow-template-comparative.json`,
`workflow-template-lhs.json` and `workflow-template-monte_carlo.json` (the
documents `WorkflowSpec.template(method).to_dict()` returns), and
`release-files.json` with each file's size and SHA-256. Clients such as EPSM
Studio check drafts against the schema in the browser and build input pickers from
`x-epsm-inputs`; `WorkflowSpec.check(cases=False)` still owns the checks a schema cannot
express. Write the same files locally with
`epsm-evaluations release-files --output <new folder>` (needs the `weather` extra).

See [study authoring](../docs/study-authoring.md),
[distributions](../docs/distributions.md), [examples](../examples/README.md) and the
[0.4.0 compatibility notes](../RELEASE_NOTES.md).

## Renovation alternatives

```python
from epsm_workflows import optimise_renovations
from epsm_rc import RCSettings

rc_settings = RCSettings(
    airflow_policy="sensible_only_unlimited_supply",
    ground_policy="conductance_multiplier",
)

tree = optimise_renovations(
    building, catalogue=renovation_catalogue,
    max_depth=2, max_bundle_size=2, budget=100,
    engine="epsm_rc", weather=weather, assessment=assessment,
    directory="outputs/renovation-search",
    evaluation_options={"settings": rc_settings},
)
tree.table()                    # the Pareto front, lowest energy first
tree.to_dataframe()             # every evaluated state, with feasibility and reasons
tree.plot()                     # energy against carbon, as a Matplotlib figure
tree.export("renovations.csv")  # also .xlsx and .json; refuses to overwrite
```

Supply an authored EPSM Building, weather, explicit assessment settings and executable Data
renovation choices. Each child applies a bundle to its parent; there are no dates or
stage slots. Intermediate states remain candidates, and dominated prefixes are still
expanded. Incomplete energy/carbon objectives are retained but excluded from selection.

## Designs and local execution

```python
from epsm_workflows import Plan, prepare
from epsm_workflows.design import Parameter, latin_hypercube, parametric_cases

samples = latin_hypercube([Parameter("window_fraction", .15, .35)], 20, seed=42)
cases = parametric_cases(building, samples, apply_parameters,
                         engine="epsm_rc", weather=weather, assessment=assessment,
                         simulation_options={"settings": rc_settings})
prepare("outputs/study", cases, environment={"revision": "your-reviewed-revision"})
plan = Plan("outputs/study")
plan.check()          # verifies the prepared cases and files
plan.run(workers=2)
```

`Plan` calls the functions `validate_plan`, `run_local`, `status`, `read_results`,
`cancel` and `resume`, which stay available and take the directory.

`apply_parameters(copy, parameters)` is a caller-supplied physical transformation.
Use `grid` for finite combinations and `sensitivity_design`/`analyse_sensitivity` for
independent uniform variance-based global sensitivity.

## Comparing with measured EPC heating

`epsm_workflows.validation` puts a model and an EPC on the same terms and scores
catalogue cohorts by epsm_data's [measured-data contract](https://github.com/SB-Chalmers/epsm_data/blob/main/docs/validation.md).

```python
from epsm_workflows.validation import (
    comparison_terms, delivered_heating_estimate, score_cohorts, compare_cohorts,
)

terms = comparison_terms("multi_family", municipality_code="1485",
                         apply=("window_airing", "hot_water_circulation"))
estimate = delivered_heating_estimate(space_heat_kwh, atemp_m2, carrier="heat_pump",
                                      seasonal_cop=2.75, period_days=365,
                                      terms_kwh_m2_year=terms)
```

No term applies unless the study names it: which terms suit which building type is a
study's accepted result. `score_cohorts` takes each building's modelled/measured ratio
per renovation state, or `single` for SE.07. `compare_cohorts` applies the acceptance
rule on one sample and `accepted_on_both` combines two; the sample itself, and whether a
value stays in its sourced range, stay with the study.

Model floor area and EPC Atemp often differ, so an annual match can hide a per-area
mismatch, and the other way round. Give each building `model_area_m2` (the model's
conditioned floor area) and `measured_area_m2` (EPC Atemp) and every cohort also
reports `per_m2`: the same targets scored on kWh/m² ratios, over `per_m2_n` buildings.
`area_ratios` lists model area over Atemp per building (by `building_id`) with
`area_ratio_median`. The annual score still decides the targets; the per-m² block is a
diagnostic beside it.

## Buildings × packages × stages

`Portfolio.evaluate` in EPSM compares renovation packages, including staged ones,
for a few buildings on one machine. For a larger portfolio, Workflows splits the same
call into one prepared case per building. The rows of one building never depend on
another, so the joined result is the same `epsm.PortfolioResults`.
[Package studies at scale](package-studies-at-scale.md) walks through it for
researchers, with resuming, Vera, ground defaults and why results are not merged.

```python
import epsm
from epsm_workflows.portfolio import evaluate_portfolio

portfolio = epsm.Portfolio.from_archetypes(items, weather="goteborg.epw")
envelope = epsm.RenovationPackage.standard("envelope")
heat_pump = epsm.RenovationPackage.standard("heat_pump")
staged = epsm.StagedPackage("Envelope, then heat pump",
                            [(2027, envelope), (2035, heat_pump)])

results = evaluate_portfolio("outputs/portfolio", portfolio, [envelope, staged],
                             workers=4, period=(2027, 2076))
results.table()
```

Keywords are those of `Portfolio.evaluate` (`engine`, `period`, `prices`, `factors`,
`discount_rate`, `replacements`, `currency`, `design_outdoor_temperature_c`,
`engine_options`, `assessment`) and must be JSON values; RC settings in
`engine_options` are stored by their fields. Packages carry catalogue IDs only: an
authored `RenovationMeasure` is refused until it is in a renovation catalogue. The
weather file is copied into the plan and checked before every run, so a plan moved to
Vera uses the same bytes. Each attempt saves its engine runs under the plan's
`artifacts` folder. Calling `evaluate_portfolio` again with the same inputs resumes the
plan; different inputs are refused.

On Vera, prepare the plan locally and submit it like any other prepared plan; each
array task runs one building:

```python
from epsm_workflows import VeraExecutor, prepare
from epsm_workflows.portfolio import portfolio_cases, read_portfolio_results
from epsm_workflows.portfolio import PORTFOLIO_HANDLER

prepare("outputs/portfolio", portfolio_cases(portfolio, [envelope, staged]),
        handler=PORTFOLIO_HANDLER, environment={"revision": "your-reviewed-revision"})
vera = VeraExecutor("vera1.c3se.chalmers.se", "/absolute/scratch/portfolio",
                    python="/absolute/environment/bin/python")
vera.stage("outputs/portfolio")
vera.submit("outputs/portfolio", account="your-project", max_concurrent=20)
# Later: vera.retrieve("outputs/portfolio")
results = read_portfolio_results("outputs/portfolio")
```

`read_portfolio_results` refuses a plan with a building that has no successful result;
the failed attempt keeps its traceback and `run_local(..., retry_failed=True)` retries it.

## Vera

```python
from epsm_workflows import VeraExecutor

vera = VeraExecutor("vera1.c3se.chalmers.se", "/absolute/scratch/study",
                    python="/absolute/environment/bin/python")
vera.stage("outputs/study")
receipt = vera.submit("outputs/study", account="your-project", max_concurrent=20)
# Later, inspect vera.status(receipt["job_id"]), then retrieve results.
vera.retrieve("outputs/study")
```

These calls perform real SSH transfers and Slurm submission. Both execution modes
consume the same frozen cases and verified weather assets. Successful cases resume;
failed attempts retain diagnostics and retry only when requested. The remote environment
must contain the pinned EPSM packages and engine. Offline tests are not live Vera evidence.

See [the reusable workflow guide](../docs/reusable-workflows.md) for identities, resumption,
assessment interpretation and sensitivity assumptions.

## Release 0.3.1 packaging

Version 0.3.1 includes the [MIT license](../LICENSE) in its wheel and source archive
and declares it in distribution metadata. It retains the existing EPSM
Development contributors notice. The package description, README and repository
link are included in metadata as well. Scientific behaviour and public function
signatures are unchanged; prepared plans continue to use schema 3. See the
[packaging release note](../docs/release-0.3.1.md).

## Prepared study format in 0.3.0

New prepared plans use schema 3, with a content-based engine inventory and a binding
from each case to its selected engine. Multiple EnergyPlus executables are retained
correctly. EnergyPlus settings survive JSON export as the public typed Core settings.
Local batches verify their runtime once; standalone workers and later resume calls
always verify afresh. Individual case inputs, assets and result records remain checked.

Prepare a new plan when upgrading from 0.2.0. Old schema-2 prepared artifacts are
rejected without being rewritten. Corrupted or missing frozen assets now reject
preflight before any attempts; ordinary evaluator failures remain recorded and
retryable. Renovation-tree schema 2 and the public function signatures are unchanged.

## Retired studies

Existing named studies, fixed campaigns and legacy compatibility imports were
retired by maintainer decision on 14 October 2026 and are no longer in this
repository. Their source, scripts, configurations, tests, assumptions and
documentation remain at their original paths in
[revision 3ad48a8](https://github.com/SB-Chalmers/epsm_workflows/tree/3ad48a8edda47cd418ae53c2f3feffc87a524b04) and in the git history. Old study imports
and command-line entry points are no longer installed. Reproduction of those
studies is not an active requirement.

The reusable APIs above remain active for future studies. EPC ingestion/comparison
and measurement-year weather helpers also remain available. Install `.[epsm]` for
the facade, `.[epc]` for publication ingestion and `.[weather]` for weather
compilation. The `epsm-evaluations` command provides prepared execution. National
building evidence comes from the epsm_db GIS lake; its
[national build runbook](https://github.com/SB-Chalmers/epsm_db/blob/dev/docs/national_ingest.md)
replaced the national database starter that used to live here.
