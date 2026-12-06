# Day 21 verification: geometry & CAD intelligence (V0)

Scope:

- `vector.geometry` (pure library);
- `vector.tools.geometry` (service and 8 tools);
- `vector.api.geometry`;
- migration 0017;
- the agent, Guardian and capability-registry wiring.

See [geometry-engine.md](../geometry-engine.md) for the design itself. Everything below ran
offline:

- mock model providers only, and no model was called;
- no network;
- no paid service;
- no local model download;
- no CAD software installed.

Every challenge size is **synthetic and labelled** (`origin = assumed`,
`source.kind = synthetic`). The geometry is a visualisation of idealised primitives. It is not
a CAD or manufacturing model, and no device was built or measured.

## Acceptance criteria

| # | Criterion | Evidence |
|---|---|---|
| 1 | Design components converted into geometry | `geometry.create` from a design + configuration (`convert.draft`): one part per component with the same id, one sub-assembly per subsystem, the enclosure as envelope; `test_design_components_become_parts_with_bound_provenance`, challenge |
| 2 | Supported primitives | box, hollow box, cylinder, sphere, cone/frustum, extrusion (circle, rectangle, simple polygon): exact volume and bounding box, closed outward meshes, units converted, invalid sizes refused (`test_primitives_volume_bounds_and_closed_meshes`, `test_units_are_converted_and_invalid_dimensions_refused`) |
| 3 | Coordinate systems and transforms | documented right-handed Z-up conventions, X→Y→Z fixed-axis rotations; composition, associativity, exact inverses, quaternion round trip, invalid (reflection, skew) transforms rejected (`test_transform_composition_inverse_and_quaternions`) |
| 4 | Hierarchical assemblies | nested assembly frames, world placements, the model tree; undefined parents, cycles and undefined references are problems (`test_hierarchy_world_placements_and_reference_errors`) |
| 5 | Placement and clearance checks | mates with gaps, offsets and cavity anchors, misalignment and over-constraint detection (`test_mates_place_relative_to_targets_and_check_constraints`); clearance and containment rules (`test_clearance_rules`, `test_hollow_enclosure_cavity_wall_and_containment`); bounding-box overlap vs. proven interference (`test_bounding_box_overlap_is_not_reported_as_collision`, `test_convex_overlap_and_contact_are_proven_not_guessed`) |
| 6 | Stale detection | `geometry.status` reports `stale` with the changed parameter and never updates the geometry; `geometry.sync` is explicit and refuses a vanished configuration (`test_stale_detection_and_explicit_sync`, challenge) |
| 7 | Visualisation export | deterministic glTF 2.0: hierarchy, stable ids, provenance in extras, Y-up root, valid accessors; bounded and refused rather than truncated; download only for a Guardian-allowed export whose hash matches (`test_gltf_export_structure_determinism_and_bounds`, `test_export_tool_document_and_report`, API test) |
| 8 | Provenance preserved | every bound dimension keeps the parameter's origin, source, design id, version and configuration note; the model keeps design, concept and configuration links; the report and glTF extras carry them (challenge) |
| 9 | Engineering Agent integration | Engineering Agent 0.7.0 is offered all 8 tools through ToolService and Guardian; it drafts, places, checks, exports and syncs, and is refused (`user_decision_required`) whenever it would enter a size (`test_guardian_tools_and_agent_cannot_invent_dimensions`, `test_capabilities_registry_and_engineering_agent`) |
| 10 | Full test suite passes | see *Test results* |
| 11 | All CI jobs pass | see *CI* |

## End-to-end challenge: environmental monitoring device

The challenge uses the Day 20 design: concept A3 with its 8 components and 9 interfaces,
extended with synthetic sizes. All are parameters with `origin: assumed` and a synthetic
source:

| Item | Size |
|---|---|
| Enclosure | 120 × 80 × 60 mm, 3 mm wall |
| Temperature sensor | 10 × 8 × 4 mm |
| Humidity sensor | 12 × 10 × 4 mm |
| Radio | 25 × 15 × 3 mm |
| Microcontroller board | 50 × 40 × 1.6 mm |
| Power conditioning | 30 × 20 × 5 mm |
| Cell, per battery option | small Ø18 × 65 mm, medium Ø26 × 65 mm, large Ø38 × 120 mm |
| PV panel, per harvesting option | 60 × 40 × 3 mm (`small_pv`), 0 (`none`) |

