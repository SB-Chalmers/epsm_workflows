"""Study inputs must change the model they are applied to (#66)."""

from importlib.resources import files

import pytest
from epsm_data.domain import BuildingElement as Role

epsm = pytest.importorskip("epsm")
Building, Weather = epsm.Building, pytest.importorskip("epsm_core").Weather

from epsm_workflows import WorkflowSpec
from epsm_workflows.bindings import apply_bindings, effective_physical_hash


@pytest.fixture(scope="module")
def weather():
    pytest.importorskip("epsm_rc")
    return Weather.from_epw(files("epsm_rc") / "data/epw/goteborg.epw")


@pytest.fixture(scope="module")
def drawn(tmp_path_factory, weather):
    """A drawn 1968 multi-family building assembled with the ubem_v1 record policy."""
    pytest.importorskip("epsm.record_assembly")
    pytest.importorskip("epsm_db")
    document = {
        "format": "epsm-workflow/1",
        "template": "lhs",
        "sampling": {"method": "explicit"},
        "subjects": [{"id": "b1", "source": {
            "kind": "drawn",
            "footprint": {"exterior": [[0, 0], [20, 0], [20, 12], [0, 12]]},
            "geometry": {"storeys": 4, "storey_height_m": 3},
            "model": {"type": "multi_family", "construction_year": 1968, "heating": "district_heat"},
        }}],
        "weather": [{"id": "gbg", "request": {"kind": "epw", "path": str(weather.path)}}],
        "engines": ["energyplus"],
    }
    spec = WorkflowSpec.from_dict(document).resolve_inputs(directory=tmp_path_factory.mktemp("drawn"))
    return spec, Building.from_dict(spec.to_dict()["subjects"][0]["building"])


def _windows(building):
    return [e for e in building.elements if e.role == Role.WINDOW]


def test_record_assembly_shadows_the_facade_defaults(drawn):
    _, building = drawn
    assert building.facade.overrides and all(o.wwr is not None for o in building.facade.overrides)
    assert _windows(building)


def test_window_u_value_reaches_the_windows_of_a_drawn_building(drawn, weather):
    _, building = drawn
    reference = effective_physical_hash(building, weather)
    changed = apply_bindings(building, {"facade.glazing.u_value_w_m2k": 0.8})
    assert {e.construction.u_value for e in _windows(changed)} == {0.8}
    assert {e.construction.shgc for e in _windows(changed)} == {e.construction.shgc for e in _windows(building)}
    assert effective_physical_hash(changed, weather) != reference
    spec = changed.to_spec(weather)
    assert {spec.facade.value_for("glazing", o.facade_id, o.storey).u_value_w_m2k
            for o in spec.facade.overrides} == {0.8}


def test_wwr_reaches_every_facade_of_a_drawn_building(drawn, weather):
    _, building = drawn
    changed = apply_bindings(building, {"facade.default_wwr": 0.45})
    assert all(o.wwr is None for o in changed.facade.overrides)
    spec = changed.to_spec(weather)
    assert {spec.facade.value_for("wwr", f.facade_id) for f in spec.geometry.facades()} == {0.45}
    assert effective_physical_hash(changed, weather) != effective_physical_hash(building, weather)


def test_selected_facade_glazing_changes_only_that_facade(drawn):
    _, building = drawn
    facade = _windows(building)[0].facade_id
    changed = apply_bindings(building, {"facade.glazing.u_value_w_m2k": 0.9},
                             selectors={"facade.glazing.u_value_w_m2k": {"facades": [facade]}})
    for before, after in zip(_windows(building), _windows(changed)):
        expected = 0.9 if before.facade_id == facade else before.construction.u_value
        assert after.construction.u_value == expected


def test_shadowed_defaults_do_not_change_the_effective_hash(drawn, weather):
    _, building = drawn
    shadowed = Building.from_dict(building.to_dict())
    glazing = shadowed.facade.glazing.model_copy(update={"u_value_w_m2k": 0.8})
    shadowed.facade = shadowed.facade.updated(default_wwr=0.45, glazing=glazing)
    assert shadowed.to_spec(weather).physical_hash() != building.to_spec(weather).physical_hash()
    assert effective_physical_hash(shadowed, weather) == effective_physical_hash(building, weather)


def test_drawn_study_varies_u_value_and_wwr(drawn):
    spec, _ = drawn
    study = WorkflowSpec.from_dict(spec.to_dict())
    study.vary("facade.glazing.u_value_w_m2k", min=0.8, max=2.0)
    study.vary("facade.default_wwr", min=0.15, max=0.45)
    assert study.check(cases=False)["ready"], study.check(cases=False)["diagnostics"]


def test_a_parameter_that_changes_nothing_is_reported_and_refused(weather, tmp_path):
    building = Building(preset="illustrative-reference")
    study = WorkflowSpec.template(samples=2, seed=1)
    study.add_subject(building, id="teaching")
    study.add_weather(weather, id="weather")
    study.vary("hvac.airflow.topology", choices=[building.hvac.airflow.topology])
    report = study.check(cases=False)
    assert not report["ready"]
    assert [d["code"] for d in report["diagnostics"]] == ["ineffective_parameter"]
    assert report["diagnostics"][0]["field"] == "hvac.airflow.topology"
    with pytest.raises(ValueError, match="changes nothing"):
        study.prepare(tmp_path / "prepared")
