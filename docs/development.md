# Development guide

## Layout
```
backend/   Python package `vector` (src/vector/{kernel,guardian,api}, cli, doctor) + tests
frontend/  React/TypeScript HUD (Vite)
docs/      architecture, ADRs, security, roadmap
scripts/   setup.sh, scan_secrets.py
.github/   CI, CODEOWNERS, templates, dependabot
```

## Prerequisites
- `uv` (manages Python 3.12 automatically)
- Node.js ≥ 20 with pnpm 10 (`corepack enable`)

### ChromeOS (Crostini) specifics
1. Settings → Developers → Linux: give the container **≥ 12 GB** disk.
2. Keep the repo and `.venv` on the internal Linux disk (ADR-0007). Use the USB drive for models,
   datasets and backups only.
3. Open the HUD in ChromeOS Chrome via `http://localhost:8765/#token=…` (port forwarding is automatic).
4. While developing the backend, use the production HUD build (`pnpm build`) instead of the Vite dev
   server to save ~300 MB of RAM.
5. Record your machine's numbers once: `uv run vector doctor --json > docs/hardware-report.json`
   (strip paths if you share it).

## Commands
| Task | Command |
|---|---|
| Install everything | `./scripts/setup.sh` |
| Run server (API + HUD) | `cd backend && uv run vector serve` |
| Environment check | `cd backend && uv run vector doctor` |
| Backend tests | `cd backend && uv run pytest` |
| Backend lint/format/types/layers | `uv run ruff check src tests && uv run ruff format --check src tests && uv run mypy && uv run lint-imports` |
| Frontend dev server | `cd frontend && pnpm dev` (proxies `/api` to :8765) |
| Frontend tests / build | `pnpm test` / `pnpm build` |
| Secret scan | `python3 scripts/scan_secrets.py` |

## Configuration
Precedence: CLI/explicit → `VECTOR_*` env vars → `.env` → profile YAML → defaults.
Key variables: `VECTOR_PROFILE`, `VECTOR_DATA_DIR`, `VECTOR_PORT`, `VECTOR_LOG_LEVEL`,
`VECTOR_LOG_JSON`, `VECTOR_WORKSPACE_ROOTS` (JSON list), `VECTOR_BUDGET_MONTHLY_USD`.
API keys are **not** configuration; they will live in the Guardian secrets vault (Day 4).

## Workflow
1. Branch from `main` (`feat/…`, `fix/…`).
2. Small commits, Conventional Commit messages.
3. Update `capabilities.yaml` honestly (M4 only after target-hardware verification).
4. Open a PR using the template; CI must be green; Guardian/security paths need owner review (CODEOWNERS).
5. Record significant decisions as a new ADR.

## Adding a side-effecting capability (rule)
Every operation that reads outside memory, writes, executes, or talks to the network must call
`Guardian.execute(actor, ActionRequest(...), operation)`. Never call the operation directly.
