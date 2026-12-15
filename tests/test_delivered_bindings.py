"""Inputs Core and smhi2epw now provide: supported, and they change the model (#46)."""

from importlib.resources import files

import numpy as np
import pandas as pd
import pytest

epsm = pytest.importorskip("epsm")
from epsm_workflows import WorkflowSpec
from epsm_workflows.bindings import (
    REPLACED,
    _conditioned_attic_available,
    _tmy_generation_available,
    apply_bindings,
    capabilities,
    effective_physical_hash,
)

needs_core = pytest.mark.skipif(
    "geometry.facade_offset_m" not in capabilities()
    or not _conditioned_attic_available(),
    reason="needs epsm_core 0.11 (measured windows, offsets, conditioned attics)",
)
needs_tmy = pytest.mark.skipif(
    not _tmy_generation_available(), reason="needs smhi2epw 1.4 (compile_tmy)"
)


@pytest.fixture(scope="module")
def weather():
    pytest.importorskip("epsm_rc")
    return pytest.importorskip("epsm_core").Weather.from_epw(files("epsm_rc") / "data/epw/goteborg.epw")


@pytest.fixture(scope="module")
def building():
    return epsm.Building(preset="illustrative-reference")


def test_once_planned_names_point_to_what_replaced_them():
    options = capabilities()
    for name, (target, release) in REPLACED.items():
        entry = options[name]
        assert entry["status"] == "unsupported"
        if "replaced_by" in entry:
            assert entry["replaced_by"] == target
            assert entry["reason"].startswith("Use ")
        else:
            assert release in entry["reason"]
    assert options["geometry.detailed_zoning"]["status"] == "unsupported"


@needs_core
@pytest.mark.parametrize(
    "binding, value",
    [
        ("geometry.facade_offset_m", 0.3),
        ("geometry.wall_offset_m", 0.2),
        (
            "geometry.roof",
            {"shape": "gable", "pitch_deg": 30, "topology": "conditioned_attic"},
        ),
        ("facade.measured_windows", "first-facade"),
    ],
)
def test_delivered_core_inputs_change_the_model(building, weather, binding, value):
    assert capabilities()[binding]["status"] == "supported"
    if value == "first-facade":
        facade = building.to_spec(weather).geometry.facades()[0].facade_id
        value = [
            {
                "facade_id": facade,
                "storey": 0,
                "vertices": [[1.0, 0.9], [2.2, 0.9], [2.2, 2.1], [1.0, 2.1]],
            }
        ]
    changed = apply_bindings(building, {binding: value})
    assert effective_physical_hash(changed, weather) != effective_physical_hash(
        building, weather
    )
    changed.to_spec(weather)  # Core accepts the authored model


@needs_core
def test_a_study_names_the_replacement_for_a_once_planned_input(weather):
    document = {
        "format": "epsm-workflow/1",
        "template": "lhs",
        "sampling": {"method": "explicit"},
        "subjects": [
            {
                "id": "b1",
                "source": {
                    "kind": "drawn",
                    "footprint": {"exterior": [[0, 0], [12, 0], [12, 9], [0, 9]]},
                    "geometry": {"storeys": 2, "storey_height_m": 2.7},
                },
            }
        ],
        "weather": [
            {"id": "gbg", "request": {"kind": "epw", "path": str(weather.path)}}
        ],
        "engines": ["energyplus"],
    }
    spec = WorkflowSpec.from_dict(document).set("facade.facade_offset", 0.3)
    issues = spec.check(cases=False)["diagnostics"]
    assert any("Use geometry.facade_offset_m" in str(issue) for issue in issues)


def _amy(folder, year, offset):
    """A synthetic measured year, shifted by ``offset`` degrees."""
    from smhi2epw.export import build_header, expected_rows, write_epw

    count = expected_rows(year)
    index = pd.date_range(f"{year}-01-01 01:00", periods=count, freq="h")
    hour = np.arange(count) * 2.0 * np.pi / 24.0
    day = np.arange(count) // 24
    swing = np.sin(day * 2.0 * np.pi / 9.0)
    dry = (
        6.0 - 8.0 * np.cos(np.arange(count) * 2.0 * np.pi / count) + 3 * swing + offset
    )
    sun = np.clip(np.sin(hour), 0.0, None)
    frame = pd.DataFrame(
        {
            "dry_bulb": dry,
            "dew_point": dry - 4.0,
            "relative_humidity": np.clip(75.0 - 2.0 * offset + 5.0 * swing, 1, 100),
            "pressure": 101325.0,
            "etrh": 500.0,
            "etrn": 1367.0,
            "horizontal_ir": 300.0,
            "ghi": sun * (300.0 + 20.0 * offset + 50.0 * swing),
            "dni": sun * 400.0,
            "dhi": sun * 100.0,
            "wind_direction": 180.0,
            "wind_speed": 4.0,
            "sky_cover": 5.0,
        },
        index=index,
    )
    header = build_header(
        "Gothenburg", "VG", "SWE", "999999", 57.7156, 11.9924, 1.0, 3.0, year, 71420
    )
    path = folder / f"amy_{year}.epw"
    write_epw(str(path), header, frame, year)
    return path


@needs_tmy
def test_typical_year_is_generated_with_its_month_choices(tmp_path):
    years = tmp_path / "years"
    years.mkdir()
    paths = [
        str(_amy(years, 2010 + i, offset))
        for i, offset in enumerate(np.linspace(-2, 2, 10))
    ]
    document = {
        "format": "epsm-workflow/1",
        "template": "lhs",
        "sampling": {"method": "explicit"},
        "subjects": [
            {
                "id": "b1",
                "source": {
                    "kind": "drawn",
                    "footprint": {"exterior": [[0, 0], [12, 0], [12, 9], [0, 9]]},
                    "geometry": {"storeys": 2, "storey_height_m": 2.7},
                },
            }
        ],
        "weather": [
            {"id": "tmy", "request": {"kind": "tmy_generation", "epw_paths": paths}}
        ],
        "engines": ["energyplus"],
    }
    spec = WorkflowSpec.from_dict(document)
    with pytest.raises(ValueError, match="output directory"):
        WorkflowSpec.from_dict(document).resolve_inputs()
    resolved = spec.resolve_inputs(directory=tmp_path / "inputs")
    (row,) = resolved.to_dict()["weather"]
    assert row["metadata"]["classification"] == "tmy"
    assert row["metadata"]["source_years"] == list(range(2010, 2020))
    provenance = row["weather"]["provenance"]
    assert set(provenance["months"]) == {str(month) for month in range(1, 13)}
    assert len(provenance["sources"]) == 10
    with pytest.raises(FileExistsError):
        WorkflowSpec.from_dict(document).resolve_inputs(directory=tmp_path / "inputs")
