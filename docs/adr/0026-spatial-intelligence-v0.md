# ADR-0026: Spatial Intelligence v0 (vision, gestures, spatial representation)

**Status:** Accepted (2026-12-13). Phase C Day 5. Details:
[docs/spatial-intelligence.md](../spatial-intelligence.md).

## Context
The owner's Day 5 directive asks V.E.C.T.O.R. to perceive the physical environment through an authorised
camera. It covers four areas:
- **Vision:** camera, objects, scene, OCR and visual memory.
- **Gestures:** hand tracking, recognition, safe actions and calibration.
- **Spatial:** a spatial representation and a path to AR.

All of it must sit inside the existing Core, Guardian, tools, memory and Reality Engine. It must not become a
second assistant, and the camera is off by default.

**Audit of the repository (2026-12-13):**
- **No perception code exists.**
  - `core/understanding.py` has a `vision` task category used only for routing, and providers declare a
    `VISION` capability; no image ever reaches a model.
  - The gateway's security headers send `Permissions-Policy: camera=()`, so the HUD cannot use a camera
    today.
- **Consent pattern to reuse (Day 3 voice).**
  - The microphone opens only on the user's click (`frontend/src/voice/capture.ts`).
  - The HUD lights an indicator while the tracks are live.
  - The gateway accepts audio only after a consent message, and Guardian's audit log records consent and
    session events.
- **Core extension pattern to reuse (Day 4).**
  - Core reaches outside itself through injected ports (`core/modeling.py`), wired by the API layer to
    `ToolService.submit`, so Guardian decides.
  - Clarification uses system-message metadata, and system messages are labelled "not a model answer".
- **Other building blocks:**
  - **Memory:** `MemoryService.remember` stores a user-confirmed record with provenance.
  - **Reality Engine:** the scene document is Z up, SI, renderer-independent, with a three.js viewer in a
    lazy chunk.
- **Test infrastructure.** Playwright and Chromium are present. Chromium can feed `getUserMedia` from a
  file (`--use-file-for-fake-video-capture`), so the real capture path runs on recorded frames.
  - The container has **no physical camera** and no GPU; WebGL is software (SwiftShader).
  - Measured in headless Chromium: `navigator.xr` exists, but `immersive-ar` is **not supported**.
- **Target device:** a Celeron Chromebook.

## Decision
### Where perception runs: in the browser, frames never leave it
- Camera frames are decoded and analysed in the HUD process, using WebAssembly inference on the CPU.
- **Only structured observations** cross to the gateway, and only when the user (or a Core request the user
  made) asks for an observation:
  - labels, boxes, scores;
  - hand and gesture summaries;
  - OCR text.
- Frames, crops and recordings are never sent or stored.
- Processing is labelled `local_browser` in every observation. A `cloud` or `hybrid` executor would need its
  own adapter and explicit authorisation; none exists.

### Libraries and models (all local, free and commercially usable)

| Need | Choice | Licence | Size |
|---|---|---|---|
| Inference runtime (objects, hands) | `@mediapipe/tasks-vision` 1.4.0 (WASM, CPU or WebGL delegate) | Apache-2.0 | 14.8 MB wasm |
| Objects | EfficientDet-Lite0 float16 (COCO, 80 classes) | Apache-2.0 (TF model garden / MediaPipe) | 7.3 MB |
| Hands | MediaPipe Hand Landmarker float16 (21 landmarks, 2 hands, handedness, world landmarks) | Apache-2.0 (model card) | 7.8 MB |
| Gestures | **Own rule classifier** on the landmarks with temporal confirmation | ours | — |
| OCR | `tesseract.js` 7 + `tesseract.js-core` 7 (WASM) with tessdata 4.0.0 `best_int` for `eng` and `ara` | Apache-2.0; data Apache-2.0 (npm wrapper MIT) | 2.9 MB core + data |

- **How the models are fetched.** MediaPipe models are not on npm. `scripts/perception/fetch_perception_models.py`
  downloads them from `storage.googleapis.com/mediapipe-models` with pinned SHA-256 hashes into the data
  directory. The gateway serves only those allow-listed files, and nothing large is committed.
- **Other runtimes.** WASM runtimes and OCR data come from the lockfile-pinned npm packages and are emitted
  into the lazy perception chunk.
- **Why our own gesture classifier.** MediaPipe's Gesture Recognizer has seven fixed gestures and no pinch.
  Our classifier on the 21 landmarks is configurable, explainable (each gesture reports the finger states
  that produced it) and testable.

### Rejected or deferred

| Option | Why not |
|---|---|
| Ultralytics YOLOv8/11 | AGPL-3.0: incompatible with a closed personal product without a commercial licence |
| TensorFlow.js + coco-ssd | Larger runtime, lower accuracy than EfficientDet-Lite0, two runtimes for one job |
| ONNX Runtime Web | 150 MB package; justified later for depth or open-vocabulary models, not now |
| OpenCV.js | 8 MB+ for operations we do not need yet (no calibration pattern detection this phase) |
| MediaPipe Gesture Recognizer | Fixed gesture set, no pinch, opaque |
| Depth Anything V2 Small (Apache-2.0) | About 100 MB with a second runtime; monocular depth is relative, not metric. **Planned** behind a depth port. |
| WebXR `immersive-ar` | Not supported by desktop Chromium; needs ARCore on Android. Feature-detected and reported as unsupported. |
| Face detection or recognition | Out of scope by the owner's rule; no face model is loaded |

