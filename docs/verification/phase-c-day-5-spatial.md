# Phase C Day 5 — Spatial Intelligence: verification

Design: [ADR-0026](../adr/0026-spatial-intelligence-v0.md), [spatial-intelligence.md](../spatial-intelligence.md).

Everything below was **measured** in this repository's container:
- an x86-64 CPU, no GPU (WebGL is SwiftShader);
- headless Chromium (Playwright);
- **no physical camera**.

Where a camera was needed, Chromium's fake capture device (`--use-file-for-fake-video-capture`) played
**recorded photographs**:
- a COCO validation photo with a rendered English/Arabic sign;
- HaGRID hand photos.

That exercises the real `getUserMedia` → analysis → gateway → Core path. It is **not** evidence of
behaviour with a physical camera, real lighting, motion blur or a live hand, and nothing was measured on
the Chromebook.

The evaluation data were downloaded into the session scratch space and are **not committed**:
- COCO val2017, CC BY 4.0;
- a HaGRID subset, CC BY-SA 4.0.

## 1. Status of each capability

| Capability | Status | Evidence |
|---|---|---|
| Camera lifecycle (consent, start, pause, stop, disconnect, device/resolution) | Implemented and verified (fake device) | e2e checks 1–8, 14–15, 22–23; unit tests |
| Camera indicator bound to track state | Implemented and verified | e2e: pill visible while live, gone after Stop and after close; tracks `ended` |
| Object detection (80 COCO classes) | Implemented and verified | COCO mini-500 below; e2e detections |
| Structured scene observation (observed / inferred / not established) | Implemented and verified | backend tests; e2e explanation and Core answer |
| OCR English | Implemented and verified | rendered lines below; e2e frame |
| OCR Arabic | Implemented, partially verified | rendered lines; the e2e frame reads the Arabic line, with junk fragments at lower confidence |
| Mixed-direction OCR | Implemented, not fully correct | words are right, run order can be reversed |
| Visual memory (explicit "Remember", text only) | Implemented and verified (API tests) | not exercised in the browser e2e |
| Hand tracking | Implemented and verified on stills | HaGRID latency; e2e |
| Gesture recognition (palm, fist, pinch, point, two fingers, swipes) | Implemented, partially verified | held-out HaGRID stills; swipes only unit-tested; no live hand |
| Activation modes, confirmation, debounce, cooldown | Implemented and verified | unit tests; e2e: gestures off do nothing, armed does nothing, active rotates |
| Safe gesture action registry | Implemented and verified | unit tests reject other bindings; e2e audit lists only allow-listed actions |
| Calibration and diagnostics | Prototype | figures shown and advice given; there is no guided calibration procedure |
| Spatial levels `image_2d` | Implemented and verified | every observation |
| `relative_3d`, `metric_3d`, `world_tracked` | Planned (modelled, refused without evidence) | backend tests for refusals |
| Core "observe my environment" flow | Implemented and verified | e2e Core round trip; prompt block captured |
| "Show the object in 3D" | Implemented (honest refusal / explanation) | backend tests |
| Gesture manipulation of a 3D model | Implemented and verified (fake device) | e2e: pinch drag rotated azimuth 43.2° → 48.2° (another run: → 58.9°) |
| WebXR immersive AR | Unsupported in the current environment | `isSessionSupported("immersive-ar")` is false; shown in diagnostics |
| Depth estimation | Planned | not implemented |
| Face detection or recognition | Excluded by rule | no face model is loaded |

## 2. Object detection — COCO val2017, 500-image sample
EfficientDet-Lite0 fp16 in MediaPipe (WASM, CPU, IMAGE mode). 3,504 ground-truth objects; 78 classes
present. Matches are scored at IoU 0.5.

- **mAP50 = 0.443**

| Score threshold | Precision | Recall |
|---|---|---|
| 0.3 | 0.719 | 0.389 |
| 0.4 (default) | 0.819 | 0.325 |
| 0.5 | 0.892 | 0.265 |
| 0.6 | 0.944 | 0.196 |

Selected classes at 0.4:

