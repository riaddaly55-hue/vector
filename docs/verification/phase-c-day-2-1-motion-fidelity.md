# Phase C Day 2.1 verification: motion fidelity refinement

**Base:** `e75cc17` (Phase C Day 2 with its CI results). **Commits:**
- `ed3170d`: the clip's structural motion on the art's own layers;
- `b683eb9`: the burst re-fitted to the clip's outer-rib whip, and motion-aware report checks;
- `00654bb`: the burst inverse takes only the Newton steps the spin needs;
- `6c8332e`: the burst smear reads its taps only where it has weight;
- the commit that adds this document;
- the commit that records its CI results.

**Request:** the owner's "motion fidelity refinement", received after Day 2. In the owner's words: *"The Day 2
implementation is technically impressive, but the motion fidelity remains insufficient. … I do NOT approve
moving forward to the next major phase yet."* It asks for seven things:

1. Decompose the official artwork into traceable animation layers: core, inner filaments, internal circles,
   middle circuitry rings, outer radial ribs and particles. *"Use masks and image-derived layers. Do not
   generate replacement geometry."*
2. Reproduce the reference movement from the measured optical flow and trajectories: direction, speed and
   timing, moving the existing structure and not only its brightness.
3. Preserve the official art, the gold and orange identity, the silhouette, the circuitry and the proportions.
   *"Controlled movement and deformation of existing internal elements is permitted only where demonstrated by
   the reference and only while preserving the Orb's identity. No new geometry, no alternative design, no
   pedestal, no base, no floor."*
4. Reproduce the terminal burst: about 8.8 % uniform growth, with its timing, acceleration and return. *"Do not
   compensate for incorrect structural movement by increasing glow alone."*
5. At idle: subtle continuous movement, refined luminous breathing, a sophisticated glow, no excessive bloom,
   and sharp detail.
6. *"After each animation sequence, the Orb must return to its exact official artwork baseline. Do not
   accumulate transformations between animation cycles."*
7. *"Do not weaken M-1 or M-2."*

It asks for these deliverables:
- optical-flow comparisons;
- per-layer motion measurements;
- burst-scale measurements;
- side-by-side reference videos;
- an Orb identity comparison;
- performance measurements;
- all automated test results.

Two conditions frame the work:
- *"Keep the existing successful Day 2 functionality intact."*
- *"Do not begin Day 3 until this refinement is complete and the user has reviewed the resulting motion."*

**Day 3 has not been started.**

## Results at a glance

