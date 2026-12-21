# Directive #4 — capability 2: 3D FEA (gmsh + CalculiX)

Status, 2026-12-21: implemented, verified as shown below, reviewed (independent reviewer: approve
with fixes; security auditor: FEA low risk). The review fixes are listed at the end.

## Engines and pipeline

- The geometry is built with CadQuery 2.8.0 on OpenCascade, either as a template or as the user's
  `forge` part spec.
- gmsh 5.0.0 meshes it with second-order tetrahedra (tet10).
- CalculiX ccx 2.21 solves it with C3D10 elements.
- Units are mm, N and MPa.
- Loads go onto the faces as consistent T6 nodal loads. Pressure acts along the face normal, and a
  force is split by area.
- Analysis types:
  - `static`, linear elastic;
  - `modal`, the first *n* natural frequencies with mode shapes.
- Surfaces that are not plane, cylinder, cone, sphere or torus are meshed with gmsh's MeshAdapt
  algorithm. The default Frontal-Delaunay mesher scrambles OCC surfaces of linear extrusion of an
  ellipse: the LE1 outer face got 5.2e6 mm² of triangles instead of 0.236e6 mm². The mesh-volume
  check caught this as 31 % missing volume before the fix. The rule also applies to B-spline
  surfaces (lofts, sweeps); only LE1 and the curved test parts exercise it so far.
- Before gmsh runs, the node count is estimated (about 12 V/h³ plus about 80 A/s² per refined
  face) and a hopeless mesh is refused at once (`too_large`), so a tiny mesh size cannot hold a
  worker slot for the whole job budget.
- Everything runs in the isolated forge worker (`python -I -m vector.forge.worker`) with:
  - a network namespace, or the audit-hook fallback where the kernel refuses one;
  - rlimits;
  - writes only inside the job directory;
  - `ccx` started only through the solver allowlist (`run_solver`), with a timeout.
- Specs are data only. Selectors are checked against a grammar, and code-like strings are refused
  (`test_fea_spec_validation`).
- An FEA job reserves twice its memory limit against the forge budget, because ccx inherits the
  worker's address-space limit: one FEA runs at a time beside a CAD job.
- Tool `forge.fea` (version 0.3.0) has risk class **R0**: it computes inside the sandbox and
  writes only its own artifacts.

## Checks inside every result

Every run reports these checks. `verified` is true only if all of them pass.

| Check | What is compared | Tolerance |
|---|---|---|
| mesh_volume | curved tet10 volume (det J integrated with a degree-3 rule) vs the exact B-rep volume | 1 % |
| load_path (static) | some load acts on free directions and the body moves | > 0 |
| equilibrium (bookkeeping) | support reactions vs applied loads (all supports together). Both come from the same nodal loads, so this catches output-parsing and held-direction bookkeeping errors, not a wrong load resultant | residual ≤ 1e-4 |
| mesh_convergence (optional) | the same case on a mesh 1.5× finer: max displacement / peak von Mises away from supports | 2 % / 10 % |
| reference (templates) | closed form or NAFEMS reference value | per case, below |

## Independent references

Backend tests are in `tests/test_forge_fea.py` and run the real mesher and solver.

| Case | Reference | Result | Tolerance |
|---|---|---|---|
| Cantilever 200×20×20 mm steel, 1 kN tip load (static) | Timoshenko tip deflection 0.983161 mm | 0.9782 mm (−0.78 %), 3546 nodes | 2 % |
| Plate 100 mm wide with a Ø20 mm hole, tension | Kt = 2 + (1 − d/w)³ = 2.512 (Heywood-type fit) | 2.53172 (+0.79 %), 17467 nodes | 5 % |
| Cantilever, modal | Euler–Bernoulli f₁ = 1.8751²/(2π)·√(EI/(ρAL⁴)) = 412.23 Hz | 411.2 Hz (−0.26 %); f₁ = f₂ (square section) | 3 % |
| Quarter thick tube, internal pressure (user part, symmetry supports) | Lamé: inner-bore von Mises and radial displacement | passes | 2 % each; pressure resultant 1e-9, reactions 1e-6 |
| **NAFEMS LE1** elliptic membrane (NAFEMS R0015, 1990), 10 MPa outward pressure, E 210 GPa, ν 0.3 | σyy at D (2000, 0) = 92.7 MPa | **92.6502 MPa (−0.05 %)**, 24095 nodes, about 20 s; with 50 mm elements, 92.6478 MPa (−0.06 %), 53229 nodes | 3 % |

