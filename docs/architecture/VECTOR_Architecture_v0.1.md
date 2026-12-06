# V.E.C.T.O.R. — Engineering Assessment & Architecture Proposal

**Document:** Architecture Assessment v0.1 (DRAFT — awaiting approval)
**Inputs:** Master Project Specification v1.0 (Part I + Part II, 37 pp.), HUD visual references (2 images), repository `riaddaly55-hue/vector` @ `b640e28`
**Date:** 2026-12-03
**Status of this document:** Proposed design. **Nothing described here is implemented.**

---

## 0. Ground Truth & Status Conventions

### 0.1 What exists today (verified by inspecting the repository)

| Item | State |
|---|---|
| `README.md` | 2 lines: project name + one-sentence description |
| `.gitignore` | Standard Python template |
| Application code | **None** |
| Tests, CI, infra, docs | **None** |
| Legacy Tinkle files (`tinkle_core.js`, `tinkle_hud_max.js`, `launch.py`, …) | **Not in this repository** — cannot be evaluated until provided |

### 0.2 Maturity ladder (from Spec §30 — used for every capability, everywhere)

| Code | Meaning |
|---|---|
| **M0** | Proposed capability |
| **M1** | Approved design |
| **M2** | Implementation started |
| **M3** | Implementation completed |
| **M4** | Tested and verified |
| **M5** | Production-ready |

Every capability in this document is currently **M0**. On approval of this document, the items you approve become **M1**. I propose the repository carries a machine-readable `capabilities.yaml` so the HUD and docs can never claim a higher maturity than the registry records.

### 0.3 Epistemic status ladder (unifies Spec Part I §9 and Part II §3, §6)

The spec uses three slightly different taxonomies for "how true is this claim". I propose one shared enum used by Research, Discovery, Invention, Engineering and Memory:

| Code | Label | Example |
|---|---|---|
| **E0** | Speculative concept | "A room-temperature superconducting exosuit actuator" |
| **E1** | Hypothesis | Proposed, testable, not yet tested |
| **E2** | Logical inference | Follows from premises; not independently checked |
| **E3** | Mathematically derived | Derivation exists and was symbolically checked |
| **E4** | Computationally verified | Simulated / numerically reproduced by V.E.C.T.O.R. |
| **E5** | Published finding | Peer-reviewed source, cited |
| **E6** | Established / experimentally validated | Textbook-level consensus or replicated experiment |
| **U** | Unverified claim | Source unknown or unreliable |

Rule: **an output's status is the minimum of its inputs' statuses** unless a verification step explicitly raises it. Engineering outputs are never labelled "certified" (Spec §12).

### 0.4 Discrepancies found in the inputs (need your decision)

1. **Name expansion.** Spec + your message: *Visionary Engine for Computational Theory, Operations & Research*. HUD reference image: *Virtual Engine for Cognitive Tasks, Operations & Reasoning*. → I assume the **spec version is canonical** and the HUD subtitle will be updated.
2. **HUD shows features not in the spec text:** *3D Interactive Explanation* (anatomical heart, Physics/Chemistry/… tabs), *Multimodal Perception*, *Computer & Device Control*, *Proactive Intelligence* (reminders, suggestions), *Cross-Platform Ecosystem*, *Agent Ecosystem* with Browser/Communication/Automation agents, *Settings → Privacy & Security / Integrations*. → I have **added them as requirements** (marked *HUD-derived*) so nothing is skipped.
3. **HUD model list (GPT-5, Claude 4, Gemini 2.5, Llama 3)** is illustrative. The Model Registry must be data-driven so names are never hard-coded.
4. **Spec §3.5 mandates Redis + Celery.** On the 4 GB target this is the single costliest choice in RAM. I propose a queue *abstraction* (ADR-03 below) so Redis/Celery remain the cloud implementation while local uses a lighter backend.

---

## 1. Requirements Analysis

### 1.1 Functional requirements (complete inventory)

IDs are stable and will be referenced by tests and the capability registry. "Src" = spec section (P1 = Part I, P2 = Part II, HUD = visual reference).

#### FR-CORE — Core Intelligence Engine (P1 §1.3, §4)
| ID | Requirement |
|---|---|
| CORE-01 | Convert natural language into a structured **Objective** (intent, outcome, constraints, resources, context, missing info) |
| CORE-02 | Ask clarifying questions when missing information blocks progress |
| CORE-03 | **Context Manager**: assemble context from conversation, long-term, project, knowledge, documents, prior task results under a token budget |
| CORE-04 | **Reasoning Engine**: decomposition, logical evaluation, hypothesis assessment, constraint analysis, decision support, uncertainty identification |
| CORE-05 | **Planning Engine**: produce an executable **Plan** (DAG of steps with requirements, data, tools, responsibilities, validation criteria, expected output) |
| CORE-06 | **Execution Engine**: run authorized plan steps via tools/agents; pause, resume, cancel, retry |
| CORE-07 | **Verification Engine**: output validation, test execution, result comparison, error detection, consistency checks, completion assessment |
| CORE-08 | **Model Manager** facade over the Model Router |
| CORE-09 | The 12-step workflow (P1 §1.3) is the canonical pipeline; simple queries may short-circuit it (fast path) |
| CORE-10 | Structured final presentation (objectives, sources, method, assumptions, results, limitations, conclusions, next steps — P1 §29) |

#### FR-ROUTE — AI Model Router (P1 §5)
| ID | Requirement |
|---|---|
| ROUTE-01 | Model registration with capability profile (reasoning, code, vision, speech, embeddings, context size, local/cloud, privacy class) |
| ROUTE-02 | Selection by task complexity, accuracy need, resources, latency, privacy, cost |
| ROUTE-03 | Cost estimation before call; actual cost accounting after |
| ROUTE-04 | Latency + error-rate monitoring per provider/model |
| ROUTE-05 | Fallback chains (provider outage, refusal, rate-limit, offline) |
| ROUTE-06 | Usage tracking + hard daily/monthly budget caps |
| ROUTE-07 | Local (Ollama/llama.cpp) and cloud models behind one interface |
| ROUTE-08 | User override ("use model X") and "Auto Routing (Recommended)" toggle (HUD) |

#### FR-MEM — Memory & Knowledge (P1 §6, P2 §2, §7)
| ID | Requirement |
|---|---|
| MEM-01 | Short-term (session) memory |
| MEM-02 | Long-term memory across sessions |
| MEM-03 | Project memory (objectives, architecture, decisions, files, issues, completed, pending) |
| MEM-04 | Semantic memory (concepts + relations) |
| MEM-05 | Episodic memory (events, interactions, experiences) |
| MEM-06 | Extraction, classification, linking, semantic indexing, retrieval, dedup, update-outdated, conflict resolution |
| MEM-07 | User inspection, editing, and deletion (incl. "forget everything about X") |
| MEM-08 | Distinguish permanent knowledge / temporary context / project-specific info |
| MEM-09 | **Knowledge Graph** spanning all scientific domains of P2 §2 with cross-domain links |
| MEM-10 | Scientific knowledge base: discoveries, findings, hypotheses, models, simulation results, designs, observations, limitations, open questions (P2 §7) |
| MEM-11 | **Traceability chain**: principle → model → design → simulation → validation → implementation (P2 §8) |

#### FR-AGENT — Multi-Agent System (P1 §7, HUD)
| ID | Requirement |
|---|---|
| AGENT-01 | Agents: Research, Scientific, Mathematics, Engineering, Programming, Data Analysis, Planning, Verification, Coordinator |
| AGENT-02 | *HUD-derived*: Computer-control, Browser, File, Vision, Communication, Automation agents |
| AGENT-03 | Shared coordination architecture, explicit communication protocol |
| AGENT-04 | Per-agent permission scopes, tool allow-lists, model policy, budgets |
| AGENT-05 | Agent activity visible in HUD (status, current step, cost, logs) |
| AGENT-06 | Workflows, automation, schedules (HUD "Agent Ecosystem" sidebar) |

#### FR-TOOL — Tools Ecosystem (P1 §8)
| ID | Requirement |
|---|---|
| TOOL-01 | Web: `web_search`, `web_read`, `web_summarize`, `web_research`, `web_youtube`, `web_github` |
| TOOL-02 | Files: create, read, edit, search, directory mgmt, document processing, project analysis — within permitted roots |
| TOOL-03 | System: open apps, launch browser, shell commands, system functions, authorized file management |
| TOOL-04 | Vision: image analysis, screenshot understanding, OCR, UI analysis, screen interpretation |
| TOOL-05 | Tool Registry: name, description, input/output schema, permissions, execution status, error handling, availability |
| TOOL-06 | Interoperability with external tool ecosystems (proposal: **MCP** client + server) |

#### FR-RES — Research Engine (P1 §9, P2 §7)
| ID | Requirement |
|---|---|
| RES-01…12 | Question understanding, scope, source discovery, academic retrieval, document analysis, extraction, evidence comparison, contradiction identification, gap identification, hypothesis formulation, report generation, citation management |
| RES-13 | Every claim carries an epistemic status (§0.3) and source trace |
| RES-14 | Long-term research projects, parallel investigation, hypothesis refinement, experimental planning (P2 §7) |

#### FR-SCI — Scientific Computing (P1 §10)
| ID | Requirement |
|---|---|
| SCI-01 | Algebra, calculus, statistics, numerical analysis, equation solving, modeling, data processing |
| SCI-02 | **Numbers come from computational engines, not from LLM text** |
| SCI-03 | Library selection per problem; validation of important results (independent method / analytic check / units check) |
| SCI-04 | Dimensional analysis / unit safety |

#### FR-SIM — Simulation Engine & Earth Digital Twin (P1 §11, P2 §4)
| ID | Requirement |
|---|---|
| SIM-01 | Domains: physical, mathematical, engineering, numerical |
| SIM-02 | Parameter analysis, scenario modeling, sensitivity analysis, optimization, failure analysis, performance evaluation |
| SIM-03 | Visual result representation |
| SIM-04 | Twin layers: physical (P2 §4.1), chemical (§4.2), mechanical (§4.3), electrical/electronic (§4.4), computing & communication (§4.5), industrial/manufacturing (§4.6), human biological (§4.7), planetary/environmental (§4.8) |
| SIM-05 | **Cross-domain coupling** (P2 §4.9 — thermal → mechanical → energy → cooling → environment) |
| SIM-06 | Virtual experimentation at scale, bounded by available compute (P2 §4.10) |
| SIM-07 | Every simulation records model assumptions, validity range, and validation status |

