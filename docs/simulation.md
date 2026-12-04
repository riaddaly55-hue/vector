# Scientific Simulation Engine v0 (Day 14)

`vector.simulation` runs **declared** systems of ordinary differential equations as
initial-value problems. A simulation is a structured, validated specification (data, not code)
that is executed by SciPy's `solve_ivp` inside the isolated, resource-limited computation worker
of the Scientific Computing Engine ([scientific.md](scientific.md)). Every simulation is a tool
call (`science.simulate_ode`) decided by Guardian, persisted with its specification, solver
report, verification and warnings, and reported separately from evidence.

**A simulation computes the consequences of its assumptions. It cannot establish that those
assumptions (the equations, the parameter values, the initial state) represent reality.** This
statement is attached to every simulation record, API response, agent finding and research
report section.

## Architecture

```
agent / API / research ──► ToolService ──► Guardian (compute.structured, R0)
                                │
                                ▼
                     ComputeEngine (vector.scientific.engine)
                       validate SimulationSpec + resource pre-checks
                                │  JSON request (spec, limits)
                                ▼
          WorkerExecutor ── governance: max workers, queue, aggregate memory, hard cap
                                │
                                ▼
   python -I -m vector.scientific.worker   (own process group, empty env, rlimits,
                                            network namespace, audit hook)
        vector.simulation.ode.run ─► closures over math compiled from expression trees
                                ─► scipy.integrate.solve_ivp (+ refinement solve)
                                │  JSON result (capped)
                                ▼
     ComputationRecord (computation.v0) persisted in scientific_computation (migration 0011)
```

| Module | Role | Imports |
|---|---|---|
| `simulation/spec.py` | `SimulationSpec` (`simulation.ode.v0`), strict validation | scientific (expr, specs) only |
| `simulation/ode.py` | resource checks, compilation, solve, verification (runs **only** in the worker) | numpy/scipy lazily |
| `simulation/operations.py` | registers `science.simulate_ode` as a catalogue operation | |
| `simulation/summary.py` | bounded overviews, text and data windows for tools, API, reports | |
| `simulation/understand.py` | rule-based EN/AR reading of explicit simulation requests | |

`vector.simulation` is a library layer between `vector.tools` and `vector.scientific`. An
import-linter contract forbids it to import Guardian, storage, models, agents, the web layer,
the executor or the engine; another forbids agents to import `simulation.ode`. The catalogue
lists the operation by module path, and the worker imports it by that fixed name: the
extension list is a constant in code, not configuration.

## Specification (`simulation.ode.v0`)

```json
{
  "name": "harmonic oscillator",
  "independent_variable": "t",
  "states": [{"name": "x", "initial": 1.0, "unit": "m"}, {"name": "v", "initial": 0.0}],
  "equations": {"x": "v", "v": "-w**2*x"},
  "parameters": [{"name": "w", "value": 2.0, "unit": "1/s"}],
  "t_span": [0, 10],
  "solver": "DOP853",
  "rtol": 1e-8,
  "atol": 1e-10,
  "output_points": 201,
  "invariants": [{"name": "energy", "expression": "v**2/2 + w**2*x**2/2", "tolerance": 1e-6}],
  "reference": [{"state": "x", "expression": "cos(w*t)"}],
  "metadata": {"source": "textbook example"}
}
```

| Field | Type / bound | Default |
|---|---|---|
| `schema_version` | `"simulation.ode.v0"` | |
| `name` | 1–80 characters | required |
| `independent_variable` | identifier | `t` |
| `states` | name, finite `initial`, optional `unit`, `description` | required, ≥ 1 |
| `equations` | one safe expression per state: `d(state)/d(t) = expression` | required |
| `parameters` | name, finite `value`, optional `unit`, `description` | `[]` |
| `t_span` | `[t0, t1]`, finite, `t1 > t0` | required |
| `solver` | `RK45`, `RK23`, `DOP853`, `Radau`, `BDF`, `LSODA` | `RK45` |
| `rtol` / `atol` | `[1e-12, 0.1]` / `[1e-15, 1]` | `1e-6` / `1e-9` |
| `t_eval` | strictly increasing times inside the span | none |
| `output_points` | evenly spaced output points (when no `t_eval`) | 101 |
| `max_step` | `> 0`, `≤` span length | none |
| `invariants` | ≤ 10 conserved quantities with a relative tolerance | `[]` |
| `reference` | known analytical solutions of states, in `t` and parameters only | `[]` |
| `independent_unit`, `metadata` | labels only (≤ 20 metadata entries) | |

Unknown fields are rejected. Validation, all before a worker starts:

* names are identifiers, not function or constant names, and unique across the independent
  variable, the states and the parameters (duplicates rejected);
* exactly one equation per state; an equation for an unknown state is rejected;
* equations and invariants may reference only the independent variable, the states and the
  parameters; references only the independent variable and the parameters (unknown or missing
  variables rejected with the offending names);
* every expression parses in the safe expression language (syntax errors rejected with
  position);
