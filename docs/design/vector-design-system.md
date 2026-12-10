# The V.E.C.T.O.R. design system

**Status:** in force since Phase C Day 1.1 (2026-12-10). It replaces the cyan HUD theme of the superseded
references in `docs/design/reference/` (kept as history only) and implements §4 of
[the interface spec](../immersive-interface-spec.md).

**Code:**
- `frontend/src/theme/tokens.css`: every colour, line, glow and type role.
- `frontend/src/theme/components.css`: the shared component classes.
- `frontend/src/components/ui/`: `Frame` and `Wordmark`.
- `frontend/src/theme/accent.ts`: the Appearance setting.

## 1. Where the look comes from

The owner's design language:
- pure black backgrounds;
- a golden/orange primary accent;
- amber luminous highlights;
- a controlled orange glow;
- white and neutral grey type;
- dark, elegant, transparent panels;
- refined futuristic type;
- precise thin borders and sophisticated lighting.

The values come from the two official references:

| Reference | What it gives |
|---|---|
| The official Orb art (`frontend/src/orb/assets/orb-identity-1330x1183.webp`) | The light ramp: ember (175, 85, 0), orange (239, 121, 47), gold (255, 213, 59) and a white-hot core (255, 246, 204). Of its clearly coloured pixels, 99.6 % have a hue between 0° and 60°. |
| The idle home reference (`docs/design/reference/official/hud-idle-1671x941.webp`) | The accent line, gold `#DCA43C` on pure black, and the type greys `#CECECE` and `#B6B6B6`. The clock bracket (a diagonal that runs into a horizontal line and fades) is the motif of every frame. |

**Concept boards.** The owner mentioned golden/orange interface concept boards. They are not in the
repository, and none was attached to the session that built this system: the images there were the cyan
dashboard and sheet, the Orb art and the idle home screen. If the boards are supplied, aligning to them is
mostly a change of tokens. Components read only tokens, so the screens follow automatically.

## 2. Tokens (`tokens.css`)

| Group | Tokens | Values and use |
|---|---|---|
| Gold ramp | `--vx-gold-50` … `--vx-gold-900` | `#fff6e0` white-hot, `#ffe7b0`, `#ffd27a` amber highlight, `#f2bd5c` lit accent, **`#dca43c` official accent**, `#c48a2c`, `#9c6a20`, `#6b4716`, `#3a260c`, `#1a1106` |
| Orb light | `--vx-orange`, `--vx-ember` | `#ef792f` (glow tint), `#af5500` |
| Neutrals | `--vx-white`, `--vx-grey-50` … `--vx-grey-900` | Pure greys with no tint. 200 and 300 are the home reference greys. |
| Surfaces | `--vx-bg`, `--vx-panel-fill(-2)`, `--vx-surface`, `--vx-surface-raised`, `--vx-scrim` | The background is exactly `#000000`. Panels are warm-black glass at 46 to 70 % opacity, dialogs and windows are 94 %, wells inside them are 3.5 % warm white, and the scrim is 72 % black. |
| Accent | `--vx-accent`, `--vx-accent-bright`, `--vx-accent-hot` | `gold-400`, `gold-300`, `gold-50`. Settings overrides only the first two. |
| Derived accent | `--vx-accent-glow` 45 %, `-line` 55 %, `-soft` 14 %, `-faint` 7 % | `color-mix()` of `--vx-accent`, so an accent change reaches every glow, line and fill |
| Lines | `--vx-line`, `--vx-line-2`, `--vx-line-3` | Warm white at alpha 0.085, 0.15 and 0.28: hairlines, not outlines |
| Light | `--vx-glow-sm`, `-md`, `-lg`, `-text` | Controlled glow. The large one is orange at 16 %. |
| Type colour | `--vx-text`, `-text-2`, `-text-dim`, `-text-faint` | Greys 50, 200, 400 and 500 |
| Status | `--vx-ok`, `--vx-warn`, `--vx-danger` | Healthy is gold (`gold-300`), warning is orange `#ff8a3d` and danger is red `#ff5b4d`. There is no green: the old green "operational" pill is retired. |
| Shape | `--vx-chamfer` 10 px, `--vx-radius` 6 px, `--vx-radius-sm` 4 px | Frames are chamfered; small controls are slightly rounded |
| Type | `--vx-font` (Inter), `--vx-font-clock` (Roboto), `--vx-t-*` roles | Labels are small, wide-tracked capitals (0.14 to 0.24 em). Values are light and tabular. Hierarchy comes from size and weight, not colour. |

`BRAND` in `frontend/src/theme/tokens.ts` repeats the palette for code; a test keeps it equal to `tokens.css`.

## 3. Components

| Component | Where | What it draws |
|---|---|---|
| `Frame` (`components/ui/Frame.tsx`) with the host class `vx-framed` | Dashboard panels, dialogs, workspace windows, the core strip, the command bar | An SVG hairline outline with the top-left and bottom-right corners cut, the **accent line** (a gold stroke down the chamfer that runs into the top edge and fades, with a soft glow), a short accent tail at the bottom-right corner and corner ticks. The glass fill is the host's `::before`, clipped to the same polygon. |
| Frame tones | `panel`, `lit`, `window`, `dialog`, `command` | Outline strength: neutral hairline, or 30, 36 or 60 % accent. `lit` is the Intelligence panel. |
| Frame shapes | `chamfer`, `hex` | `hex` is the pointed command bar, with a centred top highlight and a softer bottom one |
| `Wordmark` | Top bar, connect screen, window headers | "V.E.C.T.O.R." in white with gold separators. It is plain text, always left to right, and never translated. |
| `.vx-dot` | Status | Gold when healthy, orange for a warning, red for danger |
| `.vx-icon-btn`, `.vx-btn`, `.vx-tag`, `.vx-meter`, `.vx-check` | Everywhere | Grey at rest, gold on hover or focus, and pressed/built states in gold. Meters are a gold gradient with a glow. |

