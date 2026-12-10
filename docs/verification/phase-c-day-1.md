# Phase C Day 1 verification: the official Orb, the idle home screen and the measuring stick

**Base:** `60c134e` (Phase B). **Plan:** Day 1 of [the 7-day plan](../7-day-acceleration-plan.md), approved by
the owner with these decisions:

- the standalone art is the only colour reference: no redesign, no cyan, no red tint, no state-based colour;
- nothing beneath the Orb: no pedestal, base, platform, floor, support or reflection;
- the idle screen shows only the Orb, the clock and the date on pure black. The dashboard is kept and is
  opened on demand;
- the clock uses Latin digits;
- motion is Day 2; the voice (Supertonic 3, M3) stays inactive until its integration is verified.

**How everything below was produced:**
- mock model providers only, and no model was called;
- no paid service;
- one new package, a font (see *Dependencies*);
- the 16 workspaces were not started.

Every visual number comes from the production build (`frontend/dist`) captured in headless Chromium with
SwiftShader (software WebGL) on the development container. **Nothing here was measured on the reference
Chromebook.**

## The Day 1 items

| # | Item | Result | Evidence |
|---|---|---|---|
| 1 | Remove the obsolete cyan Orb and pedestal | Done. 29 files are deleted: `components/core/*` (9 files), the 3 core dev pages (6 files), and the core fitting tools (6 scripts plus `core_design/`, 14 files). The backdrop's spot, beams, floor and pool are gone, and the background tokens are `#000000`. three.js is in no chunk of the build. | *Removed*; build output |
| 2 | Integrate the official art | Done. `frontend/src/orb/` renders `orb-identity-1330x1183.webp`, byte-identical to the reference (sha256 `2d449539…e826`), with raw WebGL2, then WebGL1, then `<img>`. The Orb is only translated and uniformly scaled. | V-2 |
| 3 | Rebuild the idle home screen | Done. The app opens on `Home`: the Orb, the clock and the date. Ctrl/⌘+K or a click on the Orb opens the dashboard, and Esc returns home. | `app.test.tsx` › Home screen |
| 4 | Place the clock and date exactly | Done. Ink boxes within ±1 px; text ΔE 0.088 and 0.784; accent line within 0.21 px | V-1 |
| 5 | Pure black background | Done. 99.944 % of background pixels are exactly 0 and the maximum is 12. The reference itself has 99.749 % and a maximum of 55. | V-1 background |
| 6 | Screenshot comparison tool | Done. `canonical.cjs --view home`, `compare_home.py`, `home_qa.sh` and the region spec `regions/home-idle.json` | *Commands* |
| 7 | Capture at the reference viewport | Done, at 1671×941 CSS px with DPR 1 | V-1 |
| 8 | Pixel difference and SSIM | Whole frame: MAE 3.49, SSIM 0.950 (luma) and 0.939 (RGB), PSNR 26.26 dB, edge F1 0.988. 97.15 % of the difference is inside the Orb's box (see *Where the difference is*). | V-1 whole frame |
| 9 | Orb dimensions and position | Scale 0.698959 (art px → screen px); anchor (827.653, 447.147); 0.001 px and 0.002 % from the reference's own registration | V-1 Orb |
| 10 | No base or reflection | Nothing above 13/255 below the Orb in any of the 11 captures. The non-art residual is ≤ 1 level with WebGL. The 9 Core states leave the Orb pixel-identical. | V-3; *State matrix* |
| 11 | Frontend tests, typecheck and build | 85 tests pass; typecheck and build pass | C-5 |
| 12 | Backend and integration tests | See C-1 to C-4 and C-7 | *Gates* |

## Commands

```bash
cd frontend && pnpm install --frozen-lockfile && pnpm typecheck && pnpm test && pnpm build && cd ..
scripts/visual_qa/home_qa.sh <out-dir> <python>      # 11 captures, V-1/V-2/V-3; exit 1 on any failure
node scripts/visual_qa/canonical.cjs <out.png> --view home --fixture home-idle.json --size 1671x941
<python> scripts/visual_qa/compare_home.py <out.png> <out.json> <prefix>   # V-1 needs the reference; --ref - for the others
node scripts/device/selftest.cjs [out-dir]           # the device probe on this machine (not a device measurement)
```

`<python>` is the analysis environment of `scripts/visual_qa/orb/README.md` (OpenCV, NumPy, scikit-image)
plus SciPy and Pillow.

