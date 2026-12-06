# Roadmap & progress

Target: **V.E.C.T.O.R. Alpha 1.0** in 20 working days. Full 20-phase roadmap: architecture doc §12–14.

| Day | Focus | Status |
|---|---|---|
| 1 | Foundation: repo, docs/ADRs, config, kernel, Guardian v0, gateway, HUD shell, CI | ✅ Done (pending CI run + on-device check) |
| 2 | Persistence: SQLite WAL, migrations (up/down), conversations/messages/projects, op-log hook, integrity + backup/restore (ADR-0015) | ✅ Done (CI; not yet on device) |
| 3 | Provider adapters (Anthropic, Ollama, OpenAI-compatible) + usage capture (ADR-0016, docs/providers.md) | ✅ Done offline (no live provider call; no key authorised) |
| 4 | Model Router v0: evidenced capabilities, deterministic routing, fallback, atomic budget reservations (ADR-0017, docs/router.md). Secrets vault deferred to Phase 14 | ✅ Done offline (fake providers; nothing routable until prices/local models are configured) |
| 5 | Core v0: input understanding, context manager, lifecycle, routed streaming chat over WS, integrity verification (ADR-0018, docs/core.md) | ✅ Done offline (mock providers only; no real model called) |
| 6 | HUD: command bar live, conversation stream, Energy Core state wiring (docs/hud-conversation.md) | ✅ Done offline (mock model server in tests only; no real model) |
| 7 | Reasoning Engine v0: structured problem analysis, 11 inspectable stages, strategies with honest status (ADR-0019, docs/reasoning.md) | ✅ Done offline (mock providers only; no real model). The original Day 7 item, the Energy Core renderer, is built (M3); its on-device FPS measurement remains open (docs/hud-conversation.md) |
| 8 | Planning Engine v0 (assigned instead of Memory v0): reasoning-fed plan DAG, validation, review/edit/approve bound to version + digest, persistence (ADR-0020, docs/planning.md) | ✅ Done offline (mock providers only; no real model; nothing executed). Memory v0 moves to a later day |
| 9 | Memory & Knowledge Engine v0 (original Phase 05): five memory categories, extraction, classification, lexical/metadata retrieval, dedup, conflicts, user control, Core integration (ADR-0021, docs/memory.md) | ✅ Done offline (rules only, no model, no embeddings; semantic vector search reported unavailable). Hybrid retrieval (FTS5 + sqlite-vec + embeddings) moves to a later day |
| 10 | Multi-Agent Intelligence Network v0 (original Phase 06, kept before Tools): agent registry, versioned protocol, nine agent definitions, Coordinator with bounded dependency-ordered execution, verification, consolidation, persistence and recovery (ADR-0022, docs/agents.md) | ✅ Done offline (deterministic rule agents and mock agents/providers; no real model; nothing executed). The Day 10 tools item moves to the next day |
| 11 | Tools Ecosystem v0 (original Phase 07, assigned instead of the compute sandbox): tool registry, Guardian-mediated pipeline with exact-argument approvals, automatic untrusted provenance and taint propagation, workspace file tools, SSRF-hardened web tools, bounded document extraction, agent proposals, persistence (ADR-0023, docs/tools.md) | ✅ Done offline (local mock web server and mock providers only; no external site contacted). `web.search` needs a self-hosted SearXNG; PDF extraction is partial. The compute sandbox moves to a later day |
| 12 | Research Engine v0 (original Phase 08, assigned instead of execution with approvals): traceable persisted research workflow, provider-independent discovery with explicit availability, verbatim located evidence, preserved contradictions, labelled hypotheses, citations only for retrieved sources; tooling gaps closed (durable approvals, chat/upload trust segmentation, PDF parser, scholarly and document-by-URL tools) (ADR-0024, docs/research.md) | ✅ Done offline (synthetic fixtures on a local mock server, mock models; no real provider or model contacted, no real research conducted). Execution with approvals moves to a later day |
| 13 | Scientific Computing Engine v0 (assigned instead of the verification engine): safe expression language, structured symbolic/numerical/statistical/unit operations, verification statuses, resource-limited worker, 14 tools (docs/scientific.md) | ✅ Done offline (optional dependencies; no arbitrary code execution) |
| 14 | Scientific Simulation Engine v0 (agent runtime was delivered on Day 10): declarative ODE initial-value simulation, numerical verification, worker governance, Guardian audit, agent/research/API integration (docs/simulation.md) | ✅ Done offline (ODE only; no PDE/FEM/CFD, sweeps or Monte Carlo; figures from the development container) |
| 15 | Engineering Intelligence v0 (the original Day 15 item, the research engine, was delivered on Day 12): versioned problem specification, EN/AR requirement extraction, constraints and missing information, candidates, calculations and simulations as nested Guardian-checked tool calls, justified comparison, verification, traceable reports, persistence, API, agent/research integration (docs/engineering.md) | ✅ Done offline (four textbook templates plus declared models; never establishes feasibility; no FEM/CFD/CAD, optimisation or uncertainty propagation) |
| 15.1 | Engineering integration closure: memory references (user-initiated, conclusions as candidates, ids in provenance), research report Engineering section, agent audit (planning/engineering relay computed results with their status; verification flags relayed analyses), maturity consistency (simulation and engineering engines M2; a test keeps roadmap counts equal to the registry), acceptance re-check (docs/verification/day15-engineering.md) | ✅ Done offline |
| 16 | Programming Intelligence v0 (assigned instead of the job queue, which stays open below): static project inspection through the confined workspace, parse levels per file (Python/JSON/YAML/TOML fully, TS/JS/Markdown partially), dependency graph and architecture map, rule-based findings and refactoring recommendations, 9-stage diagnosis (confirmed_static vs suspected, never reproduced), hash-bound patch proposals with stale/concurrent detection, static verification reports, seven Guardian-checked tools (apply is user-only), agent/memory/research integration (docs/programming.md) | ✅ Done offline (nothing executed; tests, type checks and linters are listed, not run) |
| — | Job queue + worker, resumable research jobs (originally Day 16; not yet scheduled) | |
| 17 | Discovery & Innovation Engine v0 (assigned instead of the knowledge graph, which stays open below): versioned discovery specification with explicit epistemic kinds and provenance, knowledge map, contradiction analysis, rule-based gap detection (local novelty only), competing hypotheses, explicit-criteria evaluation with a heuristic (non-probabilistic) ranking, investigation plans over Guardian-checked science/simulation/engineering/programming tools, evidence-gated lifecycle, persisted projects, traceable reports, agent/memory/research integration (docs/discovery.md) | ✅ Done offline (rules only; no model; no literature search, measurement or experiment is run) |
| — | Knowledge graph v0 + HUD graph panel (originally Day 17; not yet scheduled; the HUD is frozen) | |
| 18 | Scientific Reasoning & Hypothesis Intelligence V1 (assigned instead of "additional agents"; the Scientific, Data Analysis and Verification agents exist since Day 10): EN/AR semantic frames, causal reasoning (no causation from correlation; assumptions, confounders, Guardian-checked confounding check), hypothesis competition with discriminating tests, refinement with version history, critic library and Scientific Critic agent, optional model-proposed hypotheses through the Model Router (validated, labelled, never promoted), six tools, REST routes, report section (docs/discovery.md, docs/verification/day18-reasoning.md) | ✅ Done offline (patterns and rules; model assistance tested with mock providers only; no literature search or experiments) |
| 19 | Hardening: evals (golden tasks), security tests, RAM/FPS profiling | |
| 20 | Alpha 1.0 review, docs, demo scenario | |

