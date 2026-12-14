# Deferred and future capabilities

Nothing approved in the Master Vision v1.0 or the supplement leaves the scope silently. A
capability that is not being built now is in one of two states:

- **Deferred** — the owner explicitly postponed it. It is not started until the owner lifts the
  deferral. Deferred requirements are excluded from the *in scope* completion figures and
  included in the *full vision* figures.
- **Future (later)** — approved and planned, but behind its dependencies in the
  [acceleration roadmap](../roadmap/master-acceleration-roadmap.md). It counts in every
  completion figure (at its current maturity, usually M0 or M1).

The authoritative, generated list is the *Deferred and future capabilities* section of
[capability-catalog.md](capability-catalog.md), built from
[capability-catalog.yaml](capability-catalog.yaml). A test fails if the generated list is stale.

## Explicitly deferred by the owner

| Requirement | Why | Condition to resume |
|---|---|---|
| Smart glasses (`platform.release.glasses`) — translation, subtitles, minimal information; no Orb on the lenses | Supplement §32 | Owner decision, after the full application |
| Final Orb motion (`identity.orb.motion`) | M-1 and M-2 passed, but the owner is not satisfied; M-3 owner approval outstanding (sup §35) | Engines ready and the owner reopens interface work |
| Orb state refinement (`identity.orb.states`) | Part of the animation programme (sup §35) | Same |
| System dashboard refinement (`ui.hud.dashboard`) | Final interface refinement postponed (sup §35) | Same |
| Final interface and cinematic experience (`ui.hud.final`) | Postponed until the engines are ready (sup §35) | Same |

The official Orb and the default home screen are **protected**, not deferred: they stay exactly
as they are during the acceleration programme.

## Future capabilities by area

These are approved and will be built after their dependencies. The catalog has one row per
requirement; this is the overview.

| Area | Future capabilities (M0/M1 today) | Main blocker |
|---|---|---|
| Missions & agents | Long-term research projects; later agents (vision, simulation, discovery, CAD, materials, robotics, mission execution) | The mission engine (scheduled now) |
| Tools | YouTube retrieval; application and browser launching; development environment; MCP; screen understanding | Sandbox and system-tool policy |
| Engineering outputs | Bill of materials and manufacturing documentation; schematics and circuit diagrams | CAD kernel and interchange |
| Simulation | Fluids; electromagnetics and circuits; optics; materials models; chemistry and biology; field visualisation | Common solver framework (scheduled now) |
| Earth digital twin | Federated architecture, cross-domain coupling, domains, virtual experiments | Simulation domains, semantic memory, PostgreSQL |
| Spatial | Plane detection, pose, tracking, anchors; metric measurement; scene-change detection; two-hand gestures | Real devices with depth or WebXR |
| Spatial AR & body | Body pose; body-placed overlays (exoskeleton concepts) with disclaimers | Spatial tracking and reality rendering |
| Smart home & lifestyle | Device control, automation, Matter/Thread/Zigbee/Home Assistant; reminders, calendar, tasks | A validated bridge, a real device, Guardian smart-home policy |
| Evolution | Improvement proposals, regression monitoring, rollout and rollback, self-limits | Mission engine and completion verification |
| Runtime & platform | Cloud runtime; PostgreSQL; local-first sync; portable install; full application; mobile companion; release process | Queue, local runtime and contracts |
| Identity | Configurable personality separate from reasoning; configurable voice style | Real model in the loop |
| Programming | Documentation generation and the rest of the development loop | Sandbox, local model |

## Rules

1. Removing a requirement from the catalog needs an entry in the
   [decision register](decision-register.md) naming the owner's decision.
2. A deferred requirement is never reported as implemented, and its existing partial work (for
   example the Orb motion, M2) keeps its honest status.
3. Moving a requirement from *later* to *now* follows the dependency graph in the
   [generated audit](../verification/master-capability-audit.generated.md).
