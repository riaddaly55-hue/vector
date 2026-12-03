# ADR-0020: Planning Engine v0

**Status:** Accepted (2026-12-03). Implements the planning part of architecture §4.1 (plan DAG)
for Day 8, ahead of the roadmap's Day 12 slot; execution stays for later. Details:
[docs/planning.md](../planning.md).

## Context
The Reasoning Engine (ADR-0019) produces an inspectable analysis but no plan. Complex objectives
need a structured, validated, reviewable task graph before anything is executed, and the user
must be able to edit it and approve an exact version. No executor or tool implementation
exists, no real model has been called, and Guardian must stay the only authority over actions.

## Decision
- **Separate package that proposes only.** `vector.planning` sits between `vector.core` and
  `vector.reasoning`. Import contracts forbid Guardian, persistence, the Core, the web layer,
  `subprocess`, adapters and httpx. The Core stores plans (`PlanService`) and the API exposes
  review routes. Planning and execution are separate; the executor remains a protocol.
- **Reasoning first.** Plan mode runs reasoning (stages 1-5 always, 6-11 if a model is
  eligible) and the planner consumes the `ReasoningResult`. A partial result is labelled as
  such and never treated as complete.
- **Rules draft, model refines, rules validate.** A strategy template gives a deterministic
  draft; an eligible model (role `reasoning_advanced`, since none declares planning) may revise
  it as strict JSON with one repair; every version is re-derived and validated.
- **Permissions come only from Guardian's catalogue,** injected as plain data. Levels, approval
  requirements and permission-derived risks are recomputed on every version; model or user
  values are discarded. Unknown tools are invalid. Unavailable tools block their tasks.
- **Approval is bound to version + SHA-256 digest,** requires a user actor and a reviewable plan,
  and is invalidated by any later version. It grants no permission.
- **Everything versioned and stored** (migration 0006): versions, task rows, edges, validation,
  approvals with invalidation, event history; edits and decisions also go to the audit log.
- **No invented numbers.** Duration and cost estimates stay `unknown`.

## Consequences
- Plans are reviewable today even without a model (rules templates), which is honest but generic.
- Every tool task is blocked until tools and an executor exist (Days 10-12 of the roadmap).
- A plan request costs up to two model calls (reasoning + planning), plus one repair each.
- Review is REST-only; a HUD review screen is future work and must respect the frozen design.

## Alternatives considered
- *Model-only planning.* Rejected: no plan without a model, and permission levels would rest on
  model output.
- *Let plan approval pre-authorise its actions.* Rejected: it would bypass Guardian's per-action
  decisions (R4+ always asks) and let a plan grant itself permissions.
- *Mutable plans with an "approved" flag.* Rejected: an approval could silently cover changed
  content; immutable versions with digests make approval checkable.
- *Assume tasks at the same depth are parallel.* Rejected: shared outputs and side effects make
  that unsafe; concurrency is reported only when the graph and declared effects allow it.
