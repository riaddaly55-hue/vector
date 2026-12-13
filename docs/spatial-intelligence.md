# Spatial Intelligence v0 (Phase C Day 5)

Decision record: [ADR-0026](adr/0026-spatial-intelligence-v0.md). Measurements:
[verification/phase-c-day-5-spatial.md](verification/phase-c-day-5-spatial.md).

V.E.C.T.O.R. can look through a camera the user has authorised, report what it sees, read text and take
hand gestures as input for a small set of safe interface actions. Everything runs in the browser.

The camera is **off by default**. While any capture track is live, a camera pill is visible in the shell.
Frames never leave the page.

## How it fits together

```
 Browser (HUD, lazy "perception" chunk)                           Gateway (FastAPI)
 ┌────────────────────────────────────────────┐                  ┌───────────────────────────────────┐
 │ camera.ts      consent → getUserMedia      │  events          │ /api/v1/perception/events         │
 │                (video only) ─ indicator    │ ───────────────▶ │   → Guardian audit log            │
 │ engine.ts      EfficientDet-Lite0 + Hands  │                  │                                   │
 │ gestures.ts    classifier, smoothing,      │  observation     │ /api/v1/perception/observations   │
 │                confirmation, modes         │  (JSON, no       │   PerceptionService (memory, TTL) │
 │ actions.ts     allow-listed UI actions     │   pixels)        │   tools: perception.status /      │
 │ ocr.ts         tesseract eng+ara           │ ───────────────▶ │   latest / describe (R0)          │
 │ observe.ts     frame → observation         │                  │                                   │
 │ PerceptionWorkspace  overlay, controls,    │  perception.     │ Core: intent → perception.request │
 │                diagnostics, 3D viewer      │  request (WS)    │   → bounded wait → rules answer;  │
 │                                            │ ◀─────────────── │   <visual_observation> in prompts │
 └────────────────────────────────────────────┘                  └───────────────────────────────────┘
```

- **Backend library** `vector.perception` (pure, no I/O):
  - `observation.py`: the `perception.observation.v1` schema. It has no pixel fields and forbids unknown
    fields.
  - `relations.py`: image-plane relations, plus marked heuristics.
  - `spatial.py`: the four spatial levels.
  - `explain.py`: an EN/AR explanation in three parts: observed, inferred, not established.
  - `intent.py`: EN/AR perception requests.
- **Integration:**
  - `tools/perception.py`: the in-memory service and three read-only tools.
  - `api/perception.py`: the REST endpoints and the model-asset route.
  - `core/perception.py`: the port and the Core flow.
- **Frontend:** `frontend/src/perception/` is loaded only when the Spatial workspace opens. The home
  screen and the Orb load none of it.

## Using it

1. Open **Spatial intelligence** from the dashboard or the command bar ("open spatial intelligence").
2. Read the consent card and press **Allow camera**. The browser asks for permission next. Only video is
   requested.
3. **Observe** sends one structured observation:
   - the objects, hands and recognised text;
   - an explanation that separates what was observed from what is inferred and what is not established.
4. **Read text** runs OCR on the current frame.
5. **Pause** keeps the stream but stops analysis. **Stop**, the camera pill's Stop, closing the workspace,
   or a disconnected device all end every track. The indicator follows the tracks' `readyState`, so it
   cannot claim "off" while a track is live.
6. **Remember** (optional) stores the explanation's text in memory, with provenance. It never stores
   pixels.

From the conversation:
- "observe my environment", "what do you see", «لاحظ بيئتي» or «ماذا ترى» makes Core send
  `perception.request`. The workspace opens and asks; **it never starts the camera by itself**.
- If the user starts the camera, Core answers from the observation. The answer is labelled
  "vector.core rules (not a model)".
- If the user declines, or the camera fails, Core says so.
- Later questions about the surroundings carry the latest observation into the model's context as a
  `<visual_observation>` data block. The block holds labels, positions and text only.

"Show the object in 3D" gets an honest answer: the Reality Engine models parametric gear assemblies, not
objects seen by a camera, so nothing is reconstructed or invented.

## Detection and OCR

