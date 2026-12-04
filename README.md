# V.E.C.T.O.R.

**Visionary Engine for Computational Theory, Operations & Research** — a personal, modular,
local-first and cloud-enabled AI platform for scientific research, engineering, computation
and controlled autonomous workflows. *Think beyond the known.*

> **Status: pre-alpha (Day 1 foundation).** What is actually built is tracked in
> [`capabilities.yaml`](backend/src/vector/config/capabilities.yaml) (maturity M0–M5) and shown
> live in the HUD. A documented feature is not an implemented feature.

## What works today
- Configuration profiles (`edge-lite`, `edge-offline`, `hybrid`, `cloud-full`, `portable`)
- Kernel: event bus, hardware profiler, capability registry, redacting logger
- **Guardian**: fail-closed policy engine (risk R0–R5, autonomy L0–L3, workspace scoping),
  single-use approvals, hash-chained append-only audit log
- Gateway: token-protected REST + WebSocket API with host/origin checks
- HUD (React + three.js): dashboard reconstructed from the reference design with a real-time 3D
  Energy Core, all 13 design-sheet screens on real data, AR/EN with full RTL mirroring
  ([fidelity report](docs/design/hud-fidelity.md))
- Core v0 and HUD conversation: routed, streamed, verified chat with honest no-model notices
  ([core](docs/core.md), [HUD conversation](docs/hud-conversation.md))
- **Reasoning Engine v0**: structured, persisted problem analysis with provenance labels and
  rule checks ([reasoning](docs/reasoning.md)). Tested offline with mock providers only; no real
  model has been called yet.
- **Planning Engine v0**: reasoning-fed, validated task graphs (plan DAG) with versioned review,
  edits and approval bound to an exact version and digest ([planning](docs/planning.md)). Plans
  are proposals: nothing is executed, and approval grants no permission. Offline-tested only.
- **Memory & Knowledge Engine v0**: short-term, long-term, project, semantic and episodic memory
  with provenance, rule-based Arabic/English extraction, lexical retrieval, conflict handling
  and user-controlled, auditable deletion ([memory](docs/memory.md)). No embedding model:
  semantic vector search is reported as unavailable. Offline-tested only.
- **Multi-Agent Intelligence Network v0**: a registry of nine versioned agents and a
  Coordinator that selects only the specialists an objective needs, runs them in dependency
  order with bounded concurrency, has a Verification agent review the results and reports
  disagreements instead of merging them ([agents](docs/agents.md)). Agents only propose; no
  tool or action runs. Offline-tested with deterministic agents; no specialist competence is
  claimed.
- **Tools Ecosystem v0**: a validated, versioned tool registry and one Guardian-mediated
  pipeline for workspace file tools, SSRF-hardened web reading and bounded document extraction
  (TXT, Markdown, CSV, DOCX, PDF). Every output is marked untrusted and taints later
  actions automatically; approvals are tied to the exact call and survive a restart
  ([tools](docs/tools.md)). No shell or OS commands. Offline-tested against a local mock web
  server only.
- **Research Engine v0**: a traceable research workflow (understanding, scope, discovery,
  acquisition, evidence extraction and classification, comparison, contradictions, gaps,
  labelled hypotheses, cited report, traceability check) with every stage persisted
  ([research](docs/research.md)). Sources come from uploads, earlier project sources and, when
  the owner enables them, free key-less OpenAlex/arXiv search or a self-hosted SearXNG; every
  retrieval needs the user's approval. Offline-tested with synthetic fixtures only: no real
  research has been conducted with it.
- `vector doctor` environment checks

## Quick start (ChromeOS Linux / Debian / macOS)
```bash
./scripts/setup.sh
```
```bash
cd backend && uv run vector serve
```
Open the printed `http://localhost:8765/#token=…` link in Chrome.

## Documentation
- [Development guide](docs/development.md)
- [Architecture](docs/architecture/VECTOR_Architecture_v0.1.md) · [ADRs](docs/adr/README.md)
- [Guardian security model](docs/security/guardian.md)
- [Roadmap & progress](docs/roadmap.md)
- [Online preview (Codespaces)](docs/preview.md)
- [Core](docs/core.md) · [Reasoning Engine](docs/reasoning.md) · [Planning Engine](docs/planning.md) · [Memory](docs/memory.md) · [Agents](docs/agents.md) · [Tools](docs/tools.md) · [Research](docs/research.md) · [HUD conversation](docs/hud-conversation.md)
