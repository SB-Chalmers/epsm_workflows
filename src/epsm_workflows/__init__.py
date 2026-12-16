"""Reusable EPSM study designs, renovation search and prepared execution.

First steps::

    from epsm_workflows import WorkflowSpec

    workflow = WorkflowSpec.template("monte_carlo", samples=20, seed=7)
    workflow.vary("facade.default_wwr", min=0.1, max=0.4, baseline=0.2)
    workflow.add_subject(building, id="house")      # an epsm.Building
    workflow.add_weather(weather, id="goteborg")    # an epsm_core.Weather
    workflow.check()                                # what is still missing?
    plan = workflow.run("outputs/study")            # resumable; plan.results()

``WorkflowSpec`` describes a study and saves as JSON. ``check`` reports what is
missing before anything runs, ``preview`` lists the cases, ``prepare`` freezes them
and ``run`` executes them into a folder that a later call continues.
``optimise_renovations`` searches renovation packages, and ``VeraExecutor`` runs
prepared cases on a cluster. Printing these objects names the next step.

The study authoring guide is at
https://github.com/SB-Chalmers/epsm_workflows/blob/main/docs/study-authoring.md.
"""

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