**The fixture.** `scripts/visual_qa/fixtures/home-idle.json` freezes the browser clock at the reference's
time (Thu 10 Dec 2026, 21:47:36, UTC). Playwright injects it, and it is never part of the app build. The plan's
`?fixture=hud-idle` became this QA-only fixture, so that no fixture code ships in the app.

## V-1: home screen against the reference (1671×941)

Reference: `docs/design/reference/official/hud-idle-1671x941.webp`. Capture:
`home-en-1671x941-webgl2.png`, sha256 `ff86a30e6b6301c7…`, copied to
[`c1-home-1671x941.png`](../design/qa/c1-home-1671x941.png).

| Check | Measured | Limit | Result |
|---|---|---|---|
| Orb NCC against the reference (orangeness) | 0.90053 | ≥ 0.88 | Pass |
| Orb anchor against the reference's registration | 0.001 px | ≤ 1 px | Pass |
| Orb scale against the reference's registration | 0.002 % | ≤ 0.5 % | Pass |
| Clock ink box (left, top, right, bottom error) | 1, 0, −1, 0 px | ≤ 1 px | Pass |
| Date ink box | −1, 0, 0, −1 px | ≤ 1 px | Pass |
| Text colour ΔE2000 (time, date) | 0.088, 0.784 | ≤ 3 | Pass |
| Accent line position (horizontal centre, diagonal) | −0.009, −0.206 px | ≤ 1 px | Pass |
| Accent line thickness (horizontal, diagonal FWHM) | +0.003, +0.005 px | ≤ 0.5 px | Pass |
| Background share exactly 0 | 0.99944 | ≥ 0.95 | Pass |
| Background maximum | 12 | ≤ 19 | Pass |

**The Orb NCC ceiling.** The art registered onto the reference gives 0.90053 with this tool's ECC registration.
That is the ceiling, and the capture reaches it. The 0.895 quoted in the gate table was the Phase A estimate,
made with a different registration; the threshold (≥ 0.88) is unchanged. The ceiling is below 1 because the
reference's Orb is a redder grade of the art:

| Mean L\*a\*b\* in the Orb's bounding box | L\* | a\* | b\* |
|---|---|---|---|
| Reference | 44.17 | 30.78 | 46.41 |
| Capture | 41.67 | 24.82 | 42.37 |

The ΔE2000 is 3.604. By the owner's decision, the art is the colour reference, so this difference stays.

**Orb geometry.**

| Measurement | Reference | Capture |
|---|---|---|
| ECC registration: scale x / y | 0.698813 / 0.699106 | 0.698976 / 0.698977 |
| ECC registration: rotation / shear | 0.0139° / 0.0922° | 0.0001° / 0.0001° |
| ECC registration: anchor | (827.652, 447.147) | (827.653, 447.147) |
| Orb bounding box (orangeness > 60) | [535, 148, 1141, 746] | [536, 150, 1136, 744] |

- **Declared frame:** origin (376.4742, 52.7658), scale 0.698959 (`HOME_PLACEMENT`: stage (792.486, 427.639), scale 0.669261 at 1600×900, × 1.044375).
- **Orb radius:** 417.5 art px × 0.698959 = 291.8 px.

**Whole frame** (reported, not thresholded):

| MAE | SSIM luma | SSIM RGB | PSNR | Edge F1 (P / R) | Structure | Pixels differing by > 8 |
|---|---|---|---|---|---|---|
| 3.49 | 0.950 | 0.939 | 26.26 dB | 0.988 (0.985 / 0.991) | 0.976 | 16.25 % |

### Where the difference is

| Region | Pixels | MAE | Share > 8 | Share of all difference | Max |
|---|---|---|---|---|---|
| Orb box [523, 134, 1161, 770] | 405,768 | 13.125 | 62.0 % | 97.15 % | 225 |
| Clock widget [0, 0, 345, 85] | 29,325 | 5.108 | 11.6 % | 2.73 % | 255 |
| Everything else | 1,137,318 | 0.005 | 0.04 % | 0.11 % | 49 |

- **Orb box:** almost all of the difference is the reference's redder grade.
- **Clock widget:** the remainder is glyph anti-aliasing (±1 px), plus the reference's compression noise around
  the bracket.
