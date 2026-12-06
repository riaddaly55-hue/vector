# Day 20 verification: parametric engineering design & optimization (V0)

Scope:

- `vector.design` (pure library);
- `vector.tools.design` (service and 9 tools);
- `vector.api.design`;
- migration 0016;
- the agent, Guardian and capability-registry wiring.

See [design-engine.md](../design-engine.md) for the design itself. Everything below ran offline:

- mock model providers only, and no model was called;
- no network;
- no paid service;
- no local model download.

Every challenge value is **synthetic and labelled** (`source.kind = synthetic`). No device was
built, measured or validated.

## Acceptance criteria

| # | Criterion | Evidence |
|---|---|---|
| 1 | Architecture converted to a parametric design | `design.create` from concept + architecture (`convert.draft`); tests `test_components_subsystems_interfaces_from_concept_architecture`, `test_concept_models_become_equations_with_provenance`, challenge |
| 2 | Components, subsystems, interfaces defined | 8 components, subsystems and 9 interfaces carried from the A3 architecture; spec validation of endpoints and members (`test_spec_structure_validation`) |
| 3 | Parameter source and uncertainty tracked | 8 origins with source rules, `required_source` for unknowns, ranges and uncertainties with basis (`test_parameter_provenance_rules`); synthetic values listed in verification and report |
| 4 | Equations and constraints represented | Equations with provenance and dimensional status; constraints with units, hard/soft and requirement traceability (`test_dimensional_checks_and_constraint_units`, `test_circular_equations_are_a_structural_problem`) |
| 5 | Bounded configurations generated | Full factorial or reduced design, ≤ 48 per round / 96 per version, pre-evaluation rejection (`test_config_generation_full_reduced_and_rejection`) |
| 6 | Evaluation through scientific tools | Every calculation is a nested `science.evaluate_model` call with its own verification status (`test_bracket_flow_through_tools_and_refinement_limits`, challenge) |
| 7 | Simulations run | Nested `science.simulate_ode` calls, eligible configurations first; `unavailable` without the extra (challenge test; base-install run below) |
| 8 | Sensitivity analysis performed | Local coefficients, interval spans, high-impact assumptions; `cannot_be_performed_responsibly` with unknowns (`test_sensitivity_library_plan_and_analysis`, challenge) |
| 9 | Multi-objective comparison | Pareto set, trade-offs, no winner without weights, weighted selection, cost never estimated, bounded refinement (`test_weights_justify_a_selection_and_unknowns_block_evaluation`, `test_comparison_never_estimates_cost`) |
| 10 | Traceable report | 18 sections with execution ids, sources and origins; every title asserted in the challenge |
| 11 | Design history kept | New version per change, diff, previous results summary, persisted `design_version` log (`test_versions_are_new_rows_and_derived_results_reset`) |
| 12 | Full test suite passes | See *Test results* |
| 13 | All CI jobs pass | See *CI* (5 jobs; new "Coverage D" step in the extras job runs the challenge with simulations) |

## End-to-end challenge: compact environmental monitoring device

Concept: the Day 19.1 environmental monitor, with temperature and humidity sensors, a
controller, a radio, a power supply and storage, and optional harvesting. It must weigh at most
300 g and run for at least 12 months. The concept is created and assessed, and architectures are
generated. The design is drafted from architecture **A3**.

1. **Draft (v1)**:
   - 8 components, 9 interfaces and the subsystems;
   - 2 constraints traced to requirements: R3 `operating_time ≥ 12 month` and C1 `mass ≤ 300 g`;
   - every component property the concept lacks becomes an `unknown` parameter with its
     required source (for example "datasheet or measurement of the selected radio link").

   Status: `draft`, because no equation defines `operating_time` or `mass` yet. This is honest:
   the draft is not structurally valid.
