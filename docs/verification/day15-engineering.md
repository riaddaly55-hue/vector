# Day 15 Engineering Intelligence v0: acceptance

Date: 2026-12-04. These are offline tests only: no network, no model, no paid service.

The analyses here use textbook test problems:
- a mass-spring-damper;
- a cooling block;
- a tie rod;
- a pump motor's energy use.

All values in them are supplied by the tests. **Engineering feasibility is not established by
any of them**, and no result is presented as a real design decision.

## Day 15.1 closure review (re-checked against code and tests)

Classification:
- **fully implemented**: the criterion is met within the stated V0 scope, by code and tests;
- **partially implemented**: met with a documented restriction that limits it;
- **deferred**: not built.

| # | Criterion | Classification | Restriction or note |
|---|---|---|---|
| 1 | Receive a structured problem | fully implemented | |
| 2 | Extract and organise requirements | **partially implemented** | rule-based EN/AR; a numeric criterion links only to a quantity named by its exact identifier, otherwise it is reported unlinked |
| 3 | Identify constraints and missing information | fully implemented | constraints stated in free text follow the restriction of #2 |
| 4 | Develop multiple candidates | **partially implemented** | supplied candidates or a bounds grid (2–3 levels, ≤ 12); no design synthesis or optimisation (deferred) |
| 5 | Evaluate with engineering criteria | fully implemented | within the four templates and declared models; units are labels, never converted |
| 6 | Calculations through Guardian | fully implemented | |
| 7 | Simulations through Guardian | fully implemented | needs the `numerical` extra; without it each simulation is reported `dependency_unavailable` and the analysis is not completed |
| 8 | Compare results | fully implemented | |
| 9 | Uncertainties and unsupported conclusions | fully implemented | uncertainty *propagation* is deferred; uncertainties are listed, not quantified |
| 10 | Traceable report | fully implemented | |
| 11 | Persist and retrieve | fully implemented | |
| 12 | All tests pass | fully implemented | see "Test results" |

Integration items from the Day 15 brief:

| Item | Day 15 state (`d9c3ead`) | Day 15.1 |
|---|---|---|
| Memory | **not integrated** (documented as partial: "no new memory behaviour"), although the brief asked for it | implemented: user-initiated project references; conclusions are candidates; ids in provenance (`test_memory_references_engineering_analyses`, `test_engineering_memory_api`) |
| Research report | partial: analyses listed by `GET /research/{id}`, but no report section | implemented: `engineering` list and `## Engineering analyses` section (`test_research_report_has_an_engineering_section`) |
| Engineering agent | implemented | it also carries upstream computed findings forward |
| Planning agent | **gap**: upstream results reduced to "Considered results of X" (verification status lost) | partial: computed findings relayed verbatim with ids, status and evidence; no plan execution (`test_engineering_and_planning_agents_relay_computed_results`) |
| Verification agent | implemented for direct findings | also for relayed findings |
| Mathematics, Scientific, Data Analysis agents | unchanged; they run before engineering and their tools are reused | no change needed |
| Coordinator | implemented | unchanged |
| Capability maturity | registry M1 vs roadmap "partial" for simulation and engineering | both M2 ("implementation started"), deferred parts listed; a test keeps roadmap counts equal to the registry |

Deferred, not built:
- invention and concept-realization pipelines;
- CAD, circuits and BOM;
- FEM, CFD and buckling;
- optimisation;
- uncertainty propagation;
- unit conversion;
- automatic memory writes (by design).

## Acceptance criteria

All tests below are in `tests/test_engineering.py` unless another file is named.

**1. Receive a structured engineering problem**
- `test_specification_is_strict_and_versioned`: `engineering.problem.v0`. It refuses:
  - extra keys and a wrong schema version;
  - duplicate names and ids, and unknown references;
  - candidates setting undeclared variables;
  - unparsable expressions;
  - assumed values without an assumption, and costs without a source.
- `test_engineering_api`: `POST /engineering/analyses`.
- `test_interpret_english_and_arabic_engineering_requests`.

**2. Extract and organise requirements**
- `test_requirements_are_extracted_in_english_and_arabic`: must/should/may, the operators
  ≤ < ≥ > between, Arabic word order and Arabic-Indic digits. A number with no named quantity
  stays unlinked.
- `test_requirement_coverage_and_normalisation`: extracted RX ids; coverage
  verifiable/not_verifiable; requirement_coverage fails for unverifiable *must* requirements.

