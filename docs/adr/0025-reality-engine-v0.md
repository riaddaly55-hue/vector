# ADR-0025: Reality Engine v0

**Status:** Accepted (2026-12-13). Phase C Day 4. Details:
[docs/reality-engine.md](../reality-engine.md).

## Context
The owner's Day 4 directive asks for the foundation of a modelling, simulation and visualisation engine:
- a structured scene;
- parametric geometry, PBR materials and constrained assemblies;
- a simulation interface that never fakes a solver;
- proof through one vertical slice: a parametric involute gear pair, built from a chat request, shown and
  edited in an interactive 3D workspace.

**What the repository already has (audit, 2026-12-13):**
- **`vector.geometry` (Day 21).** Pure-Python rigid transforms (`transform.py`, quaternions, exact
  inverses); idealised primitives; mates; interference checks; a glTF 2.0 export. No kernel, no
  profiles, no extrusion or revolution, no materials, no joints.
- **`vector.simulation` (Day 14).** ODE initial-value problems through SciPy in a resource-limited
  worker (optional extras). `vector.design` and `vector.engineering` provide parametric design records
  and engineering analyses.
- **Tools and Guardian.** Every tool runs through `ToolService` and Guardian with a declared capability,
  and the import contracts keep libraries free of Guardian, storage and web code.
- **Core.** Rules-based understanding, then the Router. Core itself runs **no** tools, and its contract
  forbids importing Guardian.
- **Frontend.** React 18 + Vite. `three@0.170` (MIT) is still a declared dependency but has been unused
  since Day 1. That includes its `OrbitControls` and `RoomEnvironment` add-ons. The Orb is raw WebGL2.
  The workspaces are sheet-framed windows checked by a QA harness.
- **Deployment.** The base backend has **no numpy**. The target is a Celeron Chromebook (WebGL2; WebGPU
  not guaranteed).

## Decision
### Backend: a renderer-independent library
- **`vector.reality` is a pure-Python library**, placed in the layer between tools and geometry. Its
  import contract forbids Guardian, persistence, providers, Core, the web stack, processes, network,
  numpy and CAD packages. It reuses `vector.geometry.transform`.
- **The scene document (`reality.scene.v1`)** is plain validated data:
  - units and axis conventions (SI, right-handed, Z up);
  - parameters with units and provenance;
  - components with generator + parameters, material, transform, parent, visibility and metadata;
  - materials, joints, constraints and drivers;
  - a version history.
- **Serialisation is canonical JSON with a SHA-256 digest:** the same document always gives the same
  bytes and digest. The scene never references a renderer type.
- **Geometry is generated in the backend, the single source of truth.** Exact 2D profiles are built,
  including true involute flanks sampled from the involute function. They are then turned into meshes:
  - extrusion with holes (ear clipping with hole bridging);
  - revolution;
  - primitives.

  Every mesh is validated: closed 2-manifold, consistent outward orientation, no degenerate triangles,
  and volume against the analytic value. Meshes travel as base64 little-endian float32 and uint32
  buffers, the glTF buffer layout. Each component's geometry is keyed by the hash of its generator
  parameters, so a parameter change regenerates only the components that depend on it.
- **Booleans are limited to 2D:** holes in profiles. 3D booleans sit behind a `BooleanKernel` port that
  reports *not available*.
- **Kinematics is an exact closed-form solver** for joint graphs with linear couplings:
  - fixed, revolute and prismatic joints;
  - a gear coupling `q₂ = q₂⁰ − (z₁/z₂)(q₁ − q₁⁰)`, positive for internal gears;
  - constant-rate drivers.

  It resolves every joint to a motion law `q(t) = q⁰ + q̇·t`, so the state is a pure function of time
  (deterministic and reproducible). It rejects over-constrained, inconsistent or incompatible graphs. A
  document marks animation as `kinematic` (from the solver) or `visual`, so a decorative animation can
  never pass for constrained motion.
- **Gear compatibility is checked before a pair is called meshed:**
  - module and pressure angle must match;
  - centre distance must equal or be compatible with `m(z₁+z₂)/2`, which also gives the operating
    pressure angle;
  - contact ratio at least 1.2;
  - undercut below the minimum tooth count;
  - a **sampled 2D interference check** of the actual tooth polygons over one pitch of motion, which also
    proves the phase relationship.
