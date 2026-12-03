# Reasoning Engine v0

Day 7 milestone ([ADR-0019](adr/0019-reasoning-engine-v0.md)). Status: **tested offline with
mock providers only.** No real model has produced an analysis through this pipeline yet. The
canned model outputs in the tests are test data, not intelligence.

## Architecture

```
chat.send (mode auto | chat | reason)
  → CoreEngine (understand → clarify? → load context)
      → ReasoningEngine.prepare()      stages 1-5, deterministic rules, no model
      → ModelRouter.evaluate()         capability chosen from the problem (see below)
      → ReasoningEngine.analyze()      stages 6-11
          → ModelRouter.stream()       routing policy, privacy, budget, fallback
              → ModelClient            Guardian authorises every attempt, usage recorded
      → verify → persist (reasoning_task, reasoning_stage, analysis message) → complete
```

`vector.reasoning` sits between `vector.core` and `vector.guardian` in the layer contract. A
separate import contract forbids it from importing Guardian, persistence, the web layer,
uvicorn or `subprocess`; another forbids adapters and httpx. It therefore cannot store,
authorise or execute anything; the Core persists its records, and Guardian authorises model
calls inside `ModelClient`. The engine is independent of any provider: it sees only the Router.

## Pipeline

| # | Stage | Method | Output (stored as a `reasoning_stage` row and sent as `reasoning.stage`) |
|---|---|---|---|
| 1 | problem understanding | rules | original request (verbatim), statement, objective, stated facts (quoted), assumptions, unknowns, expressions, context |
| 2 | classification | rules | primary/secondary class, scores, the lexicon signals that fired, confidence, strategy |
| 3 | decomposition | rules | subproblems from enumerations, separate questions, options or class templates |
| 4 | dependencies | rules | edges, topological order, problems (unknown references, cycles) |
| 5 | constraint analysis | rules | bounds with units, must / must-not / preferences, contradictions |
| 6 | hypothesis generation | model, checked | hypotheses (always `status: hypothesis`), or `skipped` where not applicable |
| 7 | approach evaluation | model, checked | candidate approaches with pros, cons, constraints met/violated |
| 8 | uncertainty identification | model + rules | uncertainties (rule-derived and model), unverified model claims |
| 9 | approach selection | model, checked | selected approach id and rationale |
| 10 | conclusion | model, checked | conclusion, confidence, rule findings |
| 11 | verification criteria | rules + model | how the conclusion should be checked |

Classes: decision, comparison, causal, mathematical, scientific_hypothesis, design_constraint,
explanation, planning, general_analysis. Planning problems are analysed only here; a plan is
produced by the Planning Engine when `mode` is `plan` ([planning.md](planning.md)).

**Original request.** `problem.original_request` is the user's text byte for byte. The model
receives it verbatim in a delimited block and is told not to substitute another question; its
own reading is stored separately as `analysis_summary` and shown as "Model's reading of the
request". Rule-derived text never replaces the request.

**Languages.** Arabic, English and mixed input. Arabic-Indic digits and separators are mapped to
ASCII one character for one character, so every rule finding is quoted from the user's own text
(e.g. `لا تزيد عن ٤ جيجابايت`). Labels are Arabic when the text is mostly Arabic, even if it
contains Latin product names. Math expressions, symbols, units and technical terms are kept as
written; the model is told to do the same.

## Constraint analysis

- Bounds: at most / no more than / under / within / up to / ≤ … and at least / minimum / more
  than / ≥ …, with Arabic equivalents (لا يزيد عن، لا يقل عن، بحد أقصى، على الأقل، خلال …) and
  postfix forms ("4 GB or less", "١٠ ساعات على الأقل").
- Units are converted to a base unit per dimension (time, data, mass, length, power, percent,
  count). **Currencies are never converted** (no exchange rates are known), so bounds in
  different currencies are never compared.
- A bound's subject is the nearest content word before it; a bound with no subject in the same
  sentence inherits the previous one ("budget at most $500 but at least $800").
