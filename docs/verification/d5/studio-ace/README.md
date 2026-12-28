# Studio items A, C, E — evidence (2026-12-22)

Captured in the try server (HUD on the built frontend, real forge workers: CadQuery/OpenCascade,
sandboxed, warm spare on), Playwright Chromium with software GL (swiftshader), 1600×900.
The 1–2 fps shown is the software renderer of this container, not a GPU figure.

| File | What it shows |
|---|---|
| `before.jpg` | the studio before this work: assembly links all showed "(0)" parts, no face/edge selection, no library panel, no motion study |
| `after_overview.jpg` | part counts per link (base 25, link1 18, link2 21, link3 20, link4 13, link5 4, link6 12) |
| `after_face.jpg` / `after_library.jpg` | Face mode: base plate top selected (planar, 34 696.2 mm², normal (0,0,1), centre z 8.0 mm), amber highlight; MG996R servo added on it: "flush on face of base_plate"; total mass 9.10 kg |
| `after_edge.jpg` | Edge mode: a socket-head screw's top loop, length 26.86 mm, closed, circle Ø 8.56 mm |
| `after_motion.jpg` | explode study scrubbed to t = 2 s (explode 1.0) |
| `after_twin.jpg` | the MuJoCo twin panel opened from the studio (generic robot-arm twin, labelled as such) |
| `after_rebuilt.jpg` | after four parameter edits (upper arm 230→260 mm); the added servo is still mated; timeline entries |

Rebuild timing (edit → "Rebuilt" status, wall clock in the browser, edits 10 s apart):
3.75, 3.48, 3.65, 4.26 s. Before the duplicate-build fix the same run gave 4.30, 7.75, 4.55,
4.49 s (the blur after Enter started a second identical build that held the worker).

## Second capture, same day: mates, export and the design twin

| File | What it shows |
|---|---|
| `mate_1_added.jpg`, `mate_2_joint_moved.jpg`, `mate_3_rebuilt.jpg` | a library part mated to a face, then following its joint, then after a rebuild |
| `motion_export_small.mp4` | the exported motion study, downscaled for the repository. The original is 892×682 H.264, 121 frames, 2,117,903 bytes; the export took 164.6 s with software GL. The GIF export was 7.2 MB (not committed) |
| `twin_bare_motors.jpg` | MuJoCo twin of this design (9.047 kg, 7 links), drawn motors without a gearbox: J1, J2 and J5 at their torque limit at t = 12.06 s |
| `twin_geared.jpg` | the same with an assumed 50:1 gearbox: no joint saturated at t = 12.10 s, telemetry 113 Hz |

The saturated set is a reading at one moment and varies: an earlier run also showed J4. The twin
screenshots carry an outdated note ("not done yet"), corrected after the capture.

Honest limits: the 50:1 gearbox is an assumption, not part of the drawn design; a planar face mate places the part's box bottom centre at the click with +Z along the
normal (no rotation about the normal, concentric mates came with the third capture).

## Third capture, 2026-12-23 (after the 3/5 review)

HUD at 6b4f625, three CAD workers kept warm on four or more CPUs.

**Rebuild after a click on a dimension** (minimum: under 5 s), one run, edits made one after the
other without pauses: upper arm 220→260 mm 3.2 s, forearm 215→250 mm 3.2 s, base diameter 124→160 mm 3.1 s, arm
thickness 40→56 mm 3.1 s (70 was typed; 56 is the limit), fillet 8→5 mm 3.1 s, plate 190→230 mm
3.2 s, the same edit from the feature tree 3.2 s, finish 3.2 s, three undos 3.1 / 4.0 / 3.5 s,
version restored 3.1 s. Edits with library parts on the model took 3.5 to 4.1 s. The first build
after the server starts is not included: 8.6 s.

| File | What it shows |
|---|---|
| `third_dims.jpg`, `third_dims_after.jpg` | six dimensions on the model; the same after all six were changed |
| `third_drag_in.mp4` | dragging a servo and a screw from the library onto the model (downscaled) |
| `third_placing.jpg` | the outline of the part while it is dragged |
| `third_added_servo.jpg`, `third_added_screw.jpg` | servo flush on the upper arm; screw concentric with a base-plate hole. Overlaps with existing parts are reported with their volume |
| `third_added_posed.jpg`, `third_added_after_rebuild.jpg` | the added parts follow the joints and survive a rebuild |
| `third_measure.jpg` | two points measured on the model, 199.12 mm |
| `third_section.jpg`, `third_opacity.jpg`, `third_hidden.jpg` | section plane; one link transparent; one link hidden |
| `third_versions.jpg` | a saved version restored |
| `third_twin_1.jpg`, `third_twin_geared.jpg`, `third_twin_bare.jpg` | the physics twin follows the study; with gearboxes the peak load is 17 % of the torque limit (J2), without them J1, J2, J3 and J5 reach it |

Honest limits: distances and faces are measured on the draft mesh of the exact CAD model
(±0.12 mm), not on the exact surfaces.

## Fourth capture, 2026-12-23 (after the second 3/5 review): chat edits the open model

The reviewer's blocker was that a chat request started again from the design's defaults. Now every
request carries the open model (parameters and added parts). The studio has its own request line; the
command bar works as well. Fixed rules read the request; what they do not understand goes to the
planner, which is told what is open. Run in the HUD at 9f0458a:

| Request | Result |
|---|---|
| "Open the detailed 6-axis arm in the engineering studio with an upper arm length of 260 mm" | opens with 260 mm (`fourth_chat_open.jpg`) |
| "make the forearm 30 mm longer" | 215 → 245 mm, the 260 mm stay (`fourth_chat_forearm.jpg`) |
| "add a NEMA 23 motor" | added to the model, mass and parts list follow (`fourth_chat_add.jpg`) |
| "set the upper arm to 500 mm" | refused with the allowed range (`fourth_chat_limit.jpg`) |
| "make it white" in Arabic | finish changes, everything else stays (`fourth_chat_white.jpg`) |
| "remove the motor", then Undo | the motor goes, then comes back |

| File | What it shows |
|---|---|
| `fourth_section.jpg`, `fourth_section_flip.jpg` | cut faces are closed and hatched; the other side with one click |
| `fourth_explode.jpg` | exploded view |
| `fourth_boards.jpg` | the six electronics boards with their own layouts. Connector and chip places were typed from the usual board drawings and are approximate |

Tests: `backend/tests/test_studio_chat.py` (37).

## Rebuild times again, 2026-12-28 (the arm with axles, bushings and a hole for every screw)

The added detail had doubled the work, and the ready workers were off unless a setting turned them on: 12 to 14 s in the
studio. Now, edit to "Rebuilt" in the browser, an edit every 7 s: upper arm 4.2 s, forearm 4.7 s, base diameter 4.4 s, arm
thickness 4.6 s. Measured on four processors without a graphics card.

What changed: a ready worker prepares only the design in use and starts after the job, not next to it; it is on by itself
where the computer has two processors and 8 GB of memory; shapes and meshes that an edit leaves alone are kept; the home
screen under a workspace stands still (it used more than one processor core here).

Not under 5 s: the first build after the server starts, computers with less memory, and the four-legged machine. A ready
worker keeps its legs and body apart: an edit to the legs takes about 10 s, an edit to the body about 23 s (both 23 s before).