- **Everything else:** the maximum of 49 is a compression artefact in the reference near the Orb's box. The
  capture is 0 there.

Images: [side by side](../design/qa/c1-reference-vs-home.jpg),
[difference heat map](../design/qa/c1-diff-heatmap.png) and [clock at ×4](../design/qa/c1-clock-x4.png).

### Clock and date typography

The reference's face was identified by fitting rendered glyphs to the reference text in Chromium
(`scripts/visual_qa/fit_type.cjs`):

| Face | Clock correlation | Date correlation |
|---|---|---|
| Inter, the HUD's face | 0.702 | 0.795 |
| Roboto | 0.859 | 0.891–0.897 |

`CLOCK_TYPE` (in `ClockWidget.tsx`):

| Line | Weight | Size | Tracking | Fill |
|---|---|---|---|---|
| Time | Roboto Light 300 | 28.6 px | 0.06 em | rgb(244, 244, 244) |
| Date | Roboto Regular 400 | 14.4 px | 0.04 em | rgb(243, 243, 243) |

Digits are Latin in both languages. Arabic letter-spacing is 0, because tracking would break the cursive
joins.

### Accent bracket

The bracket is an SVG model: three additive layers (glow, soft, core) along a diagonal and a horizontal. It is
linear in its stop colours. The fit had two stages:

1. **Colours.** Per-knot bases were rendered in Chromium, and bounded least squares solved the stop colours
   against the reference (`home/bracket_bases.cjs`, `bracket_browser_fit.py`).
2. **Geometry.** A grid search ran through the real pipeline (`home/bracket_search.sh`): 45 variants of
   vertical offset, width and alpha.
   - Chosen: cy −0.6, w 1.15, alpha 0.
   - Fit-region MAE went from 1.728 to 0.872.
   - The maximum absolute error is 69.9, at the reference's compression blotches.

`home/bracket-fit.json` records the parameters. `bracket_export.py` regenerates `bracketModel.ts` byte for
byte from it.

| Accent line | Horizontal centre y | FWHM | End x | Peak red | Diagonal x at y = 30 | Slope dx/dy | Diagonal FWHM |
|---|---|---|---|---|---|---|---|
| Reference | 73.328 | 1.728 | 327.62 | 149 | 50.584 | 1.0142 | 1.702 |
| Capture | 73.319 | 1.731 | 328.15 | 151.5 | 50.378 | 1.0205 | 1.707 |

## V-2 and V-3 on every capture

V-2 is measured against the art, after the tool's own registration. V-3 has two checks:
- **Below:** the maximum of any pixel below the Orb's bounding box, outside text and panels.
- **Residual:** |capture − art drawn by a CPU emulation of the renderer's filter| outside the clock widget.

| Capture | Renderer | V-2 NCC | V-2 ΔE | Mirrored | Scale x / y | V-3 below | V-3 residual | Background (share 0 / max) | Pass |
|---|---|---|---|---|---|---|---|---|---|
| home en 1671×941 | WebGL2 | 1.0 | 0.0001 | 0.1243 | 0.698976 / 0.698977 | 12 | 1 | 0.99944 / 12 | Yes |
| home en 1671×941 | WebGL1 | 1.0 | 0.0001 | 0.1243 | same | 12 | 1 | 0.99944 / 12 | Yes |
| home en 1671×941 | `<img>` | 0.99856 | 0.1786 | 0.1226 | 0.699257 / 0.699087 | 12 | 47 (reported) | 0.99948 / 12 | Yes |
| home en, resized 1280×800 → 1671×941 | WebGL2 | 1.0 | 0.0001 | 0.1243 | same | 12 | 1 | 0.99944 / 12 | Yes |
| home ar 1671×941 | WebGL2 | 1.0 | 0.0001 | 0.1243 | 0.698976 / 0.698977 | 12 | 1 | 0.99944 / 12 | Yes |
| home en 1600×900 | WebGL2 | 1.0 | 0.0 | 0.1276 | 0.669280 / 0.669282 | 10 | 1 | 0.99942 / 10 | Yes |
| home en 1366×768 | WebGL2 | 1.0 | 0.0001 | 0.1417 | 0.571129 / 0.571131 | 9 | 1 | 0.99937 / 9 | Yes |
| home en 1280×800 at DPR 2 | WebGL2 | 1.0 | 0.0 | 0.0921 | 1.070815 / 1.070812 | 13 | 1 | 0.99942 / 13 | Yes |
| home en 1920×1080 | WebGL2 | 1.0 | 0.0 | 0.1125 | 0.803122 / 0.803125 | 12 | 1 | 0.99943 / 12 | Yes |
| dashboard en 1600×900 | WebGL2 | 1.0 | 0.0 | 0.1286 | 0.530025 / 0.530030 | 9 | 1 | not a gate | Yes |
| dashboard ar 1600×900 | WebGL2 | 0.99999 | 0.019 | 0.1286 | 0.530026 / 0.530031 | 9 | 1 | not a gate | Yes |

