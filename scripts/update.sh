#!/usr/bin/env bash
# One command for the owner: get the newest version, restart V.E.C.T.O.R. and print the HUD link.
# Works whether V.E.C.T.O.R. is running or not, from any terminal of the codespace.
set -euo pipefail
main() {
  local root before after
  root="$(cd "$(dirname "$0")/.." && pwd)"
  cd "$root"
  before="$(git rev-parse --short HEAD 2>/dev/null || echo unknown)"
  echo "==> Looking for a newer version"
  # never merges and never throws local work away: when it cannot simply move forward it says so
  if git pull --ff-only --quiet; then
    after="$(git rev-parse --short HEAD)"
    if [[ "$before" == "$after" ]]; then echo "    already the newest ($after)"; else echo "    updated $before -> $after"; fi
  else
    echo "    NOT updated (see the message above); starting the version that is here ($before)"
  fi
  exec "$root/scripts/try.sh" restart
}
main "$@"  # read whole before it runs: the pull may replace this file
