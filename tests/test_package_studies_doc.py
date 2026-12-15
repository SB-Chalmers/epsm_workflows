"""docs/package-studies-at-scale.md runs as written, apart from the Vera step."""
# Optional integrations must be skipped before importing their public objects.

import re
import shutil
from importlib.resources import files
from pathlib import Path

import pytest

pytest.importorskip("epsm")
pytest.importorskip("epsm_rc")
pytest.importorskip("epsm.portfolio")

PAGE = Path(__file__).resolve().parents[1] / "docs" / "package-studies-at-scale.md"
BLOCK = re.compile(r"(<!-- not run[^>]*-->\n)?```python\n(.*?)```", re.DOTALL)


def test_page_runs_on_this_machine(tmp_path, monkeypatch):
    shutil.copy(files("epsm_rc") / "data/epw/goteborg.epw", tmp_path / "gothenburg.epw")
    monkeypatch.chdir(tmp_path)
    code = [block for skip, block in BLOCK.findall(PAGE.read_text(encoding="utf-8"))
            if not skip]
    assert len(code) == 4
    namespace = {"__name__": "page"}
    for block in code:
        exec(compile(block, str(PAGE), "exec"), namespace)  # noqa: S102 - the page is ours
    results = namespace["results"]
    assert {row["building"] for row in results.rows} == {"house", "block"}
    assert {row["year"] for row in results.rows
            if row["package"] == "Envelope, then heat pump"} == {2027, 2035}
    assert (tmp_path / "outputs" / "portfolio" / "manifest.json").is_file()


def test_page_links_resolve():
    text = PAGE.read_text(encoding="utf-8")
    for target in re.findall(r"\]\(((?!https?:)[^)#]+)", text):
        assert (PAGE.parent / target).exists(), target
