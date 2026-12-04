# Day 17 Discovery & Innovation Engine v0: acceptance

Date: 2026-12-04. Every check below is an offline test: no network, no model, no paid service.

The problems are small synthetic specifications defined in `tests/test_discovery.py`. The main
one is a catalyst-yield question with these knowledge items:
- two source-supported claims that conflict;
- an assumption;
- two measurements of `k` that disagree;
- an unknown;
- a derived conclusion.

It also has a dataset, two candidate models, an ODE model and open questions. For the resource
measurements, the spec is synthetic and of maximum size.

**Nothing in these tests is a discovery.** The hypotheses are rule-generated proposals. The one
hypothesis that reaches `confirmed_in_scope` gets there only because the test, acting as the
user, recorded a measurement.

Classification:
- **fully implemented**: met within the stated V0 scope, by code and tests;
- **partially implemented**: met with a documented restriction;
- **deferred**: not built.

## Acceptance criteria

| # | Criterion | Classification | Evidence and restriction |
|---|---|---|---|
| 1 | Create a discovery problem | fully implemented | versioned `discovery.problem.v0`; each epistemic kind is checked against its provenance; references are validated (`test_spec_validation_and_epistemic_kinds`, `test_tools_go_through_guardian_and_persist`) |
| 2 | Map knowledge | fully implemented | layers, variables, polarity, relations, models, datasets, coverage; provenance kept on every item (`test_knowledge_map_preserves_provenance_and_layers`) |
| 3 | Identify evidence-supported gaps | fully implemented | 7 kinds, each with its sources and `novelty: local_only`; a conclusion no longer supports its own premise (`test_gap_detection_with_provenance_and_local_novelty`) |
| 4 | Generate competing hypotheses | **partially implemented** | 6 rules produce groups of alternatives; there is no consensus and `resolved: false`; rules that could not fire are listed (`test_multiple_competing_hypotheses_without_consensus`). Restriction: hypotheses come from templates, not from model-based understanding |
| 5 | Evaluate with explicit criteria | fully implemented | 8 weighted ordinal criteria, each level with its reason, maximum 29, `is_probability: false`, ranking within each group (`test_evaluation_criteria_and_heuristic_ranking`) |
| 6 | Design computational investigations | fully implemented | concrete tool steps with a decision rule stated in advance, cost and feasibility; measurements, experiments and literature are *requests* (`test_testability_and_investigation_planning`) |
| 7 | Science/simulation through Guardian | fully implemented | nested `tools.submit` with the parent execution; each child is authorized and audited, and a disabled tool cannot be reached (`test_investigation_runs_nested_guardian_checked_computations`, `test_model_evaluation_…`, `test_simulation_comparison_through_guardian`, `test_symbolic_model_comparison`, `test_engineering_and_programming_integration`) |
| 8 | Track status and provenance | fully implemented | guarded lifecycle; every transition is stored with its checks, actor and evidence (`test_lifecycle_transitions_and_verification_failures`, `test_investigation_runs_…`) |
| 9 | Store and retrieve projects | fully implemented | migration 0014 up/down; version-checked updates (409 `conflict`); deletion only by the user, audited (`test_model_evaluation_and_concurrent_update_conflict`, `test_migration_down_removes_the_tables`, `test_discovery_api`) |
| 10 | Traceable reports | fully implemented | 13 sections in English and Arabic, JSON and Markdown; suggestions are marked apart from verified findings; "No breakthrough or discovery is claimed." (`test_report_sections_and_arabic_handling`) |
| 11 | Hypothesis/knowledge distinction | fully implemented | hypotheses live in their own list with a label; only the user's `add_knowledge` adds knowledge; memory stores hypotheses as candidates (`test_hypothesis_never_silently_becomes_a_fact`, `test_add_knowledge_keeps_hypotheses_…`, `test_memory_integration_with_user_control`) |
| 12 | All tests pass | fully implemented | see "Test results" |
| 13 | CI passes | see the commit's CI run (recorded in the delivery report) | |

