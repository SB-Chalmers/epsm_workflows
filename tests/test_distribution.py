# SPDX-License-Identifier: MIT
# Copyright (c) 2026 EPSM Development contributors
# License: See LICENSE at the project root.
"""Installed distributions retain their license and one authoritative version."""

from importlib import metadata

import epsm_workflows


def test_installed_wheel_retains_mit_license_and_existing_holder():
    distribution = metadata.distribution("epsm_workflows")
    assert distribution.metadata["License-Expression"] == "MIT"
    notice = distribution.read_text("licenses/LICENSE")
    assert notice is not None
    assert "Copyright (c) 2026 EPSM Development contributors" in notice
    assert "Permission is hereby granted, free of charge" in notice


def test_public_version_and_distribution_metadata_agree():
    assert epsm_workflows.__version__ == metadata.version("epsm_workflows")


def test_package_help_names_things_that_exist():
    text = epsm_workflows.__doc__
    assert "First steps" in text and "docs/study-authoring.md" in text
    for name in ("WorkflowSpec", "optimise_renovations", "VeraExecutor"):
        assert name in text and hasattr(epsm_workflows, name)
    for method in ("template", "vary", "add_subject", "add_weather", "check", "preview", "prepare", "run"):
        assert method in text and hasattr(epsm_workflows.WorkflowSpec, method)


def test_engines_have_one_short_name_each_and_unknown_ones_are_named():
    import pytest

    workflow = epsm_workflows.WorkflowSpec.template("comparative")
    workflow.set("engines", ["rc", "energyplus"])
    assert workflow.to_dict()["engines"] == ["epsm_rc", "energyplus"]
    for unknown in ("eplus", "foo"):
        with pytest.raises(ValueError, match="use 'rc' or 'energyplus'"):
            workflow.set("engines", [unknown])
