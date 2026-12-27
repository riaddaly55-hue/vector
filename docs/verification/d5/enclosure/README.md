# Studio item B2: opening panel enclosure

A generic, original enclosure (egg-shaped housing for electronics) whose curved panels open on hinges, each moved by its
own servo through a crank and a rod. In the studio, choose "Opening enclosure", or say
"Design a transforming panel enclosure".

| Minimum of the directive | Result |
|---|---|
| at least 20 curved panels | 24 (6 petals, 6 crown, 6 skirt, 6 plinth) |
| uniform gaps of 1–2 mm | 1.465–1.50 mm measured between the solids; set by the parameter "gap" (1–2 mm) |
| at least 8 servos on brackets with linkages | 12 MG90S on brackets, each with crank, rod and two pins |
| open/close sequence | 10 s motion "Open and close", crown first, then petals, and back |
| free of collisions at every frame | 0 collisions in 101 poses, one every 0.1 s of the motion (every pair of solids that could touch is intersected) |

Also measured:

- The 12 rod pins stay in their holes in all 301 frames of the film (allowed play 0.15 mm).
- Strongest holding torque 0.079 N·m, 36 % of the servo's stall torque (0.216 N·m, data sheet).
- 277 solids, 241 parts, 60 fasteners, 166,950 triangles, 3.06 kg (housings solid, so an upper bound).
- Physics twin (MuJoCo): only the servos are driven, the panels follow through the rods; less than 3° behind the motion.
  While the twin runs, the sliders of the studio tell the servos where to go.
- Three extreme sizes (all parameters smallest, all largest, narrow and high with thick panels): 0 collisions in 5 poses each.

Collisions are checked here and in the tests for the standard size and these extremes; a build with other sizes checks pins,
torques and valid solids, and says so. Inside the shell no real cables are routed and hinge friction is not modelled.
Nothing was built for real.

| Picture | What it shows |
|---|---|
| ![before](before.jpg) | before: the studio had one design, the arm |
| ![closed](closed.jpg) | after: closed |
| ![half open](half.jpg) | crown panels open, petals starting |
| ![open](open.jpg) | fully open, brackets, cranks and rods visible |
| ![Arabic](arabic.jpg) | Arabic, two panels moved with the sliders |
| ![twin](twin.jpg) | physics twin: servos sent to 60°, 50° and 40° with the sliders |

Film: [`open_close.mp4`](open_close.mp4), exported by the studio itself, 10 s. The pictures were made with software
rendering in a container (1–2 frames a second); speed on a graphics card was not measured.
