# SPDX-License-Identifier: MIT
"""A campaign runs from archives: its zip, one environment archive, one shared weather cache."""

import hashlib
import json
import shutil
import zipfile

import pytest

pytest.importorskip("duckdb")
pytest.importorskip("epsm_core")

from epsm_workflows.campaign import slurm
from epsm_workflows.campaign.__main__ import main
from epsm_workflows.campaign.pack import version_check
from epsm_workflows.campaign.weather import frozen_weather
from epsm_workflows.weather import shared_weather_cache


def package(tmp_path, content=b"weather rows"):
    """A run folder without its weather, next to the zip that still holds it."""
    root = tmp_path / "campaigns" / "tiny-abc"
    (root / "weather" / "malmo").mkdir(parents=True)
    (root / "weather" / "malmo" / "tmy.epw").write_bytes(content)
    item = {"path": "weather/malmo/tmy.epw", "sha256": hashlib.sha256(content).hexdigest()}
    shutil.make_archive(str(root), "zip", root.parent, root.name)
    shutil.rmtree(root / "weather")
    return root, item


def test_weather_is_read_from_the_zipped_package_into_scratch(tmp_path, monkeypatch):
    root, item = package(tmp_path)
    scratch = tmp_path / "node"
    scratch.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(scratch))
    monkeypatch.delenv("EPSM_PACKAGE_ARCHIVE", raising=False)
    monkeypatch.delenv("EPSM_WEATHER_LIBRARY", raising=False)
    path = frozen_weather(root, item)
    assert path.read_bytes() == b"weather rows" and scratch in path.parents
    assert not (root / "weather").exists()
    # The zip can live elsewhere when vera.sh names it.
    moved = tmp_path / "elsewhere.zip"
    shutil.move(f"{root}.zip", moved)
    path.unlink()
    with pytest.raises(FileNotFoundError, match="zipped package"):
        frozen_weather(root, item)
    monkeypatch.setenv("EPSM_PACKAGE_ARCHIVE", str(moved))
    assert frozen_weather(root, item).read_bytes() == b"weather rows"
    with pytest.raises(ValueError, match="Frozen weather changed"):
        frozen_weather(root, {**item, "sha256": "0" * 64})


def test_weather_in_the_run_folder_or_the_library_is_used_and_checked(tmp_path, monkeypatch):
    root, item = package(tmp_path)
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    (tmp_path / "campaigns" / "tiny-abc.zip").unlink()
    library = tmp_path / "library"
    stored = library / "objects" / item["sha256"][:2] / item["sha256"] / "weather.epw"
    stored.parent.mkdir(parents=True)
    stored.write_bytes(b"weather rows")
    monkeypatch.setenv("EPSM_WEATHER_LIBRARY", str(library))
    assert frozen_weather(root, item) == stored
    unpacked = root / item["path"]
    unpacked.parent.mkdir(parents=True)
    unpacked.write_bytes(b"edited")
    with pytest.raises(ValueError, match="Frozen weather changed"):
        frozen_weather(root, item)


def test_raw_downloads_share_one_cache(tmp_path, monkeypatch):
    monkeypatch.delenv("EPSM_WEATHER_LIBRARY", raising=False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    assert shared_weather_cache() == tmp_path / "cache" / "epsm" / "weather" / "raw" / "smhi"
    assert shared_weather_cache().is_dir()
    smhi2epw = pytest.importorskip("smhi2epw")
    library = smhi2epw.WeatherLibrary(tmp_path / "library", create=True)
    monkeypatch.setenv("EPSM_WEATHER_LIBRARY", str(tmp_path / "library"))
    assert shared_weather_cache() == library.raw_cache
    monkeypatch.setenv("EPSM_WEATHER_LIBRARY", str(tmp_path / "typo"))
    with pytest.raises(smhi2epw.errors.ValidationError):
        shared_weather_cache()


def test_array_tasks_start_through_the_launcher_and_share_one_log():
    command = slurm.worker_command("/base/run 1", "pilot", "/ep", launcher="/base/run 1/vera.sh")
    assert command == "bash '/base/run 1/vera.sh' '/base/run 1' task '/base/run 1/vera.sh' pilot"
    assert "-m epsm_workflows.campaign worker /r --phase pilot" in slurm.worker_command("/r", "pilot", "/ep")


def test_version_check_compares_with_the_packing_versions(tmp_path, capsys):
    from importlib.metadata import version

    current = version("epsm_core")
    manifest = {"authored_with": {"epsm_core": current, "epsm_data": None, "epsm_workflows": "0.0.1"}}
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    report = version_check(tmp_path)
    assert report["mismatches"] == ["epsm_workflows"] and report["installed"]["epsm_core"] == current
    assert main(["versions", str(tmp_path)]) == 1
    assert main(["versions", str(tmp_path), "--allow-mismatch"]) == 0
    assert json.loads(capsys.readouterr().out.split("}\n{")[0] + "}")["mismatches"] == ["epsm_workflows"]


def test_vera_script_takes_the_zip_and_leaves_weather_inside(tmp_path):
    """The script's own unpack step, run with the stage it does not know."""
    import os
    import subprocess
    from importlib.resources import files

    root, _item = package(tmp_path)
    (root / "plan.json").write_text("{}")
    shutil.make_archive(str(root), "zip", root.parent, root.name)
    with zipfile.ZipFile(f"{root}.zip", "a") as archive:
        archive.writestr("tiny-abc/weather/malmo/tmy.epw", "weather rows")
    shutil.rmtree(root)
    script = files("epsm_workflows.campaign").joinpath("data/vera.sh")
    node = tmp_path / "node"
    node.mkdir()
    done = subprocess.run(
        ["bash", str(script), f"{root}.zip", "unknown-stage", str(script)],
        capture_output=True, text=True,
        env={**os.environ, "SLURM_JOB_ID": "1", "TMPDIR": str(node), "EPSM_ACCOUNT": "a",
             "EPSM_PYTHON": "python3", "EPSM_ENERGYPLUS": "/ep", "EPSM_ENV_ARCHIVE": "",
             "EPSM_ENERGYPLUS_ARCHIVE": ""},
    )
    assert done.returncode == 2 and "Unknown campaign stage" in done.stderr
    assert (root / "plan.json").is_file() and not (root / "weather").exists()
