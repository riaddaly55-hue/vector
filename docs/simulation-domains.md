# Simulation domains: structural and thermal (WP-SIM)

Two simulation domains in `vector.simulation`, next to the ODE engine ([simulation.md](simulation.md)):

| Tool | Specification | What it computes |
|---|---|---|
| `science.simulate_structural` | `simulation.structural.v0` (`structural_spec.py`) | 2D linear-elastic frame/truss: displacements, reactions, member axial forces, shears, bending moments, max combined stress, safety factor against yield, Euler buckling factor |
| `science.simulate_thermal` | `simulation.thermal.v0` (`thermal_spec.py`) | 1D/2D steady or transient heat conduction: temperature field, boundary heat flows, energy balance, probe histories |

Both are written in **pure Python** (`requires=()`), so they work in the base install without
NumPy or SciPy. They are catalogue operations (`simulation/operations.py`). Each run goes through
the same path as `science.simulate_ode`: ToolService, then Guardian (`compute.structured`, risk R0,
read-only compute, no approval needed, like every compute tool), then the isolated,
resource-limited computation worker. The result is a `ComputationRecord` persisted in
`scientific_computation`. Every summary carries the statement that a simulation cannot
establish that its model represents the real object.

## Units

The units are SI and fixed (`"units": "SI"`). Structural: m, N, Pa, N·m, N/m, rad, with
counter-clockwise rotations and moments positive. Thermal: m, s, W/(m·K), kg/m³, J/(kg·K),
W/m² (a heat flux is positive *into* the body), W/(m²·K), W/m³. Temperatures are in K or °C
(`temperature_unit`). The equations are linear in temperature, so only differences matter. In
1D, heat flows are per m² of cross-section; in 2D, per metre of depth. The result echoes
these units.

## Structural model

* Elements: `bar` is pin-ended and axial-only (EA/L). `beam` is an Euler–Bernoulli frame
  element (EA/L plus cubic Hermite bending EI).
* Supports: any combination of `ux`, `uy`, `rz`.
* Loads: nodal `fx`, `fy`, `mz`. Uniform distributed loads apply to beams only, in the
  `global_x|global_y|local_x|local_y` direction, enter as consistent nodal loads, and are
  subtracted again as fixed-end forces when the member forces are recovered.
* Solver: the direct stiffness method. Nodes are renumbered by reverse Cuthill–McKee, and the
  band is factorised by Cholesky (`simulation/linalg.py`). A non-positive pivot is reported as
  a **mechanism** (`invalid_request`, `reason: mechanism`, with the node and DOF). A moment
  applied to a bar-only node is refused.
* Stress: the code evaluates |N|/A + |M|·c/I at 41 points per member plus the moment
  extremum. It needs `extreme_fibre` (c); if c is missing, the result states that bending
  stress was not computed. The safety factor is yield / max stress. Euler buckling is given as
  π²EI/L² (pinned–pinned) for compressed members that have I > 0.

Verification checks in the result:

* `residual`: |K u − F| at every free DOF (full). For these elements, nodal results are exact
  in beam theory.
* `invariant`: global equilibrium in Fx, Fy and M. The load resultants are computed straight
  from the specification, not from the assembled vector.
* `analytical_comparison`: runs only when the model is a straight chain along x and matches a
  textbook case. It compares the elastic curve at every node and the maximum moment.
  * Cantilever with a tip load: tip deflection PL³/3EI, moment PL.
  * Cantilever with a uniform load: tip deflection wL⁴/8EI.
  * Simply supported beam with a uniform load: midspan deflection 5wL⁴/384EI, moment wL²/8.
  * Simply supported beam with a central point load: midspan deflection PL³/48EI.
  * Axial bar (one or more segments): δ = P·Σ L/(EA).

## Thermal model

* The method is a vertex-centred finite volume on a uniform grid: `nx` (and `ny`) nodes,
  boundaries included, with half or quarter control volumes at edges and corners. It conserves
  energy and reproduces every 1D steady quadratic profile exactly.
* Boundary types are `temperature`, `heat_flux` and `convection` (`h`, `ambient`). The left
  and right sides cover x; the bottom and top sides cover y in 2D. A corner node between two
  different fixed temperatures is held at their mean, with a warning.
* Transient schemes:
  * `implicit_euler` (default, unconditionally stable).
  * `crank_nicolson`: warns when the step is large enough for oscillations to be possible.
  * `explicit_euler`: refused when `time_step` > min Cᵢ/Kᵢᵢ. The limit is returned, and
    `diagnostics.stability` reports the ratio.
* A steady problem with only flux boundaries is rejected, because its temperature level is
  undetermined.

Verification checks in the result:

* `residual` (steady, partial).
* `invariant`: the energy balance. Steady: boundary inflow + generation = 0. Transient:
  ∫(inflow + generation) dt = Δ(stored energy), integrated with the scheme's own θ-weighting.