Limits:

| Gate | Limit |
|---|---|
| V-2 | NCC ≥ 0.99, ΔE ≤ 2, mirrored control < 0.5, rotation ≤ 0.05°, x/y scale ratio 1 ± 0.002 |
| V-3 below | ≤ 19 |
| V-3 residual | ≤ 2 with WebGL; reported only for `<img>`, where the browser's own resampler draws |

**Determinism.** The WebGL2, WebGL1 and resize captures are byte-identical to each other (sha256
`ff86a30e6b6301c7…`), and identical from run to run.

**Arabic.** The clock and the bracket mirror to the top right, the digits stay Latin, and the Orb is not
mirrored: [screenshot](../design/qa/c1-home-ar-1671x941.jpg).

**DPR 2.** At 1280×800 and DPR 2 the Orb is drawn at 1.07× the art's native size, interpolated from the art.
No detail is invented; zoom limits arrive with F-10.

## State matrix: no state changes the Orb

The dashboard was captured in all 9 Core states, with the state pushed over the mocked event stream:
startup, idle, listening, thinking, processing, executing, responding, alert and error.

- **V-2 and V-3:** every capture passes (NCC 1.0, ΔE 0.0, mirrored 0.1286; below 9, residual 1).
- **Against the idle capture:** the Orb disc (153,813 px) has a maximum difference of 0 and a mean ΔE2000 of
  0.0000 in every state.
- **The states did reach the page:** each one changes 7,451–9,789 pixels of the state text in the
  Intelligence panel (x 1182–1529, y 154–241).

By construction, `OrbLayer` has no state input. A state may later change only the intensity and timing of the
motion (spec I-7, Day 2).

The home screen makes no backend request (asserted in `app.test.tsx`). It does not mount `Shell`, the only
component that subscribes to `core.state` events, so its Orb cannot change with state.

This is the dashboard part of V-4. The full V-4 (home and every workspace, at motion phase 0) comes with the
motion on Day 2.

## No pedestal, base, floor or reflection

**Removed:**
- `components/core/environment.ts`, which built the pedestal, the reflective floor, the beams and the haze;
- the rest of the cyan renderer;
- the backdrop's spot, streaks, floor paths and pool ellipse, with their gradients. `Backdrop.tsx` now records
  that the background is pure black and that nothing may sit beneath the Orb.

**Measured:**
- below the Orb's bounding box, no capture exceeds 13/255;
- outside the clock, the capture differs from the art by at most 1 level (WebGL), so nothing else is drawn
  anywhere;
- by eye, every screenshot below shows the Orb alone on black.

## The dashboard after Day 1

The dashboard is the same `Shell`, now opened on demand:
- **Open:** Ctrl/⌘+K, or a click on the Orb.
- **Close:** Esc closes an open screen first, then returns home.
- **Conversation:** it lives in `App`, so a streaming answer survives a return home (`chat.test.tsx`).
- **The Orb:** drawn at `DASHBOARD_PLACEMENT` (stage (816, 378), scale 0.53), with V-2 and V-3 passing.
  Screenshot: [c1-dashboard-1600x900.jpg](../design/qa/c1-dashboard-1600x900.jpg).

Its chrome is still the cyan design until the workspaces are restyled (Days 5–6). Against the old cyan
reference, measured with the same `compare.py` on the previous commit's build and on this one:

| Group | SSIM before → after | Edge F1 before → after |
|---|---|---|
| Layout (area-weighted) | 0.761 → 0.549 | 0.829 → 0.831 |
| Panels | 0.775 → 0.687 | 0.809 → 0.820 |
| Typography | 0.502 → 0.436 | 0.974 → 0.974 |
| Icons | 0.540 → 0.460 | 0.969 → 0.969 |
| Navigation | 0.742 → 0.275 | 0.815 → 0.815 |
| Command bar | 0.765 → 0.735 | 0.965 → 0.975 |
| Top bar | 0.725 → 0.228 | 0.910 → 0.889 |
| Dock | 0.837 → 0.128 | 0.980 → 0.982 |

