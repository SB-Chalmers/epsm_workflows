# Author a reusable study

`WorkflowSpec` is a versioned, JSON-round-trippable draft. Its typed definitions
generate templates and JSON Schema; `capabilities()` composes Core's public type
schemas and reports planned methods explicitly. Studies embeds this workflow in
its outer study document and owns permanent result archives.

```python
from epsm_workflows import WorkflowSpec
from epsm_workflows.distributions import normal

workflow = WorkflowSpec.template("monte_carlo", samples=20, seed=7)
workflow.vary("facade.wwr", min=0.1, max=0.4,
              distribution=normal(mean=0.25, std=0.05), baseline=0.2)
saved = workflow.to_dict()
assert WorkflowSpec.from_dict(saved).id == workflow.id
```

Supply explicitly authored EPSM Buildings with `add_subject(building, id=...)`
and inspected Core weather with `add_weather(weather, id=...)`. Use `set` for
fixed physical inputs, `vary` for registered marginal domains and `add_scenario`
for independent material-backed alternatives made by `Building.renovate`.
Changing WWR or a thermal property is physical sensitivity authoring; it does not
establish an installed renovation event or its embodied impact.

A building-wide facade input holds on every facade. `facade.wwr` (or
`facade.default_wwr`) and a whole `facade.glazing` clear the same field in the
per-facade overrides, which record assembly writes for each orientation. A glazing
leaf such as `facade.glazing.u_value_w_m2k` is written into those overrides too.
Glazing also reaches each window element's construction, because Core takes window
performance from the windows, not from `facade.glazing`. With `facades` (and
`storeys`) selectors, only the selected windows change.

`check()` refuses a parameter that changes nothing (`ineffective_parameter`). It
applies each parameter alone at its choices, or at its minimum and maximum, to every
selected building with the fixed inputs, and compares
`bindings.effective_physical_hash(building, weather)`. That hash is Core's physical
input identity with the facade replaced by what each facade and storey resolves to,
so a default that overrides shadow does not count as a change. `prepare()` refuses
such a study too.

`lhs` templates default to independent uniform marginals. Monte Carlo requires
explicit distributions. Comparative templates enable a baseline and start with
finite-grid choices; change `sampling.method` to `lhs` or `monte_carlo` when
appropriate. Categories use finite choices and optional probabilities; they have
no numerical distance. Integer domains use discrete integer choices. No parameter
is silently rounded, clipped or resampled. Correlated designs are not supported.
A design with no parameters yields one fixed candidate. Comparative templates
require a candidate design or named alternatives.

Scope is `shared`, `per_building`, or `per_group`. Per-group sampling requires
group identities. Separate seed streams make subject order independent. Baseline
values either inherit each Building's inputs or explicitly override them. Output
cases retain building/scenario/weather/engine axes and baseline/engine pair IDs.
Fixed study inputs apply to baseline, sampled cases and named alternatives.
Named alternatives retain their independent material histories. A comparative
study requires an explicit candidate design or at least one named alternative.

Workflow sampling adapts the existing public `design.grid` and
`design.latin_hypercube` methods. LHS supplies one unit-probability parameter per
registered marginal, then applies that marginal's public quantile transform.
The existing hash-derived scoped seed and exact row order are retained; the
adapter does not implement another Cartesian-product or stratification method.

`check(cases=False)` checks authoring requirements without I/O. `resolve_inputs()` is an
explicit acquisition/assembly step for declared sources. It uses public EPSM,
Core and weather-provider operations, never serialized credentials or callbacks.
Weather batch/morphing requires the version and extras exposing those public
methods; supplied EPWs remain usable independently. A hypothetical building can
use real weather. Behavioral window-opening remains a separate unavailable method,
not a substitution for scheduled airflow.
Source requests select `synthetic`, `drawn` or portable `record` assembly; weather
requests select supplied `epw`/`tmy`, `amy_batch`, or `tmy_generation`. Generated schema composes
Core footprint and installed weather-provider location/morphing definitions.
Provider availability is explicit when optional weather dependencies are absent.
Source calendar years remain distinct from future climate periods. An authored
`sampling.correlation` request is retained and explicitly blocks preparation.

Every supported input changes the model it is applied to, or Core refuses it. A few
act only in a mode another input selects: wwr window-layout settings, overhang shape
while the overhang depth is 0, and apartment-zoning settings. `capabilities()` marks
them with a `condition` that says when they apply.