| Class | Precision | Recall |
|---|---|---|
| person (AP50 0.571) | 0.906 | 0.433 |
| tv | 0.885 | 0.697 |
| laptop | 0.727 | 0.533 |
| zebra | 0.96 | 0.77 |
| cup | 0.74 | 0.24 |
| chair | 0.69 | 0.19 |
| bottle | — | 0.05 |
| book | — | 0.00 |

**Latency:** median 99.7 ms, p95 149.8 ms per image. Model load takes 0.8–0.9 s.

**Reading:** it is reliable for large, common objects and poor for small or cluttered ones. Most real
scenes will have missed objects; the explanation says so.

## 3. Hands and gestures — HaGRID subset
1,000 images: open palm, fist, pinch ("ok"), point ("one"), two fingers ("peace"), and 300 non-target poses
as negatives.

**Hand landmark latency:** median 61.6 ms, p95 97.3 ms per still.

**Tuning.** The classifier's thresholds were tuned on half of the subjects and checked on the other half.
The split is by an md5 hash of the user id. Before the rewrite, a classifier that averaged the finger terms
scored as follows on the whole set:
- pinch recall 0.07;
- fist precision 0.47 (thumbs-up read as a fist);
- 61% of negatives matched some gesture.

| Gesture | Tune recall / precision | **Held-out recall / precision** |
|---|---|---|
| open palm | 0.933 / 0.866 | **0.955 / 0.905** |
| two fingers | 0.913 / 0.989 | **0.897 / 0.978** |
| point | 0.913 / 0.689 | **0.870 / 0.681** |
| fist | 0.796 / 0.915 | **0.630 / 0.906** (14 of 46 misses had no hand detected) |
| pinch | 0.560 / 0.933 | **0.600 / 0.938** |

**False activation, single frames.**
- A non-target pose matches some gesture in **21.7%** of held-out frames (19.6% on the tuning half), down
  from 61%.
- On the whole set, 15 of 300 negatives (5%) read as **open palm**, the activation gesture.
- 40 of 300 (13%) read as **point**, almost all of them HaGRID's "mute" pose, which has the same finger
  shape.

**Why single frames do not become actions.** Several layers stand between a stray frame and an action:
- Gestures are off by default.
- In armed mode nothing runs, and active mode needs an open palm held for 0.8 s.
- A gesture needs 4 of 6 frames at a score of at least 0.7.
- A hold needs 1 s.
- A fired hold is latched until that gesture has been absent for 0.6 s.
- Cooldowns are 1.2 s.

A unit test feeds 400 alternating single-frame gestures and gets no event. Another feeds a fist with brief
dropouts and a hand-id flip, and gets one hold instead of the three the tracker produced before the latch.

These are still images. **The false-activation rate with a live person moving in front of a camera was not
measured.**

**Jitter.** 15 hands, 60 frames each, with synthetic sensor noise (σ ≈ 6 grey levels), in VIDEO mode:
- Raw landmark standard deviation is 0.0007–0.0054 of the frame.
- The One-Euro filter (β = 8) reduces it by a median **2.9×** (range 2.3–3.2×).

**Handedness.** On unmirrored photos, MediaPipe's left/right label disagreed with HaGRID's annotated
leading hand in 913 of 935 single-hand images. That is consistent with its labels assuming a mirrored
selfie input, which `observe.handedness()` corrects.

## 4. OCR — tesseract.js 7, `eng+ara` best_int

**Rendered lines.** 10 English, 10 Arabic and 2 mixed lines in DejaVu Sans, in three styles:
- clean (34 px);
- small (17 px);
- "photo" (blurred, rotated 2.5°, grey paper).

CER is the character error rate after NFKC normalisation.