The order was tightened from the assessment's plan because Day 1 delivered Guardian v0 and the
gateway early; all long-term phases (simulation, Earth twin, engineering, programming, discovery,
evolution, voice, integrations, cross-platform) remain in the roadmap unchanged.

## Capability audit (2026-12-03)

Evidence-based status from code, tests and execution paths (not from interfaces or docs).
Levels as defined in `vector.kernel.capabilities`: **M1** approved design (nothing built),
**M2** implementation started (a V0 is built and tested, the full capability is not),
**M3** implementation completed, **M4** tested and verified (CI *and* the reference
Chromebook), **M5** production-ready. A capability whose V0 exists is M2 even when most of it
is deferred; the registry notes say what is implemented and what is deferred.
The registry is authoritative; counts: **20 × M3, 18 × M2, 30 × M1, none at M4** (M4 needs
verification on the reference Chromebook, which has not been done for anything).

| Status | Capabilities |
|---|---|
| Working, tested (M3) | config/profiles, event bus, hardware profiler, capability registry, logging + redaction, persistence, **provider adapters** (Day 3, offline-verified), **model catalog + Model Router v0** (Day 4, offline-verified), **input understanding + context manager** (Day 5, offline-verified, rules-based), **HUD conversation** (Day 6, offline-verified), Guardian policy/audit/approvals/API auth, gateway, HUD shell, Energy Core, AR/EN + RTL |
| Partial (M2) | **reasoning engine v0** (Day 7: pipeline complete and offline-tested; 3 of 9 strategies implemented, 3 partial, 3 planned), **planning engine v0** (Day 8: plan DAG, validation, versioned review and approval, offline-tested; 4 of 8 strategies implemented, 4 partial; no executor, so plans cannot run), **memory v0** (Day 9: five categories with provenance, rule-based EN/AR extraction, lexical/metadata retrieval, dedup, conflicts, user control, project isolation, offline-tested; no embeddings), **agent runtime + roster v0** (Day 10: registry, protocol, Coordinator, nine agents (ten since Day 18) with deterministic behaviours, offline-tested; no evaluated model competence), **tools v0** (Day 11–12: registry, file tools, web tools, scholarly search (opt-in), document extraction incl. bounded PDF parser, Guardian pipeline with durable approvals, offline-tested; general web search needs a self-hosted backend), **research engine v0** (Day 12: traceable persisted workflow, evidence/contradiction/gap/hypothesis framework, cited reports, offline-tested with synthetic fixtures only), **scientific computing engine v0** (Day 13: safe expression language, structured symbolic/numerical/statistical/unit operations with verification statuses in a resource-limited worker, 14 tools, offline-tested; optional dependencies; no arbitrary code execution), **simulation engine v0** (Day 14: declarative ODE initial-value problems via SciPy in the same worker with concurrency/memory governance, tolerance-refinement and analytical verification, separate report section; no PDE/FEM/CFD, sweeps, Monte Carlo or events), **engineering intelligence v0** (Day 15: structured engineering analysis over four templates and declared models, calculations/simulations as nested Guardian-checked tool calls, selection only when justified, nine verification checks, feasibility never established; invention pipelines, CAD and circuits deferred), **programming intelligence v0** (Day 16: static project inspection, partial TS/JS parsing with recorded parse levels, diagnosis with confirmed_static/suspected hypotheses, hash-bound patch proposals with stale detection, static verification reports; nothing executed; applying a patch is a user-only Guardian-checked action), **discovery engine v0** (Day 17: versioned discovery specifications with epistemic kinds, knowledge map, contradictions, rule-based gaps with local novelty only, competing hypotheses, explicit-criteria heuristic ranking, investigation computations as nested Guardian-checked tool calls, evidence-gated lifecycle with user-only confirmation in scope; Day 18 reasoning V1: semantic frames, causal status with explicit assumptions, competition, refinement history, critic and Scientific Critic agent, optional validated model proposals; no literature review or experiments), verification v0 (execution-integrity checks only, not correctness), taint (Day 11–12: propagated automatically for tool outputs, uploads and quoted/pasted chat material), sync foundation (op-log + HLC only), HUD graph panel (shows the capability graph; no knowledge graph exists) |
| UI-only (M1, controls disabled and labelled planned) | voice button, Explain-3D, Proactive, Models/Agents/Memory/Planner/Perception screens (the HUD is frozen; the Day 10 agent API is not shown in it yet) show real registry/system data but no engine behind them |
| Missing (M1) | core execution engine (interface only), hybrid/semantic retrieval (no embedding model), system/vision/MCP tools, arbitrary-code sandbox, secrets vault, Earth twin, evolution, voice, integrations, cross-platform |
| Deferred parts of M2 capabilities | simulation: PDE/FEM/CFD, sweeps, Monte Carlo, events, cross-domain coupling; engineering: invention and concept-realization pipelines, invention domains, CAD, circuits, BOM, uncertainty propagation, optimisation; programming: test/type-check/lint execution in an isolated worker, semantic type analysis, other languages, automatic repair; discovery: model-based hypothesis generation, automated literature review, cross-project knowledge graph, experiment design beyond computation |

