# SPDX-License-Identifier: MIT
"""Discover and apply physical inputs through the owning public Core APIs.

Bindings are named fields, not executable expressions or positional JSON paths.
Core supplies type schemas and physical validation. Changes apply to independent
Building copies and do not manufacture renovation material events.
"""

from __future__ import annotations

import math
import json
from copy import deepcopy

from pydantic import BaseModel, ConfigDict


class SyntheticContextRequest(BaseModel):
    """Portable arguments for Core's existing geometry-dependent generator."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    preset: str
    seed: int = 0
    radius_m: float = 100
    clearance_m: float | None = None
    spacing_m: float | None = None
    size_range_m: list[float] | None = None
    height_range_m: list[float] | None = None
    max_buildings: int = 128
    retain_existing: bool = False

# Former binding names, read from saved study files only; authoring takes the targets.
SAVED_NAMES = {
    "facade.wwr": "facade.default_wwr",
    "envelope.infiltration_ach": "hvac.airflow.envelope_infiltration_ach",
    "systems.ventilation.topology": "hvac.airflow.topology",
    "systems.ventilation.heat_recovery": "hvac.airflow.sensible_recovery_effectiveness",
    "geometry.floor_height_m": "geometry.storey_height_m",
    "reference_area_m2": "load_reference_area_m2",
}

PLANNED = {
    "geometry.detailed_zoning": (
        "Drawn thermal zones are not offered: zoning is rule-based from building data "
        "(per storey, or stacked use zoning for mixed-use records in epsm, ModelPolicy(zoning='stacked'))."
    ),
    "operation.window_opening.behavior": "Behavioral opening is a separate method; scheduled natural exchange remains available.",
}

#: Inputs once planned here that the owning package now provides under its own name:
#: (the binding or weather request to use, and the release that adds it).
REPLACED = {
    "facade.actual_windows": ("facade.measured_windows", "epsm_core 0.11"),
    "facade.facade_offset": ("geometry.facade_offset_m", "epsm_core 0.11"),
    "facade.wall_offset": ("geometry.wall_offset_m", "epsm_core 0.11"),
    "geometry.heated_attic": ("geometry.roof.topology", "epsm_core 0.11"),
    "weather.tmy_generation": ("tmy_generation", "smhi2epw 1.4"),
}


def _conditioned_attic_available():
    from epsm_core.specs import RoofSpec

    return "conditioned_attic" in json.dumps(RoofSpec.model_json_schema())


def _tmy_generation_available():
    try:
        from smhi2epw import compile_tmy  # noqa: F401
    except ImportError:
        return False
    return True


def _replacement(name, result):
    """Say what to use instead of a once-planned input, or what it needs."""
    target, release = REPLACED[name]
    if name == "weather.tmy_generation":
        available = _tmy_generation_available()
        use = "a weather request of kind 'tmy_generation'"
    elif name == "geometry.heated_attic":
        available = target in result and _conditioned_attic_available()
        use = f"{target} = 'conditioned_attic'"
    else:
        available = target in result
        use = target
    entry = {
        "status": "unsupported",
        "owner": "smhi2epw" if name.startswith("weather") else "epsm_core",
    }
    if available:
        return {**entry, "replaced_by": target, "reason": f"Use {use}."}
    return {**entry, "reason": f"Needs {release} or newer, which provides {use}."}


#: Inputs that change the model only in a mode or state another input selects, with
#: the reason. Checked in order; the first matching prefix applies. Every other
#: supported scalar input must change the model it is applied to (#78).
CONDITIONAL_INPUTS = (
    (
        ("facade.layout.low_threshold", "facade.layout.high_threshold"),
        "Choose the window pattern from the WWR when facade.layout.pattern is 'auto' "
        "in wwr layout mode; they change the model only when the WWR crosses them.",
    ),
    (
        tuple(
            f"facade.layout.{band}.{limit}"
            for band in ("low", "mid", "high")
            for limit in (
                "min_width_m", "max_width_m", "min_height_m", "max_height_m",
                "min_sill_m", "max_sill_m", "max_spacing_m", "gap_m", "head_m",
            )
        ),
        "Limits on the solved window layout in wwr layout mode; they change the "
        "model only when the layout reaches them.",
    ),
    (
        ("facade.layout.",),
        "Read only in wwr layout mode (facade.layout.mode = 'wwr'); the default "
        "scaled mode ignores them.",
    ),
    (
        ("facade.overhang.",),
        "Shape an overhang; they change nothing while facade.overhang.depth_m is 0.",
    ),
    (
        ("geometry.zoning.apartments.", "geometry.zoning.on_failure"),
        "Read only in apartments zoning (geometry.zoning.mode = 'apartments').",
    ),
)

_ACTIVE_INPUTS = {"facade.layout.mode", "facade.overhang.depth_m"}


def input_condition(binding):
    """Return why an input may leave the model unchanged, or None.

    Parameters
    ----------
    binding : str
        A supported binding or alias.

    Returns
    -------
    str or None
        The condition under which the input changes the model, for inputs that
        another input switches on; None for inputs that always apply.
    """
    path = canonical_binding(binding)
    if path in _ACTIVE_INPUTS:
        return None
    for prefixes, reason in CONDITIONAL_INPUTS:
        if any(path == prefix or (prefix.endswith(".") and path.startswith(prefix)) for prefix in prefixes):
            return reason
    return None


# A scalar that Core ignores while a more detailed input is set. Setting the scalar
# for the whole building replaces the detailed input, unless the study sets both.
SHADOWED_BY = {
    "operation.occupant_activity_w": "operation.occupant_activity_schedule",
    "operation.equipment_heat_fraction": "operation.equipment_heat_fraction_schedule",
}


def canonical_binding(binding):
    """Return one physical identity for a supported spelling or alias."""
    return SAVED_NAMES.get(binding, binding)


def serialize_binding(binding, value):
    """Use owner lossless serializers for catalogue objects, not summary views."""
    from collections.abc import Mapping
    from .records import json_value

    if not isinstance(value, Mapping):
        if canonical_binding(binding) == "envelope.archetype":
            from epsm_data.catalogue import archetype_to_dict

            return archetype_to_dict(value)
        if canonical_binding(binding) == "envelope.construction_set":
            from epsm_data.catalogue import construction_set_to_dict

            return construction_set_to_dict(value)
    return json_value(value)


def native_unit(binding):
    """Describe owner-named units; this adapter never converts scientific values."""
    path = canonical_binding(binding)
    if path == "envelope.element_u_value":
        return "W/(m2 K)"
    if path in {"operation.heating_setpoint", "operation.cooling_setpoint"}:
        return "degC"
    if any(
        path.startswith(prefix + ".")
        and path.rsplit(".", 1)[-1] in {"values", "weekday_values", "annual_values"}
        for prefix in ("operation.heating_setpoint", "operation.cooling_setpoint")
    ):
        return "degC"
    for suffix, unit in (
        ("_w_m2k", "W/(m2 K)"),
        ("_w_mk", "W/(m K)"),
        ("_j_kgk", "J/(kg K)"),
        ("_kg_m3", "kg/m3"),
        ("_l_s_m2", "L/(s m2)"),
        ("_w_per_l_s", "W/(L/s)"),
        ("_kwh_m2_year", "kWh/(m2 year)"),
        ("_w_m2", "W/m2"),
        ("_per_m2", "1/m2"),
        ("_ach", "1/h"),
        ("_deg", "deg"),
        ("_m2", "m2"),
        ("_kw", "kW"),
        ("_w", "W"),
        ("_c", "degC"),
        ("_m", "m"),
    ):
        if path.endswith(suffix):
            return unit
    if path in {
        "facade.default_wwr",
        "geometry.storeys",
        "thermal_bridge_uplift_fraction",
    } or any(
        marker in path
        for marker in ("fraction", "effectiveness", "efficiency", "coefficient", "shgc")
    ):
        return "1"
    return "native"


def validate_selector(selector, *, binding=None):
    """Reject ambiguous/unsupported selectors before any physical assignment."""
    if not isinstance(selector, dict) or set(selector) - {
        "subjects",
        "groups",
        "facades",
        "storeys",
        "elements",
        "component",
        "layer",
        "min_thickness_m",
        "max_thickness_m",
    }:
        raise ValueError(
            "Unknown selector; use subjects/groups, facade/storeys, or an explicit insulation layer"
        )
    physical = {"elements", "component", "layer", "min_thickness_m", "max_thickness_m"}
    if binding is not None and physical & selector.keys() and canonical_binding(binding) != "envelope.element_u_value":
        raise ValueError("Physical insulation selectors require envelope.element_u_value")
    for name, values in selector.items():
        if name == "component":
            if not isinstance(values, str) or not values.strip():
                raise ValueError("Component selector requires a nonempty name")
            continue
        if name == "layer":
            if type(values) is not int or values < 0:
                raise ValueError("Layer selector requires a nonnegative integer index")
            continue
        if name in {"min_thickness_m", "max_thickness_m"}:
            if isinstance(values, bool) or not isinstance(values, (int, float)) or not math.isfinite(values) or values <= 0:
                raise ValueError("Thickness selector bounds must be positive finite metres")
            continue
        if not isinstance(values, (list, tuple)) or not values:
            raise ValueError(f"Selector {name} requires a nonempty list")
        if name == "storeys":
            if any(type(value) is not int or value < 0 for value in values):
                raise ValueError("Storey selectors require nonnegative integer indices")
        elif any(not isinstance(value, str) or not value.strip() for value in values):
            raise ValueError(f"Selector {name} requires nonempty identifiers")
        if len(set(values)) != len(values):
            raise ValueError(f"Selector {name} contains duplicate identifiers")


def _facade_override_field(path):
    if not path.startswith("facade."):
        return None
    field = path.split(".")[1]
    return (
        "wwr"
        if field == "default_wwr"
        else field
        if field in {"glazing", "layout", "reveal_depth_m", "overhang"}
        else None
    )


_WINDOW_FIELDS = {
    "u_value_w_m2k": "u_value",
    "solar_heat_gain_coefficient": "shgc",
    "visible_transmittance": "vt",
}


def _apply_facade_wide(facade_data, updates):
    """Make building-wide facade values hold on every facade.

    A whole value (``facade.default_wwr``, ``facade.glazing``) clears that field in
    the per-facade overrides, so it is inherited everywhere. A leaf value
    (``facade.glazing.u_value_w_m2k``) is also written into each override that sets
    the field, keeping the override's other properties. Overrides left with no
    value are dropped.
    """
    overrides = facade_data.get("overrides") or []
    for field, tail, value in updates:
        for override in overrides:
            if override.get(field) is None:
                continue
            if tail:
                _patch(override[field], tail, value)
            else:
                override[field] = None
    facade_data["overrides"] = [
        override
        for override in overrides
        if any(value is not None for key, value in override.items() if key not in {"facade_id", "storey"})
    ]


def _windows_with_glazing(elements, updates):
    """Return elements with glazing bindings applied to the selected physical windows.

    Core takes window performance from each window element's construction, not
    from ``facade.glazing``. Building-wide updates apply first, then facade and
    storey selections, so the more specific value wins.
    """
    from epsm_data.domain import WindowElement

    result = []
    for element in elements:
        construction = getattr(element, "construction", None)
        if not isinstance(construction, WindowElement):
            result.append(element)
            continue
        for _, facades, storeys, tail, value in sorted(updates, key=lambda item: item[0]):
            if facades is not None and (
                element.facade_id not in facades or (storeys is not None and element.storey not in storeys)
            ):
                continue
            if tail:
                changes = {_WINDOW_FIELDS[tail[0]]: value}
            else:
                glazing = value.model_dump() if hasattr(value, "model_dump") else dict(value)
                changes = {_WINDOW_FIELDS[name]: glazing[name] for name in _WINDOW_FIELDS if name in glazing}
            construction = construction.with_changes(**changes)
        result.append(element.with_changes(construction=construction) if construction is not element.construction else element)
    return result


def _models():
    from epsm_core.building import OperationProfile
    from epsm_core.specs import AirflowSpec, ContextSpec, DeliverySpec, FacadeSpec, FoundationSpec, GeometrySpec, GroundTemperatureSpec, RenewablesSpec

    return {
        "geometry": GeometrySpec,
        "facade": FacadeSpec,
        "context": ContextSpec,
        "operation": OperationProfile,
        "hvac.airflow": AirflowSpec,
        "hvac.delivery": DeliverySpec,
        "hvac.renewables": RenewablesSpec,
        "foundation": FoundationSpec,
        "ground_temperature": GroundTemperatureSpec,
    }


def capabilities():
    """Return detached owner schemas, useful descriptions and supported bindings.

    This reads no files or services and starts no engine. Per-case engine
    applicability is checked separately using the selected model and settings.
    Only current binding names are listed; former names in saved study files are
    still read (see ``SAVED_NAMES``).
    """
    return {name: entry for name, entry in registry().items() if name not in SAVED_NAMES}


def registry():
    """Return every binding a saved study file may name, former names included."""
    result = {}
    for prefix, model in _models().items():
        schema = model.model_json_schema()
        definitions = schema.get("$defs", {})

        def walk(path, node, depth=0, definitions=definitions):
            if depth > 6:
                return
            value_schema = deepcopy(node)
            if (
                definitions
                and "$defs" not in value_schema
                and "#/$defs/" in json.dumps(node)
            ):
                value_schema["$defs"] = deepcopy(definitions)
            result[path] = {
                "status": "supported",
                "owner": "epsm_core",
                "schema": value_schema,
                "title": node.get("title", path),
            }
            if "$ref" in node:
                node = definitions.get(node["$ref"].rsplit("/", 1)[-1], {})
            for child in node.get("anyOf", []):
                if "$ref" in child:
                    node = definitions.get(child["$ref"].rsplit("/", 1)[-1], {})
                    break
            for name, child in node.get("properties", {}).items():
                walk(path + "." + name, child, depth + 1)

        walk(prefix, schema)
    for name in (
        "geometry.storeys",
        "geometry.storey_height_m",
        "geometry.total_height_m",
        "geometry.footprint_area_m2",
    ):
        result[name] = {
            "status": "supported",
            "owner": "epsm_core",
            "schema": {
                "type": "integer" if name.endswith("storeys") else "number",
                "exclusiveMinimum": 0,
            },
        }
    for name in (
        "thermal_bridge_uplift_fraction",
        "load_reference_area_m2",
        "load_reference_area_policy",
    ):
        result[name] = {"status": "supported", "owner": "epsm_core", "schema": {}}
    from epsm_core.specs import UnconditionedExchangeSpec, ZoneUseSpec
    from pydantic import TypeAdapter

    for name, model in (
        ("zone_uses", ZoneUseSpec),
        ("unconditioned_exchange", UnconditionedExchangeSpec),
    ):
        result[name] = {
            "status": "supported",
            "owner": "epsm_core",
            "schema": TypeAdapter(list[model]).json_schema(),
        }
    for name, target in SAVED_NAMES.items():
        result[name] = {**deepcopy(result[target]), "binding": target}
    for name, reason in PLANNED.items():
        result[name] = {
            "status": "unsupported",
            "owner": "epsm_core" if not name.startswith("weather") else "smhi2epw",
            "reason": reason,
        }
    for name in REPLACED:
        result[name] = _replacement(name, result)
    for name, entry in result.items():
        condition = input_condition(entry.get("binding", name))
        if entry["status"] == "supported" and condition:
            entry["condition"] = condition
    result["envelope.archetype"] = {
        "status": "supported",
        "owner": "epsm",
        "schema": {"type": "object"},
    }
    result["envelope.construction_set"] = {
        "status": "supported",
        "owner": "epsm_data",
        "schema": {"type": "object"},
    }
    from epsm_core import Building

    result["envelope.element_u_value"] = {
        "title": "Opaque construction U-value target",
        "status": "supported" if hasattr(Building, "assign_element_u_value") else "unsupported",
        "owner": "epsm_core",
        "schema": {"type": "number", "exclusiveMinimum": 0},
        "description": "Adjust an explicit physical insulation layer; Core nominal U uses 0.17 m2 K/W films. This authors an assumption, not a renovation.",
        "reason": "Install Core with physical element insulation authoring to use this input.",
        "selector_schema": {"type": "object", "properties": {
            "elements": {"type": "array", "items": {"type": "string"}, "minItems": 1},
            "component": {"type": "string", "minLength": 1},
            "layer": {"type": "integer", "minimum": 0},
            "min_thickness_m": {"type": "number", "exclusiveMinimum": 0},
            "max_thickness_m": {"type": "number", "exclusiveMinimum": 0},
        }, "required": ["elements", "component", "layer"]},
    }
    result["context.synthetic"] = {
        "title": "Generated surroundings",
        "status": "supported", "owner": "epsm_core",
        "schema": SyntheticContextRequest.model_json_schema(),
        "description": "Generate context after geometry changes. Replaces current context unless retain_existing is selected.",
        "examples": [{"preset": name, "seed": 0, "radius_m": 100} for name in ("rural", "urban_lowrise_dense", "urban_highrise_dense")],
    }
    result["geometry.footprint_area_m2"].update(
        title="Footprint area",
        description="Scale one building part while preserving footprint shape and floor elevations. This is not the reference floor area used for loads.",
    )
    for name, entry in result.items():
        if entry["status"] == "supported":
            entry["selectors"] = ["subjects", "groups"] + (
                ["facades", "storeys"]
                if _facade_override_field(canonical_binding(name))
                else []
            )
            entry["unit"] = native_unit(name)
            if name == "envelope.element_u_value":
                entry["selectors"].extend(["elements", "component", "layer", "min_thickness_m", "max_thickness_m"])
    return result


def read_binding(building, binding):
    """Inspect an inherited physical field for a declarative condition, without I/O."""
    path = canonical_binding(binding)
    if path == "context.synthetic":
        raise ValueError("Conditions require retained physical fields, not context generation requests")
    if path in {
        "geometry.storeys",
        "geometry.storey_height_m",
        "geometry.total_height_m",
        "geometry.footprint_area_m2",
    }:
        if building.geometry is None or len(building.geometry.parts) != 1:
            raise ValueError("Dimension conditions require one explicit building part")
        part = building.geometry.parts[0]
        if path.endswith("footprint_area_m2"):
            return part.footprint.area_m2
        if path.endswith("storeys"):
            return part.floors
        if path.endswith("total_height_m"):
            return part.storey_elevations_m[-1]
        heights = [
            right - left
            for left, right in zip(
                part.storey_elevations_m, part.storey_elevations_m[1:]
            )
        ]
        if not all(math.isclose(value, heights[0]) for value in heights):
            raise ValueError(
                "A nonuniform building has no single inherited storey height"
            )
        return heights[0]
    root, *tail = path.split(".")
    if root == "envelope":
        raise ValueError(
            "Conditions need physical input fields, not catalogue application commands"
        )
    value = getattr(building, root, None)
    if value is None:
        return None
    if tail:
        value = (
            value.to_dict()
            if hasattr(value, "to_dict")
            else value.model_dump(mode="json")
        )
        for field in tail:
            if not isinstance(value, dict) or field not in value:
                return None
            value = value[field]
    if path in {"operation.heating_setpoint", "operation.cooling_setpoint"}:
        from epsm_core.specs import ScheduleSpec

        schedule = ScheduleSpec.model_validate(value)
        if len(set(schedule.all_values)) == 1:
            return schedule.all_values[0]
    return deepcopy(value)


def _patch(mapping, path, value):
    if len(path) == 1:
        mapping[path[0]] = value
    else:
        child = mapping.get(path[0])
        if child is None:
            child = {}
            mapping[path[0]] = child
        if not isinstance(child, dict):
            raise ValueError("Binding traverses a non-object field")
        _patch(child, path[1:], value)


def apply_bindings(building, values, *, selectors=None):
    """Return an independently authored Building using public owner validation.

    Parameters
    ----------
    building : epsm.Building or epsm_core.Building
        Source model, preserved unchanged including its earlier results.
    values : mapping
        Registered binding IDs to concrete values in their physical units.
    selectors : mapping, optional
        Per-binding facade/storey selectors. Other physical selectors are rejected
        until a corresponding public assignment operation exists.
    """
    from epsm_core.building import HVACSystem, OperationProfile
    from epsm_core.specs import FacadeOverride, ScheduleSpec

    known = registry()
    candidate = type(building).from_dict(building.to_dict())
    paths = [canonical_binding(binding) for binding in values]
    context_fields = {path for path in paths if path == "context" or (
        path.startswith("context.") and path != "context.synthetic")}
    if "context.synthetic" in paths and context_fields:
        request = values["context.synthetic"]
        if context_fields not in ({"context"}, {"context.buildings"}) or not isinstance(request, dict) or request.get("retain_existing") is not True:
            raise ValueError(
                "Conflicting context selectors: synthetic generation replaces context; "
                "use retain_existing=True with context or context.buildings. "
                "Include other context settings in a complete context record."
            )
    if len(set(paths)) != len(paths):
        raise ValueError("Duplicate physical binding aliases")
    if any(
        right.startswith(left + ".")
        for left in paths
        for right in paths
        if left != right
        and (left, right) != ("context", "context.synthetic")
    ):
        raise ValueError(
            "Conflicting whole-object and leaf bindings; apply fixed inputs before variations"
        )
    roots, geometry_dimensions, scalar = {}, {}, {}
    # Building-wide facade values must also reach per-facade overrides, and glazing
    # must reach the physical window elements, which Core reads in their place.
    facade_wide, glazing_updates = [], []
    context_request = None
    insulation_request = None
    # Declarative dictionaries have no operation order. Apply selected catalogue
    # assumptions first, then construction overrides and explicit physical fields.
    priority = {"envelope.archetype": 0, "envelope.construction_set": 1}
    for binding in sorted(
        values,
        key=lambda key: (
            priority.get(canonical_binding(key), 2),
            canonical_binding(key),
        ),
    ):
        value = values[binding]
        if binding not in known:
            raise ValueError(f"Unknown physical binding: {binding}")
        if known[binding]["status"] != "supported":
            raise ValueError(
                f"Unsupported binding {binding}: {known[binding]['reason']}"
            )
        path = canonical_binding(binding)
        selection = (selectors or {}).get(binding, {})
        validate_selector(selection, binding=binding)
        if path == "context.synthetic":
            context_request = SyntheticContextRequest.model_validate(value)
            continue
        if path == "envelope.element_u_value":
            if not {"elements", "component", "layer"} <= selection.keys():
                raise ValueError("U-value target requires elements, component and layer selectors")
            if {"facades", "storeys"} & selection.keys():
                raise ValueError("U-value targets use physical elements, not facade/storey selectors")
            insulation_request = (value, selection)
            continue
        if selection and (selection.get("facades") or selection.get("storeys")):
            field = _facade_override_field(path)
            if field is None:
                raise ValueError("Facade selectors are not supported for this binding")
            if not selection.get("facades"):
                raise ValueError(
                    "A storey override requires explicit facade identifiers"
                )
            if candidate.facade is None or candidate.geometry is None:
                raise ValueError(
                    "Facade selectors require supplied geometry and facade inputs"
                )
            if field == "glazing":
                glazing_updates.append(
                    (1, set(selection["facades"]), set(selection.get("storeys") or []) or None,
                     path.split(".")[2:], value)
                )
            catalog = {
                facade.facade_id: facade for facade in candidate.geometry.facades()
            }
            facade_data = roots.setdefault(
                "facade", candidate.facade.model_dump(mode="json")
            )
            overrides = facade_data.setdefault("overrides", [])
            for facade in selection["facades"]:
                if facade not in catalog:
                    raise ValueError(f"Unknown facade selector: {facade}")
                for storey in selection.get("storeys", [None]):
                    if storey is not None and storey not in catalog[facade].storeys:
                        raise ValueError(f"Unknown storey {storey} for facade {facade}")
                    found = next(
                        (
                            x
                            for x in overrides
                            if x["facade_id"] == facade and x.get("storey") == storey
                        ),
                        None,
                    )
                    if found is None:
                        found = {"facade_id": facade, "storey": storey}
                        overrides.append(found)
                    tail = path.split(".")[2:]
                    if tail:
                        if found.get(field) is None:
                            from epsm_core.specs import FacadeSpec

                            inherited = FacadeSpec.model_validate(
                                facade_data
                            ).value_for(field, facade, storey)
                            found[field] = inherited.model_dump(mode="json")
                        _patch(found[field], tail, value)
                    else:
                        found[field] = value
                    FacadeOverride.model_validate(found)
            continue
        if path in {
            "geometry.storeys",
            "geometry.storey_height_m",
            "geometry.total_height_m",
            "geometry.footprint_area_m2",
        }:
            geometry_dimensions[path.split(".")[-1]] = value
            continue
        if path == "envelope.archetype":
            from epsm_data.catalogue import archetype_from_dict

            candidate.apply_archetype(archetype_from_dict(value))
            continue
        if path == "envelope.construction_set":
            from epsm_data.catalogue import construction_set_from_dict

            candidate.assign_inputs(construction_set=construction_set_from_dict(value))
            continue
        root, *tail = path.split(".")
        field = _facade_override_field(path)
        if field is not None:
            facade_wide.append((field, path.split(".")[2:], value))
            if field == "glazing":
                glazing_updates.append((0, None, None, path.split(".")[2:], value))
        if not tail:
            scalar[root] = value
            continue
        if root not in roots:
            current = getattr(candidate, root)
            if current is None:
                raise ValueError(f"Supply {root} before applying a leaf binding")
            roots[root] = (
                current.to_dict() if root == "hvac" else current.model_dump(mode="json")
            )
        if (
            root == "operation"
            and tail in (["heating_setpoint"], ["cooling_setpoint"])
            and isinstance(value, (int, float))
        ):
            value = ScheduleSpec.constant(value).model_dump(mode="json")
        _patch(roots[root], tail, value)
    if geometry_dimensions:
        from epsm_core.specs import GeometrySpec

        geometry = (
            GeometrySpec.model_validate(roots["geometry"])
            if "geometry" in roots
            else candidate.geometry
        )
        if geometry is None or len(geometry.parts) != 1:
            raise ValueError("Dimension shortcuts require one explicit building part")
        if (
            "total_height_m" in geometry_dimensions
            and "storey_height_m" in geometry_dimensions
        ):
            raise ValueError("Choose total height or storey height as authoritative")
        part = geometry.parts[0]
        floors = geometry_dimensions.get("storeys", part.floors)
        if isinstance(floors, bool) or int(floors) != floors or floors < 1:
            raise ValueError("storeys must be a positive integer")
        changes_height = any(key in geometry_dimensions for key in ("storeys", "storey_height_m", "total_height_m"))
        if changes_height and (
            "storey_height_m" not in geometry_dimensions
            and "total_height_m" not in geometry_dimensions
        ):
            read_binding(candidate, "geometry.storey_height_m")
        height = geometry_dimensions.get(
            "storey_height_m", part.storey_elevations_m[-1] / part.floors
        )
        if "total_height_m" in geometry_dimensions:
            height = geometry_dimensions["total_height_m"] / floors
        newpart = part.updated(
            storey_elevations_m=tuple(i * height for i in range(int(floors) + 1))
            if changes_height else part.storey_elevations_m,
            footprint=part.footprint.scaled_to_area(geometry_dimensions["footprint_area_m2"])
            if "footprint_area_m2" in geometry_dimensions else part.footprint,
        )
        roots["geometry"] = geometry.updated(parts=(newpart,)).model_dump(mode="json")
    if facade_wide and "facade" in roots:
        _apply_facade_wide(roots["facade"], facade_wide)
    roof_wide = [path.split(".")[2:] for path in paths if path == "geometry.roof" or path.startswith("geometry.roof.")]
    if roof_wide and "geometry" in roots:
        # Each building part may carry its own roof, which shadows geometry.roof.
        values_by_path = {canonical_binding(key): value for key, value in values.items()}
        for part in roots["geometry"].get("parts", []):
            if part.get("roof") is None:
                continue
            for tail in roof_wide:
                if tail:
                    _patch(part["roof"], tail, values_by_path["geometry.roof." + ".".join(tail)])
                else:
                    part["roof"] = None
    for scalar_path, detailed in SHADOWED_BY.items():
        root, field = scalar_path.split(".", 1)
        if scalar_path in paths and detailed not in paths and root in roots:
            roots[root][detailed.split(".", 1)[1]] = None
    for root in ("geometry", "facade", "context", "foundation", "ground_temperature"):
        if root in roots:
            setattr(candidate, root, roots[root])
        if root in scalar:
            setattr(candidate, root, scalar.pop(root))
    assignments = {}
    if "hvac" in roots:
        assignments["hvac"] = HVACSystem(**roots["hvac"])
    if "operation" in roots:
        assignments["operation"] = OperationProfile.model_validate(roots["operation"])
    if "operation" in scalar:
        assignments["operation"] = OperationProfile.model_validate(
            scalar.pop("operation")
        )
    if assignments:
        candidate.assign_inputs(**assignments)
    for root, value in scalar.items():
        setattr(candidate, root, value)
    if glazing_updates:
        candidate.elements = _windows_with_glazing(candidate.elements, glazing_updates)
    if insulation_request is not None:
        target, selection = insulation_request
        options = {key: selection[key] for key in ("min_thickness_m", "max_thickness_m") if key in selection}
        candidate.assign_element_u_value(
            target, element_ids=selection["elements"], component_name=selection["component"],
            layer_index=selection["layer"], **options,
        )
    if context_request is not None:
        from epsm_core.context import synthetic_context

        options = context_request.model_dump(exclude_none=True)
        retain = options.pop("retain_existing")
        if candidate.geometry is None:
            raise ValueError("Synthetic context requires resolved building geometry")
        candidate.context = synthetic_context(candidate.geometry, **options,
            existing=candidate.context if retain else None)
    return candidate


_FACADE_VALUES = ("wwr", "glazing", "layout", "reveal_depth_m", "overhang")


def effective_physical_hash(building, weather):
    """Hash the physical inputs a simulation actually uses, after overrides.

    Parameters
    ----------
    building : epsm.Building or epsm_core.Building
        Complete authoring model.
    weather : epsm_core.Weather
        Resolved weather; its file is identified by checksum and not read.

    Returns
    -------
    str
        SHA-256 hexadecimal digest of Core's physical input identity, with the
        facade replaced by what Core resolves from it: each window's polygon and
        glazing, and each shading surface.

    Notes
    -----
    Core's ``BuildingSpec.physical_hash`` includes facade defaults even where
    per-facade overrides or window elements shadow them, and layout controls that
    the selected layout mode does not read. A change to those changes that hash
    but not the model; it does not change this one. Geometry is resolved with
    Core's public pipeline; no engine is started.
    """
    import hashlib

    from epsm_core.pipeline import resolve_geometry

    spec = building.to_spec(weather)
    data = spec.physical_dict()
    facade = {
        key: value
        for key, value in data.pop("facade").items()
        if key not in {"default_wwr", "overrides", "measured_windows", *_FACADE_VALUES}
    }
    resolved = resolve_geometry(spec)

    def rounded(points):
        return [[round(float(c), 6) for c in point] for point in points]

    windows = []
    for opening in resolved.openings:
        meta = opening.metadata
        glazing = spec.facade.value_for("glazing", meta.get("facade_id"), meta.get("storey"))
        windows.append([meta.get("facade_id"), meta.get("storey"), rounded(opening.vertices),
                        glazing.model_dump(mode="json")])
    shading = [rounded(getattr(item, "vertices", ())) or repr(item) for item in resolved.shading or ()]
    data["facade"] = {**facade, "windows": sorted(windows, key=json.dumps), "shading": sorted(shading, key=json.dumps)}
    text = json.dumps(data, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode()).hexdigest()
