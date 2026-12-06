# Day 19.1 verification: concept intelligence enhancement

Scope: the existing `vector.concepts` package and its integration (`vector.tools.concepts`,
`vector.api.concepts`, the tool service). No new engine and no HUD change. Everything below was
run offline: model assistance uses scripted mock providers through the real Model Router, and
research uses the real Research engine against a local fixture server on `127.0.0.1` whose
pages are labelled "SYNTHETIC TEST FIXTURE". No paid API, real model provider or external
website was used. Tests: `backend/tests/test_concepts191.py` (20 tests).

## Acceptance criteria

| # | Criterion | Evidence |
|---|---|---|
| 1 | Mock model assistance works | `test_model_assisted_create_through_the_router`: `concepts.create` with `mode=auto` routes through the Model Router to a scripted provider; accepted items carry origin `inferred`, `confirmed: false`, source kind `model` and the router decision id; the provider received the system prompt forbidding invented numbers. `test_assist_tool_proposals_apply_and_architectures`: proposals stored without changing the spec; agent `apply` → `user_decision_required`; user apply → major change; model architectures appended as `origin: model` and kept across regeneration. |
| 2 | Fallback works | `test_invalid_output_is_repaired_once_then_falls_back` (one repair round succeeds; a second invalid answer keeps exactly the rule-based draft, run recorded with `fallback`), `test_unavailable_refused_and_private_model_paths` (FORBIDDEN → `refused`; no router → `unavailable`; a confidential concept with only a cloud model → `unavailable`, cloud provider never called), `test_oversized_model_answer_is_bounded`. |
| 3 | Structured components exist | `test_structured_architectures_for_the_challenge_concept`, `test_material_flows_and_hypothetical_user_components`: subsystems, components with status/inputs/outputs/parameters/failure modes, interfaces, energy/material/information flows, boundary flows, engineering constraints, unresolved questions; parameters stay `unknown`; several candidates, none selected. |
| 4 | Research tasks preserve provenance | `test_research_tasks_preserve_source_provenance`: agent start refused; user start creates a research run whose retrievals wait for Guardian approval; imported evidence keeps research/run/source/evidence ids, URL, provider, and the scholarly record's authors and publication date; task link and relevance class kept; re-import adds nothing; report shows the task and "Novelty is not assessed". `test_research_relevance_classes`. |
| 5 | Physical model checks run where supported | `test_dimensional_checks_and_statuses`, `test_dimensions_full_coverage_dynamics_and_safety`: consistent, inconsistent (`P + t`, `exp(P)`), partially checked, not checkable, no reference; ODE right-hand sides compared with state/time; targets checked. |
| 6 | Unknown dimensions stay unknown | A parameter without a unit has dims `unknown`, unit `None`, is listed in `unknown_dimensions`, and makes dependent equations `partially_checked`; coverage `partial` with "not a full verification". |
| 7 | Feasibility assessments keep evidence and limitations | `test_evidence_tiers_and_conservative_verdicts`: six tiers with reasoning; catalogue-only support → `insufficient_evidence`; citing every working class → `supported_by_cited_evidence` with "not a demonstration"; contradicting evidence → `contested`; research class → theoretical extension; inherited conflict → `conflicts_with_established_principles`; five feasibility levels kept, experimental `not_demonstrated`. |
| 8 | End-to-end run completes | `test_end_to_end_environmental_monitor_challenge` (below). |
| 9 | Guardian and resource restrictions enforced | `test_nested_calls_are_bounded_and_never_recursive`, `test_research_start_limits_and_permissions`, user-only apply/start, Guardian audit chain verified at the end of the challenge. |
| 10 | Existing tests intact | Full suite green (see Test results). Two count assertions changed (below). |

## End-to-end challenge: compact environmental monitoring device

Idea: "A compact environmental monitoring device that measures air temperature and humidity
outdoors and transmits data by radio. It must weigh no more than 300 g and operate for 12
months without battery replacement." All numeric inputs beyond the idea are synthetic values
supplied as the user (labelled synthetic in the test), not data about real products.

1. Interpret: rules plus mock model (`auto`): model status `completed`; ungrounded, numeric,
   novelty and unknown-domain items rejected with reasons.
