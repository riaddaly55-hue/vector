# Studio item B3: hard-surface showcase machine

A generic, original four-legged inspection machine: plate frame, layered covers, vents, fins, spring struts over the knees and a
crank and push rod to every lower leg. In the studio, choose "Four-legged machine", or say "Design a four-legged inspection machine".

| Minimum of the directive | Result |
|---|---|
| pistons | 4 telescoping spring struts, one over each knee, 83.6 to 117.2 mm long in the motion (82.6 to 121.5 mm possible) |
| springs | 4 coil springs, drawn as coils that shorten and lengthen with the strut |
| vents | 23 plates with vent slots |
| bolts | 180 fasteners of the parts library |
| layered plates | 44 cover plates; body sides, top and legs carry a second layer over the first; gaps of 1.5 mm (parameter "plate gap") |
| at least 500,000 triangles at full level of detail | 1,612,724 after "Full detail"; 640,158 already in the fast build |

Also checked on every build:

- 553 solids in 451 parts, all valid; 4.56 kg (housings drawn solid, so an upper bound).
- 12 DS3218 servos. Standing on four feet the sideways servo needs 23 % of its stall torque, on two feet 46 % (limit 50 %).
- The linkage pins stay in their holes in all 301 frames of the motion "Crouch, step and lean".

Checked once for the standard size: 0 collisions in 101 poses of that motion, one every 0.1 s, 4,522 pairs of parts cut with each other
([log](collisions_101.json); `forge.design`, action `motion`, 101 poses).

In the motion the lowest foot stays on the ground: the body sinks when the legs bend, and two feet lift in a step.

The motion is a study of positions, not walking: balance, slip and impact of the feet are not calculated. No cables run between body and
legs. Nothing was built for real.

| Picture | What it shows |
|---|---|
| ![dimensions](dimensions.jpg) | the machine as it opens, with its dimensions |
| ![still](still.jpg) | standing, without dimensions |
| ![crouch](crouch.jpg) | crouching: struts short, body lower, feet on the ground |
| ![step](step.jpg) | in the middle of a step, two feet lifted |
| ![close-up](close_up.jpg) | full detail: servo, crank, push rod, spring strut and vents |

Film: [`crouch_step_lean.mp4`](crouch_step_lean.mp4), 1920 × 1080, 10 s, exported by the studio itself (made smaller with ffmpeg).

**Not shown:** 30 pictures a second at this number of triangles. The pictures were made in a container without a graphics card (1 picture
a second); no computer with one was available.