**Blockers:** the provider adapters (Day 3) are built and tested offline, but no real model
has been called. A live call needs either a funded API key, which is the owner's decision
(a Claude Pro or ChatGPT subscription does **not** include API access), or a local Ollama
install (free; only ≤1.5–3 B models are feasible on the Chromebook). Core v0 (Day 5) is built and
tested end-to-end offline against mock providers (including a mock Ollama server over real
sockets), but has not answered with a real model; that needs one of those.

## Expanded capability roadmap (added 2026-12-03)

Twelve capabilities were added to the official roadmap. **No existing requirement was removed**;
where a new capability extends an existing one, the original entry stays and the new one depends
on it. Full classification (including hardware and security text) lives in
[`capabilities.yaml`](../backend/src/vector/config/capabilities.yaml) and is validated in CI
(dependencies must exist, no cycles).

Priority: **P1** = Beta (immediately after Alpha 1.0), **P2** = v1.x, **P3** = v2.
Feasibility is judged for the full platform (edge + optional remote/cloud compute), not the
Chromebook alone.

| # | Capability (id) | Phase | Priority | Feasibility | Complexity | Key dependencies | Hardware | Security essentials |
|---|---|---|---|---|---|---|---|---|
| 1 | Hand gesture control (`interaction.gestures`) | 17 | P3 | Medium | Medium | HUD shell, Guardian, advanced vision | Webcam; in-browser tracking ~15–25 FPS on Celeron (to be measured) | Camera consent; frames never leave the browser; gestures limited to R0–R1 UI actions |
| 2 | Personality engine (`identity.personality_engine`) | 2 | **P1** | High | Medium | persona, input understanding, memory | None | Presentation-only; cannot touch reasoning, policy or epistemic labels; humor off in safety-critical contexts |
| 3 | Proactive intelligence (`proactive.engine`) | 6 | P2 | High | High | memory, agent runtime, job queue, router, HUD proactive panel | Background worker, cheap models | Suggest-only by default; actions via Guardian; budget cap; quiet hours |
| 4 | Advanced multimodal vision (`perception.vision_advanced`) | 7 | P2 | High | Medium | vision tools, provider adapters, tool registry | Cloud models; optional small local detector | Privacy class per image; no retention; text in images treated as untrusted |
| 5 | Natural voice interaction (`voice.conversation`) | 17 | P2 | Medium | High | voice layer, input understanding, personality | Browser mic; local VAD/whisper/Piper or cloud STT/TTS | Visible listening indicator; local wake word; voice cannot approve R4/R5 |
| 6 | Interactive 3D explanations (`explain.interactive3d`) | 10 | P2 | High | High | HUD 3D renderer, Energy Core WebGL, router, simulation | WebGL tiers; lazy glTF assets | Declarative, schema-validated scene specs only; allow-listed assets |
| 7 | Interactive knowledge graph (`knowledge_graph.explorer`) | 5 | **P1** | High | Medium | knowledge graph, HUD graph panel | WebGL graph rendering | Read-only by default; respects memory scopes |
| 8 | Research workspace (`research.workspace`) | 8 | **P1** | High | High | research engine, knowledge graph, verification, graph explorer | Local FTS/PDF; heavy parsing remote | Sources tainted; every claim traced with E-status |
| 9 | Digital laboratory (`lab.digital`) | 10 | P2 | Medium | Very high | simulation, scientific computing, sandbox, 3D explanations, research workspace | Small runs local; FEM/CFD/sweeps remote/GPU | Sandboxed, resource-limited, no network; reproducible specs; E4 only after verification |
| 10 | Project autopilot (`autopilot.project`) | 6 | P2 | Medium | Very high | planning, execution, verification, agents, job queue, approvals | Remote/hybrid worker for long runs | Per-project scope and budget; user-granted autonomy; R4/R5 always approved; kill switch |
| 11 | Universal interface (`interface.universal`) | 18 | P3 | Medium | Very high | system/file tools, sandbox, integrations, advanced vision | Per-OS adapters; Chromebook limited to Linux apps + browser automation | App allow-list; desktop control is R4; consent for screen capture; replay log |
| 12 | Learning & improvement engine (`learning.engine`) | 15 | P2 | High | High | evolution engine, verification, telemetry | Batched/off-peak evals | PR-only changes; cannot modify Guardian/secrets/CI security |

### Placement in the delivery plan
- **Alpha 1.0 (current 20-day plan, unchanged scope):** foundations every new capability needs
  (memory, router, tools, planning, verification, agents, research v0) plus
  `knowledge_graph.explorer` v0 (planned for Day 17; Day 17 delivered the discovery engine v0
  instead, and the knowledge graph is not yet scheduled).
- **Beta (P1):** personality engine, research workspace, full knowledge-graph explorer.
- **v1.x (P2):** proactive engine, advanced vision, natural voice, interactive 3D explanations,
  digital laboratory, project autopilot, learning engine.
- **v2 (P3):** hand gesture control, universal interface (needs per-OS desktop adapters; most
  valuable on Windows/macOS/Linux desktops rather than ChromeOS).

All long-term capabilities (simulation, Earth digital twin, engineering, programming,
discovery, evolution, integrations, cross-platform release) remain in the roadmap unchanged.
