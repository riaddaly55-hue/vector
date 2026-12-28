# M1 propulsion and flight: evidence

Simulations and calculations, not flight tests. Methods, accuracy and limits: `docs/flight.md`.
Captured at commit 1e929d4 from the try server with a headless browser.

| File | Shows |
|---|---|
| `before.jpg` | the HUD before the workspace opens |
| `quad_tour.jpg`, `quad_follow.jpg` | quadrotor, PID on the EKF estimate; overview and follow camera |
| `quad_motor_out.jpg` | motor 1 fails at 10 s; the quadrotor hits the ground at 14.3 s |
| `hex_motor_out.jpg` | hexarotor (PPNNPN), LQR, the same failure and then a gust; it stays in control |
| `design.jpg`, `design_plan.jpg` | conceptual design for a 100 kg payload; FMEA and test plan |
| `design_flight.jpg`, `design_follow.jpg`, `design_gust.jpg` | that 205 kg design flown with a motor out and a gust |
| `vtol_cruise.jpg`, `vtol_climb.jpg` | 12 kg lift-plus-cruise VTOL mission |
| `propeller.jpg`, `hover.jpg`, `turbojet.jpg`, `brayton.jpg` | the calculators |
| `hud_run.txt` | the text of every HUD run |
| `chat_run.txt` | the same engines reached from the HUD chat, in English and Arabic |

## Results (single runs, fixed noise seed)

| Run | Result |
|---|---|
| Quadrotor tour | final error 0.08 m, maximum tilt 13° |
| Quadrotor, one motor out | crashes, as expected without reduced-attitude control |
| Hexarotor, one motor out, gust | 0.16 m and 0.32 m deviation |
| 100 kg payload design | 205 kg take-off, 26.1 kW hover; 8/8 single and 20/28 double failures keep hover |
| The design, motor out | 1.84 m deviation, back within 0.9 m after 5.0 s; gust 0.38 m |
| VTOL 12 kg, 500 m | completed in 67 s; height error 1.2 m, 2.1 m with a 5 m/s vertical gust |

## Against the directive's numeric targets

| Target | Status |
|---|---|
| Propeller BEMT within 10 % of UIUC data | met as the mean per propeller on 6 of 7 held-out thin-electric propellers; **not met** on the 19×12 or on slow-flyer propellers in forward flight (table in `docs/flight.md`) |
| Ducted fan and jet momentum against textbook cases | met (`test_rotor_momentum_theory_and_ducted_fan`, `test_static_thrust_of_a_duct_at_equal_power`) |
| Brayton cycle against a reference case | met (Çengel & Boles, PR 8: 44.8 % with constant specific heats) |

## Reviews

- Independent review at 0b24bc7: 3/5, rejected. Its blockers were fixed. Second review at 4f6dfa3: 4/5, passed.
- Security audit at fa4ddc3: pass with fixes. All six findings were fixed in 1e929d4: chat patterns
  that could stall the server, unrelated questions read as flight requests, "in control" reported
  with an empty battery or in mid-fall, gusts after the end of a run, tiny inputs, fixture terms.

## Changes after the independent review (4/5, pass with fixes)

- **Every published UIUC run.** 28 runs of the listed propellers were missing. They are added, and the table in `docs/flight.md` is recomputed: the thin-electric result holds (45 runs, three of them slightly above 10 %). One file (9×4.5 at 6017 rpm) could not be downloaded, because the site returned an error page each time.
- **Reaching the target is now checked.** A run that stays stable but ends far from its last waypoint says so, instead of only "stayed in control". The tolerance is 1 m or half the arm length, whichever is larger.
- **Blade stations in the HUD.** The propeller form takes pasted r/R, c/R and twist rows, so the validated mode no longer needs the API.
- **Small designs** show grams and watts instead of "0 kg" and "0.0 kW".
- **Arm tip deflection at limit load** is in the summary and the tiles.

The screenshots above are from before these changes.

A multi-step request planned by the model (size a multirotor, then fly it with a failed motor) is recorded in
[`live`](../live/README.md).