### Backend: `vector.perception` (pure library) and integration
- **Library.** `vector.perception` is pure Python, placed in the layer between tools and geometry, with the
  same forbidden imports as `vector.reality`. Its modules:
  - `observation.py` — `perception.observation.v1`. A bounded, validated schema with no pixel fields
    (`extra=forbid`): frame size, objects, hands, OCR text blocks, models with versions and hashes,
    timings, and `processing: local_browser`.
  - `relations.py` — relations computed from boxes in the image plane: left/right, above/below, overlap,
    containment, near, and an "on top of" heuristic. Each is marked `image_plane`, or `heuristic` with its
    assumption.
  - `spatial.py` — the four spatial levels required by the owner:
    1. `image_2d`;
    2. `relative_3d`;
    3. `metric_3d`;
    4. `world_tracked`.

    Each estimate carries its space, uncertainty and provenance. Promotions that lack evidence are refused:
    - an image point becomes only a **ray** without depth;
    - an unmeasured depth gives `relative_3d`;
    - `metric_3d` needs a measured depth **and** calibrated intrinsics;
    - `world_tracked` needs a tracker pose.

    Anchors record the space they live in.
  - `explain.py` — an EN/AR explanation that separates **observed**, **inferred (heuristic)** and **not
    established**.
  - `intent.py` — EN/AR perception requests ("observe my environment", "what do you see", "read this",
    «لاحظ بيئتي», «ماذا ترى», «اقرأ هذا»).
- **Service and tools.** `tools/perception.py` (`PerceptionService`) has three read-only tools under a new
  R0 capability, `perception.observe`:
  - `perception.status`;
  - `perception.latest`;
  - `perception.describe` (the EN/AR explanation).

  Submitting, forgetting and remembering are REST endpoints the HUD calls on the user's action
  (`POST/DELETE /api/v1/perception/observations`, `POST /api/v1/perception/remember`). Remembering goes
  through `MemoryService` and stores text only, never pixels. No agent or model can submit an observation.
  Observations live in memory, per conversation and for the owner's session, with a TTL (600 s by default).
  Nothing is persisted unless the user presses "Remember".
- **Camera events.** Consent, start, stop, pause, error, disconnect and gesture-mode changes are reported to
  `/api/v1/perception/events` and written to Guardian's audit log. The gateway refuses observations when no
  consent was recorded for the session, or when `perception_enabled` is false.
- **Core.** A `PerceptionPort` is injected like `ModelingPort`.
  - Core detects a perception request and emits `perception.request` on the chat socket.
  - It waits, bounded, for the browser's observation, or for a decline (no consent, camera error, user
    cancel), then answers.
  - The answer is templated from the observation ("vector.core rules (not a model)"). A later question about
    the environment carries the latest observation into the model context as a `<visual_observation>` data
    block, never as instructions.
  - "Show it in 3D" requests are answered with what is actually known. The Reality Engine v0 models gear
    assemblies, not objects seen by a camera, and nothing is invented.

### Frontend: `frontend/src/perception/` (lazy chunk)
- **`camera.ts`:**
  - a state machine: off → requesting → live ⇄ paused → off, with error and disconnected states;
  - device selection, resolution and frame-rate constraints;
  - `track.onended` detects disconnection.
  - **The indicator reads the tracks' `readyState`, not UI state.**
- **Detection and tracking:**
  - **`engine.ts`:** loads MediaPipe on first use; runs detection on a budget and hands every frame; records
    timings.
  - **`gestures.ts`:** classifier, One-Euro smoothing, k-of-n confirmation, hold time, cooldown, and an
    arming mode (open palm held) before any action.
- **Actions:**
  - **`actions.ts`:** an allow-list registry of UI actions:
    - open the modelling workspace;
    - rotate, zoom, play/pause, reset;
    - select the next part.

    Bindings to anything else are rejected, and there is no path from a gesture to a tool, an approval or a
    system command.
  - **`ocr.ts`:** tesseract in a worker, `eng+ara`, keeping the original text and its confidence.
- **The workspace:**
  - camera view with box and landmark overlays;
  - controls: start, pause, resume, stop, camera and resolution;
  - observation panel, OCR, and diagnostics and calibration;
  - a **screen-space** overlay of a Reality scene that gestures manipulate. It is labelled screen-space, not
    world-anchored.
- **Global indicator.** A camera pill in the shell stays visible whenever a track is live, with Stop. The Orb
  and the idle home screen are untouched.
- **Header.** `Permissions-Policy` becomes `camera=(self)`.

## Consequences
- **Gains:** one perception path, local and private by construction, feeding the existing Core. Licences are
  permissive, and around 30 MB of assets load only when the camera is first used.
- **Costs and limits:**
  - **Accuracy:** COCO's 80 classes do not include mechanical components, tools beyond a few (scissors,
    knife), or most furniture beyond chairs, couches, beds and tables. Accuracy is reported per class from a
    real labelled sample, and "universal recognition" is not claimed.
  - **Spatial:** no metric depth, no world tracking and no plane detection in this environment. The spatial
    model represents them and refuses to fake them.
  - **Hardware:** performance is measured on the container CPU; the Celeron is not measured.
- **Third-party telemetry:** `@mediapipe/tasks-vision` 1.4.0 contains a usage logger that would POST to
  `odml.pa.googleapis.com` every 60 s. The CSP blocks it. The build also removes it (`noMediapipeTelemetry`
  in `frontend/vite.config.ts`), and fails if the library's code no longer matches, so an upgrade has to
  re-check it.
- **OCR on camera frames:** frames under 1280 px wide are read at their own size and at 2×, keeping the
  more confident pass. This costs about twice the time and was the only setting that read both the English
  and the Arabic line of a sign in a 640×480 frame without hurting blurred Arabic lines.
- **Measured results** are in [verification/phase-c-day-5-spatial.md](../verification/phase-c-day-5-spatial.md).
