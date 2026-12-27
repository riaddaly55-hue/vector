# #8 Virtual laboratory: evidence

HUD in try mode, 2026-12-23, driven by Playwright with headless Chromium at 1600×900. Before this work the HUD had no
place for experiments on a model of one's own and no record from question to report. Everything shown is simulated; nothing was measured.

| File | Shows |
|---|---|
| `lab.mp4` | 30 s: reaction, rotor, beam, then an investigation that fails, is explained, repaired and run again, and the reference cases. |
| `beam.jpg`, `ar_beam.jpg` | Two dimensions of a beam changed together; faded where the bend breaks its limit. The same in Arabic. |
| `spring.jpg` | One value changed, with the course in time for three of its settings. |
| `epidemic.jpg` | Which value matters, with 95 % ranges. |
| `reaction.jpg` | Best temperature of a reaction A → B → C, and the best value over the runs. |
| `heater.jpg` | Effect of scatter: how often a chip gets hotter than 85 °C, and against the value that rules it. |
| `gears.jpg` | Room before failure of a gear pair, on VECTOR's own gear calculation, with the way of the safety factor. The step in it is a threshold of the gear standard (load per width). |
| `rotor.jpg` | A small formula found for VECTOR's rotor calculation: power ∝ m^1.5 / D. |
| `whole.jpg` | An investigation from idea to report, checked against the beam formula of any strength of materials text, F·L³/3EI = 4.0635 mm, worked out by hand. That tests the calculation, not the physics. |
| `repair_1.jpg`, `repair.jpg`, `ar_investigations.jpg` | FAILED → ANALYZED → REPAIR → RETEST. The "published" 9 mm in this run is made up to force a failure. |
| `benchmarks.jpg`, `sources.jpg`, `fields.jpg` | Reference cases, source library, fields covered. |
| `background.jpg` | An experiment in the background and the state of the computer. |
| `chat_en.jpg`, `chat_bench.jpg`, `chat_ar.jpg` | Equations, reference cases and fields in chat, answered by rules. |

## Reference cases

