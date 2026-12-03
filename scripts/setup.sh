#!/usr/bin/env bash
# V.E.C.T.O.R. development setup for ChromeOS Linux (Crostini) / Debian / Ubuntu / macOS.
# Non-destructive: installs into the repo (.venv, node_modules) and the user's data dir.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

echo "==> Checking tools"
if ! command -v uv >/dev/null 2>&1; then
  echo "uv not found. Install it (one-time, user-level):"
  echo "  curl -LsSf https://astral.sh/uv/install.sh | sh"
  exit 1
fi
if ! command -v node >/dev/null 2>&1; then
  echo "Node.js >= 20 not found. On Crostini: install Node 22 LTS (e.g. via nvm), then: corepack enable"
  exit 1
fi
if ! command -v pnpm >/dev/null 2>&1; then
  echo "pnpm not found. Run: corepack enable && corepack prepare pnpm@10 --activate"
  exit 1
fi

echo "==> Backend (Python 3.12 managed by uv)"
(cd backend && uv sync)

echo "==> Frontend"
(cd frontend && pnpm install --frozen-lockfile && pnpm build)

echo "==> Doctor"
(cd backend && uv run vector doctor)

cat <<'MSG'

Setup complete. Start V.E.C.T.O.R. with:
  cd backend && uv run vector serve
Then open the printed http://localhost:8765/#token=... link in ChromeOS Chrome.
MSG