#### FR-ENG — Engineering Intelligence (P1 §12, P2 §3, §5, §6, §8)
| ID | Requirement |
|---|---|
| ENG-01 | Problem analysis, requirements, constraints, system modeling, calculations, design comparison, documentation, simulation integration |
| ENG-02 | Invention pipeline (P2 §3, 14 steps) and concept-realization pipeline (P2 §6, 10 steps) |
| ENG-03 | Invention domains: materials, energy, mechanical, electronics & computing, medical, AI (P2 §5) |
| ENG-04 | Outputs: schematics, equations, CAD, 3D, circuits, simulation models, software, component specs, BOM, manufacturing docs, test procedures, experimental protocols, reports (P2 §8) |
| ENG-05 | Mandatory human review; never presented as certified |

> **As built (Day 15, Engineering Intelligence v0, [engineering.md](../engineering.md)).**
>
> **ENG-01 is partially implemented:**
> - problem specification (`engineering.problem.v0`);
> - EN/AR requirement extraction, constraints and missing information;
> - candidates and calculations (`science.evaluate_model`);
> - ODE simulation integration (`science.simulate_ode`);
> - justified design comparison, verification and traceable reports.
>
> This covers four textbook templates plus user-declared algebraic/ODE models.
>
> **ENG-05 is honoured.** Every analysis carries "Engineering feasibility not established", and
> feasibility or safety claims are always unsupported.
>
> **Not started:** ENG-03 and ENG-04 (invention domains, CAD, circuits, BOM, manufacturing
> documents). ENG-02 started on Day 19 (see below).
>
> **As built (Day 19, Concept-to-Reality Engine V0, [concept-to-reality.md](../concept-to-reality.md)).**
>
> **ENG-02 is partially implemented** as a first orchestration layer, not an invention pipeline:
> - idea intake (EN/AR) into a versioned `concept.spec.v0`, keeping stated and inferred
>   elements apart and listing unknowns;
> - parameter graph and consistency checks;
> - principle conflicts with their basis, the causing assumption and reframes;
> - five-way scientific classification and existing-technology mapping;
> - competing architectures;
> - evaluations whose calculations, simulations, engineering analyses and discovery projects
>   are nested Guardian-checked tool calls, with separate feasibility levels;
> - staged prototype roadmaps (documents only), a 12-state lifecycle and 18-section reports.
>
> ENG-05 is honoured: demonstration is user-only and needs scoped measurement evidence.
>
> **Day 19.1** adds optional, validated model assistance through the Model Router (mock-tested
> only), structured architectures, research tasks run by the Research engine (user-started,
> Guardian-approved retrievals, citations kept), dimensional consistency checks, evidence
> tiers, and tool-service limits on nested calls (depth 3, 40 children, no recursion).
>
> **Day 20 (Parametric Design Engine V0, [design-engine.md](../design-engine.md))** converts a
> concept architecture into a quantitative, versioned parametric design:
> - parameters with origin, source and uncertainty;
> - equations with dimensional checks and constraints traced to requirements;
> - bounded configurations, evaluated through Guardian-checked `science.evaluate_model` and
>   `science.simulate_ode` calls;
> - local sensitivity, Pareto comparison and bounded refinement;
> - a verification record whose levels (structural, mathematical, numerical, engineering
>   constraints in the model, experimental) are never merged.
>
> Manufacturing readiness is never assessed. `vector.design` is a pure library between
> `vector.tools` and `vector.concepts`; `vector.tools.design` stores projects and versions
> (migration 0016) and makes every computation a nested tool call.
>
> **Day 21 (Geometry & CAD Intelligence V0, [geometry-engine.md](../geometry-engine.md))**
> turns a design into a versioned geometric model:
> - idealised primitives in right-handed, Z-up frames, one part per design component;
> - dimensions bound to design parameters with their provenance, or unknown;
> - assembly trees, mates, clearance and containment rules;
> - interference results that state their method (bounding boxes, exact separating axes or
>   certified GJK bounds);
> - a deterministic glTF visualisation export;
> - stale detection against the design, with explicit synchronisation only.
>
> There is no CAD kernel and no STEP export. `vector.geometry` is a pure library between
> `vector.tools` and `vector.design` (an import contract also forbids numpy, scipy and CAD
> packages); `vector.tools.geometry` stores models and versions (migration 0017).
>
> **As-built layering:** `vector.concepts` is a pure library between `vector.tools` and
> `vector.discovery`; an import contract forbids it from reaching Guardian, storage, tools,
> other engines, the network or processes. `vector.tools.concepts` stores projects and makes
> every computation a nested tool call.
>
> **As-built layering:** `vector.engineering` is a pure library below `vector.tools` (an
> import contract forbids it from reaching Guardian, storage, the worker or the API).
> `vector.tools.engineering` exposes it as Guardian-gated tools. Its calculations and
> simulations are nested tool calls rather than direct engine calls.

#### FR-PROG — Programming Intelligence (P1 §13)
| ID | Requirement |
|---|---|
| PROG-01…08 | Project understanding, dev planning, code generation, debugging, testing, code review (incl. security), documentation, Git/GitHub |
| PROG-09 | Persistent project context across sessions |

> **As built (Day 16, Programming Intelligence v0, [programming.md](../programming.md)).**
>
> **Partially implemented:**
> - PROG-01 project understanding: static project model (structure, modules, internal and
>   external dependencies, components, cycles, entry points, routes, tests, docs, config,
>   static flows) with a parse level per file;
> - PROG-02 development planning: change plans (never executed);
> - PROG-04 debugging: traceback/compiler/linter diagnosis, hypotheses `confirmed_static` or
>   `suspected`, never reproduced; patch proposals bound to content hashes, stale detection,
>   user-only application;
> - PROG-05 testing: test discovery and planning only (tests are not run);
> - PROG-06 code review: rule-based findings, secret detection, refactoring recommendations;
> - PROG-09: project-scoped memory references (findings as candidates).
>
> **Not started:** PROG-03 code generation, PROG-07 documentation generation, PROG-08 Git
> integration; executing tests, type checkers or linters (needs an isolated, explicitly
> authorized worker).
>
> **As-built layering:** `vector.programming` is a pure library between `vector.tools` and
> `vector.engineering`; an import contract forbids it from reading files, starting processes
> or reaching Guardian, storage, the network or the API. `vector.tools.programming` reads the
> workspace and exposes it as Guardian-gated tools.

#### FR-DISC — Discovery Engine (P1 §14, P2 §7)
| ID | Requirement |
|---|---|
| DISC-01 | Cross-domain connections, pattern identification, relationship discovery, question generation, hypothesis exploration, dataset pattern analysis |
| DISC-02 | Strict separation "possible pattern" vs "validated discovery" (E-levels) |

