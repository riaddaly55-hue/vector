# Planning Engine v0

Day 8 milestone ([ADR-0020](adr/0020-planning-engine-v0.md)). Status: **tested offline with mock
providers only.** No real model has written or refined a plan through this pipeline. The canned
model plans in the tests are test data, not intelligence.

The planner **proposes**. It never executes a task, never grants a permission and never calls a
tool. Approving a plan is a recorded review decision, not an authorisation: Guardian decides
every action when an executor (a later milestone) asks.

## Architecture

```
chat.send {mode: "plan"}   (or mode "auto" and an explicit plan request: "make a plan …", "ضع خطة …")
  → CoreEngine (understand → clarify? → load context)
      → ReasoningEngine.prepare()        stages 1-5 (rules)
      → ReasoningEngine.analyze()        stages 6-11 if a model is eligible, else a partial result
      → PlanningEngine.draft()           strategy template filled from the ReasoningResult (rules)
      → PlanningEngine.refine()          optional: one model call via ModelRouter → ModelClient
      → finalise + validate              permissions, capabilities, blocking, approvals, graph
      → PlanService.create()             plan, version 1, task rows, edges, history (migration 0006)
      → verify → plan message → completed
review (REST, token): inspect · edit · reorder · add/remove · answer · approve · reject · revise
```

`vector.planning` sits between `vector.core` and `vector.reasoning`. An import contract forbids
it from importing Guardian, persistence, the Core, the web layer, uvicorn or `subprocess`; another
forbids adapters and httpx. Guardian's capability catalogue reaches it as plain data
(`ToolInfo`: name, risk, user-only, description, implemented) injected by `vector.api.app`.
Without that catalogue, plan mode is refused (`planning_unavailable`) instead of guessing levels.

## Plan schema (`plan.v0`)

| Plan field | Meaning |
|---|---|
| `original_objective` | the user's text, byte for byte (never rewritten) |
| `interpreted_objective`, `expected_outcome`, `scope_in`, `scope_out` | reading of the objective |
| `known`, `assumptions` | statements with `basis` (user_statement, supplied_context, rule_derived, model_inference, user_answer) |
| `constraints`, `contradictions` | from the reasoning result |
| `information_requests` | questions the planner needs answered; open ones block approval |
| `required_capabilities` | each tool / model role with `available` and, for tools, its Guardian level |
| `required_resources` | tools, models, external inputs (`available`: yes / no / unknown) |
| `tasks` | the task graph (below) |
| `risks` | id, description, severity, tasks, mitigation, basis |
| `approval_requirements` | `plan` (always) plus every task at R3+ or with a user-only capability |
| `validation_criteria` | overall checks for the outcome |
| `estimates` | `duration: unknown`, `cost: unknown`, with the reason (no data exists) |
| `strategy`, `reasoning`, `generated_by`, `limitations`, `graph` | provenance and analysis |
| `authorizes_execution` | typed `Literal[False]` |

Task node: `id` (`T1`…), `title`, `description`, `objective`, `rationale` (why it exists),
`contributes_to` (`objective` or `outcome`), `inputs`, `outputs`, `depends_on`,
`required_tools`, `required_model_capabilities`, `permission_level` (R0–R5, computed),
`risk`, `acceptance_criteria`, `verification`, `failure_conditions`, `priority`, `status`
(`proposed` / `blocked`), `blocked_by`, `origin` (rules_template, model, user).

Plan status: `reviewable`, `needs_information`, `invalid`, `approved`, `rejected`,
`revision_requested`.

The **digest** is SHA-256 over the plan's material content (everything except the derived graph
analysis and generation metadata), canonical JSON with sorted keys.

## Task graph

`vector/planning/graph.py`:

- **Validation and cycle detection**: duplicate ids, unknown and self dependencies, and every cycle
  (DFS back-edges), reported as `T1 -> T2 -> T3 -> T1`.
