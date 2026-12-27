# Final integration test: a small robot arm from one chat message (Directive #4)

Generic test machine. Asked in the HUD of try mode on 2026-12-27, nothing prepared or clicked in between:

- "design a small robot arm with 450 mm reach for a 1 kg payload": answer after 45 to 53 s (four runs), 12 steps, all 18 checks met.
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
Automated: `backend/tests/test_machine.py` (28 passed). The independent review is open.
