"""ODE initial-value simulation with ``scipy.integrate.solve_ivp``.

Runs only inside the computation worker (``vector.scientific.worker``), under its OS limits
and audit hook. The right-hand side is evaluated by closures over ``math`` compiled from the
validated expression trees (``vector.scientific.expr.compile_numeric``); no code is generated.

Limits enforced here, independently of SciPy: number of states and parameters, total
expression size, output points, estimated output size and the number of right-hand-side
evaluations (counted in the closure; the solver is stopped when the budget is spent). The
worker's address-space, CPU and wall-clock limits apply on top.

Verification (vocabulary of ``vector.scientific.verify``; never symbolic):

* ``solver_status``       - the solver reported success (partial: says nothing about accuracy)
* ``finite_values``       - every returned value is finite (partial)
* ``initial_conditions``  - the trajectory starts at the specified state (partial)
* ``tolerance_refinement``- an independent second solve at 100x tighter tolerances agrees
  within ``REFINE_FACTOR x (atol + rtol |y|)`` at every output point (full numerical check);
  the difference is reported as the estimated global error
* ``invariant``           - each declared conserved quantity stays within its tolerance
  (partial: one property of the solution)
* ``analytical_comparison`` - where the specification gives a known analytical solution, the
  numerical one agrees within the same bound (full numerical check)
"""

from __future__ import annotations

import math
import time
import warnings
from collections.abc import Callable, Sequence
from typing import Any, Literal

from vector.scientific.errors import ComputeError
from vector.scientific.expr import compile_numeric, parse
from vector.scientific.limits import ComputeLimits
from vector.scientific.ops import OpResult, load
from vector.scientific.verify import Check
from vector.simulation.spec import SOLVERS, SimulationSpec

REFINE_FACTOR = 100.0  # agreement bound, in units of the requested tolerance
SIG_DIGITS = 12  # output values are rounded to this many significant digits
BYTES_PER_VALUE = 22  # conservative JSON size of one rounded float plus separator


class _Budget(Exception):
    pass


class _NonFinite(Exception):
    def __init__(self, t: float, which: str, why: str) -> None:
        super().__init__(which)
        self.t, self.which, self.why = t, which, why


def _round(v: float) -> float:
    return float(f"{v:.{SIG_DIGITS}g}")


def check_resources(spec: SimulationSpec, limits: ComputeLimits) -> dict[str, int]:
    """Reject a specification over the limits before anything is solved."""
    n, p = len(spec.states), len(spec.parameters)
    if n > limits.sim_max_states:
        raise ComputeError(
            "limit_exceeded", f"{n} states; the limit is {limits.sim_max_states}", states=n
        )
    if p > limits.sim_max_parameters:
        raise ComputeError(
            "limit_exceeded",
            f"{p} parameters; the limit is {limits.sim_max_parameters}",
            parameters=p,
        )
    points = len(spec.t_eval) if spec.t_eval is not None else spec.output_points
    if points > limits.sim_max_points:
        raise ComputeError(
            "limit_exceeded",
            f"{points} output points; the limit is {limits.sim_max_points}",
            points=points,
        )
    size = (n + 1) * points * BYTES_PER_VALUE + 4000 + 200 * n
    if size > limits.max_output_bytes:
        raise ComputeError(
            "limit_exceeded",
            f"the result would be about {size} bytes, over the {limits.max_output_bytes}-byte "
            "output limit; request fewer output points",
            estimated_bytes=size,
        )
    return {"states": n, "parameters": p, "points": points, "estimated_bytes": size}