2. **Update (v2, user)**. The update adds a synthetic energy and mass model:
   - **Fixed and assumed values:** sensor, controller and radio-energy values (assumed, with
     relative or interval uncertainty or a valid range), plus enclosure and electronics masses.
   - **Unknowns until an option sets them:** cell energy and mass, harvest power, harvester mass.
   - **Variables:** messages per day {24, 48, 96}; cell {small 20 kJ/25 g, medium 40 kJ/50 g,
     large 80 kJ/110 g}; harvesting {none, small PV 0.4 mW/30 g}.
   - **Equations:** E1–E5 for average power, net power after harvesting, lifetime, mass and
     operating time.
   - **Objectives:** maximise lifetime, minimise mass, maximise messages per day.
   - **Dynamics:** stored energy with harvest, load and self-discharge over one year.

   Result: `specified`, dimensional coverage `full`, all constraint units compatible.
3. **Generate**: full factorial, 18 configurations, none rejected before evaluation.
4. **Evaluate**: one `science.evaluate_model` call computes 18 cases (`numerically_verified`).
   - K01 (small cell, no harvesting, 24 msgs/day): average power 0.8139 mW, lifetime
     9.344 months, mass 185 g. It **violates** R3.
   - **15 of 18** configurations are eligible. The 3 small-cell configurations without
     harvesting violate.
   - Three `science.simulate_ode` runs (K02, K03, K04, eligible first) converged and were
     numerically verified. Stored energy after one year: 5605 J, 11626 J and 23608 J.
5. **Sensitivity**: three `science.evaluate_model` calls cover the 3 configurations (Pareto set
   or eligible first).
   - Lifetime: most influential battery energy (S = 1), then harvest power (S ≈ 0.97 with PV).
     Sensor and controller power have S ≈ −0.37 to −0.73.
   - Mass: enclosure mass first.
   - All the leading inputs are **assumed**, so they are listed as high-impact assumptions.
6. **Optimise**:
   - Pareto set: 12 configurations.
   - Selection: **`not_selected`**, because there are several objectives without weights. The
     trade-offs are listed instead, for example "K02 better on mass; K04 better on lifetime".
   - Nothing to refine: there are no continuous variables.
7. **Verify**:

   | Level | Result |
   |---|---|
   | `structurally_valid` | passed |
   | `mathematically_evaluated` | passed |
   | `numerically_verified` | verified |
   | `simulation` | completed |
   | `engineering_constraints_satisfied` | `satisfied_in_model_by_15_configuration(s)` |
   | `experimentally_demonstrated` | **not_demonstrated** |
   | `manufacturing_readiness` | **not_assessed** |

   Twelve synthetic values are listed, and the unknown component properties are listed with
   their required sources.
8. **Report**: 18 sections, about 28 k characters. Its headline says nothing has been built,
   measured or validated, and that passing the model is not manufacturing readiness. The
   *Risks* section lists the high-impact assumptions, the constraints within 5 % of their limit
   (C1 at 300 g for the large cell with PV) and the synthetic values. The *Recommended next
   investigation* section asks for datasheets or measurements and a bench test of the energy
   budget.

Every calculation, simulation and sensitivity record is a separate, Guardian-checked tool
execution whose `origin.parent_execution` is the design call. The test asserts this for each
id. The version history shows v1 (draft from the concept, with its concept version) and v2.

## Security audit

- **Guardian.** All 9 tools need `design.analysis` (R0) and go through the tool service:
  argument validation (unknown fields refused), audit, persistence, and taint inspection of the
  text output. Nested computations need `compute.structured`, as before.
- **No code execution.** Expressions are data for the scientific engine. Validation refuses
  forbidden content (`__`, attributes, imports, strings). `vector.design` imports no process,
  network, file or dynamic-import module (import-linter contract, 23 contracts kept).
- **No invented values.** A missing value is `unknown`, and an option or a user change must set
  it. Agents cannot enter or change values attributed to the user, a measurement or a
  manufacturer (403 `user_decision_required`). The check compares the resulting specification,
  so `set`, `add` and `replace` are all covered. This was found during testing: the first
  version checked only the change payload, and missed `set`.
