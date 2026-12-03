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

## Round 2: Energy Core and environment reconstruction

**Verdict: not pixel-perfect.** The Energy Core is now a real-time 3D silk surface fitted to the reference. It
reproduces the diagonal S-fold, the stippled sheets and the overall light level. It does not yet reproduce
the reference's luminous cusps at the lower left and centre right, its curled left-side folds, or its bloom.
Core contrast is 0.59× the reference's.

### Same-metric results (`compare.py`, 1600×900, reference vs. live production HUD)
Round 1 = the committed turn-4 HUD, re-scored with exactly the same comparator.

| Group | Metric | Round 1 | Round 2 |
|---|---|---|---|
| **Core geometry** | gradient structure in orb disc (↑) | 0.041 | **0.343** |
| **Core material** | luminance correlation (↑) | −0.008 | **0.523** |
| | brightness ratio (1 = same) | 1.04 | **1.01** |
| | contrast ratio (1 = same) | 0.73 | 0.59 |
| | fine-detail / stipple ratio (1 = same) | 2.50 | **1.08** |
| | MAE (↓) | 45.7 | **32.1** |
| **Pedestal** | structure (↑) / MAE (↓) | 0.331 / 31.4 | **0.606** / 36.3 |
| **Lighting** (all stage pixels outside panels, orb, pedestal) | structure (↑) / MAE (↓) | 0.451 / 7.69 | **0.595 / 7.49** |
| **Dashboard layout** (area-weighted panels) | structure (↑) / MAE (↓) | 0.699 / 13.09 | 0.687 / 13.60 |
| **Total** | structure (↑) / MAE (↓) | 0.626 / 15.09 | **0.665 / 13.95** |

Pedestal MAE got worse: the reconstructed metal is darker than the reference (mean luma 50.7 vs 63.3), even
though its edges and rings now sit in the right places. The layout scores moved slightly because the real
Tasks empty state and real CPU/MEM values differ from the reference's illustrative numbers (see "Data honesty").

Images: [reference vs live](qa/r2-reference-vs-live.jpg) · [core close-up: reference | live | overlay | heat-map](qa/r2-core-closeup.jpg) ·
[50 % overlay](qa/r2-overlay-50.jpg) · [difference heat-map](qa/r2-diff-heatmap.jpg) · [core states](qa/r2-core-states.jpg) ·
[animated poses](qa/r2-core-poses.jpg) · [no-WebGL fallback](qa/r2-fallback-no-webgl.jpg) · raw: [report](qa/r2-report.json),
[round-1 report, same metric](qa/r1-report-same-metric.json), [fitted parameters](qa/r2-core-fit.json), [perf](qa/r2-perf.jsonl).

### How the core was fitted (no image shortcuts)
The orb is pure geometry and shaders: ruled silk sheets between closed curves on the sphere, a fresnel glass
shell and a point cloud. No reference pixels are used as a texture, overlay or background. The reference is
only a scoring target. Tools: `scripts/visual_qa/fit_core.cjs` (geometry), `fit_shade.cjs` (material),
`eval_fits.cjs` (re-scoring), `check_robust.cjs` (animated poses), with the `core-lab.html` page.

1. **Geometry search** (2 and 3 sheets × 15 parameters; random search followed by evolution strategy, 6–7k renders each).
2. **Material fit**: 12 parameters (fresnel gain/power, fold edge, stipple gain and density along both axes, halo,
   shell rim gain/body/power, inner glow, point-cloud gain), followed by a small joint geometry+material polish.
3. **Brightness calibration**: correlation scores ignore absolute brightness, so after fitting, all emissive
   gains were scaled by one factor (0.6) to bring the live orb's mean brightness to the reference's (ratio 1.01).

