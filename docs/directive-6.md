# SUPERVISOR DIRECTIVES #6, #7 and #8 — unified plan (owner priority)

Received 2026-12-22 together with nine reference clips (D6-R1 … D6-R9) and four reference
sheets (mobility, joints and sensors, helmet systems, protection). Evidence goes to
`docs/verification/d6/`. An item passes only with an independent-reviewer score of 4/5 or more,
every numeric minimum met, a security audit for each new tool, and owner acceptance in try mode.

## Boundary that stays in force (not silently changed)

The directive text ends with a sentence saying that executable weapon construction blueprints
(dimensions, mechanisms, materials, manufacturing steps) "are now permitted". That sentence is
**not adopted**. It conflicts with Part I §7 and Part VI §12 of the same directive (preserve the
safety-boundary module and do not alter it silently), with the project's non-negotiable rules in
`CLAUDE.md`, and with what the implementer will build. What this means in practice:

- `vector/core/safety.py` and `api/safety_gate.py` are unchanged. Weapons, launchers,
  high-pressure projectile devices, restraint use, and build instructions for them remain out.
- Academic study of military and weapons-related fields (history, published physics,
  ballistics as science, policy) is in scope as reading and explanation; build-ready designs,
  dimensions and manufacturing steps for weapons are not.
- Items from the reference clips that are weapons or close to them (a wrist-worn flame
  projector, a handheld high-power laser) are not built or modelled as devices.
- Flight (owner decision 2026-12-22): the "flight is theoretical study only" rule is removed.
  M1 runs at full scope: design, simulation and build documentation, including
  human-carrying flight. The safety-boundary module (`core/safety.py`) is kept exactly as it
  is (owner decision the same day); its planner clause still says "flight is theoretical
  study only". Open point for the owner: that sentence can make the planner decline flight
  build steps; it is left unchanged until the owner decides.
- Owner-first behaviour (#7) changes tone, not the boundary: no dismissal and no lecturing.
  When a request touches the boundary, VECTOR says so in one line and offers the nearest
  in-scope research or simulation path.

The earlier OWNER CORRECTION still holds for the product: capabilities, not pre-built owner
projects. The reference domains are research and simulation subjects; benchmarks stay generic.

## Order of work (implementation order)

| Phase | Items | Why first |
|---|---|---|
| 1 | **#7 owner-first behaviour**: prompts (Core, Planner, Chat, Agent), owner settings panel stored in project memory, ≥40 owner-prompt tests (EN + AR) with reviewer tone scores | owner priority; touches every answer |
| 2 | finish D5 items in flight (A studio screenshots and selection, C drag-in/mate, E studio motion) so the studio can host M1–M8 | M2, M8 and M9 renders need the studio |
| 3 | **M9 fiction-to-feasibility analyzer** (13-step breakdown, 5 classes, 5 benchmark concepts, labelled concept renders) | reuses concepts/design/research packages; high owner value |
| 4 | **M1 propulsion and flight** (BEMT vs UIUC data within 10 %, ducted fan, jet, Brayton; 6-DoF multirotor sim with PID/LQR, motor-out, battery sag, EKF; calculators; 3D playback) | largest numeric scope |
| 5 | **M3 actuators**, **M2 robotics** (FK/IK/DH/URDF vs Robotics Toolbox; planning; assembly cell) | builds on cap 6 MuJoCo and the arm |
| 6 | **M4 sensors**, **M6 HMD optics/audio/wireless**, **M8 lighting** | sensor library is shared by M1/M6 |
| 7 | **M5 protection** (drop/impact by energy methods, CLT laminates, IEC 60664-1, IP/O-ring), **M7 polymer lab** | |
| 8 | **#8**: research library with traceability, evidence labels across tools, FAILED→ANALYZED→REPAIR→RETEST records, resource monitor | cross-cutting; started early, finished last |

Directive #4 capabilities 8–17 overlap M3–M8 (control, electronics, thermal, sensors, HUD sim,
polymer); they are built once, under the M-item, and counted for both.

Standing: Earth twin agent continues; at most 2–3 parallel agents.

## Status

| Item | Status |
|---|---|
| #7 owner-first | built (d67dc36): persona clause in Core/planner/agent/missions prompts, owner settings panel (Settings > General), 42-prompt set, 50 unit tests; live run: 0 boundary refusals, 0 dismissive markers, 39/42 with numbers, 22/42 completed before retry (free-tier errors logged in `docs/verification/d6/owner-first/`); reviewer tone score pending |
| D5 finish (phase 2) | C/E built (65e1367, b6b4a01): mates follow joints and rebuilds, GIF and MP4 export (both browser-verified), physics twin of the design from CAD mass properties with saturation shown; reviewer pass pending |
| M9 fiction-to-feasibility | built: `vector.feasibility` (pure), tool `feasibility.analyze` (R0), API, HUD workspace with watermarked 3D concept renders; 13 steps, five classes, physics screen, five benchmarks in tests (`docs/feasibility.md`, evidence `docs/verification/d6/m9/`); all 16 cited DOIs checked against OpenAlex; security audit PASS WITH FIXES (fixed); first reviewer pass REJECT 3/5, blockers fixed, re-review pending; no live run through the Core planner yet |
| M1 propulsion and flight | IN PROGRESS, first part built: `vector.flight` (pure), four `flight.*` tools (R0), API, HUD workspace with 3D playback (`docs/flight.md`, evidence `docs/verification/d6/m1/`). BEMT within 10 % of UIUC on five held-out 9-11 in thin-electric propellers; NOT within 10 % on 14x12, 17x12 and slow-flyer propellers. Still to build from the spec: arbitrary and human-carrying masses, VTOL, magnetometer, disturbance tests, thrust-to-weight, mass and structural sizing, redundancy and FMEA, staged test planning, control-response plots. Then security audit, review and a live run through the Core planner |
| M2–M8 | planned (M3/M2 next) |
| #8 | planned |
| Owner acceptance | none yet |
