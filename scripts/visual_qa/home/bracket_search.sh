#!/usr/bin/env bash
# Geometry search for the home screen's accent bracket, through the real rendering pipeline.
#
#   scripts/visual_qa/home/bracket_search.sh <work-dir> <base-fit.json> <python-with-numpy-scipy-pillow>
#
# For each grid point (core line height offset, core width, diagonal intercept offset; reference px) the
# base fit's geometry is changed, exported to bracketModel.ts, built, rendered knot by knot in Chromium
# (bracket_bases.cjs) and its colours solved (bracket_browser_fit.py). Results go to <work-dir>/results.txt,
# one line per variant with its mean abs error in the fit region; the lowest wins, and its solved JSON
# (<work-dir>/solved_<tag>.json) becomes scripts/visual_qa/home/bracket-fit.json. bracketModel.ts is restored
# at the end; frontend/dist is left from the last variant, so rebuild before capturing.
# Day 1 grid and result: docs/verification/phase-c-day-1.md.
set -euo pipefail
WORK="$1"; BASE="$2"; PY="$3"
ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
MODEL="$ROOT/frontend/src/components/home/bracketModel.ts"
mkdir -p "$WORK"
cp "$MODEL" "$WORK/bracketModel.before.ts"
trap 'cp "$WORK/bracketModel.before.ts" "$MODEL"' EXIT
cd "$ROOT"
for dcy in ${DCY:--1.0 -0.85 -0.7 -0.6 -0.5}; do
  for w in ${WIDTHS:-1.15 1.3 1.4}; do
    for da in ${DA:--0.25 0 0.25}; do
      tag="cy${dcy}_w${w}_a${da}"
      "$PY" -I -c "import json, sys
f = json.load(open(sys.argv[1])); p = f['params']
p['cy'] += float(sys.argv[2]); p['w'] = float(sys.argv[3]); p['a'] += float(sys.argv[4])
json.dump(f, open(sys.argv[5], 'w'))" "$BASE" "$dcy" "$w" "$da" "$WORK/fit_$tag.json"
      python3 scripts/visual_qa/home/bracket_export.py "$WORK/fit_$tag.json" "$MODEL"
      (cd frontend && pnpm exec vite build --logLevel error > /dev/null)
      node scripts/visual_qa/home/bracket_bases.cjs "$WORK/bases_$tag.json" > /dev/null
      r=$("$PY" -I scripts/visual_qa/home/bracket_browser_fit.py "$WORK/bases_$tag.json" "$WORK/fit_$tag.json" "$WORK/solved_$tag.json")
      echo "$tag $r" | tee -a "$WORK/results.txt"
    done
  done
done
