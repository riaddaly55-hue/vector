# Orb identity and motion specification

**Status:** Under Review. This spec was written on 2026-12-09 from measurements of the official references.
Nothing in it is implemented yet. The current Energy Core renderer conflicts with it; see section 4.

**Authority:** The owner's directive of 2026-12-09 ("ONE ORB. ONE PERMANENT VISUAL IDENTITY. NO PEDESTAL. NO BASE.
EXACT REFERENCE MOTION.") and the three official files in `docs/design/reference/official/`. Where this spec
and the earlier cyan "Energy Core" text in the vision document (§20) disagree, this spec wins. The vision's
state machine is kept; its colours and its "cyan-blue Energy Core" are superseded.

## 1. Rules

| # | Rule | How it is checked |
|---|---|---|
| I-1 | There is exactly **one Orb**: the official artwork `orb-identity-1330x1183.webp` (SHA-256 `2d449539…e826`). No procedural or substitute Orb is used in any state, workspace, tier or fallback. The static tier shows the same artwork. | Pixel check: at rest, the rendered Orb region against the art, NCC ≥ 0.99 after uniform scaling |
| I-2 | Its identity never changes. **Allowed:** translation, uniform scale, and the bounded motion in §5. **Forbidden:** recolouring, tinting per state (the current red alert/error), hue shifts, non-uniform scaling, mirroring, cropping, outlines, and swapping the art for a different picture. | Colour check: mean Lab of the Orb region within ΔE ≤ 2 of the art, in every state |
| I-3 | **Nothing underneath it:** no pedestal, base, plinth, floor, reflection, cast shadow or light pool. The current `environment.ts` pedestal and floor are removed. | Pixel check: every pixel below the Orb's bounding box (outside panels and text) ≤ 19/255, the reference maximum |
| I-4 | The background is pure black: in the reference, 97.9 % of pixels are exactly 0. There are no beams, haze or room. The purple room in the motion video is not part of the design. | Background histogram matches the reference |
| I-5 | The camera is static. The reference camera does not move (measured background flow 0.000 px/frame). The current sway and camera drift are removed. | Optical flow outside the Orb = 0 |
| I-6 | The Orb shows only image content the art already has. Zoom never invents an interior; the art is 2D, so nothing pretends to be 3D geometry. See §7. | Review, and a zoom test (§7) |
| I-7 | Voice, events and states change only the **intensity and timing** of the motion in §5. They never change colour, shape or which image is shown. | State-matrix screenshot test (§8) |

## 2. Registration evidence: one Orb in all three references

The art was registered against the other two references with ECC on an "orangeness" map (R − B), then
confirmed with NCC and SSIM. Scripts: `scripts/visual_qa/orb/identity.py` and `hud_geom.py`, added with this spec.

| Reference | Transform from the art | Match |
|---|---|---|
| `hud-idle-1671x941.webp` | Uniform scale 0.6988 × 0.6991; rotation 0.014°; the art's centre lands at (835.5, 447.2); Orb bounding box (535, 148)–(1141, 746) | ECC 0.9856, NCC 0.895. The HUD copy is slightly redder: mean BGR [21.7, 89.0, 178.6] against the art's [24.2, 89.3, 162.7] |
| Video frame 1 (416×368) | Scale 0.294; rotation 0.45° | NCC 0.679, blurred SSIM 0.788; the mirrored art (control) scores NCC 0.26 |

**Decision needed (colour):** the HUD copy's red channel is about 10 % higher than the art's. Under I-2, the art
is rendered unmodified and the pixel comparison reports this difference rather than hiding it. If the owner
prefers the HUD's grading, it becomes the new identity, applied once to the art and recorded here. It must
never be applied per state.

## 3. Placement on the home screen

The values are measured on the 1671×941 reference. The 1600×900 stage is the same aspect ratio within 0.1 %.

| Quantity | Reference px | Fraction of the frame | On the 1600×900 stage |
|---|---|---|---|
| Orb centre | (835.5, 447.2) | (0.5000, 0.4752) | (800.0, 427.7) |
| Orb visible diameter (bounding box) | 606 × 598 | 0.363 W × 0.636 H | 580 × 572 |
| Art scale | 0.699 | — | 0.669 (= 0.699 × 900/941) |

In a workspace the Orb is moved and scaled uniformly with the same transform; it is never redrawn.

