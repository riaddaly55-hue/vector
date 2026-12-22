# Directive #4, capability 6 — multibody motion (MuJoCo)

Tool `forge.multibody` 0.1.0 (Guardian `forge.compute`, risk R0). It runs as the fixed operation
`multibody.run` in the sandboxed forge worker (network namespace, rlimits, audit hook, timeout
150 s).

Code:
- `backend/src/vector/forge/multibody.py`: specs, the MJCF builder, closed-form references.
- `backend/src/vector/forge/ops/multibody.py`: the simulation, statics and benchmarks.

Tests:
- `backend/tests/test_forge_multibody.py` (12);
- routing in `tests/test_core_engines.py` (12 positive and 16 negative cases);
- the REST route in `tests/test_forge_api.py`.

The live digital twin built on the same model is documented in `docs/twin-api.md`.

**Scope (owner correction):** generic textbook mechanisms only (pendulum, double pendulum,
slider-crank, the generic robot-arm and two-bar-linkage CAD templates). No project presets.

## What it does

| `kind` / `analysis` | Input | Output |
|---|---|---|
| `benchmark` | `pendulum`, `double_pendulum`, `slider_crank`, `arm_statics` | Run against an independent reference, with checks and a verdict |
| `model` + `simulate` / `statics` / `export` | `ModelSpec`: ≤ 40 bodies (hinge or slide joints with limits, capsule/sphere/box/cylinder geoms, optional explicit inertia), ≤ 40 actuators (motor, position or velocity servo), ≤ 8 loop closures | Trajectory (series and ≤ 1200 animation frames), holding torques, or the MJCF (`model.xml` artifact) |
| `assembly` + the same analyses | A CAD template (`robot_arm`, `two_bar_linkage`) or an assembly spec, pose, servo gains | The CAD parts become bodies with OpenCascade's mass, centre of mass and full inertia tensor; joints become hinges or slides; servos are `servo_<joint>` |

Keyframed controls are linear or step. Simulations check that the state stays finite, and that
energy is conserved when the model has no damping, actuators or contacts.

**Safety:** MJCF is generated only by `ElementTree` from the validated spec. Raw XML, file
includes, meshes and plugins are never accepted. The step budget (≤ 2 × 10⁶ steps, ≤ 60 s
simulated) is checked before the run.

## Benchmarks against independent references

Fresh in-process run, 2026-12-22, MuJoCo 4.2.0. The same checks run in the test suite.

### 1. Simple pendulum, L = 1 m, g = 9.81 m/s²

- **Model:** RK4, 20 000 steps per period, 4 periods simulated.
- **Period measurement:** downward zero crossings with cubic Hermite interpolation; the result is
  the mean of 3 periods.
- **Independent references:**
  - the small-angle period 2π√(L/g);
  - the exact period 4√(L/g)·K(sin θ₀/2), with K from the arithmetic-geometric mean (checked
    against `scipy.special.ellipk` in the tests).

| θ₀ | MuJoCo | Exact (elliptic) | Diff. | 2π√(L/g) | MuJoCo vs small-angle |
|---|---|---|---|---|---|
| 2° | 2.006219463 s | 2.006219462 s | +5.0e-08 % (tol 0.01 %) | 2.006066681 s | +0.0076 % (tol 0.1 %) |
| 120° | 2.754089830 s | 2.754089829 s | +5.0e-08 % (tol 0.01 %) | — | small-angle is 37.3 % short, as expected |

At 2° the small-angle formula itself is 0.0076 % short of the exact period, and MuJoCo reproduces
that difference. Run time 1.0 s.

### 2. Double pendulum (chaotic)

- **Setup:** m₁ = m₂ = 1 kg, l₁ = l₂ = 1 m, φ₀ = (120°, −10°), no damping, RK4 with dt = 1e-4 s,
  20 s simulated.
- **Energy:** max |E − E₀| / 29.43 J = **5.518e-10** with MuJoCo's own energy and **2.179e-09**
  with the closed-form energy from the joint states (tolerance 1e-6).
- **Short horizon vs an independent solve:** the closed-form Lagrangian equations integrated by
  SciPy `solve_ivp` (DOP853, rtol = atol = 1e-12). Max angle deviation over the first 5 s:
  **5.831e-08 rad** (tolerance 1e-4 rad).