**Metric changes during the process.** The fitting score moved three times, so scores from different rounds are
*not* comparable:
* Round A: luminance and gradient correlation inside a disc that included the shell rim.
* Round B: interior-only disc (radius 101/115) plus coarse-light correlation. This let the rim parameters
  drift to an over-bright glow, because the metric no longer saw the rim.
* Final: full orb disc (radius 114/115), rendered with the production atmosphere behind the orb. The lab had
  been comparing on black, so the fit was compensating for the missing background light.

Every candidate was re-scored with the final metric (`eval_fits.cjs`):

| Candidate | Final-metric score |
|---|---|
| placeholder geometry (pre-fit) | 0.211 |
| Round A, 2 sheets | 0.552 |
| Round B, 2 sheets | 0.527 |
| Round B, 3 sheets | 0.569 |
| Round B + material (rim-blind), 2 / 3 sheets | 0.563 / 0.584 |
| **Final material fit, 2 sheets (selected)** | **0.609** |
| Final material fit, 3 sheets | 0.588 |

**Overfitting check.** Each finalist was scored at six poses the live renderer passes through (sway up to ±0.1 rad
yaw, ±0.04 pitch, silk animation time 0–20 s):

| Finalist | Canonical | Mean over poses | Worst pose |
|---|---|---|---|
| 2 sheets (selected) | 0.609 | 0.529 | 0.471 |
| 3 sheets | 0.588 | 0.462 | 0.386 |

The 3-sheet version scored higher before material fitting, but it degraded when animated, so the 2-sheet
version was selected. The idle animation amplitude was also reduced (silk phase ±0.25 rad, sway 0.06 rad) so
the live orb stays close to the fitted pose. The other states (listening, thinking, responding, executing,
alert) keep the same silk and pedestal and add their motifs on top ([core states](qa/r2-core-states.jpg)).

### Remaining differences (largest first)
1. **Core folds**: the reference's bright lower-left cusp, centre-right cusp, left-side curled folds and the
   broad sheet covering the upper half are missing or weaker. The heat-map shows the error concentrated there.
2. **Core contrast and bloom**: 0.59× the reference contrast. The reference has bright hot-spots with soft bloom,
   which the additive shading without a post-process bloom pass does not reach.
3. **Pedestal material**: too dark overall (luma 50.7 vs 63.3), and the top surface lacks the reference's grey
   reflective sheen. The ring, rim and cyan arc positions match.
4. **Floor**: the reference's glossy side reflections (left and right of the pedestal) are weaker.
5. **Intended differences**: real data in the panels (Tasks empty state, live CPU/MEM, GPU "—", module maturity).

### Performance (`scripts/visual_qa/perf_core.cjs`, full 1600×900 stage, idle state)
Measured in headless Chromium with **SwiftShader (CPU software rendering, 4 vCPU)**. These are not GPU numbers.

| Tier | fps | frame ms (avg / p95) | Notes |
|---|---|---|---|
| static | single frame | — | renders once, no animation loop |
| low | 15.3 | 58 / 63 | 220×32 silk, 3k points, DPR ≤ 0.85, no MSAA |
| balanced | 6.5 | 143 / 185 | 420×56 silk, 8k points, DPR ≤ 1.25, 30 fps cap |
| ultra | 6.6 | 141 / 168 | uncapped, DPR ≤ 2 (equal to balanced at DPR 1) |

No WebGL → CSS fallback, verified in Chromium with 3D APIs disabled: no canvas, fallback orb shown, live
metrics and core state still update, no console errors. The renderer pauses when the tab is hidden and slows
to ~15 % under `prefers-reduced-motion`.

**Not tested on the physical Chromebook (Celeron N4020, Intel UHD 600):** real GPU frame rate per tier,
thermals and battery, and the automatic tier choice on that hardware. The software-rendering numbers above
are not a substitute. If the low tier does not hold 30 fps on the device, the next steps are lowering the
low-tier DPR or switching that device to the static tier.

## Round 1 scores (before = Day 1 HUD, after = turn-4 implementation)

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
