# Phase C Day 2 verification: the motion and interaction engine

**Base:** `327fa01` (Phase C Day 1.1 with its CI results). **Commits:** `cbd4145`, `235aeb9`, `7c1f4d1`,
`71cd2a0`, `57cec66`, `d91c111` (this document and the gate tools), and the commit that records its CI
results.

**Request:** the owner's "complete motion & interaction engine", received after Day 1.1. The goal is a
cinematic, refined motion system that makes the whole system feel alive. It names ten areas:
1. the Orb's continuous life;
2. animation of every interface element;
3. a five-stage wake;
4. workspace transitions;
5. one central motion controller;
6. a motion design language;
7. the lightest technical solution;
8. Chromebook performance;
9. accessibility;
10. QA on captured sequences, with frame timing.

It also sets these conditions:
- The Orb never changes its shape, silhouette, geometry, proportions, original colours, central structure
  or circuitry identity.
- There is no alternative Orb, no transformation into other shapes, and no pedestal, base, support,
  platform or floor.
- The supplied video is the primary motion reference.
- Avoid excessive bloom that destroys the fine circuitry details.
- Components do not run conflicting animation systems of their own. The Orb stays visually identical; only
  its movement, illumination and response intensity change.
- No unnecessary animation libraries; no GSAP unless its licence is independently verified and approved.
- The camera and microphone stay permission-controlled and visibly indicated, and the wake word must not
  silently activate the camera.
- A screenshot alone cannot prove an animation: capture whole sequences, and record frame timing and
  dropped frames.

**How everything below was produced:**
- No new package: `package.json` and the lockfile are unchanged since `327fa01`.
- Mock model providers only; no model was called; no paid service.
- Every visual number comes from the production build, captured in headless Chromium with SwiftShader
  (software WebGL) in the development container. **Nothing here was measured on the reference
  Chromebook.**

The design is documented in [`../design/vector-motion-system.md`](../design/vector-motion-system.md).

## Results at a glance