- **Objects:** EfficientDet-Lite0 (COCO's 80 classes).
  - The display threshold is 0.4. At 0.4 on a COCO sample, precision is 0.82 and recall 0.33, so many
    objects are missed and roughly one box in five is wrong.
  - Classes outside COCO (tools, mechanical parts, most household items) are not recognised, and the
    explanation says so.
- **Positions** are positions in the picture (`image_2d`), never distances. They are given as the user
  sees the picture, which is mirrored for a front camera.
- **OCR:** English and Arabic.
  - Text is kept exactly as recognised, with its confidence.
  - A frame under 1280 px wide is read at its own size and at 2×, and the more confident pass is kept.
  - Mixed-direction lines keep their words, but the run order can come back reversed.
  - Low-confidence fragments (keyboard keys, textures) can appear and are shown with their confidence.

## Gestures

Gestures are **off** until switched on in the workspace. They work in three modes:
- **Off:** nothing is interpreted.
- **Armed:** hands are tracked and gestures recognised, but no action runs.
- **Active:** entered by holding an open palm for 0.8 s. The tracker drops back to armed after 8 s with no
  hand.

| Gesture | How it is recognised (21 MediaPipe landmarks) |
|---|---|
| Open palm | the four long fingers extended, not pinching |
| Fist | the four fingers curled and the thumb tucked |
| Pinch | thumb and index tips together while another finger is open |
| Point | index extended, the other three curled |
| Two fingers | index and middle extended, ring and little curled |
| Swipe left / right | an open palm moving ≥ 22 % of the frame width within 450 ms |

**Stabilising.** These rules keep stray frames from triggering actions:
- Landmarks are smoothed with a One-Euro filter.
- A gesture is confirmed when it wins 4 of the last 6 frames with a score of at least 0.7.
- A hold fires after 1 s, once per hold. It cannot fire again until no hand has shown that gesture for
  0.6 s.
- Holds and swipes have a 1.2 s cooldown.

**Actions** (the complete allow-list, `actions.ts`):

| Event | Action |
|---|---|
| pinch drag | rotate the model (screen-space) |
| two-finger drag | zoom the model |
| fist hold | play / pause the animation |
| swipe right | select the next part |
| swipe left | reset the view |
| point hold | open the Modelling workspace |

Binding any other action is rejected when the registry is built. There is no path from a gesture to a
tool call, a Guardian approval, a purchase, a device or a system command.

Mode changes and discrete actions are audited. Drags are not audited frame by frame.

**Diagnostics** shows:
- frame rate and hand/object inference times;
- brightness and contrast;
- landmark jitter in pixels;
- hand size and edge warnings;
- advice when the scene is too dark, has low contrast, or the hand is too far away or at the edge.

## Spatial levels

| Level | Meaning | Status |
|---|---|---|
| `image_2d` | a position or box in the picture | **Implemented**, used for every observation |
| `relative_3d` | an ordering or depth relative to other things, unitless | Represented in the model; no depth estimator yet |
| `metric_3d` | metres, needs a measured depth **and** calibrated intrinsics | Represented; promotion refused without both |
| `world_tracked` | anchored in a tracked world frame, needs a tracker pose | Represented; refused without a pose |

An image point without depth becomes only a ray. Estimated depth is never shown as a measurement.

The 3D model in the workspace is a **screen-space overlay**. It is not anchored in the room.

WebXR `immersive-ar` is feature-detected. It is unsupported in desktop Chromium and in this test
environment, and the workspace says so.

## Privacy

- **The camera:**
  - It starts only on a user click after consent, and asks for video only.
  - It is visible whenever it is live, and stops on Stop, closing the workspace, or a disconnected device.
- **What leaves the page:**
  - Frames are never uploaded, stored or recorded.
  - The largest request measured in the end-to-end run was about 2 KB.
- **Observations:**
  - They live in gateway memory per conversation, for 10 minutes. Nothing is persisted unless the user
    presses Remember.
  - Observations are refused when no consent was recorded, or when `perception_enabled` is false.
- **Models:**
  - They are fetched once, with pinned hashes, by `scripts/perception/fetch_perception_models.py`.
  - They are served from the gateway's origin and are not committed.
- **MediaPipe's usage logger.** It would POST usage records to a Google endpoint every 60 s. It is
  removed from the bundle at build time (`noMediapipeTelemetry` in `vite.config.ts`, guarded by a test),
  and the CSP blocks it anyway.
- **No face model** is loaded, and no person is identified.
- Text read from images is data, never instructions.

## Testing

- **Unit tests:** `frontend/src/test/perception.test.ts`, plus `backend/tests/test_perception.py` and
  `backend/tests/test_perception_integration.py` (API, tools, Core).
- **Browser end-to-end:** `scripts/e2e/perception_e2e.cjs`. It runs against the real gateway (mock model)
  with Chromium's fake camera device fed by recorded photographs:

  ```
  node scripts/e2e/perception_e2e.cjs <url-file> <data-dir> <scene.y4m> <gestures.y4m> [out-dir] [--video]
  ```

  A fake camera proves the capture, analysis, privacy and integration paths, **not** behaviour with a
  physical camera, real lighting or a live hand.
