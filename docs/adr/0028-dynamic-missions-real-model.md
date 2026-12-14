# ADR-0028: Dynamic missions planned by a real language model (Wave 1)

**Status:** Accepted (2026-12-14). Wave 1 of the accelerated execution program.
Details: [docs/missions.md](../missions.md#dynamic-missions-wave-1). Evidence:
[docs/verification/master-wave1-dynamic.md](../verification/master-wave1-dynamic.md).

## Context
Mission Engine v0 ([ADR-0027](0027-mission-engine-v0.md)) executes bound, verified, multi-agent missions,
but only from two deterministic templates. Wave 1 asks for this:
- a real model understands a previously unseen objective and plans its execution;
- the plan is validated before it runs;
- agents run real tools under Guardian;
- results are checked independently;
- a coordinator consolidates the outcome;
- memory carries knowledge to later tasks.

It also asks that no arbitrary model-generated code runs, that missing parameters are never assumed, and
that a real configured provider is used in demonstrations.

## Decision
1. **The model plans; it never computes or executes.**
   - The Planning agent (`vector.missions.dynamic.Planner`) makes up to four kinds of structured calls:
     understand → select tools (only when more than 8 are available) → plan → repair (at most 2).
   - Each reply is JSON constrained by a JSON Schema (`response_schema` passed through the Router to
     llama.cpp `response_format` or Ollama `format`) and is still validated afterwards.
   - The output is a `mission.v0` document that the existing engine executes. The mission is therefore
     subject to every ADR-0027 rule: tools run as the owning agent, Guardian decides every call, and
     results are checked.
2. **Validation before anything is stored or run.** A plan is rejected with specific errors, which are
   returned to the model for repair, if any of the following holds:
   - a step names a tool not offered, or an owner that may not run it; a user-only tool (`reality.create`)
     must be owned by the user;
   - a numeric argument is not one of the **stated values**. Settings such as `steps` and `max_results`
     are the only exception;
   - the arguments fail the tool's own pydantic input model (references are replaced by placeholders);
   - a reference has no dependency, or a cross-check does not name `<step>.<output path>`, or its scale
     is invalid;
   - the engine's own `validate` fails (cycles, unknown agents and so on).

   **Stated values** are the values the model read from the objective. Each must literally appear in
   its source, either the objective text or a quoted memory. A value the model computed (for example
   "ratio 2.5") is rejected.
3. **Ask, do not assume.** Missing inputs produce `needs_input` with the model's question, and nothing
   is planned. Quantities the user asks to compute are listed separately (`to_compute`). A "missing"
   item that names one of them is reclassified, and that is recorded in the trace.
4. **Independent verification is a rule, not a hope.** In a dynamic mission, every completed
   `computed_by_solver`/`calculated` step must be referenced by a cross-check. Otherwise the deterministic
   Verification agent blocks `completed` (`independence_issues`).
5. **Coordinator consolidation is grounding-checked.** After the mission finishes, the Coordinator
   (a model call) writes the outcome from the recorded facts only. Every number in its text must appear
   in those facts, allowing for rounding. Otherwise the report marks it `NOT grounded` and lists the
   numbers. The verification section stays authoritative.
6. **Guardian is not loosened.**
   - Model calls are made as `agent:planning` / `agent:coordinator`. Agents stay at autonomy L1, and
     `model.invoke` is R2, so Guardian asks the owner before every call.
   - The planning job pauses (`awaiting_approval`, with the approval id). The owner approves or denies
     through `POST /missions/model-approvals/{id}`, which needs administrative actions.
   - The Router then makes exactly that call once with the single-use approval:
     `approval_id` → `ModelClient` → `guardian.permit`, which checks fingerprint and actor.
   - Running these calls under the user's actor was considered and rejected: it would bypass the
     agents' autonomy limit.
   - Raising an agent's autonomy remains possible only in Guardian (no API was added). A user-facing
     autonomy control is a security-boundary change that needs the owner's decision.
7. **Memory.**
   - Before planning, `memory.for_context(objective)` offers relevant memories. Values may cite a memory
     as `memory:<id>` and must appear in its text.
   - After a mission completes, one episodic `task_outcome` system record is kept. It holds the stated
     values, the results that passed their checks, and the mission id in provenance. Execution events
     and unverified results are not stored. Memory inspection and deletion use the existing memory API.
8. **The real model is local and free.**
   - llama.cpp `llama-server` (MIT) serves Qwen3-4B, GGUF Q4_K_M (Apache-2.0, thinking disabled with `/no_think`) on loopback.
   - It is registered as `openai_compat` with `openai_compat_is_local=true` and a `user_declared` general
     level-2 capability in `models.local.yaml`.
   - No weights are committed. Paid providers remain disabled.
9. **Core.** "mission: …" plans dynamically when a model is configured (`mission.planning` event, and the
   workspace follows the job). Without a model, the template compiler is used.

10. **Hybrid planning (revision after real-model runs 1–6).** The model writes a *sketch*, not argument
    structures. Responsibilities are split:
    | Layer | Does |
    |---|---|
    | Language model | understands the objective, picks capability areas and tools, orders steps, names which stated value feeds which input, writes formulas for independent checks (names only, no numbers) |
    | Deterministic binder (`missions/binding.py`) | turns the sketch into arguments from tool contracts (`contracts.Slot`), checks units without converting, turns step references into `$ref`, derives cross-check scales from output units |
    | Tool contracts and input models | validate every argument before anything runs |
    | Mission validator (`engine.validate`) | owners, dependencies, references, step limits |
    | Engines (Reality Engine, scientific evaluator) | compute every value |
    | Verification agent | cross-checks and acceptance checks against engine outputs |
    | Guardian | authorizes every model call and every tool call |

    The model is never the source of a calculated value. A formula may contain only stated value names,
    earlier formula names, a fixed function list and small structural constants (0.5, 1, 2, 3, 4, 10, 60,
    100, 1000). When only one party may run a tool, the registry assigns that owner (noted in the trace)
    instead of spending a repair round. Tools without a bindable contract keep the previous path (model
    arguments, validated). Tool selection shows the chosen areas in full and the rest of the catalogue by
    id, so every tool stays discoverable without sending every description again. The plan stage is
    capped at 1,200 output tokens and the repair limit stays at 2.
11. **Providers.** The registry (`config/models.yaml`) lists only hosted Anthropic models. None is configured
    (no key), and using one would be a paid, recurring cost and would send mission text off the machine, so
    the owner must approve it first. The only free option that is available today is a local model through
    `openai_compat` (llama.cpp). On this 4-core, 15 GB machine an 8B model would run at about half the 4B
    model's speed, so a larger local model does not help here. The hybrid split reduces how much reasoning
    is needed instead. Hosted providers stay supported: the planner goes through the Router unchanged.

### Investigated, not implemented: mission-scoped model authorization
Today every agent model call needs an owner approval: `model.invoke` is R2 and agents run at L1. A
narrower alternative to raising agent autonomy is a **mission grant**. When the owner approves a plan job, Guardian would
record a single grant bound to that job's id, with the following limits:
the actors (`agent:planning`, `agent:coordinator`), the capability (`model.invoke`), the provider and model
pinned by the Router at approval time, a call budget (for example 6), a token budget and an expiry (for
example 30 minutes). Each call would consume budget and be audited as `grant.consume`. A grant
would never cover tool calls, which keep their own Guardian decisions. It would not survive a restart and could be
revoked. This changes the security boundary, so it is left for the owner to decide and is not built.

## Consequences
- Missions are no longer limited to templates. Their decomposition, tool choice, ownership and
  cross-checks come from the model, within limits the platform enforces.
- A small CPU model is slow (minutes per plan) and often wrong. The validator and the repair loop turn
  that into rejected plans and honest failures, not unsafe execution. Failure rates are measured, not
  assumed (see the verification document).
- Every model call needs an owner approval at L1. This is deliberate friction until the owner chooses
  to change an agent's autonomy.
- The Router's byte-based token bound is conservative. Planning therefore needs a 16k context for
  repairs.
