# SUPERVISOR DIRECTIVE #5 — studio quality, strict (runs alongside Directive #4)

The owner judged the current results "very primitive". The target is to match and exceed his
reference videos with ORIGINAL, GENERIC designs: no copies of the videos, and no suit or helmet
parts. WebXR and headsets are parked by owner decision. Agents: one on D4, one on D5, one on
the Earth twin. Plan and status live here; evidence goes to `docs/verification/d5/`.

## References (binding text, R1–R5)

R1–R5 are the supervisor's written references. Session notes from frames of the uploaded clips
are only an aid; the written text decides.

| Ref | What it shows | Notes from the clips |
|---|---|---|
| R1 | Fusion 360 animatronic shell: curved filleted panels, even gaps, internal servos on brackets with linkages, a choreographed open/close sequence, motion-study playback | Grey metallic panels split by dark gap lines; blue servos visible inside once panels lift; the panels open outward in stages |
| R2 | Quadruped CAD with every subpart → physics engine → control panel over a socket | Legs with servo bodies at the joints, a green controller board in the body case, then the same robot standing in a simulator with a side panel of buttons |
| R3 | Blender hard-surface robot, dense detail, photoreal renders | Ribbed springs, piston rods, vents, layered plates; glossy saturated paint with gold trim and emissive strips; low-angle close-ups with depth of field |
| R4 | Industrial 6-axis arm: housings, flanged motors, cables, suction bellows gripper, a dimension dialog (e.g. 40 mm), an FEA map with mesh, a photoreal render | Silver and black housings with yellow warning labels; a bellows suction cup; a red-to-blue stress map on an arm link |
| R5 | Holographic gesture UI over a live camera | A glowing wireframe arm follows the hand in mid-air; a ring/target opens and rotates |

## Items, minimums, status

An item passes only with an independent-reviewer score of 4 or more (out of 5) against its
reference AND every numeric minimum met. Final acceptance is the owner's, in try mode.

| Item | Minimums (abridged; full text in the directive) | Owner | Status |
|---|---|---|---|
| D Rendering | real-time PBR, ≥10 material presets, HDRI, soft shadows, SSAO, bloom, tone mapping, DoF; ≥30 fps at 1080p for 500k triangles; Cycles 1080p still ≤10 min; 10 s turntable MP4 | D5 | built, first review 4/5 but not passed, because 30 pictures a second are not shown: 29 PBR materials with an own HDR light studio/soft shadows/SSAO/bloom/ACES/DoF in `render3d`; Cycles 1920×1080 still through the sandboxed worker (`forge.render`, R1); 10 s turntable MP4 (240 frames, 960×540, 8 spp + denoise, 2014 s on a shared 4-core CPU) in `d5/after/`. **Not shown yet:** 30 pictures a second at 500k triangles, no graphics card here ([evidence](verification/d5/arm/README.md)) |
| C Components library | ≥60 parametric parts with datasheet dimensions; drag in, mate, BOM/mass update | D5 | built (74 parts, 12 families). Studio side done 2026-12-22: library panel (search, family), drag a part onto a face or select a face and Add; mates flush at the clicked spot with +Z on the face normal; BOM rows and total mass update (9.05 → 9.10 kg with an MG996R, 55 g datasheet mass); a mated part follows its joint and survives rebuilds. Evidence `docs/verification/d5/studio-ace/`. Independent review: **4/5, passed** |
| B1 6-axis desktop arm | 6 revolute joints, ≥40 parts, 6 library motors, ≥24 fasteners, filleted exterior, routed cables, gripper, base; zero interference over a sweep; STEP, BOM, mass | D5 | built, first review 3/5 (screws inside motors, joints without axles), fixed with tests, second look open (`forge.design` arm6; checks in `designs/check.py`; mass is an upper bound: housings are solid); 129 solids, 0 collisions in 188 poses ([evidence](verification/d5/arm/README.md)) |
| A Studio workspace | feature tree and timeline, parameters, click dimension → rebuild <5 s, selection, measure, section, exploded view, assembly tree with show/hide/transparency, undo/redo 20, named versions, chat and direct edits on one model | D5 | built. 2026-12-22: face/edge selection (each CAD face and edge, measured on its draft mesh, ±0.12 mm: area, normal, centre; edge length, closed loop, circle Ø), assembly-tree part counts fixed, duplicate build per edit removed. Rebuild measured in the HUD, edits one after the other without pauses: 3.1 to 3.2 s (<5 s met on this 4-core container with two spare workers; the first build after a start is 8.6 s). Screenshots in `docs/verification/d5/studio-ace/`. Review of 2026-12-22: 3/5, findings fixed, re-review pending |
| F FEA on detailed parts | B1 link with fillets and holes; 3-mesh convergence <5 %; colour map on the rendered part, mesh toggle, safety factor, max-stress marker | D5 (uses `forge.fea`) | built, independent review **4/5, passed**: template `arm6_upper_arm`, 23589/35169/56735 nodes, peak von Mises change 1.34 %, displacement 0.06 %; under the largest load of any pose (30.5 N·m) the link is 215 times safe |
| E Motion and digital twin | keyframed and servo-driven motion studies, animated explode, MP4/GIF export; one click to MuJoCo; control panel with sliders, buttons and live plots; documented WebSocket API with measured latency | physics, twin API: D4 agent (capability 6); studio side: D5 | capability 6 merged (`forge.multibody`, `/api/v1/twin/ws`). Studio side 2026-12-22: keyframed studies (add key, explode study, joint sweep) with play and scrub, joint limits enforced every frame; MP4 (H.264) and GIF export; one click opens a MuJoCo twin built from the design's own links (9.047 kg, 7 links, CAD inertias), driven by the study. With the drawn motors and no gearbox, joints J1, J2 and J5 saturate; with an assumed 50:1 gearbox none does. Independent review: **4/5, passed** |
| B2 Transforming panel enclosure | ≥20 curved panels, 1–2 mm uniform gaps and panel lines, ≥8 servos on brackets with linkages, open/close sequence, collision-free at every frame | D5 | built, third review **4/5, passed**: 24 curved panels, gaps 1.47–1.50 mm, 12 servos with cranks and rods, 0 collisions in 101 poses of the motion, 12 pins in place in 301 frames ([evidence](verification/d5/enclosure/README.md)) |
| B3 Hard-surface showcase machine | pistons, springs, vents, bolts, layered plates; ≥500k triangles at full LOD | D5 | built, second review 4/5, passed: four-legged machine (`forge.design` walker), 451 parts, 668,702 triangles in the fast build and 1,691,076 at full detail, 0 collisions in 101 poses of its motion ([evidence](verification/d5/walker/README.md)) |
| G Holographic gestures | ≥6 gestures, ≥25 fps tracking, <100 ms gesture-to-render, false-trigger rate measured, hologram composited over the camera, camera only on owner start with an indicator, Guardian | D5 (extends `perception`) | built, audit and review open: button "Hologram" in the studio, 8 gestures recognised from camera pictures of real hands, false triggers measured ([evidence](verification/d5/gestures/README.md)). **Not shown yet:** 25 pictures a second and 100 ms, because no computer with a graphics card was available; the view shows both numbers while it runs |
| H Beyond the videos | one chat request: B1 design, library parts, render, FEA, motion, physics with control panel, report; timed and recorded | D5 + D4 | built: `machine.studio`, one request in English or Arabic, 10 of 10 checks, filmed ([evidence](verification/d5/one-request/README.md)); audit passed; second review 4/5, passed |

