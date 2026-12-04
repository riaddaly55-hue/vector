"""Conditions (constraints, acceptance criteria, requirement criteria, design-variable bounds)
and their evaluation against a value. Evaluation compares numbers; it computes nothing new.

A condition on a quantity without a value is ``unknown``, never assumed satisfied. A condition
whose unit differs from the quantity's unit is ``unit_mismatch`` (not evaluated; convert with
``science.unit_convert`` and restate it). A satisfied condition within 5 % of its limit is
flagged ``near_limit``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from vector.engineering.spec import Condition, EngineeringProblem

NEAR = 0.05
Source = Literal["constraint", "acceptance", "requirement", "bound"]


@dataclass(frozen=True)
class Cond:
    id: str
    source: Source
    condition: Condition
    hard: bool
    requirement: str | None = None
    description: str = ""


def collect(p: EngineeringProblem) -> list[Cond]:
    out: list[Cond] = []
    for c in p.constraints:
        out.append(
            Cond(c.id, "constraint", c.condition, c.kind == "hard", c.requirement, c.description)
        )
    for a in p.acceptance_criteria:
        out.append(Cond(a.id, "acceptance", a.condition, True, a.requirement, a.description))
    for r in p.requirements:
        if r.criterion is not None:
            out.append(
                Cond(
                    f"{r.id}.criterion",
                    "requirement",
                    r.criterion,
                    r.priority == "must",
                    r.id,
                    r.text,
                )
            )
    for dv in p.design_variables:
        if dv.lower is not None and dv.upper is not None:
            cond = Condition(
                quantity=dv.name, operator="between", value=dv.lower, upper=dv.upper, unit=dv.unit
            )
        elif dv.lower is not None:
            cond = Condition(quantity=dv.name, operator=">=", value=dv.lower, unit=dv.unit)
        elif dv.upper is not None:
            cond = Condition(quantity=dv.name, operator="<=", value=dv.upper, unit=dv.unit)
        else:
            continue
        out.append(Cond(f"bound.{dv.name}", "bound", cond, True, None, f"bounds of {dv.name}"))
    return out


def _rel(margin: float, limit: float) -> float:
    return margin / max(abs(limit), 1e-12) if limit != 0 else margin


def evaluate(cond: Condition, value: float | None, unit: str | None) -> dict[str, Any]:
    """``status``: satisfied | violated | unknown | unit_mismatch; ``margin``: distance to the
    limit in the quantity's unit (positive = inside); ``relative_margin``; ``near_limit``."""
    if cond.unit and unit and cond.unit.replace(" ", "") != unit.replace(" ", ""):
        return {
            "status": "unit_mismatch",
            "detail": f"the condition is in {cond.unit} but {cond.quantity} is in {unit}",
        }
    if value is None:
        return {"status": "unknown", "detail": f"{cond.quantity} has no value"}
    op, v = cond.operator, cond.value
    if op == "between":
        upper = float(cond.upper)  # type: ignore[arg-type]
        margin = min(value - v, upper - value)
        ok = v <= value <= upper
        limit = v if value - v < upper - value else upper
    elif op in ("<=", "<"):
        margin, limit = v - value, v
        ok = value <= v if op == "<=" else value < v
    elif op in (">=", ">"):
        margin, limit = value - v, v
        ok = value >= v if op == ">=" else value > v
    else:  # ==
        tol = cond.tolerance * max(1.0, abs(v))
        margin, limit = tol - abs(value - v), v
        ok = abs(value - v) <= tol
    rel = _rel(margin, limit)
    return {
        "status": "satisfied" if ok else "violated",
        "value": value,
        "margin": margin,
        "relative_margin": rel,
        "near_limit": bool(ok and op != "==" and abs(rel) < NEAR),
        "detail": f"{cond.quantity} = {value:.6g}; {cond.text()}",
    }
