"""Renovation search explores EPSM packages; EPSM composes and Core applies (#48)."""

from types import SimpleNamespace

import pytest

epsm = pytest.importorskip("epsm")
packages = pytest.importorskip("epsm.packages", reason="needs epsm with renovation packages")
if not hasattr(packages, "PackageApplication"):
    pytest.skip("needs epsm with RenovationPackage.apply", allow_module_level=True)
from epsm_data import Catalogue, RenovationCatalogue  # noqa: E402

from epsm_workflows import optimise_renovations  # noqa: E402


@pytest.fixture(scope="module")
def renovations():
    return RenovationCatalogue.load(Catalogue.load())


def evaluate(building):
    count = len(building.stages)
    return SimpleNamespace(
        id=f"e{count}", energy_id=f"e{count}", lca_id=f"l{count}",
        energy=SimpleNamespace(annual_delivered_energy_kwh=100.0 - 10 * count, complete=True),
        lca=SimpleNamespace(total_gwp_kgco2e=10.0 + count, complete=True),
        complete=True, diagnostics={},
    )


def test_packages_are_applied_by_epsm_with_companions(renovations):
    building = epsm.Building(preset="illustrative-reference")
    walls = epsm.RenovationPackage("Walls", ["insulate_wall.stone_wool_200"])
    windows = epsm.RenovationPackage("Windows", ["replace_window.u_0_90"])
    tree = optimise_renovations(building, renovations, packages=[walls, windows],
                                max_depth=2, budget=10, evaluator=evaluate)
    assert len(tree.nodes) == 5
    first = next(n for n in tree.nodes if n.depth == 1)
    # EPSM adds the sealing companion that wall insulation needs.
    assert first.action_ids == ("insulate_wall.stone_wool_200", "seal_envelope.renovated_joints")
    assert first.bundle == ({"package": "Walls", "measures": ["insulate_wall.stone_wool_200"]},)
    deepest = [n for n in tree.nodes if n.depth == 2]
    assert {n.bundle[0]["package"] for n in deepest} == {"Walls", "Windows"}
    for node in deepest:  # a package's own measures never repeat along a path
        assert node.action_ids.count("insulate_wall.stone_wool_200") == 1
        assert node.action_ids.count("replace_window.u_0_90") == 1


def test_catalogue_combinations_become_packages(renovations):
    building = epsm.Building(preset="illustrative-reference")
    tree = optimise_renovations(building, renovations, max_depth=1, budget=4, evaluator=evaluate)
    assert len(tree.nodes) == 4 and tree.exhausted_budget
    assert all(n.bundle[0]["package"] == n.bundle[0]["measures"][0] for n in tree.nodes[1:])


def test_a_package_that_does_not_fit_is_rejected_with_the_reason(renovations):
    building = epsm.Building(preset="illustrative-reference")
    # Attic fill needs a cold attic; the reference building has a compact roof. (Roof
    # boards fit compact roofs since epsm_core#176, so they no longer serve here.)
    attic = epsm.RenovationPackage("Attic fill", [["insulate_roof.attic_cellulose_300"]])
    tree = optimise_renovations(building, renovations, packages=[attic], budget=3, evaluator=evaluate)
    assert len(tree.nodes) == 1
    assert "roof (compact)" in tree.rejected[0]["reason"]


def test_heat_pump_packages_use_the_design_outdoor_temperature(renovations):
    building = epsm.Building(preset="illustrative-reference")
    pump = epsm.RenovationPackage("Heat pump", [["install_heat_pump.air_water"]])
    refused = optimise_renovations(building, renovations, packages=[pump], evaluator=evaluate)
    assert "design_outdoor_temperature_c" in refused.rejected[0]["reason"]
    tree = optimise_renovations(building, renovations, packages=[pump], evaluator=evaluate,
                                design_outdoor_temperature_c=-16.0)
    assert tree.nodes[1].action_ids[0] == "install_heat_pump.air_water"


def test_unknown_package_measure_is_refused_before_any_evaluation(renovations):
    calls = []
    with pytest.raises(ValueError, match="no measure"):
        optimise_renovations(epsm.Building(preset="illustrative-reference"), renovations,
                             packages=[epsm.RenovationPackage("x", ["insulate_wall.nope"])],
                             evaluator=lambda b: calls.append(b))
    assert not calls


def test_packages_need_the_catalogue():
    with pytest.raises(ValueError, match="catalogue"):
        optimise_renovations(epsm.Building(preset="illustrative-reference"),
                             packages=[epsm.RenovationPackage("x", ["insulate_wall.stone_wool_200"])],
                             evaluator=evaluate)
