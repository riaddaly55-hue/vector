"""Verification of computation results.

A result is only labelled verified when an actual check ran and passed. Each check names its
method, whether it is symbolic (exact) or numerical (within a stated tolerance), its outcome
and how much of the result it covers. The overall status is derived from the checks:

* ``computed`` - no verification procedure was applicable or run;
* ``symbolically_verified`` - every check passed and at least one exact (symbolic) check
  covers the whole result;
* ``numerically_verified`` - every check passed, all of them numerical, covering the result;
* ``partially_verified`` - checks passed but some were inconclusive or covered only part of
  the result (for example sampled points, or one of several solutions);
* ``not_verified`` - a check failed, or every check attempted was inconclusive.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Method = Literal[
    "substitution",
    "residual",
    "dimensional_analysis",
    "independent_method",
    "matrix_consistency",
    "invariant",
    "tolerance",
    "symbolic_equivalence",
    "round_trip",
    "differentiation",
    "sampling",
    # simulation (Day 14)
    "solver_status",
    "finite_values",
    "initial_conditions",
    "tolerance_refinement",
    "analytical_comparison",
]
Status = Literal[
    "computed",
    "numerically_verified",
    "symbolically_verified",
    "partially_verified",
    "not_verified",
]
STATUSES: tuple[Status, ...] = (
    "computed",
    "numerically_verified",
    "symbolically_verified",
    "partially_verified",
    "not_verified",
)


class Check(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    method: Method
    kind: Literal["symbolic", "numerical"]
    outcome: Literal["passed", "failed", "inconclusive"]
    coverage: Literal["full", "partial"] = "full"
    detail: str = Field(default="", max_length=1000)
    residual: float | None = None
    tolerance: float | None = None


class Verification(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Status
    checks: tuple[Check, ...] = ()
    summary: str = ""


def status_of(checks: list[Check] | tuple[Check, ...]) -> Status:
    if not checks:
        return "computed"
    if any(c.outcome == "failed" for c in checks):
        return "not_verified"
    passed = [c for c in checks if c.outcome == "passed"]
    if not passed:
        return "not_verified"
    if len(passed) < len(checks) or all(c.coverage == "partial" for c in passed):
        return "partially_verified"
    if any(c.kind == "symbolic" and c.coverage == "full" for c in passed):
        return "symbolically_verified"
    if any(c.coverage == "full" for c in passed):
        return "numerically_verified"
    return "partially_verified"  # pragma: no cover - covered by the all-partial rule


def summarise(checks: list[Check] | tuple[Check, ...]) -> Verification:
    status = status_of(checks)
    failed = [c for c in checks if c.outcome == "failed"]
    if status == "computed":
        text = "No verification procedure was applied; the result is computed, not verified."
    elif failed:
        text = "Verification failed: " + "; ".join(f"{c.method}: {c.detail}" for c in failed)
    elif status == "not_verified":
        text = "Not verified: every check attempted was inconclusive"
    else:
        text = f"{status.replace('_', ' ')} by " + ", ".join(
            dict.fromkeys(c.method.replace("_", " ") for c in checks if c.outcome == "passed")
        )
    return Verification(status=status, checks=tuple(checks), summary=text[:1000])


def close(a: float, b: float, tol: float) -> bool:
    """Relative-or-absolute closeness."""
    return abs(a - b) <= tol * max(1.0, abs(a), abs(b))
