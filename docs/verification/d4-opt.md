# Directive #4 — capability 3: structural optimization

Status, 2026-12-21: implemented and verified as shown below. Security audit (risk LOW) and
independent review (REJECT, with 5 blockers) were both done, and every blocker and finding was
fixed; see "Review and audit fixes" at the end.

## What it does

The tool is `forge.optimize` (Guardian class R0, capability `forge.compute`). It runs operation
`opt.solve` in the isolated forge worker, with the same sandbox, rlimits and job directory as FEA.
It solves three kinds of problem.

| Kind | Method | Generic benchmarks |
|------|--------|--------------------|
| `truss` | Minimum weight of a 2D pin-jointed truss under stress limits (tension and compression), optional nodal displacement limits, several load cases and optional design-variable linking. Linear stiffness method with SciPy SLSQP on member areas, started from three points; the lightest feasible result is restarted. | `three_bar`, `ten_bar` (stress and displacement limits), `ten_bar_stress` (stress limits only), or a custom truss |
| `topology` | 2D minimum compliance: SIMP (p = 3), linear density filter, Heaviside projection with β doubling from 1 to 32, and the optimality-criteria update. Plane-stress Q4 elements with E = 1, ν = 0.3. Same structure as the 88-line code of Andreassen et al. (2011). | `mbb` (half MBB beam), `cantilever`, `tie_bar` (has a closed form) |
| `fea_sizing` | One cantilever dimension (height or width) is chosen so that a 3D FEA quantity (tip deflection or peak von Mises stress) meets a limit. Illinois (modified regula falsi) steps in log–log space; each step is a real gmsh + CalculiX run of `fea.solve` (worker allowlist, solver timeout). | cantilever height for a 1 mm tip deflection |

Grid limits: at most 12 000 topology elements, 30 truss nodes, 40 members, 4 load cases and
10 FEA runs. The truss limits are small because SLSQP differentiates the constraints by finite
differences (one stiffness solve per variable): the reviewer measured 58 s for 51 members.
Topology stops at 80 % of the job time and FEA sizing shares the job's solver time across its
runs. Either way the result is a labelled "not converged" or `time_budget` failure, not a
worker kill. A tie bar needs volume_fraction × nely to be a whole number of elements. A mechanism (singular stiffness) is refused with `unstable`. A sizing limit outside
the bracket is refused with `infeasible`, and the error message names both end values.

## Checks (a result is `verified` only when every check passes)

**Truss**
- `optimality`: the KKT conditions. The weight gradient must be matched by non-negative
  multipliers of the active constraints and bounds (non-negative least squares, gradients by
  central differences), with relative residual below 1e-4.
- `constraints`: every stress, displacement and bound margin is at least −1e-6.
- `equilibrium`: the free-node force residual, and the sum of support reactions plus applied
  loads, are both below 1e-8 of the load. This is a consistency check of the linear solve and
  the support bookkeeping, not an independent analysis.
- `reference`: the published optimum, for benchmarks.

**Topology**
- `volume`: the material fraction is within ±0.005 of the limit.
- `convergence`: one of these two holds at β = 32:
  - the largest design change is below 0.01;
  - the compliance is steady to 0.1 % over 10 iterations.
- `load_path`: every main load reaches a support through solid elements (ρ > 0.5), and elements
  with ρ < 0.5 hold less than 5 % of the strain energy. Volume, convergence and gradient checks
  cannot see a design that has lost its load path. The reviewer found a 60 × 20 cantilever at
  vf 0.15 that came back `verified` with C = 8089; it now fails this check with 89.6 % of the
  energy in void.
- `sensitivity`: the design gradient dC/dx that the update uses, through the density filter and
  the projection, compared with central differences in x at 3 distinct elements with large
  gradients. The largest relative gap must be below 1e-2. A converged β = 32 design is black and
  white, and its gradients sit below finite-difference resolution, so the same chain-rule code is
  checked at β = 2 on the final design.
- `reference`: the closed form, for the tie bar.

**FEA sizing**
- `limit`: the chosen run meets the limit within the tolerance (default 0.5 %). The answer is the
  smallest size whose run meets the limit or exceeds it by no more than the tolerance. A result
  on the exceeding side is labelled "not conservative" (`conservative: false`).
- `fea_checks`: that run passed its own FEA checks (mesh volume, equilibrium, load path).
- `reference`: for the cantilever deflection, the Timoshenko height. It is solved by root finding
  from δ(h) = PL³/(3E·bh³/12) + PL/(κGbh) with κ = 5/6.

## Results

All results are from the forge worker, 2026-12-21.