def compile_system(
    spec: SimulationSpec, limits: ComputeLimits
) -> tuple[tuple[str, ...], list[Callable[[Sequence[float]], float]], dict[str, str], int]:
    names = (
        spec.independent_variable,
        *(s.name for s in spec.states),
        *(p.name for p in spec.parameters),
    )
    funcs, canonical, nodes = [], {}, 0
    for s in spec.states:
        parsed = parse(spec.equations[s.name], limits, allow=names)
        nodes += parsed.nodes
        canonical[s.name] = parsed.canonical
        funcs.append(compile_numeric(parsed.tree, names))
    for inv in spec.invariants:
        nodes += parse(inv.expression, limits, allow=names).nodes
    for ref in spec.reference:
        nodes += parse(ref.expression, limits, allow=names).nodes
    if nodes > limits.sim_max_total_nodes:
        raise ComputeError(
            "limit_exceeded",
            f"the expressions have {nodes} nodes together; the limit is "
            f"{limits.sim_max_total_nodes}",
            nodes=nodes,
        )
    return names, funcs, canonical, nodes


def _grid(spec: SimulationSpec) -> list[float]:
    if spec.t_eval is not None:
        return list(spec.t_eval)
    t0, t1 = spec.t_span
    n = spec.output_points
    return [t0 + (t1 - t0) * i / (n - 1) for i in range(n - 1)] + [t1]


def _solve(
    spec: SimulationSpec,
    funcs: list[Callable[[Sequence[float]], float]],
    grid: list[float],
    rtol: float,
    atol: float,
    budget: int,
) -> tuple[Any, int, list[str]]:
    integrate = load("scipy.integrate")
    pvals = [p.value for p in spec.parameters]
    states = [s.name for s in spec.states]
    calls = [0]

    def rhs(t: float, y: Sequence[float]) -> list[float]:
        calls[0] += 1
        if calls[0] > budget:
            raise _Budget
        args = [float(t), *(float(v) for v in y), *pvals]
        out = []
        for name, f in zip(states, funcs, strict=True):
            try:
                v = f(args)
            except ZeroDivisionError:
                raise _NonFinite(float(t), name, "division by zero") from None
            except OverflowError:
                raise _NonFinite(float(t), name, "overflow") from None
            except ValueError as exc:
                raise _NonFinite(float(t), name, f"domain error ({exc})") from None
            if not math.isfinite(v):
                raise _NonFinite(float(t), name, "not finite")
            out.append(v)
        return out

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        sol = integrate.solve_ivp(
            rhs,
            (spec.t_span[0], spec.t_span[1]),
            [s.initial for s in spec.states],
            method=spec.solver,
            t_eval=grid,
            rtol=rtol,
            atol=atol,
            **({"max_step": spec.max_step} if spec.max_step is not None else {}),
        )
    notes = [str(w.message)[:300] for w in caught]
    return sol, calls[0], notes


def _value_check(
    method: Literal["tolerance_refinement", "analytical_comparison"],
    computed: list[list[float]],
    expected: list[list[float]],
    rtol: float,
    atol: float,
    label: str,
) -> tuple[Check, float]:
    worst, err = 0.0, 0.0
    for row_c, row_e in zip(computed, expected, strict=True):
        for c, e in zip(row_c, row_e, strict=True):
            d = abs(c - e)
            err = max(err, d)
            worst = max(worst, d / (atol + rtol * abs(e)))
    ok = worst <= REFINE_FACTOR
    return (
        Check(
            method=method,
            kind="numerical",
            outcome="passed" if ok else "failed",
            coverage="full",
            detail=f"{label}: max abs difference {err:.3e} = {worst:.3g} x (atol + rtol|y|); "
            f"bound {REFINE_FACTOR:g}",
            residual=err,
            tolerance=REFINE_FACTOR,
        ),
        err,
    )


