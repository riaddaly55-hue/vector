# Master acceleration roadmap

**Governs development from 2026-12-14** ([decision D-08](../vision/decision-register.md)). The
20-day Alpha plan and the 7-day plan in [../roadmap.md](../roadmap.md) and
[../7-day-acceleration-plan.md](../7-day-acceleration-plan.md) remain as history.

Progress is measured by verified, integrated capabilities — the requirement-weighted figures in
the [generated audit](../verification/master-capability-audit.generated.md) — never by commits,
tests, files or days. The dependency waves and the critical path below are computed from
[capability-catalog.yaml](../vision/capability-catalog.yaml) by `scripts/vision/catalog.py`;
this page interprets them.

## 1. What the dependency graph says

The catalog groups the 233 requirements into 52 groups and records which groups each one needs.
Three facts dominate:

1. **The critical path runs through the execution spine**:
   `core.understand → core.reason → core.plan → core.exec → core.verify → missions.engine →
   evolution.engine`. Understanding and planning are M2–M3; **execution, completion verification
   and the mission engine are M0–M1**. Every engine can be called, but nothing turns a plan into
   executed, verified work. This is the single largest gap between the repository and the
   "one unified intelligence" principle.
2. **No model path has been verified with a real model** (`product.proof.realmodel`, M0). The
   router, Core, agents, reasoning and the model-assisted engine paths have only met mocks and
   recorded fixtures. `router.local` (M1) blocks semantic memory, the local runtime, programming
   generation and real-model proof.
3. **Shared contracts are missing** where the supplement §40 requires them: one task-spec
   contract (`core.understand.spec`), one epistemic-status type across research, discovery,
   concepts and engineering (`research.flow.epistemic`), one solver contract
   (`sim.core.framework`), and cross-engine memory recall (`memory.store.crossengine`).

Weak interfaces and duplication found by the audit:

| Finding | Where | Consequence | Action |
|---|---|---|---|
| Plans name Guardian capabilities (`fs.read`, `net.fetch`) but not concrete tools and arguments | `planning/` | A plan cannot be executed as written | Mission steps bind tasks to registered tools (Wave A1) |
| Agents' actions are proposals only | `agents/coordinator.py` | "Agents talking", not coordinated execution | Agents become step owners whose actor identity Guardian checks (Wave A1/B1) |
| Two solver families with different contracts | `simulation/` (ODE) vs. `reality/` solver registry | Duplicate simulation interfaces | One solver contract (Wave D1) |
| Five engines each define their own evidence/epistemic labels | research, discovery, concepts, design, engineering | Results cannot be compared or chained with their status intact | Shared epistemic type (Wave C1) |
| Memory retrieval is lexical; engines never recall each other's records | `memory/` | No cross-task knowledge reuse | Embeddings port with a local model, cross-engine recall (Wave B1) |
| No job queue or sandbox | `kernel.queue`, `guardian.sandbox` | Long missions block a request; code cannot be run | Durable mission runs on SQLite first; sandbox in F1 |

Bottlenecks (groups most others depend on): `guardian.policy` (23 dependents), `router.models`
(16), `tools.registry` (14), `core.understand` and `platform.arch` (10), `scicomp.ops` (9),
`memory.store`, `router.local`, `platform.db` (8). All are at least M1, and the first three are
M2–M3, which is why execution can start now.

## 2. Waves and workstreams

A wave starts when its dependencies are usable (weighted mean M2 or better). Workstreams own
packages to avoid conflicting edits; shared contracts are owned by Workstream A and changed only
through an ADR.

| Wave | A — Unified intelligence & routing | B — Memory, knowledge & agents | C — Research, science & discovery | D — Engineering, reality & simulation | E — Voice, vision, gesture & spatial | F — Guardian, platform, runtime & integrations |
|---|---|---|---|---|---|---|
| **1 (now)** | **Mission engine v0: plan → bound steps → Guardian-checked execution → per-step verification → consolidated result** (core.exec, core.verify, missions.engine); visible mission workspace | Agents own mission steps under their own Guardian identity (agents.net.tools); results remembered | Shared epistemic type proposal (ADR) | Solver contract proposal (ADR) | Keep M2 foundations; no new surface | Durable mission runs on SQLite; approvals as mission checkpoints |
| **2** | Real local model through the router, measured (router.local, product.proof.realmodel); Core and agents re-run against it | Embedding model + vector index (memory.semantic); cross-engine recall | Research → discovery → concepts as a mission template; prior-art search | Design → geometry → reality → simulate as a mission template; second solver on the common contract | Voice and camera requests enter missions through Core; physical mic/speaker tests | Sandbox (guardian.sandbox) for code and shell; secrets vault; queue |
| **3** | Hybrid runtime placement; model-assisted understanding | Knowledge graph; agent failure recovery and handoffs | Interactive research workspace; dataset ingestion | Structural FE / thermal field solver; STEP interchange; field visualisation | Real-device camera validation; Egyptian Arabic voice quality | Integrations framework; first validated smart-home bridge (authorized) |
| **4** | Evolution proposals from mission outcomes | Long-term research projects | Discovery pattern mining | Earth-twin federation architecture | Spatial tracking on capable devices; body pose | Full application; sync; release process |

**Wave 1 status (2026-12-14).**
- **Delivered: Workstream A item, and the agent-ownership and approval-checkpoint parts of B and F.**
  See [master-wave1-missions.md](../verification/master-wave1-missions.md).
- **Not delivered in wave 1:**
  - binding free-form planning-engine plans to missions;
  - "results remembered" (no memory write-back);
  - durable resumption after a restart;
  - the epistemic-type and solver-contract ADRs.
- **Next:** these move to the head of wave 2, next to real-model verification.

Deferred and not scheduled: smart glasses; final Orb motion and interface refinement
([deferred-and-future-capabilities.md](../vision/deferred-and-future-capabilities.md)). The
official Orb and the default home screen stay protected.

## 3. Concurrency

Genuinely parallel in Wave 1–2 (different packages, no shared state beyond the contracts):

- Workstream A's mission engine and Workstream F's persistence for it are one piece of work
  (same migration) — not parallel.
- Workstream A's real-model verification (router, adapters, measurement scripts) is independent
  of the mission engine and can run in parallel once Wave 1 lands.
- Workstream C's epistemic ADR and D's solver ADR are documents with no code dependency on
  Wave 1 and can proceed in parallel.
- Workstream E is intentionally held at its M2 foundations; the next E work needs Core missions
  and real devices.

Not parallel: semantic memory needs a local model (A, Wave 2); mission templates for C and D
need the mission engine (A, Wave 1).

## 4. Definition of done for each wave item

Every item ships both outputs from supplement §36:

- **Capability**: implementation behind a stable interface, Core integration, Guardian
  permissions, tests in CI, measured performance, reproducibility, documented limits, and the
  catalog entry updated with evidence paths.
- **Visible proof**: a demonstration from the real subsystem with actual input and output, a
  recording or captured artefacts, measurements, and a comparison against the acceptance
  criteria. A mock is labelled as a mock and never counts as real-model verification.
