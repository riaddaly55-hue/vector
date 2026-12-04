# Scientific Computing Engine v0 (Day 13)

`vector.scientific` turns structured mathematical requests into computation records with an
honest verification status. It is a library: it does not import Guardian, storage, models,
agents, the tool layer or the web layer (an import-linter contract enforces this). The rest of
the application reaches it only through the `math.*` and `science.*` tools, so **Guardian
decides every computation**. Model providers have no path around the tools.

What it is **not**: a simulation engine, a numerical-modelling framework or a place to run
code. No FEM, CFD, ODE/PDE solvers, Monte Carlo or parameter sweeps exist. Integrating NumPy
and SciPy does not make those features exist.

## Architecture

```
agent / research / user ──► ToolService (math.*, science.*) ──► Guardian (compute.structured, R0)
                                    │
                                    ▼
                           ComputeService ──► scientific_computation (SQLite, migration 0011)
                                    │
                                    ▼
                    ComputeEngine (validate spec, check optional packages, digest)
                                    │
                                    ▼  JSON on stdin/stdout
             WorkerExecutor ──► python -I -m vector.scientific.worker   (separate process)
                                    │  isolate(): namespaces, rlimits, audit hook
                                    ▼
                    ops.symbolic | ops.numerical | ops.statistics | ops.units
```

| Module | Role |
|---|---|
| `expr.py` | the safe expression language (tokenizer, parser, limits, normalisation) |
| `specs.py` | one strict pydantic spec per operation (`extra=forbid`) |
| `catalog.py` | the fixed list of 14 operations (name → spec, module, function, packages) |
| `engine.py` | validation, dependency check, request digest, record assembly |
| `executor.py` | starts the worker, enforces wall time, cancellation and output caps |
| `worker.py` | applies OS restrictions, then runs one catalogue operation |
| `ops/*` | the computations and their verification checks |
| `verify.py` | `Check`, verification statuses |
| `records.py` | `computation.v0` record |
| `understand.py` | rule-based English/Arabic request → structured tool call |
| `availability.py` | which optional packages are installed (no import) |

## Expressions are data

Expressions are never evaluated with `eval`, `exec`, `compile`, `sympify`, `parse_expr` or
`lambdify` (a test parses the package and fails on any such call). `expr.py` tokenizes the
text and builds a tree of six node types (number, name, constant, negation, binary operator,
call) over a whitelist of functions (`sin`, `cos`, `exp`, `log`, `sqrt`, `abs`, `factorial`,
…) and constants (`pi`, `e`, `oo`). Attribute access, subscripts, strings, lambdas,
comprehensions, statements and unknown functions are syntax errors. `E` is an ordinary
variable (energy), never Euler's number.

SymPy objects are built from the tree with constructors (`to_sympy`). Numerical functions are
closures over `math` built from the tree (`compile_numeric`).

