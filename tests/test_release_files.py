import json

import pytest

from epsm_workflows import WorkflowSpec
from epsm_workflows._version import __version__
from epsm_workflows.authoring_cli import main, release_files

pytest.importorskip("smhi2epw")


def test_release_files_hold_a_versioned_schema_and_each_template(tmp_path):
    record = release_files(tmp_path / "release")
    folder = tmp_path / "release"
    schema = json.loads((folder / "workflow.schema.json").read_text())
    assert schema["x-epsm-workflows-version"] == __version__
    assert schema["$id"].endswith(f"/v{__version__}/workflow.schema.json")
    assert schema["x-epsm-inputs"]
    for method in ("comparative", "lhs", "monte_carlo"):
        document = json.loads((folder / f"workflow-template-{method}.json").read_text())
        assert document == WorkflowSpec.template(method).to_dict()
    assert set(record["files"]) == {p.name for p in folder.iterdir()} - {"release-files.json"}
    assert json.loads((folder / "release-files.json").read_text()) == record


def test_release_files_refuse_a_used_folder(tmp_path):
    (tmp_path / "old.json").write_text("{}")
    with pytest.raises(FileExistsError):
        release_files(tmp_path)
    with pytest.raises(SystemExit):
        main(["release-files"])