- **Topological order**: Kahn's algorithm; ties follow the user's order, then plan position.
- **Levels**: dependency depth (longest path from a root).
- **Concurrency is never assumed from distinct ids.** Two tasks are reported as able to run side
  by side only if neither reaches the other, they declare no common output, and at most one has
  side effects (any tool other than `fs.read`, `net.fetch`, `model.invoke`). A chain has no
  parallel group.
- **Critical dependencies**: the longest dependency chain by task count (durations are unknown,
  so it is not a time-critical path) and bottlenecks (tasks that at least half of the others
  wait on).
- **Blocking**: a task is blocked by an unavailable tool, an unavailable model role or an open
  information request that names it; blocking propagates to every dependant.

## Strategies

| Strategy | Status | What exists |
|---|---|---|
| sequential | **implemented** | one task per reasoning subproblem in reasoning order, chained; a delivering task with the hard constraints |
| parallel | **implemented** | one assessment per option joined by a comparison, or subproblems with their own dependencies; concurrency still decided by the graph |
| software_development | **implemented** | requirements + acceptance tests → design ∥ tests → implement → run tests → review |
| troubleshooting | **implemented** | reproduce → evidence → candidate causes (hypotheses) → test causes → fix → verify against the reproduction |
| engineering_design | partial | requirements → concepts → constraint trade-off → detail → verify by analysis → review. Missing: simulation/CAD/calculation tools, BOM and supplier data |
| scientific_investigation | partial | question + hypotheses → literature ∥ protocol → collect → analyse → report per hypothesis. Missing: literature retrieval, data/statistics tooling, power analysis |
| data_analysis | partial | questions + metrics ∥ acquire → clean → analyse → report. Missing: data loading and analysis tooling |
| research_driven | partial | scope → collect sources → assess → synthesise → report. Missing: retrieval tools |

"Implemented" means the template and its checks are complete; it does not mean its tasks can run
(no executor or tool implementation exists yet). Selection is by score from the objective's
wording and the reasoning class; `parallel` needs ≥ 2 options or ≥ 2 independent subproblems;
`sequential` is the fallback. `GET /api/v1/plans/strategies` returns this table from the code.

## Reasoning integration

The planner requires a `ReasoningResult` (`draft(None)` raises). From it:

| Reasoning field | Used as |
|---|---|
| `problem.original_request` | `original_objective` (unchanged) |
| facts / assumptions | `known` / `assumptions` with basis |
| unknown information | an information request each |
| constraints | `constraints`; hard ones become acceptance criteria of the delivering task and validation criteria |
| contradictions | an information request ("which one should the plan follow?") |
| approaches + selected approach | design task wording; if ≥ 2 approaches and none selected, an information request |
| hypotheses | recorded; scientific tasks report them as supported / refuted / inconclusive, never proven |
| uncertainties | risks (impact → severity) |
| verification requirements | validation criteria and the delivering task's verification |
| subproblems and dependencies | sequential / parallel tasks |

If the reasoning result is **partial** (no eligible model, invalid model output or oversized
context), the plan says so: `reasoning.complete = false`, the missing parts are listed, a
`K-reasoning` risk is added and a limitation is stated. Nothing from stages 6-11 is assumed.

## Model refinement

Only when the Router has an eligible model for `reasoning` (role `reasoning_advanced`): no
model declares a planning skill and none is assumed. The model receives the objective, the
reasoning summary, the tool catalogue (names, levels, descriptions), the list of model roles and
the draft, and must return one JSON object (`SHAPE` in `vector/planning/engine.py`).

- Permission, approval, status, `blocked_by` and execution fields (`FORBIDDEN_KEYS`) are
  **removed** and reported as `generated_by.ignored_fields`; any other unknown field is an error.
- The result is finalised and validated like any plan. Errors (cycles, unknown tools or roles,
  missing outputs, uncovered risks …) get **one repair** request listing them; then the output
  is rejected (`invalid_model_output`), the task fails, and **no plan is stored**.
- If no model is eligible, the rules template is stored and the message says plainly that no
  model analysed or refined it.

## Validation

