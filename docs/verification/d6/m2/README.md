# M2 robotics: evidence

HUD in try mode, 2026-12-23: cells, drag, reach, Stanford and Arabic captures at 9f0458a, the others at
7c68c64; driven by Playwright with headless Chromium at 1600×900 and
software WebGL (`chat_run.txt` at eab915c). Robots, trays and parts are generic examples; no
robot is connected. Full backend suite before this capture: 2481 passed, 16 skipped; with the base
install 2033 passed, 211 skipped; frontend 373 passed.

| File | Shows |
|---|---|
| `before.jpg` | The HUD before the workspace existed. |
| `two_arms_8.jpg` | Two six-axis arms build a stack: timeline per robot, status, distance between the robots. |
| `gantry_and_arm_9.jpg` | A gantry and an arm share one table. |
| `scara_pair_7.jpg` | Two SCARA robots; the right one waits until the left one has cleared the carrier. |
| `drag_before.jpg`, `drag_during.jpg`, `drag_after.jpg` | A part dragged with the mouse; the cell is planned again (cycle 18.9 → 19.6 s) and the view stays. |
| `planstanford.jpg`, `planscara.jpg` | Motion around a post. The direct joint motion would hit it, 50 mm and 25 mm deep. |
| `trajectory.jpg` | Joint motion with tool speed and the position and speed of the chosen joint. |
| `solve.jpg` | Inverse kinematics: six postures reach the target; the second is shown. |
| `workspacescara.jpg`, `workspacesix_axis.jpg` | Reach: section, points, volume with its error (SCARA 0.332 ± 0.002 m³; exact 0.332). An earlier version said 0.202 m³ for the SCARA; the reviewer found it and the method was replaced. |
| `kinematicspuma560.jpg`, `kinematicsstanford.jpg` | Textbook arms from their Denavit-Hartenberg tables. |
| `ar_two_arms_8.jpg` | The same workspace in Arabic (the calculation text is English). |
| `ar_chat.jpg` | Arabic chat request planned by Gemini: SCARA volume 0.3318 m³, reach 0.65 m sideways. |
| `chat_run.txt` | Three earlier chat requests: one recognised by rules, two planned by Gemini (one in Arabic). Its SCARA volume and its 1.48× are older values; the table below is current. |

## Against the Robotics Toolbox for Python 1.4.4

Reference numbers were made in a separate environment and stored in
`backend/tests/fixtures/robotics_toolbox.json`.

| Quantity | Cases | Largest difference allowed by the test |
|---|---|---|
| Tool pose | Puma 560, Stanford, Panda (modified DH), 8 postures each | 1e-9 |
| Geometric Jacobian | same | 1e-9 |
| Manipulability | same | 1e-8 |
| Analytic Puma 560 inverse kinematics | 6 targets | every posture inside the limits is found |
| Stanford arm | our table has a₃ = 0 (Paul); the toolbox's own model has 0.0203 m, a 20.3 mm difference, so the comparison uses a₃ = 0 in both | 1e-9 |
| Quintic and trapezoidal profiles | position and speed | 1e-9 |

## Example cells

| Cell | Parts | Cycle | Products per hour | Closest robots | Speed-up over one at a time | Planning time (one at a time, other work running) |
|---|---|---|---|---|---|---|
| Two arms | 6 | 18.9 s | 190 | 158 mm | 1.63× | 9.8 s |
| Gantry and arm | 6 | 17.4 s | 207 | 88 mm | 1.76× | 7.4 s |
| Two SCARA | 7 | 19.0 s | 189 | 54 mm | 1.29× | 13.6 s |

The finished motion of each cell is checked again in the tests by sampling points inside the
links instead of the distance code that planned it. Both use the same link lines and radii, so the
check does not cover errors in that model.

## Found and fixed while making this evidence

- A wrist whose range is more than one turn jumped by 360° on straight lines, so many of them were
  refused.
- The sliding boom of the Stanford arm was missing in the picture and in the collision check.
- The clearance figure mixed in the constant gap between the arm's own links.

A two-step request planned by the model failed its own check, and what was changed after it, is in
[`live`](../live/README.md).
