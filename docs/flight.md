# Propulsion and flight (Directive #6, M1)

Calculators and a flight simulator. These are models, not flight tests.

- Package: `backend/src/vector/flight/` (pure; import-linter contract). Needs the backend
  `numerical` extra (NumPy, SciPy); without it the propeller and simulation tools report
  "unavailable" and the rest of VECTOR still starts.
- Tools: `flight.propeller`, `flight.hover`, `flight.turbojet`, `flight.brayton`, `flight.design`,
  `flight.simulate`, `flight.vtol`; Guardian capability `flight.model` (R0, bounded finite input,
  100 s limit on simulations, a non-finite result is an error).
- API: `POST /api/v1/flight/{propeller|hover|turbojet|brayton|design|simulate|vtol}` (token
  required).
- Chat: one-step requests whose numbers are all understood run without a model ("size a
  multirotor for a 100 kg payload with 8 rotors", "simulate a hexacopter with motor 3 failing at
  8 s"); anything else goes to the planner, which may use all seven tools.
- HUD: type "open flight" (Arabic: "افتح الطيران").

## Propeller: blade-element momentum theory

One residual in the inflow angle per blade element (after Ning 2013, doi 10.1002/we.1636, in the
propeller convention) with Prandtl tip and hub loss. The section is an *effective* airfoil fitted
per propeller family to UIUC wind-tunnel data (Brandt, Selig et al., UIUC Propeller Data Site).

The fit (`scripts/fit_propeller_sections.py`) uses APC Thin Electric 9×6, 10×5, 11×7, 11×10 and
14×12, and APC Slow Flyer 9×4.7, 10×7, 11×3.8 and 11×7. The table shows propellers the fit never
saw, with their *measured* blades and **every** UIUC run of each (one file, 9×4.5 at 6017 rpm, could not be
downloaded: the site returned an error page): mean absolute error over the
runs, and the worst single run. Points with CT ≤ 0.02 are left out, because a relative error means
nothing where the thrust crosses zero.

| Held-out propeller | runs (one static), rpm | forward flight CT / CP | static CT / CP | worst run CT / CP |
|---|---|---|---|---|
| APC Thin Electric 9×4.5 | 6, 4000-6900 | 3.6 / 3.1 % | 1.0 / 4.0 % | 4.6 / 4.0 % |
| APC Thin Electric 10×7 | 8, 4000-6500 | 6.6 / 5.2 % | 1.7 / 6.1 % | 8.2 / 7.3 % |
| APC Thin Electric 11×5.5 | 7, 3000-6000 | 5.4 / 4.4 % | 4.2 / 4.4 % | 7.0 / 6.6 % |
| APC Thin Electric 11×8 | 8, 3000-6000 | 6.2 / 4.8 % | 2.6 / 5.0 % | 8.7 / 5.8 % |
| APC Thin Electric 11×8.5 | 8, 3000-6000 | 5.0 / 4.7 % | 7.5 / 4.7 % | 7.6 / 5.9 % |
| APC Thin Electric 17×12 | 8, 2000-3400 | 8.2 / 6.3 % | 8.3 / 10.2 % | **10.7 / 10.2 %** |
| APC Thin Electric 19×12 | 7, 1500-3000 | **25.9 / 23.6 %** | 10.3 / 11.4 % | 31.9 / 29.6 % |
| APC Slow Flyer 9×6 | 8, 4000-6500 | **22.9 / 20.2 %** | 3.8 / 5.4 % | 34.1 / 28.9 % |
| APC Slow Flyer 10×4.7 | 8, 4000-6500 | **21.5 / 19.3 %** | 7.2 / 7.8 % | 31.5 / 25.9 % |
| APC Slow Flyer 11×4.7 | 7, 3000-6000 | **19.7 / 17.8 %** | 8.2 / 8.2 % | 25.3 / 23.0 % |

- The 10 % target is met, as the mean per propeller, on six of the seven held-out thin-electric
  propellers (9-17 in). Three of the 45 runs of those six, all on the 17×12, are slightly above it.
- It is **not** met on the 19×12, nor for slow-flyer propellers in forward flight. Their static
  thrust and power are within 10 %.
- From diameter and pitch alone the tool assumes a constant-pitch twist and a typical chord. The
  runs of the tested thin-electric propellers (9-17 in) are then off by 2-30 %, so the HUD says
  "5-30 %" for them. Measured stations can be pasted into the HUD (three columns, as in a UIUC
  geometry file) or sent through the API or the planner.
- Outside two blades, 9-17 in, pitch/diameter 0.45-0.8 and 2000-7000 rpm the tool answers
  "outside the validated range". The model is incompressible; tip speeds above 250 m/s are refused.

## Hover, ducted fan, turbojet, gas turbine

- Hover: momentum theory, `P = T^1.5 / sqrt(2 ρ A)` divided by a figure of merit; ducted fans use
  the expansion ratio σ, `P = T^1.5 / sqrt(4 σ ρ A)`. Checked by hand (100 N on 1 m: 720.9 W), by
  mass-flow and energy balance, and against the equal-power ratio (2σ)^(1/3) in Pereira (2008).
- Turbojet: single spool, constant gas properties, fully expanded nozzle. With ideal components
  and negligible fuel mass its efficiency equals 1 − PR^(−(γ−1)/γ).
- Shaft gas turbine: cold-air Brayton cycle with component efficiencies and a regenerator. The
  Çengel & Boles case (PR 8, 300/1300 K) gives 44.8 %; the book's variable-specific-heat tables
  give 42.6 %. With 80 % and 85 % component efficiencies it matches the hand calculation.

## Multirotor simulation

Six degrees of freedom, quaternion attitude, 4 to 16 rotors, 0.3 to 2000 kg.

- **Actuators**: first-order motors with a current limit; the battery sags, and its power limit
  slows the rotors instead of giving free power.
- **Estimation**: a 15-state error-state Kalman filter (position, velocity, attitude, gyro and
  accelerometer bias) on noisy IMU, GNSS, barometer and magnetometer. Both controllers fly on it.
- **Control**: cascaded PID with a geometric attitude loop, or LQR with integral action. Tilt is
  limited to 35°. The reference is a critically damped filter, so it never overshoots; the
  vehicle passes the target by at most 6 % in the tests. Gains scale with motor lag, so the
  same design flies at 1.5 kg and at 200 kg.
- **Disturbances**: steady wind, Gauss-Markov turbulence, a 1-cosine gust. Deviation and recovery
  are measured only until the next waypoint or event.
- **Motor failure**: the controller is told of the failure at once (perfect detection), then
  re-allocates by bounded least squares. A hexarotor keeps position with any one motor out; with
  the PPNNPN layout it also keeps heading for motors 1-4. That agrees with Du et al. (2015, doi
  10.2514/1.G000731). A quadrotor crashes: reduced-attitude recovery is not implemented.
- "In control" is reported only when the run ends upright, near its target and never tumbled.
- Not modelled: ground effect, rotor-rotor interaction, blade flapping, vortex-ring state. A run
  ends at ground contact.

## Lift-plus-cruise VTOL

Lift rotors, a pusher and a wing (finite-wing lift slope, stall blending to a flat plate) in one
6-DoF simulation: climb, transition, cruise, braking, landing. The controller uses the true state.
Cruise power agrees with the closed form within 3 % (12 kg: 410 against 400 W).

## Conceptual design, including human-carrying sizes

`flight.design` closes the mass loop for any payload up to 2000 kg and returns the mass budget,
hover power and battery, downwash and tip speed, arm stress, deflection and first bending mode,
attitude phase and delay margins, how many single and double motor failures keep hover, an FMEA
and a nine-step test plan (bench, proof load, tethered, ballast, then a person). The HUD button
"Fly this design" sends the sized craft to the simulator.

This is a conceptual study. Material strengths, mass fractions and failure rates are assumed and
labelled; it is not an approval to fly.

Evidence: `docs/verification/d6/m1/`; tests: `backend/tests/test_flight.py`.
