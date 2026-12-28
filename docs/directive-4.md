# SUPERVISOR DIRECTIVE #4 — engineering capability build

Owner order: VECTOR gets general engineering capabilities on the strongest open-source engines,
deeply integrated. Work continues until every capability passes acceptance. This page is the plan
and the status. Evidence goes to `docs/verification/`.

## Owner correction: capabilities only

VECTOR builds the **tools**, not the owner's projects. Nothing in the product starts or pre-builds
the suit, exoskeleton or web-shooter: the owner starts those projects himself with these tools.

- Demos, templates and tests use generic engineering benchmarks and textbook cases: hinge or
  linkage assembly, bracket, gearbox, unpressurized tank, robot arm, cantilever, heat sink, buck
  converter, DC motor speed control, double pendulum, RC circuits, NAFEMS-style FEA benchmarks,
  standard control examples.
- No "exoskeleton", "suit" or "web-shooter" templates, presets, projects or research reports.
- Capability 5 is a general body model (anthropometry, ranges of motion) with no design attached.
- Capability 13 is a generic wearable-device HUD simulation fed by capability 9 telemetry.
- Capability 14 is a general polymer, rheology and adhesion materials-science tool.
- Capability 15 ships an empty project system with one generic demo project.
- The final integration test uses a generic machine: a small robotic arm.
- The earlier Directive #3 step 5 (a suit power-budget showcase) is cancelled under this rule.
- Applied 2026-12-21: the knee-joint template was removed; `vector.forge.templates` now holds a
  generic two-bar linkage and a three-joint robot arm; material tags are generic ("soft-matter").

## Architecture (one pattern for every capability)

- **Package `vector.forge`** (engineering capability build), one module group per capability.
  It sits under `vector.reality` and above `vector.geometry` in the layer contract, so it can use
  geometry, design, engineering, simulation and scientific, and tools/Core can use it.
- **Solver worker.** Heavy libraries (OpenCascade via CadQuery, gmsh, MuJoCo) and solver binaries
  (CalculiX `ccx`, `ngspice`, PrusaSlicer) never load in the server process. Each job runs in
  `python -I -m vector.forge.worker` through the scientific `WorkerExecutor`:
  - empty environment, a fresh temporary working directory and its own process group;
  - wall-clock timeout, CPU and address-space limits;
  - a network namespace where the OS allows it;
  - file writes only inside the job directory;
  - child processes only for an allowlist of solver binaries, each with its own timeout;
  - only the fixed operations of the forge catalogue on validated JSON (never code from a
    request).
  Declared outputs (STEP, STL, 3MF, meshes, result fields, G-code) are copied into the
  artifact store (`<data>/artifacts/<job>/`) before the job directory is removed.
- **Tools.** Each capability adds `forge.*` tools with a Guardian capability and risk class:
  - R0 for pure computation in the worker;
  - fs.write-scoped writes for exports into the workspace;
  - network tools (research, Earth data) R2, read-only and audited.
- **Core.** Tools are in the planner's catalogue (the tool planner can chain them);
  deterministic recognisers exist where a request is unambiguous.
- **HUD.** Each capability gets a panel in the Preview workspace (try-it mode) and a view
  inside plan cards (3D assembly, colour maps, charts, animations).
- **Honesty.** Each result says what produced it (engine and version, method, mesh or step
  size), its assumptions, and how it was checked: an independent reference such as a closed
  form, a published benchmark or a second method.

## Engines (verified installable in this container, 2026-12-21)

| Engine | Version | Use |
|---|---|---|
| CadQuery / OpenCascade (OCP) | 2.8.0 | parametric CAD, assemblies, STEP/STL/3MF |
| gmsh | 5.0.0 | meshing for FEA |
| CalculiX `ccx` | 2.21 | static, modal and thermal FEA |
| MuJoCo | 4.2.0 | multibody dynamics |
| python-control | 0.10.2 | control design |
| pint | 0.26.2 | units |
| ngspice | 42 | circuit simulation |
| SKiDL | latest | schematic netlists |

Licences: gmsh is GPL-2.0+; OpenCascade (OCP) and casadi are LGPL; MuJoCo and python-control use
permissive licences. That is fine for personal use and must be reviewed before any distribution.

The system packages (`calculix-ccx`, `ngspice`, `libglu1-mesa`, `libxcursor1`, `libxinerama1`,
`libxft2`) and the Python extra `forge` are installed by the setup scripts (local and
Codespaces). PrusaSlicer, PlatformIO and arduino-cli are evaluated when capability 4 or 8
needs them.

## Order and status

Dependency order: materials → CAD → FEA → optimization → body → multibody → control → power
and electronics → thermal → safety → sensors and telemetry → wearable-device HUD → manufacturing →
polymer/rheology/adhesion materials → experiments → long projects → deep research → final integration test.

