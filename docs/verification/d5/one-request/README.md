# Studio item H: one chat request, the whole chain

Typed into the chat, nothing else:

> Design a six-axis arm with a 260 mm upper arm, a NEMA 17 motor and a Raspberry Pi 4 on the base plate for 0.5 kg, check its
> strength, simulate the physics, render a picture and write the report

The words are read by rules, no model is asked. The arm is a generic desktop robot arm.

| Asked for in the directive | What came out |
|---|---|
| detailed arm (B1) | 89 solids in the drawing, 6 joints, 7 motors and 46 fasteners of the library, 326,354 triangles, 10.27 kg |
| parts of the library | NEMA 17 (34 mm) and Raspberry Pi 4 on the base plate, 0 overlaps, both wholly within its edges |
| rendering | Blender Cycles, 1280 × 720 |
| finite elements | upper arm with twice the weight, every part as far out as its joints allow (28.9 N·m): 1.2 MPa, 17 µm, 227 times safe against yield |
| motion | pick and place of 10 s, no collision in 25 positions (exact cuts of the solids) |
| physics with control panel | 50:1 gearboxes; holding torque 0.034 % beside the sum of the levers; 64 % at most of the torque a motor has left at its speed, 1.6° from the plan; the twin opens in the studio with that gearbox and the 0.5 kg payload and runs the same motion |
| report | [report.md](report.md) and [parts.csv](parts.csv) |

All 10 checks were met. **Not covered** is listed at the end of the report: gearboxes are not in the drawing, only the upper arm has a
strength calculation, housings are drawn solid, nothing was built.

## Time

Four processor cores, no graphics card, the browser on the same computer:

| Run | Answer after | Everything seen, twin moving |
|---|---|---|
| English, filmed (2026-12-28) | 243 s | 309 s |
| Arabic, with a Raspberry Pi 4 only | 198 s | 263 s |

The twin's control panel shows 3.7° at most from the target because it drives with softer servos than the calculation, and 46 % of the
drive's full torque (the report counts what is left at the motor's speed). The payload is not drawn on the detailed model.

## Film and pictures

[`run.mp4`](run.mp4), 61 s: question and answer at double speed, the wait of 3.5 minutes at 20 times the speed.
The detailed model draws 1 picture a second here without a graphics card, so in the last scene it jumps.

| Picture | What it shows |
|---|---|
| ![working](working.jpg) | the steps while it works |
| ![answer](chat.jpg) | the answer in the chat |
| ![picture](picture.jpg) | picture and checks, opened large |
| ![strength](strength.jpg) | strength of the upper arm (bending drawn 1,610 times larger) |
| ![physics](physics.jpg) | the motion in MuJoCo |
| ![steps](steps.jpg) | steps with the tools they used |
| ![parts](parts.jpg) | parts list |
| ![twin](twin.jpg) | studio with the physics twin, 50:1 and 0.5 kg set |
| ![moving](twin_moving.jpg) | the twin driving the pick and place |
| ![Arabic answer](ar_chat.jpg) | the Arabic request and its answer |
| ![Arabic checks](ar_picture.jpg) | picture and checks in Arabic (9 of 9 met) |

## What the first films showed and what was changed

- The Raspberry Pi hung 58 mm over the edge of the base plate and no check noticed. Added parts now stand in the middle of the free strip
  beside the tower, and the check of each part also measures how far it reaches over the edge.
- The first review (3.5/5) found the load of the strength calculation about 20 % too low, the twin without the payload, common sentences
  that did not start the run and the open arm being ignored. All four are changed; `test_no_pose_of_the_arm_needs_more_than_the_strength_load`
  holds the load above every pose.
- The second review (4/5, passed) searched 60,000 poses of its own: at most 26.4 N·m with twice the weight, below the 28.9 N·m used here.
  It found that a part mounted elsewhere on the open arm was moved to the base plate; that is refused now, after this film.
- Stopping the chat left the solvers running. Now every step ends with the run (`backend/tests/test_run_stops.py`).

The steps inside the report and the files are in English in both languages.
