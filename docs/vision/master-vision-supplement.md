# Master Vision Supplement

**Status:** agreed scope, received 2026-12-14. **Relation:** supplement to the
*V.E.C.T.O.R. — Master Project Vision & Technical Specification v1.0* (37 pages). The original
stays the foundational reference and is not modified; the original PDF is kept outside the
repository. The two documents together define the complete agreed scope. Newer explicit decisions
supersede older conflicting ones; every supersession is in the
[decision register](decision-register.md).

Every individual requirement from both documents is in
[capability-catalog.yaml](capability-catalog.yaml) with its source section (`v1 §x` or
`sup §x`), maturity, evidence and gap. This page is a structured summary of the supplement, not a
replacement for it.

## Identity and purpose (sup Part I–II)

V.E.C.T.O.R. — *Visionary Engine for Computational Theory, Operations & Research*, tagline
*Think beyond the known* — is a unified intelligence platform for scientific exploration,
reasoning, engineering, computational research, software development, perception and authorized
task execution. It is not a chatbot, a wrapper around one model, a set of disconnected tools, a
decorative interface, or a system that claims capabilities it cannot perform.

Seventeen purposes: understand complex objectives; reason; identify missing information;
research; connect disciplines; generate and evaluate hypotheses; verified mathematics; design
engineering systems; realistic 3D representations; appropriate simulations; software
development; coordinate specialist agents; execute authorized multi-step missions; perceive and
interact with the physical environment; interconnected long-term knowledge; self-evaluation;
controlled improvement.

Product direction: a J.A.R.V.I.S.-*inspired* personal intelligence experience (identity, voice,
two-way conversation, wake word, perception, gestures, memory, task execution, a futuristic
interface, real scientific and engineering function) for enthusiasts, developers, engineers and
researchers. The identity is original: no protected artwork, logos, characters, trademarks or
interface assets. Commercial positioning is an opportunity to explore and must not distort the
technical vision.

## One unified intelligence (sup Part III)

```
input → understanding → context → Core → reasoning & planning → model router
      → mission & task orchestration → Guardian authorization → engines & agents
      → result verification → memory & knowledge update → unified response
```

Spoken, typed and visual requests enter the same contextual architecture. No separate assistant
per modality.

## Capability catalog (sup Part IV–XIII)

| § | Area | What the supplement adds or sharpens beyond v1.0 |
|---|---|---|
| 4 | Core | Structured task specification for engines; visual, voice and knowledge-graph context; cross-domain reasoning; result verification and memory update as Core stages |
| 5 | Model router | Lightweight local, large local, cloud and specialised models; hybrid policy; cost/privacy/latency routing; fallbacks without silent substitution of the user's choices |
| 6 | Memory & knowledge | Semantic vectors, knowledge graph, cross-engine knowledge reuse, provenance and forgetting controls |
| 7 | Agents & missions | Nine required agents and seven later ones; agent registration, capabilities, task assignment, communication, shared context, handoffs, aggregation, dependencies, failure recovery, verification, human oversight; an **autonomous mission engine** that is "an actual coordinated execution architecture", not agents talking |
| 8 | Tools | Web, files, documents, system, vision, programming tools, MCP, all under Guardian |
| 9–11 | Research, scientific computing, discovery | Twelve-step research workflow; epistemic distinctions; symbolic/numerical/statistical computing; discovery with prior-art checks |
| 12–14 | Reality, modelling & visualisation, simulation | Real geometry and materials, CAD interchange, a modular solver registry with assumptions/units/method/version/validation/limits, mechanics, thermal, fluids, electromagnetics, multiphysics; visual animation never presented as simulation |
| 15 | Invention engine | The 14-step invention workflow (v1 Part II §3) with traceability, prior art and validation plans |
| 16 | Earth digital twin | Atmosphere, oceans, geology, ecosystems, human systems, scenarios, data assimilation (v1 Part II §4) |
| 17–21 | Voice, vision, gesture, spatial, spatial AR | Natural interruptions, wake word, bilingual; scene understanding and OCR; safe gestures; spatial levels; body-tracked engineering visualisation |
| 22 | Smart home & lifestyle | Validated device integrations with explicit authorization; no automatic purchases |
| 23 | Software development | Repository understanding, generation, tests, debugging, refactoring, sandboxed execution, version control |
| 24–25 | Guardian & evolution | Platform-wide authorization; controlled, reversible, approved improvement; no autonomous modification of security controls |
| 26–29 | Platform & runtime | Full application, local/cloud/hybrid runtime, local-first sync, hardware and resource intelligence |

## Devices and interface (sup Part XIV–XV)

- **Full application** across operating systems remains a long-term goal (sup §30); the web
  client is temporary. **Mobile companion** later (§31). **Smart glasses deferred** (§32).
- **Official Orb** (§33): one golden/orange Orb, unchanged, no pedestal/base/floor/reflection;
  states change motion and light only.
- **Default home** (§34): black, Orb, clock, date. Features appear when invoked. Privacy
  indicators always visible during capture.
- **Animation and final interface refinement deferred** (§35) until the engines are ready; the
  current motion has not been approved by the owner (M-3 outstanding).

## Visible engineering progress (sup Part XVI, §36)

Every major engine delivers (A) the real capability — implementation, stable interfaces, Core
integration, Guardian permissions, tests, performance data, reproducibility, documented limits —
and (B) visible proof from the real subsystem — a working demonstration with actual input and
output, a recording, measurements and a comparison against acceptance criteria. Mockups do not
count.

## Quality, security and strategy (sup Part XVII–XVIII)

- **Trustworthiness** (§37): distinguish retrieved information, established facts, published
  findings, calculated results, derivations, model predictions, hypotheses, speculation and
  experimentally validated findings; provenance for important results; no novelty claim without
  prior art; no "validated" without verification; no simulation claim for an animation; no
  physical measurement from an uncalibrated camera.
- **Security** (§38): explicit mic and camera permission; no covert recording; no unauthorized
  transmission or hidden storage of sensitive media; explicit permission for integrations;
  controlled system and file access; human approval for sensitive actions; auditable execution;
  no agent privilege escalation; no autonomous modification of security controls.
- **Strategy** (§39–41): maximum *verified* progress, organised in workstreams A–F, dependency
  aware, with shared contracts for context, I/O, tool invocation, permissions, memory, events,
  errors, observability, provenance and verification; integration from the start; reuse tested
  libraries; no rewrites of working components, duplicate engines, decorative features,
  artificially passed criteria or completion claims from mocks.

## Status and the full-system experience (sup Part XIX–XX)

Part XIX restates the Days 1–5 status, to be verified against the repository; the verified state
is in [the audit](../verification/master-capability-audit.md). Part XX (§42) describes the
eventual end-to-end experience: understand the objective, retrieve memory, identify missing
information, plan a mission, select models, assign agents, research, extract evidence and
contradictions, model mathematically, compute, design, simulate, analyse, verify, revise, report
and remember — under Guardian, with the user in control.

## Part XXI — the immediate directive

Audit before building; map every requirement to evidence; classify per §44; compute the §45
weighted figures; build the §46 dependency graph and parallel roadmap; then (§47) start the
highest-priority ready implementation on the critical path with visible proof. The outputs are
listed in the [audit](../verification/master-capability-audit.md).
