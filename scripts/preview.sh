#!/usr/bin/env bash
# Start an observe-only V.E.C.T.O.R. preview (profile "preview").
# In GitHub Codespaces the forwarded port is PRIVATE by default: only your GitHub
# account can open it. Do not change the port visibility to Public.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export PATH="$HOME/.local/bin:$PATH"

export VECTOR_PROFILE=preview
export VECTOR_DATA_DIR="${VECTOR_DATA_DIR:-$HOME/.local/share/vector-preview}"
if [[ -n "${CODESPACE_NAME:-}" ]]; then
  export VECTOR_TRUST_CODESPACES_PROXY=true
fi

if [[ ! -f "$ROOT/frontend/dist/index.html" ]]; then
  echo "==> Building HUD"
  (cd "$ROOT/frontend" && pnpm install --frozen-lockfile && pnpm build)
fi

cd "$ROOT/backend"
exec uv run vector serve
