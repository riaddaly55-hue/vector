# HUD visual fidelity report

**Reference:** [`reference/hud-dashboard-1600x900.jpg`](reference/hud-dashboard-1600x900.jpg) (main dashboard) and
[`reference/hud-design-sheet-1536x1024.jpg`](reference/hud-design-sheet-1536x1024.jpg) (core states, other screens).
**Method:** the real app (backend + production HUD build) is captured by headless Chromium at 1600×900,
device scale 1, WebGL via SwiftShader, then compared with the reference by
[`scripts/visual_qa/compare.py`](../../scripts/visual_qa/compare.py).

* **MAE**: mean absolute RGB difference, 0–255, lower is better.
* **Structure**: correlation of blurred gradient maps, −1 to 1, higher is better. It measures whether edges
  (panel outlines, text, arcs) sit in the same places, independent of small colour shifts.

The result is **not pixel-perfect**. Layout, typography, colour and component geometry match closely;
the Energy Core and pedestal match in composition and brightness but not stroke-for-stroke (reasons below).

## Scores (before = Day 1 HUD, after = this implementation)

| | MAE before | MAE after | Structure before | Structure after |
|---|---|---|---|---|
| **overall** | 20.2 | 15.1 | 0.01 | 0.63 |
| top bar | 24.9 | 17.1 | 0.02 | 0.70 |
| rail | 22.3 | 9.4 | -0.07 | 0.80 |
| system | 24.4 | 12.8 | -0.11 | 0.76 |
| activity | 16.8 | 12.1 | 0.11 | 0.53 |
| modules | 23.5 | 15.3 | 0.06 | 0.75 |
| energy core | 31.3 | 32.2 | 0.01 | 0.26 |
| pedestal | 54.7 | 31.4 | -0.06 | 0.34 |
| intelligence | 15.4 | 13.6 | -0.04 | 0.63 |
| tasks | 9.7 | 7.8 | 0.11 | 0.47 |
| knowledge graph | 8.8 | 11.3 | 0.12 | 0.69 |
| command bar | 26.3 | 17.2 | -0.05 | 0.75 |
| dock | 19.3 | 13.4 | -0.05 | 0.86 |

Images: [before vs after](qa/before-after.jpg) · [reference vs after](qa/reference-vs-after.jpg) ·
[50 % overlay](qa/overlay-50.jpg) · [difference heat-map](qa/diff-heatmap.jpg) ·
[core close-up](qa/core-closeup.jpg) · [core states](qa/core-states.jpg).

## What was measured and reproduced
* Every panel box, title position, row pitch, meter and ring geometry was measured on the reference
  (positions in `Panel` boxes and `global.css` are in reference pixels). The 1600×900 stage scales
  uniformly to any window, so proportions are identical at every size.
* Colours sampled from the reference: background `#020406`–`#0d1418`, accent `#63e8f3`/`#7ff6ff`,
  panel fill/border, text tiers. Typography: Inter 400/500/600, bundled locally (no network font loads).
* Energy Core is real 3D (three.js, lazy-loaded): a fresnel glass shell, five animated folded "silk"
  sheets with stipple, a 9 000-point surface cloud, and a pedestal of glowing rings seen from a low camera.
  Flat instrumentation (arcs, dotted ring, ticks, corner brackets, top flare) is SVG, matching the reference.
* Core states from the design sheet each have their own 3D motif: idle (silk), listening (audio waveform),
  thinking (geodesic network), speaking (wave ribbon), executing (orbiting rings), alert (red + warning
  triangle). State changes cross-fade over ~0.6 s.
* Quality tiers from the backend hardware profile: `ultra`/`balanced` animate at up to 2×/1.5× DPR,
  `low` reduces geometry, `static` renders a single frame; no WebGL → CSS fallback. Animation pauses when
  the tab is hidden; `prefers-reduced-motion` slows it to ~15 %.

## Data honesty (intentional differences from the mock-up)
The reference shows illustrative numbers. The app shows real values or says the feature is not built:

| Reference | App | Why |
|---|---|---|
| `L3 CORE` | active profile (`EDGE-LITE`) | real configuration value |
| 84 % core load, CPU 34 %, MEM 57 %, GPU 28 % | live `/proc` values; GPU `—` | no portable GPU-utilisation source on the target Chromebook |
| Activity bars | last 30 CPU samples (2 s), auto-scaled | real history from the backend |
| `Listening…` | current Energy Core state (`Ready and waiting` when idle) | backend `core.state` event |
| Analyze data / Prepare report … | Guardian approval requests | the task engine is planned (Day 9) |
| Modules ACTIVE / READY / SYNCED | registry maturity (`PLANNED`, `BUILT`) | those engines are not built yet |
| Knowledge graph | capability dependency graph from the registry | knowledge-graph engine planned (Day 5) |

Controls without a backing feature are disabled, show a "Planned — not implemented yet" tooltip and are
announced as such to screen readers: rail items except Home, dock items except Dash, agents and 3D icons,
voice, command input and send. Working controls: panel menus (system details, all capabilities, Guardian),
notifications bell (Guardian audit + approvals, with badge), settings (language), graph expand, module
selection, approve/deny (local installs only).

## Remaining deviations and technical reasons
1. **Energy Core silk is not stroke-identical.** The reference is a single rendered still; the app renders
   procedural, animated geometry, so fold shapes change over time. Composition, size, position, brightness
   (luma 41.7 vs ~43) and colour match; per-pixel structure in this region stays low (~0.25).
2. **No bloom post-processing.** The reference's soft glow on silk edges and the pedestal needs an HDR
   bloom pass. It was left out to protect the frame budget on the Celeron/4 GB target; glow is approximated
   with additive blending and CSS light. Candidate for the `ultra` tier.
3. **Pedestal is simpler.** Reference: a machined multi-level metal plinth with reflections. App: a dark disc
   with glowing ring bands (pedestal MAE 31, luma 50 vs 63). Needs modelled geometry and environment
   lighting.
4. **Background photography.** The reference's lit studio floor, glass reflections and light streaks are
   approximated with gradients and SVG curves.
5. **Data-driven text** (table above) differs from the mock-up by design.
6. **Design-sheet screens** (multi-model, agents, memory, task planner, 3D explanation, perception, device
   control, research graph, settings, cross-platform, proactive, system performance) are not implemented;
   they belong to later roadmap phases. Only the main dashboard and the core states are in scope here.
7. **Responsive layout.** The stage scales uniformly (letter-boxed on non-16:9 windows); a re-flowed
   phone layout is not designed in the reference and is not implemented.
8. **Verified in software WebGL only** (SwiftShader). Frame rate on the real Chromebook GPU is unmeasured.

## Reproducing the QA
```bash
VECTOR_TOKEN=... node scripts/visual_qa/shot.cjs http://localhost:8765 "$VECTOR_TOKEN" after.png 4000
python3 scripts/visual_qa/compare.py docs/design/reference/hud-dashboard-1600x900.jpg after.png out/after
```
Core-state gallery (dev server only): `pnpm dev`, open `/core-gallery.html`, or run
`node scripts/visual_qa/core_gallery.cjs states.png` against it.
