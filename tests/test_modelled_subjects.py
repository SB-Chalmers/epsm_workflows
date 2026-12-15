"""Drawn and synthetic subjects assembled with a model policy (#64)."""

import pytest
from pydantic import ValidationError

from epsm_workflows import WorkflowSpec

FOOTPRINT = {"exterior": [[0, 0], [20, 0], [20, 12], [0, 12]]}
MODEL = {"type": "multi_family", "construction_year": 1968, "heating": "district_heat"}


def _workflow(model=MODEL, geometry=None, weather=None):
    return {
        "format": "epsm-workflow/1",
        "template": "lhs",
        "sampling": {"method": "explicit"},
        "subjects": [
            {
                "id": "b1",
                "source": {
                    "kind": "drawn",
                    "footprint": FOOTPRINT,
                    "geometry": geometry or {"storeys": 4, "storey_height_m": 3},
                    "model": model,
                },
            }
        ],
        "weather": weather or [],
        "engines": ["energyplus"],
    }


def test_model_is_part_of_the_document():
    spec = WorkflowSpec.from_dict(_workflow())
    assert spec.to_dict()["subjects"][0]["source"]["model"] == {
        "policy": "ubem_v1",
        **MODEL,
        "renovation_state": None,
        "ventilation": None,
    }
    schema = WorkflowSpec.schema()
    assert "SubjectModel" in str(schema)


@pytest.mark.parametrize(
    "change",
    [{"heating": "wood"}, {"type": "garage"}, {"construction_year": 1500}, {"policy": "other"}],
)
def test_model_values_are_checked(change):
    with pytest.raises(ValidationError):
        WorkflowSpec.from_dict(_workflow({**MODEL, **change}))


def test_sources_without_model_are_unchanged():
    document = _workflow()
    del document["subjects"][0]["source"]["model"]
    assert WorkflowSpec.from_dict(document).to_dict()["subjects"][0]["source"]["model"] is None


def _resolve(tmp_path, **kwargs):
    pytest.importorskip("epsm.record_assembly")
    pytest.importorskip("epsm_db")
    from importlib.resources import files

    rc = pytest.importorskip("epsm_rc")
    del rc
    epw = str(files("epsm_rc") / "data/epw/goteborg.epw")
    weather = [{"id": "gbg", "request": {"kind": "epw", "path": epw}}]
    return WorkflowSpec.from_dict(_workflow(weather=weather, **kwargs)).resolve_inputs(directory=tmp_path)


def test_drawn_subject_becomes_a_complete_model(tmp_path):
    spec = _resolve(tmp_path)
    building = spec.to_dict()["subjects"][0]["building"]["building"]
    for section in ("construction_set", "facade", "hvac", "operation", "foundation"):
        assert building[section] is not None, section
    assert building["hvac"]["delivery"]["heating"]["carrier"] == "district_heat"
    assert not [d for d in spec.check(cases=False)["diagnostics"] if d["code"] == "unresolved_subject"]


def test_modelled_source_refuses_other_geometry(tmp_path):
    with pytest.raises(ValueError, match="takes only storeys and storey_height_m"):
        _resolve(tmp_path, geometry={"storeys": 2, "roof": {"shape": "gable"}})


def test_modelled_source_needs_weather():
    pytest.importorskip("epsm.record_assembly")
    pytest.importorskip("epsm_db")
    with pytest.raises(ValueError, match="needs resolved weather"):
        WorkflowSpec.from_dict(_workflow()).resolve_inputs()
