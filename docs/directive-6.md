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
| D5 finish (phase 2) | A, C and E built. Reviewed 3/5 each at fcf9f59; findings fixed and measured again: rebuild 3.1 to 3.2 s on successive edits (limit 5 s), parts dragged in mate and survive rebuilds, the twin follows the study. Evidence `docs/verification/d5/studio-ace/` (fourth capture). Reviews: C 4/5 PASS, E 4/5 PASS, A 3/5: the blocker (chat edits started from the defaults) is fixed, re-review running |
| M9 fiction-to-feasibility | built: `vector.feasibility` (pure), tool `feasibility.analyze` (R0), API, HUD workspace with watermarked 3D concept renders; 13 steps, five classes, physics screen, five benchmarks in tests (`docs/feasibility.md`, evidence `docs/verification/d6/m9/`); all 45 cited DOIs checked against OpenAlex (`doi_check.md`); security audit PASS WITH FIXES (fixed); fifth independent review PASS 4/5; one-step chat requests work (live, by rules); no multi-step planner run recorded yet |
| M1 propulsion and flight | built: `vector.flight` (pure), seven `flight.*` tools (R0), API, HUD workspace with 3D playback, chat in EN and AR (`docs/flight.md`, evidence `docs/verification/d6/m1/`). BEMT within 10 % of UIUC (mean per propeller) on six of seven held-out thin-electric propellers; NOT on the 19x12, nor on slow-flyer propellers in forward flight. Security audit PASS WITH FIXES (fixed); independent review PASS 4/5 at 4f6dfa3; owner acceptance open |
| M3 actuators | built: `vector.actuators` (pure), `actuator.*` tools (R0), API, HUD workspace with 3D models, chat in EN and AR (`docs/actuators.md`, evidence `docs/verification/d6/m3/`). Security audit PASS WITH FIXES (fixed); independent review PASS 4/5 |
| M2 robotics | built: `vector.robotics` (pure), five `robot.*` tools (R0), API, HUD workspace with 3D assembly cells, chat in EN and AR (`docs/robotics.md`, evidence `docs/verification/d6/m2/`). Kinematics equal to the Robotics Toolbox 1.4.4 within 1e-9 (Stanford arm with a₃ = 0); security audit PASS; independent review PASS 4/5 |
| M4 sensors | built: `vector.sensors` (pure), thirteen `sensor.*` tools (R0), 48 library parts, API, HUD workspace with 3D views and charts, chat in EN and AR (`docs/sensors.md`, evidence `docs/verification/d6/m4/`). First review 3/5; its five errors and the four of the second are fixed; third review: PASS, 4/5 |
| M6 headset | built: `vector.headset` and `headset.*` (nine tools; ray tracing with Optiland in the forge worker), API, HUD headset lab, chat rules in EN and AR (`docs/headset.md`, evidence `docs/verification/d6/m6/`). Security audit PASS (low risk); second independent review PASS 4/5. Open: no renderer for a real headset, readings typed in |
| M8 lighting | built: `vector.lighting` (pure), eight `light.*` tools (R0), API, HUD light lab, lamps and glowing parts in real units in the 3D studio, chat rules in EN and AR (`docs/lighting.md`, evidence `docs/verification/d6/m8/`). Security audit passed (low risk). First review 3/5; its four errors are fixed; second review: PASS, 4/5 |
| M5 protection | built: `vector.protection` (pure), ten `protect.*` tools (R0), API, HUD protection lab with drawings and animation, chat rules in EN and AR (`docs/protection.md`, evidence `docs/verification/d6/m5/`). Security audit PASS WITH FIXES (fixed); first three reviews 3/5, their errors are fixed; fourth review: PASS, 4/5 |
| M7 materials tests | built: `vector.testlab` (pure), twelve `testlab.*` tools (R0), API, HUD materials test lab with CSV files, chat rules in EN and AR for pasted tables (`docs/testlab.md`, evidence `docs/verification/d6/m7/`). Security audit done and fixed; audit passed; third review 4/5, pass; owner acceptance open |
| #8 research and virtual experiments | built: `vector.inquiry` (pure), seven `lab.*` tools (R0, writing records R1), API with background jobs, HUD virtual laboratory, chat rules in EN and AR (`docs/lab.md`, evidence `docs/verification/d6/d8/`). 27 of 27 reference cases within tolerance, two of them against a measurement. Audit passed after fixes; eighth independent review **4/5, passed** (the seven before: 2 to 3.5), its small fixes made; owner acceptance open |
| Owner acceptance | none yet |
