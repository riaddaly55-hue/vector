#!/usr/bin/env bash
# Print the try-it HUD link again (written by scripts/try.sh once the server is up).
set -euo pipefail
F="${VECTOR_DATA_DIR:-$HOME/.local/share/vector-try}/hud-link.txt"
if [[ -s "$F" ]]; then
  echo "Open the HUD: $(cat "$F")"
else
  echo "No HUD link yet: start V.E.C.T.O.R. with ./scripts/try.sh" >&2
  exit 1
fi
