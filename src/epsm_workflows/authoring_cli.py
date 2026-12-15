# SPDX-License-Identifier: MIT
"""Thin JSON command adapter to the public workflow authoring lifecycle."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from .workflow import WorkflowSpec


COMMANDS = {"template", "schema", "capabilities", "preview", "describe", "prepare", "resolve", "release-files"}
TEMPLATES = ("comparative", "lhs", "monte_carlo")
SCHEMA_URL = "https://github.com/SB-Chalmers/epsm_workflows/releases/download/v{version}/workflow.schema.json"


def _write_json(path, value):
    data = (json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")
    path.write_bytes(data)
    return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def release_files(directory):
    """Write the versioned workflow schema and template documents for a release.

    Writes ``workflow.schema.json`` (``WorkflowSpec.schema()`` stamped with the
    epsm_workflows version), ``workflow-template-<method>.json`` (what
    ``WorkflowSpec.template(method).to_dict()`` returns for each template) and
    ``release-files.json`` listing each file's size and SHA-256. Browser clients
    such as EPSM Studio check documents against the schema and start drafts from
    the templates without importing Python. ``WorkflowSpec.check(cases=False)`` still
    owns the checks a schema cannot express.

    Parameters
    ----------
    directory : path
        New or empty folder.

    Returns
    -------
    dict
        The contents of ``release-files.json``.
    """
    from ._version import __version__

    directory = Path(directory)
    if directory.exists() and any(directory.iterdir()):
        raise FileExistsError(f"{directory} must be new or empty")
    directory.mkdir(parents=True, exist_ok=True)
    schema = WorkflowSpec.schema()
    if schema.get("x-epsm-weather-acquisition", {}).get("status") != "supported":
        raise RuntimeError("Release files need the weather schemas; install epsm_workflows[weather]")
    schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": SCHEMA_URL.format(version=__version__),
        "x-epsm-workflows-version": __version__,
        **schema,
    }
    files = {"workflow.schema.json": _write_json(directory / "workflow.schema.json", schema)}
    for method in TEMPLATES:
        document = WorkflowSpec.template(method).to_dict()
        name = f"workflow-template-{method}.json"  # flat names: release assets have no folders
        files[name] = _write_json(directory / name, document)
    record = {
        "format": "epsm-workflows-release-files/1",
        "epsm_workflows_version": __version__,
        "files": files,
    }
    _write_json(directory / "release-files.json", record)
    return record


def main(argv=None):
    """Print schema/template/preview or explicitly resolve/prepare a saved draft."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=sorted(COMMANDS))
    parser.add_argument("specification", nargs="?")
    parser.add_argument("--method", choices=("lhs", "monte_carlo", "comparative"), default="lhs")
    parser.add_argument("--samples", type=int, default=100)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--structural", action="store_true", help="Preview membership without engine preflight")
    args = parser.parse_args(argv)
    if args.command == "template":
        result = WorkflowSpec.template(args.method, samples=args.samples, seed=args.seed).to_dict()
    elif args.command == "schema":
        result = WorkflowSpec.schema()
    elif args.command == "capabilities":
        result = WorkflowSpec.capabilities()
    elif args.command == "release-files":
        if args.output is None:
            parser.error("release-files needs an explicit --output directory")
        result = release_files(args.output)
    else:
        if not args.specification:
            parser.error("This command needs a workflow JSON file")
        raw = Path(args.specification).read_bytes()
        spec = WorkflowSpec.from_dict(json.loads(raw.decode("utf-8")))
        if args.command == "preview":
            result = spec.preview(check_ready=not args.structural)
        elif args.command == "describe":
            result = spec.describe_design(check_ready=not args.structural)
            result["source_sha256"] = hashlib.sha256(raw).hexdigest()
        elif args.command == "prepare":
            if args.output is None:
                parser.error("prepare needs an explicit --output directory")
            result = spec.prepare(args.output)
        else:
            if args.output is None:
                parser.error("resolve needs an explicit --output artifact directory")
            result = spec.resolve_inputs(directory=args.output).to_dict()
    print(json.dumps(result, indent=2, allow_nan=False))
    return 1 if isinstance(result, dict) and result.get("ready") is False else 0