- A negation just before a lower-bound marker caps the value ("must not take more than 2
  seconds" is an upper bound; fixed on Day 8, it was read as a minimum), and the modal clause
  is not stored a second time. An Arabic bound whose subject sits between the verb and عن
  ("ألا تزيد المدة عن ٣ ساعات") is recognised, with that subject.
- Contradictions: a lower bound above an upper bound for the same subject and dimension, or a
  must and a must-not about the same action. Questions are never read as constraints, and "I need
  to decide …" states the task, not a constraint.

## Strategies

| Strategy | Status | What actually exists |
|---|---|---|
| analytical | **implemented** | rule decomposition, dependency order with cycle detection, check that no rule subproblem was dropped |
| comparative | **implemented** | option extraction (between/or/vs, بين/أم/أو, "Option X:" lines); checks every option assessed, ≥ 2 alternatives, pros and cons present |
| constraint_based | **implemented** | the constraint analysis above; checks each approach is assessed against every hard constraint and that the selection respects them |
| mathematical | partial | expressions preserved; arithmetic claims `a op b = c` recomputed exactly (fractions, AST whitelist, no `eval`). Missing: symbolic algebra, calculus, proofs, unit-aware computation |
| scientific_hypothesis | partial | hypotheses can only be labelled hypothesis; checks for predictions and tests; certainty-language warning. Missing: literature/data retrieval, statistics |
| causal | partial | checks candidate causes exist and each has a test. Missing: causal-graph inference, access to logs |
| deductive | planned | not implemented; never selected |
| inductive | planned | not implemented; never selected |
| abductive | planned | not implemented; never selected (the model proposes causes, but no abductive scoring exists) |

`GET /api/v1/reasoning/strategies` returns this table from the code.

## Model integration

- **Capability by task:** mathematical and scientific-hypothesis problems route as
  `math_science`; low-complexity problems as `general`; everything else as `reasoning`
  (role `reasoning_advanced`). Complexity is the higher of the understanding stage's estimate and
  a structural one (≥ 5 subproblems, ≥ 3 constraints or any contradiction → high).
- **Strict output.** The model must return one JSON object (`SHAPE` in
  `vector/reasoning/analysis.py`). It is accepted only if it parses, validates against the schema
  and every reference resolves: approach ids, constraint ids, subproblem dependencies (no cycle).
  `<think>` blocks are stripped and never stored.
- **One repair.** Invalid output gets one repair request listing the errors. If that also fails
  the task fails with cause `invalid_model_output`; only the rule structure is kept, and nothing
  from the model is used or shown as an answer.
- **No eligible model.** The task is blocked with the usual cause (`no_model_configured`,
  `no_eligible_model`, `budget_exhausted` …). The notice includes the rule structure and says
  that stages 6-11 were not performed. No model is consulted and nothing is implied.
- Raw model output is never streamed to the user (`chat.delta` is not used) and never stored.

### Which models can serve an analysis today

Checked against the shipped catalog (`config/models.yaml`) and the default policy:

| Need | Declared by | Eligible by default? |
|---|---|---|
| `reasoning_advanced` (level 3 for high complexity) | Claude Fable 5.2, level 3 (vendor wording, not benchmarked) | No: provider `anthropic` not configured (`not_configured`), and no sourced price with paid spending off (`paid_spending_disabled`) |
| `math_science` | nobody (the vendor does not state it) | No: `missing_capability` |
| `general` (low complexity) | Fable 3, Opus 3, Sonnet 2, Haiku 1 | No: same provider and price reasons |

So the limitation is provider availability plus the budget policy, not a missing declaration for
reasoning. Enabling one requires the owner to configure a provider with a sourced price and allow
paid spending, or to declare an installed local model with roles and evidence in
`<data_dir>/models.local.yaml`. Nothing is inferred from model names. `POST /api/v1/router/route` (dry run)
shows the same rejections for any request. A test pins these facts
(`test_shipped_catalog_reasoning_roles_and_default_eligibility`).

## Honest output

The stored analysis (`ReasoningResult`, schema `reasoning.v0`) contains: problem summary,
analysis summary, facts, assumptions, inferences, unverified model claims, hypotheses,
subproblems, candidate approaches, selected approach and rationale, conclusion, uncertainties,
verification requirements, confidence, recommended actions, rule findings and limitations.

- **Provenance on every item** (`basis`): `user_statement`, `supplied_context`, `rule_derived`,
  `model_inference`, `model_claim_unverified`.
- **Facts must be quoted.** A model "known" item counts as a fact only if its quote is found in
  the request or the supplied context; otherwise it is kept as an unverified model claim.
- **Hypotheses are never results.** `Hypothesis.status` can only be `hypothesis`. Certainty
  words (proves, definitely, مؤكد, بالتأكيد …) in a conclusion that rests on hypotheses raise a
  warning and lower confidence.
- **Confidence** = the lower of the model's rating and a rule rating. The rule rating is capped
  low by contradictions, failed checks or a selection that violates a hard constraint, and medium
  by unverified claims, missing information, untested hypotheses, warnings or no selection.
  The explanation lists each factor.
- **Summaries, not private reasoning.** The model is asked for concise summaries and decision
  rationales only.
- **Recommended actions are never executed.** `executed` is always `false` and
  `requires_authorization` always `true` (enforced by the schema).

The conversation message (`kind: "analysis"`, role assistant) is rendered deterministically from
the validated record, with each section labelled by its source. The HUD labels it "Structured
analysis · model output checked by rules".

## Verification

Checks on a completed analysis: `response_received`, `structured_output` (warning if repaired),
`output_not_truncated`, `hypotheses_labelled`, `facts_quoted` (warning for unverified claims),
`rule_checks` (strategy findings; a failed arithmetic recomputation **fails** the task with
`verification_failed` and the message is stored as `failed_verification`),
`proposed_actions_not_executed`, `persistence` (read-back + SHA-256), `usage_recorded` (all
routing decisions, including a repair) and `final_state`. Passing them does not prove the
analysis correct.

## Lifecycle

```
received → understanding → context_loading → model_selection → reasoning → verifying → completed
                                               │                   │
                                               └→ blocked ←────────┘  (no model, context, Guardian)
failed / cancelled: from every non-terminal state
```

`mode` on `chat.send`: `auto` (default) sends analysis-type problems to the engine — decisions or
comparisons with options, design problems with ≥ 2 constraints, scientific hypotheses,
contradictions, explicit analysis requests, and high-complexity causal or mathematical problems;
programming and code/JSON output stay on the chat path. `chat` never reasons; `reason` always does.

## Persistence (migration 0005)

- `reasoning_task`: one per Core task — status (running, completed, partial, failed, cancelled,
  interrupted), problem class, strategy, selected approach, confidence, provider, model, routing
  decision, the problem representation, the full result, verification and error.
- `reasoning_stage`: one row per stage (index, name, status, method, summary, output).
- On start-up, analyses left `running` are marked `interrupted` (with their Core task failed).

REST (token required): `GET /api/v1/reasoning?conversation_id=`, `GET /api/v1/reasoning/{id}`
(with stages), `GET /api/v1/reasoning/strategies`, and `POST /api/v1/reasoning/structure`
(stages 1-5 only: no model call, nothing stored).

## Guardian, privacy and budget

Every model call is authorised by Guardian inside `ModelClient`; a refusal blocks the task
(`guardian_refused`) and the analysis is recorded as failed. Privacy is the strictest of the
request and its context, and the Router enforces it (a confidential problem is never sent to a
cloud model). Budgets and paid-spending rules apply to every attempt, including the repair.
The engine has no tools and executes nothing. The Planner is implemented separately in
`vector.planning` (Day 8); the Executor exists only as an interface
(`vector/reasoning/interfaces.py`).

## Tests

`backend/tests/test_reasoning.py` (39 tests) and one WebSocket test, all offline: English,
Arabic and mixed requests; complex decomposition and dependency cycles; missing information;
contradictory constraints (EN, AR, units, must/must-not) and non-contradictions (different
subjects, currencies, consistent bounds); strategy statuses; the arithmetic checker; parsing and
reference checks; end-to-end decision, Arabic, unquoted facts, contradiction, hypothesis, wrong
arithmetic, repair, double invalid output, no eligible model, no provider, privacy restriction,
capability selection, auto/chat modes, Guardian refusal, stream failure, cancellation, concurrent
tasks, restart and replay, interrupted recovery, and the REST routes. The HUD tests cover the
`reasoning` phase and the analysis label.

## Limitations

- No real model has been used; analysis quality is unmeasured.
- Rules are lexicon- and pattern-based, tested on hand-written examples, not on a labelled corpus.
  Option and subject extraction can miss or mis-split phrases.
- Non-numeric constraints are compared by wording only; there is no constraint solver.
- Mathematical checking covers plain arithmetic only.
- Scientific and causal analyses cannot consult data or literature; their conclusions are
  hypotheses by construction.
