# HUD visual fidelity report

> **Superseded in part (Phase C Day 1, 2026-12-10).** This report measured the HUD against the cyan references,
> which the owner has replaced as the visual target.
> - The Energy Core, its pedestal, the floor and beams, and the core-fitting tools it cites (`fit_core.cjs`,
>   `fit_shade.cjs`, `core_design/`, the core dev pages) were removed.
> - The checks for them are retired explicitly (`"retired"` in `scripts/visual_qa/regions/dashboard.json` and
>   `sheet.json`).
> - The official Orb and the idle home screen are measured by `scripts/visual_qa/compare_home.py`; see
>   [`../verification/phase-c-day-1.md`](../verification/phase-c-day-1.md).
> - The dashboard chrome numbers below still describe the chrome's layout. Its tone changed when the background
>   became pure black.
> - **Phase C Day 1.1:** the whole interface now carries the V.E.C.T.O.R. identity (black, gold and amber).
>   Every position and size was kept, but no element is cyan any more. So every remaining check against
>   the cyan references is retired (`dashboard.json` and `sheet.json`), and the colour numbers below are
>   history. The identity is measured by the brand gates B-0 to B-3. See
>   [`vector-design-system.md`](vector-design-system.md) and
>   [`../verification/phase-c-day-1.1-rebrand.md`](../verification/phase-c-day-1.1-rebrand.md).

**References:** [`reference/hud-dashboard-1600x900.jpg`](reference/hud-dashboard-1600x900.jpg) (main dashboard) and
[`reference/hud-design-sheet-1536x1024.jpg`](reference/hud-design-sheet-1536x1024.jpg) (core states and 12 secondary
screens). Every element of both is listed in the [reference inventory](reference-inventory.md).

**Method (round 3).** The production build (`frontend/dist`) is captured by
[`scripts/visual_qa/canonical.cjs`](../../scripts/visual_qa/canonical.cjs) in headless Chromium: 1600×900, device scale 1,
WebGL through SwiftShader, fixed clock and time zone, the Energy Core frozen at its fitted rest pose (`?still=0`). API
and WebSocket responses come from a QA fixture (`scripts/visual_qa/fixtures`) that reproduces the reference's
illustrative content. It is injected by Playwright and is not part of the application build. Captures are scored
against the reference by [`scripts/visual_qa/compare.py`](../../scripts/visual_qa/compare.py) (v3) with the region masks in
[`regions/dashboard.json`](../../scripts/visual_qa/regions/dashboard.json).

| Metric | Meaning | Range |
|---|---|---|
| **MAE** | mean absolute RGB difference | 0–255, lower is better |
| **SSIM** | structural similarity of luminance | −1–1, higher is better |
| **Edge F1** | overlap of edge maps (2 px tolerance) | 0–1, higher is better |
| **Structure** | correlation of blurred gradient maps (do edges sit in the same places) | −1–1, higher is better |

None of these is a percentage of pixel-perfect accuracy. This report does not give one, because no metric here measures it.

**Verdict: not pixel-perfect.**
* **Layout and typography** match closely: panel and text boxes are measured on the reference, the fonts and
  icons are fitted, and dashboard structure is 0.80.
