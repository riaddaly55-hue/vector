# Phase C Day 1.1 verification: the V.E.C.T.O.R. identity across the whole interface

**Base:** `2ab3625` (Phase C Day 1 with its CI results).

**Request:** the owner's "complete interface rebranding" (2026-12-10). The Orb was replaced on Day 1, but the
interface around it still used the old cyan/teal identity. The whole application must now take the official
identity:
- pure black;
- a golden/orange primary accent and amber highlights;
- a controlled orange glow;
- white and neutral-grey type;
- dark, transparent panels with precise thin borders.

This must be done by reworking the hierarchy, components, lighting, borders, transparency and states, not by
a colour replacement. The request also fixes these conditions:
- the Orb stays exactly as approved, with nothing beneath it;
- the idle screen still shows only the Orb, the clock and the date;
- the existing screens are restyled, not duplicated, and keep their functionality and data;
- centralised tokens and reusable components, visual regression tests, before/after screenshots, and proof
  that no cyan remains in the active interface.

**How everything below was produced:**
- no new package;
- mock model providers only, and no model was called;
- no paid service.

`frontend/src/orb/` and `frontend/src/components/home/` are untouched (`git diff` is empty for both). Every
visual number comes from the production build captured in headless Chromium with SwiftShader in the
development container. **Nothing here was measured on the reference Chromebook.**

**The concept boards.** The request says to use "the previously supplied golden/orange interface concept
boards". No such boards were available:
- the images in this session were the cyan dashboard, the cyan design sheet, the official Orb art and the
  idle home reference;
- the 37-page specification PDF contains no images;
- nothing like them is in the repository.

So the system is derived from three sources: the official Orb art (the light ramp), the idle home reference
(black, the type greys and the gold accent bracket) and the owner's written design language. Every colour is
a token in `frontend/src/theme/tokens.css`. If the boards are supplied, aligning to them is mostly a change
of tokens.

## The fourteen requested areas

| # | Area | What changed | Evidence |
|---|---|---|---|
| 1 | Global navigation and side rail | Grey line icons that turn `gold-300` with a small glow on hover. The current item is a chamfered glass tile lit from its leading edge (mirrored in Arabic). | `c2-hover-states.jpg`; dashboard captures |
| 2 | Top bar and status indicators | The `Wordmark` component (white letters, gold separators); small wide-tracked grey capitals for the core and status; a gold status dot (orange for a warning, red for danger; no green); grey icons that turn gold on hover | `c2-dashboard-*.jpg` |
| 3 | Dashboard cards | `Panel` draws a `Frame`: warm-black glass with a hairline outline, cut top-left and bottom-right corners, a gold accent line that runs down the chamfer into the top edge and fades, a short tail at the opposite corner and corner ticks | `c2-dashboard-*.jpg` |
| 4 | System metrics | A gold ring with fine ticks; thin gold meters on dark tracks; light, tabular values | dashboard |
| 5 | Activity visualisation | Gold bars, amber at the peaks | dashboard |
| 6 | Module lists | Grey rows with a framed hover state and a gold-framed current row. The state tags are grey capitals, and built states are gold. | `c2-hover-states.jpg` |
| 7 | Intelligence panels | The `lit` frame tone; the waveform follows the accent | dashboard |
| 8 | Task lists | Gold check circles. The Guardian approval actions (risk tier, Approve, Deny) are revealed on hover or focus as before and are restyled; their behaviour is unchanged. | `c2-hover-states.jpg` |
| 9 | Knowledge graphs | Gold nodes and links, amber hubs with a soft glow, colours from classes | dashboard; graph dialog |
| 10 | Command input and microphone | A hex-shaped command bar (`Frame` shape `hex`). The microphone stays disabled and labelled "planned", drawn dim and never as listening. The send button is grey and turns gold on hover. | dashboard |
| 11 | Bottom navigation | Grey dock items that turn gold on hover, and a gold underline on the current item | `c2-hover-states.jpg` |
| 12 | Buttons, icons, selections and hover | Shared `.vx-btn`, `.vx-icon-btn`, `.vx-tag`, `.vx-check` and `.vx-meter`; a gold keyboard focus ring on every focusable element; gold text selection; thin gold scrollbars | `components.css` |
| 13 | Dialogs and contextual workspaces | `Drawer` uses the `dialog` frame tone. The conversation drawer, the 13 workspace windows (`ScreenWindow`, with the wordmark in the header; the violet theme is removed) and the core-states strip are framed the same way. | `c2-dialogs-before-after.jpg`, `c2-screens*.jpg` |
| 14 | All existing functional screens | Agents, Core states, Device, Explain in 3D, Memory, Models, Perception, Performance, Planner, Platforms, Proactive, Research and Settings, in English and Arabic, with every position and size kept. Wherever an orb appears (Core states, the Settings preview, Platforms, Device), it is now the official art, scaled uniformly and clipped to the screen. The drawn "silk orb" stand-ins are deleted. | `c2-all-views-after.jpg` |

