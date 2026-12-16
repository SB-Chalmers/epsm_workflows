# SPDX-License-Identifier: MIT
"""Build a self-contained Vera package from a study file, then zip it."""
from __future__ import annotations

import json
import shutil
import time
from concurrent.futures import ProcessPoolExecutor
from importlib.metadata import PackageNotFoundError, version
from importlib.resources import files
from pathlib import Path

from ..io import atomic_json, read_json
from ..records import digest
from .geometry import load_footprints
from .store import create_plan, validate_stock_sampling
from .study import STOCK_BOUNDS, load_study
from .weather import catalog_digest, file_sha256, freeze_weather

PACKAGE_FORMAT = "epsm-campaign-package/1"


def authored_with():
    out = {}
    for name in ("epsm_workflows", "epsm_core", "epsm_data", "epsm", "epsm_db", "scipy", "numpy", "duckdb", "shapely"):
        try:
            out[name] = version(name)
        except PackageNotFoundError:
            out[name] = None
    return out


RUNTIME_PACKAGES = ("epsm_workflows", "epsm_core", "epsm_data")
"""Packages whose versions on Vera must equal the ones that packed the study."""


def version_check(root):
    """Compare this environment with the versions recorded in the package manifest.

    Returns
    -------
    dict
        ``authored`` and ``installed`` versions of ``RUNTIME_PACKAGES``, and
        ``mismatches``: the packages that differ. A package the authoring
        machine did not have is not compared.
    """
    authored = read_json(Path(root) / "manifest.json")["authored_with"]
    installed = {}
    for name in RUNTIME_PACKAGES:
        try:
            installed[name] = version(name)
        except PackageNotFoundError:
            installed[name] = None
    wanted = {name: authored.get(name) for name in RUNTIME_PACKAGES}
    return {
        "authored": wanted,
        "installed": installed,
        "mismatches": sorted(name for name in RUNTIME_PACKAGES if wanted[name] and wanted[name] != installed[name]),
    }


def _expand(payload):
    from . import cases

    study, design, footprints, catalog = payload
    polygon = cases.design_polygon(design, footprints)
    grouped = cases.weather_by_site(study, catalog)
    return list(cases.physical_cases(study, design, polygon, grouped, cohort_axes={"study_kind": study.kind}))


def study_cases(study, footprints, catalog, *, workers=1):
    """Every case of the study in plan order, expanded in parallel per design."""
    from . import cases

    if study.kind != "stock_diversity":
        yield from cases.cases_for(study, footprints, catalog)
        return
    from .sampling import stock_designs

    payloads = ((study, design, footprints, catalog) for design in stock_designs(study, footprints))
    if workers == 1:
        for payload in payloads:
            yield from _expand(payload)
        return
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for batch in pool.map(_expand, payloads, chunksize=4):
            yield from batch


def readme_text(study, receipt, manifest):
    package = f"{study.name}-{study.id[:12]}"
    return f"""# EPSM campaign package: {study.name}

Study `{study.kind}`, identity `{study.id}`. {receipt['runs']} runs in {receipt['groups']} groups;
{receipt['pilot_runs']} pilot runs; {len(receipt['weather_ids'])} frozen weather files.
Authored with {json.dumps({k: v for k, v in manifest['authored_with'].items() if v})}.

Everything Vera needs is in this package: `plan.duckdb` (every case as a portable
Core Building plus its weather id), `weather/`, `study.json`, `vera.sh`. Nothing
here depends on the authoring machine; Vera records its own engine identities.

Cephyr limits the **number** of files, so keep everything as archives: this
package stays zipped, and the Python environment and EnergyPlus are one archive
each. Jobs unpack them on the node's own disk (`$TMPDIR`).

## One-time environment on Vera

```sh
module load Python/3.11.3-GCCcore-12.3.0   # epsm_rc wheels are cp311 Linux x86_64
gh release download {manifest['release_tag']} --repo SB-Chalmers/epsm --dir $TMPDIR/epsm-wheels
unzip -j {package}.zip '*/env_build.sh' -d $TMPDIR
bash $TMPDIR/env_build.sh $TMPDIR/epsm-wheels $EPSM_BASE/software/python-env.tar.gz
```

`env_build.sh` builds the venv on local disk and leaves one file on Cephyr.
`epsm_rc` is optional: without its wheel the RC columns stay NULL. Keep the
EnergyPlus 24.2.0 download as it came, as one `.tar.gz` under `$EPSM_BASE/software`.

## Run

```sh
cp {package}.zip $EPSM_BASE/campaigns/ && cd $EPSM_BASE/campaigns     # do not unzip it
unzip -j {package}.zip '*/vera.sh' -d $TMPDIR
export EPSM_STORAGE_BASE=$EPSM_BASE EPSM_ENV_ARCHIVE=$EPSM_BASE/software/python-env.tar.gz \\
       EPSM_ENERGYPLUS_ARCHIVE=$EPSM_BASE/software/EnergyPlus-24.2.0-94a887817b-Linux-Ubuntu22.04-x86_64.tar.gz \\
       EPSM_ACCOUNT=<slurm-account>
sbatch $TMPDIR/vera.sh "$PWD/{package}.zip"
```

`vera.sh` unpacks the package's few control files into `{package}/` next to the
zip and leaves `weather/` inside it: each job reads the weather files it needs
from the zip. It then chains preflight (check the package versions, compile every
case) -> pilot ({receipt['pilot_runs']} runs, 64 concurrent) -> production (batched from pilot p95
runtime) -> finalize, through Slurm dependencies. While it runs, the folder holds
one shard, one receipt and one lock per array task and one log per stage.
A strict EnergyPlus failure writes `PAUSE`, saves `diagnostics/*.tar.gz` and holds the array.

```sh
cd $EPSM_BASE/campaigns/{package}
sbatch vera.sh "$PWD" production                        # resume a stage after review
```

For `status` and `pause`, unpack the environment once in an interactive session
(`mkdir $TMPDIR/env && tar -xzf $EPSM_ENV_ARCHIVE -C $TMPDIR/env`) and run
`$TMPDIR/env/bin/python -m epsm_workflows.campaign status .`.

An already unpacked venv and EnergyPlus still work: set `EPSM_PYTHON` and
`EPSM_ENERGYPLUS` instead of the two archive variables. If the versions on Vera
differ from the ones that packed the study, preflight stops; set
`EPSM_ALLOW_VERSION_MISMATCH=1` to go on after you have checked the difference.

## Handoff

`finalize` writes `handoff/{study.name}.duckdb` with `README.md`, `.sha256`,
`.verification.json` and `.cleanup.json`, then removes shards, receipts, locks
and the plan database. Copy the `handoff/` folder off the cluster.
Tables: `runs` (inputs and axes), `scalars`, `hourly_results` (EnergyPlus heating,
cooling, DHW and RC heating/cooling arrays), `weather`, `task_runtimes`; views
`training_rows` and `hourly`.
"""


