# 0.7.0 (unreleased)

Drawn and synthetic buildings with a `model` can have a pitched roof. Give
`geometry.roof` with Core's roof fields, such as
`{"shape": "gable", "pitch_deg": 30, "direction_deg": 90}`; `shape` is `flat`,
`mono_pitch`, `gable` or `hip`. A pitched roof sits on an unheated cold attic above the
heated storeys, as in record assembly, and every part of the building gets it. Without
`geometry.roof` the roof stays flat, as before. Hip roofs need `epsm_core[geometry]`
([Study authoring](docs/study-authoring.md), #134).

Vera campaigns run from archives, so a campaign leaves a small, fixed number of files
on Cephyr. `vera.sh` takes the package zip (`sbatch vera.sh /path/to/package.zip`),
unpacks only the control files next to it and reads weather from the zip on each
node. The Python environment is one archive built by the new `env_build.sh`
(`EPSM_ENV_ARCHIVE`), and EnergyPlus is its downloaded archive
(`EPSM_ENERGYPLUS_ARCHIVE`); every job unpacks both to `$TMPDIR`. `EPSM_PYTHON`,
`EPSM_ENERGYPLUS` and an unzipped package still work. All array tasks of a stage
share one log, and preflight first checks that the installed package versions are
the ones that packed the study (`epsm-campaign versions`). Raw SMHI downloads are
cached in one shared place (`EPSM_WEATHER_LIBRARY`, or the user's cache folder)
instead of a `raw-cache` folder in every output folder
([Running on Vera](docs/campaigns.md#running-on-vera), #126, #127, #129).

Running a prepared plan on Vera no longer writes files for every case. `VeraExecutor`
keeps the remote plan packed: the cases and weather files as two zip archives, one
record file and at most one archive per array task, and one log per submission. Each
task runs EnergyPlus in `$TMPDIR` and keeps only the saved result bundle, or the run
folder of a failed case as one `.tar.gz`. For 60,000 cases in batches of 64 that is
about 1,900 files on Cephyr instead of several million. `stage`, `submit` and
`retrieve` are called as before; `retrieve` writes the usual `results/`, `attempts/`
and `artifacts/` files into your local plan, so results and bundle paths are
unchanged. `submit` now checks the free file count (`C3SE_quota`) before `sbatch`,
and its Slurm log is `logs/<job id>.out`. `prepare(..., layout="packed")` gives the
same layout locally, with `Plan.unpack()` to write the kept bundles as files. Plans
with one file per case still load ([Files on the cluster](docs/vera-batches.md#files-on-the-cluster), #128).

One name per engine: write `"rc"` or `"energyplus"` in `WorkflowSpec.set("engines", ...)`
and `engine_settings`. `"epsm_rc"` is the name study files store and still works. The
undocumented short form `"eplus"` is removed with no alias; use `"energyplus"`. An unknown
engine now gives one sentence naming the valid choices (#114).

The shared verbs are now methods on the objects you hold. `WorkflowSpec.check()` says
whether a study is ready and what is missing, and `WorkflowSpec.run(directory)`
prepares and runs it on this machine. Both return or print a suggested next step. The
new `Plan(directory)` wraps a prepared directory: `check()`, `run()`, `status()`,
`results()`, `attempts()`, `cancel()` and `resume()`. The functions `validate_plan`,
`run_local`, `read_results` and the others stay and do the same work (#71).

`RenovationTree` has the results methods shared by the EPSM packages: `table()` (the
Pareto front), `to_dataframe()` (every evaluated state), `plot()` and
`export("file.csv")`, also `.xlsx` and `.json`. The tables need pandas and the plot
needs Matplotlib (#72).

Workflows now imports `Weather`, `AssessmentSettings`, `EvaluationCache`,
`evaluation_identity`, `preflight` and `validate_outputs` from the packages and
modules that own them, because `epsm` keeps only its agreed names at the top level
(#70, SB-Chalmers/epsm#146).

[Package studies at scale](docs/package-studies-at-scale.md) is a researcher page for
running buildings × packages × stages with `evaluate_portfolio` on one machine or on
Vera: resuming and retrying, the ground models behind the results, and why results
from different settings, RC policies or plan formats are never merged. Its local
example runs as a test (#94).

File reading and writing has one home, `epsm_workflows.io`: JSON records, atomic
record replacement and run locks. The modules that used to open files themselves now
call it, and JSON files are always read and written as UTF-8 (#101).

A workflow file can compare renovation packages. The new optional `renovation`
section lists up to eight packages (catalogue packages, catalogue measures or
staged packages), the assessment period and the discount rate; `prepare()` then
writes one portfolio case per building, weather file and engine, and
`read_portfolio_results` joins the rows. EPSM Studio uses it for package studies
([Package studies at scale](docs/package-studies-at-scale.md#from-a-workflow-file), #106).

## Renamed or removed

The top level of `epsm_workflows` is now a short list: `WorkflowSpec`, `Plan`,
`PreparedEvaluation`, `prepare`, `optimise_renovations`, `RenovationTree` and
`VeraExecutor`. The other names are imported from their modules. The objects are the
same; only the import line changes. There are no deprecated aliases (#79).

| Old name | Replacement |
| --- | --- |
| `epsm_workflows.Parameter`, `grid`, `latin_hypercube`, `sensitivity_design`, `analyse_sensitivity`, `parametric_cases` | `epsm_workflows.design.<name>` |
| `epsm_workflows.ParameterSpec`, `OutputRequirement`, `template` | `epsm_workflows.workflow.<name>` |
| `epsm_workflows.validate_plan`, `inspect_plan`, `run_local`, `read_results`, `read_attempts`, `cancel`, `resume` | `epsm_workflows.execution.<name>`, or the methods of `Plan` |
| `epsm_workflows.RenovationNode` | `epsm_workflows.renovation.RenovationNode` |
| `epsm_workflows.portfolio_cases`, `evaluate_portfolio`, `read_portfolio_results` | `epsm_workflows.portfolio.<name>` |
| `WorkflowSpec.validate()` (#100) | `WorkflowSpec.check(cases=False)`; `check()` also expands and checks the cases |
| `epsm_workflows.records.atomic_json`, `exclusive_lock`, `read_json` (#101) | `epsm_workflows.io.<name>`; `records` keeps `json_value`, `canonical` and `digest` |
| `epsm_workflows.epc.reporting_regime` (#122) | `epsm_workflows.validation.reporting_regime` |
| Binding names `facade.wwr`, `envelope.infiltration_ach`, `systems.ventilation.topology`, `systems.ventilation.heat_recovery`, `geometry.floor_height_m`, `reference_area_m2` in `vary()` and `set()` (#122) | `facade.default_wwr`, `hvac.airflow.envelope_infiltration_ach`, `hvac.airflow.topology`, `hvac.airflow.sensible_recovery_effectiveness`, `geometry.storey_height_m`, `load_reference_area_m2`. `capabilities()` lists only these. A study file saved with a former name still loads, checks and samples with the same id (`bindings.SAVED_NAMES`) |

## PyPI packaging

The version is written in `pyproject.toml`, so tools can read it without building, and the
package metadata carries the README, authors, keywords, classifiers and project links.
Publishing to PyPI: tagging `v<version>` now runs `.github/workflows/release.yml`, which
builds the sdist and wheel, checks them with twine and that the tag names the package
version, and publishes them to PyPI by trusted publishing (GitHub environment `pypi`, no
stored token). Development checks now install the built wheel in a fresh environment.
(#53)

## Other changes

Campaign RC runs now use RC's own defaults, as `epsm_rc.RCEngine()` does: ISO 13370
ground with the slab-edge loss, and the ground conductance multiplier only where
ISO 13370 cannot resolve the foundation (#80). Each RC result records the ground method
used, and the shard policy label is now `epsm_rc_defaults_iso13370_v1`. Results are not
comparable with shards from the earlier `epsm_rc_5r1c_v1` label (ISO 13790 5R1C with
the multiplier), and `finalize` refuses to merge shards with different labels.

Every supported study input now changes the model it is applied to, or is refused
(#76, #77, #78). On record-assembled buildings, building-wide `geometry.roof` inputs
also reach each building part's own roof, and setting `operation.occupant_activity_w`
or `operation.equipment_heat_fraction` for the whole building replaces the hourly
programme that record assembly writes, unless the study sets that programme too.
`effective_physical_hash` now hashes the windows and shading Core resolves, so layout
settings the selected mode ignores no longer count as changes. Inputs that only act in
another mode are listed in `bindings.CONDITIONAL_INPUTS`; `capabilities()` gives their
`condition` and `input_condition(binding)` returns it. A test sweeps every supported
input on a reference and a record-assembled building.

Inputs Core and smhi2epw now provide are usable in studies (#46): measured window
polygons (`facade.measured_windows`), facade and wall offsets
(`geometry.facade_offset_m`, `geometry.wall_offset_m`), conditioned attics
(`geometry.roof` with `topology="conditioned_attic"`) and typical-year weather
generated from measured years (weather request `kind: "tmy_generation"`, through
`smhi2epw.compile_tmy`). The once-planned names `facade.actual_windows`,
`facade.facade_offset`, `facade.wall_offset`, `geometry.heated_attic` and
`weather.tmy_generation` are not aliases: `capabilities()` and `validate()` name the
input to use instead. They need epsm_core 0.11 and smhi2epw 1.4; with older releases
the reason says so. Drawn thermal zones stay planned (SB-Chalmers/epsm_core#131).

`portfolio_cases`, `evaluate_portfolio` and `read_portfolio_results` run EPSM's
`evaluate()` for buildings × renovation packages × stages as one prepared case per
building, locally or on Vera, and join the rows into the same `epsm.PortfolioResults`
that `Portfolio.evaluate` returns (#45). Needs epsm with `Portfolio` (SB-Chalmers/epsm#141).

An API reference is built from the docstrings with Sphinx (`docs/conf.py`,
`docs/index.rst`, the new `docs` extra). `Parameter`, `grid` and `latin_hypercube`
have NumPy docstrings with checked examples. Release verification builds the reference
with `-W`, runs those examples and the study-authoring notebook in a fresh kernel.
`CONTRIBUTING.md` points to the shared handbook (#50).

`optimise_renovations` explores EPSM renovation packages (#48). Pass
`packages=[RenovationPackage(...)]` with the renovation catalogue: EPSM resolves and
composes each package and Core applies it, so companions and measures that don't fit
are handled the same way as in `Building.evaluate`. Skipped measures are kept on
`RenovationNode.not_applicable`. Without packages, catalogue combinations become
packages. Before, that path read a `measure_id` that catalogue candidates no longer have,
and failed. `design_outdoor_temperature_c` reaches heat-pump sizing. Resolved
`bundles` work as before, and existing checkpoints still resume.

Window U-value and WWR inputs now change the model (#66). On drawn and record
buildings, per-facade WWR overrides from record assembly hid `facade.wwr`, and on
every building with windows the window elements hid `facade.glazing`: the inputs
changed the document but EnergyPlus ran the same model. Building-wide facade inputs
now apply to every facade override, glazing inputs reach the window elements, and
`validate()` and `prepare()` refuse a parameter that changes no selected building
(`ineffective_parameter`, compared with the new `bindings.effective_physical_hash`).

Synthetic and drawn subjects take an optional `model` (building type, construction
year, heating system, optional renovation state and ventilation). `resolve_inputs()`
then assembles them with epsm's `ubem_v1` record policy, so they prepare and run like
Database records instead of stopping at geometry only (#64). Needs epsm with the
`heating` record override (SB-Chalmers/epsm#139).

The `database/national_stock` design starter is removed. The epsm_db GIS lake
replaced it: its national build runbook, release snapshots, coverage reports and
the evidence contract carried over from the starter now live in epsm_db
(SB-Chalmers/epsm_db#46).

`validation` compares models with measured EPC heating for every carrier and scores
catalogue cohorts. `delivered_heating_estimate` converts simulated heat by efficiency
or seasonal COP, with accounting terms scaled to the measured period, and
`comparison_terms` reads their sourced values from Data. `classify_building`,
`score_cohorts`, `summarise_cohorts`, `compare_cohorts` and `accepted_on_both` implement
epsm_data's measured-data contract. Requires Data 0.8.0.

A new `dev` extra installs everything the test suite uses, and `CONTRIBUTING.md` gives one
command that installs the sibling packages from `dev` with it (#84).

# Release 0.6.2 — operator case exclusions and registry footprints (13 November 2026)

The campaign worker spells out the 5R1C choices of RC's former `epsm_rc_5r1c_v1`
profile, so RC columns stay bit-identical under RC 0.12.0, whose default model is
ISO 52016-1 and which deprecates `RCSettings.from_policy`. The recorded
`rc_policy` label is unchanged.

A strict EnergyPlus failure that cannot be fixed by re-running can now be left out
of a campaign on record instead of holding it forever. `epsm-campaign exclude ROOT
--ordinal N --reason "..."` records the case in `exclusions.json`; it requires the
diagnostic bundle the worker saved for that failure, and stores the case id, group,
failure code, error and bundle path with the reason. Workers skip excluded cases and
count them in their receipts, `status` reports `excluded`, `finalize` moves the plan
rows to a `runs_excluded` table (inputs plus reason, failure code and diagnostic),
lists them in the handoff `manifest` (`exclusions`) and README, checks group sizes
against the plan minus the exclusions, and refuses an excluded case that has a
result. `epsm-campaign resume ROOT` clears `PAUSE` and cancels the held arrays so
the `production` stage of `vera.sh` resubmits only the unfinished tasks. First
used on the 60k stock study, where every case of one 64-vertex registry footprint
exceeded EnergyPlus's polygon-clipping capacity (1,000,000 overlap figures) in all
three synthetic contexts, and every case of a 15-vertex footprint with a vertex 4 µm
off its neighbours' chord lost that vertex to EnergyPlus's collinearity cleanup and
failed as an unenclosed zone; raising the shadow cap only made EnergyPlus exhaust 4 GB.
`finalize` builds the handoff database on node-local scratch (`$TMPDIR`) and copies
the checkpointed file to its destination before the atomic rename, and applies the
shard run ids to `runs` once instead of rewriting the table per shard: merging the
60k study's 886 shards (20 GB of hourly arrays) straight onto Cephyr ran past the
two hours every chained stage of `vera.sh` was given and was cut off. The
`finalize` stage is now scheduled with 12 hours; the submit-only stages keep 2.
`freeze_footprints` now removes a vertex that lies under 1 cm from the chord between
its ring neighbours (the tip of a zero-width digitised spike, which Core's long-chord
simplification keeps and EnergyPlus deletes before reporting the zone as not
enclosed; `collinear_vertices_removed` counts them, 97 vertices on 78 of the 4,857
registry footprints) and rejects a footprint with more than 60 vertices (reason
`N vertices, above 60`; 47 registry footprints), so the two failure classes behind the
60k study's exclusions are cleaned up at pack time.
A weather-sweep EPW of a measured leap year (8,784 rows) is packed without 29
February under the next non-leap calendar year that starts on the same weekday
(2016 runs as 2021, 2020 as 2025; `nonleap_stand_in`, `drop_leap_day`): every
handoff array is 8,760 hours and Core simulates a leap year in full. The catalog
entry keeps `source_year` and `leap_day_dropped`; the weather id is unchanged.
Packing a `ventilation_sweep` study no longer fails on its footprint-area bounds
(its `bounds` are airflow inputs; `building_bounds` carry the geometry).

`freeze_footprints` accepts the MultiPolygon geometry the EPSM stock lake exports
(largest part kept, `source_parts` recorded) instead of rejecting every registry
record as "not a single polygon". The case test no longer requires Core's RC
readiness verdict, whose capability list lags epsm_rc 0.11; the worker gates on
`epsm_rc.preflight`. `pack` uses only the real footprints whose area lies within
the study's sampled `footprint_area_m2` bounds and records `footprints_used` and
`footprints_excluded_by_area` in the manifest, instead of failing the bounds
check on the first oversized block. In a stock study each city now draws its
real footprints from its own interleaved share of the pool, so a national pool
yields distinct real buildings per city (the first 60k pack reused 900 of 4,813).
`freeze_footprints` rejects a footprint whose vertices lie closer than 0.05 m
(reason `vertices N mm apart`): Core tessellates upper floors between footprint
vertices and refuses edges under 0.010001 m, so a digitised pinch failed every
case of that footprint at Vera preflight (8 of 4,870 registry footprints).
Scene normalization now adopts Core's prepared (1 cm-simplified) part outline as
the authored footprint and records the parts it changed in the transform
metadata (`footprint_cleanup_changed`); a rotated registry outline could cross
that tolerance where the frozen one did not, and Core then refused the Building
("requires reviewed footprint cleanup"). Every placed case is also checked with
`readiness(engine="energyplus")` at pack time, the first step of Vera preflight.

# Release 0.6.1 — campaign fixes from the first Vera smoke run (2 November 2026)

Packing a `stock_diversity` study with more than one context no longer fails the
LHS strata check (each design was counted once per context). The campaign worker
acknowledges the approximations `epsm_rc` 0.11 requires (`airflow_policy`,
`ground_policy="conductance_multiplier"`, `self_shadowing_policy="ignore"`), runs
`epsm_rc.preflight` first and records the settings or the preflight diagnostics
in `rc_diagnostics`; previously every RC column stayed NULL. `epsm-campaign pack`
defaults to release tag `v0.6.0`. The 0.6.0 notes called the stock sampler
row-for-row reproducible; that holds per platform and SciPy minor version only
(SciPy's `random-cd` LHS differs between macOS/arm64, Linux/x86_64 and SciPy
1.17/1.18), so the design-digest test is pinned per platform and the docs say to
pack once and ship the frozen plan.

# Release 0.6.0 — dataset authoring, bounded Vera execution and training-data campaigns (31 October 2026)

Requires Core 0.10.0 (`epsm_core>=0.10.0`), which ships `Building.assign_element_u_value`,
and Data 0.7.0 (`epsm_data>=0.7.0`). Lower bounds only, as across the EPSM siblings; the
EPSM supported manifest records the tested combination.

Authoring gains `log_uniform()` marginals, the owner-backed physical bindings
`geometry.footprint_area_m2` (Core `Footprint.scaled_to_area`),
`envelope.element_u_value` (Core `Building.assign_element_u_value`; requires a
Core with that operation, otherwise the capability is reported unsupported) and
`context.synthetic` (Core `synthetic_context`, applied after final geometry;
a supplied complete context needs `retain_existing=True`), plus
`describe_design()` and the `epsm-evaluations describe` report. Applicability
conditions on generated context are rejected with a diagnostic.

Prepared execution accepts `run_local(indices=...)` and `--start/--stop`, and
`VeraExecutor.submit(cases_per_task=..., array_size_limit=...)` runs contiguous
case ranges per Slurm task; `cancel`/`resume` reach a staged remote plan. Plan
identities, attempt records and existing defaults are unchanged. See
docs/dataset-authoring.md and docs/vera-batches.md.

`epsm_workflows.campaign` (extra `campaign`, CLI `epsm-campaign`) packs one study
file into a self-contained Vera package: the 2026-09 stock sampler (row-for-row
identical for its procedural families) plus real footprints frozen from EPSM
records, every case stored once per scene as a portable Core `Building`,
frozen weather, `vera.sh` and a README of the exact cluster commands. Four study
kinds share one handoff schema: `stock_diversity`, `weather_sweep`,
`before_after`, `ventilation_sweep`. On Vera a task runs a contiguous case range,
runs EnergyPlus and, when `epsm_rc` is installed, RC on the same Building, and
publishes one DuckDB shard; `finalize` merges, checks and cleans up. Vera needs
only `epsm_core`, `epsm_data`, `duckdb`, `numpy` (and optionally `epsm_rc`).
Solving envelope U-values requires a Core with `Building.assign_element_u_value`.
Holed (courtyard) floors use prescribed ground temperatures; `input_ground_method`
records it. See docs/campaigns.md.

# Release 0.5.0 — the Core 0.9 / Data 0.7 cohort (29 October 2026)

Compatibility release. Workflows now requires Core 0.9.0 (`epsm_core>=0.9.0,<0.10`)
and Data 0.7.0 (`epsm_data>=0.7.0,<0.8`); the `epsm` extra requires EPSM 0.5.0.
Authoring, prepared execution (schema 3) and research callbacks are unchanged.

# Release 0.4.0 — reusable study authoring

Add versioned WorkflowSpec templates, generated schema and owner field discovery, independent distributions, registered physical bindings, portfolio/baseline/engine expansion and preview. Existing prepared schema-3 execution and research callbacks remain supported.

New study evaluations retain lightweight references to owner bundles. Public outcome inspection and graceful cancellation preserve attempt history; CLI commands use the same authoring API. Unsupported physical methods remain explicit capabilities rather than substitutions.