**3. Identify constraints and missing information**
- `test_constraint_evaluation`: satisfied, violated, unknown, unit mismatch and near limit,
  covering strict, equal-with-tolerance and between conditions.
- `test_missing_information_is_reported_never_invented`:
  - missing template input and unproduced objective;
  - results without values;
  - status incomplete and missing_parameters failed;
  - an optional price is listed, not missing, until a needed quantity depends on it.
- `test_model_resolution`.

**4. Develop multiple candidate solutions**
- `test_model_resolution`: bounds grid G1…G3 at the bounds and the midpoint, `origin: generated`.
- Supplied candidates appear in the energy, axial and mass-spring-damper tests; the thermal test uses the `baseline` candidate.

**5. Evaluate candidates with engineering criteria**
- `test_axial_member_constraints_exclude_a_candidate`: a stress limit excludes a section.
- `test_thermal_analysis_and_assumption_validity`: the Biot validity condition; a violated
  assumption → `model_assumption_violated`.
- `test_mass_spring_damper_analysis_calculates_and_simulates`.

**6. Invoke calculations through Guardian**
- `test_engineering_tools_go_through_guardian_and_persist`:
  - nested `science.evaluate_model` with `parent_execution` and `engineering_analysis` in its
    origin;
  - audit entries `execute:science.evaluate_model` and `execute:engineering.analyze`;
  - the computation record is linked by execution id;
  - a disabled calculation tool is refused inside the analysis and reported.
- `test_nested_calls_need_a_running_parent`.

**7. Invoke simulations through Guardian**
- `test_simulations_in_an_analysis_are_guardian_checked`:
  - two nested `science.simulate_ode` executions;
  - a disabled simulation tool → refused and reported; the analysis is incomplete, not
    fabricated.

**8. Compare results**
- `test_comparison_selects_only_when_justified`:
  - single criterion → selected;
  - unweighted multi-criteria → not selected, with Pareto set and trade-offs;
  - equal scores → tie;
  - zero weights → not selected;
  - one eligible → sole_eligible;
  - mixed currencies → cost not compared.
- `engineering.compare` re-comparison in the tools and API tests.

**9. Identify uncertainties and unsupported conclusions**
- `test_verification_never_supports_feasibility_or_safety`:
  - `feasible` and `safe` claims are unsupported;
  - contradicted condition claims are detected;
  - `unsupported_conclusions` fails;
  - disclosure fails when limitations or uncertainties are removed.
- `test_failed_and_refused_computations_are_reported`.
- The verification agent flag in `test_agents_propose_and_report_engineering_analyses`.

**10. Generate a traceable engineering report**
- `test_energy_analysis_without_optional_packages_needed`:
  - 12 numbered stages;
  - values labelled supplied/calculated with computation ids;
  - a Markdown report with requirements, results, comparison, verification and provenance
    sections, and the feasibility statement at the top and bottom;
  - a bounded text.
- API `report?format=markdown|json`.

**11. Persist and retrieve analyses**
- `test_engineering_tools_go_through_guardian_and_persist`: reopen the database, read the record,
  list by status.
- `test_migration_down_removes_the_table`: migration 0012 down/up.
- `test_research_lists_linked_analyses`.
- API list, get and sections.

**12. Pass all tests**
Day 15.1 results:
- Full suite with extras: **860 passed** (Day 15: 855).
- Base install (no SymPy, NumPy, SciPy or Pint): **757 passed, 103 skipped** (Day 15: 752 / 103).
- Frontend: typecheck, 65 tests passed, build.
- lint, format, mypy, import contracts (19 kept), secret scan: clean.
- End to end against a running server (`vector serve`, offline):
  - `POST /engineering/analyses` with a research id: 3 computations, all numerically verified;
  - `POST /engineering/analyses/{id}/memory`: 1 system record and 3 inference candidates;
  - `GET …/memory` lists them with their references;
  - the research report has `## Engineering analyses` before Hypotheses.
- HUD smoke (`scripts/smoke_hud.mjs`, preview profile): all checks passed, with no HUD change.
- CI: see the commit's run, recorded in the Day 15.1 report.

## Required test areas

