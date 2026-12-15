EPSM Workflows API reference
============================

Start with the `README <https://github.com/SB-Chalmers/epsm_workflows#readme>`_ and the
`study authoring guide <https://github.com/SB-Chalmers/epsm_workflows/blob/main/docs/study-authoring.md>`_.
Use this reference when you need the details of an input, result or operation.

Describing a study
------------------

.. autoclass:: epsm_workflows.WorkflowSpec
   :members: template, from_dict, to_dict, set, vary, add_subject, add_weather, add_scenario, samples, check, run, validate, resolve_inputs, preview, describe_design, prepare

.. autoclass:: epsm_workflows.workflow.ParameterSpec
   :members: summary

.. autoclass:: epsm_workflows.workflow.OutputRequirement
   :members: summary

.. autofunction:: epsm_workflows.workflow.template

Designs and sensitivity
-----------------------

.. autoclass:: epsm_workflows.design.Parameter
   :members: summary, scale

.. autofunction:: epsm_workflows.design.grid

.. autofunction:: epsm_workflows.design.latin_hypercube

.. autofunction:: epsm_workflows.design.parametric_cases

.. autofunction:: epsm_workflows.design.sensitivity_design

.. autofunction:: epsm_workflows.design.analyse_sensitivity

Running and reading results
---------------------------

.. autoclass:: epsm_workflows.Plan
   :members: check, run, status, results, attempts, cancel, resume

.. autofunction:: epsm_workflows.prepare

.. autoclass:: epsm_workflows.PreparedEvaluation
   :members: summary, to_dict

.. autofunction:: epsm_workflows.execution.run_local

.. autofunction:: epsm_workflows.execution.read_results

.. autofunction:: epsm_workflows.execution.read_attempts

.. autofunction:: epsm_workflows.execution.validate_plan

.. autofunction:: epsm_workflows.execution.inspect_plan

.. autofunction:: epsm_workflows.execution.cancel

.. autofunction:: epsm_workflows.execution.resume

Buildings × packages × stages
-----------------------------

.. autofunction:: epsm_workflows.portfolio.evaluate_portfolio

.. autofunction:: epsm_workflows.portfolio.portfolio_cases

.. autofunction:: epsm_workflows.portfolio.read_portfolio_results

Campaigns on Vera
-----------------

.. autoclass:: epsm_workflows.VeraExecutor
   :members: summary, stage, submit, status, retrieve, cancel, resume

Renovation search
-----------------

.. autofunction:: epsm_workflows.optimise_renovations

.. autoclass:: epsm_workflows.RenovationTree
   :members: summary, pareto, children, table, to_dataframe, plot, export, to_dict

.. autoclass:: epsm_workflows.renovation.RenovationNode
   :members: summary, from_dict