`vector/planning/validate.py` returns `Issue(code, severity, message, task)`. Errors make the plan
`invalid` (not approvable); an edit batch that would produce errors is refused.

| Rule | Code(s) |
|---|---|
| tasks exist, at most 60 | `empty_plan`, `too_many_tasks` |
| every task has a purpose, outputs, acceptance criteria | `missing_purpose`, `missing_outputs`, `missing_acceptance_criteria` (warnings: `missing_rationale`, `missing_verification`, `missing_failure_conditions`, `unmeasurable_criterion`) |
| dependencies exist, no cycles | `unknown_dependency`, `self_dependency`, `dependency_cycle` (warnings: `duplicate_dependency`, `redundant_dependency`) |
| every task contributes to the outcome | `no_outcome_task`, `not_contributing` |
| inputs come from dependencies | `input_without_dependency` (warnings: `unlisted_external_input`, `duplicate_output`) |
| capabilities known, declared, available or blocked | `unknown_tool`, `unknown_model_capability`, `capability_undeclared`, `unavailable_not_blocked` |
| resources identified | `resource_unidentified` |
| permission level = Guardian catalogue level | `permission_mismatch` |
| approval requirements explicit | `missing_plan_approval`, `missing_approval_requirement` |
| risks documented | `undocumented_risk` (warning: `no_risks`) |
| references valid | `unknown_task_reference` |
| no unsupported estimates | `unsupported_estimate` |

"Measurable" is a lexical heuristic (counts, thresholds, pass/fail, presence words in EN/AR); a
criterion that fails it is a warning, not proof that it cannot be checked.

## Review, versions and approval

`vector/core/plans.py` (`PlanService`), exposed over REST (token required):

| Route | Effect |
|---|---|
| `GET /api/v1/plans?conversation_id=&project_id=&status=` | list |
| `GET /api/v1/plans/{id}?version=` | full plan, task rows, edges, approvals, history, `executed: false` |
| `GET /api/v1/plans/{id}/versions` | every version with digest, origin, validation |
| `GET /api/v1/plans/strategies` | strategy catalogue with status |
| `POST /api/v1/plans/{id}/edits` | `{base_version, edits: [...]}` → new version |
| `POST /api/v1/plans/{id}/approve` | `{version, digest}` |
| `POST /api/v1/plans/{id}/reject` | `{version, note}` |
| `POST /api/v1/plans/{id}/request-revision` | `{version, note}` |
| `POST /api/v1/plans/{id}/revise` | `{base_version, strategy?}` → new version re-drafted by the rules from the stored reasoning result (no model call) |

Edits: `edit_task` (title, description, objective, criteria, verification, failure conditions,
inputs, outputs), `add_task` (with `depends_on` and `required_by`), `remove_task` (refused while
other tasks depend on it), `reorder` (must list every task once and respect dependencies),
`set_dependencies`, `answer_information`. A batch is applied atomically. The edit schemas forbid
any other field, so an edit cannot set a permission level, status or approval; those are
recomputed after every batch.

Rules:

- Every change creates a new immutable version (content, digest, validation, edits, actor) with
  its task rows and dependency edges; earlier versions stay readable.
- Approval requires a **user** actor, the **current version** and its **exact digest**, and a
  `reviewable` plan (valid, no open information request).
- **Any new version invalidates an active approval** (`invalidated_at`,
  `invalidated_by_version`), recorded as an `approval_invalidated` event. Rejecting or sending
  back an approved version also invalidates its approval.
- Concurrent changes are guarded by a plan `revision` counter and `base_version`: the loser gets
  `stale_version` or `concurrent_change`.
- Every edit and decision is also appended to Guardian's audit log (`plan.edit`,
  `plan.approve`, `plan.reject`, `plan.request_revision`, `plan.revise`, refused attempts
  included).

## Guardian and permissions

- Each task's `permission_level` is the highest Guardian `min_risk` among its tools, plus
  `model.invoke` (R2) when it needs a model role. It is recomputed after drafting, after model
  refinement and after every edit; a model's or user's value is never used.
