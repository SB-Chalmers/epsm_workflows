"""Buildings × packages × stages as prepared cases, against Portfolio.evaluate."""
# Optional integrations must be skipped before importing their public objects.

import json
from importlib.resources import files

import pytest

epsm = pytest.importorskip("epsm")
pytest.importorskip("epsm_rc")
import epsm_core
pytest.importorskip("epsm.portfolio")
from epsm import Portfolio, RenovationPackage, StagedPackage
from shapely.geometry import box

from epsm_workflows.portfolio import evaluate_portfolio, portfolio_cases, read_portfolio_results
from epsm_workflows.execution import prepare, run_case, status
from epsm_workflows.portfolio import (
    PORTFOLIO_HANDLER,
    package_from_dict,
    package_to_dict,
)

FACTORS = {"district_heat": 0.056, "electricity": 0.037}
PRICES = {"district_heat": 1.1, "electricity": 1.8}
COMPARED = (
    "building",
    "package",
    "stage",
    "stage_name",
    "year",
    "status",
    "measures",
    "coverage",
    "missing",
    "not_applicable",
    "assumptions",
)
NUMBERS = ("delivered_kwh", "carbon_total_kgco2e", "global_cost")


@pytest.fixture(scope="module")
def portfolio():
    weather = epsm_core.Weather.from_epw(files("epsm_rc") / "data/epw/goteborg.epw")
    items = [
        {
            "footprint": box(0, 0, 12, 9),
            "category": "single_family",
            "construction_year": 1975,
            "storeys": 2,
            "storey_height_m": 2.7,
            "identifier": "house",
        },
        {
            "footprint": box(0, 0, 30, 12),
            "category": "multi_family",
            "construction_year": 1955,
            "storeys": 3,
            "storey_height_m": 2.8,
            "identifier": "block",
        },
    ]
    return Portfolio.from_archetypes(items, weather=weather)


@pytest.fixture(scope="module")
def packages():
    envelope = RenovationPackage.standard("envelope")
    heat_pump = RenovationPackage.standard("heat_pump")
    staged = StagedPackage(
        "Envelope, then heat pump", [(2027, envelope), (2035, heat_pump)]
    )
    return envelope, staged


@pytest.fixture(scope="module")
def direct(portfolio, packages, tmp_path_factory):
    return portfolio.evaluate(
        packages,
        factors=FACTORS,
        prices=PRICES,
        directory=tmp_path_factory.mktemp("direct"),
    )


def test_packages_survive_their_json_form(packages):
    for package in packages:
        written = package_to_dict(package)
        assert json.loads(json.dumps(written)) == written
        assert package_from_dict(written) == package


def test_authored_measures_and_unknown_options_are_refused(portfolio):
    class Authored:
        measure_id, operations = "custom", ()

    with pytest.raises(TypeError, match="catalogue IDs only"):
        package_to_dict(RenovationPackage("Own", [Authored()]))
    with pytest.raises(TypeError, match="workers"):
        portfolio_cases(portfolio, [], workers=4)
    with pytest.raises(ValueError, match="its own weather"):
        portfolio_cases(portfolio, [], weather="other.epw")


def test_staged_campaign_matches_portfolio_evaluate(
    portfolio, packages, direct, tmp_path
):
    results = evaluate_portfolio(
        tmp_path / "plan",
        portfolio,
        packages,
        workers=2,
        factors=FACTORS,
        prices=PRICES,
        period=(2027, 2076),
    )
    assert len(results) == len(direct) == 2 * (1 + 1 + 2)
    mine, theirs = results.settings, direct.settings
    # The plan runs on its own verified copy of the same weather file.
    assert mine["weather"].pop("epw_path").endswith("goteborg.epw")
    theirs["weather"].pop("epw_path")
    assert mine == theirs
    for mine, theirs in zip(results, direct):
        for name in COMPARED:
            assert mine[name] == theirs[name], name
        for name in NUMBERS:
            assert mine[name] == pytest.approx(theirs[name]), name
    staged = results.filter(building="block", package="Envelope, then heat pump")
    assert [row["year"] for row in staged] == [2027, 2035]
    # Each case saved its evaluations inside the plan.
    assert any((tmp_path / "plan" / "artifacts").iterdir())
    # A second call resumes the finished plan without rerunning anything.
    again = evaluate_portfolio(
        tmp_path / "plan",
        portfolio,
        packages,
        factors=FACTORS,
        prices=PRICES,
        period=(2027, 2076),
    )
    assert again.rows == results.rows


def test_cases_run_one_by_one_like_slurm_array_tasks(portfolio, packages, tmp_path):
    cases = portfolio_cases(portfolio, packages[:1], factors=FACTORS, prices=PRICES)
    assert [case.name for case in cases] == ["house", "block"]
    prepare(tmp_path, cases, handler=PORTFOLIO_HANDLER)
    with pytest.raises(ValueError, match="no successful result"):
        read_portfolio_results(tmp_path)
    for index in range(len(cases)):
        assert run_case(tmp_path, index)["status"] == "succeeded"
    assert status(tmp_path)["succeeded"] == 2
    results = read_portfolio_results(tmp_path)
    assert results.buildings == ("house", "block")
    assert len(results) == 4
