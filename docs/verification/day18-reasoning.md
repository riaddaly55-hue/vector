# Day 18 Scientific Reasoning & Hypothesis Intelligence V1: verification

Date: 2026-12-06. Every check below is an offline test: no network, no real model, no paid
service. Model-assisted paths use scripted mock providers through the real Model Router,
Guardian and policy.

The test problems are small synthetic specifications:
- the Day 17 catalyst-yield project (`tests/test_discovery.py`);
- a fertiliser/growth/rainfall project whose dataset is constructed so that the
  fertiliser–growth correlation (r ≈ 0.81) is fully explained by rainfall (partial r ≈ 0);
- English and Arabic problem descriptions.

**Nothing here is a discovery.** Hypotheses are proposals. Model proposals are labelled
"HYPOTHESIS (model-proposed, unverified; not a finding)" and are never promoted automatically.

Classification:
- **fully implemented**: met within the stated V1 scope, by code and tests;
- **partially implemented**: met with a documented restriction;
- **deferred**: not built.

## Audit summary (before implementation)

| Area | Finding | Decision |
|---|---|---|
| Discovery V0 | rule-based templates; variables detected lexically; no causal model; hypotheses edited only through the lifecycle | extend the pure library (new modules); keep the V0 API and schemas; add `superseded` to the lifecycle |
| Research and Memory | research evidence imported as items with provenance; memory stores hypotheses as candidates | reuse; memory skips superseded versions and labels model proposals |
| Scientific computing / simulation | `science.statistics` (simple correlation and regression only), `science.evaluate_model`, `science.simulate_ode` in a resource-limited worker | partial correlation computed as three correlations plus one `evaluate_model` call; model scans reuse `evaluate_model` / `simulate_ode` |
| Model Router | streaming with policy, privacy, budget and Guardian authorization inside the model client; research already uses it | reuse; one call per task through `DiscoveryService._model_json`, which never raises |
| Agents / Coordinator | the coordinator takes `verifiers[0]`; adding a second verifier-kind agent would displace verification | the critic is a *specialist* added explicitly after `science`, outside the detected categories |
| Guardian / nested tools | `tools.submit(..., within=parent)` makes each computation a separately authorized child call | reuse for the confounding check and model scans |
| Arabic / English | EN/AR cue detection exists (`memory.text.language`) | EN/AR patterns in `semantics`; bilingual messages and report titles |
| Tests / constraints | base-install test blocks optional packages; import contracts keep `vector.discovery` pure | new modules import only `re`, `math`, `copy`, `json`, pydantic and the library itself; the 21 contracts still hold |

## Success criteria

