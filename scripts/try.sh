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

LOG="$VECTOR_DATA_DIR/server.log"
LINK_FILE="$VECTOR_DATA_DIR/hud-link.txt"
PID_FILE="$VECTOR_DATA_DIR/server.pid"
RUN_STAMP="$VECTOR_DATA_DIR/server-rev"
REV="$(git -C "$ROOT" rev-parse HEAD 2>/dev/null || echo unknown)"

show_link() {
  echo
  echo "--------------------------------------------------------------------------------"
  echo "  V.E.C.T.O.R. is running. Open the HUD:"
  echo
  echo "  $(cat "$LINK_FILE")"
  echo
  echo "  If the page asks for the link (GitHub's sign-in can cut it off), paste it there."
  echo "  Treat this link like a password.   Print it again:       ./scripts/hud-link.sh"
  echo "  Newest version and restart:        ./scripts/update.sh"
  echo "  Stop:                              ./scripts/try.sh stop"
  echo "--------------------------------------------------------------------------------"
}

# Servers of this checkout only: the one noted in the pid file, and any "vector serve" whose working
# directory is this backend (started by an older version of this script, in another terminal).
running_pids() {
  local p
  for p in $(cat "$PID_FILE" 2>/dev/null) $(pgrep -u "$(id -u)" -f "vector serve" 2>/dev/null); do
    [[ "$(readlink "/proc/$p/cwd" 2>/dev/null)" == "$ROOT/backend" ]] || continue
    tr '\0' ' ' < "/proc/$p/cmdline" 2>/dev/null | grep -q "vector serve" && echo "$p"
  done | sort -un
}

stop_running() {
  local pids
  pids="$(running_pids)"
  [[ -n "$pids" ]] || return 0
  echo "==> Stopping the running V.E.C.T.O.R."
  # shellcheck disable=SC2086
  kill $pids 2>/dev/null || true
  for _ in $(seq 1 20); do [[ -z "$(running_pids)" ]] && break; sleep 0.5; done
  pids="$(running_pids)"
  # shellcheck disable=SC2086
  [[ -z "$pids" ]] || kill -9 $pids 2>/dev/null || true
  rm -f "$PID_FILE" "$RUN_STAMP" "$LINK_FILE"
}

case "${1:-start}" in
  stop) stop_running; echo "V.E.C.T.O.R. is stopped."; exit 0 ;;
  restart) stop_running ;;
  start)
    if [[ -n "$(running_pids)" && -s "$LINK_FILE" && "$(cat "$RUN_STAMP" 2>/dev/null)" == "$REV" ]]; then
      show_link  # already running this version
      exit 0
    fi
    stop_running ;;
  *) echo "usage: ./scripts/try.sh [start|restart|stop]" >&2; exit 2 ;;
esac

# Scientific tools (SymPy, Pint, NumPy/SciPy) are optional extras; the missions need them.
# Re-synced only when the lock file changed since the last run.
# this script too: it names the system packages
LOCK_REV="$(cat "$ROOT/backend/uv.lock" "$ROOT/scripts/try.sh" | sha256sum | cut -c1-16)"
if [[ "$(cat "$VECTOR_DATA_DIR/deps-rev" 2>/dev/null)" != "$LOCK_REV" ]]; then
  echo "==> Installing the backend: scientific, forge and voice packages (first run only)"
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
  (cd "$ROOT/backend" && uv sync --extra scientific --extra forge --extra voice)
  echo "$LOCK_REV" > "$VECTOR_DATA_DIR/deps-rev"
fi

# Voice: the pinned recognizer, speech detector and the one voice (Supertonic M3), checked by
# SHA-256. About 1 GB, downloaded once; without them V.E.C.T.O.R. runs, but silently.
VOICE_DIR="$VECTOR_DATA_DIR/models/voice"
VOICE_REV="$(sha256sum "$ROOT/scripts/voice/voice-models.lock.json" | cut -c1-16)"
if [[ "$(cat "$VOICE_DIR/.fetched" 2>/dev/null)" != "$VOICE_REV" ]]; then
  echo "==> Downloading the voice models (about 1 GB, first run only)"
  if (cd "$ROOT" && python3 scripts/voice/fetch_voice_models.py --dest "$VOICE_DIR"); then
    echo "$VOICE_REV" > "$VOICE_DIR/.fetched"
  else
    echo "    (voice models not complete: voice is off until ./scripts/update.sh fetches them)"
  fi
fi

# Rebuild the HUD when the checked-out commit differs from the last build (e.g. after `git pull`).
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

# The server runs in the background with its log in a file, so this terminal stays free and
# closing it does not stop V.E.C.T.O.R.
rm -f "$LINK_FILE"
cd "$ROOT/backend"
SERVE=(uv run --extra scientific --extra forge --extra voice vector serve)
if command -v setsid >/dev/null; then
  setsid nohup "${SERVE[@]}" > "$LOG" 2>&1 < /dev/null &
else
  nohup "${SERVE[@]}" > "$LOG" 2>&1 < /dev/null &
fi
PID=$!
echo "==> Starting V.E.C.T.O.R. (log: $LOG)"
for _ in $(seq 1 120); do
  LINK="$(sed -n 's/^ *Open the HUD: //p' "$LOG" | tail -n 1)"
  if [[ -n "$LINK" ]] && grep -q "Uvicorn running\|Application startup complete" "$LOG"; then
    break
  fi
  if ! kill -0 "$PID" 2>/dev/null && [[ -z "$(running_pids)" ]]; then
    echo "The server stopped while starting. Last lines of $LOG:"
    tail -n 30 "$LOG"
    exit 1
  fi
  sleep 1
done
if [[ -z "${LINK:-}" ]]; then
  echo "The HUD link did not appear in time. Last lines of $LOG:"
  tail -n 30 "$LOG"
  exit 1
fi
running_pids > "$PID_FILE"
echo "$REV" > "$RUN_STAMP"
( umask 077; echo "$LINK" > "$LINK_FILE" )
show_link