**Settings › Appearance.** The themes are now Gold (the default), Amber, Ember and Platinum, and every swatch
is warm or neutral. A stored accent that is not offered, such as the old cyan default `#63e8f3` or the violet
theme, is ignored and removed at start-up. No setting can bring the retired look back.

**Idle home screen.** It is unchanged. It still shows only the Orb, the clock and the date, and the
dashboard and workspaces still open only on request (Ctrl/⌘+K or a click on the Orb). The B-3 home capture
of the old build equals the new one exactly. The V-1 figures equal Day 1's (see *Home and Orb gates*).

The design system is documented in [`../design/vector-design-system.md`](../design/vector-design-system.md):
- sources;
- tokens;
- components;
- interaction states;
- the Orb in the interface;
- the accent setting;
- RTL;
- rules for new UI.

## Commands

```bash
cd frontend && pnpm install --frozen-lockfile && pnpm typecheck && pnpm test && pnpm build && cd ..
scripts/visual_qa/brand_qa.sh <out-dir> <python>                     # B-1 on 44 views, B-3 on 13; exit 1 on any failure
scripts/visual_qa/brand_qa.sh <out-dir> <python> --update-baselines  # only after an intended design change; review every image
scripts/visual_qa/home_qa.sh <out-dir> <python>                      # V-1, V-2, V-3 on 11 captures
<python> -I scripts/visual_qa/brand_check.py report <out.json> <capture.png>...
```

`<python>` is the analysis environment of `scripts/visual_qa/orb/README.md`.

`brand_qa.sh` captures with `canonical.cjs`, which now takes two new options:
- `--drawer <system|modules|guardian|graph|chat>` (the conversation drawer uses `fixtures/chat-drawer.json`);
- `--hover <selector>`.

## B-0: no cool colour in the source (`frontend/src/test/brand.test.ts`, 9 tests, part of CI)

What the test checks:
- It walks every `.css`, `.ts` and `.tsx` file under `frontend/src` except `test/`.
- Every hex and `rgb()` literal must be neutral (chroma < 0.03) or warm (hue 0–65° or 335–360°). `hsl()` and
  cool named colours (cyan, teal, turquoise, aqua, blue…) are refused.
- The retired values (`#63e8f3`, `#2ad8ec`, `#0e9ec0`, `#a27bff`, `#2f9bff`, `#5fd6b0`, `#3fe08a`, `#5d6b78`)
  are classified off-brand; the palette, neutrals, orange and red are classified on-brand.
- `BRAND` in `tokens.ts` equals `tokens.css`. The default accent is `gold-400`, and `--vx-accent` is
  `var(--vx-gold-400)`.
- Every offered accent and its brightened mix is warm. `applyAccent` refuses `#63e8f3` and persists nothing.
  `storedAccent` drops `#a27bff`.
- Nothing in `src/orb/` reads `--vx-` tokens or the theme modules.

**Sanity check:** adding `.vx-probe { color: #63e8f3; border-color: teal; }` to `screens.css` made the test
fail with both findings. The file was then restored.

**Result:** pass. Under `src`, the only off-brand literal is the deliberate `#63e8f3` in
`test/app.test.tsx`, which proves that a stored retired accent is dropped.

## B-1 and B-2: the rendered interface (44 views)

`brand_check.py report` counts the clearly coloured pixels (brightest channel ≥ 40 and chroma ≥ 24, of 255)
whose hue lies outside the warm band.

The only exemption is a pixel that the official art itself carries. It applies only where the capture's
metadata gives the stage Orb's frame, and is reported as `art_exempt_px`. The art has 17 such pixels: 14 pale
yellow-green highlights at 65–75° and 3 at 300–335°.

B-2 is the share of coloured pixels in the gold/amber band (20–55°). It is reported, not gated.

"Before" is the cyan build at the base commit. "After" is the final run of this build.

