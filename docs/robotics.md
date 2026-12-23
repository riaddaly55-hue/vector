# Robotics (Directive #6 M2)

Kinematics, motion planning and assembly cells for serial robots. Pure computation: no robot is
connected and no command leaves the program. Package `vector.robotics`, tools `robot.*`
(Guardian capability `robot.model`, R0), REST `POST /api/v1/robotics/{tool}`, HUD: type
"open robotics" (العربية: «افتح الروبوتات»).

| Tool | What it does | Method |
|---|---|---|
| `robot.kinematics` | tool pose of a posture; with a target, every posture found; Jacobian, manipulability, singularity; URDF export | product of joint transforms; damped least squares from 192 starts (Sugihara 2011) |
| `robot.workspace` | reach, height range, volume with its error, reach section, point cloud | the first joint sweeps a flat map of the reachable section (400 000 postures); two cell sizes extrapolated (Richardson) |
| `robot.trajectory` | timed motion in the joints (quintic, trapezoid) or on a straight tool line | closed forms; TOPP-RA style retiming for lines (Pham & Pham 2018) |
| `robot.plan` | motion around boxes, the floor and the arm itself | RRT-Connect (Kuffner & LaValle 2000), shortcuts, corner rounding, retiming; the fastest of five searches |
| `robot.cell` | several robots assemble parts together: assignment, order, timing, cycle time, utilisation | each pick and place is planned, then started at the first moment that keeps clear of every robot already scheduled (prioritised planning, Erdmann & Lozano-Pérez 1987) |

A robot is one of the named models (`puma560`, `stanford`, `planar2`, `scara`, `six_axis`,
`gantry`), a Denavit-Hartenberg table (standard or modified), or a URDF text. URDF is read
without entities or external files; meshes are ignored.

## Checks

`backend/tests/test_robotics.py`, reference numbers in `tests/fixtures/robotics_toolbox.json`
made with the Robotics Toolbox for Python 1.4.4 in a separate environment (it is not a dependency):

- forward kinematics, geometric Jacobian (1e-9) and manipulability (1e-8) of the Puma 560, the
  Stanford arm and the Panda (modified DH), 8 random postures each;
- every analytic Puma 560 posture that lies inside the joint limits is found by the numeric
  solver (6 random targets);
- quintic and trapezoidal profiles (1e-9); the straight-line path passes the toolbox's points;
- Jacobians against finite differences and URDF round trips for all six models;
- segment and box distances against brute force;
- reachable volume: SCARA 0.3318 m³ (exact 0.332), gantry 3.300 m³ (exact 3.30), hollow ball 2.123 m³
  (exact 2.111, inside the stated error);
- planned motions and the three example cells: the finished motion is checked again with points
  sampled inside the links. The same robot model (link lines and radii) is used for both, so an error
  in that model would not be found this way. Speeds and accelerations
  stay inside the limits, the order of the parts is kept, and each part is taken and released
  exactly where it lies.

The Puma 560 comparison found one error: the first link offset had been typed as 0.6718 m
instead of 0.67183 m.

The Stanford arm of the library has a₃ = 0, as in Paul's table; the toolbox's own Stanford model has
a₃ = 0.0203 m, so its hand stands 20.3 mm elsewhere. The comparison uses the same table (a₃ = 0) in both
programs. The Panda is compared without the toolbox's hand transform.

## Layout checks

A cell is refused, with the part named, when a part or a goal lies inside a table, another part or
the floor, or when lifting or lowering a part would pass through one. A part that rests on nothing is
noted. The first link is checked against everything except the surface its robot stands on.

## Limits

- A calculation ends by itself before the tool's time limit and when the request is cancelled; motions
  longer than 40 000 steps are refused.
- A sliding joint is a telescope that extends from its mount (real booms also stick out behind it).
- Robots are checked as rounded links; grippers, cables, tolerances and vibration are not modelled.
  A carried part is a ball around it, checked against the surroundings, the other robots and the
  first links of its own arm.
- Joint speeds and accelerations are typical values, not a maker's data. No forces or torques:
  that is the multibody engine (`forge.multibody`).
- Parts are held from straight above at their centre; insertion, fastening and compliance are not
  simulated.
- The schedule is a good one, not a proven optimum. Robots are stationary where they wait; the
  checks run every 0.05 s (robot to robot every 0.0125 s).
- Planning is a random search with a fixed seed: the same input gives the same result; a failure
  means "not found", not "impossible".
- Inverse kinematics is numeric: with redundant arms it returns samples of the solutions.