def area_bounds(study):
    """The footprint-area bounds the study samples within (stock bounds unless overridden)."""
    section = study.section
    # The ventilation study's ``bounds`` are airflow inputs; its building geometry
    # bounds live in ``building_bounds``. Take the first that bounds footprint area.
    candidates = (getattr(section, "building_bounds", None), getattr(section, "bounds", None), STOCK_BOUNDS)
    bounds = next(b for b in candidates if b and "footprint_area_m2" in b)
    low, high = bounds["footprint_area_m2"]
    return float(low), float(high)


def pack(study_path, destination, *, workers=1, release_tag="v0.6.0", archive=True):
    """Freeze a study into ``<destination>/<name>-<id12>/`` and zip it."""
    study = load_study(study_path)
    root = Path(destination).resolve() / f"{study.name}-{study.id[:12]}"
    if root.exists():
        raise FileExistsError(root)
    root.mkdir(parents=True)
    atomic_json(root / "study.json", study.to_dict())
    catalog = freeze_weather(study, root)
    footprints, excluded = [], 0
    if study.geometry.real_footprints:
        shutil.copyfile(study.geometry.real_footprints, root / "footprints.json")
        frozen = load_footprints(root / "footprints.json")
        # Real footprints keep their area, so only those inside the study's sampled
        # area bounds can yield in-bounds designs; the rest are left out and counted.
        low, high = area_bounds(study)
        footprints = [f for f in frozen if low <= f["area_m2"] <= high]
        excluded = len(frozen) - len(footprints)
        if not footprints:
            raise ValueError(f"No real footprint lies within the area bounds {low}-{high} m2")
    manifest = {
        "format": PACKAGE_FORMAT,
        "study_id": study.id,
        "study_name": study.name,
        "kind": study.kind,
        "weather_digest": catalog_digest(catalog),
        "footprints_sha256": file_sha256(root / "footprints.json") if footprints else None,
        "footprints_used": len(footprints),
        "footprints_excluded_by_area": excluded,
        "authored_with": authored_with(),
        "release_tag": release_tag,
        "created": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }
    receipt = create_plan(root, study, study_cases(study, footprints, catalog, workers=workers), catalog, manifest)
    if study.kind == "stock_diversity":
        receipt["sampling_validation"] = validate_stock_sampling(root)
        atomic_json(root / "plan.json", receipt)
    for script in ("vera.sh", "env_build.sh"):
        shutil.copyfile(files("epsm_workflows.campaign").joinpath(f"data/{script}"), root / script)
        (root / script).chmod(0o755)
    (root / "README.md").write_text(readme_text(study, receipt, manifest))
    atomic_json(root / "manifest.json", {**manifest, "plan": receipt, "manifest_digest": digest(manifest)})
    result = {"root": str(root), "study_id": study.id, **receipt}
    if archive:
        result["archive"] = shutil.make_archive(str(root), "zip", root.parent, root.name)
        result["archive_sha256"] = file_sha256(result["archive"])
    return result
