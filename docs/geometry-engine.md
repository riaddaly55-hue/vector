# Geometry & CAD Intelligence (V0, Day 21)

`vector.geometry` turns a parametric design ([design-engine.md](design-engine.md)) into a
structured, versioned geometric model. It covers:

- idealised primitives in a hierarchy of coordinate frames;
- relative placement by mates;
- validation, interference, clearance and containment checks that state the method behind
  every result;
- a glTF 2.0 visualisation export;
- staleness against the source design.

It is **not** a CAD system. There is no kernel, so it has no exact B-rep, booleans, fillets,
tolerances, drawings or STEP export. A model that passes its checks is consistent *in the
model*. That says nothing about manufacturability, and nothing here has been built or
measured.

## Layout

| Module | Role |
|---|---|
| `geometry/spec.py` | `geometry.spec.v0`: dimensions with provenance, parts, assemblies, mates, rules, limits |
| `geometry/transform.py` | rigid transforms (pure Python): composition, exact inverses, quaternions, validity |
| `geometry/shapes.py` | resolved primitives (metres): volume, support functions, bounding boxes, anchors, meshes |
| `geometry/collide.py` | interference: separating axes, GJK distance bounds, hollow-box cavities, containment |
| `geometry/assembly.py` | resolves dimensions, assembly frames and mates into world-placed shapes |
| `geometry/checks.py` | `geometry.checks.v0`: problems, missing geometry, pairs, rules, verdict |
| `geometry/export.py` | glTF 2.0 document and the structured `geometry.model.v0` |
| `geometry/convert.py` | drafts a geometry specification from a design, binding dimensions to its parameters |
| `geometry/project.py` | versions, changes, lifecycle, staleness and explicit synchronisation |
| `geometry/report.py` | the 14-section traceable report |
| `tools/geometry.py` | `GeometryService`, the 8 tools (`geometry.analysis`, R0) |
| `api/geometry.py` | REST routes under `/api/v1/geometry` |

`vector.geometry` sits between `vector.tools` and `vector.design` in the import layers. An
import-linter contract forbids it from importing:

- Guardian, persistence, providers, tools, agents or the web stack;
- processes, file system and dynamic-import modules;
- `numpy`, `scipy` and CAD packages (`OCP`, `cadquery`, `build123d`, `trimesh`).

It imports only the design specification's provenance types (`Origin`, `Source`, …), the
design unit scale and the dimension table.

## Conventions

| | |
|---|---|
| Axes | Right-handed, **Z up** |
| Internal unit | metre; every dimension keeps its own length unit (mm, cm, m, in, …) and is converted once |
| Primitives | centred on their local origin; cylinders, cones and extrusions along local Z, from −h/2 to +h/2 |
| Rotation | `rotation_deg = (rx, ry, rz)` in degrees about the **parent's fixed** X, then Y, then Z: `R = Rz·Ry·Rx` (each angle within ±360°) |
| Placement | a transform `(R, t)` maps child coordinates into the parent: `p_parent = R·p + t` |
| Composition | `compose(a, b)` applies `b` first, then `a`; world = parent world ∘ local |
| Inverse | exact: `(Rᵀ, −Rᵀt)`; tested for composition and reversibility |
| glTF | metres, right-handed, **Y up**; a single root node rotates −90° about X so that engineering Z appears up |

## Specification (`geometry.spec.v0`)

### Dimensions

Every dimension is an object with these fields:

| Field | Content |
|---|---|
| `value` | the number, or `None` when unknown |
| `unit` | a length unit, checked dimensionally |
| `origin` | the design origins: user_supplied, measured, manufacturer_specified, source_derived, calculated, estimated, assumed, unknown |
| `source` | provenance (kind, reference, note) |
| `parameter` | the design parameter the dimension is bound to |
| `required_source` | where an unknown value must come from |
| `note` | free text |

The rules:

- A dimension without a value **is unknown**, and an unknown dimension cannot carry a value.
- Values must be positive.
- A measured, manufacturer-specified or source-derived value needs a reference unless it is
  bound to a design parameter.
- An estimated value needs a note.
- A required dimension that is left out is filled in as unknown. It is never guessed.

### Primitives

| Kind | Required | Optional |
|---|---|---|
| `box` | x, y, z | |
| `hollow_box` | x, y, z, wall | |
| `cylinder` | radius, height | |
| `sphere` | radius | |
| `cone` (or frustum) | radius, height | top_radius |
| `extrusion` | height, and one profile | `radius` (circle), `x`+`y` (rectangle), or a simple `polygon` (≤ 64 vertices, `polygon_unit`) |

### Parts

Each part has these fields:

| Field | Content |
|---|---|
| `id` | a bounded identifier; `root` is reserved |
| `name` | display name |
| `component_id` | the design component it represents; its identity is preserved |
| `assembly` | the assembly it belongs to |
| `kind` | the primitive |
| `dims` | its dimensions |
| `placement` | a translation (`None` = unplaced) with its unit, rotation, origin and source |
| `role` | `component`, `envelope` or `external`; an external part, e.g. a solar panel on the lid, is not required to lie inside an envelope |
| `color` | optional |

### Assemblies

An assembly is a tree node with these fields:

- `parent`;
- `placement` (defaults to the parent's origin);
- `envelope`: a part that every component in the sub-tree must lie inside;
- `subsystem`: the design subsystem it represents.

Depth is at most 8. Cycles and undefined parents are problems.

### Mates

A mate places a part relative to another part's anchor. Anchors are:

- `center`;
- `±x`, `±y`, `±z`: the face centres of the local bounding box, with outward normals;
- `inner±x/y/z` on a hollow box: the cavity face centres, with normals pointing into the
  cavity.

`contact` puts the part's anchor on the target point, which is the target anchor plus `gap`
along its normal plus `offset` in the target's axes. The part keeps its own orientation, and
the two normals must be opposite; otherwise the mate is reported as `misaligned`.
`coincident` joins the points without the normal check.

Mates are applied in dependency order. A mate whose target is never placed, for example in a
circular chain, is a problem. A second mate on an already placed part is checked as a
constraint and reported as `satisfied` or `violated`, with its residual.

### Rules

| Rule | Meaning |
|---|---|
| `clearance` | `a` and `b` keep at least `min` apart |
| `contained` | `a` lies inside `b` (a box, or a hollow box's cavity) with at least `min` to its boundary |

Envelopes imply `contained` rules for every non-external part in the sub-tree. A rule is
`satisfied`, `violated` or `unknown`. It is never assumed satisfied when a part is unplaced or
incomplete.

### Limits

| Limit | Value |
|---|---|
| Parts | 120 |
| Assemblies | 40 |
| Mates | 120 |
| Rules | 120 |
| Depth | 8 |
| Polygon vertices | 64 |
| Design interfaces | 80 |
| Tessellation segments | 8–64 |
| Extents | 1 µm to 1 km |
| Pairs checked | ≤ 7 260 (120 parts) |

## Checks (`geometry.checks.v0`)

### Problems

These make the model **invalid**:

- invalid dimensions or transforms;
- undefined parts, assemblies, envelopes or mate targets;
- assembly cycles or depth beyond the limit;
- misaligned or inapplicable mates;
- hollow boxes whose walls meet;
- non-simple polygons.

### Missing geometry

Each unknown dimension is listed with the design parameter it is bound to and the source it
needs. A part with a missing dimension has no shape: it is neither checked nor drawn.

### Interference

Every pair of placed parts gets a precise outcome:

| Outcome | Meaning |
|---|---|
| `separated` | a positive distance between the parts |
| `touching` | within 1e-7 m |
| `overlapping` | proven interpenetration |
| `overlap_suspected` | the convex hulls of non-convex shapes (L-shaped extrusions, hollow boxes against each other) intersect, but real interference was not established |

Each result names its method:

- **`aabb`**: the bounding boxes are further apart than the clearance asked for. Their gap is
  a *lower bound* on the distance, and the result is never marked exact.
- **Separating axes** (15 axes): exact for two boxes; also gives the signed gap for hollow-box
  walls.
- **GJK** on support functions: a certified interval `[lower, upper]` on the distance between
  convex shapes (boxes, cylinders, spheres, cones, convex prisms). The lower bound is
  `v·w/|v|`.
- **Interior points**: overlap is proven by a point found strictly inside both shapes. The
  candidates are on the segment between the centres, on a grid over the bounding-box
  intersection, and at the midpoints of each shape's deepest points towards the other.
- **Minkowski octahedron** (convex pairs): copy B shifted by `t` meets A exactly when `t` lies
  in the Minkowski difference A − B. When GJK certifies that the six shifts ±τ along x, y and z
  all meet A, the octahedron they span lies in A − B (it is convex). So does the ball of radius
  τ/√3, and the penetration depth is at least τ/√3: overlap is proven, with a lower and an
  upper bound on the depth. If the sampled upper bound on the depth is within the contact
  tolerance, the pair is proven `touching`.
- **Hollow boxes**: a convex part's margin to the cavity is exact (support functions).
  Overlap with the wall is proven when the part reaches into the outer box but does not fit the
  cavity.

**Bounding-box overlap is not interference.** Pairs whose bounding boxes overlap but that do
not interfere are listed separately as `aabb_overlap_without_interference`. The verdict
never counts them as collisions.

The challenge below shows why this matters. A lying cylindrical cell's bounding box is 2 mm
from the board's, but the board's edge is 3.31 mm from the cell's surface.

### Verdict

| Verdict | Meaning |
|---|---|
| `invalid` | there are problems |
| `interference` | some pair overlaps or is suspected to |
| `rule_violations` | a hard rule is violated |
| `unresolved` | missing dimensions, unplaced parts or unknown rules remain |
| `consistent_in_model` | none of the above, in the model |

## Export

### glTF 2.0

The glTF document is JSON with an embedded buffer:

- **Hierarchy**: a root node (Z-up to Y-up), then the assembly nodes, then the part nodes,
  each part with its transform relative to its assembly.
- **Meshes**: one float32 `POSITION` accessor (with min and max) and uint32 indices per drawn
  part, closed and outward-facing; one material per part (envelopes translucent).
- **`extras.vector`** on every node: the stable part id, the component id, the status, the role
  and every dimension with its origin and parameter. The asset `extras` carry the geometry,
  design and concept ids, the units, the axes and the "not CAD" note.
- **Undrawn parts**: parts with missing dimensions or no position become empty nodes that keep
  their status. Nothing is drawn for geometry that is not known.

The output is deterministic: sorted, compact JSON. Its SHA-256 identifies the export. The
document is bounded to 200 000 triangles and 8 MiB of buffer. If the limits are exceeded, the
tessellation is halved down to 8 segments, and then the export is refused (413) rather than
truncated.

The document is **not stored**:

- `geometry.export` records its summary (sha256, nodes, meshes, triangles, bytes, segments,
  parts drawn and not drawn);
- the tool returns the document when it is under 300 kB;
- `GET /api/v1/geometry/models/{id}/export.gltf` regenerates it from the stored
  specification and serves it only if its SHA-256 matches the recorded export. After a change,
  the endpoint answers 409 until the model is exported again.

### `geometry.model.v0`

A structured representation, read with `geometry.inspect` section `model`. It holds the
assembly tree, the world placement of every part (millimetres, quaternions) and its
dimensions with their provenance.

### CAD kernel investigation

These packages were checked on PyPI; none was installed:

| Package | Finding |
|---|---|
| `cadquery-ocp` 8.0.1.1.0 | OpenCascade bindings: 64 MB wheel, depends on VTK 9.6 (Apache-2.0) |
| `build123d` 0.14.0 | needs `cadquery-ocp-novtk` and numpy ≥ 2 |
| `trimesh` 5.2.2 | MIT; needs numpy; mesh only, no exact solids |
| `manifold3d` 3.5.5 | 1.3 MB, needs numpy; mesh booleans |
| `pygltflib` 1.16.5 | glTF I/O only |

A reliable kernel is the only basis for STEP, B-rep, booleans and fillets. Even the slimmest
option is a large native dependency, unsuitable for the base install and for the Chromebook.
Therefore:

- glTF is written in pure Python;
- **STEP and other CAD exchange formats are not produced**: no fabricated STEP;
- a future optional extra (`cad`, with `cadquery-ocp-novtk` in an isolated worker, like the
  scientific worker) remains possible and is listed under Deferred.

## Design integration, staleness and synchronisation

`geometry.create` with `design_id` (and optionally `configuration` and `bindings`) drafts:

- a `device` assembly whose envelope is the enclosure component, when there is one (matched
  by name, or given by a binding with role `envelope`);
- one sub-assembly per design subsystem;
- **one part per design component, keeping the component id**.

Dimensions are bound to design parameters, never invented:

- explicit bindings, `{component: {kind, role, dims: {dimension: parameter name}}}`;
- or the naming convention `<C>_length/_width/_height` (box x, y, z), `<C>_wall`,
  `<C>_radius`, `<C>_diameter` (halved, which is recorded in the note), where `<C>` is the
  component's short id (`C6` for `A3.C6`).

A bound dimension copies the parameter's value, unit, origin and source. Its source reference
names the design, its version and the parameter. For a design configuration, the values come
from that configuration's options and variable levels. Anything unbound stays unknown, with
its `required_source`. A component whose bound size is zero in the chosen configuration (e.g.
no harvester) is left out, and a note says so. Parts are not positioned: placement is a design
decision recorded with placements or mates.

The model keeps these links: design id, design specification version, configuration and
concept id. It also records, in `bound`, the value, unit and origin of every design parameter
it read.

`geometry.status` compares the bound values with the current design. It reports `current`,
`stale` (with the changed parameters, and `configuration_unavailable` plus `not_compared` when
the design's configurations were regenerated) or `design_missing`. **It never changes the
geometry.**

`geometry.sync` is the only way to apply a design change. It creates a new geometry version:

- every bound dimension is re-read (`changed_dimensions`, plus `provenance_updated` for values
  that only now cite the new design version);
- new components are added as unplaced parts;
- parts whose component left the design are listed;
- placements, mates, rules and user-entered dimensions are kept.

A configuration that is not in the current design version is refused with
`configuration_unavailable` (409).

### Versions and lifecycle

Every change is a new specification version, recorded in the append-only `geometry_version`
table (migration 0017), with:

- the actor, the reason and the digest;
- the diff by group (parts, assemblies, mates, rules: added, removed, changed);
- the design version.

A change clears the derived results (checks, export, volume check) and returns the model to
`draft`. The lifecycle is `draft` → `checked` (valid checks) → `exported`. No state means
"manufacturable" or "built".

### Volume cross-check

`geometry.check` with `volume_check: true` re-computes every drawn primitive's volume from its
dimensions through `science.evaluate_model`:

- one nested call per primitive kind, at most 50 cases per call and 8 calls per tool call;
- each call is Guardian-checked and audited;
- cancellation is checked between calls.

The results are compared with the engine's values, and the status is `agrees`, `disagrees`,
`incomplete` or `not_run`. This checks the arithmetic, not the realism of the geometry. It
works in the base install: the numerical evaluator needs no optional package.

## Tools, API and agents

| Tool | Side effect | Purpose |
|---|---|---|
| `geometry.create` | compute | from a design (+configuration, bindings) or a specification |
| `geometry.update` | compute | placements, mates, rules, parts, assemblies (new version) |
| `geometry.check` | compute | validation, missing geometry, interference, rules, optional volume cross-check |
| `geometry.export` | compute | glTF 2.0 visualisation (summary; document when small) |
| `geometry.inspect` | none | overview, spec, checks, model, missing, export, volume_check, staleness, bound, links, versions, lifecycle |
| `geometry.status` | none | staleness against the source design |
| `geometry.sync` | compute | explicit regeneration from the current design |
| `geometry.report` | none | 14-section Markdown report |

All tools need the R0 capability `geometry.analysis`, go through the tool service and
Guardian, and have bounded input and output (400 kB). Extra arguments are refused.

**Only the user can enter or change a dimension value.** For other actors, the service
compares the dimension values of the resulting specification with the previous version's and
refuses any new or changed value with `user_decision_required` (403). This holds for a supplied
specification, explicit binding values, `update` dims, `add` and `replace`. Agents can:

- draft geometry from a design (values bound with provenance);
- add parts whose sizes stay unknown;
- place parts and add mates and rules;
- check, export, inspect, read the status and synchronise.

Deleting a model and adding a memory reference (`POST …/memory`, a system record with the
geometry id, version and digest) are user-only, audited actions.

### REST routes

All under `/api/v1/geometry`, token required:

| Method and path | Purpose |
|---|---|
| `GET /capabilities` | the tools and conventions |
| `POST /models` | create |
| `GET /models` | list |
| `GET /models/{id}` | read one model |
| `DELETE /models/{id}` | delete |
| `GET /models/{id}/versions` | versions |
| `GET /models/{id}/status` | staleness |
| `POST /models/{id}/update` | update |
| `POST /models/{id}/check` | check |
| `POST /models/{id}/export` | export |
| `GET /models/{id}/export.gltf` | download the export |
| `POST /models/{id}/sync` | synchronise |
| `POST /models/{id}/memory` | memory reference |
| `GET /models/{id}/report` | report |

The **Engineering Agent** (0.7.0) is offered all eight tools. It can request generation,
inspect assemblies, request checks, review dimensions, identify missing geometry and report
clearance and overlap findings. It cannot invent a missing dimension.

## Integration

| Engine | How |
|---|---|
| Design | the source of components, subsystems, interfaces and parameter values; geometry keeps the design id, version, configuration and parameter provenance |
| Concept-to-Reality | the concept id is carried from the design; components keep their architecture ids (`A3.C6`) |
| Engineering | the Engineering Agent runs the tools; design interfaces are copied and shown as realised by a mate or not |
| Scientific | the volume cross-check via `science.evaluate_model` |
| Simulation | none directly; geometry does not feed simulations in V0 |
| Memory | user-only memory references |
| Programming Intelligence | the module follows the same static, no-execution rules; nothing in geometry runs code |

## Security

- No code execution, no file system, no shell and no network: the library imports none of
  these, and import-linter enforces it.
- Every create, update, check, export and sync is a Guardian-checked tool call by an
  authenticated actor.
- The REST download serves only an export that Guardian allowed, verified by its hash.
- Every input is validated: bounded ids, units, values, angles, polygon simplicity, counts,
  depth, mesh size and output size.
- Nothing is sent anywhere or acted on outside the store.

## Deferred

- A CAD kernel (optional `cad` extra in an isolated worker): exact B-rep, booleans, fillets
  and chamfers, STEP and IGES exchange, drawings, tolerances and fits.
- Exact interference for curved non-convex shapes; swept volumes and motion.
- Mass properties beyond volume (materials, centres of mass, inertia).
- Fasteners, wiring and thermal paths.
- Feeding geometry into simulations.
- Automatic layout or packing (placement stays a user or agent decision recorded as mates).
