# V.E.C.T.O.R. motion system

The motion and interaction engine of the HUD: what moves, what never changes, how one controller drives
all of it, and how it is tested. Companion documents:
[`docs/orb-identity-and-motion-spec.md`](../orb-identity-and-motion-spec.md) (the Orb's identity rules and the
reference-clip measurements), [`vector-design-system.md`](vector-design-system.md) (colour, type, components)
and [`docs/verification/phase-c-day-2-motion.md`](../verification/phase-c-day-2-motion.md) (measured results).

## 1. Principles

- **One Orb, one controller, one set of tokens.** Components report what the system is doing to the motion
  controller (§2). They never run animation systems of their own. Every timing and curve comes from the
  tokens (§4.1).
- **Motion hierarchy.** Continuous motion belongs to the Orb and to live data: the waveform, the activity
  bars, meters and streaming text. Panels, windows and controls move only in answer to an event (wake, open,
  close, press, select) and then rest.
- **The Orb's identity never moves.** Its shape, silhouette, geometry, proportions, colours, central
  structure and circuitry are those of the official art in every frame. There is no pedestal, base, support,
  platform, floor, reflection or light pool.
  - Life comes from light moving through the fixed circuitry: brightness, flowing light, pulses, glints,
    sparks and bounded rotations of the art's own bands (at most 2.2°).
  - The art is never warped, scaled per band, recoloured or replaced.
  - The supplied reference clip (`docs/design/reference/official/orb-motion-reference-416x368.mp4`) sets the
    speeds and amplitudes. Its measurements are in the identity spec, §5–§6.
- **Nothing appears or vanishes in one frame.** Every appearance and disappearance lasts at least 100 ms. The
  frame-by-frame QA measures this (§9).
- **No animation library.** Motion uses the Web Animations API, CSS and the existing WebGL renderer, with no
  new package. GSAP is not used: its licence was not independently verified and approved, and nothing here
  needs it.

## 2. The motion controller

`frontend/src/motion/controller.ts` holds one instance, `motion`.

### 2.1 Events

Every input of the system is one `emit` call. Each event can change the state the Orb expresses, add an
impulse (§3.3), or both. Events marked *(not yet wired)* are handled and unit-tested in the controller, but no
module reports them yet. They are ready for the modules named, which come later.

| Event | Who reports it | Orb response |
|---|---|---|
| `wake {source}` | Ctrl/⌘+K, a click on the Orb, a typed command; `voice` only with a visible microphone | wake impulse; starts the wake sequence (§5) |
| `acknowledge` | a wake or command while the workspaces are already open | pulse 0.6; nothing else moves |
| `ready` | the wake's entrance has settled | ends the sequence (stage 5 → 0) |
| `home` | Esc, a typed "go home" / "الرئيسية" | pulse 0.5 |
| `workspace.open {id}` / `workspace.close {id}` | a window opens or closes | pulse 0.7 / 0.4 |
| `activity {state}` | the Core's status and the conversation lifecycle | the state table (§3.2); alert → burst, error → dim, idle → thinking → pulse 0.8, responding → burst 0.5 |
| `voice.input {active, level}` | *(not yet wired)* the voice module, only with a visible microphone | listening; pulse 0.5 when it starts |
| `speech.output {active, level}` | *(not yet wired)* the voice output | responding; burst 0.6 when speech starts |
| `research {active}`, `task {active}` | *(not yet wired)* research and agent work | processing (from idle) / executing; pulse 0.6 when it starts |
| `camera {active}` | *(not yet wired)* the perception module, only with a visible camera indicator | pulse 0.3 |
| `gesture {name}` | *(not yet wired)* the gesture input | pulse 0.4 |
| `notification {level}` | *(not yet wired)* notifications | pulse 0.6 (warn 0.8) |
| `verification {ok}` | *(not yet wired)* verification results | pulse 0.6, or burst 0.5 on a failure |
| `error` | *(not yet wired)* errors outside the Core's own state | dim |