| Area | Result |
|---|---|
| Layers (1) | Six layers made from the art's own pixels by `scripts/visual_qa/orb/layers.py`. The renderer reads one 665×592 map of them (82 kB, pinned by hash to the art; unit test). No geometry is generated: every frame samples the official art. |
| Idle movement (2, 5) | The clip's measured fields move the shell and the inner body over a 2.34 s cycle. **M-1 passes.** Shell speeds per quadrant E, S, W, N are −0.4, −9.8, −16.85 and 0.5 px/s, against the clip's −0.4, −9.5, −19.1 and −0.6. Body yaw is 2.515 px/s (clip 2.655); core swirl 1.11°/s. |
| Burst (4) | The outer ribs whip counter-clockwise on the lower left, with the clip's smear and 8.8 % uniform growth. **M-2 passes:** peak shell speed 1.021 R/s (clip 1.175), radius growth 7.45 % (clip 8.8), duration 0.48 s. Per-sector turns follow the clip's pattern (see *The burst*). |
| No glow in place of motion (4) | Every M figure is texture motion, measured by optical flow. The light budget is unchanged from Day 2 (ring light at most 1.14 × the art's, limit 1.20). |
| Return to the baseline (6) | Frames drawn at rest are identical to the first rest frame (maximum difference 0 of 255): over the idle cycles, and after an alert burst. Nothing accumulates (unit test and captures). |
| Identity (3) | Still frames: IoU 0.9986 or more against the art. Over the idle stroke the renderer stays closer to its art than the clip stays to its own first frame (IoU minimum 0.951 against 0.803). Nothing appears below the Orb, and reduced motion draws the exact art. |
| Performance | At the same quality (balanced) the final build draws the Orb in about half Day 2's time (46 against 84–93 ms per frame at rest under SwiftShader). Under a 4× CPU throttle its wake now matches Day 2's (80–83 against 77–82 ms). A slower throttled wake was found before the last two commits and fixed. |
| Day 2 kept intact | Motion report on 17 captures: 0 failed checks. 132 frontend tests and 1021 backend tests pass. V-1 to V-4, B-1 and B-3 pass. |
| M-3 | **Pending**: the owner's review of the side-by-side videos. |

## What moves now

The design is in `docs/design/vector-motion-system.md` §3. In short:

- **Day 2** moved light through the fixed circuitry. Its bands turned by at most 2.2° and its burst did not
  grow, so M-1 and M-2 failed as defined.
- **Day 2.1** moves the art's own structures by the motion measured on the clip, through an image-derived layer
  map, and returns them to the exact art.

| Part | What it does | Measured from |
|---|---|---|
| Idle cycle | 2.34 s: the exact art for 0.06 s (one clip frame), a 1.62 s stroke (the clip's phases A–C, with its slowdown and re-acceleration), and a 0.66 s return | the clip's length and phases |
| Shell field | turns the rings and ribs counter-clockwise on the left limb, faster towards the rim (nodes every 30°, linear in radius) | `fit_motion.py` on the clip's optical flow |
| Inner field | swirls the core, filaments and circles clockwise, drifts them right and grows them slightly | `fit_motion.py` |
| Layer map | blends the two fields per pixel into one continuous warp | `layers.py`, from the art |
| Burst | the outer ribs whip counter-clockwise on the lower left; uniform growth to 8.8 %; then everything returns to exactly 0 | the clip's phase D, per 30° sector |
| Light | the clip's own breathing through the stroke, a faint bloom and halo, pulse fronts, and a twinkle of the art's own particles | the clip's core and shell brightness per frame |

## The layers

`layers.py` reads only the official art (`orb-identity-1330x1183.webp`). It separates six layers by radius and
by the art's own luminance and structure:
- the core;
- the inner filaments;
- the internal circles;
- the middle circuitry rings;
- the outer radial ribs;
- the particles.

The renderer's map (`frontend/src/orb/assets/orb-layer-map-665x592.webp`, lossless WebP) packs three of these
quantities, at half resolution:
- R: the shell weight;
- G: the particles;
- B: the particle identities, used for the twinkle.

`orb.test.ts` checks the map in three ways:
- it is pinned by its SHA-256;
- it records the hash of the art it was made from;
- it is the art's half-size, in a simple lossless format under 100 kB.

Without the map, the Orb still moves and blends its two fields by radius alone.

## Idle: the movement against the clip

M-1 uses the clip's own scripts on a capture rescaled to the clip's geometry (see *Commands*):

| Measure | Clip | Renderer | Limit | Verdict |
|---|---|---|---|---|
| Shell speed, E quadrant (px/s) | −0.4 | −0.4 | ±20 % or ±2 px/s | Pass |
| Shell speed, S quadrant (px/s) | −9.5 | −9.8 | same | Pass |
| Shell speed, W quadrant (px/s) | −19.1 | −16.85 | same | Pass |
| Shell speed, N quadrant (px/s) | −0.6 | 0.5 | same | Pass |
| Body yaw u (px/s) | 2.655 | 2.515 | ±20 % | Pass |
| Core swirl (°/s) | — | 1.11 | 0.5–3.5 | Pass |
| Background flow (median \|u\|, \|v\|, px per frame) | 0 | 0.0475, 0.039 | ≤ 0.05 | Pass |

### Per layer

`measure_layers.py` measures each layer's mean rotation ω, tangential and radial velocity and drift on the
clip's frames and on the rescaled capture. It uses the layer masks mapped into each frame. Idle stroke, clip
frames 2–29 against renderer frames 2–29:

| Layer | Clip ω (°/s) | Renderer ω (°/s) | Clip drift (u, v) (R/s) | Renderer drift (u, v) (R/s) |
|---|---|---|---|---|
| core | +2.00 | +1.15 | (+0.017, −0.003) | (+0.017, −0.003) |
| filaments | +0.89 | +0.43 | (+0.019, −0.002) | (+0.015, −0.004) |
| circles | +0.12 | +0.09 | (+0.010, −0.002) | (+0.014, −0.004) |
| rings | −1.63 | −1.06 | (−0.007, +0.013) | (+0.005, +0.010) |
| ribs | −2.45 | −2.81 | (+0.018, +0.023) | (+0.021, +0.030) |
| particles | −0.97 | −1.42 | (+0.012, +0.008) | (+0.014, +0.012) |

On the ribs, the mean tangential velocity per quadrant (E, S, W, N, px/s at the clip's scale; negative is
counter-clockwise) is −0.77, −7.02, −14.18, 1.82 for the clip and −0.58, −7.76, −14.12, 0.87 for the renderer.
Every layer turns the same way as the clip's, and the inner body drifts right as the clip's does. The core and
the filaments turn at about half the clip's rate: their flow is small and noisy in the clip (its frame-to-frame
correlation is low), and M-1's core criterion passes.

The motion report adds the left limb's turn, frame by frame against the exact art. The peak is −13.2°, against
the clip's −14.9° (within 20 %). It follows the stroke the renderer reports, with Pearson r −0.996.

## The burst

### Turn per sector

`burst_sectors.py` follows the outer rib layer (rings at 0.95, 1.00, 1.05 and 1.10 R) in 30° sectors, frame to
frame:
- by circular correlation over ±20°, with a ±15° search limit, in 0.1° steps refined at the peak;
- a step that ends on the search limit is reported as lost and left out;
- for the renderer, the uniform growth recorded in each frame's parameters is undone first. Uniform growth
  otherwise reads as a false turn (+11° at 180°, checked on synthetic frames).

Total turn in degrees: clip frames 29–39 against renderer frames 3–13, the same span from the burst's start.
Screen angles run clockwise from east, and negative is counter-clockwise:

| Sector | 0° | 30° | 60° | 90° | 120° | 150° | 180° | 210° | 240° | 270° | 300° | 330° |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Clip | −0.1 | 0.0 | −35.9 | −47.7 | −64.9 | −67.3 | −64.6 | −34.2 | −2.2 | +0.7 | +6.4 | 0.0 |
| Renderer | −0.6 | −2.7 | −29.8 | −45.2 | −50.7 | −45.3 | −34.4 | −15.5 | −6.1 | −1.8 | −0.5 | +0.1 |

What the comparison shows:
- The clip's last step at every sector of the lower left (frame 38 to 39) hits the search limit: the band is
  still turning faster than 15° per frame when the clip ends.
- The renderer reproduces the shape. The lower left turns, peaking at 120–150°; 90° and 210° turn less; the
  right and top stay still.
- It turns less than the clip in the last frames, by 15–30° at 150–210°.
- The cap that keeps the band from folding (1.36 rad) and the clip's own lost steps bound how far a fit can go.
  The pattern's slope stays above 0.11, where the inverse is exact.

Frame to frame at 150° (degrees per clip frame):

| Step | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 |
|---|---|---|---|---|---|---|---|---|---|---|
| Clip (frames 29→39) | −1.3 | −2.0 | −4.1 | −11.1 | −10.2 | −10.8 | −3.3 | −11.0 | −13.6 | lost |
| Renderer (frames 3→13) | +1.1 | +1.2 | −0.8 | −5.3 | −8.5 | −8.1 | −7.7 | −3.7 | −6.6 | −6.8 |

The renderer's first two steps unwind the earlier "responding" burst of the states sequence (+1.1° per step).
The speed then rises within 0.15 s to its plateau, as the clip's does. The 30 fps renderer under a 16.67 fps
capture shows the same 2-2-2-2-1 step rhythm as the clip, which suggests that the clip's source also ran at
30 fps.

### Growth

The Orb's r95 radius against the frame where the burst starts (clip frame 30, renderer frame 4), every 0.06 s:

| t (s) | 0 | 0.06 | 0.12 | 0.18 | 0.24 | 0.30 | 0.36 | 0.42 | 0.48 | 0.54 | 0.60 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Clip (%) | 0 | 1.03 | 1.91 | 2.17 | 3.77 | 3.69 | 4.68 | 7.33 | 8.80 | 7.23 | — |
| Renderer (%) | 0 | 0.24 | 1.17 | 2.16 | 3.16 | 4.32 | 5.51 | 6.12 | 7.45 | 6.90 | 5.19 |

The model's growth is **uniform and exactly 8.8 % at its peak**. It accelerates over 0.48 s (exponent 1.35) and
returns over 1.0 s. The r95 reads lower for two reasons:
- The 30 fps renderer under a 16.67 fps capture never shows its peak frame: the largest captured parameter is
  8.19 %.
- The turning ribs pull the lower rim inward by about 0.75 points.

The clip's own growth is not uniform: its quadrants stretch by different amounts, up to 1 % apart. The owner
asked for uniform growth, so the renderer keeps it uniform.

### What the clip does not show

The clip ends 0.54 s into the burst, still turning, so it shows no return. The renderer's return is a choice:
- the band turns back over 2.4 s at a quarter of its peak speed;
- the growth eases back over 1.0 s;
- the idle cycle holds for the burst's 3.08 s and then resumes where it was.

After that every parameter is exactly 0. The captures show the next rest frame identical to the first one.

### The inverse

The shader draws the burst by inverting the band's turn for each pixel: two fixed-point steps, then Newton
steps.
- Since `00654bb` it takes as many Newton steps as the spin needs, plus one: 2 or 3 during a wake's small
  burst (its spin peaks at 0.47 rad), 6 at the cap. This replaced a fixed 6.
- The motion test replays the shader's steps at every spin up to the cap and every band weight. The result is
  within 1e-9 rad of the exact inverse, far below float32's resolution, so the image is the one six steps draw.
- Earlier float32 replays put six steps within 0.0001° up to a spin of 1.4. The cap is 1.36.

## Return to the exact art

| Where | Frames drawn at rest | Largest difference from the first (0–255) |
|---|---|---|
| idle, 15 fps, 10 s | 0, 1, 71, 106, 141 | 0 |
| idle, 16.67 fps, 6 s | 0, 1, 40, 79 | 0 |
| states, 16.67 fps (includes the alert burst) | 15, 222 (the second after the alert burst) | 0 |
| states, 15 fps | 198 only (the 0.06 s dwell fell between frames) | not compared |

Unit tests check the same rule on the parameters:
- every cycle starts from `IDENTITY_UNIFORMS`;
- after a burst every parameter is exactly 0;
- overlapping bursts close exactly.

The report fails a run in which no capture compares two rest frames.

## Identity

`identity_envelope.py` compares each frame of the idle stroke with frame 1, for the clip and for the renderer
(frames 1–29):

| Measure | Clip | Renderer |
|---|---|---|
| Silhouette IoU against frame 1, minimum | 0.803 | 0.951 |
| NCC against frame 1, minimum | 0.369 | 0.575 |
| NCC against frame 1, mean | 0.518 | 0.727 |
| Bottom edge excursion, maximum | 0.162 R | 0.041 R |
| Left-limb turn over the stroke | −14.9° | −14.5° |

The renderer turns the limb as far as the clip does while staying closer to its art. The motion report, against
the art itself:

| Check | Limit | Measured |
|---|---|---|
| Still frames: IoU | ≥ 0.97 | 0.9986 or more |
| Still frames: NCC (mean) | ≥ 0.85 | 0.9998 |
| Moving frames: IoU | ≥ 0.80 (the clip's own minimum) | 0.957 over the idle stroke; 0.855 at the burst's peak |
| Moving frames: NCC (mean) | ≥ 0.52 (the clip's own mean) | 0.65–0.67 |
| Ring light against the art | ≤ 1.20 | 1.14 at most |
| Exact frames against the art (NCC) | ≥ 0.99 | 0.9996 or more |
| Nothing below the Orb | ≤ 19/255 | 10 just below the art at rest (its own fringe); 2 below the moving silhouette |
| Reduced motion | exact art, no motion | exact art in every frame |

There is no pedestal, base or floor. The colours are the art's own: light only scales them.

## Optical flow

`flow_clip_vs_render.png` (a deliverable, not committed) draws DIS optical flow arrows on two pairs of frames:
- the idle stroke: clip frames 14→15 against renderer frames 14→15;
- the burst: clip frames 33→34 against renderer frames 7→8.

The directions agree:
- at idle, counter-clockwise on the left limb and a rightward drift inside;
- in the burst, counter-clockwise on the lower left, strongest at the rim.

Under the clip's motion blur, DIS reads less speed than the arc tracking above, so the gates' optical-flow
figures and the sector tracking are reported side by side.

During the burst the clip's inner layers show small flow (core +3.79°/s, rings +3.16°/s), but tracking the
inner ring's arcs shows it still. The renderer holds the idle cycle during a burst (Day 2's design), so its
inner layers only grow.

## Performance

Chromium with SwiftShader (software WebGL on the container's CPU) at 1600×900, in real time. The `timing`
sequence has three phases: the home screen at rest, a wake (which includes a burst), and the way home. The
container slowed down by about 20 % over the day, so each comparison alternates its runs in one batch. Compare
rows within a batch only. Single runs vary by up to about 20 %.

**Final build against Day 2, alternated in the last batch**

| Build | Quality | Tier at the end | Page at rest (fps) | Page in the wake (fps) | Orb at rest (ms per frame) | Orb in the wake (ms, max) |
|---|---|---|---|---|---|---|
| Day 2 | auto | low | 30.8 | 34.0 | 38.2 (11 of 134 late) | 46.4, max 150 (10 of 61 late) |
| Final | auto | balanced | 23.4 | 18.0 | 43.8 (12 of 116 late) | 58.2, max 183 (12 of 49 late) |
| Day 2 | auto | low | 32.1 | 35.4 | 37.8 (12 of 135 late) | 44.2, max 117 (10 of 63 late) |
| Final | auto | balanced | 25.4 | 22.1 | 39.9 (11 of 127 late) | 48.8, max 167 (12 of 58 late) |
| Day 2 | balanced (fixed) | balanced | 10.8 | 13.0 | 93.2 (56 of 56 late) | 82.9, max 167 (28 of 37 late) |
| Final | balanced (fixed) | balanced | 22.3 | 20.0 | 46.2 (18 of 110 late) | 55.9, max 183 (11 of 54 late) |
| Day 2 | balanced (fixed) | balanced | 12.0 | 13.9 | 83.6 (61 of 61 late) | 77.8, max 183 (25 of 39 late) |
| Final | balanced (fixed) | balanced | 22.5 | 20.4 | 46.2 (17 of 110 late) | 51.5, max 150 (9 of 55 late) |
| Day 2 | auto, CPU 4x slower | low | 20.2 | 14.3 | 50.2 (24 of 103 late) | 81.6, max 350 (20 of 39 late) |
| Final | auto, CPU 4x slower | low | 22.3 | 13.5 | 46.2 (20 of 110 late) | 82.5, max 333 (21 of 38 late) |
| Day 2 | auto, CPU 4x slower | low | 20.9 | 14.2 | 48.6 (19 of 106 late) | 76.7, max 317 (17 of 40 late) |
| Final | auto, CPU 4x slower | low | 21.7 | 14.0 | 47.1 (25 of 108 late) | 79.9, max 350 (15 of 39 late) |

**Low tier fixed, CPU 4x slower: finding the wake's extra cost**

| Build | Quality | Tier at the end | Page at rest (fps) | Page in the wake (fps) | Orb at rest (ms per frame) | Orb in the wake (ms, max) |
|---|---|---|---|---|---|---|
| Day 2 | low (fixed), CPU 4x slower | low | 24.5 | 19.1 | 40.9 (10 of 124 late) | 58.8, max 300 (12 of 53 late) |
| b683eb9 | low (fixed), CPU 4x slower | low | 25.8 | 11.9 | 39.4 (10 of 129 late) | 93.1, max 367 (24 of 34 late) |
| Day 2 | low (fixed), CPU 4x slower | low | 25.6 | 13.4 | 39.1 (7 of 130 late) | 79.4, max 250 (21 of 38 late) |
| b683eb9 | low (fixed), CPU 4x slower | low | 19.7 | 11.8 | 51.0 (27 of 100 late) | 94.3, max 350 (27 of 35 late) |
| Day 2 | low (fixed), CPU 4x slower | low | 22.6 | 13.9 | 44.2 (15 of 115 late) | 160.7, max 2950 (24 of 39 late) |
| 00654bb | low (fixed), CPU 4x slower | low | 24.4 | 14.0 | 42.0 (14 of 121 late) | 76.9, max 267 (19 of 39 late) |
| no wake burst | low (fixed), CPU 4x slower | low | 24.6 | 15.1 | 41.7 (6 of 122 late) | 72.2, max 283 (18 of 42 late) |
| Day 2 | low (fixed), CPU 4x slower | low | 22.6 | 14.7 | 44.3 (13 of 115 late) | 75.2, max 333 (18 of 41 late) |
| 00654bb | low (fixed), CPU 4x slower | low | 23.2 | 15.4 | 43.4 (13 of 117 late) | 73.5, max 317 (19 of 44 late) |
| no wake burst | low (fixed), CPU 4x slower | low | 23.7 | 13.2 | 43.3 (10 of 117 late) | 83.8, max 333 (17 of 37 late) |

**Before the fixes (b683eb9) against Day 2, an earlier batch**

| Build | Quality | Tier at the end | Page at rest (fps) | Page in the wake (fps) | Orb at rest (ms per frame) | Orb in the wake (ms, max) |
|---|---|---|---|---|---|---|
| Day 2 | auto | low | 45.3 | 38.4 | 36.7 (11 of 139 late) | 45.2, max 133 (10 of 55 late) |
| b683eb9 | auto | balanced | 30.1 | 23.6 | 34.6 (2 of 146 late) | 45.1, max 133 (10 of 61 late) |
| Day 2 | auto | low | 50.7 | 41.2 | 37.0 (14 of 138 late) | 42.1, max 83 (11 of 59 late) |
| b683eb9 | auto | balanced | 36.4 | 22.5 | 33.4 (0 of 151 late) | 45.9, max 117 (10 of 61 late) |
| Day 2 | balanced (fixed) | balanced | 16.7 | 17.8 | 59.6 (53 of 85 late) | 59.9, max 167 (20 of 49 late) |
| b683eb9 | balanced (fixed) | balanced | 34.5 | 21.3 | 33.8 (1 of 148 late) | 46.9, max 133 (11 of 54 late) |
| Day 2 | balanced (fixed) | balanced | 14.9 | 14.8 | 67.1 (60 of 76 late) | 70.7, max 150 (23 of 41 late) |
| b683eb9 | balanced (fixed) | balanced | 26.1 | 18.8 | 39.3 (7 of 129 late) | 56.2, max 167 (14 of 51 late) |
| Day 2 | auto, CPU 4x slower | low | 23.6 | 19.1 | 42.6 (13 of 120 late) | 57.2, max 250 (15 of 51 late) |
| b683eb9 | auto, CPU 4x slower | low | 22.7 | 14.0 | 45.4 (19 of 112 late) | 78.2, max 267 (21 of 39 late) |
| Day 2 | auto, CPU 4x slower | low | 23.6 | 17.1 | 42.5 (18 of 120 late) | 64.6, max 317 (18 of 48 late) |
| b683eb9 | auto, CPU 4x slower | low | 22.1 | 16.4 | 45.4 (19 of 112 late) | 67.0, max 250 (15 of 45 late) |
| Day 2 | auto, CPU 4x slower | low | 20.9 | 16.4 | 48.3 (23 of 106 late) | 68.5, max 350 (15 of 45 late) |
| b683eb9 | auto, CPU 4x slower | low | 20.4 | 9.0 | 49.3 (23 of 103 late) | 115.4, max 433 (23 of 27 late) |

What the tables show:
- **The same quality.** On the balanced tier, the final build draws the Orb at rest in 46 ms per frame against
  Day 2's 84–93 ms, and in the wake in 52–56 against 78–83 ms. The page runs at about twice Day 2's rate at
  rest and 1.5 times in the wake.
- **Auto.** Without a throttle, Day 2's own adaptation steps down to the low tier, while the final build stays
  on balanced. So its per-frame time is a little higher (40–44 against 38 ms at rest) at the higher quality.
  Its page also runs slower here: 23–25 fps at rest against Day 2's 31–32, and 18–22 fps during the wake
  against 34–35. The tier rule is Day 2's, unchanged: it steps down after two 2-second windows in a row in
  which more than a quarter of the frames arrive late (over 1.5 frame intervals). Most of the final build's
  balanced frames arrive in time.
- **4× CPU throttle.** Both end on the low tier. The final build's wake now takes 80–83 ms per frame against
  Day 2's 77–82 ms.
- **The regression found and fixed.** Before `00654bb`, the throttled wake was slower than Day 2's: 67–115 ms
  against 57–69 ms in auto, and 93–94 ms against 59–79 ms with the low tier fixed. The wake's burst now runs through the whole
  2.5 s measurement window (Day 2's wake impulse lasted 1.8 s). Two changes removed the extra cost, each leaving the image unchanged:
  - the inverse's Newton steps follow the spin;
  - the smear's taps (5 on ultra, 3 on balanced) are read only where the smear has weight, instead of for
    every pixel of the Orb.

  With the low tier fixed, the wake then measured 73.5 and 76.9 ms. That is the same as the experiment build
  without any burst in the wake (72.2 and 83.8 ms), and as Day 2 (58.8, 75.2 and 79.4 ms, plus one run of
  160.7 ms with a 3-second stall).
- SwiftShader does not predict the Chromebook's GPU. P-1 and P-2 are still prepared and not run.

## Day 2 functionality

The motion report ran on 17 captures of the final build, with 188 checks passed and **0 failed**:
- 13 fake-clock sequences: wake, home, workspace, command, drawer, press, nav, idle, states, wake-reduced,
  workspace-reduced, wake-ar, home-ar;
- the two M captures at the clip's rate;
- a timing capture, and a timing capture at 4× CPU throttle.

What it checks:
- the wake's five stages run in order;
- no animation is left behind, and render loops are counted;
- the camera and microphone are never requested;
- reduced motion moves nothing;
- the Orb's identity and light budget hold in every frame;
- the structure's motion and its exact return.

One comparison could not run: the 15 fps states capture drew a single frame at rest. It is reported as not
checked, and three other captures run it.

**V-1, V-2, V-3 (`home_qa.sh`, 11 captures): pass.**
- The home screen in English with every renderer (WebGL2, WebGL1, `<img>`) at 1671×941; Arabic;
  1600×900, 1366×768, 1280×800 at DPR 2, and 1920×1080; a resize from 1280×800.
- The dashboard in English and Arabic.

**V-4 (`state_matrix.sh`): pass on the home screen and the dashboard.** All 9 Core states were pushed over
the mocked event stream at motion phase 0, the cycle's exact-art frame.
- The Orb's box is identical between every pair of states: the largest pixel difference is 0 and the mean
  ΔE2000 against idle is 0.0.
- V-2 and V-3 pass in all 18 captures.
- The states reached the page: on the dashboard, every state changes 1,344–3,154 pixels outside the Orb
  (the Intelligence panel's state text).

**B-1 and B-3 (`brand_qa.sh`): pass.** 0 off-brand pixels in 44 views, and 13 / 13 regression baselines
(Day 1.1's, unchanged). The largest share of pixels over 24 levels is 0.00021 (limit 0.002), on
`hov-module-en`. The largest mean difference is 0.072 (limit 1.5), on `drw-modules-en`. These are Day 2's
figures exactly.

**The production bundle.** `pnpm build` on the final tree produces 80 files byte-identical to the bundle every
capture and gate above ran on (`index-So-8eYLG.js`).

## Unit tests

`pnpm test`: **7 files, 132 tests, all pass** (Day 2: 128). `tsc --noEmit` is clean.

New tests:
- `orb.test.ts`, "Orb layer map": the hash, the source art's hash, the format and the size.
- `motion.test.tsx`:
  - "returns to the exact art at the start of every idle cycle and never accumulates";
  - "moves the art's structure along the clip's measured stroke, within its range";
  - "times the burst like the clip's phase D and brings it back to exactly zero" (M-2 at the unit level, the
    sector pattern, the fold cap, and the inverse's accuracy at every spin);
  - "holds the idle cycle while a burst plays, so every burst has the same shape";
  - "twinkles only the art's own particles, on the animated tiers that can afford it".

## Changed tests

Each change is marked in the test file with a `(Day 2.1 …)` comment. These Day 2 tests changed:

| Test | Change | Why |
|---|---|---|
| "keeps every structural rotation within its bound in every state and impulse" | replaced by "moves the art's structure along the clip's measured stroke, within its range" | The owner's refinement asks for the clip's structural motion. Day 2's ±2.2° band rotation is gone, and the new bound is the clip's stroke. |
| "runs the light the way the reference clip does, and wraps it without a seam" | replaced by "twinkles only the art's own particles, on the animated tiers that can afford it" | The light field and streams are gone. Light follows the clip's own breathing. |
| "stops the Orb's clock while the page is hidden" | asserts the cycle's clock, which replaces Day 2's flow and core phases | the controller's new state |
| "starts from the exact art: no motion at all at phase 0" | lists the new model's parameters (structure, burst, twinkle) instead of Day 2's rotations and streams | the new shader parameters |
| "lights the circuitry within its budget: no bloom washes over the detail" | the trail checks were removed; every budget is unchanged | the trails are gone |

No assertion was loosened to make a test pass. The light budgets, the privacy rules and the wake's stages are
asserted as before.

## Commands

```bash
# frontend gates
cd frontend && pnpm typecheck && pnpm test && pnpm build && cd ..

# every sequence of the motion report, on the production build (fake clock; four at a time is fine)
node scripts/visual_qa/motion_capture.cjs <out>/wake --sequence wake     # and home, workspace, command, drawer,
                                                                       # press, nav
node scripts/visual_qa/motion_capture.cjs <out>/idle --sequence idle --fps 15 --seconds 10
node scripts/visual_qa/motion_capture.cjs <out>/states --sequence states --fps 15
node scripts/visual_qa/motion_capture.cjs <out>/wake-reduced --sequence wake --reduced   # also workspace
node scripts/visual_qa/motion_capture.cjs <out>/wake-ar --sequence wake --lang ar        # also home
node scripts/visual_qa/motion_capture.cjs <out>/m-idle --sequence idle --fps 16.666666666666668 --seconds 6
node scripts/visual_qa/motion_capture.cjs <out>/m-states --sequence states --fps 16.666666666666668
node scripts/visual_qa/motion_capture.cjs <out>/timing --sequence timing                 # alone, real time
node scripts/visual_qa/motion_capture.cjs <out>/timing-cpu4 --sequence timing --cpu 4    # alone, real time
python -I scripts/visual_qa/motion_report.py <report> <out>/{wake,home,...,m-idle,m-states,timing,timing-cpu4}

# M-1 and M-2, burst sectors, identity envelope, per-layer motion: scripts/visual_qa/orb/README.md

# identity and brand gates
scripts/visual_qa/home_qa.sh <out> <python>        # V-1 to V-3
scripts/visual_qa/state_matrix.sh <out> <python>   # V-4
scripts/visual_qa/brand_qa.sh <out> <python>       # B-1, B-3
```

The analysis environment is the one in `scripts/visual_qa/orb/README.md`. The A/B timing used a worktree of
`e75cc17` built the same way, with its own `motion_capture.cjs`. Runs alternated, with nothing else running.

## Deliverables

These are not committed (videos and images stay out of Git); they were delivered with the report:

| File | What it shows |
|---|---|
| `fidelity-report.html` | One page: the gates, three charts (the limb's turn over the stroke, the burst's turn at 150°, the growth) with hover read-outs and table views, and the sector, layer, identity and timing tables |
| `idle_side_by_side.mp4`, `idle_side_by_side_quarter_speed.mp4` | The clip's 39 frames next to the renderer's, same scale and centre, in real time (three cycles) and at a quarter speed |
| `burst_side_by_side.mp4`, `burst_side_by_side_quarter_speed.mp4` | Clip frames 27–39 next to renderer frames 1–13, then the renderer's return while the clip's last frame is held, dimmed |
| `flow_clip_vs_render.png` | DIS optical flow arrows, clip against renderer, idle and burst |
| `layer_table.md`, `sectors_*.json`, `identity_envelope.json`, `perf_table.json`, `render_layers_*.json` | The measurements above, as data |

## Files

| File | Change |
|---|---|
| `frontend/src/orb/motion.ts` | The cycle, the measured strokes, the burst (spin, pattern, growth, hold, return), `newtonSteps`, uniforms |
| `frontend/src/orb/fields.ts` | New: the fitted fields and the clip's brightness and growth profiles |
| `frontend/src/orb/renderer.ts` | The polar warp with the field texture and the layer map, the burst inverse and smear, and the art's own particles' twinkle |
| `frontend/src/orb/art.ts`, `assets/orb-layer-map-665x592.webp` | The layer map (82 kB) and its hashes |
| `frontend/src/orb/OrbLayer.tsx` | Loads the map alongside the art |
| `frontend/src/motion/controller.ts` | The idle cycle's clock, held during bursts |
| `frontend/src/test/motion.test.tsx`, `orb.test.ts` | See *Unit tests* and *Changed tests* |
| `scripts/visual_qa/orb/layers.py`, `fit_motion.py`, `measure_layers.py`, `burst_sectors.py`, `identity_envelope.py` | New analysis tools (README) |
| `scripts/visual_qa/motion_report.py` | The structure-motion and return checks; motion-aware identity checks |
| `scripts/visual_qa/orb/m_gates.py`, `README.md` | Notes for the structural renderer; the Day 2.1 tools |
| `docs/design/vector-motion-system.md` | §1 and §3 describe the structural motion; §7.1 the tiers |
| `backend/src/vector/config/capabilities.yaml` | `hud.orb_motion` |
| Plan, state, roadmap, registry and gates docs | Day 2.1 status |

## Gates

| Gate | Command | Result |
|---|---|---|
| C-1 | `ruff check src tests`; `ruff format --check src tests` | Clean: all checks passed; 314 files already formatted |
| C-2 | `mypy` | Clean: no issues in 279 source files |
| C-3 | `lint-imports` | 24 contracts kept, 0 broken |
| C-4 | `pytest` | **1021 passed**, 1 warning (272 s), the same count as Day 2. The backend changed only in its registry YAML. |
| C-5 | `pnpm typecheck`, `pnpm test`, `pnpm build` | `tsc --noEmit` clean; **7 files, 132 tests pass**; the build succeeds, byte-identical to the captured bundle |
| C-6 | `python3 scripts/scan_secrets.py`; no weights; no binaries beyond the layer map | 0 findings in 680 files. The only binary added since Day 2 is the layer map (82 kB); no weights, videos or captures |
| C-7 | GitHub Actions on the pushed commit | Run 49078600875 on `886dc8a`: all 5 jobs passed. They are Backend (Python 3.12), Backend (Python 3.13), Backend scientific extras, simulation and engineering (Python 3.12), Frontend, and Security. The Frontend job ran 7 files and 132 tests, and built. The base backend jobs ran 914 passed and 107 skipped (the scientific extras run in their own job: 19 and 79 passed), with 85 % coverage including branches: the same figures as Day 2's CI. The Security job's audits found no known vulnerabilities. |
| B-0 | `brand.test.ts` | Pass (part of `pnpm test`) |
| B-1, B-3 | `brand_qa.sh` | Pass: 0 off-brand pixels in 44 views; 13 / 13 baselines |
| V-1, V-2, V-3 | `home_qa.sh` | Pass: 11 / 11 captures |
| V-4 | `state_matrix.sh` | Pass: 9 states on the home screen and the dashboard; the Orb's box is identical in every pair |
| M-1, M-2 | `m_gates.py` | **Pass** (see above) |
| M-3 | the owner's review of the side-by-side videos | **Pending** |
| M-4 | `motion_report.py` on the reduced-motion captures | Pass |
| Motion report | `motion_report.py` on 17 captures | 0 failed checks |
| Scripts | `ruff check` on every analysis script changed since Day 2 | Clean. Four older scripts unchanged since before Day 2 (`analyze.py`, `analyze2.py`, `hud_geom.py`, `identity.py`) have 16 style findings. CI does not lint scripts. |

## Not done, and limits

- **M-3 waits for the owner.** Day 3 starts only after the owner's review.
- **The burst turns less than the clip at the end.** In the clip's last frames the renderer's turn is 15–30°
  short at 150–210°, because of the fold cap and the clip's lost last step. Its shape, onset and plateau speed
  match.
- **The clip's growth is not uniform** (its quadrants differ by up to 1 %). It is kept uniform, at exactly
  8.8 %, as asked. A capture reads 7.45 % at r95, for the reasons above.
- **The return is designed, not measured:** the clip ends while still turning.
- **Inner layers during the burst:** the clip's flow shows small inner motion that arc tracking does not
  confirm. The renderer holds them.
- **The core and filaments turn at about half the clip's rate** at idle; M-1's core criterion passes.
- **The Chromebook.** Every frame time here is SwiftShader's. P-1 and P-2 are still prepared and not run.
- **Browser checks in CI.** The captures, V, B and M gates run locally, not in CI.
- **Tooling note.** `npx prettier --check` was run once during the work. npx fetched prettier into its own
  cache; the project neither uses nor gained the package, and the lockfile is unchanged since `327fa01`.
