# Reality Engine v0

Phase C Day 4. Decision record: [ADR-0025](adr/0025-reality-engine-v0.md). Evidence:
[verification/phase-c-day-4-reality.md](verification/phase-c-day-4-reality.md).

The Reality Engine turns a structured request into an inspectable 3D model, an assembly with constrained
motion, and simulation results that say exactly what they are. Day 4 proves the whole path with one
vertical slice:

```
sentence (EN/AR) → structured request → scene document → validated geometry → assembly + joints
                → kinematics solver → analysis → 3D workspace → edit → new version
```

What it is **not** yet:
- not a CAD kernel: no B-rep, no 3D booleans, no fillets, no STEP;
- not a physics engine: no forces, contact, friction or deflection;
- not photoreal: the shading is real-time PBR for display. A convincing image is never an engineering
  result.

## Layout

| Where | What |
|---|---|
| `backend/src/vector/reality/` | Pure-Python library (no numpy, no web, no Guardian, no storage; enforced by import-linter) |
| `scene.py` | `reality.scene.v1`: parameters, components, materials, joints, constraints, drivers, history; canonical JSON + SHA-256 |
| `mesh.py` | 2D profiles, ear clipping with holes, extrusion, revolution, primitives, mesh validation, buffer encoding |
| `gears.py` | Involute spur gears: dimensions, tooth profile, pair analysis (contact ratio, clearances, interference sweep) |
| `generators.py` | Component generators (spur gear, shaft, plate, block); geometry keyed by the hash of its inputs |
| `materials.py` | Ten materials: PBR appearance separate from engineering data with source and status |
| `kinematics.py` | Closed-form joint-graph solver: fixed, revolute, prismatic, gear couplings, drivers |
| `simulation.py` | Solver registry: one implemented solver, ten domains honestly `not_implemented` |
| `templates.py` | `GearTrainRequest` → scene (2 to 12 gears, frame, shafts, joints, drivers) |
| `engine.py` | Build: geometry, analyses, kinematics, warnings |
| `request.py` | Deterministic EN/AR sentence parser, clarification merge, templated explanation |
| `backend/src/vector/tools/reality.py` | `RealityService` and six tools (`reality.create/get/update/state/simulate/inspect`), R0 capability `reality.modeling` |
| `backend/src/vector/api/reality.py` | REST `/api/v1/reality/*` and the `ToolModelingPort` that Core uses |
| `backend/src/vector/core/modeling.py` | Core's port, intent detection and clarification |
| migration `0018_reality` | `reality_scene` (current) and `reality_version` (append-only log) |
| `frontend/src/reality/` | Lazy-loaded workspace: `viewer.ts` (the only three.js module), `kinematics.ts`, `buffers.ts`, `api.ts`, `ModelingWorkspace.tsx` |

## Conventions
- SI units in the document: metres, radians, seconds, kilograms. Requests and the UI use mm, degrees and
  rpm, and convert at the boundary.
- Right-handed, **Z up**. Quaternions use glTF order `(x, y, z, w)`. The viewer hangs the whole scene
  under one root rotated −90° about X, because three.js is Y up.
- A component's world pose = parent world pose ∘ joint motion(q) ∘ local transform.
- Every parameter carries a **source**:
  - `user` (stated);
  - `default` (a stated standard default, such as a 20° pressure angle per ISO 53);
  - `assumed_by_request` (the user said "use standard values");
  - `derived` (computed, not editable).

  The workspace shows the source under each value.

## Geometry
- **Gears.** True involute flanks are sampled from the involute function between the base circle (or the
  root, whichever is larger) and the tip. A radial flank runs below the base circle. The root circle is
  joined with a fillet-free arc, and there is a shaft bore.
- **Tooth thickness** includes the backlash allowance, so a standard-centre pair has real flank clearance.
- **Meshes** are extruded from the exact profile with holes. Every mesh is checked before use:
  - closed 2-manifold;
  - consistent outward orientation;
  - no degenerate triangles;
  - volume within tolerance of the analytic area × width.
- **Payload.** Buffers travel as base64 little-endian float32 positions and normals and uint32 indices,
  the glTF layout.
- **Caching.** A component's geometry key is the hash of its generator and parameters. The viewer reuses
  GPU buffers whose key has not changed.

## Gear pair validation (before "meshed" is ever shown)
1. Same module and pressure angle.
2. A centre distance compatible with the teeth. The operating pressure angle follows from it.
3. Contact ratio ≥ 1.2.
4. Undercut warning below the minimum tooth count.
5. Tip clearance ≥ 0.
6. **Sampled interference sweep:** the actual tooth polygons are rotated through one pitch at the solver's
   ratio, checking for overlap and measuring flank clearance. This also proves the meshing phase
   (driven-gear initial angle π + π/z₂).

A pair that fails is reported as failed with the reason. Core then answers "blocked" and stores nothing.

## Kinematics
- **Every joint resolves to a motion law** `q(t) = q₀ + q̇·t`:
  - drivers set q̇ directly;
  - a gear coupling gives `q̇₂ = −(z₁/z₂)·q̇₁` for an external pair.
