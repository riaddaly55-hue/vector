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
normal (no rotation about the normal, no edge or axis mates yet).