Workspace windows (`components/screens/ScreenWindow.tsx`) are laid out in the window pixels of the old design
sheet and are shown at up to 2× (`ScreenHost`). Their frame therefore uses a 7 px chamfer and a 0.6 px stroke
(`WINDOW_CUT`, `WINDOW_STROKE`), which keeps it a hairline once scaled.

## 4. Interaction states

| State | Look |
|---|---|
| Rest | Grey type, hairline border |
| Hover | Accent hairline and a 7 % accent fill. Icons turn `gold-300` with a small glow. |
| Current, pressed or selected | A gold border and gradient fill, plus a 2 px bright edge on the leading side (mirrored in Arabic). The text is white or white-hot. |
| Focus (keyboard) | A 1 px `gold-300` outline offset by 2 px, on every focusable element (`components.css`) |
| Disabled or planned | Grey 400 or 500 and never gold. The tooltip says "planned". |
| Text selection, scrollbars | A gold selection and thin gold scrollbars |

The microphone is planned and disabled: it is drawn dim and never as listening (§3 of the interface spec).

## 5. The Orb in the interface

The Orb identity rules (`docs/orb-identity-and-motion-spec.md`, I-1 to I-7) apply wherever an Orb appears.
The interface shows **only the official art**, translated and scaled uniformly:
- the stage Orb;
- the six cells of the core-states strip;
- the Settings preview;
- the screens of the platform and device illustrations.

The drawn "silk orbs" of the old design sheet are gone. Settings theme cards are now miniature panels in
their accent, and the Core Style choices are quality glyphs. Nothing is drawn beneath an Orb. The accent
setting changes interface chrome only: `src/orb/` reads no interface token, and a test checks this.

## 6. Accent setting (Settings › Appearance)

| Setting | Choices |
|---|---|
| Themes | Gold `#dca43c` (the default), Amber `#ffc24d`, Ember `#ef792f`, Platinum `#d9d4cc` |
| Swatches | `#dca43c`, `#f0c060`, `#ffc24d`, `#ffe08a`, `#ef792f`, `#d2643a`, `#d9d4cc` |

Every choice is warm or neutral. Choosing one sets `--vx-accent` and a 25 %-lighter `--vx-accent-bright`
on `<html>`; the default clears them.

A stored value that is not offered is ignored and removed at start-up. This includes the old cyan default
`#63e8f3` and the violet theme, so no setting can bring the retired look back.

## 7. Right to left

- Frames, the active-item edges, the clock bracket motif and the panel glows mirror in Arabic, so the accent
  line always starts at the title's side.
- The wordmark stays left to right inside its own isolate.
- Window headers mirror as a whole: emblem, wordmark, separator, title.

## 8. Rules for new interface work

- Use tokens and the shared components. Never write a raw colour in a component when a token exists.
- Every colour must be **neutral** (chroma under 0.03) or **warm** (hue 0–65° or 335–360°).
  `src/test/brand.test.ts` scans every stylesheet and component (`.css`, `.ts`, `.tsx`) and fails on a cool
  or green hex or `rgb()` literal, an `hsl()` literal or a cool named colour.
- Never draw an Orb: use the official art (`ORB_ART`, with `orbArtBox` for SVG).
- The idle home screen shows only the Orb, the clock and the date. Workspaces open on request.

## 9. Verification

| Check | Tool | Rule |
|---|---|---|
| **B-0** source identity | `frontend/src/test/brand.test.ts` (part of `pnpm test`, so CI runs it) | No cool or green colour anywhere in `frontend/src` (tests excluded). The palette constants match `tokens.css`, every offered accent is warm, retired accents are dropped, and the Orb reads no interface token. |
| **B-1** rendered identity | `scripts/visual_qa/brand_qa.sh` (`brand_check.py report`) | Over 44 captures, 0 clearly coloured pixels (brightest channel ≥ 40 and chroma ≥ 24) may have a hue outside the warm band. Pixels the official art itself carries are exempt only where the capture metadata gives the stage Orb's frame; they are reported as `art_exempt_px`. |
| B-2 accent presence | the same report | The gold/amber share of coloured pixels is reported, not gated |
| **B-3** visual regression | `brand_check.py regress` against `scripts/visual_qa/brand/baselines/*.webp` | 13 key views at half size, lossless. A view fails when more than 0.2 % of its pixels differ by more than 24 levels, when the mean difference exceeds 1.5 levels, or when it exceeds 1.0 level over the baseline's coloured pixels. |
| Home and Orb gates | `scripts/visual_qa/home_qa.sh` | V-1, V-2 and V-3 pass on all 11 captures, with thresholds unchanged. On views other than home, V-2's Orb region is limited to the Orb's box, because the gold interface is itself orange (`docs/capability-quality-gates.md`). |

The measured results of the first run, and the before and after images, are in
[`docs/verification/phase-c-day-1.1-rebrand.md`](../verification/phase-c-day-1.1-rebrand.md).