The design generates 18 configurations. For each of three of them, the **Engineering Agent**
(`agent:engineering`) did the following through the tool service:

1. drafted the geometry (`geometry.create` with `bindings`: the cell is a cylinder, the PV
   panel is external);
2. added the same layout of 7 mates and 2 clearance rules (`geometry.update`):
   - board on 5 mm standoffs;
   - the cell lying on the floor;
   - power conditioning on the floor;
   - sensors and radio on the board;
   - the PV panel on the lid;
   - rules: cell–board ≥ 4 mm, radio–cell ≥ 5 mm;
3. checked it with the volume cross-check (`geometry.check`);
4. exported it (`geometry.export`).

| | K01: small cell, no PV | K04: medium cell, small PV | K05: large cell, no PV |
|---|---|---|---|
| Parts (placed / total) | 7 / 7: the PV is absent (its size is 0 in this configuration, noted) | 8 / 8 | 7 / 7 |
| Pairs | 17 separated, 4 touching (mated faces) | 23 separated, 5 touching | 17 separated, 3 touching, **1 overlapping** |
| Interference | none | none | **cell / enclosure wall**: proven (`cavity_margin+interior_reach`) |
| Cell–board clearance (≥ 4 mm) | satisfied: bounding-box gap 6 mm, a lower bound (true 6.19 mm) | **violated: 3.308 mm** (GJK, exact interval), although the bounding boxes are 2 mm apart | **violated: 0.462 mm** |
| Containment in the enclosure cavity | all satisfied (board margin 2 mm, cell 0 mm: on the floor) | all satisfied; the PV is external, so not required inside | **cell violated: −23 mm** (120 mm cell, 114 mm cavity) |
| Bounding boxes overlapping without interference | 6 (every part with the enclosure) | 6 | 6, including board / cell |
| Verdict | `consistent_in_model` | `rule_violations` | `interference` |
| Volume cross-check (`science.evaluate_model`, 3 nested calls) | agrees, max rel. diff. 2.3e-15 | agrees, 3.9e-16 | agrees, 1.2e-15 |
| glTF | 7 meshes, 12 nodes, 180 triangles, 13 487 bytes | 8 meshes, 13 nodes, 192 triangles, 14 869 bytes | 7 meshes, 12 nodes, 180 triangles, 13 483 bytes |

K04 is the case the brief warns about. Judged by bounding boxes, the medium cell is 2 mm from
the board. The cell is round, so the board's top edge is √(15² + 6.4²) − 13 = 3.31 mm from its
surface. The engine reports 3.308 mm with an exact interval, never 2 mm, and never a collision.

### Traceability

Every part has the design component's id (`A3.C1` … `A3.C8`). Every dimension names its design
parameter (e.g. `C6_diameter`, halved to the radius and noted) and keeps its origin
(`assumed`), its synthetic source and the reference `design <id> v2 parameter <name>`. The
model links the design id and version, the configuration and the concept id.

The model tree is:

```
root → device
         ├── A3.C8 (envelope)
         ├── asm_energy
         ├── asm_information_and_control
         └── asm_structure
```

The 14-section report lists:

- the source design and concept;
- the conventions;
- the hierarchy;
- every dimension with its origin and parameter;
- the mates, interference, rules and design interfaces;
- the volume cross-check, staleness, export hash, limitations and version history.

It states that the export is not a CAD model and that passing checks is not manufacturability.

### Missing geometry

A draft that binds no sizes for some components leaves them unknown, each with the source it
needs. For the base values, the PV panel's three dimensions stay unknown with
`required_source` because only an option sets them. Missing parts are not drawn: they are
empty glTF nodes that keep their status.

When the agent tried to enter a size (`A3.C1.x = 99 mm`), it was refused:
`user_decision_required`, "only the user can enter or change a dimension value".

### Stale detection and synchronisation

The user changed the design's enclosure wall from 3 to 4 mm (design v2 → v3):

1. `geometry.status` reported `stale`. The only changed parameter was `C8_wall`, 3 → 4 mm.
   The geometry also reported `configuration_unavailable: K01`, because configurations are
   regenerated per design version, and listed `not_compared: C6_diameter, C6_length`. The
   geometry was unchanged.