* all numbers finite (`NaN`/`inf` rejected); output times strictly increasing inside the span.

Expressions are parsed into trees by `vector.scientific.expr` and evaluated by closures over
Python's `math` built from those trees. **No `eval`, `exec`, `sympify`, `lambdify` or generated
code** is used anywhere.

Units are labels: they are recorded and reported (`input_units`) but no dimensional analysis is
performed (`science.units` exists for explicit conversions).

## Solvers and numerical methods

| Solver | Method | Use |
|---|---|---|
| RK45 | explicit Runge–Kutta 5(4), Dormand–Prince | non-stiff (default) |
| RK23 | explicit Runge–Kutta 3(2), Bogacki–Shampine | non-stiff, loose tolerances |
| DOP853 | explicit Runge–Kutta 8(5,3) | non-stiff, tight tolerances |
| Radau | implicit Runge–Kutta Radau IIA, order 5 | stiff |
| BDF | backward differentiation formulas, orders 1–5 | stiff |
| LSODA | Adams/BDF with automatic stiffness switching (ODEPACK) | unknown stiffness |

Implicit solvers use finite-difference Jacobians (no symbolic Jacobian). If an explicit solver
spends more than a quarter of the evaluation budget, the result carries a warning that the
system may be stiff. Output values are rounded to 12 significant digits.

## Verification

Statuses come from the scientific engine vocabulary. **A simulation is never
`symbolically_verified`.** Checks:

| Check | Meaning | Coverage |
|---|---|---|
| `solver_status` | the solver reported success | partial (says nothing about accuracy) |
| `finite_values` | every returned value is finite | partial |
| `initial_conditions` | the trajectory starts at the specified state | partial |
| `tolerance_refinement` | an independent second solve at 100× tighter `rtol`/`atol` agrees within `100 × (atol + rtol·|y|)` at every output point; the difference is reported as `estimated_global_error` | full numerical |
| `invariant` | each declared conserved quantity stays within `tolerance · max(1, |I(t0)|)` | partial |
| `analytical_comparison` | where a reference solution is given, agreement within the same bound | full numerical |

Status (`vector.scientific.verify.status_of`): any failed check gives `not_verified`;
`numerically_verified` only when every check passed and at least one of them is a full check;
otherwise `partially_verified`. A refinement that cannot finish within the evaluation budget is
`inconclusive` (never a pass), so the simulation is at most `partially_verified`.
Tests compare against closed-form solutions (exponential decay and growth, harmonic oscillator,
a coupled linear chain); in production the analytical comparison runs only when the
specification supplies a reference.

Verification checks the numerical solution of the **declared** model. It does not validate the
model.

## Result (`simulation.result.v0`)

`t`, `states` (per-state series), `final`, `range` (min/max), `points`; `solver` (method,
description, success, status, message, `nfev`, `njev`, `nlu`, `rhs_evaluations`,
`refinement_evaluations`, `solve_ms`); `tolerances`; `diagnostics` (`estimated_global_error`,
invariant drift, `reference_max_error`, sizes). The surrounding `computation.v0` record adds the
specification, normalized form, verification, warnings, limitations, library versions, limits,
duration, isolation report, request digest (reproducibility) and origin.

Failures are records too, with a code: `invalid_arguments`, `limit_exceeded` (inputs, estimated
output size or evaluation budget), `non_finite` (division by zero, overflow or domain error in a
derivative, with the state and time), `solver_failed` (solver message, time reached,
evaluations), `timed_out`, `cpu_limit`, `memory_limit`, `output_too_large`, `cancelled`,
`capacity_exhausted`, `dependency_unavailable`.

## Limits

Enforced by the engine itself, before and during the solve, independently of SciPy:

| Limit | standard | low_memory (`edge-lite`) |
|---|---|---|
| states | 20 | 8 |
| parameters | 30 | 15 |
| nodes per expression / all expressions | 400 / 2000 | 250 / 800 |
| output points | 2000 | 500 |
| right-hand-side evaluations (solve + refinement) | 200 000 | 50 000 |
| estimated output size | 200 KB | 100 KB |
| wall time / CPU / address space per worker | 15 s / 12 s / 768 MB | 20 s / 15 s / 512 MB |
| simultaneous workers / queued requests | 2 / 4 | 1 / 2 |
| sum of worker memory limits | 1536 MB | 512 MB |

The evaluation budget is counted in the right-hand-side closure and stops the solver when spent.
Output size is estimated from states × points before solving. The worker additionally runs under
OS limits and the executor's governance (see [scientific.md](scientific.md#worker-governance)).

Measured in the development container (standard profile; not a Chromebook):

| System | Solver | RHS evals | refinement evals | Peak worker RSS |
|---|---|---|---|---|
| decay `N' = -λN` | RK45 | 92 | 206 | ≈ 105 MB |
| oscillator | DOP853 | 3218 | 7760 | ≈ 106 MB |
| Lotka–Volterra | RK45 | 1346 | 3230 | ≈ 106 MB |
| 3-state chain | LSODA | 223 | 285 | ≈ 105 MB |
| Robertson (stiff) | BDF | 383 | 916 | ≈ 106 MB |

