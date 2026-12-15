"""Bounded public inspection uses only already loaded metadata."""

from test_harmonised_workflows import Building, result


def test_public_workflow_representations_are_bounded_without_io(monkeypatch):
    from pathlib import Path

    from epsm_workflows import PreparedEvaluation, VeraExecutor, optimise_renovations
    from epsm_workflows.design import Parameter, sensitivity_design

    tree = optimise_renovations(
        Building(), bundles=[], max_depth=0, evaluator=lambda b: result(b, 100, 50)
    )
    tree.nodes[0].evaluation["hourly"] = {"energy": [123.456] * 8760}
    unusual = "\\\n'🪟" * 100
    objects = [
        tree,
        tree.nodes[0],
        Parameter(unusual, 0, 1),
        PreparedEvaluation(
            {"secret": unusual}, name=unusual, files={"weather": "/missing/file.epw"}
        ),
        sensitivity_design([Parameter(unusual, 0, 1)], 2),
        VeraExecutor("test-host", "/scratch/" + "x" * 300),
    ]

    def no_io(*args, **kwargs):
        raise AssertionError("Representation must use loaded metadata")

    monkeypatch.setattr(Path, "read_bytes", no_io)
    for value in objects:
        for text in (repr(value), str(value)):
            assert len(text) <= 160
            assert "\n" not in text
            assert "123.456" not in text
        assert isinstance(value.summary(), dict)


def test_typed_study_inputs_outputs_and_distributions_have_safe_inspection(monkeypatch):
    import socket
    import subprocess
    from pathlib import Path

    from epsm_workflows.distributions import categorical, normal
    from epsm_workflows.workflow import OutputRequirement, ParameterSpec

    unusual = "\\\n'🪟" * 100
    parameter = ParameterSpec(
        binding=unusual,
        kind="categorical",
        choices=[
            {"label": str(index), "private": "never-print-this-record"}
            for index in range(2048)
        ],
        baseline={"private": "never-print-this-record"},
    )
    output = OutputRequirement(
        name=unusual, resolution="hourly", required=False, unit=unusual
    )
    distribution = categorical(probabilities=[1 / 2048] * 2048)
    objects = [parameter, output, distribution, normal(mean=20, std=1)]
    originals = [value.model_dump(mode="json") for value in objects]

    def no_work(*args, **kwargs):
        raise AssertionError("Inspection must use loaded metadata only")

    monkeypatch.setattr(Path, "read_bytes", no_work)
    monkeypatch.setattr(Path, "read_text", no_work)
    monkeypatch.setattr(socket, "create_connection", no_work)
    monkeypatch.setattr(subprocess, "run", no_work)
    for value, original in zip(objects, originals):
        for text in (repr(value), str(value)):
            assert len(text) <= 160
            assert "\n" not in text
            assert type(value).__name__ in text
            assert "never-print-this-record" not in text
        assert isinstance(value.summary(), dict)
        assert value.model_dump(mode="json") == original
        assert type(value).model_validate(original) == value
    assert "2048" in repr(parameter)
    assert "2048" in repr(distribution)
    assert "hourly" in repr(output)
    assert parameter.summary()["binding"] == unusual
    detached = parameter.summary()
    detached["choices"][0]["label"] = "changed"
    assert parameter.choices[0]["label"] == "0"