| Area | Test(s) |
|---|---|
| specification validation | `test_specification_is_strict_and_versioned`, `test_evaluate_model_spec_is_strict` |
| requirements extraction | `test_requirements_are_extracted_in_english_and_arabic`, `test_requirement_coverage_and_normalisation` |
| missing information | `test_missing_information_is_reported_never_invented`, `test_model_resolution` |
| constraint evaluation | `test_constraint_evaluation`, `test_axial_member_constraints_exclude_a_candidate` |
| candidate comparison | `test_comparison_selects_only_when_justified` |
| model validation | `test_model_resolution`, `test_evaluate_model_in_process` (dependency order, domain errors, missing inputs, cycles refused) |
| scientific engine integration | `test_evaluate_model_in_process`, `test_energy_analysis_without_optional_packages_needed`, `test_engineering_tools_go_through_guardian_and_persist` |
| simulation integration | `test_mass_spring_damper_analysis_calculates_and_simulates` (simulated metrics; cross-check final displacement vs F/k passes), `test_thermal_analysis_and_assumption_validity`, `test_simulations_in_an_analysis_are_guardian_checked` |
| provenance | computation and execution ids in results, provenance section, nested origins (`test_engineering_tools_go_through_guardian_and_persist`) |
| verification failures | `test_verification_never_supports_feasibility_or_safety`, `test_failed_and_refused_computations_are_reported`, `test_missing_information_is_reported_never_invented` |
| Guardian enforcement | invalid arguments refused, disabled tools refused (top level and nested), audit chain verified |
| persistence | `test_engineering_tools_go_through_guardian_and_persist`, `test_migration_down_removes_the_table` |
| API authorisation | `test_engineering_api` (401 without a token), `test_engineering_api_respects_disabled_tools` (403) |
| Arabic and English | `test_requirements_are_extracted_in_english_and_arabic`, `test_interpret_english_and_arabic_engineering_requests` |
| base install | `test_base_install_without_scientific_packages`: optional imports blocked; the energy analysis is calculated with status `computed`; simulations fail with `dependency_unavailable` and the analysis is not completed; no optional module is loaded. Also the full base suite |
| agents and research | `test_agents_propose_and_report_engineering_analyses`, `test_research_lists_linked_analyses`, `test_engineering_and_planning_agents_relay_computed_results`, `test_research_report_has_an_engineering_section` |
| memory (Day 15.1) | `test_memory_references_engineering_analyses` (persistence, retrieval, confirmation, rejection, deletion, privacy, restart), `test_engineering_memory_api` |
| maturity consistency (Day 15.1) | `test_kernel.py::test_roadmap_counts_match_the_registry` and the M2 assertions in `test_kernel.py` |

## Coverage (full suite with extras)

| Module | Coverage |
|---|---|
| `engineering/analysis.py` | 92% |
| `engineering/compare.py` | 97% |
| `engineering/constraints.py` | 92% |
| `engineering/model.py` | 93% |
| `engineering/report.py` | 85% |
| `engineering/requirements.py` | 92% |
| `engineering/spec.py` | 91% |
| `engineering/templates.py` | 100% |
| `engineering/understand.py` | 85% |
| `engineering/verify.py` | 83% |
| `scientific/ops/model.py` | 88% |
| `tools/engineering.py` | 92% |
| `api/engineering.py` | 93% |
| whole backend | 90% |

## Implemented versus partial

| Item | Status |
|---|---|
| strict versioned specification | implemented |
| requirement extraction | partial: rule-based EN/AR; links a criterion only to a quantity named by its identifier |
| constraints, missing information, assumptions | implemented within the specification; validity conditions are checked only where stated |
| models | partial: four templates plus declared algebraic/ODE models; no FEM, CFD, circuits or CAD |
| candidate generation | partial: bounds grid only, not optimisation |
| comparison | implemented: selection only when justified |
| calculations and simulations | implemented through the existing tools (nested and Guardian-checked); nothing duplicated |
| verification | implemented: nine checks plus claims; never more than "checks passed in the stated model" |
| reports | implemented: Markdown, JSON and bounded text; research report section (Day 15.1) |
| persistence and API | implemented: migration 0012 and `/api/v1/engineering` |
| agents | partial: the engineering agent proposes and reports; planning and engineering relay computed results with their status (Day 15.1); verification flags, including relayed results; the coordinator lists. Mathematics, scientific and data-analysis agents are unchanged, and nothing executes plans |
| memory | implemented (Day 15.1): user-initiated project references; nothing is written automatically |
| units | partial: labels compared as written, no conversion |
| uncertainty propagation | not implemented |
| feasibility or safety | **never established**, by design |
