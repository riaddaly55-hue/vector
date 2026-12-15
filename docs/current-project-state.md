# Current project state (audit of 2026-12-09)

All facts below were read from the repository or produced by running its gates in this session. Nothing is
inferred from plans or interfaces. The capability registry
(`backend/src/vector/config/capabilities.yaml`) is the source of truth for maturity; this document adds code
paths, test evidence and the gaps against the owner's directive of 2026-12-09.

> **Update (Phase C Day 1, 2026-12-10).** This audit is a dated snapshot and is kept as it was. Since then:
> - The official Orb replaced the cyan Energy Core, its pedestal, floor and beams (`frontend/src/orb/`).
> - The app opens on an idle home screen (the Orb, the clock and the date on pure black). The dashboard opens on
>   demand.
> - The visual gates V-1 to V-3 pass on the development machine.
> - Registry: `hud.orb_identity` and `hud.home` are new at M2, and `hud.energy_core` is re-scoped to the state
>   machine at M2. Counts: 19 × M3, 24 × M2, 30 × M1 (73).
> - Frontend tests: 85.
>
> Rows changed by Day 1 are marked *Day 1* below. Evidence:
> [`verification/phase-c-day-1.md`](verification/phase-c-day-1.md).
>
> **Update (Phase C Day 1.1, 2026-12-10).** The whole interface now uses the V.E.C.T.O.R. design system
> ([`design/vector-design-system.md`](design/vector-design-system.md)): pure black, a gold/orange accent, and
> white and neutral grey type. This covers:
> - the rail, the top bar, the panels and the command bar;
> - the dock, the dialogs and the chat;
> - the 13 workspace windows.
>
> No cyan, teal, blue, violet or green remains in the interface source (`frontend/src` outside the tests), which gate B-0 (`brand.test.ts`) enforces.
> The renderings pass B-1 and B-3. Frontend tests: 95. Rows changed by Day 1.1 are marked *Day 1.1*.
> Evidence: [`verification/phase-c-day-1.1-rebrand.md`](verification/phase-c-day-1.1-rebrand.md).
>
> **Update (Phase C Day 2, 2026-12-11).** The interface has one motion system
> ([`design/vector-motion-system.md`](design/vector-motion-system.md)):
> - The Orb lives by light moving through its fixed circuitry. Its shape, colours and structure are the art's
>   in every captured frame, and reduced motion shows the exact art.
> - One motion controller (`frontend/src/motion/controller.ts`) turns the system's activity into the Orb's
>   state and impulses. Motion tokens and a Web Animations wrapper drive every interface animation; no
>   package was added.
> - The five-stage wake, reversible workspace transitions and typed navigation commands ("Vector, open
>   Research") open the workspaces from the home screen and return to it.
> - Adaptive quality tiers; render loops pause when hidden and are counted; reduced motion keeps every function.
> - Gates M-1 and M-2 fail as defined (they measure texture motion, which the identity rules forbid), M-3
>   waits for the owner, and M-4 passes. All performance figures come from SwiftShader, not the Chromebook.
> - Registry: `hud.orb_motion` and `hud.workspaces` are new at M2. Counts: 19 × M3, 26 × M2, 30 × M1 (75).
> - Frontend tests: 128.
>
> Rows changed by Day 2 are marked *Day 2*. Evidence:
> [`verification/phase-c-day-2-motion.md`](verification/phase-c-day-2-motion.md).
>
> **Update (Phase C Day 2.1, 2026-12-11): motion fidelity refinement.**
> - The Orb now moves its own structure, as the reference clip does. Six image-derived layers of the official
>   art are moved by fields fitted to the clip's optical flow. The burst whips the outer ribs with 8.8 % uniform
>   growth. Every cycle and burst ends on the exact art, and no geometry is generated.
> - Gates M-1 and M-2 pass with the clip's own scripts; M-3 waits for the owner, and M-4 passes. Day 3 waits
>   for the owner's review.
> - Frontend tests: 132. Backend: unchanged except the registry text of `hud.orb_motion`.
>
> Rows changed by Day 2.1 are marked *Day 2.1*. Evidence:
> [`verification/phase-c-day-2-1-motion-fidelity.md`](verification/phase-c-day-2-1-motion-fidelity.md).
>
> **Update (Phase C Day 3, 2026-12-13): voice intelligence foundation.**
> - `vector.voice` adds local voice on top of the existing Core. Spoken turns go through `core.handle`, the same
>   Guardian, routing and memory path as typed chat.
> - Supertonic 3 style M3 is the only voice, with no fallback. faster-whisper small does recognition, with
>   large-v3-turbo as an optional Arabic recognizer. Silero VAD endpoints speech, and Whisper base spots wake
>   phrases.
> - Barge-in, sentence-streamed replies and an explicit-consent microphone with a lit indicator, mute and stop.
> - Measured on real audio in the development container: English WER 0.064, MSA 0.25, Egyptian 0.62.
>   Voice's own latency share is 2.7–4.2 s, first M3 audio 0.6 s, 0 playback underruns.
> - A-1 is pending, and A-2 failed in one of two runs. The Chromebook is not measured, and no physical microphone
>   was available.
> - A pre-existing shutdown hang (events WebSocket) was found and fixed.
> - Registry: `voice.layer` and `voice.conversation` are M2. Counts: 19 × M3, 28 × M2, 28 × M1 (75).
> - Backend tests in CI: 949 passed, 112 skipped (the five local real-model voice tests are among the skips).
>
> Rows changed by Day 3 are marked *Day 3*. Evidence:
> [`verification/phase-c-day-3-voice.md`](verification/phase-c-day-3-voice.md).
>
> **Update (Phase C Day 4, 2026-12-13): Reality Engine v0.**
> - `vector.reality` is a pure-Python, renderer-independent engine: a versioned scene document with parameter
>   provenance and a SHA-256 digest, validated meshes from exact involute gear profiles, PBR appearance kept
>   apart from engineering data, a closed-form kinematics solver and a solver registry in which only rigid
>   gear-train kinematics is implemented (ADR-0025, [`reality-engine.md`](reality-engine.md)).
> - Six tools under the new R0 capability `reality.modeling`, migration `0018_reality`, REST under
>   `/api/v1/reality`. Core builds a gear assembly from an EN/AR sentence with a deterministic parser, asks
>   for the module instead of inventing it, and calls the tool path, so Guardian decides and audits.
> - A lazy-loaded three.js modelling workspace, opened from the command bar or by a Core-built scene. The Orb
>   and the idle home screen are unchanged, and the home bundle carries no three.js.
> - Browser e2e against the real gateway: 16/16. Frame rates were measured only under software WebGL
>   (about 3 fps at 2× scale); no GPU or Chromebook measurement exists yet.
> - Registry: new `reality.engine` at M2. Counts: 19 × M3, 29 × M2, 28 × M1 (76).
>
> Evidence: [`verification/phase-c-day-4-reality.md`](verification/phase-c-day-4-reality.md).
>
> **Update (Phase C Day 5, 2026-12-13): Spatial Intelligence v0.**
> - The camera, object detection (EfficientDet-Lite0), hand landmarks (MediaPipe) and English/Arabic OCR
>   (tesseract.js) all run in the browser, only after consent and with a visible indicator.
>   - Only structured observations reach the gateway; they are held in memory for 10 minutes.
>   - The permissions policy is now `camera=(self)` (ADR-0026, [`spatial-intelligence.md`](spatial-intelligence.md)).
> - Gestures: five poses plus swipes, off/armed/active modes, and an allow-list of safe UI actions with no
>   path to tools or approvals.
> - Core answers "observe my environment" from an observation, and later prompts carry it as a data block.
> - Measured on COCO and HaGRID subsets and in a browser e2e with a fake camera playing recorded photos
>   (38/38). No physical camera or Chromebook measurement exists yet.
> - MediaPipe's built-in usage logger was found and removed from the bundle.
> - Registry: `tools.vision`, `perception.vision_advanced` and `interaction.gestures` are M2. Counts:
>   19 × M3, 32 × M2, 25 × M1 (76).
>
> Evidence: [`verification/phase-c-day-5-spatial.md`](verification/phase-c-day-5-spatial.md).
>
> **Update (master acceleration wave 1, 2026-12-14): Mission Engine v0.**
> - `vector.missions` compiles an objective into bound steps using one of two deterministic templates
>   (gear train, concept investigation). Each step is owned by an agent (or by the user, for stated
>   values) and runs through the tool service and Guardian.
> - Network steps pause for approval. Acceptance checks and cross-checks between engines decide the
>   outcome. Events are persisted (migration 0019).
> - Missions can be started from a missions workspace or from the conversation (ADR-0027,
>   [`missions.md`](missions.md)).
> - The agents can now execute tools as step owners:
>   - research: `web.search_scholarly`
>   - mathematics: `science.evaluate_model`
>   - engineering: `reality.simulate`, `reality.inspect` and `reality.state`
> - Browser run in the real app: 23/23, including live OpenAlex after approval. No language model is
>   involved.
> - Registry: `core.execution` M1 → M2. Counts: 19 × M3, 33 × M2, 24 × M1 (76).
>
> Evidence: [`verification/master-wave1-missions.md`](verification/master-wave1-missions.md).
>
> **Update (2026-12-14, later): collaboration engine, restart safety, memory export.**
> - Wave 1 added a dynamic planner (local 4B model; valid plans in runs 10 and 12 only), a hybrid
>   binder and per-call Guardian approval for every model call.
> - The Mission Engine runs multi-agent missions: handoffs, a task graph, output contracts,
>   verification gates, refusal propagation, at most 3 attempts per transient error, and a Coordinator
>   consolidation. A browser demo with 4 agents, 3 engines and the local model passed 17/17
>   ([`verification/wave1-collaboration.md`](verification/wave1-collaboration.md)). The plan in that
>   demo is a template, not model-planned.
> - An approval that expires is reported as `approval_expired`, never as the owner's refusal.
>   Expiry and reload are audited.
> - After a gateway restart, missions waiting on approval keep waiting; runs cut off mid-step are
>   reported `failed` with code `interrupted` and audited.
> - `GET /memory/export`: owner-only, audited, never includes deleted records.
> - Final-vision traceability: [`vision/final-vision-traceability.md`](vision/final-vision-traceability.md).
>   Next actions and blockers: [`next-actions.md`](next-actions.md).
>
> **Update (2026-12-15): semantic memory, secrets vault, durable jobs.**
> - Semantic memory retrieval with a pinned local multilingual embedding model and a SQLite vector
>   index (ADR-0029). `memory.retrieval` is M2.
> - Encrypted secrets vault with its master key in the OS keyring (ADR-0030). `guardian.secrets` is M2.
>   It has not been verified against a real keyring.
> - Durable SQLite job queue (`vector.jobs`, migration 0020, ADR-0031). Every mission run is a job.
>   After a restart, a mission that was cut off is `interrupted`, not `failed`. Steps that never ran
>   wait for the owner to resume or cancel, and an idempotent read-only step that was running is
>   re-run on resume. This was verified with a gateway killed by SIGKILL. `kernel.queue` is M2.
>   Rows 1 and 14 and gap rows 8 and 12 below are superseded.
> - Registry counts: 19 × M3, 36 × M2, 21 × M1.
>
> **Update (2026-12-15, later): chat latency and quality, results in memory, more durable work.**
> - Live Core chat with the local 4B model (`verification/core-chat-local-model.md`). Hidden
>   reasoning is now off for ordinary chat on models that declare `thinking_switch`.
>   - Median answer time: 3.7 s with it off, 25.0 s with it on.
>   - Fixed 8-question EN/AR set: 7/8 pass the checks either way.
>   - Reading the answers found Arabic fabrications and errors, so answer correctness and Arabic
>     quality remain open gaps.
> - Memory: owner-chosen computations, simulations and concept investigations are kept as system
>   records. Reasoning conclusions stay unconfirmed candidates linked to their `ReasoningRecord`.
> - Durable jobs now also cover:
>   - research runs (`research.run`, one per research, optional background mode, interrupted on
>     shutdown);
>   - the memory index sync (a gateway `Worker` job).
>
>   Simulations stay bounded sandboxed tool executions (120 s cap).
> - No registry level changed. The frontend has no research workspace yet.

## 1. Repository snapshot

| Item | Value |
|---|---|
| Branch | `claude/clever-fermi-cvtjzg` (remote branches: `main`, `claude/clever-fermi-cvtjzg`) |
| HEAD | `3857707cf036eeb0e385a497cdd7361b15b4d5be`, "Day 21: record CI results in the geometry verification" (41 commits) |
| Remote sync | 0 ahead and 0 behind `origin/claude/clever-fermi-cvtjzg` at audit time |
| Working tree | Clean at audit time; this document and the Phase B docs are the only additions |
| Last CI | Run 47677867947 on `3857707`: Backend 3.12, Backend 3.13, Scientific extras, Frontend and Security all passed |
| Size | Backend: 85,727 lines of Python in `backend/src`. Frontend: 7,016 lines of TS/TSX, excluding tests. |

## 2. Test and gate evidence (run in this session)

| Gate | Result |
|---|---|
| Backend tests | **1021 passed**, 1 warning, 453 s. Coverage **89 %** (36,437 statements, 2,994 missed). There are 33 test files; the largest are `test_proxy.py` (93), `test_scientific_ops.py` (79), `test_scientific.py` (64) and `test_core.py` (45). |
| Frontend tests (vitest) | **65 passed** in 3 files (`app.test.tsx`, `chat.test.tsx`, `client.test.ts`). *Day 1:* 85 in 5 files (adds `orb.test.ts`, `device.test.ts`). |
| `pnpm typecheck` | Pass |
| `pnpm build` | Pass. `index` 287.75 kB (89.80 kB gzip); lazy `coreRenderer` 513.47 kB (131.77 kB gzip); CSS 51.63 kB |
| ruff check, ruff format, mypy, lint-imports (Day 21 commit) | Clean; mypy found no issues in 278 source files; 24 import contracts kept |
| Secret scan (`scripts/scan_secrets.py`) | 0 findings in 569 files (Day 21) |

## 3. Architecture

- **Backend.** A modular monolith with hexagonal ports and adapters (ADR-0001). Python with FastAPI, bound to loopback only, behind a local API token with host and origin checks (ADR-0014). SQLite WAL persistence with versioned migrations (ADR-0015). Guardian-first policy enforcement, with an approval queue and a hash-chained audit log (ADR-0008).
- **Packages** (`backend/src/vector/`): `kernel`, `persistence`, `providers`, `router`, `core`, `reasoning`, `planning`, `memory`, `agents`, `tools`, `research`, `scientific`, `simulation`, `engineering`, `concepts`, `design`, `geometry`, `programming`, `discovery`, `guardian`, `api`.
- **Frontend.** React 18.3.1 and TypeScript 5.6, built with Vite 6 and tested with Vitest 3; pnpm 10.28.
  - **Rendering:** three.js 0.170 used imperatively, with custom GLSL, lazy-loaded.
  - **HUD:** 13 secondary screens (`ScreenHost`), panels, a conversation drawer, AR/EN with RTL, and a chat store over WebSocket.
  - **Dev pages:** `core-lab`, `core-gallery`, `core-perf`, `sheet-qa`. *Day 1:* only `sheet-qa` remains; the three core pages were deleted with the cyan renderer.
- **Visual QA tooling** (`scripts/visual_qa/`): deterministic capture (`canonical.cjs`, `shot.cjs`), region metrics (`compare.py`: MAE, SSIM, edge F1), sheet comparison, RTL and performance probes, and type and icon fitting. It is reusable for the new interface (`docs/immersive-interface-spec.md` §5).

## 4. Capability classification

**Mapping** from the registry's M-levels to the directive's classes:
- M1 (or M0) → **Not implemented**: design only.
- M2 → **Incomplete**: a tested V0 exists, but the full capability does not.
- M3 → **Implemented + Tested**: complete for its V0 scope and tested in CI.

Nothing is **Verified** (M4 needs the reference Chromebook), **Validated** (no real-world validation has been
done) or **Production-ready** (M5).

**Counts:** 20 × M3, 21 × M2, 30 × M1, 0 × M4, 0 × M5 (71 capabilities). Test files are in `backend/tests/`,
or in `frontend/src/test/` for `.tsx`/`.ts` files.

| Phase | Capability | Registry | Classification | Code | Tests |
|---|---|---|---|---|---|
| 1 | `api.gateway` HTTP/WebSocket gateway | M3 | Implemented + tested in CI (not verified on the Chromebook) | `vector/api/app.py`<br>`vector/api/chat.py` | `test_api.py`, `test_chat_ws.py` |
| 1 | `hud.conversation` HUD conversation (command bar, streaming, history) | M3 | Implemented + tested in CI (not verified on the Chromebook) | `frontend/chat/`<br>`frontend/components/chat/` | `chat.test.tsx`, `client.test.ts` |
| 1 | `hud.energy_core` Energy Core (WebGL orb, state machine, tiers) | M3 | Implemented + tested in CI (not verified on the Chromebook). *Day 1:* re-scoped to the state machine, M2; the Orb is the new `hud.orb_identity` (M2), and the home screen is the new `hud.home` (M2). | `frontend/components/core/` (*Day 1:* deleted; `frontend/src/orb/`, `components/home/`) | `app.test.tsx` (*Day 1:* also `orb.test.ts`) |
| 1 | `hud.shell` HUD shell & dashboard panels | M3 | Implemented + tested in CI (not verified on the Chromebook) | `frontend/components/shell/`<br>`frontend/components/panels/`<br>`frontend/components/screens/` | `app.test.tsx` |
| 1 | `kernel.capabilities` Capability maturity registry | M3 | Implemented + tested in CI (not verified on the Chromebook) | `vector/kernel/capabilities.py` | `test_kernel.py` |
| 1 | `kernel.config` Configuration & profiles | M3 | Implemented + tested in CI (not verified on the Chromebook) | `vector/kernel/config.py` | `test_config.py` |
| 1 | `kernel.events` Typed event bus | M3 | Implemented + tested in CI (not verified on the Chromebook) | `vector/kernel/events.py` | `test_kernel.py` |
| 1 | `kernel.hardware` Hardware profiler & recommendations | M3 | Implemented + tested in CI (not verified on the Chromebook) | `vector/kernel/hardware.py` | `test_kernel.py` |
| 1 | `kernel.logging` Structured logging with redaction | M3 | Implemented + tested in CI (not verified on the Chromebook) | `vector/kernel/logging.py`<br>`vector/kernel/redaction.py` | `test_kernel.py` |
| 1 | `kernel.persistence` Relational persistence (SQLite WAL, migrations, conversations, messages, projects) | M3 | Implemented + tested in CI (not verified on the Chromebook) | `vector/persistence/` | `test_persistence.py` |
| 1 | `kernel.queue` Job queue port (local SQLite / cloud Celery) | M1 | Not implemented (design only) | — | — |
| 2 | `hud.i18n` Arabic/English UI with RTL | M3 | Implemented + tested in CI (not verified on the Chromebook) | `frontend/i18n/` | `app.test.tsx` |
| 2 | `identity.persona` Persona, tone, language preferences | M1 | Not implemented (design only) | — | — |
| 2 | `identity.personality_engine` Personality engine | M1 | Not implemented (design only) | — | — |
| 3 | `core.context` Context manager | M3 | Implemented + tested in CI (not verified on the Chromebook) | `vector/core/` | `test_core.py` |
| 3 | `core.execution` Execution engine | M1 | Not implemented (design only) | — | — |
| 3 | `core.planning` Planning engine (plan DAG) | M2 | Incomplete (started; tested parts in CI) | `vector/planning/` | `test_planning.py` |
| 3 | `core.reasoning` Reasoning engine | M2 | Incomplete (started; tested parts in CI) | `vector/reasoning/` | `test_reasoning.py`, `test_reasoning18.py` |
| 3 | `core.understanding` Input understanding -> Objective | M3 | Implemented + tested in CI (not verified on the Chromebook) | `vector/core/` | `test_core.py` |
| 3 | `core.verification` Verification engine | M2 | Incomplete (started; tested parts in CI) | `vector/core/` | `test_core.py` |
| 4 | `router.providers` Provider adapters (Anthropic, Ollama, OpenAI-compatible) | M3 | Implemented + tested in CI (not verified on the Chromebook) | `vector/providers/` | `test_providers.py`, `test_providers_http.py`, `test_api_providers.py` |
| 4 | `router.registry` Model registry | M3 | Implemented + tested in CI (not verified on the Chromebook) | `vector/router/` | `test_router.py` |
| 4 | `router.routing` Routing, fallback, budget caps | M3 | Implemented + tested in CI (not verified on the Chromebook) | `vector/router/` | `test_router.py` |
| 5 | `hud.knowledge_graph` Knowledge graph visualisation | M2 | Incomplete (started; tested parts in CI) | `frontend/components/panels/KnowledgeGraphPanel.tsx` | `app.test.tsx` |
| 5 | `knowledge_graph.explorer` Interactive knowledge graph | M1 | Not implemented (design only) | — | — |
| 5 | `memory.knowledge_graph` Knowledge graph | M1 | Not implemented (design only) | — | — |
| 5 | `memory.retrieval` Hybrid retrieval (FTS5 + sqlite-vec) | M1 | Not implemented (design only) | — | — |
| 5 | `memory.short_long` Short/long-term & project memory | M2 | Incomplete (started; tested parts in CI) | `vector/memory/` | `test_memory.py` |
| 6 | `agents.roster` Specialist agents | M2 | Incomplete (started; tested parts in CI) | `vector/agents/` | `test_agents.py` |
| 6 | `agents.runtime` Agent runtime & task board | M2 | Incomplete (started; tested parts in CI) | `vector/agents/` | `test_agents.py` |
| 6 | `autopilot.project` Project autopilot | M1 | Not implemented (design only) | — | — |
| 6 | `hud.proactive` Proactive intelligence | M1 | Not implemented (design only) | `frontend/components/screens/system.tsx` | — |
| 6 | `proactive.engine` Proactive intelligence engine | M1 | Not implemented (design only) | — | — |
| 7 | `perception.vision_advanced` Advanced multimodal vision *Day 5* | M2 | Incomplete (started; tested parts in CI) | `vector/perception/`<br>`vector/core/perception.py` | `test_perception.py`, `test_perception_integration.py` |
| 7 | `tools.files` Scoped file tools | M2 | Incomplete (started; tested parts in CI) | `vector/tools/files.py` | `test_tools.py` |
| 7 | `tools.mcp` MCP interoperability | M1 | Not implemented (design only) | — | — |
| 7 | `tools.registry` Tool registry | M2 | Incomplete (started; tested parts in CI) | `vector/tools/registry.py`<br>`vector/tools/service.py` | `test_tools.py` |
| 7 | `tools.system` System integration tools | M1 | Not implemented (design only) | — | — |
| 7 | `tools.vision` Vision / OCR *Day 5* | M2 | Incomplete (started; tested parts in CI) | `vector/tools/perception.py`<br>`frontend/src/perception/` | `test_perception_integration.py`, `perception.test.ts` |
| 7 | `tools.web` Web tools | M2 | Incomplete (started; tested parts in CI) | `vector/tools/web.py`<br>`vector/tools/net.py`<br>`vector/tools/proxy.py` | `test_tools.py`, `test_proxy.py`, `test_research_tools.py` |
| 8 | `research.engine` Research engine | M2 | Incomplete (started; tested parts in CI) | `vector/research/` | `test_research.py`, `test_research_quality.py`, `test_research_tools.py` |
| 8 | `research.workspace` Research workspace | M1 | Not implemented (design only) | — | — |
| 9 | `scicomp.engine` Scientific computing engine | M2 | Incomplete (started; tested parts in CI) | `vector/scientific/` | `test_scientific.py`, `test_scientific_ops.py` |
| 10 | `explain.interactive3d` Interactive 3D explanations | M1 | Not implemented (design only) | — | — |
| 10 | `hud.explain3d` 3D interactive explanation | M1 | Not implemented (design only) | `frontend/components/screens/system.tsx` | — |
| 10 | `lab.digital` Digital laboratory | M1 | Not implemented (design only) | — | — |
| 10 | `simulation.earth_twin` Earth digital twin (federated, T1-T5) | M1 | Not implemented (design only) | — | — |
| 10 | `simulation.engine` Simulation engine | M2 | Incomplete (started; tested parts in CI) | `vector/simulation/` | `test_simulation.py` |
| 11 | `engineering.intelligence` Engineering intelligence & invention pipelines | M2 | Incomplete (started; tested parts in CI) | `vector/engineering/` | `test_engineering.py` |
| 12 | `concepts.engine` Concept-to-Reality engine | M2 | Incomplete (started; tested parts in CI) | `vector/concepts/` | `test_concepts19.py`, `test_concepts191.py` |
| 12 | `design.engine` Parametric engineering design and optimization engine | M2 | Incomplete (started; tested parts in CI) | `vector/design/` | `test_design20.py` |
| 12 | `geometry.engine` Geometry and CAD intelligence (visualisation-grade geometric modelling) | M2 | Incomplete (started; tested parts in CI) | `vector/geometry/` | `test_geometry21.py` |
| 12 | `reality.engine` Reality Engine (parametric modelling, assemblies, kinematics, 3D workspace) *Day 4* | M2 | Incomplete (started; tested parts in CI) | `vector/reality/`<br>`frontend/src/reality/` | `test_reality.py`, `test_reality_integration.py`, `reality.test.ts` |
| 12 | `programming.intelligence` Programming intelligence | M2 | Incomplete (started; tested parts in CI) | `vector/programming/` | `test_programming.py` |
| 13 | `discovery.engine` Discovery engine | M2 | Incomplete (started; tested parts in CI) | `vector/discovery/` | `test_discovery.py` |
| 14 | `guardian.api_auth` Local API token auth, host & origin checks | M3 | Implemented + tested in CI (not verified on the Chromebook) | `vector/api/auth.py`<br>`vector/api/security.py` | `test_api.py`, `test_guardian.py` |
| 14 | `guardian.approvals` Approval queue (single-use, request-bound) | M3 | Implemented + tested in CI (not verified on the Chromebook) | `vector/guardian/approvals.py` | `test_guardian.py` |
| 14 | `guardian.audit` Hash-chained append-only audit log | M3 | Implemented + tested in CI (not verified on the Chromebook) | `vector/guardian/audit.py` | `test_guardian.py` |
| 14 | `guardian.policy` Guardian policy enforcement point | M3 | Implemented + tested in CI (not verified on the Chromebook) | `vector/guardian/policy.py`<br>`vector/guardian/guardian.py` | `test_guardian.py` |
| 14 | `guardian.sandbox` Code execution sandbox | M1 | Not implemented (design only) | — | — |
| 14 | `guardian.secrets` Encrypted secrets vault | M1 | Not implemented (design only) | — | — |
| 14 | `guardian.taint` Untrusted-content taint propagation | M2 | Incomplete (started; tested parts in CI) | `vector/tools/trust.py`<br>`vector/guardian/policy.py` | `test_tools.py`, `test_guardian.py` |
| 15 | `evolution.engine` Evolution engine (PR-only) | M1 | Not implemented (design only) | — | — |
| 15 | `learning.engine` Learning and improvement engine | M1 | Not implemented (design only) | — | — |
| 16 | `kernel.sync` Local-first sync engine | M2 | Incomplete (started; tested parts in CI) | `vector/persistence/hlc.py` | `test_persistence.py` |
| 16 | `runtime.hybrid` Local/cloud/hybrid placement | M1 | Not implemented (design only) | — | — |
| 17 | `interaction.gestures` Hand gesture control *Day 5* | M2 | Incomplete (prototype; tested parts in CI) | `frontend/src/perception/gestures.ts`<br>`frontend/src/perception/actions.ts` | `perception.test.ts` |
| 17 | `voice.conversation` Natural voice interaction | M1 | Not implemented (design only). *Day 3: M2; spoken turns through Core, VAD endpointing, barge-in, wake mode, streamed replies.* | `vector/voice/session.py`<br>`vector/api/voice.py`<br>`frontend/src/voice/` | `test_voice.py`, `voice.test.tsx`, `voice_e2e.cjs` |
| 17 | `voice.layer` Voice (STT, TTS, wake word, AR/EN) | M1 | Not implemented (design only). *Day 3: M2; Supertonic 3 M3, faster-whisper, Silero VAD, wake spotter; real-audio measured, not on the Chromebook.* | `vector/voice/` | `test_voice.py`, `test_voice_models.py` (local) |
| 18 | `integrations.adapters` External integrations | M1 | Not implemented (design only) | — | — |
| 18 | `interface.universal` Universal interface | M1 | Not implemented (design only) | — | — |
| 19 | `platform.cross` Cross-platform shells & portable bundle | M1 | Not implemented (design only) | — | — |

## 5. Renderer and audio findings

- **Energy Core renderer.** *Day 1: resolved; the official Orb replaced it (`frontend/src/orb/`).* `frontend/src/components/core/` drew a procedural cyan orb, a pedestal, a reflective floor, beams, haze, per-state motifs and a red alert/error tint. Every one of these conflicts with the new identity rules: one Orb, no pedestal, no recolouring, a static camera. The details are in `docs/orb-identity-and-motion-spec.md` §4. Its registry status (`hud.energy_core` M3) describes the superseded design.
- **Theme.** *Day 1.1: resolved. The design system replaced the cyan palette (`frontend/src/theme/`, `docs/design/vector-design-system.md`).* The HUD palette was cyan, matching the superseded references. The new references use an orange accent on black.
- **Audio.** **None.** The frontend has no `getUserMedia`, `AudioContext` or `speechSynthesis`, and the backend has no voice module. The only traces are the "speech" role names in `providers/capabilities.py` and `router/types.py`, and a disabled voice button in the HUD.
- **Camera.** None. The HTTP `permissions-policy` blocks the camera (`camera=()`) and allows the microphone for self (`vector/api/security.py:22`). *Day 5: `camera=(self)`; browser-local detection, OCR and gestures after explicit consent, with a visible indicator; only structured observations reach the gateway (ADR-0026, `docs/spatial-intelligence.md`).*

## 6. Gaps against the directive

| Directive part | Requirement | State | Where it is planned |
|---|---|---|---|
| 3–5 | One Orb from the official art; no pedestal; reference motion | **Not implemented.** The renderer shows a different, procedural orb with a pedestal. *Day 1: the Orb and no pedestal are done; motion is Day 2.* *Day 2: the Orb moves by light through its fixed circuitry, at the clip's measured flow speeds; identity holds in every captured frame. M-1 and M-2 fail as defined, and M-3 (the owner's comparison) is pending.* *Day 2.1: the art's own layers move by the clip's measured motion and return to the exact art; M-1 and M-2 pass; M-3 is pending.* | Orb spec; plan, Days 1–2 |
| 6 | Pixel-accurate interface with a comparison pipeline | Pipeline exists for the old references; new region spec not written. *Day 1: `compare_home.py`, `home_qa.sh` and `regions/home-idle.json`.* | Interface spec §5; Day 1 |
| 7 | Home screen with only the Orb, clock and date on black | **Not implemented.** The current home is the full dashboard. *Day 1: done (V-1).* | Interface spec §1; Day 1 |
| 8 | 16 workspaces, hidden by default | 13 screens exist (cyan). *Day 1.1: all 13 are restyled in the V.E.C.T.O.R. identity.* 8 workspaces have no UI; Smart Home and Productivity have no backend. *Day 2: the workspaces open on request (the wake sequence, typed commands) and close back to the home screen with reversible transitions.* | Interface spec §2; Days 2, 5, 6 |
| 9, 13 | Speech, gestures, camera, keyboard; permissions; indicators; opt-in biometrics | **Not implemented.** Keyboard only. *Day 2: the motion controller refuses voice and camera events unless their visible indicators are on; nothing requests a microphone or camera.* *Day 3: speech works with explicit consent, a lit indicator, mute and stop; gestures, camera and biometrics are not started.* | Voice integration §6; interface spec §3; Days 3–4 |
| 10 | Free JARVIS-inspired voice | **Researched, staged and measured; not integrated.** No voice is active. *Day 3: Supertonic 3 M3 integrated as the only voice; A-1 (the owner listens) pending.* | Voice research and integration docs; Days 3–4 |
| 11 | 3D stack evaluation | **Done; no install** | `docs/3d-technology-evaluation.md` |
| 12 | Orb zoom with progressive detail | Not implemented; limited honestly by the art's resolution. *Day 2: not started; carried forward.* | Orb spec §7; carried forward from Day 2 |
| 14 | Mobile companion | Not implemented; no capability registered | Feature registry F-14 (plan only) |
| 15 | Smart Home and Lifestyle (local-first, Matter) | Not implemented; not registered | Feature registry F-12, F-15 |
| 17 | Chromebook constraints | **Nothing has ever been measured on the reference Chromebook**, so no capability is M4 | Gates P-1 to P-3; needs the owner's device |