## Architecture decisions

- **CAD engine:** CadQuery/OpenCascade in the sandboxed forge worker (as in D4). Detailed
  generators (arm, enclosure, machine) are parametric feature lists. The worker exports
  tessellated glTF/STL meshes with per-part materials, STEP, a BOM and mass properties. The
  studio rebuilds by sending the changed parameter, never code.
- **Real-time renderer:** three.js 0.170 (already a dependency) with physically based
  materials:
  - a PMREM environment from a generated studio HDRI (RoomEnvironment, plus an equirect HDR
    produced by our own Blender worker; no paid or blocked assets);
  - PCF soft shadows, an EffectComposer with SSAO, UnrealBloom for emissives, ACES tone
    mapping and Bokeh depth of field;
  - LOD and progressive loading for large meshes; fps measured in headless Chromium and
    labelled as such.
- **Offline renderer:** Blender 5.3 `bpy` from PyPI. It runs in its own Python 3.13
  environment as a sandboxed subprocess of the forge worker, with a timeout, CPU limits and
  no network. The scene is built only from our exported meshes and a fixed material catalogue.
  Turntable frames go to MP4 through ffmpeg.
- **Physics:** MuJoCo (already a dependency). The assembly is exported to MJCF with joints,
  limits and actuators. The twin server steps the model in a worker process. The WebSocket
  API under `/api/v1/twin/ws` is documented in `docs/twin-api.md` and Guardian-gated:
  commands are R1 compute, no device I/O.
- **Gestures:** MediaPipe Tasks Vision (already used by `perception`), in the browser only;
  frames never leave the device. The camera starts only on an explicit click, with a visible
  indicator. Guardian capability `perception.camera` covers it.

## Agent ownership (avoids merge conflicts)

| Agent | Files it owns | Shared files (merged by the main session) |
|---|---|---|
| D4 (capability 6 multibody, then 10 control) | `forge/multibody*`, `forge/twin*`, `api/twin.py`, `frontend/src/forge/Multibody*`, `frontend/src/twin/*` | tools/forge.py registration, capabilities.yaml, domains.ts, i18n |
| D5 (main session) | `frontend/src/studio/*`, `frontend/src/render3d/*`, `forge/library/*`, `forge/designs/*`, `forge/blender*` | same |
| Earth twin | `vector/earth/*`, `frontend/src/earth/*`, `docs/earth-twin.md` | — |