2. Requirements: mass ≤ 300 g, operating time 12 months extracted with units.
3. Missing information: unknowns listed (energy source, sensing power, interval, …).
4. Competing architectures: ≥ 3 generated (stored energy only; ambient harvesting with storage
   buffer) plus one model-proposed hypothetical candidate; none selected.
5. Existing technologies: temperature sensor, humidity sensor, low-power radio, battery,
   supercapacitor, photovoltaic cell, microcontroller (catalogue classes, no figures).
6. Research tasks: planned in five categories; one started by the user, retrievals approved,
   evidence imported with citation provenance.
7. Engineering requirements: mass and time constraints allocated to subsystems.
8. Calculations: energy budget model evaluated per candidate as nested
   `science.evaluate_model` calls (child records carry `parent_execution`), with ranges from
   the synthetic parameter ranges.
9. Simulation: stored-energy ODE for the harvesting candidate (A3) simulated when SciPy is
   installed (it is in CI's scientific job and the development container); skipped otherwise.
10. Comparison: five feasibility levels per candidate; overall verdicts limited to
    insufficient evidence / speculative / targets not met in model; experimental level
    `not_demonstrated`; no winner.
11. Prototype roadmap: status `proposed`, `construction_instructions: false`.
12. Report: 18 sections with research task, units, evidence basis, flows, model assistance
    and "Not demonstrated".

Nothing was built, measured or validated; the device is not claimed to be feasible.

## Security and hardening audit

- **Nesting:** `ToolService.submit(within=…)` refuses depth > 3 or > 40 children per parent
  (`nesting_limit`, 429) and any tool already in its chain (`recursive_call`, 409). Lineage is
  cleaned in `finally`.
- **User-only actions:** applying model interpretations, starting research, major spec
  corrections and status changes require a `user:` actor.
- **Model output:** strict schema, one repair, bounded raw text (40,000 characters), at most 4
  architectures, last 20 runs kept; rejected items are recorded with reasons; no item can
  change a user statement, remove a principle conflict or add a value to a parameter.
- **Privacy:** the strictest privacy of the concept and its linked research is passed to the
  router; confidential concepts never reach a cloud model.
- **Research:** at most 3 starts per call; research disabled → `research_disabled`; retrievals
  only through the Research engine's Guardian-checked tools and source restrictions; no
  network in CI beyond the local fixture server.
- **No code execution:** the dimensional checker walks an `ast` tree only; `__import__`,
  attribute access, lambdas and calls outside the allow-list are `not_checkable`.
- **Library purity:** import-linter contracts (22 kept) keep `vector.concepts` away from
  Guardian, storage, tools, network and processes; the base-install test imports the new
  modules with SymPy, NumPy, SciPy, mpmath and Pint blocked.

## Resource measurements (development container, Python 3.12)

| Operation (challenge concept) | Time |
|---|---|
| `intake.draft` | 3.5 ms |
| `assess` (including dimensions) | 4.0 ms |
| `architectures.generate` with structures (3 candidates) | 6.0 ms |
| `dimensions.check` | 0.1 ms |
| `evidence.profile` × 3 | 0.4 ms |
| `research.tasks` (10 tasks) | 0.5 ms |

Structure JSON: about 11–12 KB per candidate. Library import plus a full pass: traced peak
17 MB, max RSS 57 MB. Not measured on the Chromebook reference device.

## Changed tests (behaviour change, not weakening)

- `tests/test_tools.py`: registered tool count 67 → 69 (two places), for `concepts.assist` and
  `concepts.research`.
- `tests/test_concepts19.py`: capabilities tool count 9 → 11.

## Research question wording

Research task questions lead with their subject (technology classes, concept title, principle)
because the Research engine reads its subject from the first terms of a question; with the
earlier wording ("What performance have … demonstrated") the subject became "performance" and
relevant sources were excluded.

## Remaining limitations

- Model assistance was exercised only with scripted mock providers.
- Dimensional checks are partial by design (restricted grammar, SI base dimensions); literal
  units are implied, not known.
- Evidence tiers rely on a small catalogue and on evidence the user or research supplies.
- Novelty is never assessed.
- Open-question research tasks reuse English gap text for Arabic concepts.
- Timings are from the development container, not the reference Chromebook.