2. `geometry.sync` was refused with `configuration_unavailable` (409) until the user
   regenerated the design's configurations.
3. After that, the agent synchronised: `changed_dimensions: [A3.C8.wall]`, 20 dimensions with
   `provenance_updated` (same values, now citing v3), placements and mates kept. The result is
   geometry version 3, `current`, still `consistent_in_model`.

## Security audit

- **Guardian.** All 8 tools need `geometry.analysis` (R0) and go through the tool service:
  argument validation (unknown fields refused), audit, persistence, and taint inspection of the
  text output. The nested volume cross-check needs `compute.structured`, as before. The REST
  routes run the tools as the owner. The download serves only an export that Guardian allowed:
  it is regenerated and served only if its SHA-256 matches.
- **No code execution, files, shell or network.** `vector.geometry` imports none of these, nor
  `numpy`, `scipy` or any CAD package. This is enforced by import-linter (24 contracts kept)
  and by a subprocess test with those packages blocked. Expressions sent to the scientific
  engine are fixed formulas with numeric case values.
- **No invented dimensions.** An unknown value stays unknown, and a required dimension that is
  left out is filled in as unknown. Agents cannot enter or change any dimension value: the
  check compares the resulting specification, so `dims`, `add`, `replace`, supplied specs and
  binding values are all covered. Sizes come only from the user or from design parameters
  with their provenance.
- **No silent updates.** The design never pushes changes into geometry, and only
  `geometry.sync` creates a synchronised version.
- **Bounded.** The limits are:
  - 120 parts, 40 assemblies, 120 mates, 120 rules, depth 8, 64 polygon vertices;
  - extents from 1 µm to 1 km, angles within ±360°, ids ≤ 32 characters;
  - 200 000 triangles and 8 MiB of buffer: the tessellation is halved, then the export is
    refused (413);
  - 8 nested calls per tool call, plus the tool service's depth and fan-out limits;
  - cancellation checked between nested calls;
  - inputs and outputs ≤ 400 kB, an inline glTF document ≤ 300 kB, report ≤ 120 k characters;
  - GJK ≤ 96 iterations, with a certified interval when it stops.
- **User-only actions.** Deleting a model and adding a memory reference are user-only; the API
  audits both.
- **No fabricated CAD.** No STEP, IGES or B-rep is produced; the capabilities route lists them
  as not supported.
- **Secret scan.** `scripts/scan_secrets.py`: 0 findings.

## Resource measurements (development container, Python 3.12)

| Measure | Value |
|---|---|
| Import of `vector.geometry` (checks, export, convert; cumulative) | 0.24 s |
| Process max RSS after that import | 111 MiB (pydantic and the design and scientific-unit modules it reuses) |
| Challenge, per configuration: create → update → check (+3 nested volume calls in the scientific worker) → export | 1.7–1.9 s (most of it the worker calls) |
| Challenge glTF documents | 13.5–14.9 kB, 180–192 triangles |
| Largest allowed model: 120 parts (boxes, cylinders, spheres, cones; rotated), 7 140 pairs | resolve 0.02 s, check 3.1 s (7 057 separated, 83 proven overlapping, 0 suspected), glTF export 1.1 s |
| — its glTF at 64 segments | 132 840 triangles, 3.3 MB document (limit 200 000 triangles / 8 MiB buffer) |
| — Python heap peak (tracemalloc) for resolve + check + export | 13.5 MiB |

No new dependency, base or optional. The library, checks, glTF export, report and the
volume cross-check all run in the base install.

## CAD kernel investigation

PyPI metadata only; nothing was installed:

| Package | Finding |
|---|---|
| `cadquery-ocp` 8.0.1.1.0 | 64.1 MB wheel, Apache-2.0, depends on VTK 9.6.2 |
| `build123d` 0.14.0 | needs `cadquery-ocp-novtk` and numpy ≥ 2 |
| `trimesh` 5.2.2 | MIT, needs numpy; meshes only |
| `manifold3d` 3.5.5 | 1.3 MB, needs numpy; mesh booleans |
| `pygltflib` 1.16.5 | glTF I/O only, not needed: the writer is about 200 lines |

