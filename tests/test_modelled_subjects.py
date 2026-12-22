"""Drawn and synthetic subjects assembled with a model policy (#64)."""

import pytest
from pydantic import ValidationError

from epsm_workflows import WorkflowSpec

FOOTPRINT = {"exterior": [[0, 0], [20, 0], [20, 12], [0, 12]]}
L_SHAPE = {"exterior": [[0, 0], [24, 0], [24, 10], [10, 10], [10, 18], [0, 18]]}
COURTYARD = {
    "exterior": [[0, 0], [30, 0], [30, 24], [0, 24]],
    "holes": [[[9, 7], [9, 17], [21, 17], [21, 7]]],
}
MODEL = {"type": "multi_family", "construction_year": 1968, "heating": "district_heat"}


def _workflow(model=MODEL, geometry=None, weather=None, footprint=FOOTPRINT):
    return {
        "format": "epsm-workflow/1",
        "template": "lhs",
        "sampling": {"method": "explicit"},
        "subjects": [
            {
                "id": "b1",
                "source": {
                    "kind": "drawn",
                    "footprint": footprint,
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
    with pytest.raises(ValueError, match="takes only storeys, storey_height_m and roof"):
        _resolve(tmp_path, geometry={"storeys": 2, "orientation_deg": 30})


def test_modelled_source_needs_weather():
    pytest.importorskip("epsm.record_assembly")
    pytest.importorskip("epsm_db")
    with pytest.raises(ValueError, match="needs resolved weather"):
        WorkflowSpec.from_dict(_workflow()).resolve_inputs()


def _roof_of(spec):
    building = spec.to_dict()["subjects"][0]["building"]["building"]
    roofs = [part["roof"] for part in building["geometry"]["parts"]]
    return building, roofs


def test_modelled_source_is_flat_without_a_roof(tmp_path):
    _, roofs = _roof_of(_resolve(tmp_path))
    assert {(roof["shape"], roof["topology"]) for roof in roofs} == {("flat", "compact")}


@pytest.mark.parametrize("footprint", [FOOTPRINT, L_SHAPE, COURTYARD], ids=["rectangle", "l", "courtyard"])
@pytest.mark.parametrize(
    "roof",
    [
        {"shape": "flat"},
        {"shape": "mono_pitch", "pitch_deg": 15, "direction_deg": 180},
        {"shape": "gable", "pitch_deg": 38},
        {"shape": "hip", "pitch_deg": 25},
    ],
    ids=lambda roof: roof["shape"],
)
def test_modelled_source_takes_the_authors_roof(tmp_path, footprint, roof):
    if roof["shape"] == "hip":
        pytest.importorskip("py_straight_skeleton")
    from epsm import Building

    spec = _resolve(
        tmp_path, footprint=footprint, geometry={"storeys": 2, "storey_height_m": 2.8, "roof": roof}
    )
    building, roofs = _roof_of(spec)
    topology = "compact" if roof["shape"] == "flat" else "cold_attic"
    for part_roof in roofs + [building["geometry"]["roof"]]:
        assert part_roof["shape"] == roof["shape"]
        assert part_roof["topology"] == topology
        assert part_roof["pitch_deg"] == roof.get("pitch_deg")
        assert part_roof["direction_deg"] == roof.get("direction_deg")
    # The physical elements follow the chosen roof, so the building is ready to run.
    model = Building.from_dict(spec.to_dict()["subjects"][0]["building"])
    assert model.check("rc").ready, model.check("rc")
    assert not [d for d in spec.check(cases=False)["diagnostics"] if d["code"] == "unresolved_subject"]


@pytest.mark.parametrize(
    "roof, message",
    [
        ("gable", "must be an object"),
        ({"shape": "dome"}, "not a valid roof"),
        ({"shape": "gable", "pitch_deg": 95}, "not a valid roof"),
    ],
)
def test_modelled_source_refuses_a_bad_roof(tmp_path, roof, message):
    with pytest.raises(ValueError, match=f"Subject b1: geometry.roof .*{message}"):
        _resolve(tmp_path, geometry={"storeys": 2, "roof": roof})