| Case | Tool | VECTOR | Reference | Absolute error | Relative error | Allowed | Compared with | Source | What it does not show |
|---|---|---|---|---|---|---|---|---|---|
| Periodic orbit of a spacecraft between Earth and Moon: position after one period | `lab.model` | 0.993999 | 0.994 Earth-Moon distances | -1.4e-06 | -0.00014 % | ±0.1 % | published value | Hairer, Nørsett and Wanner, Solving Ordinary Differential Equations I, section II.0 | circular restricted three-body problem: no Sun, no thrust |
| Thrust coefficient of a 10 × 7 inch propeller at rest, 4409 rpm | `flight.propeller` | 0.10853 | 0.105 | 0.0035 | 3.4 % | ±10 % | measurement | Brandt and Selig, Propeller Performance Data at Low Reynolds Numbers, AIAA 2011-1255; UIUC Propeller Data Site, file apce_10x7_static | one propeller family; slow-flyer blades and the 19 × 12 are off by 20 % and more (docs/flight.md) |
| Power coefficient of the same propeller | `flight.propeller` | 0.05267 | 0.0533 | -0.00063 | -1.2 % | ±10 % | measurement | Brandt and Selig, Propeller Performance Data at Low Reynolds Numbers, AIAA 2011-1255; UIUC Propeller Data Site, file apce_10x7_static | as above |
| Efficiency of an ideal gas turbine cycle, pressure ratio 8 | `flight.brayton` | 0.447955 | 0.448 | -4.5e-05 | -0.01 % | ±0.5 % | published value | Çengel and Boles, Thermodynamics, simple ideal Brayton cycle with constant specific heats | cold air: with real specific heats the same cycle reaches 42.6 % |
| Boundary layer on a flat plate: stream function at η = 10 | `lab.model` | 8.27921 | 8.27921 | 2.3e-06 | 2.8e-05 % | ±0.05 % | published value | Howarth 1938; Schlichting, Boundary-Layer Theory (displacement 1.7208) | laminar flow without a pressure gradient |
| Three reactions with very different speeds: second substance after 40 s | `lab.model` | 9.18553e-06 | 9.1855e-06 | 3.5e-11 | 0.00038 % | ±0.1 % | published value | Robertson 1966; Hairer and Wanner, Solving Ordinary Differential Equations II, section IV.10 | constant temperature, ideal mixing |
| Share of a population that is infected in the end, R0 = 2 | `lab.model` | 0.796812 | 0.79681 | 2.2e-06 | 0.00027 % | ±0.05 % | closed form | Kermack and McKendrick 1927: r = 1 − exp(−R0·r) | even mixing, no births, no measures |
| Radioactive chain: second nuclide after 5 time units | `lab.model` | 0.655557 | 0.655557 | 7.7e-08 | 1.2e-05 % | ±0.01 % | closed form | Bateman 1910 | two members |
| Pendulum let go at 90°: speed after a quarter of its period | `lab.model` | -1.41421 | -1.41421 | 3.6e-08 | 2.5e-06 % | ±0.01 % | closed form | period 4·K(sin 45°) = 7.4163 (complete elliptic integral); energy gives √2 | no friction |
| Overshoot of a second-order system with damping 0.5 | `lab.model` | 1.16303 | 1.16303 | -7.3e-07 | -6.2e-05 % | ±0.01 % | closed form | Ogata, Modern Control Engineering: 1 + exp(−πζ/√(1−ζ²)) | linear system |
| Elliptic membrane, stress at point D | `forge.fea` | 92.6502 | 92.7 MPa | -0.05 | -0.054 % | ±3 % | published value | NAFEMS, The Standard NAFEMS Benchmarks, LE1 | linear elastic, small movement |
| Deflection of a cantilever with an end load | `science.simulate_structural` | -0.0166667 | -0.0166667 m | 3.3e-08 | 0.0002 % | ±0.01 % | closed form | F·L³/3EI, any strength of materials text | slender beam, no shear |
| Torque to raise 6.4 kN with a 32 × 4 mm two-start screw and collar | `actuator.lead_screw` | 26.177 | 26.18 N·m | -0.003 | -0.012 % | ±0.2 % | published value | Shigley's Mechanical Engineering Design, example 8-1 | friction must be known |
| Force of a 20 mm steel ball at 1 m/s on a steel plate 200 × 200 × 8 mm | `protect.strike` | 1378.2 | 1390 N | -12 | -0.85 % | ±5 % | published value | Karas 1939, as given in Goldsmith, Impact | elastic; read from a published curve, so the reference itself is only known to some % |
| Height of the hand of a Puma 560 in a given posture | `robot.kinematics` | 0.723575 | 0.723575 m | -1.9e-09 | -2.7e-07 % | ±0.001 % | published value | Corke, Robotics Toolbox for Python 1.4.4, run separately | rigid links |
| Resistance of a Pt100 at 100 °C | `sensor.environment` | 138.505 | 138.51 Ω | -0.005 | -0.0036 % | ±0.02 % | published value | IEC 60751, table for Pt100 | the ideal curve, not one sensor |
| Clearance for 230 V mains, category II, degree 2 | `protect.spacing` | 1.5 | 1.5 mm | 0 | 0 % | ±0.1 % | published value | IEC 60664-1, impulse 2500 V | basic insulation at sea level |
| Voltage of a type K thermocouple at 100 °C | `sensor.environment` | 4.09623 | 4.096 mV | 0.00023 | 0.0056 % | ±0.05 % | published value | NIST ITS-90 table, type K | the ideal curve |
| Loss of a 2.44 GHz link over 100 m of free space | `headset.radio` | 80.1956 | 80.196 dB | -0.0004 | -0.0005 % | ±0.05 % | closed form | Friis 1946: 20·log10(4πd/λ) | no ground, no walls |
| Light through a scattering sheet of optical depth 2 | `light.diffuser` | 0.657163 | 0.66096 | -0.0038 | -0.57 % | ±1.5 % | published value | van de Hulst, Multiple Light Scattering, table 35 | same index inside and outside; random rays, so it scatters by some 0.3 % |
| Heat index at 90 °F and 70 % humidity | `headset.surroundings` | 41.0677 | 41.1 °C | -0.032 | -0.079 % | ±1.5 % | published value | US National Weather Service heat index chart: 106 °F | in the shade, light wind, a person in light work |
| Two sleeping drugs: p value of the Welch test | `testlab.compare` | 0.0793941 | 0.07939 | 4.1e-06 | 0.0052 % | ±0.05 % | published value | Student 1908; help page of t.test in R | groups taken as independent |
| Plant yield under three treatments: F of the Welch analysis | `testlab.compare` | 5.18097 | 5.181 | -3e-05 | -0.00058 % | ±0.05 % | published value | Dobson 1983; PlantGrowth and oneway.test in R | normal scatter in each group |
| Pressure loss of a melt that follows Newton in a pipe | `lab.model` | 50.9296 | 50.9296 bar | -1.8e-05 | -3.6e-05 % | ±0.01 % | closed form | Hagen-Poiseuille | checks the equation solver, not a polymer |
| Hardening exponent read from a tensile curve with σ = 600·ε^0.2 | `testlab.tensile` | 0.2 | 0.2 | 0 | 0 % | ±2.5 % | closed form | Considère 1885: necking starts at ε = n | a curve without scatter |
| Effective temperature of the Earth | `earth.energy_balance` | 254.578 | 254.58 K | -0.0019 | -0.00075 % | ±0.05 % | closed form | Stefan-Boltzmann with 1361 W/m² and albedo 0.3 | one temperature for the whole planet |
| Forcing of twice the CO₂ | `earth.energy_balance` | 3.7083 | 3.708 W/m² | 0.0003 | 0.0081 % | ±0.1 % | published value | Myhre et al. 1998: 5.35·ln 2 | simplified expression; newer values are near 3.9 |

27 of 27 within their tolerance. Only two compare with a measurement; the others test the calculation, not the physics.
Relative error is the error divided by the reference. The cases run again from the tab "Reference cases" or with "run the benchmarks".

