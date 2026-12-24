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
export VECTOR_FORGE_WARM_WORKER="${VECTOR_FORGE_WARM_WORKER:-true}"  # studio rebuilds skip the worker start-up
export VECTOR_DATA_DIR="${VECTOR_DATA_DIR:-$HOME/.local/share/vector-try}"
if [[ -n "${CODESPACE_NAME:-}" ]]; then
  export VECTOR_TRUST_CODESPACES_PROXY=true
fi
mkdir -p "$VECTOR_DATA_DIR"

# Scientific tools (SymPy, Pint, NumPy/SciPy) are optional extras; the missions need them.
# Re-synced only when the lock file changed since the last run.
# this script too: it names the system packages
LOCK_REV="$(cat "$ROOT/backend/uv.lock" "$ROOT/scripts/try.sh" | sha256sum | cut -c1-16)"
if [[ "$(cat "$VECTOR_DATA_DIR/deps-rev" 2>/dev/null)" != "$LOCK_REV" ]]; then
  echo "==> Installing backend with the scientific and forge extras (first run only)"
  # Forge (CadQuery/OpenCascade, gmsh) needs a few system GL/X libraries; CalculiX is the FEA
  # solver. They are installed automatically only inside a codespace or dev container (or when
  # VECTOR_INSTALL_SYSTEM_DEPS=1); elsewhere the script only says what to install.
  FORGE_PKGS="libglu1-mesa libxcursor1 libxinerama1 libxft2 calculix-ccx prusa-slicer ngspice gcc-avr avr-libc libsimavr2"
  if [[ -n "${CODESPACES:-}${REMOTE_CONTAINERS:-}" || "${VECTOR_INSTALL_SYSTEM_DEPS:-}" == 1 ]] \
    && command -v apt-get >/dev/null && sudo -n true 2>/dev/null; then
    echo "    installing system packages for forge: $FORGE_PKGS"
    { sudo -n apt-get update -qq && sudo -n apt-get install -y -qq $FORGE_PKGS; } >/dev/null 2>&1 \
      || echo "    (system packages for forge not installed; CAD and FEA may be unavailable)"
  elif ! command -v ccx >/dev/null; then
    echo "    For CAD and FEA install (Debian/Ubuntu): sudo apt-get install $FORGE_PKGS"
  fi
  (cd "$ROOT/backend" && uv sync --extra scientific --extra forge)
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
uv run --extra scientific --extra forge vector serve > "$LOG" 2>&1 &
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
