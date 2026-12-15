"""Every supported study input changes the model it is applied to (#76, #77, #78).

The sweep applies each supported scalar input from ``capabilities()`` at values
derived from its schema and compares ``effective_physical_hash``. An input may be
refused by Core's validation, which a study then reports. It may not be accepted
and change nothing, unless it is listed in ``CONDITIONAL_INPUTS`` with the reason.
"""

from importlib.resources import files

import pytest

epsm = pytest.importorskip("epsm")
pytest.importorskip("epsm_rc")

from epsm_workflows import WorkflowSpec
from epsm_workflows.bindings import (
    apply_bindings,
    capabilities,
    effective_physical_hash,
    input_condition,
    read_binding,
)


def _resolve(schema, definitions):
    for _ in range(10):
        if "$ref" not in schema:
            break
        schema = definitions.get(schema["$ref"].rsplit("/", 1)[-1], {})
    options = [item for item in schema.get("anyOf", ()) if item.get("type") != "null"]
    if len(options) == 1:
        return _resolve(options[0], definitions)
    return schema


def _probes(schema, current):
    """Up to two values that differ from ``current`` and satisfy the schema."""
    schema = _resolve(schema, schema.get("$defs", {}))
    kind = schema.get("type")
    if isinstance(kind, list):
        kind = next((item for item in kind if item != "null"), None)
    if "enum" in schema:
        return [value for value in schema["enum"] if value != current][:2]
    if kind == "boolean" or (kind is None and isinstance(current, bool)):
        return [not current] if isinstance(current, bool) else [True, False]
    if kind not in {"number", "integer"} and not (
        kind is None and isinstance(current, (int, float))
    ):
        return []
    low = schema.get("minimum", schema.get("exclusiveMinimum"))
    high = schema.get("maximum", schema.get("exclusiveMaximum"))
    known = isinstance(current, (int, float)) and not isinstance(current, bool)
    candidates = (
        [current * 1.25 if current else 0.1, current * 0.8 if current else 0.5]
        if known
        else []
    ) + [0.3, 0.5, 1.0, 2.0, 10.0]
    values = []
    for value in candidates:
        if kind == "integer":
            value = round(value) or 1
        if low is not None and (
            value < low or ("exclusiveMinimum" in schema and value <= low)
        ):
            continue
        if high is not None and (
            value > high or ("exclusiveMaximum" in schema and value >= high)
        ):
            continue
        if value != current and value not in values:
            values.append(value)
    return values[:2]


def _unchanged(building, weather):
    """Supported scalar inputs that Core accepts but that leave the model as it was."""
    reference = effective_physical_hash(building, weather)
    found = []
    for name, entry in sorted(capabilities().items()):
        if entry["status"] != "supported" or "binding" in entry:
            continue
        try:
            current = read_binding(building, name)
        except ValueError:
            continue
        if isinstance(current, (dict, list)):
            continue
        accepted = changed = False
        for value in _probes(entry.get("schema", {}), current):
            try:
                result = effective_physical_hash(
                    apply_bindings(building, {name: value}), weather
                )
            except (TypeError, ValueError):
                continue  # refused by validation: a study reports it
            accepted = True
            if result != reference:
                changed = True
                break
        if accepted and not changed:
            found.append(name)
    return found


@pytest.fixture(scope="module")
def weather():
    from epsm_core import Weather

    return Weather.from_epw(files("epsm_rc") / "data/epw/goteborg.epw")


@pytest.fixture(scope="module")
def reference():
    return epsm.Building(preset="illustrative-reference")


@pytest.fixture(scope="module")
def drawn(weather, tmp_path_factory):
    """A drawn 1968 multi-family building assembled with the ubem_v1 record policy."""
    pytest.importorskip("epsm.record_assembly")
    pytest.importorskip("epsm_db")
    document = {
        "format": "epsm-workflow/1",
        "template": "lhs",
        "sampling": {"method": "explicit"},
        "subjects": [
            {
                "id": "b1",
                "source": {
                    "kind": "drawn",
                    "footprint": {"exterior": [[0, 0], [20, 0], [20, 12], [0, 12]]},
                    "geometry": {"storeys": 4, "storey_height_m": 3},
                    "model": {
                        "type": "multi_family",
                        "construction_year": 1968,
                        "heating": "district_heat",
                    },
                },
            }
        ],
        "weather": [
            {"id": "gbg", "request": {"kind": "epw", "path": str(weather.path)}}
        ],
        "engines": ["energyplus"],
    }
    spec = WorkflowSpec.from_dict(document).resolve_inputs(
        directory=tmp_path_factory.mktemp("drawn")
    )
    return epsm.Building.from_dict(spec.to_dict()["subjects"][0]["building"])


def test_every_input_changes_the_reference_building(reference, weather):
    silent = [
        name for name in _unchanged(reference, weather) if not input_condition(name)
    ]
    assert silent == []


def test_every_input_changes_a_record_assembled_building(drawn, weather):
    silent = [name for name in _unchanged(drawn, weather) if not input_condition(name)]
    assert silent == []


@pytest.mark.parametrize(
    "context, binding, value",
    [
        (
            {"facade.layout.mode": "wwr", "facade.layout.pattern": "mid"},
            "facade.layout.mid.sill_m",
            0.7,
        ),
        ({"facade.layout.mode": "wwr"}, "facade.layout.window_width_m", 0.5),
        ({"facade.overhang.depth_m": 0.5}, "facade.overhang.offset_above_m", 0.5),
    ],
)
def test_conditional_inputs_change_the_model_once_switched_on(
    reference, weather, context, binding, value
):
    assert input_condition(binding)
    assert capabilities()[binding]["condition"] == input_condition(binding)
    switched_on = apply_bindings(reference, context)
    changed = apply_bindings(reference, {**context, binding: value})
    assert effective_physical_hash(changed, weather) != effective_physical_hash(
        switched_on, weather
    )


def test_building_wide_roof_inputs_reach_each_part_roof(drawn, weather):
    assert drawn.geometry.parts[0].roof is not None
    changed = apply_bindings(
        drawn, {"geometry.roof": {"shape": "flat", "topology": "compact"}}
    )
    assert changed.geometry.parts[0].roof is None  # inherits geometry.roof
    # A cold attic now reaches the part, where Core asks for the attic assembly
    # the record construction set lacks, instead of silently keeping the old roof.
    with pytest.raises(ValueError, match="roof"):
        effective_physical_hash(
            apply_bindings(drawn, {"geometry.roof.topology": "cold_attic"}), weather
        )


@pytest.mark.parametrize(
    "scalar, schedule, value",
    [
        ("operation.occupant_activity_w", "occupant_activity_schedule", 140.0),
        (
            "operation.equipment_heat_fraction",
            "equipment_heat_fraction_schedule",
            0.5,
        ),
    ],
)
def test_building_wide_scalars_replace_their_hourly_programme(
    drawn, weather, scalar, schedule, value
):
    assert getattr(drawn.operation, schedule) is not None
    changed = apply_bindings(drawn, {scalar: value})
    assert getattr(changed.operation, schedule) is None
    assert effective_physical_hash(changed, weather) != effective_physical_hash(
        drawn, weather
    )
    # A study that sets the programme too keeps it.
    programme = getattr(drawn.operation, schedule).model_dump(mode="json")
    both = apply_bindings(drawn, {scalar: value, f"operation.{schedule}": programme})
    assert getattr(both.operation, schedule) is not None