- **Simulation is a solver registry.** Each result states solver and version, domain, units,
  assumptions, boundary and initial conditions, inputs, numerical limits, validation status and
  uncertainty. Day 4 implements one solver, rigid gear-train kinematics (exact; validated analytically
  and by the interference sweep). Every other domain (structural, thermal, fluid, electromagnetic,
  optics, materials, chemistry, biology, environment) is registered as `not_implemented` and says so.
- **Materials separate appearance from engineering data:**
  - **Appearance** is the glTF metallic-roughness PBR model plus clearcoat, transmission and IOR,
    emission and procedural normal detail.
  - **Engineering data** (density, Young's modulus, Poisson ratio, yield) carries a source and a
    "typical value" status.

  A convincing render is never presented as engineering accuracy.

### Integration and frontend
- **Service, tools and storage.** `tools/reality.py` adds `RealityService` and its tools under the new R0
  capability `reality.modeling`, so Guardian decides and audits every call. Migration `0018_reality`
  stores scenes and an append-only version log. The REST API lives under `/api/v1/reality`.
- **Core integration through a port.**
  - Core recognises a modelling request with a deterministic EN/AR parser (`vector.reality.request`) and
    extracts structured parameters.
  - It asks for missing critical values through the existing clarification state and never invents
    them; a pending request is merged with the answer.
  - It calls an injected `ModelingPort`, which the API wires to the tool service, so Guardian still
    decides.
  - It emits a `reality.scene` event and explains the validated result with templated text.
  - No model output is executed or turned into code. A model-assisted extractor could later propose the
    same structured request, validated by the same schema.
- **Renderer: three.js r170 on WebGL2.**
  - It is already a dependency, MIT licensed, and needs no new package.
  - It is **lazy-loaded** only by the modeling workspace, so the home screen's bundle stays free of it.
  - A thin adapter (`frontend/src/reality/`) maps the scene document to three objects: MeshPhysicalMaterial,
    PMREM room environment, shadow-mapped key light, ACES tone mapping, OrbitControls.
  - The workspace is its own full-stage layer, using the existing window chrome and tokens. The Orb, the
    home screen and the sheet-framed screens are untouched.

## Alternatives considered
| Option | Licence, size | Why not now |
|---|---|---|
| Babylon.js | Apache-2.0, 75 MB unpacked | Capable, but a second 3D stack beside an already-present three.js, for no requirement three cannot meet |
| WebGPU renderer | — | Not guaranteed on the target Chromebook; three's WebGPU path can be adopted later behind the same adapter |
| OCCT via `cadquery-ocp` / build123d | OCCT LGPL-2.1; 67 MB wheel | The right path to B-rep, 3D booleans and STEP, but heavy for the base install and the Celeron. Deferred behind `BooleanKernel`, pending owner approval. |
| manifold3d (mesh booleans) | Apache-2.0; 1.6 MB wheel, 0.8 MB npm | The strongest candidate for robust mesh booleans; not needed by the demonstrator. First candidate for the `BooleanKernel` port. |
| trimesh | MIT | Mesh utilities only; needs numpy, which the base does not have |
| Rapier, cannon-es, PyBullet, MuJoCo | Apache-2.0, MIT, zlib, Apache-2.0 | Dynamics and contact engines; none gives exact gear kinematics. Candidates for a future dynamics solver. |
| Blender Cycles | GPL application | Offline photoreal rendering through an external process; out of scope for an interactive engine. A possible later export target via glTF. |
| OpenUSD | Apache-2.0 (C++) | Large native build. glTF 2.0 stays the interchange (the scene maps to glTF PBR materials). |
| Meshing in the browser | — | Two implementations of geometry would drift. The backend owns geometry and validation, and the browser only renders. |

## Consequences
- **Gains.** One authoritative, testable, renderer-free engine, usable by Core, agents, tools, the
  browser workspace and future clients. Day 4 adds no dependency.
- **Costs.** Pure-Python meshing is slower than a native kernel, so its timings are measured and
  reported. There are no 3D booleans, fillets, B-rep or STEP. Only kinematics is simulated.
- **Parity.** The browser evaluates the solver's resolved motion laws. A cross-language golden test
  keeps both sides in agreement.
