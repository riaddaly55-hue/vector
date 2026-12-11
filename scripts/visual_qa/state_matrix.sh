#!/usr/bin/env bash
# Gate V-4 (docs/capability-quality-gates.md): the Orb in all 9 Core states at motion phase 0, on the home
# screen and on the dashboard.
#
#   scripts/visual_qa/state_matrix.sh <out-dir> <python>
#
# Captures the production build (build frontend first) with canonical.cjs at motion phase 0 (its default,
# ?still=0), pushing each state over the mocked event stream (--state). Measures every capture with
# compare_home.py (V-2, V-3) and compares the Orb box of every pair of states (state_matrix.py).
# Exit status 1 if a capture or a check fails.
set -uo pipefail
OUT="$1"; PY="$2"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"
mkdir -p "$OUT"
rm -f "$OUT"/*.failed
STATES="startup idle listening thinking processing executing responding alert error"
cap() { # name, canonical.cjs args...
  local name="$1"; shift
  node scripts/visual_qa/canonical.cjs "$OUT/$name.png" "$@" > "$OUT/$name.json" 2> "$OUT/$name.err" || touch "$OUT/$name.failed"
}
for s in $STATES; do
  cap "home-$s" --view home --fixture home-idle.json --size 1600x900 --state "$s" &
  cap "dash-$s" --size 1600x900 --state "$s" --boxes "$OUT/dash-$s-boxes.json" &
  wait
done
fail=0
for f in "$OUT"/*.failed; do [[ -e "$f" ]] && { echo "capture failed: $(basename "$f" .failed)"; fail=1; }; done
for s in $STATES; do
  "$PY" -I scripts/visual_qa/compare_home.py "$OUT/home-$s.png" "$OUT/home-$s.json" "$OUT/home-$s" --ref - > "$OUT/home-$s.log" 2>&1
  "$PY" -I scripts/visual_qa/compare_home.py "$OUT/dash-$s.png" "$OUT/dash-$s.json" "$OUT/dash-$s" --ref - --boxes "$OUT/dash-$s-boxes.json" > "$OUT/dash-$s.log" 2>&1
done
"$PY" -I scripts/visual_qa/state_matrix.py "$OUT" $STATES || fail=1
exit $fail