| Style / language | Before (native size only) | 2× only | **Final (better of 1× and 2×)** |
|---|---|---|---|
| clean / en | 10/10 exact, CER 0 | 10/10 | **10/10, CER 0** |
| small / en | 10/10 | 10/10 | **10/10** |
| photo / en | 9/10, CER 0.005 | 9/10 | **9/10, CER 0.005** |
| clean / ar | 7/10, CER 0.128 | 8/10, CER 0.113 | **9/10, CER 0.013** |
| small / ar | 10/10 | 8/10, CER 0.115 | **10/10, CER 0** |
| photo / ar | 9/10, CER 0.100 | 6/10, CER 0.304 | **8/10, CER 0.104** |
| mixed (all styles) | 1/2 exact; words 1.0 | — | **1/2 exact; words 1.0; CER 0.348 (run order reversed)** |

**Time per line:** median 108–217 ms in the final mode (two passes), against 39–94 ms for one pass.

**Whole camera frames.** On a 640×480 frame with the sign held up:
- At native size alone, a 300 px sign gave nothing readable.
- With the final mode, the 360 px and 420 px signs both read "EMERGENCY EXIT" and «مخرج الطوارئ» (Arabic
  at 92% confidence).
- Low-confidence fragments from the keyboard and texture are also returned and shown with their
  confidence.
- One frame takes 0.85–2.0 s.

## 5. End-to-end run (real gateway, mock model, fake camera)
Command: `scripts/e2e/perception_e2e.cjs` at 1600×900 with video. Final build: **38 of 38 checks pass**
(exit 0). The checks, in order:

1. Home screen loads no perception code; no camera request on load; no indicator.
2. The consent card is shown before any capture; opening the workspace does not start the camera.
3. One `getUserMedia` call, `{video: …, audio: false}`; shell pill visible while live.
4. Observation accepted by the gateway (`perception.scene.v1`, `local_browser`):
   - detections: laptop 84%, mouse 80%, keyboard 74%;
   - the explanation lists what is not established.
5. OCR read "EMERGENCY EXIT" (75%) and «مخرج الطوارئ» (93%), plus four junk fragments at 46–50%.
6. Closing the workspace removes the indicator and ends every track.
7. "observe my environment" in the conversation:
   - Core sends `perception.request`; the camera stays off until the user presses Start.
   - Core then answers from the observation, labelled "vector.core rules (not a model)".
   - The next model prompt contains the `<visual_observation>` block, and no image data reaches the model.
8. Stop ends every track (3 tracks across 3 starts); the indicator goes.
9. No request body above 2,107 bytes; no image data in any request or WebSocket frame.
10. The Guardian audit has consent, start, stop, observation, OCR, gesture mode and gesture action, and no
    image data.
11. No request leaves the gateway's origin; no page errors or CSP violations.
12. Gestures:
    - off by default, and with gestures off, hands in view do not move the model;
    - enabling gestures arms them, and a held palm activates them;
    - a pinch drag rotated the gear model;
    - the audit for the run contains one action, `model.play_pause`, from the fist hold;
    - Stop ends the tracks and turns gestures off.

