# Machine lab

One request designs a small robot arm from the need to the workshop drawings; the systems of any other machine are
calculated one by one. Everything is calculated or simulated, nothing is measured.

## A robot arm in one go (`machine.arm`)

Say "design a small robot arm with 450 mm reach for a 1 kg payload", or open the machine lab. It takes about a minute.
Reach 300 to 900 mm, payload with gripper 0.1 to 5 kg, three driven axes (yaw, shoulder, elbow) on a table.

| Step | Tools | What is decided |
|---|---|---|
| Sources | `lab.records`, on wish `web.search_scholarly` | own source library; a wished literature search waits for your approval while the design runs, and is taken back 20 s after its end |
| Material | `forge.materials` | cheapest metal within 25 % of the best stiffness for its weight |
| Sizing | `forge.optimize`, `forge.fea` | height of the bars, then both links with holes and slots, stretched out |
| Assembly | `forge.cad_assembly` | parts with masses from the solids, touching parts looked for in several positions |
| Drives | `actuator.servo` | motor size and gear for holding, moving and warming up |
| Motion | `forge.multibody` | holding torque against the sum of the levers; a full pick and place |
| Controller | `system.control` | position loop of the shoulder with its margins, code in C |
| Battery | `system.power` | cells, wire and fuse from the load of the cycle |
| Heat | `system.heat` | windings and housings after hours of work |
| Person | `forge.body`, `system.stop` | stopping way and the distance to keep; an estimate, no safety approval |
| Failures | `system.failures` | failure modes, worst first |
| Workshop | `forge.drawing`, `forge.make` | drawings with hole tables, milling checks, time and cost |

Each step is a tool run of its own under Guardian, kept with its result. The answer has 18 checks with value and limit, a
parts list (CSV) and a report (Markdown). A step that fails is shown as failed and its checks count as not met.

Only one arm is designed at a time. Tried from 300 mm with 0.1 or 5 kg to 900 mm with 0.2, 1 or 5 kg: all checks met. A short arm
puts the part on a stand, because its shoulder is too high for the table.

**Assumed or left out:** drives, battery and prices are typical for their size, not a maker's data; gear play, bearings,
seals and pins are not designed; no gripper; the emergency stop needs a competent person. The report lists these.

## Systems one by one (`system.*`)

`control` (PID from the plant, margins, C code), `feedback` (LQR), `power` (loads to battery, wire, fuse), `heat` (parts and
links over time), `failures` (FMEA), `faults` (fault tree with smallest combinations), `reliability`, `stop` (stopping way and a
check of the stop logic). In chat: "battery for a 60 W load at 24 V for 3 hours", "FMEA of a motor, gearbox and brake".
