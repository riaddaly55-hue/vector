"""Model evaluation: named algebraic definitions over several cases (``science.evaluate_model``).

Pure Python (closures over ``math`` built from validated expression trees), so it needs no
optional package. Definitions are ordered by their dependencies (a cycle is rejected); each
case is evaluated independently, and a definition whose inputs are missing, or that leaves its
domain (division by zero, overflow, square root of a negative number...), is reported for that
case with the reason and no value. Nothing is guessed or substituted.

Verification: where SymPy is installed every value is re-evaluated independently at 40 digits
from the same inputs (``independent_method``, full numerical check); without SymPy the result
is ``computed`` (no verification) and says so.
"""

from __future__ import annotations

import math
from typing import Any

from vector.scientific.errors import ComputeError
from vector.scientific.expr import Parsed, compile_numeric, parse
from vector.scientific.limits import ComputeLimits
from vector.scientific.ops import OpResult
from vector.scientific.ops.numerical import _high_precision, _safe
from vector.scientific.specs import ModelSpec
from vector.scientific.verify import Check

MAX_EVALUATIONS = 2000  # definitions x cases
REL_TOL = 1e-9


def _order(parsed: dict[str, Parsed]) -> list[str]:
    """Definitions in dependency order (depth-first; a cycle is an invalid request)."""
    order: list[str] = []
    state: dict[str, int] = {}

    def visit(n: str, path: tuple[str, ...]) -> None:
        if state.get(n) == 2:
            return
        if state.get(n) == 1:
            raise ComputeError(
                "invalid_request", f"circular definitions: {' -> '.join((*path, n))}"
            )
        state[n] = 1
        for v in parsed[n].variables:
            if v in parsed:
                visit(v, (*path, n))
        state[n] = 2
        order.append(n)

    for n in parsed:
        visit(n, ())
    return order


def _round(v: float) -> float:
    return float(f"{v:.15g}")


def run(spec: ModelSpec, limits: ComputeLimits) -> OpResult:
    if len(spec.definitions) * len(spec.cases) > MAX_EVALUATIONS:
        raise ComputeError(
            "limit_exceeded",
            f"{len(spec.definitions)} definitions x {len(spec.cases)} cases exceeds "
            f"{MAX_EVALUATIONS} evaluations",
        )
    parsed = {d.name: parse(d.expression, limits) for d in spec.definitions}
    total = sum(p.nodes for p in parsed.values())
    if total > limits.sim_max_total_nodes:
        raise ComputeError(
            "limit_exceeded",
            f"the definitions have {total} expression nodes in total "
            f"(limit {limits.sim_max_total_nodes})",
        )
    order = _order(parsed)
    funcs = {n: _safe(compile_numeric(p.tree, p.variables)) for n, p in parsed.items()}
    cases_out: list[dict[str, Any]] = []
    worst = 0.0
    checked = unchecked = 0
    hp_available = _sympy_present()
    for case in spec.cases:
        known: dict[str, float] = dict(case.values)
        values: dict[str, float | None] = {}
        errors: dict[str, str] = {}
        for n in order:
            p = parsed[n]
            missing = [v for v in p.variables if v not in known]
            if missing:
                values[n] = None
                blocked = [v for v in missing if v in parsed]
                errors[n] = (
                    f"not evaluated: depends on {', '.join(blocked)}, which could not be evaluated"
                    if blocked and len(blocked) == len(missing)
                    else f"missing input(s): {', '.join(v for v in missing if v not in parsed)}"
                )
                continue
            args = [known[v] for v in p.variables]
            try:
                v = funcs[n](args)
            except ComputeError as exc:
                values[n], errors[n] = None, exc.message
                continue
            if not math.isfinite(v):
                values[n], errors[n] = None, "the value is not finite"
                continue
            known[n] = v
            values[n] = _round(v)
            if hp_available:
                hp = _high_precision(p, {x: known[x] for x in p.variables})
                if hp is None:
                    unchecked += 1
                else:
                    checked += 1
                    dev = abs(v - hp) / max(1.0, abs(hp))
                    worst = max(worst, dev)
            else:
                unchecked += 1
        cases_out.append({"id": case.id, "values": values, "errors": errors})
    checks: list[Check] = []
    limitations = [
        "values are double-precision floats rounded to 15 significant digits",
        "units are not tracked by this operation; consistent units are the caller's responsibility",
    ]
    if checked:
        ok = worst <= REL_TOL
        checks.append(
            Check(
                method="independent_method",
                kind="numerical",
                outcome="passed" if ok else "failed",
                coverage="full" if unchecked == 0 else "partial",
                detail=f"{checked} value(s) re-evaluated at 40 digits; largest relative "
                f"deviation {worst:.2e}",
                residual=worst,
                tolerance=REL_TOL,
            )
        )
        if unchecked:
            limitations.append(f"{unchecked} value(s) could not be re-evaluated independently")
    else:
        limitations.append("no independent evaluation (SymPy not installed or not applicable)")
    evaluated = sum(1 for c in cases_out for v in c["values"].values() if v is not None)
    failed = sum(len(c["errors"]) for c in cases_out)
    warnings = (
        [f"{failed} definition value(s) could not be evaluated; see errors"] if failed else []
    )
    return OpResult(
        output={"order": order, "cases": cases_out, "evaluated": evaluated, "failed": failed},
        method="compiled expression trees, double precision, dependency order",
        checks=checks,
        normalized={"definitions": {n: parsed[n].canonical for n in order}},
        precision="double precision (about 15-16 significant digits)",
        convergence="not_applicable",
        warnings=warnings,
        limitations=limitations,
    )


def _sympy_present() -> bool:
    from vector.scientific.availability import installed

    return installed("sympy")