| Case | Computed | Reference | Difference |
|------|----------|-----------|------------|
| Three-bar truss (L 100, P 2 at ±45°, σ 2, E = ρ = 1) | V = 263.8958; A1 = A3 = 0.78868, A2 = 0.40825 | Closed form (2√2·A1 + A2)·L with A1 = (1 + 1/√3)/2 and A2 = √(2/3)/2: 263.8958 | 0.000 % |
| Ten-bar truss, stress + displacement limits (P 100 kip, \|u\| ≤ 2 in) | W = 5060.85 lb; areas 30.52, 0.1, 23.20, 15.22, 0.1, 0.551, 7.457, 21.04, 21.53, 0.1 | 5060.85 lb, same areas (Haftka & Gürdal, *Elements of Structural Optimization*) | +0.000 % |
| Ten-bar truss, stress limits only | W = 1593.18 lb; areas 7.938, 0.1, 8.062, 3.938, 0.1, 0.1, 5.745, 5.569, 5.569, 0.1 | 1593.2 lb, areas 7.94, 0.1, 8.06, 3.94, 0.1, 0.1, 5.74, 5.57, 5.57, 0.1 (same source) | −0.001 % |
| Tie bar topology (60 × 30, vf 0.3) | C = 6.6533; a straight solid bar of height 9 elements | Bar theory C = F²L/(E·h·t) = 60/9 = 6.6667 | −0.20 % (tolerance 2 %) |
| MBB half beam (60 × 20, vf 0.5, r 1.5) — regression value, no published reference | C = 189.52; black and white (grey fraction < 5 %); 252 iterations; about 3 s | No published value with projection. The 88-line code reports about 217 without projection, and a projected design is stiffer. | n/a (only optimality, volume and convergence checks) |
| Cantilever height for a 1 mm tip deflection (200 × 20 mm steel 1018, 1 kN) | h = 19.856 mm after 4 FEA runs, about 11 s; final run 0.99977 mm | Timoshenko h = 19.887 mm | −0.15 % (tolerance 2 %) |

**Ten-bar sources.** The ten-bar optima and areas were checked against the CoFE/NASTRAN 10-bar
truss example, which reproduces Haftka's designs:
https://vtpasquale.github.io/NASTRAN_CoFE/2._Examples/b._Optimization/1._10-Bar_Truss_Sizing.

A second local optimum near 5076.7 lb (member 6 at its lower bound) is what some methods report.
That is why the truss solver uses three starting points and keeps the lightest feasible result.

**Independent checks in the tests** (`backend/tests/test_forge_opt.py`):
- The closed-form three-bar areas are recomputed.
- The ten-bar weight is recomputed from the returned areas (ρΣLA).
- The active 2 in displacement limit is confirmed.
- A custom two-bar bracket is checked against statics: the tie at P/σ and the strut at P√2/σ.
- The tie-bar density image is a straight bar: middle rows solid, top and bottom rows empty.
- The Timoshenko height is solved independently in the test by bisection.

## Surfaces

**Chat** (rule recogniser, no model):
- `Optimize the three-bar truss`
- `minimum-weight sizing of the 10-bar truss`
- `Topology optimization of a cantilever` / `of the MBB beam` / `of a tie bar` (the tie bar runs
  at 60 × 30, vf 0.3, the size its closed-form check is verified for; a test runs exactly these
  chat arguments in the worker)
- `Size the cantilever height for a deflection limit`
- Arabic: `حسّن جمالون بثلاثة قضبان لأقل وزن`, `تحسين طوبولوجي لعارضة كابولية`

These go to the planner instead:
- requests with their own numbers or a named material;
- explanations and questions ("what is…", "how does…", "tell me about…", "what size…", and the
  Arabic كيف يعمل / ما هو التحسين / أخبرني عن);
- "topology" without an optimization word ("topology of a tie rod joint");
- the Arabic حسن without the shadda (it means "good" and is also a name);
- a bare "topology optimization" with no benchmark named;
- anything not on the generic benchmark list (no project presets).

**Other surfaces:**
- **Planner:** `forge.optimize` is in the plan tool list, with result-shape hints. Its example
  (the three-bar truss) is run by `tests/test_result_shapes.py`.
- **REST:** `POST /api/v1/forge/optimize`. `GET /forge/status` reports `opt_available`.
- **HUD:**
  - Chat and plan steps get a **View optimization result** button.
  - Preview gets a **Structural optimization** card with five buttons.
  - The view (`frontend/src/forge/OptView.tsx`) draws:
    - topology: the density map (one pixel per element, dark = void, gold = solid);
    - trusses: bar width ∝ √area, colour = governing |σ|/σ_allow, compression dashed;
    - FEA sizing: a table of the FEA runs;
    - topology: the objective history (log scale when it spans a decade);
    - all kinds: the checks table and the reference with its source.