* **All 13 design-sheet screens** are implemented and reachable from their real entry points.
* **The Energy Core silk is the largest remaining difference.** It is a quarter of all remaining error. The
  production silk is a diagonal ribbon; the reference has a broad S-band with lobes and bright cusps.
  [Remaining blockers](#remaining-blockers-largest-first) has the full list.

## Round 3 (current state)

### What changed in round 3
| Commit | Change |
|---|---|
| `2155a12` | Deterministic canonical capture of the production build; comparator v3 (SSIM, edge F1, region groups); typography fitter; [reference inventory](reference-inventory.md) |
| `9fc7b42` | Typography and icon tokens measured on the reference; Tasks, Activity and top bar matched |
| `1a082b4` | All 13 design-sheet screens on real data, reachable from the real HUD controls; sheet QA harness (`sheet.cjs`) |
| `d11d430` | Energy Core glass moved onto the rim measured on the reference; absorbing glass body; pedestal haze; traced fold-sheet study (lab only) |
| `94b145d` | Arabic mirrors the whole dashboard (logical CSS properties); automated RTL layout check |
| this commit | Responsive, resize and high-DPI checks; round-3 QA images and this report |

### Same-metric scores across all rounds
All rows were re-scored with comparator v3 (`MAE / SSIM / edge F1 / structure`). Rows before round 3 were
captured from the running app with real data. Round-3 rows use the QA fixture with the reference's illustrative
content, so differences in the **panels and typography** columns between those groups of rows include data
differences, not only design changes. Core, pedestal and environment do not depend on data. Raw data:
[r3-same-metric-history.json](qa/r3-same-metric-history.json).

| Capture | Overall | Energy Core disc | Pedestal | Panels | Typography | Environment |
|---|---|---|---|---|---|---|
| Day 1 HUD | 20.21 / 0.543 / 0.107 / 0.011 | 43.56 / 0.347 / 0.057 / −0.034 | 54.73 / 0.264 / 0.000 / −0.058 | 15.87 / 0.606 / 0.169 / 0.028 | 39.71 / 0.197 / 0.241 / −0.120 | 16.97 / 0.555 / 0.060 / −0.006 |
| Round 1 | 15.09 / 0.686 / 0.576 / 0.626 | 45.74 / 0.178 / 0.383 / 0.040 | 31.40 / 0.440 / 0.506 / 0.329 | 11.96 / 0.742 / 0.650 / 0.656 | 40.40 / 0.313 / 0.826 / 0.619 | 9.13 / 0.802 / 0.204 / 0.319 |
| Round 2 | 13.95 / 0.704 / 0.632 / 0.665 | 32.11 / 0.355 / 0.484 / 0.343 | 36.34 / 0.407 / 0.701 / 0.607 | 12.35 / 0.730 / 0.647 / 0.640 | 41.14 / 0.291 / 0.812 / 0.591 | 10.52 / 0.802 / 0.156 / 0.256 |
| Round 3, start of core/pedestal pass (`1a082b4`) | 13.07 / 0.724 / 0.701 / 0.797 | 32.23 / 0.354 / 0.483 / 0.337 | 36.38 / 0.407 / 0.701 / 0.609 | 10.43 / 0.774 / 0.809 / 0.838 | 31.48 / 0.502 / 0.974 / 0.858 | 10.55 / 0.802 / 0.156 / 0.255 |
| **Round 3 end** (`d11d430`, `94b145d`) | **12.35 / 0.732 / 0.709 / 0.802** | **29.51 / 0.385 / 0.526 / 0.378** | **25.14 / 0.505 / 0.687 / 0.573** | 10.40 / 0.775 / 0.809 / 0.838 | 31.47 / 0.502 / 0.974 / 0.859 | 10.51 / 0.803 / 0.156 / 0.253 |

`94b145d` (RTL) does not change English rendering: its canonical capture is byte-identical to `d11d430`'s (0 pixels differ).

### Round-3 core and pedestal pass, per area (same capture conditions)
| Area | MAE start → end | SSIM | Edge F1 | Structure |
|---|---|---|---|---|
| Energy Core disc | 32.23 → **29.51** | 0.354 → 0.385 | 0.483 → 0.526 | 0.337 → 0.378 |
| Energy Core box (disc, rings, ticks) | 22.98 → **21.13** | 0.533 → 0.557 | 0.494 → 0.537 | 0.466 → 0.494 |
| Pedestal | 36.38 → **25.14** | 0.407 → 0.505 | 0.701 → 0.687 | 0.609 → 0.573 |
| Background | 6.14 → 6.03 | 0.814 → 0.817 | 0.471 → 0.484 | 0.712 → 0.681 |
| Environment lighting | 10.55 → 10.51 | 0.802 → 0.803 | 0.156 → 0.156 | 0.255 → 0.253 |
| Whole dashboard | 13.07 → **12.35** | 0.724 → 0.732 | 0.701 → 0.709 | 0.797 → 0.802 |

Pedestal brightness now matches (mean luma 62.0 vs reference 62.2; it was 50.2). Pedestal edge F1 and
structure dropped slightly because the haze softens ring edges that the reference keeps sharper.

### Where the remaining error is (round-3 end)
Share of the total absolute error; each pixel is counted once ([r3-error-budget.json](qa/r3-error-budget.json)).

| Area | Share | MAE | | Area | Share | MAE |
|---|---|---|---|---|---|---|
| Energy Core disc | **25.7 %** | 29.51 | | Knowledge graph | 4.8 % | 11.39 |
| Background (rest of stage) | 19.2 % | 7.25 | | Core frame (rings, ticks) | 4.6 % | 8.18 |
| Top bar | 7.7 % | 16.35 | | Dock | 4.1 % | 10.79 |
| Pedestal | 7.0 % | 25.14 | | Rail | 3.6 % | 9.02 |
| Command bar | 6.8 % | 15.65 | | Intelligence | 3.6 % | 11.48 |
| Modules | 4.9 % | 13.75 | | System / Tasks / Activity | 3.1 / 2.6 / 2.4 % | 9.88 / 6.53 / 9.56 |

### Energy Core
**Glass on the measured rim.** The reference's glass rim was measured at 136 angles, excluding the pedestal side and
rejecting outliers. Its centre is (815.5, 381.4), its peak radius 216.1 px and its outer half-maximum edge 217.9 px. The
previous unit sphere drew the rim at 222.7 px around (815.5, 377.5). The shell, its absorbing glass body and the
point cloud now sit on a sphere whose silhouette is that measured edge (`stageCamera.ts`: `SHELL_*`, `stageToWorld`).
Light is pure emission (additive colour, alpha untouched). The glass body darkens what is behind it, as in the reference.

**Fold-sheet study (not shipped).** To get closer to the reference's S-band, lobes and cusps, 41 ridges were
traced on the reference (`scripts/visual_qa/core_design/`) and rebuilt as 28 thin emissive sheets: 5 two-sided
lenses and 23 one-sided folds, lit by a thin-sheet model where brightness grows where the sheet is seen edge-on.
Their gains were fitted by non-negative least squares on renders of each sheet, scored on the orb disc
([fold study](qa/r3-fold-study.jpg)):

| Variant (lab render on the production backdrop) | MAE | SSIM | Edge F1 | Structure | Looks like the reference? |
|---|---|---|---|---|---|
| production silk, unit sphere | 29.79 | 0.382 | 0.518 | 0.360 | no: thin diagonal ribbon |
| **production silk, measured glass (shipped)** | 29.80 | 0.381 | 0.525 | 0.378 | no: thin diagonal ribbon |
| fold sheets, blur-2 fit | 25.23 | 0.420 | 0.632 | 0.469 | no: hazy, uniform blue body |
| fold sheets, lenses only | 30.09 | 0.374 | 0.565 | 0.433 | no: flat panels |
| fold sheets, final fit | 25.48 | 0.418 | 0.631 | 0.469 | no: flat panels with hard ends |

The fold sheets score better on every metric, but they do not look like the reference: the folds read as flat
cut-out panels and the body haze is uniform. They were **not adopted**, because the brief forbids optimising a
score while ignoring obvious visual differences. The geometry and data stay in the lab (`?silk=folds` on
`core-lab.html`); production chunks contain none of it (verified: no fold symbols in `dist`).

### Pedestal and environment
A light haze now rises from the top plate under the orb (`environment.ts`, `HAZE_FRAG`), and the rim and band
shading were rebalanced. Ablation on the pedestal box (`MAE / SSIM / edge F1 / structure`):

| Variant | Pedestal score |
|---|---|
| all changes | 25.20 / 0.505 / 0.652 / 0.525 |
| old ring weighting | 25.86 / 0.498 / 0.687 / 0.555 |
| old tier rims | 27.18 / 0.485 / 0.664 / 0.576 |
| old wide glare (kept) | 24.29 / 0.517 / 0.654 / 0.526 |
| no haze | 33.93 / 0.425 / 0.665 / 0.521 |

The committed version keeps the old glare and a compromise ring weighting: 25.14 / 0.505 / 0.687 / 0.573.
[Pedestal: reference / start / end](qa/r3-pedestal.jpg).

### Design-sheet screens
All 13 screens of the design sheet are implemented with the production components and real data. Each opens from
the control the reference implies (table in the [inventory](reference-inventory.md#b-design-sheet-hud-design-sheet-1536x1024jpg)).
The sheet harness (`sheet.cjs`) renders every window at scale 1 at its sheet position, captures 1536×1024 and
compares each tile with the reference crop ([sheet: reference vs live](qa/r3-sheet-reference-vs-live.jpg),
[r3-sheet-summary.json](qa/r3-sheet-summary.json)).

| Screen | MAE | SSIM | Edge F1 | Structure | Largest-error region |
|---|---|---|---|---|---|
| Core states | 26.03 | 0.507 | 0.686 | 0.605 | state labels |
| Multi-Model Intelligence | 26.43 | 0.409 | 0.780 | 0.704 | layered-model illustration (brighter than reference) |
| Agent Ecosystem | 25.49 | 0.376 | 0.839 | 0.668 | navigation column |
| Memory Architecture | 29.46 | 0.341 | 0.757 | 0.612 | memory-stack illustration (brighter) |
| Task Planner | 28.55 | 0.327 | 0.737 | 0.623 | plan illustration |
| 3D Interactive Explanation | 33.30 | 0.365 | 0.684 | 0.512 | viewer: the 3D model viewer is not built, so the app says so instead of showing a heart |
| Multimodal Perception | 33.92 | 0.306 | 0.714 | 0.619 | image area: no captured image exists, so the app shows an empty frame |
| Computer & Device Control | 29.97 | 0.320 | 0.841 | 0.683 | laptop illustration |
| Research & Knowledge Graph | 26.67 | 0.429 | 0.761 | 0.658 | navigation column |
| Settings & Customization | 27.71 | 0.357 | 0.779 | 0.691 | header |
| Cross-Platform Ecosystem | 28.64 | 0.382 | 0.780 | 0.578 | device illustration |
| Proactive Intelligence | 29.56 | 0.335 | 0.720 | 0.566 | calendar illustration |
| System & Performance | 21.92 | 0.485 | 0.765 | 0.667 | load ring |

Mean tile MAE 28.28. The sheet is a small, JPEG-compressed rendering (window text is 6–11 px tall), so SSIM on the
tiles stays low even where text and boxes line up (edge F1 0.68–0.84).

### Arabic (RTL), sizes, resize and high DPI
**RTL.** The architecture requires full RTL mirroring with logical CSS properties: panels mirror, the orb and
visuals do not. Panels, rail, dock, top bar and screen windows are placed with `inset-inline-*` and `margin-inline-*`,
which resolve to the same `left` values in English. The active rail tile and the rail's glass frame mirror with the
rail. The wordmark keeps its Latin glyph order. The System bars' label column grows to fit the longest localized
label. The Arabic date, which has no abbreviated weekday or month names, is centred between the separator and the clock.

[`rtl_check.cjs`](../../scripts/visual_qa/rtl_check.cjs) captures English and Arabic and checks four things
([report](qa/r3-rtl-report.json), [Arabic dashboard](qa/r3-dashboard-ar.jpg)):
* every mirrored element starts at the mirrored position;
* the Energy Core and command bar do not move;
* top-bar items stay ≥ 8 px apart;
* no label, value, title or name overflows its box.

| Viewport | Checks | Failures |
|---|---|---|
| 1600×900 | 93 (31 mirror, 2 fixed, 12 gap, 48 overflow) | 0 |
| 1366×768 | 93 | 0 |
| 1920×1080 | 93 | 0 |

English captures of the dashboard and all 13 screens are byte-identical before and after the RTL change.

**Sizes and DPI** ([contact sheet](qa/r3-sizes.jpg)). Captured with WebGL and no errors:
* 1366×768 (English, Arabic, Settings, Memory);
* 1280×800;
* 1920×1080 (English, Arabic);
* 1280×720 at DPR 2 (2560×1440 device pixels);
* 1600×900 at DPR 2 (English, Arabic).

The 1600×900 stage scales uniformly and is letter-boxed on other aspect ratios. The core renderer sizes its
drawing buffer to on-screen pixels × device pixel ratio, capped per tier.

**Live resize.** Each live resize was compared with a fresh load at the target size:

| Live resize | Pixels that differ | Max difference (of 765) |
|---|---|---|
| 1600×900 → 1366×768 | 4 | 7 |
| 1280×720 → 1920×1080 | 18 | 8 |
| 1366×768 → 1600×900 (against the canonical capture) | 172 | 64 |

In the last case, all differences above 30 are at the active-module highlight, which also varies between two plain
canonical runs, because CSS transitions run on real time.

**Not tested on hardware.** These are Chromium captures with software WebGL. No physical Chromebook, high-DPI
display or touch device was used.

**End to end on the real backend** ([`smoke_hud.mjs`](../../scripts/smoke_hud.mjs), `preview` profile, real data,
Guardian and token authentication on): **32 of 32 checks pass**, including:
* live metrics, WebGL core and drawers;
* each of the 13 screens opening from its real control and closing again;
* the Arabic switch mirroring the panels;
* the private API rejecting anonymous requests.

[Screenshot with real data](qa/r3-preview-real-data.jpg) (no QA fixture): live CPU and memory, GPU "—", the
Tasks empty state with the audit chain, modules `PLANNED`.

### Performance (`perf_core.cjs`, full 1600×900 stage, idle)
SwiftShader (CPU software rendering, 4 vCPU), three builds measured back to back on the same machine
([r3-perf.jsonl](qa/r3-perf.jsonl)). These are not GPU numbers and are slower than the round-2 session's
numbers, which were taken on a different machine.

| Build | low: fps (avg / p95 ms) | balanced: fps (avg ms) | ultra: fps (avg ms) |
|---|---|---|---|
| round-2 end (`8edac98`) | 8.7 (101 / 122) | 3.7 (248) | 3.7 (234) |
| before glass and haze (`1a082b4`) | 9.4 (95 / 119) | 4.0 (233) | 4.1 (224) |
| current core (`d11d430`), two runs | 7.8–8.5 (106–114 / 130–143) | 3.4–4.1 (214–256) | 3.2–3.9 (235–287) |

The absorbing glass body (one more sphere pass) and the haze quad cost about 12–20 % frame time on the low tier in
software rendering. Balanced and ultra are within run-to-run noise. The static tier renders one frame. The real-GPU
frame rate on the target Chromebook (Celeron N4020, UHD 600) is **not measured**.

### Remaining blockers (largest first)
1. **Energy Core silk structure (25.7 % of the remaining error).** The reference shows:
   * a broad luminous S-band across the sphere;
   * curled lobes on the left;
   * bright cusps at the lower left and centre right;
   * soft bloom.

   The production silk is a thin diagonal ribbon. Neither the parametric silk nor the traced fold sheets
   reproduce this visually. The next attempt needs a different surface model, not more gain fitting.
2. **Background photography (19.2 %).** The reference's studio floor reflections and glass streaks are approximated
   with gradients and SVG curves. The per-pixel error is low (7.25), but the area is large.
3. **Top bar (7.7 %).** The light beam above the orb and the 13–19 px text antialiasing against the JPEG reference.
4. **Pedestal (7.0 %).** Brightness now matches, but the machined metal sheen and sharp ring edges are softer than the reference.
5. **Design-sheet illustrations.** Memory, models, proactive and perception illustrations are brighter or emptier than
   the sheet. Perception and 3D explanation are empty on purpose: those features do not exist yet, and the app does
   not fake them.
6. **Hardware.** Not run on the target Chromebook, a high-DPI panel or a GPU. All numbers are from software WebGL.

### Round-3 images
* [reference vs live](qa/r3-reference-vs-live.jpg) · [50 % overlay](qa/r3-overlay-50.jpg) · [difference heat-map](qa/r3-diff-heatmap.jpg)
* [core close-up: reference, live, overlay, heat-map](qa/r3-core-closeup.jpg) · [fold study](qa/r3-fold-study.jpg) · [pedestal](qa/r3-pedestal.jpg)
* [live capture](qa/r3-live-1600x900.png) · [real data, preview profile](qa/r3-preview-real-data.jpg) · [Arabic dashboard](qa/r3-dashboard-ar.jpg) · [sizes and DPI](qa/r3-sizes.jpg)
* [design sheet: reference vs live](qa/r3-sheet-reference-vs-live.jpg) · [all screens, English](qa/r3-screens-en.jpg) · [all screens, Arabic](qa/r3-screens-ar.jpg)

Raw data:
* [dashboard report](qa/r3-report.json) and [core-pass start](qa/r3-core-pass-start-report.json)
* [same-metric history](qa/r3-same-metric-history.json) · [error budget](qa/r3-error-budget.json)
* [sheet tiles](qa/r3-sheet-summary.json) · [RTL](qa/r3-rtl-report.json) · [performance](qa/r3-perf.jsonl)

## Round 2 (history): Energy Core and environment reconstruction

> Scores in this section come from the round-2 comparator. They are **not comparable** with round-3
> numbers; the [same-metric table](#same-metric-scores-across-all-rounds) re-scores the round-2 capture with
> the current comparator.

**Verdict: not pixel-perfect.** The Energy Core is now a real-time 3D silk surface fitted to the reference. It
reproduces the diagonal S-fold, the stippled sheets and the overall light level. It does not yet reproduce
the reference's luminous cusps at the lower left and centre right, its curled left-side folds, or its bloom.
Core contrast is 0.59× the reference's.

### Results with the round-2 comparator (1600×900, reference vs. live production HUD)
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

## Round 1 (history): before = Day 1 HUD, after = turn-4 implementation

> Round-1 comparator; not comparable with round-3 numbers (re-scored in the same-metric table above).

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
* **Layout.** Every panel box, title position, row pitch, meter and ring geometry was measured on the reference.
  `Panel` boxes and `global.css` use reference pixels. The 1600×900 stage scales uniformly to any window.
* **Typography.** Inter 400/500/600, bundled locally with no network font loads. Font size, weight and letter
  spacing per text role were fitted against the reference (`theme/tokens.css`).
* **Icons.** SVG stroke icons were drawn to the reference shapes (`components/icons.tsx`), with sizes and
  stroke widths in `theme/tokens.ts`. There are no emoji or font icons.
* **Colours** were sampled from the reference: background `#020406`–`#0d1418`, accent `#63e8f3`/`#7ff6ff`, panel
  fill and border, text tiers.
* **Energy Core** is real 3D (three.js, lazy-loaded chunk):
  * fitted folded silk sheets with stipple;
  * a fresnel glass shell and absorbing body on the measured rim;
  * a surface point cloud;
  * a layered metallic pedestal with haze, floor and beams.

  Flat instrumentation (arcs, dotted ring, ticks, corner brackets) is SVG. No reference pixels are used as a
  texture, overlay or background; the reference is only a scoring target.
* **Core states** from the design sheet each have their own 3D motif: idle (silk), listening (waveform), thinking
  (network), speaking (ribbon), executing (orbiting rings), alert (red with warning). Changes cross-fade over about 0.6 s.
* **Quality tiers** come from the backend hardware profile:
  * `ultra` and `balanced` animate at up to 2× and 1.5× DPR;
  * `low` reduces geometry;
  * `static` renders a single frame;
  * without WebGL, a CSS fallback is shown.

  Animation pauses when the tab is hidden; `prefers-reduced-motion` slows it to about 15 %.

## Data honesty (intentional differences from the mock-up)
The reference shows illustrative numbers. The app shows real values or says the feature is not built.
The QA fixture that reproduces the reference content is used only by the capture scripts and never ships.

| Reference | App | Why |
|---|---|---|
| `L3 CORE` | active profile (`EDGE-LITE`) | real configuration value |
| 84 % core load, CPU 34 %, MEM 57 %, GPU 28 % | live `/proc` values; GPU `—` | no portable GPU-utilisation source on the target Chromebook |
| Activity bars | last 30 CPU samples (2 s), auto-scaled | real history from the backend |
| `Listening…` | current Energy Core state (`Ready and waiting` when idle) | backend `core.state` event |
| Analyze data / Prepare report … | Guardian approval requests, or an empty state | the task engine is planned |
| Modules ACTIVE / READY / SYNCED | registry maturity (`PLANNED`, `BUILT`) | those engines are not built yet |
| Knowledge graph | capability dependency graph from the registry | knowledge-graph engine planned |
| Screen contents (agents, memory stores, models, devices …) | the capability behind each item and its real maturity | those features are planned |
| 3D heart model, perception photo with detections | "not built yet" / empty frame | no 3D viewer and no captured image exist |

**Working controls:**
* rail and dock items, and the top-bar agents, 3D, bell and settings icons: each opens its screen;
* clicking the Energy Core opens the core states;
* panel menus: system details, performance, all capabilities, models and Guardian;
* graph expand, module selection and approve/deny (local installs only);
* in screens: navigation tabs, settings (language, accent, core quality) and the proactive cards' actions.

**Disabled and marked "Planned — not implemented yet"** (tooltip and screen-reader label):
* the command bar's voice, input and send;
* window settings and search icons;
* 3D explanation player, modes and subjects;
* model auto-routing;
* device-control actions;
* navigation tabs whose feature does not exist yet.

## Remaining deviations and technical reasons
1. **Energy Core silk** is not stroke-identical (blocker 1 above). The reference is one rendered still; the app renders
   animated geometry, frozen at the fitted pose only in the canonical QA mode.
2. **No bloom post-process.** The reference's soft glow on silk edges needs an HDR bloom pass. It was left out to
   protect the frame budget on the Celeron/4 GB target. Glow is approximated with emissive blending and CSS light.
3. **Background photography** is approximated with gradients and SVG curves (blocker 2).
4. **Data-driven text and empty states** differ from the mock-up by design (table above).
5. **Responsive layout.** The stage scales uniformly and is letter-boxed on non-16:9 windows. The references contain
   no re-flowed phone layout, so none is implemented.
6. **Software WebGL only.** All captures and frame times are from SwiftShader. Behaviour on the real Chromebook GPU is unmeasured.

## Reproducing the QA
Requires Node with Playwright and Chromium (`npx playwright install chromium`) and Python 3 with Pillow and numpy.
```bash
pnpm --dir frontend build
```
```bash
node scripts/visual_qa/canonical.cjs out/dash.png
```
```bash
python3 scripts/visual_qa/compare.py docs/design/reference/hud-dashboard-1600x900.jpg out/dash.png out/dash scripts/visual_qa/regions/dashboard.json
```
Other captures: `--lang ar`, `--screen <id>` (one of the 13 sheet screens), `--size 1366x768`, `--dpr 2`,
`--resize-from 1600x900`, `--state thinking`.
```bash
node scripts/visual_qa/sheet.cjs out/sheet
```
```bash
node scripts/visual_qa/rtl_check.cjs out/rtl --size 1366x768
```
Frame cost per tier: build the lab pages, serve them, then run the probe.
```bash
pnpm --dir frontend exec vite build --config ../scripts/visual_qa/vite.lab.config.mjs --outDir ../out/lab
```
```bash
python3 -m http.server 5199 --bind 127.0.0.1 --directory out/lab
```
```bash
PERF_URL=http://127.0.0.1:5199/core-perf.html node scripts/visual_qa/perf_core.cjs
```