Decision: **no kernel in V0**. STEP and B-rep are not fabricated from meshes. A kernel would
come as an optional `cad` extra in an isolated worker (see *Deferred* in the design doc).

## Changed tests (behaviour change, not weakening)

- `tests/test_tools.py::test_registry_validation_versions_and_health`: 78 → 86 tools (8
  geometry tools); "geometry" added to the expected categories.
- `tests/test_tools.py::test_tool_api`: 78 → 86 listed tools.

No other existing test was changed. `docs/roadmap.md` M2 count 20 → 21 (`geometry.engine`),
checked by `test_kernel.py::test_roadmap_counts_match_the_registry`.

## Test results and coverage

- **Full backend suite (scientific extra installed):** 1021 passed, 0 failed (7 min 40 s).
  Total line and branch coverage is 89 %.
- **`tests/test_geometry21.py`:** 22 tests. Coverage of `vector.geometry`,
  `vector.tools.geometry` and `vector.api.geometry` together is 88 %.

  | Module | Coverage |
  |---|---|
  | export | 97 % |
  | checks | 93 % |
  | transform | 92 % |
  | API | 90 % |
  | collide | 89 % |
  | convert | 89 % |
  | spec | 88 % |
  | report | 88 % |
  | tools | 88 % |
  | shapes | 87 % |
  | project | 86 % |
  | assembly | 82 % |

- **Base install (no sympy, mpmath, numpy, scipy or pint; no CAD package):**
  `test_geometry21.py` and `test_tools.py` give 47 passed and 0 skipped, including the
  challenge and its nested volume cross-checks. A subprocess test with the optional and CAD
  packages blocked (`OCP`, `cadquery`, `build123d`, `trimesh`, `pygltflib`, `manifold3d`,
  `vtk`) runs the library from specification to export and report, and asserts that none of
  them was loaded.
- **Static checks:** ruff check and format, mypy (278 source files) and import-linter (24 contracts,
  one new) are clean.

## CI

GitHub Actions run 47677351188, on commit `0b539a6` (the Day 21 implementation), passed every job:

| Job | Result |
|---|---|
| Backend (Python 3.12) | success |
| Backend (Python 3.13) | success |
| Backend scientific extras, simulation and engineering (Python 3.12) | success |
| Frontend | success |
| Security | success |

## Findings during development

The tests caught several issues, all fixed before commit:

- **Open sphere mesh.** The sphere mesh duplicated its pole vertices, so it was not a closed
  surface. The closed-mesh test found this; the mesh is now a UV sphere with single poles.
- **Bounding boxes understated the clearance.** In the challenge, the cell–board clearance
  looked like 2 mm by bounding boxes. The true value is 3.31 mm, because the cell is round.
  The test had expected 2 mm; the engine was right.
- **Convex pairs left unresolved.** In the 120-part stress model, 43 pairs of convex primitives
  were left `overlap_suspected`. A witness-point search and the Minkowski-octahedron proof were
  added, and all are now proven `overlapping`. `overlap_suspected` remains only for non-convex
  hulls.
- **Binding role ignored.** `convert.draft` ignored a binding's `role`, so the PV panel was
  treated as an internal component.
- **Staleness compared option values to base values.** When a configuration had vanished,
  staleness compared option-set values with base values. They are now listed as
  `not_compared`.
- **Sync over-reported changes.** `sync` reported a new provenance reference as a changed
  dimension; it is now counted separately.

## Remaining limitations

- **No CAD kernel.** There is no exact B-rep, booleans, fillets, STEP or IGES, drawings or
  tolerances. The export is for viewing only.
- **Interference is exact or certified for convex primitives.** For non-convex extrusions and
  hollow-box pairs, it can be `overlap_suspected` (hull-based). Distances are those of the
  idealised primitives, not of real parts.
- **Mates are rigid.** Contact and coincidence keep the part's orientation. There is no
  constraint solver, motion or tolerance stack-up.
- **Placement is not automated.** There is no packing or layout search.
- **Only volume.** No mass, centre of gravity or inertia.
- **Not manufacturing data.** Nothing assesses manufacturability, assembly sequence, sealing,
  thermal behaviour or sensor exposure.
