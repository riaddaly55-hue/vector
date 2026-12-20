#!/usr/bin/env bash
# Owner try-it mode (profile "try"): use V.E.C.T.O.R. yourself, e.g. in your private Codespace.
# Chat, tools and Gemini planning are on; you approve or deny Guardian requests in the HUD.
#
# Needs GEMINI_API_KEY in the environment (in Codespaces: a Codespaces secret with access to this
# repository). The key is never printed, logged or written to disk by this script.
#
# In Codespaces the forwarded port is PRIVATE by default: only your GitHub account can open it.
# Do not change the port visibility to Public.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export PATH="$HOME/.local/bin:$PATH"

export VECTOR_PROFILE=try
export VECTOR_DATA_DIR="${VECTOR_DATA_DIR:-$HOME/.local/share/vector-try}"
if [[ -n "${CODESPACE_NAME:-}" ]]; then
  export VECTOR_TRUST_CODESPACES_PROXY=true
fi
mkdir -p "$VECTOR_DATA_DIR"

# Scientific tools (SymPy, Pint, NumPy/SciPy) are optional extras; the missions need them.
# Re-synced only when the lock file changed since the last run.
LOCK_REV="$(sha256sum "$ROOT/backend/uv.lock" | cut -c1-16)"
if [[ "$(cat "$VECTOR_DATA_DIR/deps-rev" 2>/dev/null)" != "$LOCK_REV" ]]; then
  echo "==> Installing backend with the scientific extras (first run only)"
  (cd "$ROOT/backend" && uv sync --extra scientific)
  echo "$LOCK_REV" > "$VECTOR_DATA_DIR/deps-rev"
fi

# Rebuild the HUD when the checked-out commit differs from the last build (e.g. after `git pull`).
REV="$(git -C "$ROOT" rev-parse HEAD 2>/dev/null || echo unknown)"
STAMP="$VECTOR_DATA_DIR/hud-build-rev"
if [[ ! -f "$ROOT/frontend/dist/index.html" || "$(cat "$STAMP" 2>/dev/null)" != "$REV" ]]; then
  echo "==> Building HUD ($REV)"
  (cd "$ROOT/frontend" && pnpm install --frozen-lockfile && pnpm build)
  echo "$REV" > "$STAMP"
fi

echo
echo "================================================================================"
echo "  V.E.C.T.O.R. — try-it mode"
if [[ -n "${GEMINI_API_KEY:-}" ]]; then
  echo "  Planning model: Gemini free tier (GEMINI_API_KEY is set)"
else
  echo "  WARNING: GEMINI_API_KEY is not set. Chat will answer 'No AI model is configured'."
  echo "  Add it as a Codespaces secret (GitHub → Settings → Codespaces → Secrets), give it"
  echo "  access to this repository, then rebuild or restart the codespace."
fi
echo "  The HUD link is printed below as 'Open the HUD: …'. Open it in your browser."
echo "  Try these: docs/preview.md#try-these"
echo "================================================================================"

cd "$ROOT/backend"
exec uv run --extra scientific vector serve
