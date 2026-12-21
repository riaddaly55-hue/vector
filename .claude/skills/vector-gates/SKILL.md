---
name: vector-gates
description: Exact commands for the V.E.C.T.O.R. quality gates (lint, types, import boundaries, tests, frontend build, secret scan), quick or full. Use before every commit that will be pushed, or when asked to verify a change.
---

# V.E.C.T.O.R. quality gates

These mirror `.github/workflows/ci.yml`. CI is the final judge; run locally first so a push is
not wasted on a red build.

## Quick (only what the change touched)

Backend Python changed:
```bash
cd backend
uv run ruff check src tests && uv run ruff format --check src tests
uv run mypy
uv run lint-imports
uv run pytest -q tests/test_<area>.py        # the tests for the changed area
```

Frontend changed:
```bash
cd frontend
pnpm typecheck && pnpm test
```

Always:
```bash
python3 scripts/scan_secrets.py
```

## Full (before pushing a milestone)

```bash
cd backend && uv run ruff check src tests && uv run ruff format --check src tests \
  && uv run mypy && uv run lint-imports && uv run pytest -q
cd ../frontend && pnpm typecheck && pnpm test && pnpm build
cd .. && python3 scripts/scan_secrets.py
```

Scientific, simulation and engineering tests need the extras:
```bash
cd backend && uv sync --extra scientific --extra vault
uv run pytest -q tests/test_scientific.py tests/test_scientific_ops.py tests/test_simulation.py \
  tests/test_engineering.py tests/test_missions.py tests/test_missions_team.py \
  tests/test_missions_restart.py tests/test_vault.py
```

The full backend suite is slow on a CPU-only container: start it in the background and keep
working, then read the summary line.

## Live try e2e (Gemini quota)

- Every push: the smoke run only (3 missions plus the approval pause/resume), from `frontend/`
  with the try server running: `SMOKE=1 node ../scripts/e2e/try_e2e.cjs <url> <token-file> <out>`.
- The full try e2e and the held-out acceptance run happen only at milestone ends.
- The e2e blocks a push only on CODE failures. If the only failures are external (Gemini 429/503,
  OpenAlex 429) and all gates and CI pass, push and say so in the report.

## Reporting

- Quote the exact summary lines (e.g. `1499 passed, 6 skipped`). Never round or infer.
- A gate that could not run is `NOT RUN: <reason>`, never a pass.
- After pushing, confirm CI: `gh run list -L 3` then `gh run view <id>`; a push is done only
  when CI is green.
