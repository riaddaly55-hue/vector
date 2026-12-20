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
echo "================================================================================"

# The server's own log goes to a file so the HUD link stays the last thing in this terminal
# (VS Code may type into the terminal on attach; the link is also saved to a file and
# ./scripts/hud-link.sh prints it again at any time).
LOG="$VECTOR_DATA_DIR/server.log"
LINK_FILE="$VECTOR_DATA_DIR/hud-link.txt"
rm -f "$LINK_FILE"
cd "$ROOT/backend"
uv run --extra scientific vector serve > "$LOG" 2>&1 &
PID=$!
trap 'kill "$PID" 2>/dev/null; wait "$PID" 2>/dev/null; exit 0' INT TERM
echo "==> Starting V.E.C.T.O.R. (log: $LOG)"
for _ in $(seq 1 120); do
  if ! kill -0 "$PID" 2>/dev/null; then
    echo "The server stopped while starting. Last lines of $LOG:"
    tail -n 30 "$LOG"
    exit 1
  fi
  LINK="$(sed -n 's/^ *Open the HUD: //p' "$LOG" | tail -n 1)"
  if [[ -n "$LINK" ]] && grep -q "Uvicorn running\|Application startup complete" "$LOG"; then
    break
  fi
  sleep 1
done
if [[ -z "${LINK:-}" ]]; then
  echo "The HUD link did not appear in time. Last lines of $LOG:"
  tail -n 30 "$LOG"
else
  ( umask 077; echo "$LINK" > "$LINK_FILE" )
  echo
  echo "--------------------------------------------------------------------------------"
  echo "  V.E.C.T.O.R. is running. Open the HUD:"
  echo
  echo "  $LINK"
  echo
  echo "  (Treat this link like a password. Print it again: ./scripts/hud-link.sh)"
  echo "  Try these: docs/preview.md#try-these        Stop: Ctrl+C"
  echo "--------------------------------------------------------------------------------"
fi
wait "$PID"