> **As built (Day 18, Scientific Reasoning V1, [discovery.md](../discovery.md#scientific-reasoning-day-18)).**
> Partially implemented on top of the Day 17 engine: pattern-based EN/AR semantic frames;
> causal reasoning that never reads causation from correlation (status per variable pair,
> explicit assumptions CA1–CA6, confounders, a Guardian-checked partial-correlation check);
> hypothesis competition with discriminating tests; refinement with version history
> (`superseded`); a rule-based critic and a Scientific Critic agent; optional model-proposed
> hypotheses through the Model Router, validated by rules, labelled `origin: model` and never
> promoted automatically. DISC-02 is strengthened: model output is a fourth class of
> unverified material, kept apart from user, research and computed evidence.
>
> **As built (Day 17, Discovery & Innovation Engine v0, [discovery.md](../discovery.md)).**
>
> **Partially implemented:**
> - DISC-01: relationship discovery over the variables of a structured specification (relations
>   stated by items, covered or not by a model or dataset), question generation as rule-based
>   gaps (seven kinds), competing-hypothesis exploration, dataset analysis through
>   Guardian-checked `science.statistics`, model comparison through `science.evaluate_model`,
>   `math.equivalent` and `science.simulate_ode`; no cross-domain or model-based pattern
>   finding.
> - DISC-02: implemented as explicit epistemic kinds on every knowledge item (established,
>   source_supported, derived, assumption, hypothesis, unknown), hypotheses that are never
>   findings, and an evidence-gated lifecycle in which `confirmed_in_scope` is user-only, needs
>   non-computational evidence and records its scope and limitations.
>
> **Not started:** automated literature review, model-based hypothesis generation, cross-project
> knowledge graph, experiment design beyond computation.
>
> **As-built layering:** `vector.discovery` is a pure library between `vector.tools` and
> `vector.programming`; an import contract forbids it from running code or reaching Guardian,
> storage, tools, research or the web layer. `vector.tools.discovery` stores projects and makes
> each computation a nested Guardian-checked tool call.

#### FR-GUARD — Guardian (P1 §15)
| ID | Requirement |
|---|---|
| GUARD-01 | Permission management, tool authorization, sensitive-operation approval |
| GUARD-02 | Execution + resource monitoring, file access restrictions |
| GUARD-03 | Security event logging, unauthorized operation prevention |
| GUARD-04 | Principle: *capability ≠ permission*; user keeps control of sensitive and system-level actions |

#### FR-EVO — Evolution Engine (P1 §16, P2 §7)
| ID | Requirement |
|---|---|
| EVO-01 | Capability evaluation, performance analysis, weakness identification, improvement recommendations |
| EVO-02 | Module expansion, tool integration, model updates, workflow optimization |
| EVO-03 | All changes go through test → review → version control → rollback |
| EVO-04 | **Cannot** modify security controls or grant itself privileges |

#### FR-RT — Local / Cloud / Hybrid Runtime (P1 §17, §22, §23)
| ID | Requirement |
|---|---|
| RT-01 | Local runtime: app, DB, memory, local models, offline tasks, local files |
| RT-02 | Cloud runtime: cloud models, central storage, remote processing, heavy compute, sync |
| RT-03 | Hybrid placement by hardware, complexity, network, cost, privacy, performance |
| RT-04 | Hardware detection + adaptive degradation |
| RT-05 | Portable operation from external storage where supported (P1 §22) |
| RT-06 | Local-first sync: conflict detection/resolution, offline, recovery, consistency, multi-device (P1 §3.7) |

#### FR-VOICE — Voice & Communication (P1 §18)
| ID | Requirement |
|---|---|
| VOICE-01 | STT, TTS, voice commands, wake word, voice conversations |
| VOICE-02 | Arabic + English |
| VOICE-03 | Configurable communication style; voice is an independent layer over the Core |

#### FR-INT — Advanced Integrations (P1 §19)
| ID | Requirement |
|---|---|
| INT-01 | GitHub, AI providers, web research services, dev environments, file storage, productivity tools, external APIs |
| INT-02 | Each integration = adapter with controlled permissions |

#### FR-HUD — Visual Interface (P1 §20, §21, HUD images)
| ID | Requirement |
|---|---|
| HUD-01 | Black background, cyan/blue accents, scientific aesthetic, smooth animation, clear hierarchy |
| HUD-02 | **Energy Core** (`EnergyOrbRenderer`) reflecting states: Startup, Idle, Listening, Thinking, Processing, Executing, Responding/Speaking, Alert, Error |
| HUD-03 | Customization: `coreShape`, `colorAccent`, `ThemeManager`, core style, theme switching |
| HUD-04 | Dashboard: system status, active model, agent activity, running tasks, execution logs, memory activity, network, resources, notifications |
| HUD-05 | Panels from reference: System, Activity, Modules, Intelligence, Tasks, Knowledge Graph, Multi-Model, Agent Ecosystem, Memory Architecture, Task Planner, Multimodal Perception, Computer & Device Control, Research & Knowledge Graph, Settings, Cross-Platform, Proactive Intelligence, System & Performance |
| HUD-06 | *HUD-derived*: **3D Interactive Explanation** (3D model, simulation, animation, explanation; Biology/Physics/Chemistry/Engineering/Astronomy/Mathematics) |
| HUD-07 | Command bar ("Ask V.E.C.T.O.R.…") with mic |
| HUD-08 | Arabic/English UI switching incl. **RTL layout** |
| HUD-09 | Usability over decoration; must remain usable on the low-end target |
| HUD-10 | *HUD-derived*: Proactive intelligence (project updates, reminders, suggestions) with Review / Add to Calendar / Apply actions — all suggestions are opt-in |

#### FR-ID — Identity & Personality (P1 Phase 02, §21)
| ID | Requirement |
|---|---|
| ID-01 | Configurable personality, communication style, tone |
| ID-02 | Personality layer separate from reasoning/execution |
| ID-03 | Multilingual input understanding |

#### FR-XP — Cross-Platform (P1 Phase 19, HUD)
| ID | Requirement |
|---|---|
| XP-01 | Windows, macOS, Linux, Android, Web, ChromeOS |

### 1.2 Non-functional requirements

| ID | Category | Requirement | Target (initial, on reference Chromebook) |
|---|---|---|---|
| NFR-01 | Memory | Idle footprint of backend (API + worker) inside Crostini | ≤ 350 MB RSS |
| NFR-02 | Memory | Peak with local embedding model loaded | ≤ 700 MB RSS |
| NFR-03 | Startup | Backend cold start | ≤ 5 s |
| NFR-04 | Latency | First streamed token (cloud model) | ≤ 2 s after network RTT |
| NFR-05 | HUD | Frame rate (Balanced tier) | ≥ 30 FPS; orb auto-degrades below 24 |
| NFR-06 | HUD | Frontend bundle initial load | ≤ 400 KB gz before lazy panels |
| NFR-07 | Offline | Core UI, memory browse, local search, local model chat work offline | Required |
| NFR-08 | Security | No secret in plaintext on disk; all tool calls audited | Required |
| NFR-09 | Cost | Hard monthly budget cap enforced by router | Default $30 |
| NFR-10 | Portability | No absolute paths; data dir relocatable | Required |
| NFR-11 | Extensibility | New tool / agent / provider / sim engine added without core changes (plugin entry-points) | Required |
| NFR-12 | Observability | Structured logs, traces per task, cost per task | Required |
| NFR-13 | I18n | Arabic + English, RTL | Required |
| NFR-14 | Honesty | UI never shows a capability above its registry maturity | Required |

### 1.3 Explicit assumptions

- Single primary user (personal platform); multi-user is not in scope, multi-*device* is.
- Development is done by you with AI assistance (Claude Code, including cloud sessions like this one) — the local machine does not need to run everything simultaneously.
- Internet is usually available; offline is a degraded mode, not the primary mode.
- Budget ≈ $30/month for AI + hosting, adjustable.

---

## 2. Full System Architecture

### 2.1 Architectural style

**Approved direction retained: Modular Monolith + Separate Workers** (Spec §3). Refined as:

- **Hexagonal (ports & adapters)** inside the monolith: every external dependency (LLM provider, DB, vector store, queue, web search, simulation backend, TTS/STT) sits behind a *port* interface with swappable *adapters*. This is what makes local ↔ cloud ↔ hybrid a configuration change rather than a rewrite.
- **Event-driven core**: modules communicate through an in-process **Event Bus** (typed events) + direct calls only *downward* in the dependency map (§3). Events are also streamed to the HUD over WebSocket, so the HUD is a pure projection of system state.
- **Compute Plane separation**: heavy work (research jobs, simulations, document processing, embeddings in bulk) runs in **workers** that can live locally *or* on a remote host — the same job contract either way.

### 2.2 Logical architecture

```
┌──────────────────────────────────────────────────────────────────────────────┐
│                           EXPERIENCE LAYER                                   │
│  HUD (React/TS/WebGL)   Voice Layer   CLI   PWA/Desktop/Mobile shells        │
│                 │  WebSocket (events, streams)  │ REST/JSON (commands)       │
├─────────────────┴───────────────────────────────┴────────────────────────────┤
│                           GATEWAY (FastAPI)                                  │
│  Auth (local token / device keys) · Session mgmt · Rate limit · i18n         │
├──────────────────────────────────────────────────────────────────────────────┤
│                     ORCHESTRATION — CORE INTELLIGENCE ENGINE                 │
│  Input Understanding → Context Manager → Reasoning → Planning → Execution    │
│                              → Verification → Presentation                   │
│  Personality layer (style/tone/language) wraps *presentation only*           │
├───────────────────────┬──────────────────────────────────────────────────────┤
│   AGENT RUNTIME       │   DOMAIN ENGINES (expose capabilities as tools)      │
│  Coordinator          │  Research · Scientific Computing · Simulation/Twin   │
│  Specialist agents    │  Engineering · Programming · Discovery · Perception  │
│  Task board/blackboard│                                                      │
├───────────────────────┴──────────────────────────────────────────────────────┤
│              GUARDIAN (policy enforcement point on EVERY tool call)          │
├──────────────────────────────────────────────────────────────────────────────┤
│  TOOL REGISTRY & EXECUTORS │ MODEL ROUTER & PROVIDERS │ MEMORY & KNOWLEDGE   │
│  web · files · system ·    │ registry · policy ·      │ STM · LTM · project ·│
│  vision · MCP · integr.    │ cost · fallback · usage  │ episodic · semantic ·│
│                            │ adapters (cloud/local)   │ KG · vector · FTS    │
├──────────────────────────────────────────────────────────────────────────────┤
│                    PLATFORM KERNEL                                           │
│ Config · Event bus · Job queue port · Storage ports · Sync engine ·          │
│ Hardware profiler · Secrets vault · Telemetry · Plugin loader · Capability   │
│ registry                                                                     │
└──────────────────────────────────────────────────────────────────────────────┘
          ▲ jobs                                             ▲ sync
┌─────────┴───────────────┐                       ┌──────────┴───────────────┐
│ WORKERS (local/remote)  │                       │ CLOUD PLANE (optional)   │
│ research · docs · embed │                       │ Postgres+pgvector · obj. │
│ sim runners · sandboxes │                       │ storage · remote workers │
└─────────────────────────┘                       │ GPU on demand            │
                                                  └──────────────────────────┘
EVOLUTION ENGINE — outside the runtime trust boundary: reads metrics/evals,
writes proposals as Git branches/PRs only. Merge = human.
```

### 2.3 Deployment topologies (same code, different config profiles)

| Profile | Where things run | Use |
|---|---|---|
| **`edge-lite`** (Chromebook default) | API + 1 worker in Crostini; SQLite; local job queue; HUD served by API, rendered in **ChromeOS host Chrome** (GPU-accelerated, RAM outside the Linux VM); cloud LLMs | Daily use + development |
| **`edge-offline`** | Same + Ollama small model + local embeddings; no cloud calls | No network / privacy mode |
| **`hybrid`** | Edge + remote worker host (free-tier/cheap VM) for research jobs, simulations, Postgres | Heavier research & sims |
| **`cloud-full`** | API, workers, Postgres/pgvector, Redis+Celery, object storage in cloud; any device is a thin client | Multi-device, long autonomous runs |
| **`portable`** | Self-contained bundle on USB (per-OS runtime + data snapshot) | Carry V.E.C.T.O.R. between machines |

### 2.4 Core request lifecycle (canonical 12-step pipeline)

```
User (text/voice) ─► Gateway ─► InputUnderstanding ──► Objective{intent, outcome,
                                   │                      constraints, missing[]}
                                   ├─ missing info? ─► clarify ─► user
                                   ▼
                         ContextManager (budgeted retrieval: STM, LTM, project, KG, docs)
                                   ▼
                         Router.classify(complexity, privacy, budget)
                          ├─ FAST PATH (simple Q&A) ─► single model call ─► Verify-lite ─► respond
                          ▼
                         Planner ─► Plan DAG (steps, owners, tools, acceptance criteria)
                                   ▼
                         Guardian.preflight(plan)  ── needs approval? ─► HUD approval queue
                                   ▼
                         Executor ─► agents/tools/engines (each call through Guardian)
                                   ▼
                         Verifier (tests, recompute, cross-model check, consistency)
                                   ├─ fail ─► replan (bounded retries) / report honestly
                                   ▼
                         MemoryWriter (extract → classify → dedup → link → store)
                                   ▼
                         Presenter (+Personality, language) ─► HUD stream
```

The Energy Core state is driven directly by this lifecycle (Listening → Thinking → Executing → Speaking/Responding → Idle; Alert/Error on Guardian or failure events).

### 2.5 Key internal contracts (designed now, implemented incrementally)

| Contract | Purpose |
|---|---|
| `Objective` | Structured result of input understanding |
| `Plan` / `PlanStep` | DAG, with `acceptance_criteria`, `owner` (agent), `tools`, `risk_level` |
| `ToolSpec` / `ToolCall` / `ToolResult` | JSON-Schema I/O, permissions, `untrusted` flag on results |
| `ModelSpec` / `RouteDecision` / `Usage` | Routing + cost accounting |
| `MemoryRecord` / `KGNode` / `KGEdge` | Typed memory + graph, with `epistemic_status`, `provenance`, `scope` |
| `Job` | Worker job contract (idempotent, resumable, progress events) |
| `SimulationSpec` / `SimulationRun` | Model, parameters, solver, assumptions, validity range, outputs |
| `Event` | Typed bus event, also the HUD wire format |
| `PolicyDecision` | Guardian allow/deny/ask with reason |

---

## 3. Module Dependency Map

### 3.1 Layers (dependencies point **down only**)

```
L6  Experience        hud · voice · cli · integrations-inbound
                         │
L5  Gateway           api (FastAPI routers, ws)
                         │
L4  Orchestration     core (understanding, context, reasoning, planning,
                         │     execution, verification, presentation, personality)
                         │      agents (runtime, coordinator, specialists)
                         │
L3  Domain Engines    research · scicomp · simulation · twin · engineering ·
                         │     programming · discovery · perception
                         │
L2  Capabilities      tools (registry, executors) · router (+providers) ·
                         │     memory (+kg, vector, fts) · guardian (PEP)
                         │
L1  Kernel            config · events · storage · queue · sync · secrets ·
                            hardware · telemetry · plugins · capability-registry

OUT-OF-BAND           evolution (reads telemetry/evals; writes Git branches only)
```

### 3.2 Dependency table

| Module | Depends on | Must NOT depend on |
|---|---|---|
| kernel | stdlib + infra libs | anything above |
| guardian | kernel | tools, agents, core (it intercepts them; they call it) |
| memory | kernel, router (embeddings) | core, agents |
| router | kernel, guardian (budget/privacy policy) | memory, core |
| tools | kernel, guardian | core, agents |
| research / scicomp / simulation / engineering / programming / discovery / perception | kernel, tools, router, memory | agents, core (they are *used by* agents) |
| twin | simulation, scicomp, memory | agents |
| agents | core contracts, domain engines (as tools), router, memory | api, hud |
| core | agents, router, memory, tools, guardian | api, hud |
| api | core, kernel | domain internals |
| hud | api (wire contract only) | backend code |
| voice | api (client) or core (in-proc adapter) | agents |
| evolution | telemetry, eval results, Git | guardian config, secrets, runtime write access |

### 3.3 Build-order implication

`kernel → guardian → router → memory → tools → core → api → hud → agents → research → scicomp → simulation → engineering/programming → discovery → twin → voice → integrations → evolution → cross-platform`.

Note this differs from the spec's phase numbering in one place: **Guardian (spec Phase 14) moves to the foundation** as a minimal policy enforcement point. Any tool execution before Guardian exists would violate design principle "Security First". Full Guardian features still mature in Phase 14.

### 3.4 Enforcement

Import boundaries checked in CI with **import-linter** (Python) and **dependency-cruiser** (TS). A forbidden import fails the build.

---

## 4. Technology Stack Recommendations

### 4.1 Backend

| Concern | Recommendation | Why / note |
|---|---|---|
| Language | **Python 3.12** | Spec choice; best scientific ecosystem. 3.12 has the widest wheel coverage today for SciPy/ONNX stack. |
| Env/packaging | **uv** (venvs, lockfile, Python installs) | Fast, low-RAM, solves the "missing deps / Python compat" history (Spec §26) |
| Web framework | **FastAPI** + Uvicorn (single worker locally) | Spec choice |
| Data models | **Pydantic v2** | Contracts, JSON Schema for tools |
| ORM/migrations | **SQLAlchemy 2.0 + Alembic** | Same models on SQLite and Postgres |
| Async HTTP | **httpx** | Provider adapters, web tools |
| Job queue | Port `JobQueue`; local adapter **Huey (SQLite backend)** or custom SQLite queue; cloud adapter **Celery + Redis** (spec) | See ADR-03 |
| Scheduling | APScheduler (in worker) | Schedules, proactive checks |
| Logging/tracing | **structlog** + OpenTelemetry API (export optional) | Cost/trace per task |
| Plugins | Python entry-points | Tools/agents/providers/sim engines as plugins |
| Lint/type | ruff, mypy (strict on kernel/guardian) | |
| Tests | pytest, hypothesis, respx, pytest-benchmark | §15 |

### 4.2 AI / ML

| Concern | Recommendation |
|---|---|
| Cloud LLMs | Official SDKs behind a `ProviderAdapter` port: **Anthropic**, OpenAI, Google Gemini; **OpenRouter** as a breadth adapter; Groq or similar as a low-cost fast adapter |
| Local LLMs | **Ollama** (or llama.cpp server) with GGUF Q4 models ≤ 1.5–3 B params |
| Embeddings (local) | **fastembed / ONNX Runtime** with a small multilingual model (e.g. multilingual-e5-small class, ~120 MB) — Arabic support required |
| Reranking | Small ONNX cross-encoder, optional |
| Tool interop | **MCP** (client to consume external tool servers; server to expose V.E.C.T.O.R. tools to other agents) |
| Structured output | Provider-native structured outputs/strict tool schemas; Pydantic validation on every tool input |

### 4.3 Data

| Concern | Local | Cloud |
|---|---|---|
| Relational | **SQLite (WAL)** | **PostgreSQL 16+** |
| Vectors | **sqlite-vec** | **pgvector**; **Qdrant** optional at scale (Spec §3.6) |
| Full text | SQLite **FTS5** | Postgres FTS |
| Graph | Relational node/edge tables + recursive CTEs | Same; Apache AGE / Neo4j only if graph algorithms demand it |
| Blobs | Content-addressed files on disk | S3-compatible object storage (e.g. Cloudflare R2 / Backblaze B2) |
| Cache/queue | none needed | Redis (Celery broker, cache) |

### 4.4 Scientific & simulation stack (installed on demand, per capability pack)

| Area | Libraries / engines | Runs on Chromebook? |
|---|---|---|
| Symbolic math | SymPy, mpmath | Yes |
| Numeric | NumPy, SciPy | Yes |
| Statistics / data | pandas (or Polars), statsmodels, scikit-learn | Yes (moderate data sizes) |
| Units | **Pint** | Yes |
| Optimization | SciPy.optimize, CVXPY, Optuna | Small problems |
| ODE/PDE (light) | SciPy integrate, py-pde | Small grids |
| FEM | FEniCSx / scikit-fem (light) | scikit-fem yes; FEniCSx → cloud |
| CFD | OpenFOAM | **Cloud only** |
| Rigid-body / robotics | **MuJoCo**, PyBullet | Small scenes yes |
| Chemistry | **RDKit**, **Cantera** (kinetics/thermo), ASE | Yes (small) |
| Quantum chemistry | PySCF, xTB | Tiny molecules locally; cloud otherwise |
| Materials | pymatgen + Materials Project API | Yes (API) |
| Circuits | **ngspice** via PySpice; KiCad (schematics, cloud/desktop) | ngspice yes |
| Control / signals | python-control, SciPy.signal | Yes |
| Biomechanics | OpenSim (cloud), simple musculoskeletal models locally | Limited |
| Discrete-event / manufacturing | **SimPy** | Yes |
| Networks / computing | SimPy, NetworkX; ns-3 (cloud) | Partially |
| Climate / Earth | Open-Meteo, Copernicus ERA5 (CDS API), NASA Earthdata, USGS DEM; xarray; cloud compute for anything gridded | Data access yes; compute cloud |
| **Cross-domain co-simulation** | **Modelica (OpenModelica) + FMI/FMU** via FMPy | FMPy yes; compilation cloud |
| CAD | **CadQuery / build123d** (OpenCascade), FreeCAD headless | Heavy (~0.5 GB); USB-installed pack or cloud |
| Verification (formal) | Z3; Lean 4 (long-term) | Z3 yes |
| Notebook-style compute | Jupyter kernel protocol (sandboxed) | Yes |

### 4.5 Frontend / HUD

| Concern | Recommendation |
|---|---|
| Framework | **React 18+ + TypeScript + Vite** (spec) |
| 3D | **three.js via react-three-fiber + drei**; custom GLSL shaders for the Energy Core |
| Post-processing | `postprocessing` (bloom) — disabled on Low tier |
| 2D charts | uPlot (tiny, fast) for telemetry; D3 modules for custom |
| Knowledge graph viz | **Sigma.js / graphology** (WebGL, handles thousands of nodes) |
| Globe / Earth twin viz | **CesiumJS** (long-term), deck.gl / globe.gl as lighter options |
| State | **Zustand** (UI) + **TanStack Query** (server state) |
| Styling | CSS variables design tokens + CSS Modules (or Tailwind) — tokens drive ThemeManager |
| Animation | Framer Motion (panels), shader uniforms (core) |
| i18n | i18next + logical CSS properties for RTL |
| Package manager | **pnpm** (spec history) |
| Shells | PWA first; **Tauri** desktop later (small footprint); Capacitor for Android |

### 4.6 Voice

| Concern | Local option | Cloud option |
|---|---|---|
| Capture | Browser `getUserMedia` in the HUD (avoids Crostini audio plumbing) | — |
| VAD | Silero VAD (ONNX) / WebRTC VAD | — |
| Wake word | **openWakeWord** (custom "Vector") | — |
| STT | **whisper.cpp** tiny/base (EN good, AR acceptable) | Cloud STT APIs (higher Arabic accuracy) |
| TTS | **Piper** (has Arabic + English voices) | Cloud neural TTS |
| Browser fallback | Web Speech API (Chrome) — zero-install prototype | — |

### 4.7 DevOps

GitHub (private repo, exists) · **GitHub Actions** CI (lint, type, test, build, import-boundaries, security scan) · pre-commit · Dependabot · `gitleaks` · Conventional Commits · ADRs in `docs/adr/` · Docker images for the cloud profile only (Docker on the Chromebook is optional — too heavy as a default).

### 4.8 Proposed repository layout (structure only — no code)

```
vector/
├─ backend/                 # Python package "vector"
│  ├─ vector/kernel/        # config, events, storage, queue, sync, secrets, hw, plugins
│  ├─ vector/guardian/
│  ├─ vector/router/        # + providers/
│  ├─ vector/memory/        # + kg/, vector/, fts/
│  ├─ vector/tools/
│  ├─ vector/core/          # understanding, context, reasoning, planning, exec, verify
│  ├─ vector/agents/
│  ├─ vector/engines/       # research, scicomp, simulation, twin, engineering, programming, discovery, perception
│  ├─ vector/voice/
│  ├─ vector/api/
│  └─ tests/
├─ frontend/                # React/TS HUD
├─ workers/                 # worker entrypoints & sandbox images
├─ packs/                   # optional capability packs (sim engines, CAD, models manifests)
├─ evals/                   # golden tasks, rubrics, eval runner configs
├─ config/                  # profiles: edge-lite, edge-offline, hybrid, cloud-full, portable; model registry
├─ docs/                    # architecture, ADRs, capability registry, runbooks
├─ scripts/                 # setup/doctor/launch (successors of tinkle_setup/doctor/launch)
└─ capabilities.yaml        # maturity registry (M0–M5)
```

---

## 5. Hardware Compatibility Analysis

### 5.1 Reference machine budget

| Resource | Physical | Realistically available to Crostini | Implication |
|---|---|---|---|
| CPU | Intel Celeron (2–4 cores, low clocks, AVX2 often absent on older N-series) | All cores, shared with ChromeOS | Compile-heavy deps must come as wheels; local LLM tokens/s low |
| RAM | 4 GB | **≈ 2.0–2.7 GB** before memory pressure (ChromeOS + host Chrome take the rest) | Strict per-process budgets; profiles are mutually exclusive |
| Internal storage | 32 GB | Crostini disk realistically **10–15 GB** | Repo, venv, node_modules on internal; models/datasets on USB |
| GPU | Intel UHD (integrated) | Via ChromeOS Chrome (host) — WebGL2 works; no CUDA | HUD fine with tiers; no GPU ML |
| External | Kingston DataTraveler Exodia 128 GB (USB 3.2 Gen 1) | Shared into Crostini via `/mnt/chromeos/removable/…` (virtualized file share) | Good for sequential reads (models), **poor for SQLite random writes & file locking** |

> Before Day 1 I recommend we measure, not assume: `free -m`, `nproc`, `lscpu | grep -i avx`, `df -h`, and a 60-second RAM trace while Chrome is open. The plan adapts to the numbers.

### 5.2 Per-component feasibility on the Chromebook

| Component | Approx. RAM | Verdict |
|---|---|---|
| FastAPI API process | 80–150 MB | ✅ |
| Worker process (idle) | 80–150 MB | ✅ |
| SQLite + sqlite-vec + FTS5 | < 50 MB | ✅ |
| PostgreSQL local | 100–250 MB | ⚠️ Possible but unnecessary — keep in cloud |
| Redis + Celery local | 150–300 MB | ⚠️ Avoid locally (ADR-03) |
| ONNX small embedding model | 150–300 MB | ✅ load-on-demand, unload after idle |
| Ollama + 0.5–1.5 B Q4 model | 0.7–1.5 GB | ⚠️ Works, ~2–8 tokens/s; **cannot coexist** with dev server + browser automation |
| Ollama + 7 B model | 4.5 GB+ | ❌ Not feasible |
| Vite dev server | 250–450 MB | ⚠️ Dev only; production build is static files (~0 MB server cost) |
| HUD in host Chrome | 250–600 MB (host side) | ✅ with quality tiers |
| Playwright + Chromium in Crostini | 300–600 MB | ⚠️ On-demand only, or remote |
| whisper.cpp tiny/base | 150–400 MB | ⚠️ Real-time-ish for tiny; base slower than real-time |
| Piper TTS | ~100 MB | ✅ |
| SymPy/NumPy/SciPy compute | 100–500 MB per job | ✅ with job limits |
| MuJoCo / ngspice / Cantera / RDKit small runs | 100–500 MB | ✅ small |
| CadQuery/OCCT | 400–800 MB | ⚠️ USB pack, single job |
| OpenFOAM, FEniCSx at scale, climate grids, PySCF beyond toy | GBs + hours | ❌ local → **cloud/remote worker** |

### 5.3 Crostini-specific constraints (important)

1. **Desktop control (PyAutoGUI) cannot control ChromeOS.** Crostini apps run inside a VM; PyAutoGUI/screen capture only see Linux-container windows. Spec §8.3/§8.4 desktop control is fully feasible on Windows/macOS/Linux desktops later, but on the Chromebook it is limited to: Linux apps, the browser via Playwright, and **screenshots the user shares from the HUD** (browser `getDisplayMedia` works in host Chrome with user consent). → Design the Computer-Control agent against a `DesktopPort` with per-OS adapters.
2. **Microphone** must be enabled for Linux in ChromeOS settings if captured from Crostini. Capturing in the HUD (browser) avoids this entirely.
3. **Port forwarding**: services listening on `localhost` in Crostini are reachable from ChromeOS Chrome; the HUD will be opened there.
4. **USB share semantics**: Linux permissions/exec bits and locking are unreliable on shared removable drives; **don't run the live SQLite database or the venv from USB inside Crostini**.

### 5.4 Storage layout recommendation

| Location | Contents |
|---|---|
| Crostini internal (~12 GB) | OS packages, repo, Python venv (~1.5 GB with sci stack), node_modules (~400 MB), **live SQLite DB**, hot caches |
| USB 128 GB (exFAT for cross-OS portability) | GGUF/ONNX models, Whisper/Piper voices, capability packs (CAD, sim engines), datasets, paper PDFs, **nightly encrypted backups/snapshots**, portable bundle |

### 5.5 Adaptive runtime (RT-04)

A **Hardware Profiler** runs at startup → produces a `HardwareProfile` (RAM free, cores, AVX2, GPU tier, disk, network). The **Resource Governor** then:
- chooses the profile defaults (edge-lite vs edge-offline),
- sets HUD quality tier recommendation,
- caps concurrent jobs (default 1 heavy job locally),
- loads/unloads models on demand with idle timeout,
- **refuses** (with explanation + offer to run remotely) jobs whose estimated memory exceeds headroom.

### 5.6 Not sacrificing the vision

The architecture treats the Chromebook as **one edge node**, not the ceiling. Every heavy capability is designed against a port whose remote adapter can run on a cloud VM, an on-demand GPU, or a future stronger local machine with zero code changes. Recommended (optional) upgrade path, in order of value per dollar:
1. Free/cheap always-on remote worker VM (hybrid profile).
2. On-demand GPU rental by the hour for occasional heavy sims/local-model experiments.
3. A used/mini PC with 16–32 GB RAM as a home "compute node" — transforms local-model and simulation capability.

---

## 6. AI Provider Integration Strategy

### 6.1 Principles
Model-agnostic (Spec §28), cost-aware, privacy-aware, offline-capable, **no provider SDK leaks above the adapter layer**.

### 6.2 Provider adapter port

`ProviderAdapter` operations: `chat(stream)`, `tools`, `structured_output`, `embed`, `transcribe`, `speak`, `vision`, `count_tokens`, `list_models`, `health`. Each adapter declares capability flags and normalizes: streaming events, tool-call format, usage/cost, error classes (retryable vs not), refusals.

Initial adapters: **Anthropic**, **Ollama (local)**, **OpenAI-compatible** (covers OpenAI, OpenRouter, Groq, many local servers). Later: Google Gemini native, speech providers.

### 6.3 Model Registry (data, not code — `config/models.yaml`)

Each entry: `id, provider, family, context_window, max_output, modalities, strengths{reasoning, code, math, vision, multilingual_ar}, cost{in, out, cache_read}, latency_p50, privacy_class{local, cloud-no-train, cloud}, availability, status`. Router reads it; HUD "Multi-Model Intelligence" panel renders it.

**Reference entries (Anthropic, current published API rates — verify before go-live):**

| Model | ID | Input $/MTok | Output $/MTok | Role in V.E.C.T.O.R. |
|---|---|---|---|---|
| Claude Opus 5.5 | `claude-opus-5-5` | 4.00 | 20.00 | Deep reasoning, planning of hard tasks, verification of critical results |
| Claude Sonnet 5.5 | `claude-sonnet-5-5` | 2.00 | 10.00 | Default workhorse: agents, coding, research synthesis |
| Claude Haiku 5.5 | `claude-haiku-5-5` | 0.10 | 0.50 | Classification, intent extraction, memory extraction, summarization, routing |

Other providers (OpenAI, Google, open-weight via OpenRouter/Groq) are registered the same way; their prices must be entered from their official pricing pages at registration time — I am deliberately not quoting them from memory.

### 6.4 Routing policy (v1: deterministic rules + scores; v2: learned from eval data)

```
1. Hard filters: privacy class allowed? modality supported? context fits? budget remaining? online?
2. Task class (from Haiku-tier or local classifier): chat | extract | code | math | research |
   plan | verify | vision | long-context
3. Score = w_q·quality(task_class) − w_c·expected_cost − w_l·latency + w_p·privacy_bonus
4. Pick top; attach fallback chain (same tier other provider → lower tier → local)
5. Record RouteDecision + Usage; feed Evolution/eval metrics
```

Cost-control levers built in from day one: **prompt caching** (stable system prompts/tool lists first), **batch API** (50 % discount) for non-urgent research/extraction jobs, effort/reasoning-depth settings per route, context budgeting, result caching for identical tool calls, hard caps with graceful degradation to cheaper/local models.

### 6.5 Resilience
Retries with jitter for 429/5xx only; circuit breaker per provider; refusal handling routed to fallback model or surfaced to the user; streaming resumption on reconnect; per-task token/cost ceiling.

### 6.6 Subscriptions vs API (important for the budget)
A **Claude Pro/Max subscription does not cover API usage** by an application. It is useful for *developing* V.E.C.T.O.R. (Claude apps / Claude Code), but V.E.C.T.O.R.'s own calls are billed per token via an API key. Both appear in §16.

---

## 7. Database & Memory Architecture

### 7.1 Storage ports
`RelationalStore`, `VectorStore`, `TextIndex`, `GraphStore`, `BlobStore` — each with SQLite-family local adapters and Postgres-family cloud adapters.

### 7.2 Core schema (entities — illustrative, not final DDL)

| Domain | Entities |
|---|---|
| Identity | `user_profile`, `device`, `preference`, `persona` |
| Conversation | `session`, `message`, `attachment` |
| Work | `project`, `objective`, `plan`, `plan_step`, `task`, `job`, `artifact` |
| Agents/Tools | `agent_def`, `agent_run`, `tool_def`, `tool_call`, `approval_request` |
| Router | `model_def`, `route_decision`, `usage_record`, `budget` |
| Memory | `memory_item` (type: short/long/project/episodic/semantic; scope; epistemic_status; confidence; provenance; valid_from/valid_to; superseded_by), `memory_embedding` |
| Knowledge graph | `kg_node` (concept, entity, claim, paper, dataset, model, design, simulation, experiment, question), `kg_edge` (typed, weighted, provenance, epistemic_status) |
| Research | `source`, `document`, `chunk`, `citation`, `claim`, `evidence_link` (supports/contradicts), `report` |
| Science/Eng | `math_model`, `sim_spec`, `sim_run`, `design`, `requirement`, `bom_item`, `trace_link` (principle→model→design→sim→validation→impl) |
| Security | `permission_grant`, `policy`, `audit_event` (hash-chained), `secret_ref` |
| Sync | `change_log` (op-log), `sync_state`, `conflict` |
| Meta | `capability` (M0–M5), `eval_run`, `eval_result` |

### 7.3 Memory system design

| Memory | Store | Lifecycle |
|---|---|---|
| Short-term | In-process + `message` table | Session window; summarized on overflow |
| Long-term | `memory_item` + vector + FTS | Extracted after interactions; decays by relevance score unless pinned |
| Project | `memory_item(scope=project)` + `project` tables | Lives with project; exported with it |
| Episodic | `memory_item(type=episodic)` with timestamps & links to tasks | Compressed over time (daily → weekly digests) |
| Semantic | KG nodes/edges + embeddings | Curated; dedup + merge; conflicts flagged |

**Memory pipeline (MEM-06):** `extract (Haiku-tier/local) → classify (type, scope, sensitivity) → dedup (embedding similarity + key match) → conflict check (contradiction with existing → mark both, ask user or keep newest with history) → link (KG) → index (vector + FTS) → store with provenance`. Nothing sensitive is stored without classification; the user can view/edit/delete everything (MEM-07), and deletion cascades to embeddings and graph edges.

**Retrieval (CORE-03):** hybrid = BM25 (FTS5) + vector similarity + graph expansion (1–2 hops) + recency/importance → rerank → pack within token budget, with citations back to memory IDs.

### 7.4 Knowledge graph
Property graph on relational tables (portable across SQLite/Postgres). Domain ontology seeded from P2 §2 (Physics, Chemistry, Mathematics, Materials, Mechanical, Electrical/Electronic, CS & AI, Energy, Medical & Biological) with subdomain nodes; cross-domain edges are first-class (DISC-01). Typed edge vocabulary: `is_a, part_of, governs, derived_from, supports, contradicts, models, simulates, validates, implements, cites, depends_on, open_question_for`.

### 7.5 Local-first sync engine (RT-06)
- Every mutation writes an **operation log** entry with a **Hybrid Logical Clock** timestamp and device ID.
- Sync = exchange op-logs with the cloud Postgres since last checkpoint.
- Merge rules per entity: append-only logs (messages, audit, episodic) → union; scalar fields → LWW by HLC; sets (tags, links) → OR-set semantics; **semantic conflicts** (two different values for a user-facing fact) → `conflict` record shown in HUD.
- Recovery: idempotent ops, checkpoint + replay; encrypted snapshot backups to USB and object storage.
- Secrets and Guardian policies are **never** synced automatically without device approval.

### 7.6 Scale path
SQLite comfortably handles one user's millions of rows; sqlite-vec brute-force/IVF is fine to ~10⁵–10⁶ vectors. Beyond that or for multi-device heavy use → pgvector (HNSW) → Qdrant if needed. No code changes above the port.

---

## 8. Multi-Agent Architecture

### 8.1 Design stance
Agents are **configurations, not separate programs**: `AgentDef = {role prompt, goals, allowed tools, model policy, memory scopes, budget, max steps, autonomy level}` executed by one **Agent Runtime** (tool-use loop with checkpoints). This keeps RAM flat (no process per agent) and makes adding agents a config change (NFR-11).

### 8.2 Roster

| Agent | Core tools / engines | Default model tier |
|---|---|---|
| Coordinator | plan, delegate, merge, task board | Sonnet/Opus |
| Planning | planner, memory(project) | Sonnet; Opus for hard |
| Research | web_*, academic APIs, documents, citations | Sonnet (+batch) |
| Scientific | scicomp, simulation, KG | Sonnet/Opus |
| Mathematics | SymPy, numerics, Z3, units | Opus for derivations; tools for numbers |
| Engineering | requirements, calc, sim, CAD, BOM | Sonnet/Opus |
| Programming | repo analysis, files, sandboxed exec, git, tests | Sonnet |
| Data Analysis | pandas/statsmodels sandbox, charts | Sonnet |
| Verification | recompute, tests, cross-model check, consistency | Different model/provider than producer when possible |
| *HUD-derived:* Browser, Computer, File, Vision, Communication, Automation | Playwright, DesktopPort, files, vision models, integrations, scheduler | Haiku/Sonnet |

### 8.3 Coordination protocol
- **Task Board (blackboard)**: persistent table of plan steps with state machine `pending → assigned → running → awaiting_approval → verifying → done | failed | cancelled`.
- **Messages** between agents are typed (`Request`, `Result`, `Question`, `Escalation`), persisted, visible in HUD. No free-form agent-to-agent chatter loops: the Coordinator owns the plan; specialists return results to the board.
- **Concurrency**: parallel branches of the DAG run concurrently up to a resource-governed limit (1–2 locally, more remotely).
- **Budgets**: per-agent token/cost/step/time ceilings; exceeding → escalate to Coordinator → user.
- **Verification gate**: steps with acceptance criteria must pass the Verification agent before `done`.
- **Autonomy levels** (user-set per agent/project): `L0 suggest only → L1 act with approval for every side effect → L2 auto for low-risk, approve medium/high → L3 auto within an approved plan & budget`. Guardian enforces; agents cannot raise their own level.
- **Long-running research projects** (P2 §7): plans persisted; jobs resumable after restart; scheduled check-ins.

### 8.4 Framework decision
Build a **thin in-house runtime** over the provider adapters (a few hundred lines of well-tested orchestration), rather than adopting a heavy agent framework: keeps RAM low, keeps the Guardian on the critical path, avoids lock-in. Revisit if a framework clearly offers durable execution we would otherwise reimplement. Optional: a provider-hosted agent runtime could be plugged in as a *remote worker* adapter for long cloud runs.

---

## 9. Scientific & Simulation Architecture

### 9.1 Principle
**LLMs formulate; engines compute; verifiers check** (SCI-02). The LLM writes a `ComputeSpec`/`SimulationSpec` (or code) → executed in a sandbox → results come back with units, solver metadata and checks → epistemic status E4 only if verification passes.

### 9.2 Scientific Computing Engine
- **Compute sandbox**: isolated Python subprocess (resource limits: CPU time, RAM, no network by default, workspace-only FS) with the science stack preloaded; remote sandbox adapter for heavy jobs.
- **Library selector**: rules mapping problem class → engine (symbolic → SymPy; ODE → SciPy/solve_ivp; optimization → SciPy/CVXPY; stats → statsmodels; units → Pint …).
- **Verification toolkit**: dimensional analysis; substitution back into equations; independent second method (symbolic vs numeric; two solvers); convergence studies (mesh/timestep halving); conservation checks; known-limit checks; property-based tests.

### 9.3 Simulation Engine
```
SimulationSpec (domain, model, params, ranges, solver, outputs, assumptions, validity)
      │
SimulationOrchestrator ── selects SolverAdapter ── placement: local | remote | GPU
      │                       (SciPy, MuJoCo, ngspice, Cantera, SimPy, FMU/Modelica,
      │                        OpenFOAM, FEniCSx, OpenSim, climate data models…)
      ├─ Study runner: parameter sweeps, DoE, sensitivity (Sobol/Morris via SALib),
      │                optimization loops, Monte-Carlo, failure/what-if scenarios
      ├─ Results store (xarray/Parquet/Zarr in BlobStore) + metadata in DB
      └─ Visualization contract → HUD (plots, 3D scenes, animations)
```

### 9.4 Cross-domain coupling (P2 §4.9)
Use the **FMI standard** as the universal coupling contract: each domain model exported/wrapped as an FMU (Modelica natively; Python models wrapped) and co-simulated by a master algorithm. Example from the spec (thermal → mechanical → energy → cooling → environment) becomes an FMU graph. This is the most credible industry-standard route to an interconnected twin.

### 9.5 Earth Digital Twin — honest assessment and staged strategy
A *high-fidelity* whole-Earth twin is a multi-institution, supercomputer-scale effort (cf. the EU *Destination Earth* program). V.E.C.T.O.R. should not attempt to re-implement it; it should become a **federated twin orchestrator**:

| Stage | Scope | Compute |
|---|---|---|
| T1 | Twin data layer: ingest/query authoritative datasets (weather/climate reanalysis, terrain, resources) + 3D globe in HUD | Local + APIs |
| T2 | Domain sub-twins: single-domain models (circuits, mechanisms, chemistry kinetics, factory lines, simple biomechanics) with validation | Local/remote |
| T3 | Coupled scenarios via FMI (e.g. device ↔ thermal ↔ energy ↔ local climate) | Remote |
| T4 | Large-scale virtual experimentation (sweeps over thousands of scenarios) | Cloud batch / GPU |
| T5 | Integration with external high-fidelity twins/models where accessible; surrogate (ML) models trained on simulation data for speed | Cloud GPU |

Each layer is tagged with resolution, validity range and validation status so the HUD never implies more fidelity than exists.

### 9.6 Engineering & Invention pipelines
Implemented as **workflow templates** (plans the Coordinator instantiates): the 14-step Invention pipeline (P2 §3) and 10-step Concept-Realization pipeline (P2 §6, e.g. the exosuit example). Outputs are artifacts linked by `trace_link` (MEM-11), each with E-level, and a mandatory "limitations & missing capabilities" section. CAD (CadQuery/build123d → STEP/STL → three.js viewer), circuits (SPICE netlists → KiCad), BOMs (structured tables), test & experimental protocols (templated documents).

### 9.7 Discovery Engine
Pattern-mining over the KG and datasets: link prediction across domains, embedding-space analogies, contradiction clusters, literature gap detection (many questions, few results), dataset statistics with multiple-comparison control. Every finding enters as **E1 hypothesis** with a proposed validation plan — never as a discovery.

### 9.8 Research Engine data sources
arXiv, OpenAlex, Semantic Scholar, Crossref, PubMed/Europe PMC, Unpaywall (legal OA PDFs), GitHub, general web search API, YouTube transcripts. PDF parsing with PyMuPDF locally; GROBID (heavy) on remote worker for structured references.

---

## 10. Frontend & HUD Architecture

### 10.1 Structure
- **App shell**: top bar (identity, core level, status, icons, clock), left rail (Home, Layers, Agents, Terminal/Tools, Files, Memory, Brain), bottom dock (DASH · RESEARCH · PROJECTS · AGENTS · TOOLS · MEMORY), center stage (Energy Core), command bar.
- **Panel system**: every panel is a lazily-loaded module registered in a **Panel Registry** (id, title, data subscriptions, min tier, i18n keys, maturity). Panels from the reference (HUD-05) map 1:1 to registry entries; panels for M0 capabilities render as "planned" — never fake data.
- **Data flow**: single WebSocket event stream → normalized Zustand stores → panels subscribe by selector. REST for commands. The HUD is a projection; no business logic in the UI.

### 10.2 Energy Core (`EnergyOrbRenderer`)
- **State machine** (XState-style, explicit): `startup → idle ⇄ listening → thinking → processing/executing → responding/speaking → idle`; `alert`, `error` reachable from any state. Driven by backend events (`core.state`) + local audio level for listening/speaking.
- **Rendering**: R3F scene; orb = instanced point-cloud sphere + flowing ribbon shader (as in reference image 2), base ring/platform, bloom. State maps to shader uniforms (turbulence, speed, hue, pulse, ring segments) with eased transitions.
- **Customization**: `coreShape` (sphere, torus, lattice, wave), `colorAccent`, core style presets — all via ThemeManager tokens.
- **Quality tiers**: `Ultra` (bloom, 100k pts), `Balanced` (default on Chromebook, ~20k pts, half-res bloom), `Low` (no post-processing, ~5k pts), `Static` (2D canvas/SVG fallback, also for `prefers-reduced-motion`). Auto-downgrade on sustained FPS < 24; pause rendering when tab hidden.

### 10.3 Other visual subsystems
- Knowledge Graph panel: Sigma.js WebGL, progressive loading, focus+context.
- Telemetry (CPU/MEM/GPU/core load, activity bars): uPlot, 1 Hz updates.
- 3D Interactive Explanation (HUD-06): glTF models, annotations, animation timeline, layered explanation — subject library grows over time; models lazy-loaded from USB/CDN.
- Earth view (long-term): CesiumJS lazy chunk.
- Approval Center: queue of pending Guardian approvals with diff/preview of the action — central for trust.
- Execution log & task timeline: virtualized lists.

### 10.4 i18n & accessibility
i18next, Arabic + English, full **RTL mirroring** with logical CSS properties (orb/visuals unaffected, panels mirrored); Arabic-capable fonts; keyboard navigation; contrast checks on cyan-on-black; reduced motion.

### 10.5 Performance budgets
Initial JS ≤ 400 KB gz (three.js chunk lazy after first paint), ≤ 1 WebGL context, ≤ 50 draw calls in Balanced, memory ≤ 300 MB tab in Balanced.

---

## 11. Security Architecture (Guardian)

### 11.1 Threat model (top risks)
1. **Prompt injection** via web pages, PDFs, emails, repo files → model attempts unauthorized tool use or data exfiltration.
2. Destructive or irreversible actions by mistaken plans (file deletion, shell commands, git push, sending messages, purchases).
3. Secret leakage (API keys in logs/prompts/memory/sync).
4. Malicious or buggy generated code executed locally.
5. Self-modification escalating privileges (Evolution Engine).
6. Exposed local API (other devices/sites calling `localhost`).
7. Cost exhaustion (runaway agent loops).
8. Supply-chain (dependencies, model files, MCP servers).

### 11.2 Controls

| Control | Design |
|---|---|
| **Policy Enforcement Point** | Every `ToolCall` passes `Guardian.authorize(call, actor, context)` → `allow / deny / ask`. No bypass path exists in code (enforced by import rules + tests). |
| Capability model | Tools declare required capabilities (`fs.read:<root>`, `fs.write:<root>`, `net.fetch:<domain>`, `proc.exec`, `desktop.control`, `git.push`, `msg.send`, `money.*`). Grants are scoped (project, path, domain, time-limited). |
| Risk tiers | `R0 read-only local` · `R1 local write in workspace` · `R2 network egress / external read` · `R3 execute code / shell` · `R4 external side-effects (push, send, post)` · `R5 irreversible / financial / system-level`. Default: R0–R1 auto, R2 auto with logging, R3 sandbox-only auto else ask, R4–R5 **always ask**. |
| Taint tracking | Content from tools is marked `untrusted`; a plan step whose arguments derive from untrusted content and requests R3+ forces approval with the provenance shown. |
| Sandboxing | Code runs in a subprocess with rlimits, separate workspace dir, no network by default, env scrubbed of secrets; remote/container sandbox for anything heavier or riskier. |
| Secrets vault | Keys encrypted at rest (libsodium/age) with a master passphrase or OS keyring where available; injected only into adapter calls; redacted from logs, prompts, memory and sync. |
| Local API hardening | Bind to `127.0.0.1`; per-install bearer token; strict CORS/Origin checks; CSRF protection; WebSocket auth. |
| Audit log | Append-only, **hash-chained** `audit_event` records for every decision, tool call, approval, config change; viewable in HUD. |
| Budget guard | Per-task, per-day, per-month caps; loop detection (repeated identical calls); kill switch in HUD (and keyboard shortcut). |
| Evolution containment | Evolution can only open Git branches/PRs; protected paths (`guardian/`, policies, secrets, CI security jobs) require human review (CODEOWNERS); no runtime write access to policy store. |
| Supply chain | Lockfiles, Dependabot, `pip-audit`/`pnpm audit`, gitleaks, model file hashes, MCP server allow-list. |
| Privacy | Privacy classes on data; router refuses to send `local-only` data to cloud; memory sensitivity labels; full export & delete. |

### 11.3 Core principle (Spec §15) codified
*Capability ≠ permission.* The tool registry describes what *can* be done; only Guardian decides what *may* be done; only the user can raise autonomy or grant R4–R5.

---

## 12. Complete Development Roadmap (all 20 spec phases)

Each phase follows the spec's 10-step methodology (§27) and ends with a milestone review. Phases are sequenced by the dependency map (§3.3); **v0** = minimal vertical slice, **v1** = complete per spec, **v2+** = advanced.

| # | Phase | v0 (in 20-day plan?) | v1 scope | Key exit criteria |
|---|---|---|---|---|
| 01 | Foundation | ✅ | Repo layout, CI, profiles, kernel, doctor/setup scripts | CI green; `vector doctor` passes on Chromebook |
| 02 | Identity | ✅ (settings) | Persona, tone, language prefs, AR/EN | Personality changes presentation only (tested) |
| 03 | Core Intelligence | ✅ | Understanding, context, reasoning, planning, execution, verification | Golden tasks pass end-to-end |
| 04 | Model Router | ✅ | Registry, rules routing, fallback, budget caps, usage | Fallback & cap tests pass |
| 05 | Memory & Knowledge | ✅ | All 5 memory types, KG, hybrid retrieval, user control | Retrieval eval ≥ target recall |
| 06 | Agent Network | ✅ (3 agents) | Full roster, task board, autonomy levels | Multi-agent golden tasks pass |
| 07 | Tools Ecosystem | ✅ (core tools) | Registry, web/file/system/vision tools, MCP | All tools schema-validated & Guardian-gated |
| 08 | Research Engine | ✅ (v0) | Academic sources, evidence/contradiction, citations, reports | Report citation accuracy audit |
| 09 | Scientific Computing | ✅ (v0) | Library selector, sandbox, verification toolkit, units | Numeric benchmark suite |
| 10 | Simulation Engine | — | Solver adapters, studies, sensitivity, visualization, FMI | Analytic-solution validation suite |
| 11 | Engineering Intelligence | — | Requirements→design→calc→sim→docs, CAD/BOM, pipelines | Traceability chain complete on sample project |
| 12 | Programming Intelligence | — | Repo understanding, codegen, debug, tests, review, git | SWE-style internal benchmark |
| 13 | Discovery Engine | — | Cross-domain pattern mining, hypothesis generation | Hypotheses carry E1 + validation plan |
| 14 | Guardian (full) | ✅ (v0 PEP) | Taint tracking, sandbox tiers, audit UI, privacy classes | Red-team suite passes |
| 15 | Evolution Engine | — | Evals dashboard, weakness detection, PR proposals | Never touches protected paths (tested) |
| 16 | Local & Cloud Runtime | partial (profiles) | Remote workers, sync engine, hybrid placement | Offline/online conflict tests |
| 17 | Voice & Communication | — | STT/TTS/wake word, AR/EN, voice conversation | WER targets AR/EN; latency target |
| 18 | Advanced Integrations | — | GitHub, storage, productivity, external APIs via adapters | Each adapter permission-scoped |
| 19 | Cross-Platform Release | — | PWA, Tauri desktop, Android, portable USB bundle | Install tests on each OS |
| 20 | Testing & Launch | continuous | Full system tests, perf, docs, release | Release checklist |

Additional (HUD-derived) workstreams folded into phases: Multimodal Perception → 07/09; Computer & Device Control → 07/18/19; Proactive Intelligence → 06/18; 3D Interactive Explanation → 10 + HUD track; Earth Digital Twin → 10/T1–T5.

---

## 13. Realistic 20-Day Initial Implementation Plan

### 13.1 Framing
- **Goal:** a *walking skeleton* — a real, end-to-end, tested V.E.C.T.O.R. v0 on the Chromebook: HUD with live Energy Core → command bar → routed cloud/local model → memory → tools under Guardian → a planned multi-step task with 3 agents → verified, cited research answer with computed math.
- **Assumed effort:** ~4–6 focused hours/day with AI pair-programming. If less, days slip; scope does not silently shrink — stretch items are marked.
- **Rule:** each day ends with a commit, passing CI, and an updated `capabilities.yaml` (honest maturity).

### 13.2 Plan

| Day | Focus | Deliverables | Done when |
|---|---|---|---|
| **0 (prep)** | Measurements & accounts | RAM/CPU/disk measurements; resize Crostini disk; format/label USB; create API key(s) with spend limits | Numbers recorded in `docs/hardware.md` |
| 1 | Dev environment & repo | uv + Python 3.12, Node LTS + pnpm, git config; monorepo skeleton (§4.8); pre-commit; CI workflow; ADR-001…009 committed | CI green on empty skeleton |
| 2 | Kernel | Config & profiles, structured logging, event bus, hardware profiler, plugin loader, capability registry loader, `vector doctor` | Doctor reports hardware profile |
| 3 | Persistence | SQLAlchemy models (core subset), Alembic, SQLite WAL, repositories, op-log hook (sync-ready) | Migration up/down tests pass |
| 4 | Guardian v0 | Capability/risk model, PEP `authorize()`, approval queue, hash-chained audit log, secrets vault, localhost API auth | Tests prove no tool path bypasses Guardian |
| 5 | Provider adapters | Anthropic + Ollama + OpenAI-compatible adapters; streaming; normalized errors; usage/cost capture; recorded fixtures | Contract tests pass offline |
| 6 | Model Router v0 | `models.yaml`, rules routing, fallback chain, budget caps, usage ledger | Outage/budget simulations route correctly |
| 7 | Core v0 + API | Input understanding → Objective; context manager v0; fast path; FastAPI routes; WebSocket event stream; core state events | Streamed answer via API with state events |
| 8 | HUD foundation | Vite/React/TS; design tokens from reference; shell (top bar, rail, dock, command bar); WS client; stores; i18n + RTL scaffold | Chat works in HUD in ChromeOS Chrome |
| 9 | HUD dashboard | System, Activity, Modules, Intelligence, Tasks panels with **real** data; Approval Center; execution log | Panels show live backend data only |
| 10 | Energy Core | R3F orb, shader, 8-state machine, quality tiers + static fallback, FPS governor | ≥ 30 FPS Balanced on Chromebook (measured) |
| 11 | Memory v0 | STM + LTM + project memory; extraction pipeline (Haiku-tier); inspect/edit/delete API + HUD panel | Remember/forget golden tests pass |
| 12 | Retrieval | ONNX multilingual embeddings (load-on-demand), sqlite-vec, FTS5, hybrid retrieval; KG tables v0 | Retrieval eval baseline recorded; RAM within NFR-02 |
| 13 | Tools v0 | Tool registry; `file.read/search` (scoped), `web_search`, `web_read`, `math.compute` (sandboxed SymPy/NumPy) | All tools schema-validated, Guardian-gated, audited |
| 14 | Planning & execution | Plan DAG, executor with checkpoints, approvals in loop, cancel/resume | Multi-step task runs with an approval pause |
| 15 | Verification + epistemic status | Verifier (recompute, units, consistency, cross-model check option); E-levels on outputs | Wrong-answer injection tests caught |
| 16 | Agents v0 | Agent runtime; Coordinator, Research, Mathematics agents as configs; task board + HUD agent panel | Golden multi-agent task passes |
| 17 | Research v0 | arXiv + OpenAlex/Semantic Scholar adapters, PDF text extraction, cited report with E-levels | Citation audit: every claim traceable |
| 18 | Worker & jobs | JobQueue port + local SQLite adapter, worker process, progress events, resumable research job | Kill/restart worker mid-job → resumes |
| 19 | Hardening | Full test pass, eval harness seed (≈30 golden tasks), RAM/FPS profiling on device, security tests (injection samples) | NFR-01/02/05 met or documented gaps |
| 20 | Review & demo | Docs (architecture, runbook, capability registry), end-to-end demo scenario, retrospective, Phase-2 plan | Milestone approved by you |

**Stretch (only if ahead):** Web Speech API voice prototype in HUD; Sigma.js knowledge graph panel; Data-Analysis agent.

**Explicitly not in the 20 days:** simulation engine, engineering/CAD, programming agent, discovery, Earth twin, full sync, native voice stack, cross-platform shells, Evolution Engine. They remain fully in the roadmap.

### 13.3 Main risks for the 20 days
| Risk | Mitigation |
|---|---|
| RAM pressure while developing (dev server + backend + Chrome) | Use production HUD build for backend work; run heavy tests in CI / cloud sessions |
| Wheels unavailable/slow on Celeron | Pin versions with wheels; avoid source builds; uv cache on internal disk |
| Scope creep on HUD visuals | Visual polish timeboxed; data-real-first rule |
| API cost during development | Low default caps; recorded fixtures in tests; Haiku-tier for dev loops |

---

## 14. Long-Term Roadmap (full vision)

Durations assume a solo developer with AI assistance, part-time; they are estimates, not commitments.

| Stage | Window | Phases | Outcome |
|---|---|---|---|
| **A — Foundation** | Month 1 | 01–07 v0, 08–09 v0, 14 v0 | Walking skeleton (the 20-day plan) |
| **B — Intelligence depth** | Months 2–4 | 03–07 v1, 16 (sync + remote worker), 02 v1 | Reliable planning/verification, full memory & KG, full agent roster, hybrid runtime |
| **C — Science core** | Months 4–8 | 08 v1, 09 v1, 10 v1, 12 v1 | Research reports with evidence graphs; verified computation; simulation studies; programming agent |
| **D — Engineering & invention** | Months 7–12 | 11 v1, 13 v1, twin T1–T2 | Requirements→design→sim→docs traceability; CAD/circuits/BOM; discovery hypotheses; first sub-twins |
| **E — Interaction & reach** | Months 9–14 | 17, 18, 19, HUD 3D explanation library | Voice AR/EN with wake word; integrations; PWA/desktop/Android; portable USB bundle |
| **F — Autonomy & evolution** | Months 12–18 | 15, 14 v1 (full), autonomy L3 | Long-running research projects; evals-driven self-improvement via PRs only |
| **G — Planetary scale** | Months 18–36+ | Twin T3–T5, large-scale experimentation | Coupled cross-domain scenarios; surrogate models; external twin integrations |
| **H — Launch** | Continuous; formal at each stage end | 20 | Release per stage with test/perf/doc gates |

Hardware/infrastructure triggers: move to `hybrid` when research jobs exceed local RAM routinely (expected Stage B); add on-demand GPU at Stage C/D for heavy sims and surrogate training; consider a 16–32 GB compute node when local models or FEM/CFD become daily needs.

---

## 15. Testing & Verification Strategy

### 15.1 Layers

| Layer | Tooling | Scope |
|---|---|---|
| Static | ruff, mypy, ESLint, tsc, import-linter, dependency-cruiser | Every commit |
| Unit | pytest, Vitest | Pure logic: router scoring, policy decisions, memory merge, HLC sync, plan DAG |
| Property-based | hypothesis | Math/units correctness, sync merge commutativity/idempotence, parser robustness |
| Contract | respx/recorded fixtures | Provider adapters, external APIs — **no live API calls in CI** |
| Integration | pytest + SQLite temp DBs | Core pipeline, Guardian-on-every-path, jobs resume |
| E2E | Playwright (`--trace off` by default) | HUD flows: ask → plan → approve → result; RTL; tiers |
| Visual regression | Playwright screenshots | HUD panels and orb static frames |
| **LLM evals** | Own eval runner over `evals/` golden tasks; deterministic checks first, rubric-based LLM-as-judge second | Intent extraction, planning quality, research faithfulness, refusal handling; gate merges on regression |
| **Scientific validation** | Analytic solutions, method of manufactured solutions, convergence tests, published benchmark problems | Scicomp & simulation adapters |
| Security | Prompt-injection corpus, permission-bypass tests, fuzzing tool inputs, secret-scanning, dependency audit | Guardian |
| Performance | pytest-benchmark, RSS sampling, FPS sampler in HUD | NFR budgets on reference Chromebook |
| Chaos/resilience | Kill worker, drop network, provider 429/5xx simulation | Router fallback, sync recovery, job resume |

### 15.2 Verification of *claims* (not only code)
- Every result shown to the user carries an **E-level** and **provenance**; tests assert that unverified LLM numeric output can never be labelled E4.
- Research reports: automated citation check (the cited passage exists and supports the claim) + periodic manual audit sample.
- Engineering outputs: checklist gate + "not certified" banner (tested in UI).

### 15.3 Maturity governance
`capabilities.yaml` moves a capability to **M4** only when its test suite and evals exist and pass in CI; **M5** requires perf/security gates plus your approval. CI fails if the HUD registers a panel whose capability is below M2 without the "planned" state.

---

## 16. Estimated Operational Costs

All figures **USD/month**, estimates for planning — verify prices before committing. Anthropic token prices from current published API rates; other vendors marked *verify*.

### 16.1 AI API usage scenarios (router mix: ~70 % Haiku 5.5 / 25 % Sonnet 5.5 / 5 % Opus 5.5)

**Assumptions:** an "interaction" averages 8 K input + 1.5 K output tokens; figures *before* prompt caching (caching typically cuts repeated-prefix input cost substantially; Batch API halves cost of non-urgent jobs).

| Scenario | Volume | Haiku 5.5 | Sonnet 5.5 | Opus 5.5 | **Total** |
|---|---|---|---|---|---|
| **Light** (daily assistant) | 30 interactions/day ≈ 900/mo | ≈ $0.97 | ≈ $6.98 | ≈ $2.79 | **≈ $10.7** |
| **Research-active** | Light + ~16 deep research runs/mo (each ≈ 300 K in / 40 K out, Sonnet) | — | +≈ $16 | — | **≈ $27** |
| **Heavy autonomous** | Long multi-agent projects daily | | | | **$60–200+** → exceeds budget; requires caps, batch, caching, more local/Haiku routing |

Worked example (Light, Sonnet share): 225 interactions × 8 K = 1.8 M input × $2 = $3.60; 225 × 1.5 K = 0.34 M output × $10 = $3.38.

### 16.2 Infrastructure

| Item | Edge-lite | Hybrid (recommended from Stage B) | Cloud-full |
|---|---|---|---|
| Local machine | $0 (owned) | $0 | $0 |
| Postgres + pgvector | $0 | Free tier of a managed Postgres (*verify limits*) | $0–25 |
| Object storage | $0 (USB) | Free tier S3-compatible (~10 GB, *verify*) | $0–5 |
| Remote worker VM | — | Always-free ARM VM (*availability varies*) or small VPS ≈ $4–7 (*verify*) | $10–40 |
| Redis | — | — | $0–10 |
| On-demand GPU | — | occasional, ≈ $0.2–2/hour (*verify*) → $0–10 | $10–50 |
| Web search API | free tier / low-volume (*verify*) | $0–5 | $5–20 |
| Academic APIs (arXiv, OpenAlex, Semantic Scholar, Crossref) | $0 | $0 | $0 |
| Domain + TLS (optional) | $0–1.5 | $0–1.5 | $1.5 |
| GitHub private repo + Actions (free minutes, *verify quota*) | $0 | $0 | $0–4 |

### 16.3 Recommended budget envelope

| Line | Monthly |
|---|---|
| AI API (Research-active, with caching/batch) | $15–25 |
| Hosting (hybrid, free tiers + small VPS) | $0–7 |
| Web search | $0–5 |
| **V.E.C.T.O.R. operations total** | **≈ $15–30** (matches the spec's ~$30 target) |
| *Separate:* Claude Pro subscription for development (spec §24) | ≈ $20 — does **not** cover V.E.C.T.O.R.'s API calls |

Router enforces: default **$30/month hard cap**, **$2/day soft cap** with HUD warning at 80 %, per-task ceiling, automatic downgrade to Haiku/local when caps are near.

---

## 17. Architecture Decisions Requiring Your Approval

| ADR | Decision | Alternative |
|---|---|---|
| ADR-01 | Modular monolith + workers, hexagonal ports/adapters, event bus | (Spec-approved; refinement only) |
| ADR-02 | Python 3.12 + uv; React/TS/Vite + pnpm; FastAPI | — |
| ADR-03 | **Local job queue on SQLite (Huey/custom); Redis+Celery only in cloud profile** | Redis+Celery everywhere (+150–300 MB RAM locally) |
| ADR-04 | **sqlite-vec + FTS5 locally; pgvector cloud; Qdrant optional later** | Qdrant from day 1 |
| ADR-05 | Thin in-house agent runtime; MCP for tool interop | Adopt a large agent framework |
| ADR-06 | HUD rendered in ChromeOS host Chrome, served by backend; PWA first, Tauri later | Electron (too heavy) |
| ADR-07 | Live DB & venv on internal disk; USB for models, packs, datasets, encrypted backups, portable bundle | Run everything from USB |
| ADR-08 | Guardian v0 moved to Foundation (before any tool) | Keep at Phase 14 |
| ADR-09 | Unified epistemic ladder E0–E6/U and maturity ladder M0–M5 | Separate taxonomies |
| ADR-10 | Canonical name: *Visionary Engine for Computational Theory, Operations & Research* | HUD subtitle variant |
| ADR-11 | Earth Digital Twin as federated orchestrator (T1–T5), FMI for coupling | Build monolithic custom twin |
| ADR-12 | Anthropic as first cloud adapter + Ollama local + OpenAI-compatible; others via registry | Different first provider |

---

## 18. Open Questions

1. Approve / amend ADR-01 … ADR-12?
2. Do you have the legacy Tinkle files? If yes, add them (separate folder or branch) so I can do the reuse/migrate/replace evaluation the spec requires (§26).
3. Which AI provider accounts/API keys do you already have (Anthropic, OpenAI, Google, OpenRouter, Groq)?
4. Daily time available for the 20-day plan (affects pacing, not scope)?
5. Should this document be committed to the repo as `docs/architecture/VECTOR_Architecture_v0.1.md` (+ ADR files) once approved?
6. Primary language for UI text and V.E.C.T.O.R.'s default responses: Arabic, English, or auto-detect?

*End of assessment. No application code has been written and no existing files have been modified.*
