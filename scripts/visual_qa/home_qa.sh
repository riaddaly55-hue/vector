#!/usr/bin/env bash
# Day 1 visual gates (V-1, V-2, V-3) on every capture the home screen and the Orb need.
#
#   scripts/visual_qa/home_qa.sh <out-dir> <python>
#
# <python> is the analysis environment of scripts/visual_qa/orb/README.md (plus scipy and Pillow).
# Captures the production build (build frontend first) with canonical.cjs, measures each with compare_home.py
# and prints one line per capture; the full reports are <out-dir>/<name>-report.json. Exit status 1 if any
# gate fails. The reference exists only for the English home screen at 1671x941 (V-1); every other capture
# is measured against the art (V-2, V-3, and the background on home).
set -uo pipefail
OUT="$1"; PY="$2"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"
mkdir -p "$OUT"
fail=0
run() { # name, compare args..., -- canonical args...
  local name="$1"; shift
  local cmp=()
  while [[ "$1" != "--" ]]; do cmp+=("$1"); shift; done
  shift
  if ! node scripts/visual_qa/canonical.cjs "$OUT/$name.png" "$@" > "$OUT/$name.json"; then
    echo "$name: capture failed"; fail=1; return
  fi
  if "$PY" -I scripts/visual_qa/compare_home.py "$OUT/$name.png" "$OUT/$name.json" "$OUT/$name" "${cmp[@]}" > "$OUT/$name.log" 2>&1; then :; fi
  "$PY" -I -c '
import json, sys
r = json.load(open(sys.argv[1]))
gates = [k for k in ("V-1", "V-2", "V-3", "background") if isinstance(r.get(k), dict) and "pass" in r[k]]
verdicts = "  ".join(k + (" PASS" if r[k]["pass"] else " FAIL") for k in gates)
print(sys.argv[2].ljust(38), "renderer=" + str(r["inputs"]["renderer"]).ljust(7), verdicts)
sys.exit(0 if r.get("pass") else 1)' "$OUT/$name-report.json" "$name" || fail=1
}
H="--view home --fixture home-idle.json"
run home-en-1671x941-webgl2 -- $H --size 1671x941
run home-en-1671x941-webgl1 -- $H --size 1671x941 --renderer webgl1
run home-en-1671x941-img -- $H --size 1671x941 --renderer img
run home-ar-1671x941 --ref - -- $H --size 1671x941 --lang ar
run home-en-1600x900 --ref - -- $H --size 1600x900
run home-en-1366x768 --ref - -- $H --size 1366x768
run home-en-1280x800-dpr2 --ref - -- $H --size 1280x800 --dpr 2
run home-en-1920x1080 --ref - -- $H --size 1920x1080
run home-en-resize-1280x800-to-1671x941 -- $H --size 1671x941 --resize-from 1280x800
run dashboard-en-1600x900 --ref - --boxes "$OUT/dashboard-en-1600x900-boxes.json" -- --size 1600x900 --boxes "$OUT/dashboard-en-1600x900-boxes.json"
run dashboard-ar-1600x900 --ref - --boxes "$OUT/dashboard-ar-1600x900-boxes.json" -- --size 1600x900 --lang ar --boxes "$OUT/dashboard-ar-1600x900-boxes.json"
exit $fail