* `analytical_comparison` (full) covers the following cases:
  * 1D steady with any pair of boundary types and generation, through the closed-form
    quadratic: linear or parabolic. The scheme is exact here, so the bound is rounding
    (1e-7 of the range).
  * 2D steady that reduces to 1D, because one pair of sides is insulated.
  * 2D steady rectangle with uniform generation and all sides at one temperature (Fourier
    series).
  * 1D transient semi-infinite solid (erfc), used while the two ends do not feel each other.
  * 1D transient finite slab, by Fourier series: both faces held, or one held and one
    insulated.
  * 2D transient rectangle with all sides held (product of slab series).

  Cases with a discretisation error are bounded by `check_tolerance` × the temperature range.
* `tolerance_refinement`:
  * Steady: an independent solve on a grid with half the resolution, giving a Richardson
    estimate of the spatial error (full).
  * Transient: a run with half the time step, giving a temporal error estimate (partial: the
    spatial error is not included).
  * If a refinement run would exceed the budget, it is not run and the check is
    `inconclusive`.

## Limits (bounded requests)

* Schema limits apply everywhere.
  * Structural: ≤ 300 nodes, ≤ 600 elements, ≤ 600 loads of each kind.
  * Thermal: 1D ≤ 5001 nodes, 2D ≤ 10 201 nodes, ≤ 100 000 steps, ≤ 10 probes, ≤ 500
    history points.
* The worker applies a stricter operation budget per resource profile. It is estimated before
  any work starts and reported as `limit_exceeded`.
  * Structural: 300 nodes and 6e7 factorisation operations (standard profile); 150 nodes and
    2e7 (low-memory profile).
  * Thermal: 1.2e8 operations for all runs together (standard profile); 4e7 (low-memory
    profile).
* The worker's CPU, memory, wall-clock and output limits apply on top. If a 2D field is too
  large for the output limit, it is reported at a stride (stated in `grid.field_stride` and
  in a warning). Statistics, checks and probes always use the full grid.

## Use

Through the tool service (agents, `POST /tools/proposals`), or through the REST router in
`vector/api/simulation_domains.py`:

```
POST /api/v1/simulation-domains/structural   {"specification": {...}, "research_id"?: "..."}
POST /api/v1/simulation-domains/thermal      {"specification": {...}}
GET  /api/v1/simulation-domains[?domain=structural|thermal]
GET  /api/v1/simulation-domains/{id}               overview (bounded)
GET  /api/v1/simulation-domains/{id}/result        full stored result
GET  /api/v1/simulation-domains/{id}/specification
GET  /api/v1/simulation-domains/{id}/verification
POST /api/v1/simulation-domains/{id}/memory        owner reference into project memory
```

Minimal cantilever:

```json
{"name": "cantilever",
 "nodes": [{"id": "a", "x": 0, "y": 0}, {"id": "b", "x": 2, "y": 0}],
 "materials": [{"id": "steel", "elastic_modulus": 2e11, "yield_strength": 2.5e8}],
 "sections": [{"id": "s", "area": 0.01, "second_moment": 8e-6, "extreme_fibre": 0.1}],
 "elements": [{"id": "e", "type": "beam", "start": "a", "end": "b", "material": "steel", "section": "s"}],
 "supports": [{"node": "a", "ux": true, "uy": true, "rz": true}],
 "point_loads": [{"node": "b", "fy": -1000}]}
```

Plane wall:

```json
{"name": "wall", "length": 0.5, "nx": 11, "material": {"conductivity": 2},
 "boundaries": {"left": {"type": "temperature", "temperature": 400},
                "right": {"type": "convection", "h": 10, "ambient": 290}}}
```

## Tests

`backend/tests/test_simulation_domains.py` (39 tests) covers:

* The analytic cases above, with tight tolerances: about 1e-10 relative for the beam and bar
  cases and 1e-8 to 1e-9 for the 1D steady cases, with references computed in the test.
* A truss checked by the method of joints, and equilibrium of an inclined portal frame with
  mixed loads.
* Transient erfc and Fourier-series cases for both implicit schemes, enforcement of the
  explicit stability limit, a 2D Poisson series and the 2D product solution.
* Rejection of invalid input and mechanisms, and the limits of both profiles.
* Execution in the real isolated worker, and the ToolService/Guardian path with persistence
  across a restart.
* The REST router.

## Limits of what is real

* Structural: first-order, linear-elastic, small-displacement analysis with Euler–Bernoulli
  members. There is no shear deformation, P-delta, plasticity, connection flexibility,
  lateral-torsional or local buckling, dynamics, member releases, support settlements or
  springs. Buckling is a pinned–pinned estimate only.
* Thermal: constant properties, conduction only (no radiation or phase change), boundary
  conditions constant in time, uniform grids, rectangular 2D domains only. The discretisation
  error is estimated, not rigorously bounded, except in the exact 1D steady cases.
* Neither domain can establish that its model represents the real object.