**State precedence.** The Orb shows the Core's error or alert first. Then come live speech (responding),
live voice (listening), a running task (executing) and research (processing, when the Core is idle). Last
comes the Core's own state.

**What the controller exposes.** A snapshot holds the state, the view, the wake stage, the reduced-motion
flag, the tier and its setting, and both sensor indicators. Subscribers are told about every change. A log of
the last 200 events (with motion time) serves QA and the tests.

### 2.2 Privacy gates

These gates are enforced in `emit` and covered by `src/test/motion.test.tsx`.

- A wake from the voice path, and live voice input, are **refused** unless the microphone indicator is on
  (`setMicIndicator(true)`). Only the future voice module may set it, while the microphone really is on and
  shown. Switching the indicator off also ends any live voice input.
- Camera activity is refused unless the camera indicator is on (`setCameraIndicator`). The wake sequence never
  touches the camera.
- No interface code calls `getUserMedia`, `getDisplayMedia`, `enumerateDevices` or `SpeechRecognition`. A
  unit test scans `src` for these calls, and every capture counts `getUserMedia` calls (0 in every sequence).
- The microphone button in the command bar stays disabled and labelled as planned. There is no wake-word
  engine yet, so the Orb cannot react to a sensor that the user cannot see is on.

### 2.3 The Orb's clock and quality

- `sample(now)` advances the flow phases at the current activity's speeds. Each activity approaches the next
  state's values with a 0.6 s time constant, so a state change never jumps.
- It adds the idle pulses: one every 6–10 s, at seeded times, strength 0.9. It drops expired impulses and
  returns the shader parameters.
- `pause`/`resume` stop motion time while the page is hidden, so nothing jumps when it is shown again.
- `frame(interval)` feeds the adaptive tier (§7.1).

## 3. The Orb

The motion model is `frontend/src/orb/motion.ts`, the shader is `renderer.ts`, and the loop is
`OrbLayer.tsx`.

### 3.1 What moves

All of the following multiply or add light on the official art. At motion-envelope 0 (the first frame, the
static tier, reduced motion, `?still=0`) the output is the exact art. That is unit-tested, and per-frame NCC
against the art is 0.9998 in the captures.

