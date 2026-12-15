# Mesh CAD: solid booleans, sketch profiles and exchange formats

Catalogue: `cad.geometry.booleans`, `cad.geometry.profiles`, `cad.geometry.io`.
Code: `backend/src/vector/geometry/{solid,csg,sketch,meshio,cad}.py`, tools in
`backend/src/vector/tools/geometry_cad.py` (registered by `geometry_tools()`), REST routes under
`/api/v1/geometry/cad/*` in `backend/src/vector/api/geometry.py`, tests in
`backend/tests/test_cad_csg.py`.

This extends the geometry engine (`docs/geometry-engine.md`) with real solid modelling on
**closed triangle meshes**, in pure Python (no numpy, no CAD kernel).

## What works

| Area | What it does |
| --- | --- |
| Solids (`solid.py`) | Indexed triangle solids; box, cylinder, sphere primitives; welding; rigid transforms. |
| Mass properties | Volume, surface area, centroid, inertia tensor (about the centroid and the origin), principal moments, mass from a density: exact for the polyhedron, by the divergence theorem (signed tetrahedra, canonical covariance). |
| Validation | Finite coordinates, valid indices, degenerate triangles, watertight (every edge used twice), consistent orientation (every directed edge matched by its reverse once), manifold vertex fans, outward normals (positive signed volume), shells, Euler characteristic and genus. |
| Booleans (`csg.py`) | Union, difference, intersection of closed solids by BSP trees (Naylor/Amanatides/Thibault; the csg.js composition of clip and invert), with relative tolerances, bounding-box culling, disjoint short-cuts, and a reassembly step (weld, sliver removal, T-junction repair, centroid fans) so the result is a closed, consistently oriented manifold. Every result is validated. |
| Profiles (`sketch.py`) | Loops of lines and circular arcs (end, centre, direction); rectangles with corner fillets, circles, slots, polygons. Closed-loop validation (closure, arc radius consistency, no full-circle arcs, simple, non-zero area); regions with holes (holes strictly inside, not touching each other); exact area from the line/arc geometry. |
| Extrude / revolve | Extrusion of a region with holes (ear clipping with hole bridging); revolution of an (r, z) profile about Z, full or partial (capped), with on-axis points shared (no pinholes). |
| Formats (`meshio.py`) | Binary and ASCII STL, OBJ, glTF 2.0 (`.gltf` JSON with an embedded base64 buffer; Z-up model under a root rotated to glTF Y-up). STL import (binary or ASCII, detected by layout) with size and triangle limits, finiteness and syntax checks, welding and validation. Deterministic output (SHA-256 identifies an export). Units explicit: STL/OBJ in a declared unit (mm by default), glTF in metres. |
| Plate workflow (`cad.plate`) | Requirements (L×W×T, N holes of diameter d at pitch p, rows, row pitch, corner fillet, density) → feasibility checks → profile → extrude → hole tools → boolean difference → mass properties → validation → cross-checks → exports and a Markdown report. |

## Tools (Guardian)