### Brief parts not covered by a criterion above

| Part | State |
|---|---|
| No numerical confidence without a defined method | the score is a published weighted sum of ordinal levels; the method text and `is_probability: false` appear in every evaluation and in the report |
| Never claim global novelty | gaps are `local_only`; `LOCAL_NOVELTY` appears in tool outputs and the report |
| Computational agreement is not truth | `confirmed_in_scope` is refused with `computational_only` until there is a source or measurement entry (test and live server) |
| No invented measurements | measurement steps are `evidence_request`s and are never run; the evidence entries for a measurement come only from the user's `add_knowledge` |
| No physical actions | the planner has no tool for them; the capabilities endpoint reports `runs_experiments: false` |
| Research | runs are imported with research provenance; the research report has a "Discovery projects" section that is never used as evidence (`test_research_import_and_link`) |
| Agents | the tooling layer proposes `discovery.start` from EN/AR cues; Verification flags reliance on a project; the Coordinator lists projects (`test_agent_proposes_discovery_and_verification_flags_it`) |
| Arabic | language detection, Arabic cues, Arabic report titles and labels (`test_report_sections_and_arabic_handling`; live server) |

## Defects found and fixed during acceptance

- **A derived conclusion supported its own premise.** The assumption "pressure is constant"
  counted as supported because a derived item listed it in `derived_from`. Items derived from
  an assumption are now excluded from that assumption's support, so it is reported as a
  `weak_assumption` gap.
- **The moderator hypothesis ranked `well_supported`.** It inherited the support of both
  conflicting sides. It now has no direct support (`supporting: []`, `compatible_with` both
  sides) and is classified `speculative`.
- **The relationship wording was ambiguous.** It is now phrased as "{b} increases as {a}
  increases".
- **The investigation crashed without SciPy (found by the base-install run).**
  `science.statistics` returns `inference` as a note string, not a dictionary, when SciPy is
  absent. Reading a p-value from it raised `AttributeError`, and the tool reported
  `internal_error`. Now the p-value is read only from a dictionary. The test helper uses the
  real no-SciPy shape, so the base-install suite covers the case.
- **Arabic cues missed definite-article forms.** Added "الفجوات المعرفية" and "الفرضيات".

## Test results

| Run | Result |
|---|---|
| Backend, full environment (`--extra scientific`) | 909 passed, 0 failed (≈ 5 min) |
| Backend, base install (`uv sync --locked`) | 804 passed, 105 skipped (scientific-only tests), 0 failed |
| `tests/test_discovery.py` | 24 passed |
| Frontend (`pnpm typecheck`, `pnpm test`, `pnpm build`) | clean, 65 passed, built |
| ruff check / format, mypy (224 files) | clean |
| import-linter | 21 contracts kept (new: "Discovery is a pure library") |
| secret scan | 493 files, 0 findings |

Coverage (statements and branches, full run): 89% overall.

Discovery modules:

| Module | Coverage |
|---|---|
| `report` | 100% |
| `__init__` | 100% |
| `knowledge` | 98% |
| `spec` | 96% |
| `lifecycle` | 95% |
| `project` | 95% |
| `understand` | 95% |
| `gaps` | 92% |
| `hypotheses` | 92% |
| `api/discovery` | 92% |
| `investigate` | 91% |
| `evaluate` | 90% |
| `tools/discovery` | 89% |
| `contradictions` | 86% |
| `evidence` | 78% |

Across the package, the service and the API, tests execute 94% of the 1 789 statements.

### Base installation

The library needs nothing beyond pydantic and the standard library.
`test_base_install_runs_the_library_without_optional_packages` runs a complete build and report
in a subprocess that blocks NumPy, SciPy, SymPy, mpmath and Pint. In that run, ODE simulation
and symbolic comparison steps are still planned but marked not executable. Without SciPy,
correlation has no p-value: the decision rule then uses the |r| threshold alone and says so
(`test_evidence_interpretation_rules`).