## 4. What the current renderer does that this spec forbids

| File | Conflict |
|---|---|
| `frontend/src/components/core/orb.ts`, `silk.ts`, `folds.ts`, `foldData.ts` | Draw a procedural cyan "silk" orb fitted to the old cyan reference. Forbidden by I-1 and replaced by the art. |
| `frontend/src/components/core/environment.ts` | Builds the pedestal, the reflective floor, beams and haze (`scene.add(env.atmosphere, env.floor, env.pedestal)` in `coreRenderer.ts:94`). Forbidden by I-3 and I-4. |
| `frontend/src/components/core/coreRenderer.ts:26-40` | A per-state `STYLES` table: CYAN for most states, RED for alert and error, plus `setAccent` tinting. Forbidden by I-2 and I-7. |
| `frontend/src/components/core/motifs.ts` | Per-state overlay motifs (wave, geo, ring, tri). These add shapes to the Orb, forbidden by I-2. Signals move to UI elements outside the Orb. |
| `frontend/src/components/core/stageCamera.ts`, `orbRoot.rotation` sway | Camera and Orb sway. Forbidden by I-5. The reference shows only the internal motion in §5. |
| `frontend/src/components/core/EnergyCore.tsx` (`CoreInstruments`) | Cyan SVG arcs and brackets around the Orb. Not in the idle reference, so they are removed from the home screen. |

