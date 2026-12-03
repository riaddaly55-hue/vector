# ADR-0019: Reasoning Engine v0

**Status:** Accepted (2026-12-03). Implements the reasoning part of architecture §4.1 for Day 7.
Details: [docs/reasoning.md](../reasoning.md).

## Context
The Core (ADR-0018) answers requests by streaming a model's text. Analysis-type problems
(decisions, comparisons, constrained designs, causal and scientific questions) need a structure
that a person can inspect: what was stated, what was assumed, which constraints apply, which
options were weighed and why one was chosen. No real model has been called by the project, so the
engine must be fully testable offline, and nothing may present invented evidence, untested
hypotheses as results, or a model that was never consulted.

## Decision
- **Separate package, below the Core.** `vector.reasoning` sits between `vector.core` and
  `vector.guardian`. Import contracts forbid it from importing Guardian, persistence, the web
  layer, uvicorn, `subprocess`, adapters and httpx. It reaches models only through
  `ModelRouter.stream`, so routing policy, privacy, budgets, fallback and Guardian authorisation
  are inherited, not re-implemented. The Core builds a plain `ProblemInput` and persists results.
- **Rules first, model second.** Stages 1-5 (understanding, classification, decomposition,
  dependencies, constraints) are deterministic and run without a model; they are the honest
  partial result when no model is eligible. Stages 6-11 come from one model call returning
  strict JSON.
- **Validate, repair once, then fail.** Output must parse, match the schema and resolve every
  reference. One repair request is allowed; then the task fails (`invalid_model_output`) and
  nothing from the model is used.
- **Rules decide labels.** A model "fact" without a quote found in the request or context is an
  unverified claim. Hypotheses cannot be marked established. Confidence is the lower of the
  model's rating and a rule rating whose factors are listed.
- **Strategies with real status.** An interface (`ReasoningStrategy`: guidance + deterministic
  checks) and a registry in which three strategies are implemented, three partial (with what is
  missing) and three planned (never selected).
- **Explicit mode.** `chat.send.mode`: `auto` (rules decide), `chat`, `reason`. `auto` keeps
  plain questions on the chat path so existing behaviour is unchanged.
- **Stored, inspectable.** Migration 0005 adds `reasoning_task` and `reasoning_stage`; every stage
  is also sent as a `reasoning.stage` event. A new lifecycle state `reasoning` replaces
  `executing` for these tasks.
- **No execution.** Recommended actions are typed `executed: false`,
  `requires_authorization: true`. Planner and Executor are declared as protocols only.

## Consequences
- Analyses are slower than chat (one structured call, sometimes two) and are not streamed token
  by token; the user sees the lifecycle and stage events instead.
- A reasoning task needs a model with the right role (`reasoning_advanced` or `math_science`).
  The shipped catalog declares `reasoning_advanced` level 3 for Claude Fable 5.2 (vendor-documented,
  ADR-0017) and no model declares `math_science`. Fable is still not eligible by default: the
  Anthropic provider is not configured (no API key) and paid spending is off, with no sourced
  price. So analyses end blocked with the rule structure and a clear limitation until the owner
  configures a provider and price, or declares a local model, which is the intended honest
  behaviour. (The Day 7 report said "no model declares a reasoning role"; that was wrong and is
  corrected here and in docs/reasoning.md.)
- Rule extraction is heuristic and untested on a corpus; it will need evaluation once real
  traffic exists.

## Alternatives considered
- *Let the model do every stage.* Rejected: nothing would remain when no model is available, and
  constraint contradictions and provenance would rest on the model's word.
- *Free-text reasoning traces.* Rejected: not checkable, and the requirement is decision
  rationales, not private chain-of-thought.
- *A constraint solver or symbolic math library.* Deferred: an added dependency for Chromebook
  constraints; the compute sandbox (Day 11) is the planned home for symbolic work.