A worker round trip took ≈ 1.3–1.5 s, mostly importing NumPy/SciPy. Results were 6–10 KB at
101 points. Robertson with RK45 exhausts the 200 000-evaluation budget (`limit_exceeded`, ≈
4.4 s) and `y' = y²` blows up near `t = 1` (`solver_failed` or `non_finite`).

## Security

* `science.simulate_ode` requires only `compute.structured` (R0). It accepts no paths, URLs or
  code; its output is data. It grants no file, network, shell, Python or extra Guardian
  permission.
* Every call goes through `ToolService` and Guardian; the REST route submits a tool call too
  (there is no direct execution endpoint). With tools disabled the route returns 403.
* The specification is validated twice (in the application and in the worker). Arbitrary
  Python execution remains disabled.
* Isolation is the scientific worker's: see [scientific.md](scientific.md#worker-isolation) for
  what is and is not enforced (notably, file **reads** are not blocked by the OS).

## Integration

* **Tool:** `science.simulate_ode` (registered from the catalogue; 29 tools total). Its
  deliverable carries `simulation_id`, name, specification digest, final values and warnings.
* **Agents:** Mathematics, Scientific and Data Analysis are offered the tool. When an objective
  states a simulation explicitly (e.g. "simulate dN/dt = -k*N with N(0)=100, k=0.3 from t=0 to
  10", or the Arabic equivalent with "حاكِ"/"محاكاة"), the rule parser builds a specification
  and the agent proposes it as a tool call; agents never write code. The finding names the
  simulation id, specification digest and verification status, with the reality statement as an
  uncertainty. The Verification agent flags simulations that are not `numerically_verified`
  (`needs_review`). The Coordinator's consolidation lists computations and simulations.
* **Research:** `POST /research/{id}/computations` with `science.simulate_ode` links a
  simulation to a research. Reports have a separate **Simulations** section (and a
  `simulations` list) that states that a simulation is not evidence; simulations never become
  evidence, literature claims, findings or hypotheses.
* **Persistence:** the existing `scientific_computation` table (migration 0011); no new
  migration.

## API (`/api/v1/simulations`, token required)

| Method | Path | Purpose |
|---|---|---|
| POST | `` | body `{specification, research_id?, purpose?, inputs_from?}`; runs the tool through Guardian (201) |
| GET | `` | list (filter `research_id`, `limit`, `offset`) |
| GET | `/{id}` | overview: status, verification, equations, parameters, solver report, final values, warnings |
| GET | `/{id}/specification` | specification, normalized form, request digest, libraries, limits |
| GET | `/{id}/data` | bounded window: `offset`, `limit ≤ 1000`, `states`; 409 if the simulation did not complete |
| GET | `/{id}/verification` | checks, diagnostics, solver report, warnings, limitations, isolation |

## Installation

Simulation needs NumPy and SciPy (the `numerical` extra; `scientific` includes it):

```bash
uv sync --extra numerical
```

Without them the tool reports itself unavailable and a request returns
`dependency_unavailable`/`tool_unavailable`; the rest of the application is unaffected (the base
install is tested in CI).

## Examples

```bash
curl -s -X POST "$BASE/api/v1/simulations" -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"specification": {"name": "decay", "states": [{"name": "N", "initial": 100}],
       "equations": {"N": "-lam*N"}, "parameters": [{"name": "lam", "value": 0.3}],
       "t_span": [0, 10], "reference": [{"state": "N", "expression": "100*exp(-lam*t)"}]}}'
```

```bash
curl -s "$BASE/api/v1/simulations/$ID/data?offset=0&limit=50&states=N" -H "Authorization: Bearer $TOKEN"
```

## Test evidence

`tests/test_simulation.py` (40 tests) and `tests/test_scientific_ops.py` (79 tests) run through
the real isolated worker in CI's "Backend scientific extras and simulation" job; the base-install
jobs run the same files with the extras absent (simulation tests skip, the base-install test
runs). Details, coverage (split by layer) and the acceptance mapping:
[verification/day14-simulation.md](verification/day14-simulation.md).

## Limitations

* ODE initial-value problems only. No PDE, FEM, CFD, DAE, delay or stochastic equations, events
  (stopping conditions), parameter sweeps, Monte Carlo, sensitivity analysis or fitting.
* Units are labels; there is no dimensional consistency check.
* Finite-difference Jacobians only; large stiff systems are limited by the state and evaluation
  limits.
* The tolerance-refinement check estimates numerical error; it cannot detect an error common to
  both solves (e.g. a wrong model, or a solution branch both solves follow).
* Request understanding is rule-based and needs every derivative, initial value, parameter and
  the span stated explicitly; otherwise nothing is proposed.
* Memory and timing figures were measured in the development container, not on a Chromebook.
* A simulation cannot establish that its assumptions represent reality.
