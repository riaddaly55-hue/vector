# M8 lighting: evidence

HUD in try mode, 2026-12-23, driven by Playwright with headless Chromium at 1600×900 (software rendering, hence the
low frame rate in the studio pictures). Everything is computed; no lamp was measured. Before this work the HUD had no
lighting workspace and the studio had one fixed studio light.

| File | Shows |
|---|---|
| `studio_before.jpg` → `studio_lamp.jpg` | The robot arm in the fixed studio light, then lit by the lamp calculated in the light lab (1663 lm, 4000 K, 60°, 1540 cd: 2406 lx at 0.8 m in both). |
| `studio_two.jpg`, `studio_panel.jpg` | A 6500 K and a 2400 K spot together; a square light panel. |
| `studio_glow.jpg` | A bearing ring of the arm glowing with 100 lm at 3000 K and lighting the base. |
| `lamp.jpg`, `led.jpg` | Whole lamp with its power flow; choice of LEDs (taken with 17; there are 22 now). |
| `driver.jpg`, `driver_boost.jpg`, `cooling.jpg` | Buck and boost driver simulated in time; heat sink with the best number of fins. |
| `diffuser.jpg`, `plate.jpg`, `plate_even.jpg`, `pipe.jpg` | Light before and after a diffuser; edge-lit plate with graded (82 %) and even dots (35 %); rays in a bent pipe. |
| `room.jpg` | Lux map of an office: 460 lx, so the 500 lx of EN 12464-1 are not met. |
| `ar_lamp.jpg`, `ar_room.jpg` | The same in Arabic (the calculation text is English). |
| `chat_room.jpg`, `chat_ar.jpg` | A room and an LED question in chat, read by rules. |

Methods, checks and limits: [`docs/lighting.md`](../../../lighting.md).

Times in process while a test suite was loading the machine (4 cores, `NUMBA_DISABLE_JIT=1`):

| Tool | Default input | Slowest input tried | Limit |
|---|---|---|---|
| diffuser | 6.6 s | 11.8 s | 45 s |
| plate | 3.5 s | 25.9 s | 45 s |
| driver | 0.4 s | 3.5 s | 30 s |
| pipe | 0.7 s | not measured here (refused above 500 widths) | 45 s |
| room | 0.2 s | 0.4 s | 45 s |
| cooling | 0.2 s | 0.1 s | 30 s |
| led, lamp | < 0.1 s | | 15 s |

## First independent review: 3/5, fixed

It found LEDs giving more light than their power allows at small currents, a different beam in the studio than in the
light lab (28 % more lux), a light pipe traced in two dimensions, and too much light from narrow spots in large rooms.
Each fix has a test. The second review gave PASS, 4/5. Its finding of 5 to 6 % too much light in two rooms came
from the strip along the walls being rounded to whole squares; three rooms now agree with a separate ray trace within
0.5 %. `cooling.jpg`, `chat_room.jpg` and `ar_lamp.jpg` show the first version. The security audit passed with low risk; its input fixes are in.

Found and fixed while making this evidence: coloured LEDs were refused for having no colour temperature; an Arabic
question that begins with "which" was sent to the model instead of the calculation; a clear sheet had a wrong haze.