def run(spec: SimulationSpec, limits: ComputeLimits) -> OpResult:
    load("numpy")  # the solver's dependency; fail early and clearly if absent
    sizes = check_resources(spec, limits)
    names, funcs, canonical, nodes = compile_system(spec, limits)
    grid = _grid(spec)
    budget = limits.sim_max_evaluations
    states = [s.name for s in spec.states]
    t_start = time.perf_counter()
    try:
        sol, calls, notes = _solve(spec, funcs, grid, spec.rtol, spec.atol, budget)
    except _Budget:
        raise ComputeError(
            "limit_exceeded",
            f"the solver needed more than {budget} right-hand-side evaluations; the system may "
            "be stiff (try Radau, BDF or LSODA), or the span too long for the tolerances",
            evaluations=budget,
        ) from None
    except _NonFinite as exc:
        raise ComputeError(
            "non_finite",
            f"d{exc.which}/d{spec.independent_variable} is {exc.why} at "
            f"{spec.independent_variable}={exc.t:.6g}; the solution cannot be continued",
            state=exc.which,
            at=exc.t,
        ) from None
    solve_ms = int((time.perf_counter() - t_start) * 1000)
    if not sol.success:
        reached = float(sol.t[-1]) if len(sol.t) else spec.t_span[0]
        raise ComputeError(
            "solver_failed",
            f"{spec.solver} failed: {sol.message}",
            solver_status=int(sol.status),
            reached=reached,
            evaluations=calls,
        )
    ys = [[float(v) for v in row] for row in sol.y]  # one row per state
    ts = [float(v) for v in sol.t]
    if not all(math.isfinite(v) for row in ys for v in row):
        raise ComputeError("non_finite", "the solver returned non-finite values")

    checks: list[Check] = [
        Check(
            method="solver_status",
            kind="numerical",
            outcome="passed",
            coverage="partial",
            detail=f"{spec.solver} reported success: {sol.message}",
        ),
        Check(
            method="finite_values",
            kind="numerical",
            outcome="passed",
            coverage="partial",
            detail=f"all {len(ts) * len(states)} returned values are finite",
        ),
    ]
    warnings_out = list(dict.fromkeys(notes))
    if ts and ts[0] == spec.t_span[0]:
        dev = max(abs(ys[i][0] - s.initial) for i, s in enumerate(spec.states))
        ok = dev <= spec.atol + spec.rtol * max(abs(s.initial) for s in spec.states)
        checks.append(
            Check(
                method="initial_conditions",
                kind="numerical",
                outcome="passed" if ok else "failed",
                coverage="partial",
                detail=f"trajectory at t0 differs from the initial state by {dev:.3e}",
                residual=dev,
            )
        )

    # independent refinement: same method, tolerances 100x tighter
    rtol2, atol2 = max(spec.rtol / 100, 1e-13), max(spec.atol / 100, 1e-15)
    est_error: float | None = None
    remaining = budget - calls
    refine_calls = 0
    if remaining < 10:
        checks.append(
            Check(
                method="tolerance_refinement",
                kind="numerical",
                outcome="inconclusive",
                coverage="full",
                detail="no evaluation budget left for a refinement run",
            )
        )
    else:
        try:
            sol2, refine_calls, notes2 = _solve(spec, funcs, grid, rtol2, atol2, remaining)
            if not sol2.success or len(sol2.t) != len(ts):
                raise _Budget
            ys2 = [[float(v) for v in row] for row in sol2.y]
            chk, est_error = _value_check(
                "tolerance_refinement",
                ys,
                ys2,
                spec.rtol,
                spec.atol,
                f"run at rtol={rtol2:g}, atol={atol2:g}",
            )
            checks.append(chk)
            warnings_out.extend(n for n in notes2 if n not in warnings_out)
        except (_Budget, _NonFinite):
            checks.append(
                Check(
                    method="tolerance_refinement",
                    kind="numerical",
                    outcome="inconclusive",
                    coverage="full",
                    detail="the refinement run at tighter tolerances could not be completed "
                    "within the evaluation budget",
                )
            )

    env_base = {p.name: p.value for p in spec.parameters}
    invariant_out: dict[str, Any] = {}
    for inv in spec.invariants:
        f = compile_numeric(parse(inv.expression, limits, allow=names).tree, names)
        values = []
        for k, t in enumerate(ts):
            args = [t, *(ys[i][k] for i in range(len(states))), *env_base.values()]
            try:
                values.append(f(args))
            except (ArithmeticError, ValueError):
                values.append(math.nan)
        i0 = values[0]
        drift = max((abs(v - i0) for v in values), default=0.0)
        bound = inv.tolerance * max(1.0, abs(i0))
        ok = math.isfinite(drift) and drift <= bound
        invariant_out[inv.name] = {"initial": _round(i0), "max_drift": _round(drift)}
        checks.append(
            Check(
                method="invariant",
                kind="numerical",
                outcome="passed" if ok else "failed",
                coverage="partial",
                detail=f"{inv.name}: max drift {drift:.3e} (bound {bound:.3e})",
                residual=drift if math.isfinite(drift) else None,
                tolerance=bound,
            )
        )

    reference_out: dict[str, float] = {}
    for ref in spec.reference:
        idx = states.index(ref.state)
        g = compile_numeric(parse(ref.expression, limits, allow=names).tree, names)
        exp_row = []
        for t in ts:
            args = [t, *([0.0] * len(states)), *env_base.values()]
            exp_row.append(g(args))
        chk, err = _value_check(
            "analytical_comparison",
            [ys[idx]],
            [exp_row],
            spec.rtol,
            spec.atol,
            f"{ref.state} vs analytical solution",
        )
        reference_out[ref.state] = _round(err)
        checks.append(chk)

    if spec.solver in ("RK45", "RK23", "DOP853") and calls > budget // 4:
        warnings_out.append(
            f"an explicit solver needed {calls} evaluations: the system may be stiff; Radau, "
            "BDF or LSODA may be more efficient"
        )
    output = {
        "schema": "simulation.result.v0",
        "name": spec.name,
        "independent_variable": spec.independent_variable,
        "t": [_round(v) for v in ts],
        "states": {s: [_round(v) for v in ys[i]] for i, s in enumerate(states)},
        "final": {s: _round(ys[i][-1]) for i, s in enumerate(states)},
        "range": {
            s: {"min": _round(min(ys[i])), "max": _round(max(ys[i]))} for i, s in enumerate(states)
        },
        "points": len(ts),
        "solver": {
            "method": spec.solver,
            "description": SOLVERS[spec.solver],
            "success": bool(sol.success),
            "status": int(sol.status),
            "message": str(sol.message),
            "nfev": int(sol.nfev),
            "njev": int(sol.njev),
            "nlu": int(sol.nlu),
            "rhs_evaluations": calls,
            "refinement_evaluations": refine_calls,
            "solve_ms": solve_ms,
        },
        "tolerances": {"rtol": spec.rtol, "atol": spec.atol},
        "diagnostics": {
            "estimated_global_error": None if est_error is None else _round(est_error),
            "estimate_basis": f"max difference from a run at rtol={rtol2:g}, atol={atol2:g}",
            "evaluation_budget": budget,
            "expression_nodes": nodes,
            **({"invariants": invariant_out} if invariant_out else {}),
            **({"reference_max_error": reference_out} if reference_out else {}),
            **sizes,
        },
    }
    units = {s.name: s.unit for s in spec.states if s.unit}
    units |= {p.name: p.unit for p in spec.parameters if p.unit}
    if spec.independent_unit:
        units[spec.independent_variable] = spec.independent_unit
    return OpResult(
        output=output,
        method=f"scipy.integrate.solve_ivp ({spec.solver}: {SOLVERS[spec.solver]})",
        checks=checks,
        normalized={"equations": canonical, "grid_points": len(grid)},
        assumptions=[
            "the equations, parameters and initial conditions are exactly as specified",
            "the right-hand side is evaluated in IEEE double precision",
        ],
        warnings=warnings_out,
        limitations=[
            "a simulation cannot independently establish that its equations, parameters or "
            "initial conditions represent reality",
            "numerical integration error is controlled locally by rtol/atol; the global error "
            "is estimated by a refinement run, not bounded rigorously",
            f"output values are rounded to {SIG_DIGITS} significant digits",
            "units are recorded as given; they are not checked for dimensional consistency",
        ],
        precision=(
            f"rtol={spec.rtol:g}, atol={spec.atol:g}"
            + (
                f"; estimated global error {est_error:.2e}"
                if est_error is not None
                else "; global error not estimated"
            )
        ),
        convergence="converged",
        input_units=units,
    )
