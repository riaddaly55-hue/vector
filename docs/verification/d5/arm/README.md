# Studio items B1 and D: the six-axis desktop arm and its pictures

A generic, original arm. In the studio choose "Six-axis arm", or say "Design a six-axis arm". The whole chain from one sentence is in
[`one-request`](../one-request/README.md).

| Minimum of B1 | Result |
|---|---|
| 6 revolute joints | 6; two depend on each other (shoulder and elbow), their common limit is enforced |
| at least 40 parts | 129 solids |
| 6 motors of the library | 2 × NEMA 17 48 mm, NEMA 17 40 mm, NEMA 14 34 mm, NEMA 14 28 mm, servo STS3215 |
| at least 24 fasteners | 42 screws and 4 washers |
| rounded exterior, cables, gripper, base | rounded housings; four cables, each from a gland on the housing to a gland on its motor; suction gripper with bellows, base plate |
| no collision over a sweep | 0 in 188 poses (standard size only): every joint through its range in steps of 15° or less, the corners of the coupled joints, 60 random poses, all parts of different links cut with each other ([log](sweep.json)). Parts of the same link are compared in a test, screws too |
| STEP, parts list, mass | buttons in the studio and files of `forge.design`; 9.64 kg, an upper bound because housings are drawn solid |

| Minimum of D | Result |
|---|---|
| real-time surfaces, 10 or more materials, environment light, soft shadows, ambient occlusion, bloom, tone mapping, depth of field | all in `frontend/src/render3d`; the switches are under the model |
| Blender still 1920 × 1080 in at most 10 minutes | [picture](../after/arm_cycles_1080p.jpg); 247 s for the whole job (build, export, render); the one-request run makes its own in every run ([times](../one-request/README.md)) |
| 10 s turntable film | [film](../after/arm_turntable_cycles.mp4): 240 frames, 960 × 540, 2014 s of computing on four shared processor cores |
| at least 30 pictures a second at 1080p with 500,000 triangles | **not shown.** The machine to test it with exists ([walker](../walker/README.md), 1,691,076 triangles at full detail), but no computer with a graphics card was available; without one it is about 1 a second |

**How the joints are made.** The shaft of each motor sits in the axle of its joint. The axles of joints 2 and 3 run in brass bushings, those of
1 and 4 in ball bearings; joint 5 turns on the motor itself. Every screw has its hole.

**Limits.** Joints 1, 2 and 5 need a gearbox of about 50:1, which is assumed in the physics view and not drawn. Threads, wiring inside the
housings and cables across the joints are not modelled, and joints 1 and 6 have no cable. The joint limits do not keep the tool above the
table: some poses at the edge of the range reach under it or into the base plate, and nothing in the studio stops that. Nothing was built.

**First independent review (2026-12-28):** arm 3/5: eight screws stood inside motors, three joints had no axle. Both are fixed; the test that
had left out the screws now includes them. Rendering 4/5, but not passed without the 30 pictures a second. New since then: a light studio
of our own as an HDR picture ([script](../../../../scripts/make_studio_hdr.py)), used by the live view and by Blender, and the button
"Speed test" in the studio, which turns the model for 5 seconds at 1920 × 1080 with every effect on and shows the pictures a second.

| Picture | What it shows |
|---|---|
| ![dimensions](dims.jpg) | the arm as it opens in the studio, with its dimensions |
| ![still](still.jpg) | the same without dimensions |
| ![rear](rear.jpg) | from behind: lightening holes, cable with clips along the upper arm |
| ![exploded](exploded.jpg) | pulled apart |
| ![pick and place](pick.jpg) | in the motion "Pick and place", over the pick-up point |
| ![close](close.jpg) | full detail, 337,704 triangles, depth of field on |