- **The "before" capture** reproduces the committed Round 3 report exactly: overall MAE 12.35, SSIM 0.732.
- **Edges are unchanged:** the layout, text and icons are where they were.
- **SSIM fell** where the reference shows its lit navy background or floor behind the chrome. The dock sits on
  the removed floor (mean luma 22.9 in the reference, 7.6 now), and the top bar sits under the removed beams.
- **This follows from the decisions:** the black background and the removal of everything beneath the Orb.
  V-3 must hold in every capture, and a navy background would not stay ≤ 19 below the Orb.

## Retired checks (listed, not silently deleted)

These checks targeted the superseded cyan references. They are retired with the reason recorded in the specs
themselves (`"retired"` in `regions/dashboard.json` and `regions/sheet.json`). `compare.py` still computes them,
so that history stays comparable, but marks them "retired: not a target".

| Check | Where | Replaced by |
|---|---|---|
| `core`, `core_geometry`, `core_material`, `core_lighting` groups and the `energy_core` region | `compare.py` + `regions/dashboard.json` | V-2 (Orb identity against the art) |
| `pedestal` group and region | Same | V-3 (nothing beneath the Orb) |
| `environment_lighting` (beams and floor) and `lighting_r2` groups | Same | V-3; the background checks of V-1 |
| `background` group (the reference's navy) | Same | V-1 background (pure black) |
| The `core` tile's `states` region (six cyan orb cells) | `sheet_compare.py` + `regions/sheet.json` | V-2 on the Core States cells (they show the art) |
| `fit_core.cjs`, `fit_shade.cjs`, `eval_fits.cjs`, `check_robust.cjs`, `core_gallery.cjs`, `perf_core.cjs`, `core_design/` | `scripts/visual_qa/` (deleted) | `compare_home.py`, `home_qa.sh`, `scripts/device/` |
| Dev pages `core-lab`, `core-gallery`, `core-perf` | `frontend/` (deleted) | None needed: the Orb has no fitted parameters |

## Changed tests (behaviour change, not weakening)

| Test | Change | Reason |
|---|---|---|
| `app.test.tsx` › "EnergyCore › maps unknown states to idle and exposes state accessibly" | Removed. Its assertions moved to "Core slot › maps unknown states to idle, exposes the state accessibly and opens Core States". | The `EnergyCore` component is deleted; the state mapping and the accessible state now live in `CoreSlot` |
| `app.test.tsx` › "lists Guardian items in the planner and the live state in Core States" | It asserts 6 `.vx-state-orb img` elements showing `ORB_ART.url`, instead of the cyan `.vx-state-fallback` cells | The cells show the official art in every state |
| `app.test.tsx` (`boot()`, plus a new `bootHome()`) and `chat.test.tsx` (`renderApp()`) | The helpers sign in and then open the dashboard by clicking the Orb, as the owner does | The app now opens on the home screen |

New tests:

| Test | What it covers |
|---|---|
| `app.test.tsx` › Home screen (4 tests) | Only the Orb, clock and date, with nothing of the dashboard; Ctrl+K or the Orb opens the workspaces; Esc closes a screen first, then returns home; Latin digits in en and ar |
| `chat.test.tsx` | A streaming answer and its connection survive a return home |
| `orb.test.ts` (9 tests) | The art's hash and size; placement reproduces the measured registration; only translation and uniform scale at any viewport and DPR; the `<img>` fallback gets the WebGL frame; the hit circle; the canvas backing store (3 tests) |
| `device.test.ts` (6 tests) | Quantiles; summaries; frame statistics; resource accounting; the first-frame mark recorded once; the probe still runs when the frame never comes |

Vitest count: **85** (client 5, device 6, orb 9, chat 31, app 34). It was 65 before Phase C.

## Defects found and fixed during Day 1

1. **Product bug: canvas resolution under device-scale emulation.** Chromium reports
   `devicePixelContentBoxSize` in CSS px when DPR is emulated, so at DPR 2 the canvas stayed 1280×800. V-2 NCC
   was −0.60 and the V-3 residual 255.
   - **Fix:** `backingSize()` trusts the device box only when it agrees with CSS × DPR within 1 px. The canvas
     is now 2560×1600, and V-2 is 1.0.
   - **Tests:** 3.
2. **Tool: `<img>` fallback.** Chromium draws an `<img>` into its rectangle snapped to whole device pixels.
   - **Fix:** `canonical.cjs` records the snapped frame, `[round(l), round(t), …]`, and its source.
   - **Result:** NCC went from 0.9843 to 0.99856.
3. **Tool: clock widget box.** The box was not scaled to the viewport, which failed V-3 at 1920×1080.
   - **Fix:** `capture_box()` maps reference boxes through the stage fit and DPR, mirrored for RTL.
4. **Tool: HUD masks on the dashboard.** The command bar's glow reaches 13 px outside its box.
   - **Fix:** the masks are widened by 18 CSS px, the largest outer box-shadow blur in the dashboard (panels
     18 px, command bar 16 px), and scaled by DPR.
5. **Tool: device summary.** `scripts/device/summarise.py` judges each file only on the gate it was saved for.
   - P-1 is judged on cold-start runs only.
   - A P-2 file without a run is reported as "not run".

## Dependencies

- **Added:** `@fontsource/roboto` **5.3.1** (exact; OFL-1.1; lockfile integrity sha512). It is the reference's
  clock face. Only latin-300 and latin-400 are imported: woff2 files of 22.07 kB and 21.88 kB in the build.
- **Kept:** `three` 0.170, per the 3D evaluation §4.2, for the future 3D workspaces. Nothing imports it now and
  no chunk contains it. Removing it or keeping it is decided with the geometry preview (Day 6).
- No other package was added, removed or upgraded. No model weights.

## Bundle (C-5)

| Asset | Before (`60c134e`) | Day 1 |
|---|---|---|
| Main JS (gzip) | 287.75 kB (89.80 kB) | 298.42 kB (94.69 kB) |
| Lazy three.js renderer chunk | 513.47 kB (131.77 kB gzip) | None |
| CSS (gzip) | 51.63 kB | 50.25 kB (10.50 kB) |
| Orb art | — | 274.14 kB (webp, unmodified) |
| Device probe chunk | — | 9.42 kB (4.19 kB gzip), loaded only with `?bench=` |

**Home screen load** (self-test, development machine):
- JS: 298,420 bytes in 1 file;
- CSS: 50,252 bytes;
- fonts: 67,620 bytes in 3 files (Roboto 300, Roboto 400, Inter 400);
- the art: 274,140 bytes.

## Chromebook harness (F-18): prepared, not run

**What exists:**
- **Probe:** `frontend/src/device/` is a lazy chunk, loaded only by `?bench=p1` or `?bench=p2` and only after
  the first Orb frame is on screen. Nothing is sent anywhere; the owner downloads a JSON file.
- **First-frame marks:** `vx:orb-first-frame`, and `vx:orb-first-frame-presented` two frames later
  (`frontend/src/orb/firstFrame.ts`).
- **Scripts in `scripts/device/`:** the owner's procedure (`README.md`), `summarise.py` (P-1 and P-2
  thresholds, evaluated only for results measured in ChromeOS), and `selftest.cjs`.