| View | Off-brand px before (EN / AR) | After (EN / AR) | Gold share before → after (EN) |
|---|---|---|---|
| Idle home | 0 | 0 (1 art pixel exempt) | 0.63 → 0.63 |
| Dashboard | 20,449 / 20,252 | 0 / 0 | 0.55 → 0.69 |
| System dialog | 6,292 / 6,136 | 0 / 0 | 0.77 → 1.00 |
| All capabilities dialog | 10,754 / 10,486 | 0 / 0 | 0.00 → 1.00 |
| Guardian dialog | 6,694 / 6,355 | 0 / 0 | 0.84 → 1.00 |
| Knowledge graph dialog | 10,918 / 10,976 | 0 / 0 | 0.00 → 1.00 |
| Conversation | 9,691 / 9,764 | 0 / 0 | 0.15 → 1.00 |
| Agents | 47,898 / 48,014 | 0 / 0 | 0.29 → 0.94 |
| Core states | 44,810 / 45,047 | 0 / 0 | 0.55 → 0.86 |
| Device | 84,656 / 84,971 | 0 / 0 | 0.19 → 0.93 |
| Explain in 3D | 273,791 / 274,671 | 0 / 0 | 0.00 → 1.00 |
| Memory | 52,018 / 52,112 | 0 / 0 | 0.30 → 0.94 |
| Models | 56,012 / 56,218 | 0 / 0 | 0.26 → 0.95 |
| Perception | 49,409 / 49,357 | 0 / 0 | 0.28 → 0.94 |
| Performance | 68,122 / 68,210 | 0 / 0 | 0.20 → 0.95 |
| Planner | 61,258 / 61,339 | 0 / 0 | 0.27 → 0.93 |
| Platforms | 100,276 / 98,386 | 0 / 0 | 0.15 → 0.92 |
| Proactive | 80,680 / 80,543 | 0 / 0 | 0.18 → 0.96 |
| Research | 58,090 / 55,674 | 0 / 0 | 0.20 → 0.96 |
| Settings | 92,631 / 93,060 | 0 / 0 | 0.16 → 0.90 |
| 5 hover states (rail, top bar, module, task, dock; EN) | 20,449 to 20,778 | 0 each | 0.55 → 0.69 |

**Failing views:** 43 of 44 before, **0 of 44 after**.

The home screen passes in both builds because it was already orange. The pixel exempted on it is at
(784, 429), rgb(247, 253, 182), hue 65.1°: a highlight of the official art, which may not be recoloured.

The dashboard's gold share is 0.69 because of the Orb, not the interface. In the final English capture,
all 22,499 coloured pixels outside the Orb's box are in the gold/amber band (a share of 1.0). Every hue outside
the band is the Orb's own: 50,048 deep-orange pixels below 20° and 389 above 55°, all inside its box.

## B-3: visual regression (13 key views, `scripts/visual_qa/brand/baselines/`)

**The baselines.**
- They are half-size, lossless WebP (1.34 MB in total), generated from this build and reviewed image by image.
- The views: idle home; dashboard EN and AR; Core states; Settings EN and AR; Platforms; Explain in 3D;
  Performance; Research; conversation; All capabilities; module hover.

**The rule.** A view fails if any of these holds:
- more than 0.2 % of its pixels differ by more than 24 levels;
- the mean absolute difference exceeds 1.5 levels;
- the mean absolute difference over the baseline's coloured pixels exceeds 1.0 level.

The last criterion catches a hue drift that is too small to move the other two.

| Run | Result |
|---|---|
| Final run of this build | 13 / 13 pass. Twelve views are 0.0 on all three figures. Platforms is 0.001 % / 0.005 / 0.096 (see below). |
| Earlier run of the same build | 13 / 13 pass, all three figures 0.0 |
| The old cyan build | 12 / 13 fail: 4.5 % to 40 % of pixels over 24 levels, coloured mean 7.8 to 59.0. Home passes with 0.0, which shows the rebrand left the home screen pixel-identical. |
| A dashboard panel moved 3 px (synthetic) | Fail: 0.321 % over 24 levels |
| Gold pixels' green channel raised (Settings, synthetic) | 4 %: pass (coloured mean 0.613). 6 %: pass (0.987). 8 %: fail (1.357). 12 %: fail (2.095). |

**Run-to-run variation.** Between the two runs of the same build, 2,245 pixels of the Platforms capture
differed, by up to 57 levels. All of them lie inside the two small device screens, where Chromium draws the
1330 px official art at about 40 px. That downscale is not bit-stable between runs; the images look the same.
At half size this is 0.001 % of pixels over 24 levels, about 200 times below the limit.