| Check | Result |
|---|---|
| The Orb's identity in every captured frame (13 sequences, 1,115 frames, 795 with the Orb on screen) | Pass. Silhouette IoU ≥ 0.9779 against the art, the light of each ring ≤ 1.184 × the art's, and at most 17/255 beneath the Orb |
| Reduced motion | Pass: the exact art in every frame (NCC 1.0), and no tracked element travels or scales |
| Wake sequence | Stages 1 → 5 at 0, 136, 170, 306 and 1190 ms after the key, then rest |
| No hard cut | Pass: every appearance and disappearance takes at least 100 ms, in every sequence |
| Cleanup | Pass. 0 animations are left at the end of every sequence. Render loops: 1 on the home screen, 2 in the workspaces, 0 under reduced motion |
| Privacy | Pass. 0 `getUserMedia` calls in every capture; no interface code asks for a camera or microphone; voice and camera events are refused without their indicators (unit tests) |
| M-1, M-2 (texture motion against the clip) | **Fail as defined.** The renderer moves light, not texture (see *Gates M-1 to M-4*) |
| The light flow against the clip | Shell −4.08°/s measured against −4.03°/s designed; core swirl 2.8°/s, within the clip's 0.5–3.5°/s |
| M-3 (owner's side-by-side) | **Pending** |
| M-4 (reduced motion) | Pass |
| V-1, V-2, V-3 | Pass: 11 / 11 |
| V-4 (9 states, home and dashboard) | Pass: the Orb's box is pixel-identical in every pair of states |
| B-1, B-3 | Pass: 44 / 44 and 13 / 13 |
| Static comparison with Day 1.1 (44 views) | Only deliberate changes. One regression was found here and fixed (see *Static comparison*) |
| Frame timing | SwiftShader only (see *Frame timing*) |
| Tests | Frontend 128 (95 on Day 1.1); backend 1021 |

## The ten requested areas

| # | Area | What was built | Evidence |
|---|---|---|---|
| 1 | The Orb's continuous life | Light moves through the art's fixed circuitry, even at rest. **Light field:** advected brightness at two scales. **Energy streams:** counter-clockwise round the shell, drifting across the middle, swirling in the core, at the clip's measured speeds. **Breathing and pulses:** breathing with a core heartbeat, and a pulse front from the core every 6–10 s. **Detail:** glints on fine filaments; point sparks drawn only where the art already glows; short light trails when the flow runs fast. **Glow:** a faint bloom and the outer halo. **Rotation:** the art's bands turn by at most 2.2°. All of it is weighted by the art's own luminance, so the dark gaps between circuits stay dark. | `idle` and `states` captures; *Sequence captures*; the light budget tests |
| 2 | Interface animation | **Controls:** press, release spring, hover lift, keyboard focus ring, loading sweep, success and error feedback. **Panels and windows:** travel, scale, a clip that unfolds them, and their frame light drawing in. **Navigation:** a travelling light between rail and dock items. **Data:** graph nodes scale in and edges draw; bars and meters settle. **Text:** status cross-fades, live values light when they change, loading text breathes, streaming answers carry a caret. **Voice:** the waveform's amplitude follows the Orb's state. | `press`, `nav`, `drawer`, `workspace` and `command` captures; unit tests |
| 3 | Wake sequence | 1 recognition, 2 awakening pulse, 3 panels emerge, 4 staggered reveal, 5 ready. The Orb answers first, and the panels begin 160 ms later. | `wake`, `wake-ar`, `wake-reduced`; *Wake sequence* |
| 4 | Workspace transitions | Opened from the rail, a tile or a typed command ("Vector, open Research", «فيكتور، افتح البحث»). A window opens with its scrim, travel, light and frame. Closing runs the reverse, faster. Home folds the workspaces away, glides the Orb back and restores the clock and date. | `workspace`, `command`, `home` and `drawer` captures |
| 5 | One motion controller | `frontend/src/motion/controller.ts`: every input is one `emit`. The controller decides the Orb's state (a fixed precedence) and its impulses. Components never animate the Orb themselves, and one render loop draws it. | controller unit tests |
| 6 | Motion design language | Tokens for durations, easings, staggers, distances and scales, mirrored in CSS (a test keeps them equal), a choreography vocabulary (`data-motion`), and the motion document | `frontend/src/motion/tokens.ts`, `theme/motion.css`, [`vector-motion-system.md`](../design/vector-motion-system.md) |
| 7 | Lightest solution | The Web Animations API, CSS and the existing WebGL renderer. No package was added and GSAP is not used. JavaScript +48.6 kB (+17.8 kB gzip), CSS +8.4 kB (+1.7 kB gzip). | *Files* |
| 8 | Chromebook performance | **Tiers:** ultra, balanced, low and static, chosen automatically; balanced on machines with 4 cores or fewer, or 4 GB of memory or less. **Adaptation:** steps down on late frames and back up after a clean run. **Loops:** paced at the tier's rate, paused while the page is hidden, cancelled on unmount and counted. | *Frame timing*; *Sequence captures* (cleanup). Not measured on the Chromebook. |
| 9 | Accessibility | **Reduced motion:** no travel, scale or rotation; fades of at most 140 ms; the exact Orb art; a still waveform. **Keyboard:** focus gets the same feedback as hover, and leaving views are inert. **Sensors:** voice and camera events need their visible indicators, and nothing requests a microphone or camera. | `wake-reduced`, `workspace-reduced`; *Privacy* |
| 10 | QA | `motion_capture.cjs` runs whole sequences on a fake clock and records every frame. `motion_report.py` produces an MP4 and a contact sheet per sequence, with identity, cut, stage, cleanup and privacy checks per frame and the light-flow measure. Real-time frame timing records dropped and long frames. The clip's own scripts measure M-1 and M-2. | this document |

## Commands

```bash
# frontend gates
cd frontend && pnpm typecheck && pnpm test && pnpm build && cd ..

# motion sequences (production build, fake clock), then the report
node scripts/visual_qa/motion_capture.cjs <out>/wake --sequence wake        # and home, workspace, command,
                                                                          # drawer, press, nav
node scripts/visual_qa/motion_capture.cjs <out>/idle --sequence idle --fps 15 --seconds 10
node scripts/visual_qa/motion_capture.cjs <out>/states --sequence states --fps 15
node scripts/visual_qa/motion_capture.cjs <out>/wake-reduced --sequence wake --reduced   # also workspace
node scripts/visual_qa/motion_capture.cjs <out>/wake-ar --sequence wake --lang ar       # also home
node scripts/visual_qa/motion_capture.cjs <out>/timing --sequence timing                 # alone, real time
node scripts/visual_qa/motion_capture.cjs <out>/timing-cpu4 --sequence timing --cpu 4    # alone, real time
python -I scripts/visual_qa/motion_report.py <report> <out>/{wake,home,...,timing,timing-cpu4}

# M-1 and M-2 with the clip's scripts (scripts/visual_qa/orb/README.md lists every step)
python -I scripts/visual_qa/orb/m_gates.py docs/design/reference/official/orb-motion-measurements.json \
    idle.json idle2.json burst.json burst2.json 3

# identity gates
scripts/visual_qa/home_qa.sh <out> <python>        # V-1 to V-3, 11 captures
scripts/visual_qa/state_matrix.sh <out> <python>   # V-4, 9 states on home and the dashboard
scripts/visual_qa/brand_qa.sh <out> <python>       # B-1, B-3, 44 views
```

The analysis environment is the one in `scripts/visual_qa/orb/README.md`. The fake-clock sequences ran four
at a time. The timing captures ran alone, with nothing else on the machine.

## Unit tests

`frontend/src/test/motion.test.tsx` is new, with 31 tests:

| Group | Tests |
|---|---|
| Motion tokens (2) | The tokens are the same in TypeScript and in CSS; the workspace frame stays inside the cinematic budget |
| Motion controller (8) | **State precedence:** error and alert first, then live speech, voice and work. **Privacy:** a voice wake and voice input are refused while no microphone indicator is shown, and camera activity while no camera indicator is shown. **Other events:** each gets its documented impulse and leaves the Orb's state alone (a table of 10 cases). **Wake:** the five stages run from one timeline, and a wake while open does not restart the sequence. **Still and hidden:** the still art under reduced motion and the static choice; the Orb's clock stops while the page is hidden. |
| Orb motion parameters (6) | **Exact art:** at phase 0 there is no motion, and no state changes anything (V-4 at the unit level). **Rotation:** every structural rotation stays within its bound in every state and impulse. **Light budget:** no bloom washes over the detail. **The wake's pulse** follows the recognition. **Light flow:** it runs as in the reference clip and wraps without a seam. **Quality:** it adapts down on late frames, never below low, and back up after a clean run. |
| Choreography (4) | Groups stagger by order, mirrored pairs open together, and contents follow; the travel mirrors in Arabic; closing runs in reverse order and holds the last frame; under reduced motion every change remains, as short fades without travel |
| Presence (2) | It mounts and unmounts at once where the browser cannot animate; a leaving view stays inert and hidden from assistive technology until its exit ends |
| Navigation commands (4) | Open workspaces in English and Arabic, with or without the wake word; close, return to the dashboard or go home; leave everything else to the conversation; can never switch on a camera or microphone |
| Privacy (1) | No interface code calls `getUserMedia`, `getDisplayMedia`, `enumerateDevices` or `SpeechRecognition` |
| Text and data feedback (2) | A live value lights when it changes, not when it first appears; loading text breathes until the data arrives |
| Render loops (2) | The waveform's loop counts only while its panel is mounted and the page is visible; no waveform loop runs under reduced motion or the static tier, and its frame is still drawn |

Three checks were confirmed by breaking the code on purpose and restoring it (the restore was checked
with `cmp`):
- forcing the waveform to animate under reduced motion fails the render-loop test ("expected 1 to be +0");
- letting a state's brightness leak in at phase 0 fails the exact-art test;
- the light-budget test caught the alert burst lifting the fringe under the Orb to 22/255 during development
  (see *The Orb* in the motion document, §3.1).

## Sequence captures

Each sequence was captured on Playwright's fake clock with `?motionqa`. Before each screenshot the harness
waits until the page stops changing, and every running animation is driven from the page clock. Per frame
it records:
- the screenshot;
- the Orb's device frame and shader parameters;
- the controller's snapshot;
- the running animations and render loops;
- the `getUserMedia` count;
- the opacity, clip and transform of the tracked elements.

The report checks the Orb against the art in every frame where it is on screen:
- the silhouette IoU (≥ 0.97);
- the mean light of five rings from the core to the rim (≤ 1.20 × the art's);
- on the home screen, nothing beneath the Orb (≤ 19/255).

| Sequence | Frames | Orb frames | Orb NCC mean (min) | IoU min | Ring light max | Beneath max | Loops at the end |
|---|---|---|---|---|---|---|---|
| wake | 73 | 73 | 0.8504 (0.6893) | 0.9779 | 1.1843 | 14 | 2 |
| wake, Arabic | 73 | 73 | 0.8504 (0.6893) | 0.9779 | 1.1843 | 14 | 2 |
| wake, reduced motion | 73 | 73 | 1.0 (0.9998) | 0.9997 | 1.0001 | 10 | 0 |
| home | 55 | 55 | 0.9108 (0.874) | 0.9862 | 1.1143 | 15 | 1 |
| home, Arabic | 55 | 55 | 0.9108 (0.8739) | 0.9855 | 1.1143 | 15 | 1 |
| workspace | 76 | 20 | 0.9609 (0.8803) | 0.9866 | 1.0675 | — | 2 |
| workspace, reduced motion | 76 | 26 | 1.0 (1.0) | 1.0 | 1.0 | — | 0 |
| command | 76 | 20 | 0.9536 (0.884) | 0.987 | 1.0659 | — | 2 |
| drawer | 49 | 11 | 0.9437 (0.8803) | 0.9866 | 1.1058 | — | 2 |
| press | 55 | 11 | 0.8932 (0.8872) | 0.987 | 1.0497 | — | 2 |
| nav | 94 | 18 | 0.9541 (0.8803) | 0.9866 | 1.1382 | — | 2 |
| idle (15 fps, 10 s) | 150 | 150 | 0.9119 (0.8344) | 0.9894 | 1.1136 | 14 | 1 |
| states (15 fps, 14 s) | 210 | 210 | 0.8949 (0.7369) | 0.9799 | 1.1582 | 17 | 1 |
| **13 sequences** | **1,115** | **795** | | **0.9779** | **1.1843** | **17** | |

- **Orb frames** are the frames where the Orb is on screen and not covered by a window. "Beneath" is
  measured on the home screen only.
- **NCC** compares the moving Orb with the still art. It shows how far the light moves from the art. It is
  not a gate on its own: the moving Orb is meant to differ from the still art in its light, and the
  report's floor is a mean of 0.85. The lowest frames are the wake's recognition flash and the alert
  burst. The wake's mean, 0.8504, is the closest to that floor. Its dip comes from the rotation kick during
  the Orb's glide to its dashboard place: 2.2° at most, as everywhere.
- **Exactness.** In the idle sequence, the frames at motion phase 0 match the art with NCC 0.9998. Under
  reduced motion every frame is the art: the shader is not running, so the browser draws the same image.
- **Every sequence** passed:
  - no page errors;
  - no appearance or disappearance under 100 ms;
  - 0 animations in the document and 0 tracked by the wrapper at the end;
  - render loops within the view's limit;
  - 0 `getUserMedia` calls;
  - under reduced motion, no tracked element travels or scales.

**The light flow at idle** (the report's scan of the travelling light, frames after the startup ramp):

| Band | Measured | Designed from the clip | Coherence (scan peak / median) |
|---|---|---|---|
| Shell | −4.075°/s (counter-clockwise) | −4.03°/s (phase A, × the measured flow rate 1.055) | 9.36 |
| Core | +2.8°/s (clockwise) | 2.04°/s; the clip's range is 0.5–3.5°/s | 2.81 |

**Repeatability.** The capture set was run five times during the day, on successive builds. The last two
builds differ only in the CSS rule fixed under *Static comparison*. Runs agree to within three small
residuals. None of them changed a verdict, and between the last two runs the report's Orb figures moved by
less than 0.001:
- **The page clock's start.** The page time of frame 0 differed between runs by 0–16 ms, depending on the
  sequence: 1 ms in the wake, 6 ms in the states sequence, 16 ms in the drawer. Moving elements are then a
  fraction of a pixel apart. During the Orb's glide (wake frames 5–13), the last two runs differ by up to
  113 of 255 across its fine circuitry, outside the corrected figure. The 30 fps Orb can also show its
  neighbouring frame (for example 2.688 s of motion time against 2.656 s).
- **A screenshot race, seen once.** In one run of five, the drawer's frame 1, taken right after the click,
  already showed the scrim while its probe read opacity 0. In the other four runs that frame matches its
  probe.
- **Scaling windows.** While a window scales (the workspace close, frames 51–57 of 76), its outermost
  antialiased pixel column can differ, by up to 79 of 255 in one column, and its content by 1 level of 255.

The figures in this document come from the last run, on the final build.

## Wake sequence

| Stage | Starts (ms after Ctrl+K) | Observed |
|---|---|---|
| 1 Recognition | 0 | The Orb brightens at once: core +6 %, shell +4 %, a rise in bloom and flow |
| 2 Awakening pulse | 136 | The pulse front leaves the core and crosses the circuitry; the Orb glides to its dashboard place |
| 3 Panels emerge | 170 | The top bar, rail, panels, command bar and dock travel and unfold in mirrored pairs |
| 4 Staggered reveal | 306 | Rows, values, icons, bars and graph nodes follow their panels |
| 5 Ready | 1190 | Everything has settled; the controller returns to stage 0 |

- The Arabic wake has the same stage times, with the travel mirrored.
- Under reduced motion the stages merge (1 at 0 ms, 4 at 136 ms, then rest). The Orb stays the exact art
  throughout.
- The wake never touches the camera or the microphone. The microphone button stays disabled and labelled
  as planned.

## Frame timing

The `timing` sequence runs in real time, without the fake clock, with nothing else running on the machine.
It loads the home screen, waits 2.5 s, and records three windows:
- **rest:** 5 s of the home screen at rest;
- **wake:** 2.5 s from Ctrl+K, through the whole wake;
- **return home:** 2 s from Escape.

It records two clocks:
- every `requestAnimationFrame` interval of the page, against the display's 60 Hz. An interval over
  1.5 × 16.7 ms counts as **dropped**.
- the Orb loop's own frame intervals, against its 30 fps target (33.3 ms). An interval over 50 ms counts as
  **late**.

The container has 4 cores, so the automatic quality started at the balanced tier (30 fps).

| Window | No throttling | CPU throttled 4× |
|---|---|---|
| Page at rest | 51.0 fps; p50 16.7 ms, p95 33.4, p99 66.7, max 83.3; 22 of 256 dropped; 10 over 50 ms | 21.7 fps; p50 50 ms, p95 83.4, p99 100.1, max 133.3; 15 over 50 ms |
| Page during the wake | 29.8 fps; p50 33.3 ms, p95 83.4, max 100; 11 over 50 ms | 15.1 fps; p50 50.1 ms, p95 150, max 216.7; 19 over 50 ms |
| Page during the return home | 32.2 fps; p50 16.7 ms, p95 83.3, max 116.6; 11 over 50 ms | 17.1 fps; p50 50 ms, p95 126.7, max 150.1; 9 over 50 ms |
| Orb at rest | 140 frames; mean 36.3 ms (27.5 fps); p50 33.3, p95 66.7, max 83.3; 11 late | 110 frames; mean 46.7 ms (21.4 fps); p50 50, p95 99.9, max 133.3; 16 late |
| Orb during the wake | 57 frames; mean 44.2 ms (22.6 fps); p50 33.4, p95 83.4, max 100; 12 late | 42 frames; mean 71.4 ms (14.0 fps); p50 50.1, p95 150, max 266.6; 21 late |

- **After each run:** 0 animations, and 1 render loop (the Orb's) on the home screen. The quality had
  stepped down to the low tier, as designed when frames run late.
- **Run to run.** A second run, on the previous build (it differs only by the one-line CSS fix described
  under *Static comparison*, which does not touch motion), gave:
  - without throttling: the page at rest 49.4 fps; the Orb at rest a mean of 36.6 ms; during the wake a
    mean of 44.2 ms, max 116.7;
  - throttled 4×: the Orb at rest a mean of 40.5 ms; during the wake a mean of 60.2 ms, max 250.

  Single runs therefore vary: the Orb's mean by up to 19 % (60.2 against 71.4 ms in the throttled wake),
  and the page's rate during the wake by 29 % (38.5 against 29.8 fps).
- **What this does not show.** The WebGL here is SwiftShader, which draws on the container's CPU in
  Chromium's GPU process. DevTools' CPU throttling slows only the page's main thread, not SwiftShader.
  Neither column predicts the reference Chromebook, whose GPU draws the shader. P-1 and P-2 are still to
  be run there.
- **Memory.** Chromium rounds `usedJSHeapSize` (10,000,000 bytes in both runs) unless it is started with
  precise memory information, so that figure is not a measurement. Leaks were checked instead by counting
  the running animations and render loops at the end of every sequence (see *Sequence captures*).

## Gates M-1 to M-4

The motion gates compare the renderer with the reference clip. M-1 and M-2 use the clip's own scripts.

**Method:**
- Capture the renderer at the clip's 50/3 fps: 100 idle frames, and the states sequence, whose alert burst
  starts at frame index 117.
- Rescale 39 frames of each to the clip's geometry (`scripts/visual_qa/orb/rescale.py`), so that the r95
  and the centroid match the clip's frame 1. One transform is used for every frame.
- Run `analyze.py` and `analyze2.py`, and apply the thresholds with `m_gates.py`.

**M-1: steady motion against phase A (fails as defined).**

| Measure | Renderer | Clip | Limit | Verdict |
|---|---|---|---|---|
| Shell speed, E | 0.2 px/s | −0.4 | ±20 % or ±2 px/s | pass |
| Shell speed, S | 0.3 px/s | −9.5 | ±20 % or ±2 px/s | **fail** |
| Shell speed, W | 0.3 px/s | −19.1 | ±20 % or ±2 px/s | **fail** |
| Shell speed, N | 0.3 px/s | −0.6 | ±20 % or ±2 px/s | pass |
| Body yaw (centre strip) | 0.07 px/s | 2.655 | ±20 % | **fail** |
| Core swirl | 0.435°/s | — | 0.5–3.5°/s | **fail** |
| Background flow, camera | median 0.003 / 0.004 px/frame, max 0.036 | static | 0 | pass |
| Frame difference (information) | 0.266 | 6.115 | — | — |

**M-2: the burst against phase D (fails as defined).**

| Measure | Renderer | Clip | Limit | Verdict |
|---|---|---|---|---|
| Peak shell speed | 0.116 R/s (14.3 px/s) | 1.175 R/s | 0.9–1.3 R/s | **fail** |
| Radius growth, from the burst's first frame | 0.63 % | 8.8 % | 7–10 % | **fail** |
| Duration (at or above half the peak) | 0.12 s | — | 0.45–0.65 s | **fail** |
| Identity after recovery | every frame passes the identity checks | — | V-2 | pass |

**Why they fail.** Optical flow measures how the picture's texture moves.
- In the clip, the circuitry itself shifts and morphs from frame to frame: the mean frame difference is 6.1
  levels.
- The owner's rules forbid changing the Orb's shape, geometry, proportions or circuitry identity. So the
  renderer keeps the circuitry fixed and moves light through it: the mean frame difference is 0.27 levels.
  For the same reason the burst cannot grow the radius.

The gates are not loosened or redefined here. The light itself is measured instead, as a supplementary
figure that is not a gate:
- At idle, the shell's light runs at −4.08°/s against −4.03°/s designed, and the core at 2.8°/s.
- In the burst, the light speeds up to 7.98 × its flow 0.12 s after the alert. That is 0.48 R/s at 0.9 R
  (idle: 0.064 R/s). It stays above half its peak for 0.3 s (60-ms frames). The shell brightens by 6.6 %
  and the core dims by 4 %, as in the clip's phase D.

**M-3 (pending the owner).** The side-by-side video puts the reference clip (looped, left) next to the
renderer at idle (right), at the same scale and 15 fps. Whether light moving through the fixed circuitry
reads as the clip's motion is the owner's decision.

**M-4 (passes).** Under `prefers-reduced-motion`, every frame of `wake-reduced` and `workspace-reduced` is
the art (Orb NCC 1.0, at least 0.9998 in every frame), with no change from frame to frame beyond resampling.

**Knobs, if the owner wants more motion** (all in `frontend/src/orb/`):
- `impulseFlow`, the burst's flow gain: 7 now. 17 would bring the burst's light to the clip's 1.1 R/s.
- The burst's release: 0.3 s. About 0.5 s would match the gate's duration.
- `streamAmp`, the stream intensity: 0.6.
- The bloom: 0.03 at rest, +0.35 for the wake and +0.15 for a burst.
- The wake's rotation kick: 0.8.

None of these changes the art, and each stays inside the light budget's tests.

## Identity gates

**V-1, V-2, V-3 (`home_qa.sh`, 11 captures): pass.**
- The home screen in English with every renderer (WebGL2, WebGL1, `<img>`) at 1671×941; Arabic;
  1600×900, 1366×768, 1280×800 at DPR 2, and 1920×1080; a resize from 1280×800.
- The dashboard in English and Arabic.

**V-4 (`state_matrix.sh`): pass on the home screen and the dashboard.** All 9 Core states (startup, idle,
listening, thinking, processing, executing, responding, alert, error) were pushed over the mocked event
stream, at motion phase 0.
- The Orb's box is identical between every pair of states: the largest pixel difference is 0 and the mean
  ΔE2000 against idle is 0.0.
- V-2 and V-3 pass in all 18 captures.
- The states reached the page. On the dashboard, every state changes 1,344–3,154 pixels outside the Orb
  (the Intelligence panel's state text). The home screen shows no state, by design.
- The 13 workspace windows were not captured separately: their scrim covers the Orb, so V-2 is undefined
  there. They draw the official art only as still images (the Core States screen), which B-1 and B-3 cover.

**B-1 and B-3 (`brand_qa.sh`): pass.** 0 off-brand pixels in 44 views, and 13 / 13 regression baselines.
The baselines are Day 1.1's, unchanged. The largest share of pixels over 24 levels is 0.00021 (limit
0.002), on `hov-module-en`. The largest mean difference is 0.072 (limit 1.5), on `drw-modules-en`.

### Static comparison with Day 1.1

Every one of the 44 views was captured from the Day 1.1 build (`327fa01`, in a separate worktree) and from
this build, and compared pixel by pixel. Only these differences exceed 4 levels:

| Difference | Where | Pixels > 24 levels | Why |
|---|---|---|---|
| The send arrow is gold, not grey | the command bar, in every dashboard view | 220 (about 160 under a scrim) | The button is enabled now: the command bar takes navigation commands in every profile. An enabled send button has always been gold; on Day 1.1 it was disabled in the preview profile. |
| The hovered icon is larger | `hov-dock`, `hov-rail`, `hov-top`, `hov-module` | 91–262 | The hover feedback lifts icons to 1.08 × (motion document §4.5) |
| Tiny antialiasing | `drw-graph-en` | 1 | The graph's edges draw themselves; their final stroke is antialiased slightly differently |

Elsewhere the views differ by at most 4 levels, mostly 1–2 levels across the drawers, where the scrim is
now drawn on `::before`.

**A regression found here, and fixed.** In the first run of this comparison, the System panel's core-load
figure ("84%") was drawn in the label's small type. `LiveValue` (added in `57cec66`) wraps the value in a
`<span>`, and the label rule `.vx-sys-ring-label span` matched it. The rule is now `.vx-sys-ring-label >
span`. B-3 had passed it: 161 pixels over 24 levels is under its 0.2 % limit. That is why the comparison of
all 44 views against the previous day's build is part of this verification. Every figure in this document
comes from the corrected build.

## Privacy and permissions

- No interface code calls `getUserMedia`, `getDisplayMedia`, `enumerateDevices` or `SpeechRecognition`. A
  unit test scans `src` for them.
- Every capture counts `getUserMedia` calls: 0 in all 15.
- The motion controller refuses a voice wake and voice input unless the microphone indicator is on. It
  refuses camera activity unless the camera indicator is on. Turning the microphone indicator off ends any
  live voice input. All three are unit-tested.
- Only the future voice module may set the indicators, while the device really is on and shown. No code sets
  them today.
- The wake sequence never touches the camera. There is no wake-word engine yet.
- Typed navigation commands are parsed locally. They never reach the conversation, and they cannot switch
  on a camera or microphone (unit test).
- Guardian and its approvals are unchanged.

## Registry

- **`hud.orb_motion`** (new, M2, P0): light through the fixed circuitry, states, impulses and quality tiers.
  It depends on `hud.orb_identity` and `hud.energy_core`.
- **`hud.workspaces`** (new, M2, P0): the wake sequence, transitions and typed navigation commands. It
  depends on `hud.home`, `hud.shell` and `hud.orb_motion`.
- **Notes updated:** `hud.energy_core` (each state now sets the Orb's motion), `hud.orb_identity` and
  `hud.home`.
- **Counts:** 19 × M3, 26 × M2, 30 × M1 (75). Nothing is M4: nothing was measured on the Chromebook.

## Changed tests

| Test | Change | Reason |
|---|---|---|
| `app.test.tsx` › the dashboard test | The textbox is now enabled, with the accessible description "conversation is not available in this profile" | The command bar takes local navigation commands in every profile |
| `app.test.tsx` › "reports the wake and the return home to the motion controller, with their source" | New | Covers the wake and home reporting |
| `chat.test.tsx` › "keeps the command bar disabled where conversation is off (preview)" | Rewritten as "takes navigation commands but never converses where conversation is off (preview)" | The same command-bar change. Anything that is not a command is still refused and never opens the chat socket. |
| `chat.test.tsx` › "returns to the minimal home screen on a typed “Vector, go home”" | New | Covers the typed home command |
| `motion.test.tsx` | New file, 31 tests | The motion system |

No test was removed, skipped or loosened. The count went from 95 on Day 1.1 to 128: 31 + 1 + 1 new.

## Files

**New:**
- `frontend/src/motion/`: `controller.ts`, `tokens.ts`, `easing.ts`, `animate.ts`, `choreo.ts`,
  `Presence.tsx`, `useGlide.ts`, `frameStats.ts`, `qa.ts`;
- `frontend/src/orb/motion.ts` and `frontend/src/components/shell/command.ts`;
- `frontend/src/theme/motion.css` and `frontend/src/test/motion.test.tsx`;
- `scripts/visual_qa/motion_capture.cjs`, `motion_report.py`, `state_matrix.sh` and `state_matrix.py`;
- `scripts/visual_qa/orb/rescale.py` and `m_gates.py`;
- `docs/design/vector-motion-system.md` and this document.

**Changed:**
- `frontend/src/orb/renderer.ts` (the motion shader and sparks) and `OrbLayer.tsx` (the loop, tiers,
  pause and resume);
- `App.tsx` (the wake and home), `main.tsx` (the QA hook), `Shell.tsx` (the command bar, navigation light,
  wake reveal) and `ScreenHost.tsx` (window transitions);
- the panels: `Panel`, `Drawer`, `IntelligencePanel` (the waveform), `SystemPanel` (live values),
  `ModulesPanel`, `TasksPanel`, `ActivityPanel` and `KnowledgeGraphPanel`;
- `ClockWidget.tsx` (the clock and date return after the Orb);
- `theme/global.css` and `screens.css`, and `i18n/messages.ts`;
- `backend/src/vector/config/capabilities.yaml` (the registry).

**Documentation:**
- `capability-quality-gates.md` (the Day 2 M and V-4 notes);
- `7-day-acceleration-plan.md`, `current-project-state.md`, `new-feature-registry.md` (F-01, F-02, F-05,
  F-10, F-20), `roadmap.md` and `README.md`;
- `scripts/visual_qa/orb/README.md`;
- the Day 1.1 verification (its second CI run).

**Bundle:**
- main JavaScript: 301.63 kB (95.49 kB gzip) → 350.22 kB (113.28 kB gzip);
- CSS: 65.69 kB (11.53 kB gzip) → 74.11 kB (13.23 kB gzip).

**Not committed:** the captures, MP4s and contact sheets. They are regenerated by the commands above.

## Gates

| Gate | Command | Result |
|---|---|---|
| C-1 | `ruff check src tests`; `ruff format --check src tests` | Clean ("All checks passed!"; 314 files already formatted) |
| C-2 | `mypy` | No issues in 279 source files |
| C-3 | `lint-imports` | 24 contracts kept, 0 broken |
| C-4 | `pytest` | **1021 passed**, 1 warning, 273.55 s, the same count as Day 1.1. The backend changed only in its registry YAML. |
| C-5 | `pnpm typecheck`, `pnpm test`, `pnpm build` | Pass: 7 files, 128 tests; the bundle above. The build is byte-identical to the one every capture in this document used (`index-D8mGND5g.js`, `index-CaE4BZG_.css`). |
| C-6 | `python3 scripts/scan_secrets.py`; no weights; no binaries | 672 files (every staged file), 0 findings. No image, video, audio or weight file was added since `327fa01`. The largest new file is this document (33 kB). |
| C-7 | GitHub Actions on the pushed commit | Run 48757135051 on `d91c111`: all 5 jobs passed. They are Backend (Python 3.12), Backend (Python 3.13), Backend scientific extras, simulation and engineering (Python 3.12), Frontend, and Security. The Frontend job ran 7 files and 128 tests. The base backend jobs ran 914 passed and 107 skipped (the scientific extras run in their own job), with 85 % coverage including branches: the same figures as Day 1.1's CI. |
| B-0 | `brand.test.ts` | Pass |
| B-1 | `brand_qa.sh` | Pass: 0 off-brand pixels in 44 views |
| B-3 | `brand_qa.sh` | Pass: 13 / 13, against Day 1.1's baselines |
| V-1, V-2, V-3 | `home_qa.sh` | Pass: 11 / 11 |
| V-4 | `state_matrix.sh` | Pass: 9 states on the home screen and the dashboard |
| M-1, M-2 | `m_gates.py` | **Fail as defined** (see *Gates M-1 to M-4*) |
| M-3 | the owner's review of the side-by-side video | **Pending** |
| M-4 | `motion_report.py` on the reduced-motion captures | Pass |
| Motion report | `motion_report.py` on 15 captures | 0 failed checks |

## Not done, and limits

- **M-1 and M-2 fail as defined**, and **M-3 waits for the owner** (see above).
- **The Orb zoom (F-10)** was planned for Day 2 and was not started. It is carried forward.
- **The Chromebook.** Nothing was measured on it; the frame times above are SwiftShader's. P-1 and P-2 are
  still prepared and not run.
- **Voice.** There is no wake word, voice input or speech output yet. The listening and speaking paths of
  the controller are built and gated, but nothing feeds them. The voice is not activated until its
  integration is verified (Days 3–4).
- **Unwired events.** Research, task, notification, verification, gesture, camera and the other
  non-Core events are handled and unit-tested in the controller. No module reports them yet.
- **Browser checks in CI.** The motion captures, V, B and M gates run locally, not in CI. Their figures are
  tied to the container's Chromium and SwiftShader.
- **The breathing period** (5.6 s) is an assumption: the clip is too short to measure one.
- **Owner acceptance.** Day 1.1's visual acceptance and the concept boards it names are still outstanding.
