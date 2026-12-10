# Documentation

| Path | Contents |
|---|---|
| `architecture/` | System architecture (v0.1 assessment, approved basis) |
| `adr/` | Architecture decision records |
| `security/` | Guardian security model and threat notes |
| `development.md` | Setup, commands, workflow, Chromebook notes |
| `preview.md` | Online preview via GitHub Codespaces, smoke test |
| `design/hud-fidelity.md` | HUD visual QA vs the cyan reference: scores, comparisons, deviations (superseded in part on Phase C Day 1) |
| `providers.md`, `router.md` | Provider layer (Day 3) and Model Router (Day 4) |
| `core.md` | Core engine v0: understanding, context, lifecycle, chat WebSocket protocol (Day 5) |
| `hud-conversation.md` | HUD conversation integration: client, lifecycle display, Energy Core mapping, e2e (Day 6) |
| `current-project-state.md` | Audit of 2026-12-09: repository snapshot, test evidence, every registered capability classified with code paths and tests, renderer and audio findings, gaps against the 2026-12-09 directive, defects and debt |
| `7-day-acceleration-plan.md` | The seven-day plan (P0/P1/P2) after the 2026-12-09 directive, approved on 2026-12-10, with the owner's decisions and the risks; Day 1 done |
| `verification/phase-c-day-1.md`, `../scripts/visual_qa/home_qa.sh`, `../scripts/device/` | Phase C Day 1: the official Orb renderer, the idle home screen, the visual gates V-1 to V-3 (11 captures and a 9-state matrix), the retired cyan checks, and the Chromebook P-1/P-2 harness (prepared, not run on the device) |
| `orb-identity-and-motion-spec.md`, `design/reference/official/` | The one Orb: identity rules (no pedestal, no recolouring), registration evidence, frame-by-frame motion measurements of the reference clip, the real-time reconstruction design, zoom, states, acceptance |
| `immersive-interface-spec.md` | Idle home screen (Orb, clock, date on black) measured from the official reference, the 16 on-demand workspaces, permissions and indicators, the screenshot comparison pipeline |
| `3d-technology-evaluation.md` | Rendering stack evaluation (raw WebGL2 for the Orb; three.js only for 3D workspaces; no R3F, GSAP or post-processing for now) |
| `voice-model-research.md`, `voice-model-integration.md`, `../scripts/voice/` | Free local voice: candidates and licences, the excluded film-voice clone, measured speed, memory and intelligibility, the provisional selection; the integration plan (explicit choice, no fallback); pinned download and verify scripts |
| `new-feature-registry.md`, `capability-dependency-graph.md`, `capability-quality-gates.md` | The directive's features with status and acceptance criteria, how they depend on each other and on existing capabilities, and the gates (code, visual, motion, voice, device, security, docs) |
| `roadmap.md` | 20-day Alpha plan with live progress, and the long-term roadmap |
| `research.md`, `verification/` | Research Engine v0 (Day 12) and the Day 12 acceptance verification (CI, live scholarly smoke test, PDF, trust, integrity) |
| `scientific.md`, `verification/day13-scientific.md` | Scientific Computing Engine v0 (Day 13): safe expression language, structured computations, worker isolation, verification statuses, optional dependencies, acceptance |
| `simulation.md`, `verification/day14-simulation.md` | Scientific Simulation Engine v0 (Day 14): ODE specification, solvers, numerical verification, limits, worker governance, Guardian audit, acceptance |
| `programming.md`, `verification/day16-programming.md` | Programming Intelligence v0 (Day 16): static project inspection, parse levels, dependency and architecture model, diagnosis (confirmed_static vs suspected), hash-bound patch proposals with stale detection, static verification, Guardian-checked tools, acceptance |
| `concept-to-reality.md`, `verification/day19-concept-to-reality.md` | Concept-to-Reality Engine V0 (Day 19): EN/AR idea intake with stated vs inferred elements and listed unknowns, parameter checks, principle conflicts with reframes, five-way classification, competing architectures, nested Guardian-checked evaluations with separate feasibility levels, staged prototype roadmaps, lifecycle, 18-section reports, acceptance; Day 19.1 (`verification/day19.1-concept-intelligence.md`): model assistance with validation and fallback, structured architectures, research tasks with provenance, dimensional checks, evidence tiers, nesting limits |
| `design-engine.md`, `verification/day20-design.md` | Parametric Engineering Design & Optimization Engine V0 (Day 20): design specification from a concept architecture, parameter provenance and uncertainty, equations with dimensional checks, constraints with requirement traceability, bounded configurations, Guardian-checked calculations and simulations, sensitivity, Pareto comparison and bounded refinement, separate verification levels, version history, 18-section reports, acceptance |
| `geometry-engine.md`, `verification/day21-geometry.md` | Geometry & CAD Intelligence V0 (Day 21): geometric models of idealised primitives drafted from a design (component identity and parameter provenance kept, unknown sizes never invented), coordinate conventions, assembly trees and mates, interference with stated methods (bounding boxes vs. exact or certified distances), clearance and containment, deterministic glTF visualisation export (no STEP: CAD kernel investigation), stale detection and explicit sync, acceptance |
| `discovery.md` (Day 18 section), `verification/day18-reasoning.md` | Scientific Reasoning & Hypothesis Intelligence V1 (Day 18): EN/AR semantic understanding, causal reasoning, hypothesis competition, refinement history, critic and Scientific Critic agent, optional validated model proposals, acceptance |
| `discovery.md`, `verification/day17-discovery.md` | Discovery & Innovation Engine v0 (Day 17): discovery specification with epistemic kinds, knowledge map, contradictions, gaps (local novelty only), competing hypotheses, explicit-criteria heuristic ranking, investigation plans and nested Guardian-checked computations, evidence-gated lifecycle, reports, acceptance |
| `engineering.md`, `verification/day15-engineering.md` | Engineering Intelligence v0 (Day 15): problem specification, requirements, constraints, candidates, Guardian-checked calculations and simulations, comparison, verification, reports, acceptance |
