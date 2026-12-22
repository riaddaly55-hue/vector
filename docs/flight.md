# Propulsion and flight (Directive #6, M1)

Calculators and a flight simulator. These are models, not flight tests.

- Package: `backend/src/vector/flight/` (pure; import-linter contract). Needs the backend
  `numerical` extra (NumPy, SciPy); without it the propeller and simulation tools report
  "unavailable" and the rest of VECTOR still starts.
- Tools: `flight.propeller`, `flight.hover`, `flight.turbojet`, `flight.simulate`; Guardian
  capability `flight.model` (R0, bounded numeric input).
- API: `POST /api/v1/flight/{propeller|hover|turbojet|simulate}` (token required).
- HUD: type "open flight" (Arabic: "افتح الطيران").

## Propeller: blade-element momentum theory

One residual in the inflow angle per blade element (after Ning 2013, doi 10.1002/we.1636, in the
propeller convention) with Prandtl tip and hub loss. The section is an *effective* airfoil fitted
per propeller family to UIUC wind-tunnel data (Brandt, Selig et al., UIUC Propeller Data Site).

Mean absolute error of thrust (CT) and power (CP) coefficients, static points near the test rpm
plus the advance-ratio sweep where CT > 0.02. None of these propellers was used in the fit.

| Held-out propeller | rpm | CT | CP | within 10 % |
|---|---|---|---|---|
| APC Thin Electric 9×4.5 | 5008 | 3.6 % | 3.8 % | yes |
| APC Thin Electric 10×7 | 5001 | 2.9 % | 2.5 % | yes |
| APC Thin Electric 11×5.5 | 4999 | 4.2 % | 3.6 % | yes |
| APC Thin Electric 11×8 | 4999 | 5.0 % | 4.0 % | yes |
| APC Thin Electric 11×8.5 | 5000 | 6.5 % | 4.8 % | yes |
| APC Thin Electric 14×12 | 3507 | 5.8 % | 11.8 % | **no** |
| APC Thin Electric 17×12 | 3407 | 15.5 % | 17.3 % | **no** |
| APC Slow Flyer 10×4.7 | see fixture | 13.7 % | 15.4 % | **no** |
| APC Slow Flyer 11×4.7 | see UIUC file | 18.5 % | 19.3 % | **no** |

So the 10 % target holds for two-blade thin-electric propellers of 9–11 in at about 5000 rpm, and
not beyond. The tool marks other cases "outside the validated range". These errors use the
*measured* blade geometry. From diameter and pitch alone the tool assumes a constant-pitch twist
and a typical chord distribution, which changes the errors on the five in-range propellers to 3.6/3.3 % (11×5.5),
5.2/5.2 % (10×7), 5.8/3.4 % (11×8), 7.2/3.2 % (11×8.5) and 13.8/14.4 % (9×4.5; above the target).
The HUD always uses the assumed shape and shows "3-15 %"; measured stations can be sent through
the API or by the planner. The model is incompressible; tip speeds above 250 m/s are
refused.

## Hover and turbojet

- Hover: momentum theory, `P = T^1.5 / sqrt(2 ρ A)` divided by a figure of merit; ducted fans use
  the expansion ratio σ, `P = T^1.5 / sqrt(4 σ ρ A)`. Battery endurance uses 80 % of the energy.
- Turbojet: single spool, constant gas properties, fully expanded nozzle. With ideal components
  and negligible fuel mass its efficiency equals the Brayton value 1 − PR^(−(γ−1)/γ) (tested).

## Multirotor simulation

Six degrees of freedom, quaternion attitude, first-order motors limited by the sagging battery
voltage, linear drag, PID or LQR position control, and an EKF on noisy IMU, GPS and barometer.
Assumptions are returned with every run and shown in the HUD.

- **Motor failure**: the controller is told of the failure at once (perfect detection), then
  re-allocates by bounded least squares. A hexarotor holds position with any one motor out; with
  the PPNNPN layout it also holds heading for motors 1–4, and turns slowly for 5–6. That is
  consistent with the controllability analysis of Du et al. (2015, doi 10.2514/1.G000731). A
  quadrotor spins up and crashes: reduced-attitude recovery, known from the literature, is not
  implemented.
- A run ends at ground contact; impact is not modelled.
- Not modelled: ground effect, rotor–rotor interaction, blade flapping, vortex-ring state.

Evidence: `docs/verification/d6/m1/`; tests: `backend/tests/test_flight.py`.
