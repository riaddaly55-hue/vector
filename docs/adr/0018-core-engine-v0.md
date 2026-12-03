# ADR-0018: Core Intelligence Engine v0

**Status:** Accepted (2026-12-03). Implements architecture §4.1 (Core) for Day 5.
Details and protocol: [docs/core.md](../core.md).

## Context
The Core turns one user request into a routed, streamed, verified and persisted answer. No real
model has been called by the project (no key authorised, no local model installed), so every
stage must be testable offline, and nothing may pretend to more than it does: no fake reasoning,
no fake memory, no verification that claims correctness.

## Decision
- **Rules-based understanding.** `vector.core.understanding.understand` is deterministic:
  script ratios, normalised Arabic/English lexicons with proclitic stripping, structural cues
  (code, equations, enumerations, question marks), and PII/secret detectors (including a Luhn
  check). Output is an inspectable `understanding.v0` record with the evidence signals that
  produced each field and an `uncertain` flag. No model is used to classify, because a model
  call would itself need routing, cost money and leak data before privacy is known.
- **Privacy only goes up.** The default is `personal`. A request may raise it; a request below
  the detected level is refused and noted. History privacy is the strictest recorded judgement
  of the turns it contains (unjudged turns count as personal).
- **Clarification before execution.** Blocking missing information ends the task in
  `waiting_for_clarification` with a question in the user's language; no model is called.
- **Manifest-driven context.** History is fitted, newest first, to the *selected* model's
  declared context window with a conservative byte bound. Every inclusion, exclusion and drop is
  recorded in the task's context manifest. If the objective itself does not fit, the task is
  blocked, never silently truncated. Long-term memory is explicitly reported as unavailable.
- **The Router is the only path to models.** An import contract forbids `vector.core` from
  importing Guardian, adapters, httpx, the web layer or uvicorn. The Router's `stream` calls
  the Guardian-checked `ModelClient`, so every attempt is authorised and audited.
- **Fallback only before the first visible token.** `ModelRouter.stream` may try another model
  only while nothing has been yielded. After output, a failure raises `StreamIncomplete`; the
  partial answer is stored as `incomplete` and the task fails honestly. Every attempt's budget
  hold is settled (in full when the provider may have billed).
- **Traceable lifecycle.** Tasks follow an explicit transition table; every transition is a
  persisted `core_task_event`. Terminal failure states are never reported as completed. Tasks
  left running by a crash are failed with code `interrupted` at start-up.
- **Idempotency by `request_id`** (globally unique). A repeated request replays the stored
  outcome instead of running again, across reconnects and restarts.
- **Integrity-only verification.** Checks report delivery, completion, UTF-8, stated
  constraints, usage recording and persistence read-back. The result carries a note that it
  does not establish correctness.
- **Notices are not model output.** Rule-generated messages (no model available, clarification,
  failure) are stored with role `system` and `generated_by: vector.core rules (not a model)`.
  Clients cannot create assistant messages.

## Consequences
- Understanding quality is limited to what rules can detect; it has not been evaluated on a
  labelled corpus. A learned or model-assisted classifier can replace it behind the same schema.
- The byte bound over-estimates tokens, so less history fits than the model could take.
- The chat WebSocket is disabled in the `preview` profile.