In LE1, plane stress is approximated by half the 100 mm thickness with a mid-plane symmetry face
(a 3D plate with free faces; the difference from 2D plane stress is small at this thickness). The result is the mean of the nodes through the thickness at D.

## Product surfaces

- **Chat.** The Core recogniser handles:
  - "Run an FEA of a cantilever beam" (static);
  - "What are the natural frequencies of a cantilever?" (modal), also in Arabic;
  - "stress concentration of a plate with a hole";
  - "Run the NAFEMS LE1 benchmark" or "elliptic membrane", also in Arabic.

  Requests that ask to explain a concept, name another NAFEMS test (LE10, FV32, ...) or change
  LE1 (own mesh, modal) are not run as defaults. Requests with their own numbers or a named material go to the planner, which fills the template
  parameters, because the recogniser would otherwise silently run the textbook defaults.
  Project-specific requests are not matched. `forge.fea` is in the planner's tool list with a
  result shape.
- **REST.** `POST /api/v1/forge/fea`. `GET /api/v1/forge/status` reports `fea_available`
  (CadQuery + gmsh + ccx).
- **HUD.** The FEA viewer opens from chat (*View FEA*) and from Preview → **3D FEA**. Preview has
  four buttons: cantilever, plate with hole, cantilever natural frequencies and NAFEMS LE1. The
  viewer offers:
  - von Mises or displacement colouring with a 6-stop amber ramp and a legend;
  - a deformation scale slider (0–3× the auto scale);
  - mode buttons with modal oscillation, which respects reduced motion;
  - the undeformed outline;
  - the checks table and the reference line;
  - a download of the CalculiX deck `fea.inp`.

  It was verified live in try mode with 0 page errors (screenshots kept locally, not committed):
  - cantilever in about 5 s;
  - plate in about 12 s;
  - modal in about 6.5 s;
  - mode 3 button working.

## Gates at this step

- Backend:
  - `ruff`, `ruff format`, `mypy` (417 files) and `lint-imports` (28 kept) are clean.
  - Before the review fixes: full suite 1842 passed, 11 skipped, 0 failed (485 s).
  - After the review fixes: full suite 1847 passed, 11 skipped, 0 failed (504 s); vitest 289 passed.
- Frontend: typecheck, vitest 289/289 and build pass.
- Secret scan: 0 findings.

## Limits (honest)

- The analysis is linear elastic only:
  - no contact, plasticity, large deflection, buckling or thermal stress;
  - no NAFEMS benchmarks beyond LE1 yet.
- Peak stresses at supports and point loads are singular. The viewer marks this, and the "away
  from supports" peak is the one reported.
- Mesh convergence is a single refinement step, not a Richardson extrapolation.

## Reviews

**Independent reviewer: APPROVE WITH FIXES.** The physics and references were re-derived and
found correct. Fixed:

- **Blocker:** a load on a held face (zero response) read as verified. A new `load_path` check
  fails it (`test_load_on_a_held_face_is_not_verified`).
- The LE1 recogniser matched bare "NAFEMS", other NAFEMS tests and "le-1", and ran LE1 defaults
  for requests with their own settings. It now needs "NAFEMS LE1", "LE1 benchmark" or "elliptic
  membrane"; questions ("explain ...", "ما هو تركيز الإجهاد؟") are not run; "eigenfrequencies"
  and "أنماط الاهتزاز" now reach the modal path.
- mesh_volume used straight tets, so a default-meshed rod failed by 11.7 %. It now integrates
  the curved elements (`test_round_part_volume_uses_curved_elements`).
- A NaN reference (no node at the measurement point) crashed the worker's JSON reply. It is now
  reported as missing, and the check fails.
- A face held by two entries (x plus yz) now counts as a clamp for the singular-peak exclusion.
- Evidence text names the NAFEMS basis; the tool description lists `nafems_le1` (version 0.3.0);
  the viewer's reduced-motion check works without a global `matchMedia`.

Open: a loft/sweep part test with a timing bound for the MeshAdapt rule; per-frame normal
recomputation in the viewer.

**Security auditor: FEA LOW risk.** Fixed: the node estimate before meshing (finding 3) and the
memory reservation for solver jobs (finding 2, `test_solver_jobs_reserve_twice_their_memory`).
The tool-digest test now covers the spatial and home tools as well (finding 4). Pre-existing and
open: the tool service allows 20× the declared input size; the worker still refuses requests
over 4 MB.