**Development self-test** (SwiftShader, Linux; **not a device measurement**). `summarise.py` reports both runs
as "not ChromeOS: no gate is evaluated". On synthetic ChromeOS inputs it returns PASS at 373 ms, and FAIL with
exit 1 at 2,500 ms.

| Probe | Result |
|---|---|
| P-1 | First Orb frame presented at 446 ms; JS 298,420 bytes; WebGL2 available; WebGPU unavailable (`requestAdapter()` returned null) |
| P-2 static redraw (3 s at 1366×768) | 20.11 fps; p95 66.7 ms; no GPU timer query (`EXT_disjoint_timer_query_webgl2` unavailable) |

**No P gate is claimed.** P-1 and P-2 stay open until the owner runs the README procedure on the reference
Chromebook. The P-2 thresholds apply to the motion tiers (Day 2), and the Orb is still on Day 1.

## Not done on Day 1 (by plan or found)

- **Quality tiers and reduced motion.** The Orb has no motion yet, so every device already gets the static art
  that M-4 requires. Tiers and the reduced-motion path arrive with the motion on Day 2.
- **The indicator slot beside the clock** comes with the permission framework (F-09, Day 3). The reference
  shows none.
- **The full V-4 state matrix** (home and every workspace) comes on Day 2; the dashboard part is above.

