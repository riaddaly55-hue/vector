# SUPERVISOR DIRECTIVE #4 — engineering capability build

Owner order: VECTOR gets every capability the owner's engineering projects need — the wearable
suit / exoskeleton and web-shooter **materials** research (safe scope) — on the strongest
open-source engines, deeply integrated. Work continues until every capability passes acceptance.
This page is the plan and the status. Evidence goes to `docs/verification/`.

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

The system packages (`calculix-ccx`, `ngspice`, `libglu1-mesa`, `libxcursor1`, `libxinerama1`,
`libxft2`) and the Python extra `forge` are installed by the setup scripts (local and
Codespaces). PrusaSlicer, PlatformIO and arduino-cli are evaluated when capability 4 or 8
needs them.

## Order and status

Dependency order: materials → CAD → FEA → optimization → body → multibody → control → power
and electronics → thermal → safety → sensors and telemetry → suit HUD → manufacturing →
web-shooter materials → experiments → long projects → deep research → final integration test.

| # | Capability | Status |
|---|---|---|
| 0 | Forge foundation (worker, artifacts, tool pattern, setup) | in progress |
| 7 | Materials database | planned |
| 1 | Parametric CAD + assemblies | planned |
| 2 | 3D FEA | planned |
| 3 | Structural optimization | planned |
| 5 | Human body model | planned |
| 6 | Multibody motion | planned |
| 10 | Control systems | planned |
| 8 | Electronics, power, PCB, firmware | planned |
| 11 | System thermal | planned |
| 12 | Safety and reliability | planned |
| 9 | Sensors, fusion, telemetry | planned |
| 13 | Suit HUD | planned |
| 4 | Manufacturing | planned |
| 14 | Web-shooter materials (safe scope) | planned |
| 17 | Experiment design and test data | planned |
| 15 | Long projects | planned |
| 16 | Deep research | planned |
| — | Final integration test | planned |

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

- No weapons, launchers, pressurized projectile mechanisms or restraint use.
- The web-shooter work is materials research and a non-launching wearable demonstrator only.
- Flight is theoretical study only.
- Every design report includes a safety section (capability 12).
