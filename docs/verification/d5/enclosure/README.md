# Studio item B2: opening panel enclosure

A generic, original enclosure (egg-shaped housing for electronics) whose curved panels open on hinges, each moved by its
own servo through a crank and a rod. In the studio, choose "Opening enclosure", or say
"Design a transforming panel enclosure".

| Minimum of the directive | Result |
|---|---|
| at least 20 curved panels | 24 (6 petals, 6 crown, 6 skirt, 6 plinth) |
| uniform gaps of 1–2 mm | 1.465–1.50 mm measured between the solids; set by the parameter "gap" (1.05–2 mm) |
| at least 8 servos on brackets with linkages | 12 MG90S on brackets, each with crank, rod and two pins |
| open/close sequence | 10 s motion "Open and close", crown first, then petals, and back |
| free of collisions at every frame | 0 collisions in 101 poses, one every 0.1 s of the motion (6,748 pairs of parts cut with each other: [log](collisions_101.json); `forge.design`, action `motion`, 101 poses) |

Also measured:

- The 12 rod pins stay in their holes in all 301 frames of the film (allowed play 0.15 mm).
- Strongest holding torque 0.077 N·m, 36 % of the servo's stall torque (0.216 N·m, data sheet).
- 335 solids in 241 parts, 60 fasteners, 168,414 triangles (369,374 at full detail), 3.04 kg (housings solid, so an upper bound).
- Physics twin (MuJoCo): only the servos are driven, the panels follow through the rods; less than 3° behind while opening (tested for the
  first 5 s; closing was not measured).
  While the twin runs without a motion, the sliders of the studio tell the servos where to go.
- Three extreme sizes (all parameters smallest, all largest, narrow and high with thick panels): 0 collisions in 5 poses each.

The collisions of the standard size were checked over the whole motion as said above; the tests repeat a part of it (standard size, 2
sectors, 3 times). The extremes were checked once, without a kept log. A build with other sizes checks pins, torques and valid solids,
and says so. Inside the shell no real cables are routed and hinge friction is not modelled.
Nothing was built for real.

| Picture | What it shows |
|---|---|
| ![before](before.jpg) | before: the studio had one design, the arm |
| ![closed](closed.jpg) | after: closed |
| ![half open](half.jpg) | crown panels open, petals starting |
| ![open](open.jpg) | fully open, brackets, cranks and rods visible |
| ![clean](clean.jpg) | the same without dimensions, closer |
| ![still](still.jpg) | the model alone, 1920 × 1080, a frame of the film |
| ![linkage](linkage.jpg) | one linkage at full detail: servo on its bracket, crank, rod, both pins, and the hinge |
| ![Arabic](arabic.jpg) | Arabic, open |
| ![twin](twin.jpg) | physics twin (MuJoCo) driving the motion: the big model shows the joint angles MuJoCo calculates, here with the panels open |

Film: [`open_close.mp4`](open_close.mp4), 1920 × 1080, 301 frames, 10 s, exported by the studio itself (made smaller with ffmpeg). The pictures were made with software
rendering in a container (1–2 frames a second); speed on a graphics card was not measured.
A few one-pixel dark dots beside the open panels in the film (and in the still taken from it) come from the video compression, on its
16-pixel grid; the studio pictures do not have them.