Sixteen other views differed by at most 5 levels, in 34 to 109 pixels near the side rail (mirrored in
Arabic). That is far below the 24 levels that count.

**When the baselines must be regenerated.** The baselines belong to the capture toolchain: the container's
Playwright Chromium with SwiftShader. After an intended design change or a toolchain change, regenerate them
with `--update-baselines` and look at every image before committing it.

**CI.** CI has no browser job, so B-1 and B-3 run locally, like `home_qa.sh`. B-0 runs in CI.

## Home and Orb gates (`home_qa.sh`, 11 captures)

All 11 captures pass V-1, V-2 and V-3, with thresholds unchanged.

**The home screen.** The V-1 figures equal Day 1's:
- Orb NCC 0.90053, which is the art's own ceiling;
- text ΔE 0.784;
- background 99.944 % exactly 0, maximum 12;
- whole-frame MAE 3.49, SSIM 0.950, edge F1 0.988.

**The dashboard (English and Arabic).**
- V-2: NCC 1.0, ΔE 0.0, mirrored control 0.1286. The residual against the CPU emulation of the renderer is at
  most 1 level.
- V-3: nothing above 9 below the Orb.

**Measuring-tool correction: V-2's Orb region on other views.** The first run of the restyled build failed
V-2 on both dashboards, with NCC 0.653 (English) and 0.670 (Arabic). The Orb itself was intact: its mean and
per-pixel ΔE against the art were 0.0.

The cause was the definition of the region. V-2 measures the "Orb region" as every orange pixel (R − B > 40)
outside the HUD boxes. That held while the interface was cyan. With the gold interface, the backdrop's lit
arc at the left edge of the dashboard, x ≈ 30 px and about 800 px from the Orb, entered the region.

`compare_home.py` now limits the region on views other than home to the Orb's box: the art's support mapped
by the declared frame, plus the mask's 2 px dilation. This is not a loosening:
- the box holds every pixel the renderer can draw;
- the home screen is measured exactly as before, and its figures did not change;
- no threshold changed.

The change is recorded in `docs/capability-quality-gates.md`.

## Retired checks

`scripts/visual_qa/regions/dashboard.json` and `sheet.json` score similarity to the cyan reference images.
The owner replaced that identity, so a high score there would now mean the wrong identity. Their remaining
groups and regions are retired explicitly, with the Day 1.1 reason:
- dashboard: layout, panels, typography, icons, navigation and command bar, and every region;
- sheet: all 13 tiles.

They are still computed, so earlier reports stay comparable. The identity is measured by B-0 to B-3 instead.

## Changed tests

| Test | Change | Reason |
|---|---|---|
| `app.test.tsx` › "applies and stores a warm accent and the core style from Settings > Appearance" | Rewritten from the accent test | The themes changed from Cyan, Violet and others to Gold, Amber, Ember and Platinum. The test now also checks that the radios offer no cool theme, that choosing Ember leaves the Orb layer's markup unchanged, and that the preview shows the official art. The core-style (quality) part is unchanged. |
| `app.test.tsx` › "drops a stored retired accent (the old cyan default) and starts in the official gold" | New | A user who had saved the old default must not keep the cyan look |
| `brand.test.ts` | New file (9 tests) | B-0 |

No test was removed, skipped or loosened. The count went from 85 on Day 1 to 95.

## Files

**New:**
- `frontend/src/components/ui/Frame.tsx` and `Wordmark.tsx`;
- `frontend/src/theme/components.css`;
- `frontend/src/test/brand.test.ts`;
- `scripts/visual_qa/brand_check.py`, `brand_qa.sh`, `brand/baselines/` (13 files) and
  `fixtures/chat-drawer.json`;
- `docs/design/vector-design-system.md`;
- this document and the `docs/design/qa/c2-*.jpg` images.

**Restyled:**
- `theme/tokens.css` and `tokens.ts` (`BRAND`), `global.css`, `screens.css` and `accent.ts`;
- `Panel`, `Drawer`, `IntelligencePanel`, `KnowledgeGraphPanel` and `SystemPanel`;
- `Shell` and `Backdrop`; `App` (the connect screen);
- `ScreenWindow`, `CoreStates`, `illustrations`, `system` and `workspace`;
- `screenMessages` (the theme names in English and Arabic);
- `dev/sheetQa.tsx` (its QA background is now `#000`, caught by B-0).