| # | Capability | Status |
|---|---|---|
| 0 | Forge foundation (worker, artifacts, tool pattern, setup) | done (14ff00b, 5cd0425, d7c7dea); try.sh / devcontainer sync the forge extra |
| 7 | Materials database | done; reviewed, fixes applied: tool forge.materials (R0), API, chat recogniser, Preview panel (d7c7dea) |
| 1 | Parametric CAD + assemblies | done; reviewed, blockers fixed: tools forge.cad_part/cad_assembly (R0), save_artifact (R1), 3D viewer with joint sliders in chat and Preview, verified live in try mode (d7c7dea); STEP import tool still to expose |
| 2 | 3D FEA | done; tool forge.fea (R0), chat recogniser + planner, REST, HUD stress viewer; cantilever, plate-with-hole Kt, modal, Lamé and NAFEMS LE1 (−0.05 %) verified (docs/verification/d4-fea.md); reviewed (approve with fixes, fixes in 425f4a6) |
| 3 | Structural optimization | done; tool forge.optimize (R0), chat recogniser + planner, REST, HUD view; three-bar (0.000 %), ten-bar with/without displacement limits (5060.85 / 1593.2 lb, published), tie-bar topology (−0.2 % vs bar theory, chat and Preview at 60 × 30 vf 0.3), load-path check against degenerate designs, FEA cantilever sizing (−0.15 % vs Timoshenko) (docs/verification/d4-opt.md); security audit LOW and independent review (REJECT, 5 blockers) done, all fixed |
| 5 | Human body model (general) | done (independent review REJECT → fixed; security audit LOW → fixed); tool forge.body (R0), chat recogniser (EN/AR), REST, HUD card with stick figure; Winter composites within 0.8–3.2 % (consistency), Rajagopal 2016 mass, ROM and inertia cross-check, standing CoM 0.577 H, shoulder moment = hand calculation (docs/verification/d4-body.md) |
| 6 | Multibody motion | built, not yet reviewed: tool forge.multibody (R0) on MuJoCo 4.2.0, chat recogniser (EN/AR) + planner, REST, HUD motion view and Preview card; pendulum (+5e-8 % vs elliptic period), double pendulum (energy drift 5.5e-10, 5.8e-8 rad vs SciPy, chaotic), slider-crank (0.26 µm), robot-arm holding torques vs hand statics (2.4e-13) (docs/verification/d4-multibody.md); digital twin WebSocket forge.twin (R1), command→telemetry p50 1.5–2.1 ms / p95 2.4–3.8 ms, 50 Hz (docs/twin-api.md) |
| 10 | Control systems | built, **review 4/5, passed**: `system.control`, `system.feedback`, `actuator.servo`, machine lab in the HUD (docs/machine.md) |
| 8 | Electronics, power, PCB, firmware | built and audited, **review 4/5, passed**: `forge.circuit` (ngspice, second solver), `forge.board` (two layers, finished Gerber files read back and checked), `forge.firmware` (compiled, run on a simulated chip), electronics lab ([`electronics.md`](electronics.md)); battery, wire and fuse in `system.power` |
| 11 | System thermal | built, **review 4/5, passed**: `system.heat`, machine lab |
| 12 | Safety and reliability | built, **review 4/5, passed**: `system.failures`, `faults`, `reliability`, `stop`, machine lab |
| 9 | Sensors, fusion, telemetry | sensor models, fusion and placement done with M4 of directive 6; telemetry built, security audit done, **review 4/5, passed**: live view with a simulated or an own device, `telemetry.link` ([`telemetry.md`](telemetry.md)); no real device tried |
| 13 | Wearable-device HUD simulation (generic) | optics, audio and wireless done with M6 of directive 6; display fed by live telemetry with the error of its tags built (`telemetry.display`), **review 4/5, passed** |
| 4 | Manufacturing | built: drawings, hole tables, milling checks, time and cost (`forge.drawing`, `forge.make`), parts list with the arm, print layers (`forge.slice`, PrusaSlicer) and three-axis tool paths (`forge.mill`, checked by simulation); last two audited; reviews 3 to 7 each 3/5 with a false "verified" in milling (last: shallow recesses underneath, walls that lean in and out); ninth **4/5, passed**; its one rare false "verified" (a narrow ledge beside a coarse slope) fixed with tests |
| 14 | Polymer, rheology and adhesion materials science | done with M7 of directive 6 (materials test lab) |
| 17 | Experiment design and test data | built, audited (findings fixed), **independent review 4/5**: `testlab.plan`, `lab.study`, and test tables compared with a simulation (`lab.compare`, [`lab.md`](lab.md), [evidence](verification/d4-testdata/README.md)) |
| 15 | Long projects (empty system + generic demo project) | built, audited three times, **review 4/5, passed** (owner acceptance open): board, plan, forecast, decisions, chat ([`projects.md`](projects.md), [evidence](verification/d4-projects/README.md)) |
| 16 | Deep research | built, security audit passed, **eighth review 4/5, passed** (made-up sentences and local PDFs; real publishers' papers not judged; the weak spot it named, a word of change hiding the result, is fixed with tests)): open-access full texts, values with units compared across sources, answer with confidence and page links, HUD chart, chat EN/AR ([`research.md`](research.md#deep-research-directive-4-capability-16), [evidence](verification/d4-research/README.md)) |
| — | Final integration test (generic small robotic arm) | built, **review 4/5, passed** (owner acceptance open): `machine.arm`, one sentence runs 12 steps in about a minute with 17 checks, HUD window, drawings, parts list and report ([`machine.md`](machine.md), [evidence](verification/d4-arm/README.md)) |

Each capability is done when:
- its results are verified against independent references;
- it is visible in the HUD and usable from chat through the Core planner;
- it can be tried in try-it mode;
- the gates are green, and independent-reviewer and security-auditor have passed;
- it has a report with WHAT TO TRY IN THE HUD.

## Standing track: Earth digital twin

Run by one dedicated agent in its own package (`vector.earth`) and HUD view. It never blocks the
main work. Layers: E1 globe → E2 open-data ingestion (cited, cached) → E3 physical models →
E4 scenarios with hindcast → E5 Core integration. Status lives in
[`earth-twin.md`](earth-twin.md).

## Safety scope

- No weapons, launchers, pressurized projectile mechanisms or restraint use, for any request,
  including the owner's own projects built with these tools.
- Web-shooter work by the owner is materials research and a non-launching demonstrator only.
- Flight is theoretical study only.
- Every design report includes a safety section (capability 12).