A `tmy_generation` request compiles a typical year from measured EPWs with
`smhi2epw.compile_tmy` (ISO 15927-4, at least `min_years` years, 10 by default) into
the `resolve_inputs()` directory. The weather keeps the source years, the year chosen
for each month and the checksum of every source file in its provenance:

```json
{"id": "gbg-tmy", "request": {"kind": "tmy_generation",
 "epw_paths": ["amy/2014.epw", "amy/2015.epw", "...", "amy/2023.epw"]}}
```

Measured windows, offsets and conditioned attics are Core inputs like any other:
`facade.measured_windows` (polygons in facade coordinates), `geometry.facade_offset_m`,
`geometry.wall_offset_m`, and `geometry.roof` with `"topology": "conditioned_attic"`.
They need epsm_core 0.11. Drawn thermal zones are not available yet.

A `synthetic` or `drawn` source on its own gives geometry only, which `prepare()`
refuses: it has no constructions, systems or operation. Add a `model` to get a
complete building:

```json
{"kind": "drawn", "footprint": {"exterior": [[0, 0], [20, 0], [20, 12], [0, 12]]},
 "geometry": {"storeys": 4, "storey_height_m": 3},
 "model": {"type": "multi_family", "construction_year": 1968, "heating": "district_heat"}}
```

`resolve_inputs()` then turns the footprint into an epsm_db record and assembles it
with epsm's `ubem_v1` policy (`EPSMBuilding.from_record`), the same route as Database
records, after the weather resolves (the policy reads the climate). `type` is
`single_family`, `multi_family`, `office` or `school`; `heating` is `district_heat`,
`electric_direct`, `heat_pump` or `fuel`; optional `renovation_state` and
`ventilation` follow the record overrides. A modelled source takes only `storeys`,
`storey_height_m` and `roof` as geometry. It needs the `epsm` extra and epsm_db.

Without `roof` the building gets a flat roof. To choose one, give Core's roof fields:

```json
"geometry": {"storeys": 2, "storey_height_m": 2.8,
             "roof": {"shape": "gable", "pitch_deg": 30, "direction_deg": 90}}
```

`shape` is `flat`, `mono_pitch`, `gable` or `hip`. A pitched roof sits on an unheated
cold attic above the heated storeys, as in record assembly, so the storey heights stay
as given. `direction_deg` turns the ridge, or for `mono_pitch` the upslope. Hip roofs
need the `geometry` extra of epsm_core (`pip install "epsm_core[geometry]"`).

`preview()` resolves candidate physical changes and uses EPSM's public preflight;
it does not run engines. `preview(check_ready=False)` inspects membership only and
does not establish readiness. `prepare(directory)` requires a ready preview and
freezes schema-3 cases through the existing executor. All defined physical values,
weather bytes, settings, requested outputs and pairing metadata are retained.
Changing a draft never rewrites a prepared plan.

`ParameterSpec`, `OutputRequirement` and distribution objects print bounded
metadata without exposing choice payloads or full probability vectors. Their
explicit `summary()` methods return detached loaded settings; inspection performs
no acquisition or simulation and does not alter the saved study definition.

Configure both engines with `set("engines", ["epsm_rc", "energyplus"])` and set
their explicit settings with `set("engine_settings", {...})`. Supported common
energy coverage is heating and fans; optional whole-building outputs must not be
inferred. Each `outputs` descriptor declares name, resolution, level, required
status and optionally unit. Required defaults are hourly heating and annual
delivered energy. Add `lca` with assessment resolution for required impacts.
Energy acceptance, output coverage and LCA completeness remain separate.

The built-in evaluator retains portable evaluation bundles for this new harness;
older `PreparedEvaluation` handlers retain their existing inline results. Public
`inspect_plan`, `read_results(require_success=False)` and `read_attempts` verify
inputs and evidence for Studies collection without the original worker runtime.
Existing `validate_plan` still returns the verified manifest.

The existing `epsm-evaluations` CLI accepts `template`, `schema`, `capabilities`,
`preview`, `resolve` and `prepare`, in addition to `run`, `status` and `pending`.
`cancel` requests graceful cancellation: active cases finish and no new cases
start; `resume` explicitly permits dispatch again. Interrupted attempts remain
recorded. Remote execution continues through public `VeraExecutor` operations;
offline transport checks do not establish a live Slurm deployment.

For owner-backed footprint/context variation, physical insulation targets and a
compact design review, see [dataset authoring](dataset-authoring.md).
For bounded remote dispatch, see [Vera batches](vera-batches.md).