**Live try mode, 2026-12-21:** all five Preview buttons ran at rev 912193d (before the
ten-bar-stress benchmark and the source labels were added):

| Button | Time | Verdict |
|--------|------|---------|
| Three-bar | 3.5 s | verified |
| Ten-bar | 3.2 s | verified |
| MBB | 5.6 s | verified |
| Tie bar | 3.5 s | verified |
| Cantilever sizing | 12.2 s | verified |

There were 0 browser errors.

After the review fixes, at `5c86799`, all five buttons came back verified:

| Button | Time |
|--------|------|
| Three-bar | 3.1 s |
| Ten-bar | 3.5 s |
| MBB | 6.5 s |
| Tie bar | 3.7 s |
| Sizing | 13.4 s |

The chat request `topology optimization of a tie bar` was verified (6.65333 vs 6.66667,
−0.20 %). There were 0 browser errors.

## Limits (honest scope)

- **Topology** is 2D plane stress on a regular grid with unit loads and E = 1. A 3D topology
  optimization on the FEA mesh is not implemented.
- **Trusses** are linear-elastic, 2D, with no buckling constraint. A slender compression member
  sized only by stress can be unsafe in reality.
- **FEA sizing** changes one dimension of the cantilever template and assumes the quantity falls
  monotonically as the dimension grows.
- **Checks are local.** KKT optimality certifies a local optimum. A global optimum is claimed only
  where it matches the published benchmark value.

## Review and audit fixes

**Security audit, risk LOW.**
- Questions about the method no longer start runs (explain guard).
- The weak Arabic trigger حسن is dropped.
- Non-finite results are handled in three places:
  - lower bounds on every positive input (≥ 1e-9);
  - an area range of at most 1e8;
  - finiteness checks in the truss and topology solvers (`ill_conditioned`).
- The worker answers `non_finite_result` instead of crashing on NaN or infinity in a result.
- FEA sizing shares the job's solver time across its runs.

**Independent review, REJECT, 5 blockers, all fixed.**
1. The chat tie-bar arguments were never verified (default 60 × 20 at vf 0.5 gave +4.4 %). Chat now sends the verified 60 × 30 at vf 0.3, and a test runs exactly those arguments in the worker.
2. The tie-bar reference rounded the bar height. A height that is not a whole number of elements is now refused by validation.
3. A degenerate topology could come back `verified`. Fixed by the new `load_path` check, with regression tests at vf 0.15 (cantilever) and 0.05 (MBB).
4. Valid low volume fractions crashed with ZeroDivisionError. The OC bisection is now bounded, and those cases end as unverified results with failed checks.
5. The sensitivity check only tested the SIMP identity. It now checks the gradient the update uses, through filter and projection, at distinct large-gradient elements, with replace=False.

**Non-blocking findings, also fixed:**
- explicit benchmark names;
- smaller truss limits, and the rank check done once;
- a restart can no longer replace a feasible design with an infeasible one;
- the docstring now matches the checks;
- a KKT finite-difference step that never crosses zero;
- an Illinois bracket instead of plain regula falsi, with a conservative answer and a guarded closed-form root;
- convergence "settled" now uses the max−min of the last 10 values, and the design is re-projected after a β doubling;
- more recogniser negatives;
- the HUD runs table uses the real comparison and shows the sizing note;
- `result.json` now carries the engine versions, which fixes the empty engines line in the FEA and assembly views too;
- this document's history and top88 claims are corrected;
- the topology history is no longer sent to the planner.

Probe results after the fixes (in-process, 2026-12-21):
| Case | Result |
|---|---|
| MBB 60 × 20 | C 189.5, verified, 2.9 s |
| Cantilever | 173.3, verified |
| Tie bar 60 × 30 vf 0.3 | 6.653, verified |
| Cantilever vf 0.05, 0.08, 0.15 and MBB vf 0.05, 0.10 | not verified (load path failed), no crash |
| MBB 240 × 50 r 8 | C 632, verified, 89 s (inside the 96 s budget) |

Gradient gaps were 1e-7 to 2e-4.

## Gates

Gates at the review-fix commit (2026-12-21): backend full suite 1861 passed, 11 skipped, 0 failed
(562 s); ruff, format, mypy (419 files) and lint-imports (28 kept) clean; frontend typecheck,
vitest 292 passed, build OK; secret scan 1043 files, 0 findings.
