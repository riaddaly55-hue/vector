# M2 robotics: evidence

HUD in try mode at 7c68c64, 2026-12-23, driven by Playwright with headless Chromium at 1600×900 and
software WebGL (`chat_run.txt` at eab915c). Robots, trays and parts are generic examples; no
robot is connected. Full backend suite before this capture: 2481 passed, 16 skipped; with the base
install 2033 passed, 211 skipped; frontend 373 passed.

| File | Shows |
|---|---|
| `before.jpg` | The HUD before the workspace existed. |
| `two_arms_3.5.jpg`, `two_arms_8.jpg` | Two six-axis arms build a stack: timeline per robot, status, distance between the robots. |
| `gantry_and_arm_9.jpg` | A gantry and an arm share one table. |
| `scara_pair_7.jpg` | Two SCARA robots; the right one waits until the left one has cleared the carrier. |
| `drag_before.jpg`, `drag_during.jpg`, `drag_after.jpg` | A part dragged with the mouse; the cell is planned again (cycle 18.9 → 19.6 s) and the view stays. |
| `planstanford.jpg`, `planscara.jpg` | Motion around a post. The direct joint motion would hit it, 50 mm and 25 mm deep. |
| `trajectory.jpg` | Joint motion with tool speed and the position and speed of the chosen joint. |
| `solve.jpg` | Inverse kinematics: six postures reach the target; the second is shown. |
| `workspace.jpg` | Points the tool can reach. |
| `kinematicspuma560.jpg`, `kinematicsstanford.jpg` | Textbook arms from their Denavit-Hartenberg tables. |
| `ar_two_arms_8.jpg` | The same workspace in Arabic (the calculation text is English). |
| `chat_run.txt` | Three chat requests: one recognised by rules, two planned by Gemini (one in Arabic). |

## Against the Robotics Toolbox for Python 1.4.4

Reference numbers were made in a separate environment and stored in
`backend/tests/fixtures/robotics_toolbox.json`.

| Quantity | Cases | Largest difference allowed by the test |
|---|---|---|
| Tool pose | Puma 560, Stanford, Panda (modified DH), 8 postures each | 1e-9 |
| Geometric Jacobian | same | 1e-9 |
| Manipulability | same | 1e-8 |
| Analytic Puma 560 inverse kinematics | 6 targets | every posture inside the limits is found |
| Quintic and trapezoidal profiles | position and speed | 1e-9 |

## Example cells

| Cell | Parts | Cycle | Products per hour | Closest robots | Speed-up over one at a time | Planning time (three at once, 4 cores) |
|---|---|---|---|---|---|---|
| Two arms | 6 | 18.9 s | 190 | 158 mm | 1.48× | 5.9 s |
| Gantry and arm | 6 | 17.4 s | 207 | 88 mm | 1.48× | 3.5 s |
| Two SCARA | 7 | 19.0 s | 189 | 55 mm | 1.23× | 5.9 s |

The finished motion of each cell is checked again in the tests by sampling points inside the
links, independent of the distance code that planned it.

## Found and fixed while making this evidence

- A wrist whose range is more than one turn jumped by 360° on straight lines, so many of them were
  refused.
- The sliding boom of the Stanford arm was missing in the picture and in the collision check.
- The clearance figure mixed in the constant gap between the arm's own links.