**Tooling:** `canonical.cjs` (`--drawer`, `--hover`), `compare_home.py` (the V-2 region above),
`compare.py` (a docstring note) and the two region specs.

**Documentation:**
- `capability-quality-gates.md` (the B gates and the V-2 note);
- `7-day-acceleration-plan.md`, `current-project-state.md`, `immersive-interface-spec.md`,
  `new-feature-registry.md` (F-21), `design/hud-fidelity.md` and `README.md`;
- `backend/src/vector/config/capabilities.yaml` (the `hud.shell` notes).

**Bundle:**
- main JS: 298.42 kB (94.69 kB gzip) → 301.63 kB (95.49 kB gzip);
- CSS: 50.25 kB (10.50 kB gzip) → 65.69 kB (11.53 kB gzip).

## Before and after

| Image | Contents |
|---|---|
| [`c2-dashboard-before-after.jpg`](../design/qa/c2-dashboard-before-after.jpg) | Dashboard, English |
| [`c2-dashboard-ar-before-after.jpg`](../design/qa/c2-dashboard-ar-before-after.jpg) | Dashboard, Arabic |
| [`c2-screens-before-after.jpg`](../design/qa/c2-screens-before-after.jpg) | Settings, Platforms, Explain in 3D, Research |
| [`c2-screens2-before-after.jpg`](../design/qa/c2-screens2-before-after.jpg) | Core states, Performance, Memory, Device |
| [`c2-dialogs-before-after.jpg`](../design/qa/c2-dialogs-before-after.jpg) | Conversation, All capabilities, Guardian, System |
| [`c2-hover-states.jpg`](../design/qa/c2-hover-states.jpg) | Rest and hover: rail item, top-bar icon, module row, task row (Guardian approval actions), dock item |
| [`c2-all-views-after.jpg`](../design/qa/c2-all-views-after.jpg) | All 44 views of B-1, after |

![Dashboard before and after](../design/qa/c2-dashboard-before-after.jpg)

![Workspace windows before and after](../design/qa/c2-screens-before-after.jpg)

## Gates

| Gate | Command | Result |
|---|---|---|
| C-1 | `ruff check src tests`; `ruff format --check src tests` | Clean ("All checks passed!"; 314 files already formatted) |
| C-2 | `mypy` | No issues in 279 source files |
| C-3 | `lint-imports` | 24 contracts kept, 0 broken |
| C-4 | `pytest` | **1021 passed**, 1 warning, 278 s, the same count as Day 1. The backend changed only in its registry YAML. In CI's base job (C-7): 914 passed and 107 skipped (the scientific extras, run in their own job), with 85 % coverage including branches. These figures are identical to Day 1's CI run. |
| C-5 | `pnpm typecheck`, `pnpm test`, `pnpm build` | Pass: 6 files, 95 tests; bundle above |
| C-6 | `python3 scripts/scan_secrets.py`; no weights; no new file > 5 MB | 651 files (every staged file), 0 findings. No `*.onnx`, `*.bin` or `*.safetensors`. The largest new file is `c2-all-views-after.jpg` (410 kB). The new images total 2.58 MB: 1.24 MB of composites and 1.34 MB of baselines. |
| C-7 | GitHub Actions on the pushed commit | Run 48635216229 on `e7ed8fd`: all 5 jobs passed. They are Backend (Python 3.12), Backend (Python 3.13), Backend scientific extras, simulation and engineering (Python 3.12), Frontend, and Security. Run 48636319237 on `327fa01`, the commit that records these results, also passed all 5 jobs (noted on Phase C Day 2). |
| B-0 | `brand.test.ts` | Pass |
| B-1 | `brand_qa.sh` | Pass: 0 off-brand pixels in 44 views |
| B-3 | `brand_qa.sh` | Pass: 13 / 13 |
| V-1, V-2, V-3 | `home_qa.sh` | Pass: 11 / 11 |

## Not done, and limits

- **The concept boards** were not available (see the top of this document).
- **The Chromebook.** Nothing was measured on it; P-1 and P-2 are still prepared, not run.
- **Browser gates in CI.** B-1, B-3 and the V gates run locally, not in CI. Their baselines are tied to the
  container's Chromium and SwiftShader.
- **Owner acceptance.** Day 2 (motion) has not started. It waits for the owner's visual acceptance of Day 1
  and this restyle.
