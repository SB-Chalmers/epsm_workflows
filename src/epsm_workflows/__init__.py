"""Reusable EPSM study designs, renovation search and prepared execution."""

from ._version import __version__ as __version__
from .renovation import RenovationTree, optimise_renovations
from .vera import VeraExecutor
from .workflow import WorkflowSpec

#: The short top level. Designs are in ``epsm_workflows.design``, study inputs and
#: outputs in ``epsm_workflows.workflow``, the directory functions in
#: ``epsm_workflows.execution`` and portfolio campaigns in ``epsm_workflows.portfolio``.
__all__ = [
    "WorkflowSpec",
    "Plan",
    "PreparedEvaluation",
    "prepare",
    "optimise_renovations",
    "RenovationTree",
    "VeraExecutor",
]


def __getattr__(name):
    # Keep python -m epsm_workflows.execution free of duplicate module loading.
    if name in {"Plan", "PreparedEvaluation", "prepare"}:
        from . import execution

        value = getattr(execution, name)
        globals()[name] = value
        return value
    raise AttributeError(name)