## Reviews

- Security audit (e3a575b): pass with fixes, no code execution, no tool with side effects reachable. Fixed with tests: the
  safety boundary did not cover the lab routes; a tainted investigation could search without asking again (this also
  applied to other tools that call tools); a reference invented by a model counted as validation; cancelling left the
  inner study running; an agent could write statements on the owner's measurements; images and links in the report;
  two background studies failed instead of waiting; stored size. One probe of the audit sent a harmless test query to OpenAlex.
- Independent review (1f6b932): **2/5, rejected**. The solver passed over short pulses, took largest values only from the points of the
  picture, lost very small quantities and filled in constants silently; a wrong "today's value"; "free in its whole range" after nine
  settings; a failure could be closed by a meaningless check. All fixed with tests that use closed forms (`tests/test_inquiry.py`,
  `tests/test_lab.py`), as was believed then.
- Second review (47fc32a): **3/5, rejected**. Most of it held, but: short events that depend on a state were still passed over, and a
  small seed that arrives late got a wrong size; on a border `>` counted as `>=`; chat read "for 5 ms" as t = 5; and a failed check could
  still be closed by a detour over a crash, a shifted reference, a renamed input or an unrelated model. Fixed.
- Third review (d284bca): **3/5, rejected**. All earlier cases right, but: of many short events that depend on a state only the first few
  counted (50 bumps gave the result of one); "room before failure" crashed whenever a value had no break; `c0` of the owner's own
  was read as the speed of light; a result that happens to equal an input could not be checked and the investigation was lost;
  "find the best" could end in a matrix error. Fixed, each with a test; a wrongly typed reference can now be corrected.

- Fourth review (3c436e5): **3/5, rejected**. The five cases of the third are right. New: a short event whose push and pull cancel (a magnet
  through a coil) was lost at coarse accuracy; the marks "corrected" and "fitted" could be shaken off by checking again or by a new
  name, and a state that never moves could be checked. Fixed, each with a test. While checking this we found one more ourselves: pulses
  given as a function of time and about 1/400 of the run long were missed at coarse accuracy; fixed, tested at ten widths from
  1/50,000 to 1/50. Fifth review (3c436e5 with fixes): **3.5/5, rejected**.
- Sixth review (0221241): **3/5, rejected**. The pulses of the fifth review are right. New: a pump that ejects half the time
  (`max(0, sin(2*pi*t/T))^2`, 100 beats) gave 2160 instead of 8000, and studies said nothing; over about 1000 smooth pulses
  gave a third too little. Fixed: the course found is checked against its own rates in `lab.model` and in every run of
  `lab.study`, followed again in shorter steps when they disagree, and refused when they still do. 66 cases (5 to 3000 beats,
  three periods, three tolerances) within 0.3 %, 270 random pulse sums within 0.2 %. Also fixed: a corner followed by a wide
  bell was refused. Seventh review: below.

## Seventh review (3.5 of 5) and what changed

Blocker: pulses were missed without a warning when a state starts at a large value (steel at 293.15 K, a full tank, a vessel at
101,325 Pa), because step size and check were measured against the size of the state. Both now use how far the state has moved.

| Case | Right | Before | Now (accuracy of studies) |
|---|---|---|---|
| Steel warmed by a pulsed current, 125 pulses | 0.2174 K | 0.1896 | 0.21739 |
| Tank of 5000 kg with 100 doses | 4 kg | 2.72 | 3.999 |
| Vessel at 101,325 Pa, 100 pulses | 75 Pa | 67.49 | 75.03 |
| The same, 20 pulses | 15 Pa | 13.50 | 15.004 |

False alarms on steep fronts (Van der Pol with μ = 1000 up to t = 3000, autocatalysis) are gone: the check now also looks where
the solver took its steps. Own trial: 259 random periodic models (6 pulse shapes, starts from 0 to −4 million, 3 to 400 periods, with
and without a leak) against direct sums: none wrong without a warning, 3 with one.

## Eighth review (74aab23): **4 of 5, approved with fixes, no blockers**

The reviewer ran 481 random periodic models of their own (starts from −4 million to 1 million): no silent error. Not rerun by them:
the full suite, HUD, chat, Arabic, sources and security (covered by earlier reviews and the audit). Their fixes, made afterwards:

| Finding | Now |
|---|---|
| Very stiff models that start in balance (`k = 1e6`, `A = B`) ran out of time | the solver's creeping is recognised and an implicit method (Radau) takes over; the check no longer takes rounding of a fast rate for an event. 5 cases at 2 accuracies: 0.01 to 2.1 s, errors at most 7e-6 (half of them did not finish in 8 s before) |
| "rises and falls" for a spread of solver noise | "does not change" below 3e-7 of the value |
| The time-out message did not help with one or two equations | names the fast rate as the likely reason |
| Limit of number precision not stated | stated in `docs/lab.md` |

After these changes: the reviewer's stiff cases again (117 runs: 116 right without a warning, 1 right with a needless warning),
169 new random periodic models (0 silent errors, 1 wrong with a warning), `test_inquiry.py` all passed.