- **Consistency checks.** Cycles must agree, and over-constrained or contradictory graphs are rejected.
- **Determinism.** The state at time t is a pure function of t: the same t always gives the same pose, in
  Python and in the browser. A golden fixture keeps the two within 1e-12.
- **Animation honesty.** Animation is marked `kinematic` (computed by this solver) or `visual`
  (decorative). Day 4 has only kinematic animation.

## Simulation interface
`simulation.run(solver, …)` returns:
- solver id and version, domain and units;
- assumptions, boundary and initial conditions, and inputs;
- numerical limits, validation status and uncertainty;
- `ratio_checks` comparing the law ratio with the series ratio and with −z₁/z₂.

Only `kinematics.gear_train` is implemented. `mechanical.dynamics`, `structural.fea`, `thermal.conduction`,
`fluid.cfd`, `em.fields`, `optics.raytrace`, `materials.science`, `chemistry`, `biology` and `environment`
are listed as `not_implemented`, with candidate libraries named, and compute nothing.

## Core integration
1. The parser (`request.parse`) recognises a modelling sentence in English or Arabic, including Arabic-Indic
   digits and ordinals. It extracts:
   - tooth counts by role or order;
   - module, pressure angle, face width, centre distance, shaft diameter, rpm and materials.
2. **Critical values are never invented.** If the module is missing, Core asks, and stores the pending
   request in the clarification message's metadata (`code: reality_needs_input`). The next message is
   merged. A bare number fills the one missing field, and "standard values" records a 2 mm module as
   `assumed_by_request`.
3. Core calls the injected `ModelingPort`. The API wires that port to `ToolService.submit("reality.create")`,
   so Guardian decides and audits. Core itself still imports no Guardian code.
4. **The reply is templated text from the validated scene**, labelled "vector.core rules (not a model)".
   - It covers: what was built, the checks, the speed ratio, the assumed values and the limits.
   - A `reality.scene` event opens the workspace.
   - No model output is executed, and no code is generated.

## Workspace (frontend)
- **Opening it.** Type "open modeling" / «افتح النمذجة» in the command bar, or a Core-built scene opens it
  automatically. Esc or × closes it.
- **Home screen untouched.** The idle Orb home screen is unchanged. The workspace chunk (three.js) is
  downloaded only when the workspace is first opened.
- **Panels:**
  - components tree (select, hide/show);
  - parameters, with their sources and edit + apply (a new version through Guardian);
  - inspector: role, generator, material (changeable), triangles, volume, mass from a typical density;
  - relationships: ratio, rpm, contact ratio, flank clearance measured vs theory, tip clearance,
    validation;
  - simulation: run the kinematic solver; other domains are labelled not implemented.
- **View controls:**
  - orbit, zoom and pan, and click-to-pick;
  - play/pause, reset to t = 0, speed;
  - explode (along each component's declared direction);
  - section (one fixed clipping plane through the assembly);
  - fit view.
- **Rendering:**
  - MeshPhysicalMaterial, a PMREM room environment, ACES tone mapping and a PCF soft shadow from the key
    light;
  - procedural normal detail (brushed, machined, cast) on box-projected UVs;
  - see-through plates drawn with alpha rather than a transmission pass (half the cost, no blur).
- **Performance:**
  - the view redraws only when something changes or moves;
  - while moving, the pixel ratio adapts (2 → 1.5 → 1 → 0.75);
  - after 400 ms at rest one full-resolution frame is drawn.

## Measured performance (development container, 4 vCPU, no GPU)
These numbers come from headless Chromium with **software** WebGL (SwiftShader). They are not GPU numbers
and **not** the reference Chromebook. Full tables are in the verification document.

| Gears | Backend create (via Guardian, SQLite) | Geometry payload | Triangles | Frame rate under SwiftShader |
|---|---|---|---|---|
| 2 | 0.39 s | 721 KB | 11 284 | 3.3 fps |
| 4 | 0.56 s | 1.3 MB | 20 580 | 3.4 fps |
| 8 | 1.22 s | 2.7 MB | 42 212 | 3.9 fps |
| 12 | 1.45 s | 4.0 MB | 62 172 | 4.0 fps |

Under SwiftShader the frame rate does not depend on the triangle count: the cost is per-pixel shading
(physical materials, soft shadows), and that is what the adaptive pixel ratio addresses.

## Known limitations
- **Geometry:**
  - no 3D booleans, fillets, B-rep or STEP (behind `BooleanKernel`, which reports not available);
  - spur gears only;
  - no profile shift;
  - a radial flank below the base circle (no trochoid);
  - no root fillet.
- **Section view:** no caps (the cut solids show their inside faces), and the plane cannot be moved yet.
- **Edits:** changing a tooth count changes the centre distance, so the frame, shafts and both gears
  regenerate. The geometry payload is JSON with base64 buffers, not binary glTF.
- **Language:** component and parameter labels come from the backend in English, even in the Arabic
  workspace. The Arabic explanation is complete.
- **Appearance:** material appearance is display data; densities are typical handbook values.
- **Measurement:** frame rates were measured only under SwiftShader. A GPU and Chromebook measurement is
  still needed.