| # | Criterion | Classification | Evidence and restriction |
|---|---|---|---|
| 1 | Understand a problem semantically | **partially implemented** | `semantics.understand` gives the objective and its type, variables with roles, relationships (direction, causal vs associational, observation/question/supposition, grounded sentence), measurements, constraints, ambiguities and missing information, in EN and AR (`test_semantic_frame_in_english`, `test_semantic_frame_in_arabic`, `test_ambiguity_and_missing_information`). Restriction: patterns, not general language understanding; no coreference; first pattern per sentence |
| 2 | Generate competing hypotheses | **partially implemented** | V0 rules plus optional model proposals through the Router, validated (rationale, assumptions, uncertainty, citations, no certainty/novelty wording, flagged new variables, no duplicates) and placed in a competing group (`test_model_hypotheses_through_the_router`, `test_model_output_validation_rules`). Restriction: beyond-template hypotheses need a configured model; tested with mock providers only |
| 3 | Explain the reasoning behind each | fully implemented | model proposals carry `rationale`, `assumptions`, `uncertainty` and `uncertainty_reason`; rule hypotheses carry their rule, basis items and plan; citations keep their `rule_check` |
| 4 | Identify causal assumptions and limitations | fully implemented | CA1–CA6 per pair with status and basis; confounders; alternative explanations; `causal_claim_allowed` only with interventional support; unmeasured confounding never marked addressed (`test_correlation_never_yields_causation`) |
| 5 | Trace conclusions to evidence | fully implemented | every criticism, refinement, model citation and causal check lists the ids it rests on; nested tool records link to their parent (`test_causal_check_runs_nested_guardian_checked_computations`, `test_refinement_keeps_history_and_supersedes`) |
| 6 | Compare explanations | fully implemented | coverage, consistency and evidence balance with computational and empirical evidence kept apart (`test_competition_finds_discriminating_predictions_and_tests`) |
| 7 | Design discriminating investigations | **partially implemented** | discriminating vs shared predictions, tests with outcome tables, model scans locating where models differ (`test_model_discrimination_scan_arguments`, `test_compare_tool_scans_models_through_guardian`). Restriction: algebraic scans for one input variable; tests come from planned steps |
| 8 | Critique its own conclusions | **partially implemented** | critic library with ten categories, `critique_text` for claims, `discovery.critique` tool, and the Scientific Critic agent running after science (`test_critic_on_project_and_on_text`, `test_critic_flags_affirming_the_consequent_and_overconfidence`, `test_critic_agent_runs_after_science_and_challenges_it`). Restriction: it judges how claims are supported, not whether they are true |
| 9 | Refine hypotheses when evidence changes | fully implemented | new version with reason, diff and evidence; old version `superseded` and kept; lineage; proposals never applied automatically; confirmed or rejected hypotheses need the user (`test_refinement_…`, `test_confirmed_hypothesis_refinement_needs_the_user`, `test_refinement_proposals_are_not_applied`) |
| 10 | Preserve integrity | fully implemented | see "Security" |

## Security

| Requirement | Evidence |
|---|---|
| All tool calls go through Guardian | six new tools under `discovery.analysis`; every nested computation is a child `tools.submit`; audit chain verified (`test_reasoning_tools_are_guardian_checked`, `test_causal_check_…`) |
| No arbitrary code execution | expressions go through the existing safe expression language; the partial-correlation formula is a constant; variable names are validated identifiers (an injection attempt is refused as `invalid_arguments`) |
| No unauthorized network access | the library has no network imports (import contract); model calls go only through the Router; the proxy allowlist is unchanged |
| No capability bypass | agents propose tools and Guardian decides; the critic proposes rules-mode `discovery.critique` only |
| No automatic promotion | model hypotheses start `proposed`, labelled `origin: model`; citations count as support only after a rule check; memory stores open hypotheses as candidates and never superseded ones |
| Provenance and audit trails | refinement records, `model_runs` (provider, model, decision ids, accepted, rejected), causal checks with execution ids, critiques with timestamps |
| Unavailable providers handled | no router, routing error, Guardian refusal (`FORBIDDEN`), stream failure and invalid output each return rules results with `model_assist.status` (`test_guardian_refusal_and_unavailable_router_degrade_gracefully`, `test_invalid_model_output_is_repaired_once_then_rejected`) |
| Confidential data | a confidential request with only a cloud model available routes nowhere and the provider receives nothing (`test_confidential_data_is_not_sent_to_a_cloud_model`) |
| Base-install compatibility | the reasoning library runs with SymPy, mpmath, NumPy, SciPy and Pint blocked (`test_reasoning_library_without_optional_packages`), and the whole suite runs on the base install (see below) |

## Test results