- **Bounded.** The limits are:
  - variables ≤ 8 and levels ≤ 7;
  - configurations ≤ 48 per round and ≤ 96 per version;
  - batches of ≤ 50 cases and 40 definitions;
  - ≤ 3 simulations and ≤ 3 sensitivity configurations with ≤ 16 inputs;
  - ≤ 2 refinement rounds (`rounds: 5` is refused);
  - ≤ 8 nested calls per design call (`limit_exceeded`), plus the tool service's depth 3 and
    40 children;
  - cancellation checked before each nested call (`cancelled`);
  - output bounded at 150 kB (report 350 kB) and report ≤ 120 k characters.
- **User-only actions.** Deleting a design and adding a memory are user-only; the API audits
  both.
- **Hazardous or rejected concepts.** Refused (`hazardous_application`, `invalid_state`).
- **Secret scan.** `scripts/scan_secrets.py`: 0 findings.

## Resource measurements (development container, Python 3.12, with the scientific extra)

| Measure | Value |
|---|---|
| Import of `vector.design` (+ report, optimise) | 0.27 s |
| Challenge flow, create → report (8 tool calls, 7 nested) | 6.2 s total |
| — `design.evaluate` (1 calculation + 3 simulations, worker start-up included) | 2.9 s |
| — `design.sensitivity` (3 calculations) | 2.9 s |
| — every other design call | ≤ 0.13 s |
| Base install (no scipy): `design.evaluate` with simulations unavailable | 0.34 s |
| Python heap peak during the flow (tracemalloc) | 3.2 MiB |
| Process max RSS before → after the flow | 85 → 92 MiB |
| Stored design state (JSON) | 223 KiB |
| Report | 28 288 characters |

No new runtime dependency. The base install runs the library, configuration generation,
evaluation, sensitivity, comparison, verification and the report. Only simulation needs the
optional extra.

## Changed tests (behaviour change, not weakening)

- `tests/test_tools.py::test_registry_validation_versions_and_health`: 69 → 78 tools (9 design
  tools); "design" added to the expected categories.
- `tests/test_tools.py::test_tool_api`: 69 → 78 listed tools.

No other existing test was changed.

## Test results and coverage

- **Full backend suite (scientific extra installed):** 999 passed, 0 failed (6 min 52 s).
  Total line and branch coverage is 89 %.
- **`tests/test_design20.py`:** 19 tests. Coverage of `vector.design`, `vector.tools.design`
  and `vector.api.design` together is 87 %.

  | Module | Coverage |
  |---|---|
  | configs | 96 % |
  | project | 93 % |
  | optimize | 91 % |
  | sensitivity | 90 % |
  | verify | 90 % |
  | model | 89 % |
  | spec | 88 % |
  | API | 88 % |
  | report | 87 % |
  | tools | 86 % |
  | convert | 79 % |
  | evaluate | 79 % |

- **Base install (no sympy, numpy, scipy or pint):** `test_design20.py` and `test_tools.py`
  give 41 passed and 1 skipped. The skip is the challenge, which needs the simulation extra
  and runs in the CI extras job. A subprocess test with the optional packages blocked runs the
  library from specification to report.
- **Static checks:** ruff check and format, mypy (266 files) and import-linter (23 contracts)
  are clean.
- **The registry-count test** (`test_kernel.py::test_roadmap_counts_match_the_registry`)
  required the roadmap count update: M2 went from 19 to 20 with `design.engine`. The doc
  changed, not the test.

## Remaining limitations

- **Sensitivity** is local and one-at-a-time. It is not global sensitivity, not Monte Carlo and
  not a reliability or safety result. It also perturbs user-supplied constants (such as the
  length of a day) like any other input, which are listed with their origin.
- **Optimisation** is a bounded grid refinement around the Pareto set. There is no gradient,
  evolutionary or global search, and categorical choices are only narrowed.
- **No component or material database.** Every property is supplied with its source or stays
  unknown.
- **Dimensional checks** use the concept engine's grammar. Constructs outside it are
  `not_checkable`.
- **Conversion from a concept** only maps what the concept states. Constraint quantities rarely
  have equations until the user adds a model, so a converted draft is normally not yet
  structurally valid.
- **Manufacturing readiness, tolerances, cost and experimental validation** are out of scope
  and never claimed.