def test_renovation_tree_has_the_shared_results_shape(tmp_path):
    import json

    import pytest
    from test_harmonised_workflows import Measure

    from epsm_workflows import optimise_renovations

    values = {(): (100, 50), ("a",): (80, 60), ("b",): (90, 40), ("a", "b"): (95, 70)}

    def evaluate(building):
        energy, carbon = values[tuple(sorted(building.actions))]
        return result(building, energy, carbon, complete=building.actions != ("a", "b"))

    tree = optimise_renovations(
        Building(),
        bundles=[(Measure("a"),), (Measure("b"),)],
        evaluator=evaluate,
        max_depth=2,
    )
    assert repr(tree).endswith("; try .table() or .plot())")

    frame = tree.to_dataframe()
    assert len(frame) == len(tree.nodes)
    assert list(frame.columns)[:6] == [
        "node_id",
        "parent_id",
        "depth",
        "actions",
        "energy_kwh",
        "carbon_kgco2e",
    ]
    assert set(frame["provenance_id"]) == {node.evaluation_id for node in tree.nodes}
    missing = frame[~frame["feasible"]]
    assert len(missing) and missing["reasons"].str.len().gt(0).all()

    table = tree.table()
    assert len(table) == len(tree.pareto)
    assert list(table["energy_kwh"]) == sorted(table["energy_kwh"])

    assert tree.export(tmp_path / "tree.csv").read_text().startswith("node_id,")
    saved = json.loads(tree.export(tmp_path / "tree.json").read_text())
    assert len(saved["nodes"]) == len(tree.nodes)
    with pytest.raises(ValueError, match="csv"):
        tree.export(tmp_path / "tree.txt")
    with pytest.raises(FileExistsError):
        tree.export(tmp_path / "tree.csv")
    tree.export(tmp_path / "tree.csv", overwrite=True)
    with pytest.raises(FileNotFoundError):
        tree.export(tmp_path / "missing" / "tree.csv")

    pytest.importorskip("matplotlib")
    figure = tree.plot()
    assert figure.axes[0].get_xlabel().startswith("Delivered energy")
    with pytest.raises(ValueError, match="pareto"):
        tree.plot("cost")


def evaluate(payload):
    return {"answer": payload["answer"]}


def test_plan_checks_runs_and_reads_a_prepared_directory(tmp_path, monkeypatch):
    from pathlib import Path

    from epsm_workflows import Plan, PreparedEvaluation, prepare

    directory = tmp_path / "study"
    cases = [PreparedEvaluation({"answer": index}) for index in range(3)]
    prepare(directory, cases, handler="test_workflow_inspection:evaluate")

    plan = Plan(directory)
    assert "state='not_loaded'" in repr(plan) and "plan.check()" in repr(plan)
    assert plan.check() == plan.status()
    assert plan.status()["unfinished"] == 3 and "plan.run()" in repr(plan)
    assert plan.run(indices=[0])["succeeded"] == 1
    plan.cancel()
    assert "plan.resume()" in repr(plan)
    plan.resume()
    assert plan.run(workers=2) == {
        "plan_id": plan.status()["plan_id"],
        "total": 3,
        "succeeded": 3,
        "failed": 0,
        "unfinished": 0,
    }
    assert "plan.results()" in repr(plan)
    assert [row["result"]["answer"] for row in plan.results()] == [0, 1, 2]
    assert len(plan.attempts()) == 3
    assert Path(plan) == directory

    def no_io(*args, **kwargs):
        raise AssertionError("Representation must use loaded metadata")

    monkeypatch.setattr(Path, "read_text", no_io)
    monkeypatch.setattr(Path, "read_bytes", no_io)
    long = Plan(tmp_path / ("x" * 300))
    for text in (repr(plan), str(plan), repr(long)):
        assert len(text) <= 160 and "\n" not in text


def test_workflow_spec_check_reports_readiness_without_cases():
    import pytest

    pytest.importorskip("epsm")
    from epsm_workflows import WorkflowSpec

    spec = WorkflowSpec.template("lhs", samples=2)
    report = spec.check()
    assert set(report) == {"workflow_id", "ready", "case_count", "diagnostics"}
    assert report["ready"] is False and report["diagnostics"]
    assert repr(spec).endswith("; try .check(), then .run(directory))")
    assert len(repr(spec)) <= 160


def test_check_without_cases_is_the_authoring_report_and_validate_is_gone():
    from epsm_workflows import WorkflowSpec

    spec = WorkflowSpec.template("lhs", samples=2)
    report = spec.check(cases=False)
    assert set(report) == {"workflow_id", "ready", "case_count", "diagnostics"}
    assert report["case_count"] is None
    assert report["ready"] is False and report["diagnostics"]
    assert not hasattr(spec, "validate")