## 7. Defects, technical debt, security and performance

| # | Type | Finding | Evidence | Severity |
|---|---|---|---|---|
| 1 | Defect (against the new spec) | The Orb is procedural cyan with a pedestal, floor and red alert tint. *Day 1: fixed (V-2, V-3).* | `coreRenderer.ts:26-40,94`; `environment.ts` | P0 |
| 2 | Defect (against the new spec) | The home screen shows the full dashboard; nothing is hidden by default. *Day 1: fixed (V-1).* | `Shell.tsx` | P0 |
| 3 | Gap | No audio path at all (TTS, STT, mic indicator). *Day 3: fixed (`vector/voice/`, `frontend/src/voice/`).* | grep, §5 | P0 |
| 4 | Debt | Frontend tests are thin: 65 tests in 3 files for 7k lines, and most screens have no direct test. *Day 1: 85 in 5 files; most screens still have no direct test.* | `frontend/src/test/` | P1 |
| 5 | Debt | Visual-QA fitting scripts (`fit_core`, `fit_shade`, `core_design`) and dev pages are specific to the superseded cyan orb. *Day 1: deleted, and their checks retired explicitly.* | `scripts/visual_qa/`, `frontend/*.html` | P2 (retire after the new Orb passes its gates) |
| 6 | Performance | The home screen loads a 513 kB three.js chunk to draw what will become a single textured quad. *Day 1: fixed; no chunk contains three.js.* | build output | P1 (fixed by the raw WebGL2 Orb) |
| 7 | Performance | Unmeasured on the Celeron: FPS, RAM, startup and voice RTF | — | P0 for acceptance; needs the device |
| 8 | Security | No encrypted secrets vault (`guardian.secrets` M1). Provider keys would come from the environment or `.env`. | registry | P1 before any real key |
| 9 | Security | No code-execution sandbox (`guardian.sandbox` M1). Programming tools analyse statically and never execute. | registry; `docs/programming.md` | P2 (nothing executes today) |
| 10 | Security | The camera will need a `permissions-policy` change. It must arrive with consent, an indicator and a review. | `api/security.py:22` | P1 when the Vision workspace starts |
| 11 | Licensing | The repository has no LICENSE file. Optional voice engines are GPL-3.0 (piper-tts, espeak-ng); fine for private use, but obligations apply on distribution. | repository root; voice research §3 | P2 (decision for the owner) |
| 12 | Gap | No job queue (`kernel.queue` M1). Long tasks (research, simulation) run in request workers. | registry | P2 |
| 13 | Debt | `hud.energy_core` is recorded as M3 for a design the owner has now superseded. The registry should be updated when the new Orb lands. *Day 1: done (re-scoped, M2).* | registry | P1 (with Day 1) |
