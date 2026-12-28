# Studio item B3: hard-surface showcase machine

A generic, original four-legged inspection machine: plate frame, layered covers, vents, fins, spring struts over the knees and a
crank and push rod to every lower leg. In the studio, choose "Four-legged machine", or say "Design a four-legged inspection machine".

| Minimum of the directive | Result |
|---|---|
| pistons | 4 telescoping spring struts, one over each knee, 86.1 to 115.3 mm long in the motion (82.6 to 121.5 mm possible) |
| springs | 4 coil springs, drawn as coils that shorten and lengthen with the strut |
| vents | 27 plates with vent slots |
| bolts | 180 fasteners of the parts library |
| layered plates | 40 closed cover plates besides the 27 with slots; body sides, top and legs carry a second layer over the first; gaps of 1.5 mm (parameter "plate gap") |
| at least 500,000 triangles at full level of detail | 1,691,076 after "Full detail"; 668,702 already in the fast build |

Also checked on every build:

- 553 solids in 451 parts, all valid; 4.60 kg (housings drawn solid, so an upper bound).
- 12 servos of the 35 kg class (RDS3235, 29 kg·cm at 5 V, the lowest figure sellers give). Standing as drawn on four feet the most loaded
  servo needs 16 % of its stall torque, on two feet 47 %; a knee that lifts its leg against the spring needs 43 % (limit 50 %).
- The linkage pins stay in their holes in all 301 frames of the motion "Crouch, step and lean".

Not every size passes. Standing on two feet needs 81 % at the largest size, 52 % with 10 spring coils and 66 % with a short upper leg
(120 mm) on a long lower leg (180 mm); with 6 coils lifting a leg needs 56 %. The studio then says "failed" for that check.

Checked once for the standard size: 0 collisions between parts of different links in 101 poses of that motion, one every 0.1 s
([log](collisions_101.json)). This check leaves out parts that are fixed to the same link; those are compared by a test: apart from
screws, nuts and washers in their holes, no two cut each other.

In the motion the feet that stand keep their place (standard size): they slide less than 0.3 mm and do not lift, also when the body leans 28 mm to a
side. Two feet lift 42 mm in a step.

The motion is a study of positions, not walking: balance, slip and impact of the feet are not calculated. No cables run between body and
legs. Nothing was built for real.

| Picture | What it shows |
|---|---|
| ![dimensions](dimensions.jpg) | the machine as it opens, with its dimensions |
| ![still](still.jpg) | standing, without dimensions |
| ![close-up](close_up.jpg) | full detail, depth of field on: nose, spring struts, cranks and push rods |
| ![crouch](crouch.jpg) | crouching: struts short, body lower, feet on the ground |
| ![step](step.jpg) | in the middle of a step, two feet lifted |
| ![lean](lean.jpg) | leaning to one side on four feet |
| ![front](front.jpg) | from the front |
| ![rear](rear.jpg) | from behind: fan and grille |
| ![top](top.jpg) | from above: cooling fins, light strip, metal hatches between the painted plates |
| ![white and gold](white.jpg) | the second finish |

Film: [`crouch_step_lean.mp4`](crouch_step_lean.mp4), 1920 × 1080, 10 s, exported by the studio itself (made smaller with ffmpeg).

**Not shown:** 30 pictures a second at this number of triangles. The pictures were made in a container without a graphics card (1 picture
a second); no computer with one was available.

**Independent review:** 4/5 on the second look (2026-12-28). The brushed lines ran diagonally on the nose; they now follow each face
(after the pictures above were taken). Still short of a professional picture: the middle top plates turn white under the light, the hood is open at the front, and the film has one camera. The step used to
turn the hip up to 1.3° past its limit at some leg lengths; it is now limited, with a test over 70 sizes.
