#!/usr/bin/env bash
# V.E.C.T.O.R. identity gates B-1 and B-3 (docs/design/vector-design-system.md, "Verification") on every view.
#
#   scripts/visual_qa/brand_qa.sh <out-dir> <python> [--update-baselines]
#
# <python> is the analysis environment of scripts/visual_qa/orb/README.md (numpy and Pillow are enough here).
# Captures the production build (build frontend first) with canonical.cjs: the idle home screen, the
# dashboard, the 13 workspace windows and the 5 dialogs in English and Arabic, and 5 hover states: 44 views.
# B-1 (no cool or green light) runs on all of them; B-3 (visual regression) on every view that has a baseline
# in scripts/visual_qa/brand/baselines. With --update-baselines the baselines of BASELINES are rewritten from
# this run instead: look at them before committing. Exit status 1 if a capture or a gate fails.
set -uo pipefail
OUT="$1"; PY="$2"; MODE="${3:-}"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"
mkdir -p "$OUT"
rm -f "$OUT"/*.failed
BASE=scripts/visual_qa/brand/baselines
BASELINES="home-en dash-en dash-ar scr-core-en scr-settings-en scr-settings-ar scr-platforms-en scr-explain3d-en scr-performance-en scr-research-en drw-chat-en drw-modules-en hov-module-en"

cap() { # name, canonical.cjs args...
  local name="$1"; shift
  node scripts/visual_qa/canonical.cjs "$OUT/$name.png" "$@" > "$OUT/$name.json" 2> "$OUT/$name.err" || touch "$OUT/$name.failed"
}
run() { # at most three captures at a time (SwiftShader is CPU-bound)
  while (( $(jobs -rp | wc -l) >= 3 )); do wait -n; done
  cap "$@" &
}

run home-en --view home --fixture home-idle.json
for l in en ar; do
  run "dash-$l" --lang "$l"
  for s in core models agents memory planner explain3d perception device research settings platforms proactive performance; do
    run "scr-$s-$l" --lang "$l" --screen "$s"
  done
  for d in system modules guardian graph chat; do
    run "drw-$d-$l" --lang "$l" --drawer "$d"
  done
done
run hov-rail-en --hover '.vx-rail-item:nth-child(3)'
run hov-module-en --hover '.vx-modules li:nth-child(3) .vx-module'
run hov-top-en --hover '.vx-top-icons button:nth-child(2)'
run hov-task-en --hover '.vx-task:nth-child(2)'
run hov-dock-en --hover '.vx-dock button:nth-child(3)'
wait

fail=0
for f in "$OUT"/*.failed; do
  [[ -e "$f" ]] || continue
  echo "$(basename "$f" .failed): capture failed (see $OUT/$(basename "$f" .failed).err)"; fail=1
done

echo "== B-1 identity: no cool or green light"
"$PY" -I scripts/visual_qa/brand_check.py report "$OUT/brand-b1.json" "$OUT"/*.png || fail=1

if [[ "$MODE" == "--update-baselines" ]]; then
  echo "== B-3 baselines rewritten"
  shots=(); for n in $BASELINES; do shots+=("$OUT/$n.png"); done
  "$PY" -I scripts/visual_qa/brand_check.py baseline "$BASE" "${shots[@]}" || fail=1
else
  echo "== B-3 visual regression against $BASE"
  "$PY" -I scripts/visual_qa/brand_check.py regress "$BASE" "$OUT/diff" "$OUT/brand-b3.json" "$OUT"/*.png || fail=1
fi
exit $fail
