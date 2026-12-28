# Final integration test: a small robot arm from one chat message (Directive #4)

Generic test machine. Asked in the HUD of try mode on 2026-12-27, nothing prepared or clicked in between:

- "design a small robot arm with 450 mm reach for a 1 kg payload": answer after 45 to 53 s (four runs), 12 steps, all checks met.
- "صمم ذراعًا روبوتية صغيرة بمدى 450 مم وحمولة 1 كغ": same design, 45 s; the sentences of the result are English.

| Asked for in the directive | Where it shows |
|---|---|
| research | step 1 in `steps.jpg`; only the own source library here, a literature search runs on wish |
| material, optimization, FEA | `steps.jpg`, `strength.jpg` (CalculiX; 8.7 % from the beam formula, because the bars have slots) |
| CAD | `arm.jpg`, joints can be moved |
| multibody torques | `motion.jpg` (MuJoCo; holding torque 0.03 % from the sum of the levers) |
| actuators, battery, controller, thermal | checks at the side of each picture, `steps.jpg` |
| body fit | step "Person beside it": reach and distance to keep; an estimate, no safety approval |
| FMEA, drawings, parts list, report | `steps.jpg`, `drawings.jpg`, `parts.jpg`; report and list can be saved |

Before: the answer was a strip inside the chat (`chat_answer.jpg`). Now "Open large" shows it over the whole window with
the checks beside it (`arm.jpg`, Arabic `ar_arm.jpg`).

Calculated and simulated, not built or measured. Prices, drives and battery are typical values, not a maker's data.
First independent review of 2026-12-27: 3/5. Fixed since: heat of gearbox and idle running, the distance for people
(payload, all axes together, and that the design has no device to stop the arm), the stop logic no longer counted as a check of
this arm (17 checks now), missing sizes in the drawings, more ways to ask. Six sizes were run again with all steps:

| Asked | Bars, mass, cost | Shoulder drive | Warmest housing | Sag / allowed | Checks |
|---|---|---|---|---|---|
| 450 mm, 1 kg, 1 s | 22 × 10 mm, 5.2 kg, 1424 USD | 42 mm, 120:1 | 50 °C | 0.82 / 0.9 mm | 17 of 17 |
| 300 mm, 5 kg, 1 s | 28 × 10 mm, 6.8 kg, 1598 USD | 57 mm, 120:1 | 60 °C | 0.57 / 0.6 mm | 17 of 17 |
| 600 mm, 3 kg, 1 s | 16 × 15 mm, 7.7 kg, 1714 USD | 57 mm, 120:1 | 69 °C | 8.59 / 15 mm | 17 of 17 |
| 600 mm, 3 kg, 0.6 s | 34 × 15 mm, 17.0 kg, 2397 USD | 100 mm, 50:1 | 73 °C | 1.07 / 1.2 mm | 17 of 17 |
| 900 mm, 0.2 kg, 1 s | 28 × 8 mm, 5.9 kg, 1498 USD | 36 mm, 120:1 | 67 °C | 1.71 / 1.8 mm | 17 of 17 |
| 900 mm, 5 kg, 1 s | 48 × 20 mm, 22.5 kg, 2823 USD | 100 mm, 80:1 | 71 °C | 1.67 / 1.8 mm | 17 of 17 |

Automated: `backend/tests/test_machine.py`. The second review gave 4/5: passed.