Normalisation (recorded in the record's `notes`): Arabic-Indic and Persian digits, `×`, `÷`,
`−`, superscripts, `π`, `√`, `∞`, Arabic comma/decimal separators, implicit multiplication
(`2x`), then NFKC.

## Operations and tools

| Tool | Package | What it does | Main verification |
|---|---|---|---|
| `math.simplify` | sympy | simplify, expand, factor, cancel, together, trigsimp | symbolic difference = 0; random-point comparison |
| `math.substitute` | sympy | substitute values/expressions | independent float evaluation of the original expression |
| `math.equivalent` | sympy | proof, counterexample or "undetermined" | symbolic proof or exact counterexample |
| `math.solve` | sympy | equations and systems (≤ 10), domain complex/real/positive | residual of each solution (50 digits); completeness invariant (partial) |
| `math.differentiate` | sympy | derivatives (order ≤ 10), optional point | independent mpmath numerical derivative |
| `math.integrate` | sympy | indefinite (differentiation check) and definite (mpmath quadrature check; labelled numeric fallback) | |
| `math.limit`, `math.series` | sympy | limits (direction), Taylor/Laurent series (order ≤ 12) | numerical sampling near the point (limit); comparison with the function near the expansion point (series) |
| `math.matrix` | sympy | determinant, inverse, eigen, rank, transpose, trace, rref, products, solve (≤ 8×8) | determinant by a second algorithm, A·A⁻¹ = I, residuals, invariants (partial) |
| `science.numerical` | numpy, scipy | evaluate, root (bracketing/open), integrate, differentiate, minimise, linear system, array ops | second independent method, residuals, condition number |
| `science.statistics` | none (scipy for inference) | describe, percentiles, correlation, covariance, regression, distribution, outliers | recomputation by a second formula |
| `science.unit_convert`, `science.quantity`, `science.dimensional_check` | pint | conversion, quantity arithmetic, dimensional consistency | independent exponent bookkeeping; round trip |

Every tool: input schema from its spec, output `ComputationOut`, risk R0, side effect
`compute`, timeout 60 s (above the worker's 15 s), capability `compute.structured` scoped to
the operation name, input ≤ 64 KB, output ≤ 400 KB. Being able to compute grants nothing
else: no `fs.*`, `net.*` or process capability is attached, and arguments outside the schema
are refused. `compute.sandbox` (arbitrary code, R3) exists in Guardian's catalogue and is
used by no tool.

Numerical results are never presented as exact: each carries `precision` (error estimate or
tolerance) and `convergence` (`converged`, `not_converged`, `exact`, `not_applicable`).
Library warnings (for example QUADPACK subdivision warnings) are kept in `warnings`.

Statistics keep `descriptive` and `inference` apart. Missing values (`null`) are removed and
reported, never imputed. Correlation and regression state that they describe association,
not causation, and list the model assumptions. Without SciPy, inference reads "not computed:
requires SciPy".

Units are never dropped: every quantity result carries its unit; incompatible dimensions give
a structured `dimension_mismatch` error with both dimensions; offset units (°C) in
multiplicative expressions are refused. Arabic unit names are mapped explicitly; ambiguous
ones (`م`: metre or minute) are refused rather than guessed.

## Verification statuses

| Status | Meaning |
|---|---|
| `computed` | no check was run |
| `numerically_verified` | at least one independent numerical check passed, none failed |
| `symbolically_verified` | a full-coverage symbolic check passed, none failed or inconclusive |
| `partially_verified` | checks passed but some were inconclusive, or all had partial coverage (invariants, samples) |
| `not_verified` | a check failed, or none passed (also every failed/timed-out/cancelled computation) |

Each `Check` records method, kind (symbolic/numerical), outcome (passed/failed/inconclusive),
coverage (full/partial), detail, residual and tolerance. Invariant checks (e.g. "the
polynomial has as many roots as its degree") are always partial coverage, so they never
produce `symbolically_verified` on their own.

## Computation record (`computation.v0`)

id, operation, status (`completed`, `failed`, `timed_out`, `cancelled`), original input,
normalised input, parameters, assumptions, input units, output, output units, method,
precision, convergence, verification (status, summary, checks), warnings, limitations,
errors, duration, library versions, limits, isolation report, reproducibility (request
digest over operation + canonical parameters + limits, Python version, platform,
deterministic flag, seed `20261204`, worker environment), origin (actor, tool execution,
research), created_at. Every outcome is persisted, including failures and cancellations.

## Worker isolation

**A restricted-builtins or AST whitelist is not a sandbox, and none is used as one.** The
engine does not execute arbitrary code at all: only the fixed catalogue runs, and its inputs
are validated specs. The worker is defence in depth around third-party library code:

| Property | How | Enforced? |
|---|---|---|
| Separate process | `python -I -m vector.scientific.worker`, own session/process group | yes |
| Environment | empty environment (thread caps, `PYTHONHASHSEED=0`), empty temporary working directory | yes |
| Network | `unshare(CLONE_NEWNET)` (as root) or `CLONE_NEWUSER\|CLONE_NEWNET` | only where the kernel allows it; otherwise reported as **not enforced** and the audit hook is the only barrier |
| Memory | `RLIMIT_AS` (768 MB; 512 MB low-memory) | yes |
| CPU | `RLIMIT_CPU` (12 s; 15 s low-memory) → `cpu_limit` | yes |
| Wall time | parent kills the process group after `timeout_s` → `timed_out` | yes |
| Cancellation | parent kills the process group → `cancelled` | yes |
| File writes | `RLIMIT_FSIZE=0`, audit hook refuses write-mode opens, removal, rename | yes |
| Processes | audit hook refuses `fork`/`exec`/`subprocess`; `RLIMIT_NPROC=0` (not effective as root) | audit hook only as root |
| Open files | `RLIMIT_NOFILE=64` | yes |
| Core dumps | `RLIMIT_CORE=0` | yes |
| File reads | not restricted by the OS; the worker accepts no paths | **no** |
| Output | capped (`max_output_bytes`) → `output_too_large` | yes |

The audit hook is a tripwire installed after the libraries are imported, not a security
boundary. `GET /api/v1/science/isolation` starts a worker that **attempts** each forbidden
action (network connect, file write, socket, process) and reports what actually happened.
In the development container all four were refused and the network namespace was enforced.

Arbitrary model-generated Python remains disabled. Enabling it later needs a genuinely
isolated worker (container/VM or seccomp + namespaces with a read-only filesystem), which
V0 does not have.

## Limits

| Limit | standard | low_memory |
|---|---|---|
| expression characters / nodes / depth | 2000 / 400 / 40 | 2000 / 250 / 40 |
| integer digits / exponent | 40 / 200 | 40 / 200 |
| variables / equations | 10 / 10 | 10 / 10 |
| symbolic matrix dimension | 8 | 6 |
| numerical matrix dimension / array items | 200 / 100 000 | 100 / 20 000 |
| iterations | 1000 | 500 |
| wall time / CPU / memory | 15 s / 12 s / 768 MB | 20 s / 15 s / 512 MB |
| output | 200 KB | 100 KB |

One worker runs at a time (`max_parallel=1`). Settings: `compute_enabled` (default true),
`compute_profile` (`standard`, or `low_memory` in the `edge-lite` profile).

## Optional dependencies

The base install has none of these; every operation that needs a missing package returns a
`dependency_unavailable` record and the tool health says how to install it.

```bash
uv sync --extra scientific
```

| Extra | Packages (locked) | Installed size | Import cost (measured) |
|---|---|---|---|
| `symbolic` | sympy 1.14.0, mpmath 1.3.0 | ≈ 30 MB | ≈ 60 MB RSS, 0.26 s warm |
| `numerical` | numpy 2.5.5, scipy 1.18.1 | ≈ 165 MB | ≈ 120 MB RSS, 1.7 s cold |
| `units` | pint 0.26.2 (+ flexcache, flexparser, platformdirs) | ≈ 2 MB | ≈ 46 MB RSS |
| `scientific` | all of the above | | |

All are BSD/MIT-licensed, free and offline. The application process never imports them; only
the worker does, and only what the operation needs. A worker round trip took 0.5–1.1 s in
the development container.

**Chromebook (Celeron, 4 GB):** use `edge-lite` (low-memory limits, one worker). `symbolic`
and `units` are reasonable; `numerical` costs ≈ 165 MB disk and ≈ 120 MB per worker. Install
only the extras you need. These figures were measured on the development container, not on
a Chromebook.

## API (`/api/v1/science`, token required)

| Method | Path | Purpose |
|---|---|---|
| GET | `/status` | limits, packages, operations, `arbitrary_code_execution: disabled` |
| GET | `/isolation` | run the isolation probe |
| GET | `/computations` | list records (filter by operation, execution, research) |
| GET | `/computations/{id}` | full record |

There is no compute endpoint: computations run through `POST /tools/proposals` or
`POST /research/{id}/computations`, both through Guardian.

## Limitations

* No simulation, ODE/PDE, optimisation beyond scalar/Nelder–Mead, Monte Carlo or sweeps.
* Request understanding is rule-based: it structures simple English/Arabic requests
  ("solve …", "حل …", "convert 5 km to m", "mean of …") and returns nothing otherwise. Arabic
  letters are not accepted as variable names.
* Solving non-polynomial equations may return an incomplete solution set; completeness is then
  "inconclusive", never assumed.
* Verification checks the computation, not the modelling: a correct computation on wrong
  inputs is still wrong. A computation cannot establish the truth of its input assumptions.
* File reads in the worker are not blocked by the OS. Network isolation depends on the kernel
  allowing namespaces; where it does not, the report says so.
* The planning templates still describe `compute.sandbox` as a later milestone; that is
  accurate (arbitrary code remains disabled).
* Coverage tools do not instrument the worker subprocess, so `ops/*` and `worker.py` show 0 %
  line coverage although the tests exercise them through the worker.
