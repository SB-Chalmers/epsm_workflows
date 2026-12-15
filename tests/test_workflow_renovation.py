# SPDX-License-Identifier: MIT
"""A workflow's renovation section runs packages through the portfolio route."""

from importlib.resources import files

import pytest

pytest.importorskip("epsm")
pytest.importorskip("epsm_rc")

import epsm_core
from epsm import Portfolio, RenovationPackage, StagedPackage
from epsm_rc.engine import DEFAULT_SETTINGS
from shapely.geometry import box

from epsm_workflows import WorkflowSpec
from epsm_workflows.execution import run_local
from epsm_workflows.portfolio import (
    PORTFOLIO_HANDLER,
    read_portfolio_results,
)

RENOVATION = {
    "packages": [
        {"kind": "standard", "package_id": "envelope"},
        {
            "kind": "staged",
            "name": "Walls now, heat pump later",
            "stages": [
                {
                    "year": 2027,
                    "package": {
                        "kind": "measures",
                        "name": "Walls",
                        "measures": ["insulate_wall.stone_wool_200"],
                    },
                },
                {
                    "year": 2035,
                    "package": {"kind": "standard", "package_id": "heat_pump"},
                },
            ],
        },
    ],
    "period_years": 30,
}


@pytest.fixture(scope="module")
def spec():
    weather = epsm_core.Weather.from_epw(files("epsm_rc") / "data/epw/goteborg.epw")
    house = Portfolio.from_archetypes(
        [
            {
                "footprint": box(0, 0, 12, 9),
                "category": "single_family",
                "construction_year": 1975,
                "storeys": 2,
                "storey_height_m": 2.7,
                "identifier": "house",
            }
        ],
        weather=weather,
    ).buildings[0]
    return WorkflowSpec.from_dict(
        {
            "format": "epsm-workflow/1",
            "template": "comparative",
            "subjects": [{"id": "house", "building": house.to_dict()}],
            "weather": [{"id": "goteborg", "weather": weather.to_dict()}],
            "engines": ["epsm_rc"],
            # Studio's RC settings: RC's own defaults, written out.
            "engine_settings": {"epsm_rc": {"settings": dict(DEFAULT_SETTINGS)}},
            "renovation": RENOVATION,
        }
    )


def test_the_section_is_in_the_schema_and_round_trips(spec):
    schema = WorkflowSpec.schema()
    assert "renovation" in schema["properties"]
    again = WorkflowSpec.from_dict(spec.to_dict())
    assert again.to_dict()["renovation"]["discount_rate"] == 0.03
    packages = spec.renovation_packages()
    assert (
        isinstance(packages[0], RenovationPackage)
        and packages[0].package_id == "envelope"
    )
    assert isinstance(packages[1], StagedPackage) and packages[1].years == (2027, 2035)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"packages": []}, "at least 1"),
        (
            {"packages": [{"kind": "standard", "package_id": "envelope"}] * 2},
            "its own name",
        ),
        (
            {
                "packages": [
                    {
                        "kind": "staged",
                        "name": "S",
                        "stages": [
                            {
                                "year": 2030,
                                "package": {"kind": "standard", "package_id": "a"},
                            },
                            {
                                "year": 2030,
                                "package": {"kind": "standard", "package_id": "b"},
                            },
                        ],
                    }
                ]
            },
            "must increase",
        ),
        ({"discount_rate": 0.5}, "less than or equal"),
    ],
)
def test_bad_sections_are_refused(spec, change, message):
    data = spec.to_dict()
    data["renovation"] = {**RENOVATION, **change}
    with pytest.raises(ValueError, match=message):
        WorkflowSpec.from_dict(data)


def test_varied_parameters_are_refused(spec):
    data = spec.to_dict()
    data["parameters"] = [
        {"binding": "operation.heating_setpoint_c", "min": 19, "max": 22}
    ]
    with pytest.raises(ValueError, match="compares packages"):
        WorkflowSpec.from_dict(data)


def test_prepare_and_run_give_portfolio_rows(spec, tmp_path):
    manifest = spec.prepare(tmp_path / "plan")
    assert manifest["handler"] == PORTFOLIO_HANDLER
    assert len(manifest["case_ids"]) == 1
    summary = run_local(tmp_path / "plan")
    assert summary.get("failed", 0) == 0, summary
    rows = read_portfolio_results(tmp_path / "plan").rows
    assert [(r["package"], r["stage"]) for r in rows] == [
        ("Baseline", 0),
        ("Envelope", 1),
        ("Walls now, heat pump later", 1),
        ("Walls now, heat pump later", 2),
    ]
    assert rows[3]["year"] == 2035
    assert {r["status"] for r in rows} == {"complete"}, [r["missing"] for r in rows]


def test_the_packages_are_the_candidates_of_a_comparative_workflow(spec):
    report = spec.check(cases=False)
    assert "missing_candidates" not in {
        issue["code"] for issue in report["diagnostics"]
    }


def test_a_study_written_as_studio_writes_it_equals_portfolio_evaluate(spec, tmp_path):
    """One house, one package, default settings: the same numbers by every route.

    Studio writes RC's default settings, 50 years and 3 % into the study and its
    worker calls ``prepare`` and the prepared executor, as here.
    """
    data = spec.to_dict()
    data["renovation"] = {
        "packages": [
            {"kind": "standard", "package_id": "envelope"},
            {"kind": "standard", "package_id": "heat_pump"},
        ],
        "period_years": 50,
        "discount_rate": 0.03,
    }
    study = WorkflowSpec.from_dict(data)
    study.prepare(tmp_path / "plan")
    assert run_local(tmp_path / "plan").get("failed", 0) == 0
    by_study = read_portfolio_results(tmp_path / "plan").rows

    from epsm import Building

    house = Building.from_dict(data["subjects"][0]["building"])
    weather = epsm_core.Weather.from_dict(data["weather"][0]["weather"])
    direct = Portfolio([house], weather=weather).evaluate(
        study.renovation_packages(), directory=tmp_path / "direct"
    ).rows

    assert [(r["package"], r["year"]) for r in by_study] == [
        (r["package"], r["year"]) for r in direct
    ]
    compared = 0
    for mine, theirs in zip(by_study, direct, strict=True):
        assert mine["status"] == theirs["status"] == "complete", mine["missing"]
        assert mine["coverage"] == theirs["coverage"]
        for name, value in theirs.items():
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                assert mine[name] == pytest.approx(value, rel=1e-9), (theirs["package"], name)
                compared += 1
    for name in (
        "delivered_kwh",
        "carbon_b4_kgco2e",
        "carbon_total_kgco2e",
        "global_cost",
        "carbon_payback_years",
    ):
        assert by_study[1][name] is not None, name
    assert by_study[2]["cost_payback_years"] is not None
    assert compared > 30