## Gates

| Gate | Command | Result |
|---|---|---|
| C-1 | `ruff check src tests`; `ruff format --check src tests` | Clean ("All checks passed!"; 314 files already formatted) |
| C-2 | `mypy` | No issues in 279 source files |
| C-3 | `lint-imports` | 24 contracts kept, 0 broken |
| C-4 | `pytest --cov=vector` | **1021 passed**, 1 warning, 464.5 s. Coverage 89 % (36,437 statements, 2,994 missed), the same as before Phase C. The backend changed only in its registry YAML. |
| C-5 | `pnpm typecheck`, `pnpm test`, `pnpm build` | Pass: 85 tests; bundle above |
| C-6 | `python3 scripts/scan_secrets.py`; no weights; no new file > 5 MB | 614 files, 0 findings. No `*.onnx`, `*.bin` or `*.safetensors`. The largest new file is `c1-home-1671x941.png` (761 kB); the new QA images total 2.84 MB. |
| C-7 | GitHub Actions on the pushed commit | Run 48533388737 on `db8f052`: all 5 jobs passed. They are Backend (Python 3.12), Backend (Python 3.13), Backend scientific extras, simulation and engineering (Python 3.12), Frontend, and Security. |
| V-1 | `home_qa.sh` (home en 1671×941) | Pass |
| V-2, V-3 | `home_qa.sh` (11 captures) and the 9-state matrix | Pass in all 20 |
| D-1, D-3 | Feature registry F-01, F-03, F-04, F-18; capability registry | Updated (below) |

**Registry.**

| ID | Change |
|---|---|
| `hud.orb_identity` | New, M2 |
| `hud.home` | New, M2 |
| `hud.energy_core` | Re-scoped to the state machine and lowered from M3 to M2: its M3 described the superseded renderer, and the Orb is now `hud.orb_identity` |

Counts: 19 × M3, 24 × M2, 30 × M1 (73).

## Screenshots

| File | What |
|---|---|
| [`c1-home-1671x941.png`](../design/qa/c1-home-1671x941.png) | The home screen at the reference viewport (the measured capture) |
| [`c1-reference-vs-home.jpg`](../design/qa/c1-reference-vs-home.jpg) | Reference and capture side by side |
| [`c1-diff-heatmap.png`](../design/qa/c1-diff-heatmap.png) | \|reference − capture\| × 4 (maximum over the channels), greyscale |
| [`c1-clock-x4.png`](../design/qa/c1-clock-x4.png) | Clock widget magnified ×4. Top to bottom: reference, capture, \|difference\| × 4 |
| [`c1-orb-identity.jpg`](../design/qa/c1-orb-identity.jpg) | The Orb's box. Left to right: reference, capture, the art through a CPU emulation of the renderer's filter, \|capture − art\| × 32 |
| [`c1-home-ar-1671x941.jpg`](../design/qa/c1-home-ar-1671x941.jpg) | Arabic home |
| [`c1-dashboard-1600x900.jpg`](../design/qa/c1-dashboard-1600x900.jpg) | The dashboard, opened on demand, with the official Orb |

## Remaining defects and limits

1. **The reference's Orb is redder than the art** (ΔE 3.6). The art is used, by the owner's decision, so the
   Orb NCC against the reference stays at its 0.9005 ceiling.
2. **Accent bracket residual.** The maximum absolute error of 70 sits on the reference's compression blotches.
   The mean error in the fit region is 0.87.
3. **Glyph anti-aliasing** differs within ±1 px of the ink boxes. This is font rasterisation and cannot be
   matched exactly from a compressed reference.
4. **There is no reference for the Arabic home.** Its layout is mirrored by rule, and only V-2, V-3 and the
   background are measured.
5. **The dashboard chrome is still the cyan design**, and its SSIM against the old reference fell (see above)
   until the restyle.
6. **No motion yet** (Day 2); the indicator slot is deferred to F-09.
7. **Nothing is measured on the reference Chromebook.** P-1 and P-2 need the owner.
8. **`three` remains a dependency** that nothing imports.
9. **At 1280×800 and DPR 2** the Orb is 1.07× the art's native size: interpolated, with no invented detail.