These files are not deleted until the owner has reviewed this spec (the directive: "Do not perform destructive
changes before the review"). Day 1 of `docs/7-day-acceleration-plan.md` replaces them.

**Update (Phase C Day 1).** After the owner approved, all of these files were deleted and replaced by
`frontend/src/orb/`. That module draws the art unmodified, only translated and uniformly scaled, with no state
input. Nothing is drawn beneath the Orb. Evidence: `docs/verification/phase-c-day-1.md` (V-2, V-3, the state
matrix).

## 5. Reference motion, measured

**Source:** `orb-motion-reference-416x368.mp4`. It has 39 frames at 50/3 fps (2.34 s), and frame 2 repeats
frame 1, so 38 distinct frames remain. Every frame was analysed. Scripts: `scripts/visual_qa/orb/analyze.py`
and `analyze2.py`; raw output `docs/design/reference/official/orb-motion-measurements.json`.

**Methods:**
- Orb mask: HSV H 5–32, S ≥ 70, V ≥ 80.
- Centroid and radii r95/r80.
- DIS optical flow (OpenCV, medium preset), split into polar bands relative to the Orb centre: core 0–0.25 R, middle 0.25–0.7 R, outer shell 0.7–1.1 R.
- Tangential flow by quadrant (E, S, W, N).
- Horizontal flow strips.
- Log-polar phase correlation.
- NCC tracking of a core template.
- Mean absolute frame difference.

R = r95 of frame 1 = 123.2 px. All speeds below are also given in R per second, so they hold at any rendered
size. Negative tangential speed means counter-clockwise on screen.

### 5.1 Layers

| Layer | Observed behaviour | Measured |
|---|---|---|
| Orb position | Fixed. Its centroid moves only because the mask shape changes. | Core template position x 200.3–201.4, y 176.9–177.4 px (±0.6 px) |
| Camera and background | Static | Background flow 0.000 px/frame |
| Core (r < 0.25 R) | Holds its place and swirls slowly inside, so detail evolves without translation | Rotation +0.86 °/s (first half), +2.72 °/s (second half), +3.1 °/s (last 8 frames). Speed 2.1 px/s ≈ 0.017 R/s. Template NCC decays 1.00 → 0.76 (0.6 s) → 0.68 (1.3 s), then stays flat until the burst. |
| Middle body (0.25–0.7 R) | Near-rigid slow yaw drift: the front surface moves right | Rotation −0.1 to +0.4 °/s. Centre-strip horizontal flow +2.7 to +3.9 px/s = 0.022–0.032 R/s |
| Outer rib shell (0.7–1.1 R) | Ribs flow down the left side and rightwards along the bottom; the right side is nearly still. In-plane counter-clockwise rotation plus a downward "pitch" flow and the rightward yaw. | See 5.2 |
| Brightness | Small variation, no visible flicker | Orb energy 14.4k–16.4k (mean 15.1k, ±6.5 %). Core V 0.818–0.875; shell V 0.621–0.680. |
| Size | Constant until the burst | r95 118–124 px, then up to 132.5 px during the burst (+8.8 %) |

### 5.2 Phases of the clip (outer-shell tangential speed, medians per phase)

| Phase | Frames (time) | E | S | W | N | Centre u | Notes |
|---|---|---|---|---|---|---|---|
| A: steady flow | 3–14 (0.12–0.78 s) | −0.4 px/s | −9.5 (−0.077 R/s) | −19.1 (−0.155 R/s) | −0.6 | +2.7 (0.022 R/s) | Energy 15.2–15.9k |
| B: slower | 15–23 (0.84–1.32 s) | −0.9 | −9.0 (−0.073 R/s) | −11.8 (−0.096 R/s) | +5.1 (+0.041 R/s) | +3.3 | Energy dips to 14.4–14.8k (−8 %); core V rises to 0.875 |
| C: re-acceleration | 24–29 (1.38–1.68 s) | −0.7 | −8.9 | −21.8 (−0.177 R/s) | +3.3 | +3.9 (0.032 R/s) | — |
| D: burst | 30–39 (1.74–2.28 s) | +0.3 | −28.8 median; peaks −125 (f34) and −145 (f38) ≈ 1.0–1.2 R/s | erratic, −72 to +33 | erratic | +3.8 | Motion blur; r95 +8.8 %; shell V +6.6 %; core V −4 %; core NCC 0.69 → 0.57 |

In phase A, a first-harmonic fit of the outer-shell tangential speed, in R/s, with θ measured from E towards S, is:

`v_t(θ) ≈ −0.060 + 0.076·cos θ − 0.036·sin θ`

It has three parts:
- A counter-clockwise in-plane rotation of 0.060 R/s at the shell, ≈ 3.8 °/s at 0.9 R.
- A downward texture flow of 0.076 R/s.
- A rightward texture flow of 0.036 R/s, which is the same yaw seen in the body.

The Orb itself does not move. These are image-plane flows of its texture.

### 5.3 What the clip does not establish

- **Loop period.** The clip is 2.34 s and does not loop: frame 39 differs from frame 1, with core NCC 0.57. No period longer than ~2 s can be measured. Any breathing period is therefore an assumption, labelled as one wherever it is used.
- **Recovery after the burst.** The clip ends mid-burst, so how the motion settles afterwards is not observed.
- **Morphing in the video.** Fine details change over the clip; for example, the top tower becomes a filament. Identity NCC against the art falls from 0.679 (f1) to 0.538 (f10), 0.485 (f20), 0.459 (f30) and 0.404 (f39). That morphing would need image content the art does not have (rule I-6), so it is not reproduced. The motion rebuilt here moves the art's own pixels.

## 6. Real-time reconstruction (design)

**Approach:** an image-based 2D animation of the official art. It uses one textured quad and a fragment shader
in the existing Three.js/WebGL renderer. There is no 3D model, and the motion is not presented as 3D.

1. **Texture.** The art is uploaded once as an sRGB texture with mipmaps. Its black background composites
   additively onto the black stage, so there are no matte edges.
2. **Polar bands.** The Orb centre and R come from the measured art geometry. Smooth weights `w_core`,
   `w_mid` and `w_shell` follow §5. Bands blend over 0.05 R, so there are no seams.
3. **Displacement fields**, in R units:
   - Shell: the §5.2 flow, the counter-clockwise rotation plus the downward and rightward flows, scaled by the phase-A speeds.
   - Body: the rightward yaw flow at 0.022–0.032 R/s.
   - Core: a swirl of 1–3 °/s that falls off with radius, plus a low-amplitude boil of ≤ 0.012 R, the size of drift that reproduces the measured NCC decay.
4. **Bounded, identity-preserving advection.** The flow is applied with the standard two-phase flow-map
   technique. Two copies of the art are advected with phase offset T/2 and cross-faded with triangle weights,
   so the displacement is bounded. The art is shown exactly, with no displacement, at the start of every
   cycle and whenever motion is off. Proposed T = 2.4 s, which matches the clip's slow segment. **T is an
   assumption to be tuned against the clip.**
5. **Speed modulation.** A slow variation of the shell speed reproduces the A → B → C pattern, ±40 % around
   the phase-A speed. Its period is an assumption, initially 4.8 s.
6. **Brightness.** A luminance gain of 1 ± 0.03 for the core and 1 ± 0.04 for the shell. It scales intensity
   only and never changes hue.
7. **Burst (event accent).** This is phase D, triggered by an event rather than on a timer. Over 0.55 s:
   - Shell speed rises to ~1.1 R/s at its peak.
   - The shell is radially scaled by up to +8.8 %, around the centre. This is the only scale change, and it is uniform within the shell band.
   - Shell gain is +6.6 % and core gain −4 %.
   - Directional blur along the flow is limited to 3 taps on the balanced tier and 1 on the low tier.

   It then eases back over 0.8 s. **The recovery is an assumption**, because the clip ends mid-burst.
8. **Cost.** One quad covering only the Orb's bounding box, about 6 texture fetches per pixel, and no
   post-processing. It should be cheaper than the current procedural scene, but this is not yet measured. Tiers:
   - Ultra: 60 fps, 3 blur taps.
   - Balanced: 30 fps, 3 taps.
   - Low: 30 fps, 1 tap, no boil.
   - Static: the unmodified art, also used for `prefers-reduced-motion`.

   The Chromebook must be measured (`docs/capability-quality-gates.md`, gate P-2).

## 7. Zoom with progressive detail (PART 12)

The source has a finite resolution: in the art, the Orb is about 867 px across. Zoom therefore has two honest
regions:

- **Up to native resolution** (≈ 1 art pixel per device pixel), zoom shows real detail. A mip pyramid is built from the art, and finer levels are sampled as the zoom grows: progressive detail from real pixels.
- **Beyond native resolution**, no new information exists. The zoom stops at native ×1.0 by default. If the owner allows a deeper zoom, a visible "maximum detail" indicator is shown and the image is upscaled smoothly. No generative upscaler is used, because it would invent structure (I-6).

A higher-resolution master of the same Orb from the owner would raise the limit with no code change. This is
an open request, not a blocker.

## 8. States

The vision's nine states are kept: startup, idle, listening, thinking, processing, executing, responding,
alert, error. Each changes only motion parameters:

| State | Shell speed × | Core swirl × | Gain | Burst | Signals outside the Orb |
|---|---|---|---|---|---|
| startup | 0 → 1 over 1.2 s | 0 → 1 | fade in 0 → 1 | none | none |
| idle | 1.0 (phase A–C pattern) | 1.0 | 1.0 | none | none |
| listening | 1.0, modulated ±25 % by microphone level (smoothed 120 ms) | 1.0 | +2 % on speech | none | **Microphone indicator (mandatory)** |
| thinking / processing | 1.6 | 1.8 | 1.0 | none | Activity text |
| executing | 1.3 | 1.2 | 1.0 | none | Task progress |
| responding | 1.0, modulated ±25 % by TTS output level | 1.2 | +3 % on speech | once at speech start | Caption |
| alert | 1.0 | 1.0 | 1.0 | once | Alert banner. **The Orb does not turn red**: colour is identity. |
| error | 0.4 | 0.4 | −10 % | none | Error banner with the cause |
| reduced motion | 0 (static art) | 0 | 1.0 | none | — |

All parameters live in one table in code and are tested. The state-matrix screenshot test (gate V-4) checks
that every state shows the same Orb (I-1, I-2) and nothing beneath it (I-3).

## 9. Acceptance

The gate definitions are in `docs/capability-quality-gates.md`. Motion is accepted when:

1. **Identity.** At rest, NCC ≥ 0.99 against the art and colour ΔE ≤ 2. In motion, mean NCC over a cycle ≥ 0.85, and every cycle starts at NCC ≥ 0.99.
2. **Motion.** Measured with the same scripts on a capture of the renderer, the median shell tangential speeds per quadrant (E, S, W, N) are within ±20 % (or ±2 px/s at the reference scale) of phase A. Body yaw u is within ±20 %. Core swirl is within 0.5–3.5 °/s. Background flow is 0.
3. **Burst.** Peak shell speed is 0.9–1.3 R/s, radius growth 7–10 % and duration 0.45–0.65 s.
4. **No pedestal (I-3) and black background (I-4)** pass in every state and workspace.
5. **The owner watches it side by side with the clip and accepts it.** This is the final test; the metrics alone do not establish it.