- **Sensitivity:** two starts 1e-9 rad apart separate to 0.271 rad (growth 2.7 × 10⁸). The
  Lyapunov estimate is 0.887 /s and the predictability horizon is about 19.0 s. The regime is
  labelled **chaotic**, so a long-horizon trajectory is not presented as a verifiable prediction.
  Over a short run (3 s, the HUD fixture) no exponential separation is seen yet, and the engine
  labels that run "regular".
- Run time 3.1 s.

### 3. Slider-crank, crank 50 mm, rod 200 mm, 120 rpm

- **Model:** the crank is driven by a velocity servo, starting at 90° with consistent initial
  velocities. The loop is closed by a connect constraint (time constant 0.4 ms). Gravity off,
  RK4 with dt = 1e-4 s, 2.25 revolutions, 1000 samples.
- **Independent reference:** closed-form kinematics x = r cos θ + √(l² − r² sin² θ), and its
  derivative for the velocity, evaluated at the simulated crank angle.

| Quantity | Max error | Tolerance |
|---|---|---|
| Piston position | **0.0002637 mm** | 1e-4 × stroke = 0.01 mm |
| Piston velocity | **2.609e-05 m/s** | 1e-3 × peak 0.7854 m/s |

Run time 0.1 s.

### 4. Robot-arm template, gravity holding torques

- **Model:** the generic robot-arm CAD template (5 parts, steel base, Al 6061-T6 links) exported
  to MJCF with OpenCascade's masses, centres of mass and inertia tensors.
- **MuJoCo torque:** the bias force at rest (`qfrc_bias` at zero velocity).
- **Independent reference:** hand statics τ = Σ m g x over the CAD masses beyond each joint, with
  x the lever arm along ẑ × axis. It is computed separately from MuJoCo, from the CAD engine's
  part properties.
- **Comparison:** 12 joint torques at 4 poses; max |τ_MuJoCo − Σ m g x| / max(1 N·m, |τ|) =
  **2.36e-13** (tolerance 1e-6).
- **Example:** upper_arm at pose (turret 0°, upper_arm 90°, forearm 0°): −1.066227460 N·m both
  ways.
- **Mass:** model mass 3.92885756 kg = CAD mass 3.92885756 kg (relative difference 1.3e-12,
  from 12-digit formatting).
- The test suite also checks a two-link arm against an explicit hand calculation:
  - τ₁ = −(1·g·0.25 + 2·g·0.7);
  - τ₂ = −2·g·0.2.
- Run time 2.2 s.

### 5. Assembly simulation (robot arm, servos)

- **Setup:** position servos at kp 200 N·m/rad and kv 5 N·m·s/rad, keyframed targets.
- **Result:** the arm ends at turret 90.0° and upper_arm 80.28° for a target of 80°. The 0.28°
  shortfall is the expected steady-state sag of a pure P servo under gravity (τ/kp).
- **Checks:** finite state; the frames are the engine's own poses.
- This is a behavioural check, not a closed-form benchmark.

## Chat, planner and HUD

- **Chat** (EN and AR) routes machine motion requests only.
  - Examples: "simulate a slider-crank mechanism", "double pendulum motion for 10 s", "pendulum
    1.5 m period at 30°", "robot arm holding torques", "simulate the robot arm in MuJoCo".
  - Body-model, FEA, CAD-only and "explain…" wording is kept out (negative tests).
- **Planner:** `forge.multibody` is on the planner allowlist, with result shapes and an example.
- **HUD:**
  - "View motion (MuJoCo)" on chat results and plan steps.
  - The Preview card "Multibody motion and digital twin" runs the four benchmarks and the
    robot-arm motion, and opens the twin panel.
  - The view plays the trajectory from the engine's frames (geoms posed by MuJoCo's positions and
    quaternions), with a scrubber, a series chart, checks, period and torque tables, and the
    reference. Gold and orange on black.
- **REST:** `POST /api/v1/forge/multibody`; `GET /forge/status` reports `multibody_available`.

## Not done / limits

- The twin and the views draw a 2D projection (the plane of motion), not a 3D render. The 3D
  studio viewer belongs to the D5 track.
- Contacts are off by default, so there is no contact benchmark yet.
- MP4/GIF export of motion is not done (D5 item E).
- The twin runs the four presets or a `ModelSpec`. An arbitrary user assembly reaches the twin
  only through a `ModelSpec` from `forge.multibody` export.
