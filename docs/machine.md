# Machine lab

One request designs a small robot arm from the need to the workshop drawings; the systems of any other machine are
calculated one by one. Everything is calculated or simulated, nothing is measured.

## A robot arm in one go (`machine.arm`)

Say "design a small robot arm with 450 mm reach for a 1 kg payload", or open the machine lab. It takes about a minute.
Reach 300 to 900 mm, payload with gripper 0.1 to 5 kg, three driven axes (yaw, shoulder, elbow) on a table.

| Step | Tools | What is decided |
|---|---|---|
| Sources | `lab.records`, on wish `web.search_scholarly` | own source library; on wish one fixed search is sent to OpenAlex (Guardian lets yours pass and asks you for an agent's; a waiting one is taken back 20 s after the design) |
| Material | `forge.materials` | cheapest metal within 25 % of the best stiffness for its weight |
| Sizing | `forge.optimize`, `forge.fea` | height of the bars, then both links with holes and slots, stretched out |
| Assembly | `forge.cad_assembly` | parts with masses from the solids, touching parts looked for in several positions |
| Drives | `actuator.servo` | motor size and gear for holding, moving and warming up: winding, gearbox and idle losses, housing at most 75 °C in the choice |
| Motion | `forge.multibody` | holding torque against the sum of the levers; a full pick and place |
| Controller | `system.control` | position loop of the shoulder with its margins, for the arm folded and empty up to stretched and loaded; code in C |
| Battery | `system.power` | cells, wire and fuse from the load of the cycle |
| Heat | `system.heat` | windings and housings after hours of work |
| Person | `forge.body`, `system.stop` | stopping way with all axes running, and how far away a device must notice people; the design has no such device. An estimate, no safety approval |
| Failures | `system.failures` | failure modes, worst first |
| Workshop | `forge.drawing`, `forge.make` | drawings with steps, outer diameters and hole tables (through, depth, side), milling checks, time and cost |

Each step is a tool run of its own under Guardian, kept with its result. The answer has 17 checks with value and limit, a
parts list (CSV) and a report (Markdown). In the chat, "Open large" shows it over the whole window ([pictures](verification/d4-arm/README.md)). A step that fails is shown as failed and its checks count as not met.

Only one arm is designed at a time. Six sizes from 300 mm with 5 kg to 900 mm with 0.2 or 5 kg were run with every step: all checks met
([table](verification/d4-arm/README.md)). Too fast for a heavy arm (900 mm, 5 kg, 0.6 s) is refused with the reason. A short arm
puts the part on a stand, because its shoulder is too high for the table.

**Assumed or left out:** drives, battery and prices are typical for their size, not a maker's data; gear play, bearings,
seals, pins, the axle of the turret and the mounting holes of the drives are not designed; the give of gearboxes and pins is not in
the sag; no gripper; no device that notices people; the emergency stop needs a competent person. The report lists these.

## The studio's six-axis arm in one request (`machine.studio`)

Say "Design a six-axis arm with a 260 mm upper arm, a NEMA 17 motor and a Raspberry Pi 4 on the base plate for 0.5 kg, check its
strength, simulate the physics, render a picture and write the report", or "do everything for a six-axis arm"; Arabic works too.
It takes two to four minutes on four cores without a graphics card. Payload up to 3 kg, up to four parts of the library on the base plate.

| Step | Tools | What is decided |
|---|---|---|
| Design | `forge.design` | the detailed arm with its own checks; added parts stand in the middle of the free strip beside the tower, without overlap and within the edges of the plate |
| Motion | `forge.design` (motion) | the ready-made pick and place, cut exactly in 25 positions: do parts of different links meet? |
| Strength | `forge.fea` | upper arm alone, aluminium, with twice the weight of payload and arm at a moment about J2 that no pose exceeds |
| Physics | `forge.multibody` | smallest gearbox of 10 to 100:1 that holds with half the torque; holding torque in MuJoCo against the sum of the levers; then the whole motion with position servos |
| Picture | `forge.render` | Blender Cycles, 1280 × 720; left out (and said so) if it is not ready in time |

The answer shows picture, strength, physics, steps, parts and checks with value and limit, a report (Markdown) and a parts list (CSV).
"Open in the studio" plays the motion on the detailed model; "Physics with control panel" opens the twin with the chosen gearbox and the payload.
Without "design" or a similar word the six-axis arm open in the studio is taken, with its sizes and the parts on its base plate; parts
mounted elsewhere on it are refused, because their weight would be left out.
A request with words or sizes that are not understood goes to the planner instead of starting something else.
Stopping the chat, or a step that breaks or runs out of time, stops every solver the run started. `machine.arm` and `machine.studio`
have their own capability `machine.run` (R1: allowed and audited); each step is decided by Guardian as well.

**Assumed or left out:** gearboxes are added in the calculation (80 % efficiency), they are not in the CAD model; the payload hangs on the
last link; strength is checked for the upper arm only; bearings, screws and heat are not checked. The housings are drawn solid, so the arm is heavier than a hollow one. The report lists these.

## Workshop: print layers and milling paths (`forge.slice`, `forge.mill`)

Views "3D print" and "Milling" of the lab, or in chat: "Slice a 60 x 40 x 10 mm plate with four 5 mm holes in PETG",
"Tool paths for a 60 x 40 x 10 mm aluminium plate with a 16 mm hole". Any part of the CAD tools can be given.

- **Print** runs PrusaSlicer in the sandbox and reads its G-code back: number of layers, outline, the area inside the outline of five
  layers against the section of the solid (3 % allowed), plastic, time (the slicer's estimate) and overhangs without support.
- **Milling** makes rings on every level around the part seen from above, with ramps, up to four holding bridges (3 mm wide, at most 1.5 mm high and never higher than the rim they stand on,
  never in a slot or a hollow; a part that they do not hold on two opposite sides says so, also in the G-code) and drilling, then
  moves the cutter over a height map of the block: nothing cut too deep, no rapid move through material, nothing under an overhang (holes from the side, pockets, grooves and chamfers underneath, from 1 mm³ in all, are named with their place: another clamping; edges of the underside broken by up to 0.3 mm are noted to be deburred by hand; a recess, groove or mark underneath is no edge, however shallow),
  no tool deeper than 5 (drill 10) of its diameters. Material left is judged place by place with the exact outline on every level: only a round corner is allowed,
  where the cutter lies against the wall on both sides (corners of 55° or more; a sharper one fails and is named). A slot, notch, pocket or hole that was not cut fails the check; openings narrower than 0.04 mm are not seen. On slopes, chamfers and roundings level cuts leave steps: they are worked out from the faces and the levels, may stand out
  from the face by 0.25 mm at most, and the result says how far they do. A 0.3 mm chamfer or 0.5 mm rounding on top passes uncut, a larger one fails, on a small and on a large plate alike. A part that fails a check is shown as failed.
- The picture shows every layer or level; the G-code can be saved. Speeds are usual starting values from tables, not tuned for a
  machine. The G-code was never run on a real printer or mill: check it in the machine's own simulator first.
- Limits: straight levels only (no smooth 3D finishing), one side per run, no clamps and no holder in the simulation, drills with a flat tip.

## Systems one by one (`system.*`)

`control` (PID from the plant, margins, C code), `feedback` (LQR), `power` (loads to battery, wire, fuse), `heat` (parts and
links over time), `failures` (FMEA), `faults` (fault tree with smallest combinations), `reliability`, `stop` (stopping way and a
check of the stop logic). In chat: "battery for a 60 W load at 24 V for 3 hours", "FMEA of a motor, gearbox and brake".
