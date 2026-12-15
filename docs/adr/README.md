# Architecture Decision Records

Status values: Proposed · **Accepted** · Superseded. Decisions below were accepted on
2026-12-03 when Day 1 execution started from the architecture assessment
(`docs/architecture/VECTOR_Architecture_v0.1.md`).

| ADR | Decision |
|---|---|
| [0001](0001-modular-monolith-hexagonal.md) | Modular monolith + workers, ports & adapters, event bus |
| [0002](0002-stack-python-react.md) | Python 3.12/uv/FastAPI; React/TS/Vite/pnpm |
| [0003](0003-local-job-queue.md) | SQLite-backed job queue locally; Redis+Celery in cloud profile |
| [0004](0004-local-vector-search.md) | sqlite-vec + FTS5 locally; pgvector in cloud; Qdrant optional |
| [0005](0005-agent-runtime-mcp.md) | Thin in-house agent runtime; MCP for tool interop |
| [0006](0006-hud-in-host-browser.md) | HUD served by backend, rendered in ChromeOS host Chrome; PWA first |
| [0007](0007-storage-layout.md) | Live DB/venv on internal disk; USB for models, packs, backups |
| [0008](0008-guardian-first.md) | Guardian enforcement point built in the foundation, before any tool |
| [0009](0009-status-ladders.md) | Maturity ladder M0–M5 and epistemic ladder E0–E6/U |
| [0010](0010-canonical-name.md) | Canonical name from the Master Specification |
| [0011](0011-federated-earth-twin.md) | Earth twin as federated orchestrator; FMI for coupling |
| [0012](0012-first-providers.md) | Anthropic + Ollama + OpenAI-compatible adapters first |
| [0013](0013-day1-defaults.md) | Day-1 defaults for non-critical open questions |
| [0014](0014-local-api-security.md) | Local API: token, host/origin allow-lists, loopback-only |
| [0015](0015-persistence-stdlib-sqlite.md) | Persistence on stdlib sqlite3 + portable-SQL migrations (amends §4.1) |
| [0016](0016-provider-layer-raw-http.md) | Provider layer on raw HTTPS (httpx), no vendor SDKs; Guardian-checked ModelClient |
| [0017](0017-rules-based-model-router.md) | Rules-based Model Router; evidenced capabilities; atomic budget reservations |
| [0018](0018-core-engine-v0.md) | Core v0: rules-based understanding, manifest-driven context, traceable task lifecycle, Router-only model access, integrity-only verification |
| [0019](0019-reasoning-engine-v0.md) | Reasoning Engine v0: rule stages 1-5, validated model stages 6-11, honest strategy status, provenance labels, no execution |
| [0020](0020-planning-engine-v0.md) | Planning Engine v0: reasoning-fed plan DAG, Guardian-derived permissions, version+digest-bound approval, no execution |
| [0021](0021-memory-engine-v0.md) | Memory Engine v0: five categories with provenance, rule-based extraction, conservative classification, lexical retrieval, explicit conflicts, user-controlled auditable deletion, privacy-gated context |
| [0022](0022-agent-network-v0.md) | Agent Network v0: registry as the only source of agent knowledge, versioned assignment/result protocol, Coordinator with bounded dependency-ordered execution, rule agents by default, model calls as `agent:<id>` through the Router and Guardian, disagreement reported never merged |
| [0023](0023-tools-ecosystem-v0.md) | Tools Ecosystem v0: validated versioned registry, one Guardian pipeline per call with approvals bound to exact arguments, automatic untrusted provenance and taint, workspace-confined file tools, SSRF-hardened stdlib web tools, bounded document extraction, agents propose only |
| [0024](0024-research-engine-v0.md) | Research Engine v0: separate traceable research package, persisted stage outputs, opt-in key-less discovery with explicit availability, network only as `agent:research` through Guardian, verbatim located evidence, user-only established facts, preserved contradictions, labelled hypotheses, citations only for retrieved sources, durable approvals and chat/upload trust segmentation |
| [0025](0025-reality-engine-v0.md) | Reality Engine v0: renderer-independent pure-Python scene, parametric geometry and validated meshes in the backend, exact closed-form kinematics with gear couplings, solver registry that never fakes a domain, R0 `reality.modeling` tools through Guardian, Core via an injected port, lazy-loaded three.js workspace, no new dependency |
| [0026](0026-spatial-intelligence-v0.md) | Spatial Intelligence v0: browser-local perception (MediaPipe objects and hands, tesseract OCR), own gesture classifier with a safe action registry, four-level spatial representation, Core perception port |
| [0027](0027-mission-engine-v0.md) | Mission Engine v0: pure library behind ports, every step as its owning agent through the tool service and Guardian, privilege and reference validation before execution, deterministic templates that ask instead of assuming, acceptance checks and cross-engine cross-checks, persisted events, missions workspace and Core launch |
| [0028](0028-dynamic-missions-real-model.md) | Dynamic missions planned by a real language model: plans validated before execution, hybrid binding, per-call Guardian approval of every model call |
| [0029](0029-semantic-memory-local-embeddings.md) | Semantic memory retrieval: pinned local multilingual embedding model, SQLite vector index behind the existing port, scope applied before similarity, vectors deleted with their memory |
| [0030](0030-secrets-vault-os-keyring.md) | Secrets vault: AES-256-GCM file, master key in the OS keyring, locked rather than re-keyed, environment first, owner-only audited REST and CLI |
| [0031](0031-durable-jobs-mission-recovery.md) | Durable SQLite job queue (leases, dedup, backoff, restart recovery); every mission run is a job; a cut-off mission becomes interrupted and waits for the owner to resume or cancel it |
| [0032](0032-knowledge-graph-projection.md) | Knowledge graph v0: a derived, rebuildable projection of research records; shared works and concepts link researches only within a project; every edge names its research and rule; Graph tab in the research workspace |