- Unknown tools are a validation error (Guardian denies unknown capabilities).
- Tasks at R3+ and tasks with user-only capabilities get an approval requirement that states
  Guardian's rule (R4+ always asks; R3 asks unless sandboxed at L3 and untainted; user-only
  needs the user). Permission-derived risks (`auto-T…`) are added.
- No tool has an executor yet, so every tool is `available: false` and tasks that need one are
  blocked. A test checks that after a plan naming `proc.exec` is approved, Guardian still
  answers `ask` for `proc.exec`.
- The planner's own model call goes through `ModelClient`, which asks Guardian; a refusal ends the
  task with `guardian_refused` and nothing is stored.

## Persistence (migration 0006)

`plan` (head: status, current version, objective, strategy, revision, links to conversation,
project, Core task and reasoning record), `plan_version` (content, digest, status, origin,
validation, edits, actor), `plan_task` (one row per task per version), `plan_edge` (dependency
→ dependant per version), `plan_approval` (decision, version, digest, actor, invalidation) and
`plan_event` (ordered history). Plans are written once at the end of a planning task, so no
plan is left half-written by a restart.

## Lifecycle and events

```
… → model_selection → (reasoning) → planning → verifying → completed
                                       └→ blocked / failed (router, Guardian, invalid model plan)
```

Events: `plan.stage` (draft: strategy, task count, validity) and `plan.created` (plan id,
version, digest, status), then `chat.complete` with `plan_id`. The HUD shows the `planning`
phase (Energy Core: processing) and labels a stored model plan "Proposed plan · model output
validated by rules · not executed"; a rules-only plan is a system notice. The HUD has no plan
review screen yet: review uses the REST routes.

Verification checks: `plan_valid`, `reasoning_used`, `model_refinement`,
`permissions_from_guardian_catalogue`, `plan_not_executed`, `plan_persisted` (read-back
digest), `persistence` of the message, `usage_recorded` when a model was used, `final_state`.

## Which models can plan today

None by default: planning refinement needs `reasoning_advanced`, which only Claude Fable 5.2
declares, and it is not eligible without a configured provider, a sourced price and paid
spending allowed (see [reasoning.md](reasoning.md)). Without it, plans are rules templates.

## Tests

`backend/tests/test_planning.py` (41 tests) plus one WebSocket check and 3 browser e2e checks, all offline: schema
guards; cycles, unknown and self dependencies; parallelism not assumed (chains, shared outputs,
two writers); blocked propagation; structural, capability, permission, risk, approval and
estimate validation; the strategy catalogue and selection; every template valid; English
(software), Arabic (engineering), mixed-language and scientific plans; contradictions and
missing information; partial and missing reasoning; strategy override; parsing with forbidden
fields stripped; plan mode without a model, with a model (refined, permission restored),
malformed output, a cyclic model plan repaired, an invented tool rejected, no Guardian catalogue,
Guardian refusal; concurrent plan creation; approval bound to version, digest and user;
invalidation after an edit; reorder/add/remove/dependency edits and their refusals; answers,
rejection, revision request and revision; restart persistence; Guardian still asking after
approval; the REST routes with audit entries; and `auto` mode sending explicit plan requests
(Arabic) to the planner while plain questions stay on the chat path. HUD tests cover the `planning` phase and the
plan label.

## Limitations

- No real model has planned; plan quality is unmeasured. Templates are generic starting points.
- Strategy selection is lexical; it can pick a weaker template (the user can revise with another
  strategy).
- Measurability of criteria is a heuristic; input/output matching is by exact name.
- No durations or costs: no execution history or pricing exists to estimate from.
- No executor and no tool implementations: plans cannot run, and every tool task is blocked.
- Revision through the REST route is rule-based; model-assisted revision from user feedback is
  not implemented.
- The HUD has no plan review screen; review is REST-only (no decorative UI was added on Day 8).
  The HUD reaches the planner through `auto` mode (explicit plan requests) and shows the plan as
  a conversation message.