| Element | Behaviour | Source |
|---|---|---|
| Light field | advected low- and high-frequency brightness (amplitude 0.13 / 0.07 × energy) | clip, spec §5 (±6.5 %) |
| Energy streams | sparse light runs counter-clockwise round the shell (0.067 rad/s, 3.8°/s), drifts right across the middle (0.027 R/s) and swirls clockwise in the core (2°/s), each at the state's flow speed; amplitude 0.6 × energy | clip phase A (spec §6) |
| Breathing | core ±3.2 %, shell ±2.6 % (0.9 rad behind), period 5.6 s; heartbeat +2 % in the core every 2.8 s | the period is an **assumption**: the clip is too short to measure one |
| Pulses | radial fronts from the core at 1.35 R/s (crossing in about 0.8 s); idle every 6–10 s | design |
| Band rotation | core, middle, shell and core swirl oscillate on incommensurate periods (6.1–11.3 s); a burst or wake adds a kick; every band is clamped to ±2.2° | clip (bands turn, never deform) |
| Glints | sparse highlights travelling along fine filaments (pixels brighter than their surroundings) | design |
| Sparks | GL_POINTS travelling with the flow, seeded inside 0.9 R and drawn only where the art already glows | design |
| Trails | three short upstream steps (at most about 2 % of R), strength ≤ 0.15, only when the flow runs fast | design |
| Bloom | small glow at rest 0.03 (× the state's glow), raised by impulses and pulse fronts | design |
| Halo | the wide outer glow at the rim, following the state only | design |

The light field, streams, pulse fronts and trails act **on lit circuitry only**: the weight is
`smoothstep(0.03, 0.15, L)` of the art's own luminance. The art's faint fringe and the dark gaps between
circuits keep their own light. Before this weighting, those effects lifted the fringe just below the Orb
to 22/255 during an alert burst, which broke rule I-3. Now the maximum there is 17/255 in every state.

### 3.2 States

| State | Flow | Core | Energy | Gain | Glow |
|---|---|---|---|---|---|
| idle | 1 | 1 | 1 | 0 | 1 |
| listening (level l) | 1.15 | 1.1 | 1.15 + 0.25 l | 0.02 + 0.04 l | 1.2 |
| thinking, processing | 1.6 | 1.8 | 1.35 | 0.02 | 1.25 |
| executing | 1.3 | 1.2 | 1.2 | 0.01 | 1.15 |
| responding (level l) | 1.2 | 1.3 | 1.2 + 0.3 l | 0.02 + 0.05 l | 1.3 |
| alert | 1.1 | 1.1 | 1.1 | 0 | 1.1 |
| error | 0.4 | 0.4 | 0.6 | −0.1 | 0.7 |

Flow and core are speed multipliers. Energy scales the light field, streams and shimmer. Gain is added
brightness, and glow multiplies the bloom and halo. The Orb looks the same in every state; only its movement,
illumination and response intensity change.

### 3.3 Impulses

| Impulse | Light | Bloom boost | Rotation kick | Pulse front | Life |
|---|---|---|---|---|---|
| wake | core +6 %, shell +4 % (attack 0.09 s, release 0.5 s) | 0.35 | 0.8 | 0.28, 0.12 s after the wake | 1.8 s |
| burst | shell +6.6 %, core −4 % (0.1 s / 0.35 s), as the reference's phase D | 0.15 | 1.0 | 0.22 | 1.4 s |
| pulse | — | 0.25 × strength | — | 0.14 | 1.3 s |
| dim | core −8 %, shell −5.6 % | — | — | — | 1.6 s |

Bursts and wakes also speed the light flow for a moment. A burst of strength 1 runs the shell's light at about
8 times its steady speed: 0.48 R/s at 0.9 R, measured from the captured shader parameters. The reference's
burst (phase D) has a median of 0.23 R/s, with peaks of 1.0–1.2 R/s in one quadrant. Here the light runs at
one speed all round the shell, so the peak lies between those two figures. The gain is one constant
(`impulseFlow`, 7): 17 would bring the peak to the clip's 1.1 R/s.

### 3.4 Light budget

The user's rule is: avoid bloom that destroys the fine circuitry. In numbers:

- Unit tests (`motion.test.tsx`, "lights the circuitry within its budget"):
  - The wake lifts the core by at most 6.1 % and more than the shell, and the shell by at most 4.1 %.
  - Its front is at most 0.28, its bloom at most 0.062, and its trails at most 0.15.
  - The burst raises the shell by 6–6.7 % and dims the core by more than 3.5 %. Its bloom is at most 0.044 and
    its front at most 0.22.
  - Neither impulse changes the wide halo.
- Per frame (`motion_report.py`):
  - The mean light of each of five rings (core to rim) is at most 1.20 × the art's.
  - Nothing under the Orb exceeds 19/255.
  - The silhouette IoU with the art is at least 0.97.
- Bloom (`col += glow × (rest + 0.15 × pulse)`) is the faint part. Brightening comes from gain on the art's
  own pixels, which keeps the gaps between circuits dark.

The single constants worth tuning are `streamAmp` (0.6, the stream intensity) and the bloom levels in
`orbUniforms` (rest 0.03, wake boost 0.35, burst boost 0.15).

### 3.5 Identity checks

| Rule | Check |
|---|---|
| Same picture on every path | WebGL2 → WebGL1 → `<img>`; exact art at envelope 0 (unit test; per-frame NCC 0.9998) |
| Shape and silhouette | IoU ≥ 0.97 against the art in every captured frame (measured minimum 0.9779, during the wake) |
| Rotation bounded | `MAX_ROTATION_DEG` 2.2, for every state and impulse (unit test) |
| Nothing underneath (I-3) | ≤ 19/255 below the Orb in every home frame, every state |
| Reduced motion | the Orb is the exact art in every frame (NCC 1.0, measured) |

## 4. Interface motion

### 4.1 Tokens

`frontend/src/motion/tokens.ts` holds the tokens, mirrored as CSS properties in `src/theme/motion.css`. A
test keeps the two equal.

| Token | Values |
|---|---|
| Duration | instant 80 ms (press, colour) · fast 140 ms (hover, focus) · base 220 ms (items) · slow 360 ms (panels, indicators) · deliberate 560 ms (windows, the Orb's move) · cinematic 900 ms (the wake settles inside it) |
| Easing | standard `cubic-bezier(0.2, 0.7, 0.2, 1)` · enter `(0.05, 0.7, 0.1, 1)` · exit `(0.3, 0, 0.8, 0.15)` · move `(0.45, 0, 0.15, 1)` · spring: CSS `linear()` (damping 0.72, 3.8 % overshoot), else `(0.34, 1.3, 0.64, 1)` |
| Stagger | tight 24 ms · base 36 ms · loose 60 ms; at most 14 steps per group |
| Distance | near 8 · base 16 · far 24 stage px |
| Scale | enter 0.965 · press 0.96 · exit 0.98 |

### 4.2 Playing an animation

Every scripted animation goes through `play()` in `src/motion/animate.ts`, built on the Web Animations API:

- It uses the independent `translate`, `scale` and `rotate` properties, so it never fights a component's own
  transform.
- It tracks the live animations (a leak check).
- Under reduced motion, travel and scale are removed: what remains is a fade of at most 140 ms after at most
  80 ms. `effectiveTiming` applies the same clamp to the choreography's own schedule.
- It hands every animation to the QA sink (§9.2).

### 4.3 Choreography

`src/motion/choreo.ts` times the entrances. Elements opt in with attributes, so each view describes its
own structure:

| `data-motion` | Enters with |
|---|---|
| `panel` | travel 16 px from its side + scale 0.985 (440 ms, enter), and **separately** light: opacity and a clip that unfolds it (360 ms, standard) |
| `window` | travel 8 px + scale 0.965 (560 ms), and light: opacity and a clip opening from the middle (360 ms) |
| `item`, `text` | opacity + 8 px rise (220 ms) |
| `icon` | opacity + scale 0.72 + a 14° turn, on the spring (360 ms) |
| `bar` | grows from its base (360 ms) |
| `node` | scales from its centre, on the spring (360 ms) |
| `edge`, `line` | the stroke draws itself along its length (560 / 360 ms) |

- `data-motion-from` sets the side: start/end follow the reading direction, so they mirror in Arabic.
- `data-motion-order` sets the place in the sequence. Groups that share an order share a stagger slot, which
  is why the dashboard's two columns open as a mirrored pair.
- Members follow their group: the first member starts 140 ms after it, then the members stagger by 24 ms.
- A panel's frame light draws along its path (560 ms) and then brightens briefly (900 ms).
- Exits (`conceal`) run in reverse and faster, and hold their last frame until the view unmounts.
- The split into travel and light came from the captures. With a single animation, panels reached full
  opacity in about 68 ms, which read as a pop.

### 4.4 Navigation

- The rail and the dock have a travelling light (`useGlide`). When the selection changes, a short glide of
  accent light runs from the previous item to the new one.
- The new item's mark then arrives on the spring: the dock underline grows from 0.2 width, and the rail tile
  slides 6 px from the reading start. Window tabs fade their mark in.

### 4.5 Controls and icons

`motion.css` gives every control one transition set:

| Interaction | Feedback |
|---|---|
| Press | compresses to 0.96 in 80 ms (large surfaces to 0.985) |
| Release | springs back over 360 ms |
| Hover | the accent light; icons lift (scale 1.08); the gear turns 45°; close crosses turn 90°; send nudges forward (mirrored in Arabic) |
| Keyboard focus | the same light as hover, plus a focus ring that settles in from 7 px. Keyboard users get the same feedback as pointer users. |
| Loading | `aria-busy`: a sweep of light crosses the control |
| Success | `data-feedback="success"`: a brief brightening |
| Error | `data-feedback="error"`: a short shake (reduced motion: an outline instead) |
| Disabled | fades or mutes its colour, and gets no press or hover |

### 4.6 Text, data and voice

- **Text.**
  - A status change cross-fades in with a 3 px rise (`vx-text-in`). In the Intelligence panel this happens in
    step with the Orb's change of state.
  - A live value (the System panel's load, CPU, memory and GPU) lights briefly when it changes, but not when
    it first appears, so the wake's reveal does not flash every number (`LiveValue`, `vx-value-flash`).
  - Streaming answers carry a soft caret of light while `aria-busy`.
  - Loading text breathes: the module states, until the capabilities arrive (`vx-loading`).
- **Data.**
  - Activity bars and meters settle into new values over 360 ms instead of jumping.
  - Graph nodes scale in, and edges draw themselves.
- **Voice.**
  - The Intelligence waveform's amplitude follows the Orb's state: idle 0.85, listening 1, thinking 0.7,
    responding 0.9, error 0.1, eased in with a 0.33 s time constant.
  - The waveform takes its frame rate from the controller's tier, like the Orb. Under reduced motion or the
    static tier it shows one still frame at the state's level and runs no loop.
  - The microphone button has a `data-live="listening"` style: a ring scaled by the input level. It shows
    only while a real microphone is active and indicated. Today it never shows, because no voice input exists
    yet.
  - Speaking sync uses the same `level` path (`speech.output {level}`). It is ready for the voice module and
    is not wired to audio today.

### 4.7 Presence

- `Presence` (`src/motion/Presence.tsx`) keeps a leaving view, window or drawer mounted until its exit
  animation finishes. The leaving subtree is `inert` and `aria-hidden`, so keyboard and screen-reader users
  are never inside something that is disappearing. Focus returns to the opener at once.
- Scrims are drawn on `::before`. Before this, a fading scrim's opacity also faded the window or drawer above
  it.

## 5. Wake sequence

The wake is triggered by Ctrl/⌘+K, a click on the Orb, or a typed command such as "Vector, open Research".
A voice wake is accepted only with a visible microphone (§2.2). The controller's stage clock reads the five
stages. Times were measured in the `wake` capture, in ms after the key:

| Stage | Starts | What happens |
|---|---|---|
| 1 Recognition | 0 | the Orb answers at once: core +6 %, shell +4 %, a rise in bloom and flow |
| 2 Awakening pulse | 136 | the pulse front leaves the core (0.12 s after the wake) and crosses the circuitry in about 0.8 s, while the Orb glides to its dashboard place (760 ms, move easing) |
| 3 Panels emerge | 170 | top bar, rail, panels, command bar and dock: travel, scale, a clip that unfolds them, and their frame light drawing in, in mirrored pairs |
| 4 Staggered reveal | 306 | rows, values, icons, bars and graph nodes follow their panels with a 24 ms stagger |
| 5 Ready | 1190 | everything has settled; the controller hears `ready` and returns to stage 0 |

- The panels begin 160 ms after the wake (`WAKE_REVEAL_DELAY`), so the Orb's answer comes first, yet the
  whole sequence is interactive at once.
- Under reduced motion the stages merge (observed 1 → 4 → rest at 0 and 136 ms). Every element fades in
  within 140 ms after at most 80 ms, and the Orb shows the exact art.
- A wake while the workspaces are open is an `acknowledge`: the Orb pulses and nothing else moves.

## 6. Workspace transitions

- **Open** ("Vector, open Research" in the command bar, the rail, or a tile):
  - `workspace.open` sends the Orb's pulse.
  - The screen layer's scrim fades in (360 ms).
  - The window travels in (560 ms) while its light and clip open from the middle (360 ms).
  - The frame's accent draws along its path (560 ms) and the frame brightens once (900 ms).
  - The contents follow in a stagger: graphs draw their lines, controls arrive.
- **Close** (Esc, the close button, the backdrop, "close"): the reverse, faster. Focus returns to the opener
  immediately, and the folding window is inert.
- **Home** (Esc from the workspaces, "go home", "الرئيسية"):
  - The workspaces fold away in reverse order.
  - The Orb glides back to its home placement.
  - The clock and date return 140 ms later (`HOME_REVEAL_DELAY`), back to the minimal Orb, clock and date
    screen.

No step is a hard cut. The `workspace`, `command`, `drawer`, `home` and `nav` captures check every tracked
element's visibility for abrupt changes.

## 7. Performance

### 7.1 Quality tiers

| Tier | Orb fps | Particles | Detail (streams, glints, trails) | Halo |
|---|---|---|---|---|
| ultra | 60 | 72 | yes | yes |
| balanced | 30 | 40 | yes | yes |
| low | 30 | 12 | no | no |
| static | no loop | — | — | — |

- "Auto" starts at balanced on machines with 4 cores or fewer, or 4 GB of memory or less (the reference
  Chromebook), and at ultra otherwise.
- It steps down after two consecutive 2-s windows with more than 25 % late frames (over 1.5 × the target
  interval). It never goes below low.
- It steps up after 20 s with under 5 % late frames, at most twice.
- The owner can pin a tier in Settings › Core style. Reduced motion and the static tier draw the exact art
  with no loop.

### 7.2 Cleanup

- **Loops.** One rAF loop draws the Orb at its tier's rate. It pauses while the page is hidden and is
  cancelled on unmount. The Intelligence panel's waveform is the only other loop. It runs only while the
  workspaces are shown, the page is visible and the tier animates, and it draws at the tier's rate. Both
  register with `frameStats`, so the QA counts them:
  - at most 1 on the home screen;
  - at most 2 in the workspaces;
  - 0 under reduced motion or the static tier;
  - unit tests: mounting the panel adds 1; hiding the page, or unmounting, returns to the count before it
    mounted; showing the page adds 1 again; a repeated event never counts twice; reduced motion and the
    static tier run no loop but still draw the waveform's frame.
- **Animations.** Every scripted animation is tracked. At the end of every captured sequence the document
  has 0 running animations and the wrapper tracks 0.
- **No new dependency.** JavaScript bundle: 350.2 kB (113.3 kB gzip).

### 7.3 What is not measured

The frame timings in the verification document come from Chromium with SwiftShader (software WebGL) on a
4-core build machine. They are not measurements of the Chromebook. The Day 1 device self-test
(`scripts/device/selftest.cjs`, see its README) still has to be run on the device itself.

## 8. Accessibility

- **Reduced motion** (`prefers-reduced-motion: reduce`) keeps every function:
  - no travel, scale or rotation;
  - fades of at most 140 ms;
  - the static Orb and a still waveform;
  - the glide light hidden;
  - the press scale removed;
  - feedback by colour and outline.
  The `wake --reduced` and `workspace --reduced` captures check that no tracked element moves or scales, and
  that the Orb is the exact art in every frame.
- **Keyboard.** Every control's hover feedback is also its `:focus-visible` feedback. The wake has a keyboard
  path (Ctrl/⌘+K). Esc closes and returns home, and leaving views are inert.
- **Privacy.** See §2.2. The microphone and camera indicators gate every sensor-driven event. The wake never
  activates the camera, and no code requests the microphone or camera.

## 9. QA

### 9.1 Unit tests

These run in Vitest and in CI.

- `src/test/motion.test.tsx`: tokens, controller, Orb parameters and light budget, choreography (with a
  stubbed `Element.animate`), Presence, commands, the privacy scan and the render-loop count.
- `app.test.tsx` and `chat.test.tsx`: the wake and the return home from keyboard, pointer and typed commands.

### 9.2 Sequence capture

```bash
node scripts/visual_qa/motion_capture.cjs <out> --sequence <idle|wake|home|workspace|command|drawer|press|nav|states|timing> [--reduced] [--lang ar] [--fps 30] [--cpu 4]
```

- It runs the production build with mock data.
- Every sequence except `timing` uses Playwright's fake clock and `?motionqa`. `src/motion/qa.ts` pauses
  each animation as it starts and drives it from the page clock. Before each screenshot the harness waits
  until the page stops changing, because React commits on a real-time message channel.
- Runs of a sequence agree to within small, measured residuals. The page clock can start up to 16 ms apart,
  so moving elements sit a fraction of a pixel apart and the 30 fps Orb can show its neighbouring frame. A
  screenshot taken right after an input once showed the next frame's pixels while its probe did not. While
  a window scales, its outermost antialiased column can differ. None of them changed a verdict; the
  verification document gives the figures.
- Per frame it records the screenshot, the Orb's device frame and shader parameters, the controller
  snapshot, the running animations, the render loops, the `getUserMedia` count, and the effective opacity,
  clip and transform of the tracked elements (pseudo-element scrims included).
- `timing` runs in real time and records `requestAnimationFrame` intervals and the Orb's own frames, at rest
  and during a wake.

### 9.3 Report

```bash
python -I scripts/visual_qa/motion_report.py <report-dir> <capture-dir>...
```

The report writes an MP4 and a contact sheet per sequence, plus `motion-report.json` and
`motion-report.md`. It checks:

- the Orb's identity in every frame (§3.5);
- appearances and disappearances lasting at least 100 ms;
- the wake stage order;
- leftovers at the end: animations, wrapper, render loops for the view, `getUserMedia` calls;
- under reduced motion, an exact Orb and no travel or scale;
- at idle, the light-flow speeds against the clip: shell within ±20 % and the same sign, core swirl
  0.5–3.5°/s, both coherent;
- for `timing`, the frame-interval statistics (fps, p50/p95/p99, dropped and long frames).

A screenshot alone cannot prove an animation, so the report always works on whole sequences.

## 10. Deviations and limits

- **No radius growth in the burst.** The reference clip's burst grows the Orb's radius by 8.8 % (spec §6.7).
  The identity rules forbid changing the proportions, so the burst here is light only. Its light runs at
  0.48 R/s at the shell (§3.3). Its texture, measured with the clip's own scripts, peaks at 0.11 R/s, and
  the radius changes by 0.6 %. So gate M-2 fails as defined.
- **The clip's texture motion is replaced by light motion.** In the clip, the circuitry pattern itself
  changes from frame to frame (about 0.031 per-frame change). Here the circuitry is fixed and the light moves
  through it (0.005 at rest), because the identity rules forbid new or moving geometry. The light runs at the
  clip's measured speeds; the idle capture measures shell −4.08°/s against a design of −4.03°/s.
  - Measured the way gate M-1 defines it, the circuitry hardly moves. The clip's optical-flow scripts, run on
    the renderer at the reference scale, give shell speeds of 0.2–0.3 px/s against the clip's −9.5 (S) and
    −19.1 px/s (W), so M-1 fails as defined.
  - Optical flow follows texture, not light. Whether the moving light reads as the clip's motion is the
    owner's call (gate M-3), on the side-by-side video.
- **Assumed breathing period** of 5.6 s (see §3.1).
- **No wake-word engine and no voice input yet.** Voice wake, listening and speaking sync are built and gated
  in the controller, but nothing feeds them: the voice module is later work and is not activated until
  verified.
- **Performance figures are SwiftShader only** (§7.3).
