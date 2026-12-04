# Day 13 Scientific Computing Engine v0: acceptance

Date: 2026-12-04. Offline tests only: no network, no model, no paid service. Nothing here is
a scientific simulation or a validation of research conclusions.

## Acceptance workflow

| Step | Where | Test |
|---|---|---|
| 1. Understand the request (EN/AR) | `scientific.understand.interpret` | `test_interpret_english_and_arabic`, `test_interpret_refuses_what_it_cannot_validate` |
| 2. Validated structured request | operation specs, safe expression parser | `test_parser_*`, `test_invalid_or_hostile_expressions_are_rejected` |
| 3. Tool selection | agent tooling offers `math.*`/`science.*` | `test_agent_workflow_computes_through_guardian` |
| 4. Guardian authorisation | `compute.structured` R0, audited; disabled tools, extra arguments and arbitrary code refused | `test_tool_call_goes_through_guardian_and_is_persisted`, `test_guardian_refusals_apply_to_computation_tools` |
| 5. Limited execution | worker process, rlimits, namespaces, timeout, cancellation | `test_isolation_probe_*`, `test_timeout_cpu_limit_and_cancellation_stop_the_worker`, `test_memory_limit_is_enforced`, `test_output_size_limit` |
| 6. Structured result | `computation.v0` record | all operation tests |
| 7. Verification | `verify.status_of` and per-operation checks | `test_verification_status_rules`, operation tests |
| 8. Assumptions and limitations | record fields | `test_regression_keeps_inference_apart_and_makes_no_causal_claim`, `test_differentiation_and_integration` |
| 9. Persistence | `scientific_computation` (migration 0011) | `test_tool_call_goes_through_guardian_and_is_persisted` (survives reopen), migration round trip in `test_persistence.py` |
| 10. Result available to the agent | `computed` finding with id and status; verification agent flags unverified results | `test_agent_workflow_computes_through_guardian`, `test_verification_agent_flags_unverified_computations` |
| 11. Provenance and reproducibility | tool provenance `computation:<id>`, request digest, library versions, seed | `test_reproducibility_digest_is_stable` |

## Required coverage (Part 13)

| Item | Test |
|---|---|
| simplification | `test_simplification_is_symbolically_verified` |
| solving, systems | `test_solving_equations_and_systems`, `test_quintic_roots_are_reported_not_dropped` |
| differentiation, integration | `test_differentiation_and_integration` |
| matrices | `test_matrices` |
| root finding, numerical integration | `test_root_finding_and_numerical_integration` |
| statistics, regression | `test_descriptive_statistics_with_missing_data`, `test_regression_*`, `test_correlation_inference_is_labelled` |
| unit conversion, dimensional errors | `test_unit_conversion_and_dimensional_errors`, `test_quantity_arithmetic_keeps_units_and_dimensional_check`, `test_arabic_units` |
| invalid expressions | `test_invalid_or_hostile_expressions_are_rejected`, `test_no_eval_exec_sympify_or_lambdify_in_the_scientific_package` |
| large-input rejection, resource limits | `test_parser_size_limits_reject_large_input`, `test_low_memory_profile_is_stricter`, `test_matrices` (9×9), memory/CPU/timeout/output tests |
| cancellation | `test_timeout_cpu_limit_and_cancellation_stop_the_worker` |
| numerical instability, convergence failure | `test_numerical_instability_is_flagged`, `test_convergence_failure_is_reported_not_hidden` |
| verification | `test_verification_status_rules` and operation tests |
| reproducibility | `test_reproducibility_digest_is_stable` |
| Arabic and English | `test_interpret_english_and_arabic`, `test_parser_builds_a_validated_tree_and_normalises_input`, `test_arabic_units` |
| agent integration | `test_agent_workflow_computes_through_guardian`, `test_agents_cannot_import_the_worker` |
| Guardian refusal | `test_guardian_refusals_apply_to_computation_tools` |
| persistence | `test_tool_call_goes_through_guardian_and_is_persisted`, `test_research_calculation_is_linked_and_kept_apart` |
| research separation | `test_research_calculation_is_linked_and_kept_apart`, `test_research_compute_api_route` |
| without the optional packages | `test_base_install_imports_nothing_optional`, `test_missing_optional_package_gives_a_structured_failure`; the CI backend job is a base install and runs the whole file (optional-package tests skip) |

## Results

* With `--extra scientific` (local): 711 passed, full suite, 4 min 6 s.
* Base install (local, extras removed): full suite 693 passed, 18 skipped; the scientific
  file 46 passed, 18 skipped (the tests that need SymPy, SciPy or Pint). mypy clean.
* Isolation probe in the development container: network namespace enforced; network connect,
  file write, socket and process creation all refused.

Coverage of the in-process modules: `engine` 93 %, `executor` 91 %, `understand` 88 %,
`specs` 85 %, `expr` 81 %, `tools/science` 87 %. `ops/*` and `worker.py` run only in the
worker subprocess, which coverage does not instrument, so they show 0 % although the tests
exercise them.