| Tool | Capabilities (scope) | Risk / side effect |
| --- | --- | --- |
| `geometry.boolean`, `geometry.extrude`, `geometry.revolve`, `geometry.mass_properties` | `geometry.analysis` (tool id) | R0, compute |
| `geometry.import_stl` | `geometry.analysis`, `fs.read` (the file's real path) | R0, none |
| `geometry.export_mesh` | `geometry.analysis`, `fs.write` (the target path) | R1, local_write |
| `geometry.cad_plate` | `geometry.analysis`; plus `fs.write` per file only when `export` is given | R1, local_write |

Files are written only through `Workspace.write_atomic` (the path `file.write` and
`programming.apply_patch` use): workspace-relative paths, no traversal, no sensitive names, no
symlink escapes, atomic, **create only** (an existing file is never overwritten; the plate tool
checks all targets before writing any). Only `.stl`, `.obj`, `.gltf` (and the plate's
`.report.md`) are written. Guardian decides `fs.write` exactly as for `file.write` (an agent's
untainted R1 write inside the workspace is within the default autonomy; tainted runs need
approval).

A solid is given as an expression (`SolidIn`): `box` (size), `cylinder` (radius, height,
centred, along Z), `sphere`, `extrude` (region, height from z = 0), `revolve` (profile, angle),
`mesh` (inline positions and triangles), `boolean` (op, a, b); every node may carry
`translate` and `rotate_deg` (X then Y then Z). Lengths in `unit` (default `mm`).

Example (REST, owner token):

```http
POST /api/v1/geometry/cad/plate
{"requirements": {"name": "bracket", "length": 100, "width": 50, "thickness": 6,
                  "hole_count": 3, "hole_diameter": 8, "pitch": 30, "corner_fillet": 5,
                  "density_kg_m3": 7850},
 "export": {"directory": "out", "formats": ["stl_binary", "gltf"]}}
```

writes `out/bracket.stl`, `out/bracket.gltf` and `out/bracket.report.md` and returns the
report (volume, mass, inertia, validation, cross-checks, file hashes). Results with
`include_buffers` carry flat-shaded render buffers in the Reality viewer's `base64-le` layout.

## Verification

`backend/tests/test_cad_csg.py` (28 tests) checks results against independent references:

* box mass properties against closed forms (volume, area, centroid, inertia, parallel axis),
  principal moments invariant under rotation;
* overlapping boxes: intersection is the unit cube (volume, bounds, centroid), union 15,
  difference 7, inclusion–exclusion and partition identities, union surface area;
* disjoint (two shells), touching (shared face disappears: area 10), identical operands;
* cube minus cylinder = a³ − πr²a·f(n) to 1e-11 (f(n) = n-gon/circle area ratio), and within the
  tessellation bound πr²a(1 − f(n)) of the exact a³ − πr²a; genus 1; intersection + difference =
  cube; scale invariance from 1 mm to 1 km; rotated operands; cross holes (genus 3); blind hole;
  internal void (two shells); a hemisphere;
* profiles: exact areas of circles, filleted rectangles, slots, line/arc loops; validation of
  open loops, bad arcs, self-intersection, holes outside or overlapping;
* extrusions with holes (volume = height × tessellated area, genus = holes), L-shape centroid;
  revolutions against Pappus with the n-gon factor (washer genus 1, cylinder and cone on the
  axis, quarter washer, sphere);
* STL binary/ASCII round trips (units, deterministic hashes, binary with a "solid" header), bad
  and oversized STL rejected, open meshes reported invalid; OBJ and glTF decoded back
  (accessor min/max, alignment, volume);
* plate workflow: six cross-checks (boolean vs. direct extrusion with holes to 1e-9; volume =
  thickness × tessellated area; deviation from the exact volume within the tessellation bound;
  one shell with genus = hole count; centroid on the symmetry axes; polar moment against the
  closed form for unfilleted plates); infeasible requirements refused;
* tools through the Guardian-checked tool service (capabilities and scopes, workspace confinement,
  no overwrite, sensitive paths, wrong suffixes), REST routes, and the library with optional
  packages blocked.

## Limits (honest)

* A tessellated mesh model, not a B-rep kernel: curves are chords (`segments` per full turn),
  no exact surfaces, no edge fillets/chamfers on solids (fillets exist only in sketches), no
  tolerances, no STEP/IGES.
* Self-intersection of a single mesh is **not tested** (reported as "not tested"); boolean
  inputs must be closed solids (open inputs are refused).
* Floating-point BSP: robust for the tested cases (coplanar faces, touching solids, many
  holes) with relative tolerances, but without exact predicates; nearly coplanar faces from
  differently tessellated curved bodies can produce slivers. Cost grows with BSP splits
  (`MAX_POLYGONS` bounds it); a 120×80 plate with 8 holes takes ≈0.3 s.
* STL carries no unit: the importer requires one to be declared (default mm) and never guesses.
* The frontend 3D viewer is not wired to these results yet (see the integration notes in the
  work-package report).
