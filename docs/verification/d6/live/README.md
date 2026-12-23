# Live planner runs, 2026-12-23

Chat questions in the HUD (try mode), planned by the Gemini free tier (gemini-3.5-flash-lite) and run by the tools.
The text files hold what the HUD showed.

| File | Question | Result |
|---|---|---|
| `design.txt` | Size a multirotor for 100 kg, then fly it with a motor failing at 10 s | verified, 2 steps: `flight.design`, `flight.simulate` |
| `actuator.txt` | Gears for 20 N·m at 60 rpm from a 3000 rpm motor, then the shaft | both steps ran and the plan's checks passed, **but the checks do not test the 50 : 1 ratio**, and the smallest safety factor is 1.04 |
| `robot.txt` | Two-link arm, 300 and 250 mm, at 30° and 45° | **not verified**: the planner used the built-in model with 1 m links; its own check (reach 2 m, not 0.55 m) caught it |
| `sensor.txt` | Range of a 40 kHz ultrasonic sensor, fuse three readings | verified, 2 steps |

A headset question got no plan: the free tier was busy. Three others (fusion source, VTOL, an Arabic multirotor
question) were answered by rules, without a model.

Correction after `robot.txt`: the robot tools now say that the named models have fixed sizes, and take link lengths
directly (`planar_links_m`).