### End-to-end against a running server

`vector serve` ran with the default profile and a temporary data directory, driven over HTTP.
- With no token: 401.
- `POST /discovery/interpret` with an Arabic gap question → `is_discovery_request: true`,
  `language: ar`, draft spec with `Q1`, "nothing was run".
- `POST /discovery/projects` → 201, completed. Results:
  - 2 contradictions: `opposite_direction` and `measurement_disagreement`;
  - 10 gaps covering all 7 kinds, all `local_only`;
  - 23 hypotheses in 8 groups.
- H11 ("yield_ increases as stirring increases") evaluated at 18/29, `speculative`,
  `is_probability: false`.
- `investigate` H11 → a nested `science.statistics` call, `numerically_verified`, r = 1.0,
  outcome `supports`. The status moved automatically to `under_investigation`.
- The user moved it to `supported`. They also rejected H1, with a reason.
- `confirmed_in_scope` was refused with `computational_only`.
- The user added a measurement (`K40`) as supporting evidence. `confirmed_in_scope` then
  completed with its scope and limitations.
- Transitions recorded: proposed → under_investigation → supported → confirmed_in_scope, plus
  proposed → rejected. The actor is recorded on each.
- The Markdown report has all 13 sections. An Arabic project produces Arabic section titles.
- List and delete (204) work. The server log has no errors.

Preview profile:
- `POST /discovery/projects` → 403 (tools disabled);
- `scripts/smoke_hud.mjs` → all checks passed. The HUD was not changed.

## Resource measurements (CI container, not the reference Chromebook)

The maximum-size spec has:
- 300 knowledge items over 40 variables;
- 30 questions;
- a 20 × 500 dataset.

| measure | value |
|---|---|
| spec validation | 39–46 ms |
| library build under `tracemalloc` (map, contradictions, gaps, hypotheses, evaluation, plans) | 0.54–0.56 s, peak traced 3.0 MB |
| result | 62 contradictions, 80 gaps (cap), 60 hypotheses (cap) |
| project state JSON | 1.6 MB |
| `discovery.start` end to end (example / maximum) | 12–15 ms / 0.20–0.25 s |
| `discovery.investigate`, one nested statistics call | 0.9–1.0 s (computation worker) |
| report | 1–2 ms / 17–25 ms |
| process max RSS | 103 MB (83 MB before) |

Investigations run one at a time per service (a lock), with at most 8 steps each.

## Security audit

- **Guardian.** All 11 tools go through `ToolService` → Guardian with the new catalogue
  capability `discovery.analysis` (R0). The catalogue stays fail-closed.
  - Every nested computation is a separate `tools.submit`, authorized and audited in its own
    right, and linked to its parent execution.
  - Discovery cannot reach a disabled tool. It cannot call any tool outside the computational
    list.
- **Execution.** Nothing arbitrary runs. The library cannot import the OS, processes, the
  network or persistence (import contract). Expressions go only to the existing sandboxed
  science tools, which parse them.
- **User control.** Only the user can:
  - reject or confirm a hypothesis;
  - re-open a rejected or confirmed one;
  - add knowledge;
  - delete a project.

  The agents are not offered `add_knowledge` or `update_status`.
- **Concurrency.** Updates are version-checked (409); investigations are serialized.
- **Untrusted content.** Tool outputs keep the untrusted envelope. Imported research evidence
  keeps its provenance and verification status.
- **No new dependency, no network, no model call, no paid service.** The secret scan is clean.

## Deferred

- Model-based (LLM) hypothesis generation and semantic variable extraction.
- Running literature searches from a plan (`research.start` is proposed only).
- A cross-project knowledge graph.
- Causal inference beyond association tests.
- Calibrated probabilities (they would need validation data).
- Measurements on the reference Chromebook.
