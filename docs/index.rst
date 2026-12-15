EPSM Workflows API reference
============================

Start with the `README <https://github.com/SB-Chalmers/epsm_workflows#readme>`_ and the
`study authoring guide <https://github.com/SB-Chalmers/epsm_workflows/blob/main/docs/study-authoring.md>`_.
Use this reference when you need the details of an input, result or operation.

Describing a study
------------------

.. autoclass:: epsm_workflows.WorkflowSpec
   :members: template, from_dict, to_dict, set, vary, add_subject, add_weather, add_scenario, samples, validate, resolve_inputs, preview, describe_design, prepare

.. autoclass:: epsm_workflows.ParameterSpec
   :members: summary

.. autoclass:: epsm_workflows.OutputRequirement
   :members: summary

.. autofunction:: epsm_workflows.template

Designs and sensitivity
-----------------------

.. autoclass:: epsm_workflows.Parameter
   :members: summary, scale

.. autofunction:: epsm_workflows.grid

.. autofunction:: epsm_workflows.latin_hypercube

.. autofunction:: epsm_workflows.parametric_cases

.. autofunction:: epsm_workflows.sensitivity_design

.. autofunction:: epsm_workflows.analyse_sensitivity

Running and reading results
---------------------------

.. autofunction:: epsm_workflows.prepare

.. autoclass:: epsm_workflows.PreparedEvaluation
   :members: summary, to_dict

.. autofunction:: epsm_workflows.run_local

.. autofunction:: epsm_workflows.read_results

.. autofunction:: epsm_workflows.read_attempts

.. autofunction:: epsm_workflows.validate_plan

.. autofunction:: epsm_workflows.inspect_plan

.. autofunction:: epsm_workflows.cancel

.. autofunction:: epsm_workflows.resume

Buildings × packages × stages
-----------------------------

.. autofunction:: epsm_workflows.evaluate_portfolio

.. autofunction:: epsm_workflows.portfolio_cases

.. autofunction:: epsm_workflows.read_portfolio_results

Campaigns on Vera
-----------------

.. autoclass:: epsm_workflows.VeraExecutor
   :members: summary, stage, submit, status, retrieve, cancel, resume

Renovation search
-----------------

.. autofunction:: epsm_workflows.optimise_renovations

.. autoclass:: epsm_workflows.RenovationTree
   :members: summary, pareto, children, to_dict

.. autoclass:: epsm_workflows.RenovationNode
   :members: summary, from_dict
