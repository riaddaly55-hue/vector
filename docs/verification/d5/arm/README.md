# Studio items B1 and D: the six-axis desktop arm and its pictures

A generic, original arm. In the studio choose "Six-axis arm", or say "Design a six-axis arm". The whole chain from one sentence is in
[`one-request`](../one-request/README.md).

| Minimum of B1 | Result |
|---|---|
| 6 revolute joints | 6; two depend on each other (shoulder and elbow), their common limit is enforced |
| at least 40 parts | 121 solids, 46 different kinds |
| 6 motors of the library | 2 × NEMA 17 48 mm, NEMA 17 40 mm, NEMA 14 34 mm, NEMA 14 28 mm, servo STS3215 |
| at least 24 fasteners | 42 screws and 4 washers |
| rounded exterior, cables, gripper, base | rounded housings; four cables, each from a gland on the housing to a gland on its motor; suction gripper with bellows, base plate |
| no collision over a sweep | 0 in 188 poses: every joint through its range in steps of 15° or less, the corners of the coupled joints, 60 random poses, all parts cut with each other ([log](sweep.json)). Also 0 in 101 poses of "Pick and place" |
| STEP, parts list, mass | buttons in the studio and files of `forge.design`; 9.02 kg, an upper bound because housings are drawn solid |

| Minimum of D | Result |
|---|---|
| real-time surfaces, 10 or more materials, environment light, soft shadows, ambient occlusion, bloom, tone mapping, depth of field | all in `frontend/src/render3d`; the switches are under the model |
| Blender still 1920 × 1080 in at most 10 minutes | [picture](../after/arm_cycles_1080p.jpg); 272 s for the whole job (build, export, render); the one-request run makes its own in every run ([times](../one-request/README.md)) |
| 10 s turntable film | [film](../after/arm_turntable_cycles.mp4): 240 frames, 960 × 540, 1728 s of computing on four shared processor cores |
| at least 30 pictures a second at 1080p with 500,000 triangles | **not shown.** The machine to test it with exists ([walker](../walker/README.md), 1,691,076 triangles at full detail), but no computer with a graphics card was available; without one it is about 1 a second |

**Limits.** The motors drive the joints directly in the drawing; joints 1, 2 and 5 need a gearbox of about 50:1, which is assumed in the
physics view and not drawn. Threads and wiring inside the housings are not modelled. Nothing was built for real.

| Picture | What it shows |
|---|---|
| ![dimensions](dims.jpg) | the arm as it opens in the studio, with its dimensions |
| ![still](still.jpg) | the same without dimensions |
| ![rear](rear.jpg) | from behind: lightening holes, cable with clips along the upper arm |
| ![exploded](exploded.jpg) | pulled apart |
| ![pick and place](pick.jpg) | in the motion "Pick and place", over the pick-up point |
| ![close](close.jpg) | full detail, 414,752 triangles, depth of field on |