**Timings** (these include the test's 200 ms polling):

| Step | Time |
|---|---|
| Camera start (click → track live) | 454 ms |
| Detectors ready | 1.2 s |
| Core round trip (Start → answer) | 2.7 s |
| Stop → UI off | 0.8 s (tracks stop synchronously) |
| Gesture activation | 2.0–9.6 s (depends on where the looping footage is) |
| Rotation after activation | 1.3–1.5 s |

**Diagnostics during the gesture run:**
- analysis 5.3 fps, while Chromium was also recording video;
- hand model 71 ms, object model 89 ms;
- detectors loaded in 1.3 s;
- WebXR immersive AR: not supported.

**About the pinch footage.** The pinch photo was chosen because it classifies as a pinch in the footage
crop. Only 33 of 60 "ok" photos do so in all three crops tried, consistent with the measured pinch recall.
It verifies the wiring, not the accuracy.

The screenshots and videos were delivered to the owner and are not committed.

## 6. Privacy verification

| Requirement | How it was checked |
|---|---|
| Off by default; no silent activation | e2e: no `getUserMedia` on load, opening the workspace or a Core request |
| Visible while active, never "off" while live | indicator bound to track `readyState`; e2e checks after Stop and close |
| No audio captured | e2e: `audio: false` |
| Frames never leave the page | e2e: no request or WS frame contains image data; largest body 2.1 KB |
| No third-party traffic | e2e: no request outside the origin. **Found and fixed:** MediaPipe's bundled usage logger POSTs to `odml.pa.googleapis.com` every 60 s. The CSP already blocked it, and it is now removed from the bundle at build time (`noMediapipeTelemetry`). A test fails if the library's code changes so that the removal no longer applies. |
| No persistence without consent | observations in memory with a 600 s TTL; Remember stores text only (API tests) |
| Gestures cannot authorise | the registry rejects non-allow-listed actions (unit test); no gesture path to tools or Guardian |
| No identity | no face model; "person" is a COCO class only; the explanation says identity is not established |
| Audit | e2e: every camera lifecycle event is in Guardian's chained audit log, without image data |

## 7. Defects found and fixed on Day 5
- **`gestures.ts`:** a landmark accessor called itself, causing infinite recursion. A unit test found it.
- **One-Euro smoothing lagged hand motion** (β 0.02). Raised to β 8; smoothing still cuts jitter 2.9×.
- **Classifier:** pinch recall 0.07 and 61% false matches. Rewritten so that every condition must hold,
  then tuned and checked on held-out subjects.
- **Fist hold:** could re-fire when the fist dropped out of confirmation for a frame or the hand id
  flipped. Fixed with a release latch.
- **OCR:**
  - Tesseract's bidi control marks leaked into the text; they are now stripped.
  - Small camera frames read nothing; 2× upscaling fixed that but hurt blurred Arabic lines. The final
    mode reads both scales and keeps the more confident pass.
- **Workspace layout:**
  - The grid collapsed the camera stage, leaving the consent button unclickable. Fixed with a
    specificity fix in `perception.css`.
  - The conversation drawer covered the Core's camera request. The drawer now closes while the request is
    shown and reopens afterwards.
- **Third-party telemetry** in MediaPipe: removed (above).
- **Memory secret filter:** an existing bug, surfaced when CI on Python 3.13 failed in
  `test_programming.py`. The filter could reject a note that contains a record UUID as a "payment card
  number": the UUID's dash-separated digits pass the Luhn check about one time in ten. UUIDs are now
  removed before the card check, and a regression test uses the failing id; real card numbers are still
  rejected.

## 8. Limitations
- **Evidence:**
  - There is no physical camera here. Lighting, motion blur, auto-exposure, camera latency and a live hand
    are untested.
  - Nothing was measured on the Celeron Chromebook.
- **Objects:** COCO's 80 classes, with recall 0.33 at the default threshold. Small objects, books, bottles
  and most tools are missed.
- **Positions:** the image plane only. There is no depth, no metric size and no world anchoring.
  Positions are reported as the mirrored preview shows them.
- **Gestures:**
  - Pinch recall is 0.60 and fist recall 0.63 on stills.
  - Point and "mute" are indistinguishable.
  - Swipes are only unit-tested.
  - Two hands are tracked independently; there are no two-hand gestures.
- **OCR:**
  - Mixed-direction run order can be reversed.
  - Junk fragments appear at about 50% confidence on textured scenes.
  - A frame takes 1–2 s on this CPU.
- **Calibration** is advisory (diagnostics and advice). There is no per-user threshold calibration.
- **Not built:** WebXR AR (unsupported here), depth estimation, and a cloud vision model.

## 9. Gates and CI
- **Local (development container):**
  - backend: full pytest 1,197 passed, 5 skipped; ruff, format, mypy (314 files) and import contracts
    (26 kept) all clean;
  - frontend: vitest 188 passed in 10 files; `tsc` clean; production build OK.
- **CI run 49170058890 on `20ebbbf`:** all five jobs pass (Security; Backend on Python 3.12 and 3.13;
  scientific extras; Frontend). Backend: 1,090 passed, 113 skipped; coverage 85%.
- The previous run, on `179e435`, failed once on Python 3.13 because of the memory UUID bug in §7. It is
  fixed in `20ebbbf`.
