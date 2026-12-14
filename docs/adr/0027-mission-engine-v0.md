# ADR-0027: Mission Engine v0 (bound multi-step execution across agents and engines)

**Status:** Accepted (2026-12-14). First critical-path item of the master acceleration roadmap.
Details: [docs/missions.md](../missions.md). Evidence:
[docs/verification/master-wave1-missions.md](../verification/master-wave1-missions.md).

## Context
The master capability audit (2026-12-14) found that the critical path of the agreed vision runs through
`core.exec` → `core.verify` → `missions.engine`. Before this change:
- the planning engine produced validated plan DAGs that nothing executed;
- agents only proposed actions; they never executed a tool;
- every engine (reality, scientific, research, concepts) worked alone behind its own tools;
- nothing compared one engine's result with another's.

The directive asks for no isolated engine, shared authorization contracts, preserved evidence and
uncertainty, Guardian over everything, and visible proof.

## Decision
1. **A pure library, `vector.missions`.** It contains:
   - the schema (`mission.v0`), references between steps, checks and cross-checks;
   - two deterministic templates;
   - the engine state machine;
   - the verification report.

   An import-linter contract forbids it from importing Guardian, persistence, tools, agents, the Core, the
   API, any engine, or any network or process module. It reaches tools, agents and storage only through
   three ports (`ToolPort`, `AgentDirectory`, a save callback).
2. **Every step runs through the existing tool service.**
   - Each step is submitted as its owner, `agent:<id>` or `user:owner`, with
     `origin = {mission_id, mission_step}`.
   - Guardian decides every call with the existing rules. Agents are at autonomy L1, so a network (R2)
     step pauses for approval.
   - The mission does not grant, widen or cache any permission.
3. **Privilege is validated before anything runs.**
   - A step's tool must be in its agent's registry entry, and the agent must be enabled.
   - References may only point at ancestors.
   - A user-owned step may not take another step's output. Only the user's own stated values run with
     user authority, and the Reality Engine already forbids agents from creating scenes.
   - The mission's definition digest (objective, template, step bindings, cross-checks) is recorded
     when it is created and started.
4. **Templates, not invention.**
   - The objective is matched to a template.
   - A missing critical value raises `needs_input` with a question. Nothing is assumed.
   - Templates carry their assumptions and limitations, which are copied into the report.
5. **Verification is part of the engine.**
   - Each step has acceptance checks over its real output.
   - Cross-checks compare values from different engines, for example solver output speed against an
     independently evaluated formula.
   - A mission is `completed` only if every step completed and every check passed.
     `completed_with_issues` means every required step produced output but something did not hold.
     Otherwise the mission is `failed`.
   - Each result carries an epistemic label: computed by solver, calculated, retrieved, structured or
     assessed.
6. **Persistence and visibility.**
   - Migration 0019 adds a `mission` row, versioned with optimistic locking, and an append-only
     `mission_event` log.
   - Events are published on the bus as `mission.*`. Guardian's audit records create, start and
     approvals.
   - REST under `/api/v1/missions`.
   - A missions workspace in the HUD.
   - The Core starts a mission from an explicit EN/AR phrase ("mission: …", "run a mission to …",
     "مهمة: …") and opens the workspace on it.
7. **Agent privilege lists grow only where a template needs it.**
   - research: `web.search_scholarly`
   - mathematics: `science.evaluate_model`
   - engineering: `reality.simulate`, `reality.inspect`, `reality.state`, but not `reality.create`.

## Consequences
- The first real path where several agents and engines work on one objective and are checked against
  each other, in the real application, under Guardian.
- No language model is involved. Missions are deterministic and reproducible from the digest, but only
  objectives that fit a template can run. Free-form plans from the planning engine are not yet compiled
  into missions.
- A pending approval is durable in Guardian, but the mission waiting on it is resumed only within the
  running gateway. After a restart it stays `awaiting_approval`, and resolving it is future work.
- No retry policy. A failed or refused step skips its dependants, and that is reported.
- No new dependency.

## Alternatives considered
- **Executing planning-engine DAGs directly.** Plans name tools loosely, without bound arguments or
  owners. Running them would mean inventing arguments, which the directive forbids. Binding plans to
  missions is the next step, not this one.
- **Letting agents create scenes.** Rejected: the Reality Engine's rule that dimensions are never
  invented by an agent stays.
- **A general workflow library.** Not needed for v0. The state machine is about 300 lines and fully
  tested.
