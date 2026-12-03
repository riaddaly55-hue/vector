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