| Gate | Result |
|---|---|
| Backend, scientific install (`pytest --cov=vector`) | 933 passed (before the last validator test), 1 warning; total line coverage 89%. New modules: `refine` 96%, `causal` 93%, `api/discovery` 93%, `agents/critic` 89%, `compete` 82%, `semantics` 78%, `critic` 74%, `modelassist` 64% (raised by `test_model_understanding_and_critique_validators`) |
| Backend, base install (no SymPy/mpmath/NumPy/SciPy/Pint) | 829 passed, 105 skipped (optional extras), 0 failed |
| Day 18 tests (`tests/test_reasoning18.py`) | 25 passed, scientific and base install |
| ruff check / ruff format --check / mypy (231 source files) | clean |
| import contracts (`lint-imports`) | 21 kept, 0 broken; `vector.discovery` stays a pure library |
| secret scan | 514 files, 0 findings |
| frontend typecheck / vitest | clean / 65 passed (no frontend change; the HUD is untouched) |
| live end-to-end against `vector serve` (default profile, temporary data dir) | the routes below were exercised: |

The live end-to-end run exercised these routes:
- `/understand`: Arabic frame returned, with `model_assist: unavailable` (no eligible model);
- causal analysis: `association_only`, causal claim not allowed, confounder rainfall;
- causal check: `explained_by_third_variable`, r = 0.811, partial r ≈ 0, 4 nested executions;
- critique: `serious_issues` for a claim, with causal overreach and the third variable named
  against the project;
- compare with model scan: `completed`, discriminating range 20–70;
- refine: 201, H11 → H24; lineage [H11 v1 superseded, H24 v2 proposed];
- `generate mode=model`: rules results kept, `model_assist: unavailable`;
- the report's "Scientific reasoning" section lists the refinement and the superseded version.

Changed existing tests, all because behaviour changed and none weakened:
- `test_agents.py`:
  - the catalogue now lists ten agents;
  - the acceptance run checks that the critic runs after science and before verification;
  - a failed upstream skips the critic;
  - the agent API lists 10 agents.
- `test_tools.py`: 58 registered tools (52 + 6).
- `test_discovery.py`:
  - capabilities list 17 tools;
  - the report has 14 sections.

## Resource measurements

These figures come from the development container, not from the reference device. The "max
spec" is the Day 17 synthetic maximum: 300 items, 40 variables, a 20-column dataset with 500
rows, 30 open questions.

| Operation | Time | Peak traced memory |
|---|---|---|
| `semantics.understand`, EN, 2,585 characters / 90 sentences (66 relationships) | 39 ms | 0.2 MB |
| `semantics.understand`, AR, 1,889 characters / 60 sentences | 17 ms | 0.1 MB |
| `causal.analyse`, max spec (60 pairs) | 77 ms | 0.3 MB |
| `compete.compare_group`, 4 members | 4 ms | < 0.1 MB |
| `critic.critique`, 60 hypotheses (43 criticisms) | 7 ms | < 0.1 MB |
| `critic.critique_text` against the max project | 25 ms | 0.8 MB |
| `refine.refine` + `reevaluate`, max project | 96 ms | 1.2 MB |
| `discovery.causal_check` (4 nested worker computations) | 3.2 s | worker-bound |
| `discovery.compare_hypotheses` with model scan (1 nested call) | 0.53 s | worker-bound |
| `discovery.critique` tool, max project | 0.19 s | — |
| report, max project, 14 sections | 27 ms | — |

Process max RSS: 110 MB (81 MB before the service runs).

No dependency was added and no local model is used.

## Limitations (honest)

- Semantic understanding is pattern-based in two languages:
  - "reaction yield" and "yield" become two variables;
  - long or nested sentences can be missed.
- Causal status depends on the recorded `design` and item polarity:
  - study quality, randomisation and blinding are not read;
  - the confounding check adjusts for one measured variable.
- The critic finds rule-detectable problems only. A `no_issues_found` verdict does not establish
  a conclusion.
- Model assistance is wired, validated and tested with mock providers only:
  - its quality with a real model has not been evaluated;
  - no paid model was called.
- The Scientific Critic does not re-run on follow-up assignments; verification does.
- An agent may refine an open hypothesis. The actor is recorded and the old version kept;
  superseding a confirmed or rejected hypothesis is user-only.
