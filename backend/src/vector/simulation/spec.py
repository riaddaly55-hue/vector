"""The declarative simulation specification (``simulation.ode.v0``).

An initial-value problem for a system of ordinary differential equations::

    d(state_i)/d(t) = f_i(t, states, parameters),   state_i(t0) = initial_i,   t in [t0, t1]

Every field is typed and bounded; unknown fields are rejected. Expressions are text in the
safe expression language of ``vector.scientific.expr``: they are parsed into trees and checked
here (symbols, syntax), and evaluated in the worker by closures over ``math`` built from the
trees. Nothing is ever executed as code.

Validation (all before any worker starts):

* names are valid identifiers, not function or constant names, and unique across the
  independent variable, the states and the parameters;
* each state has exactly one equation and every equation belongs to a state;
* equations may use only the independent variable, the states and the parameters; invariants
  the same; reference (analytical) solutions only the independent variable and parameters;
* all numbers are finite; ``t1 > t0``; output times are strictly increasing inside the span.
"""

from __future__ import annotations

from itertools import pairwise
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator

from vector.scientific.errors import ComputeError
from vector.scientific.expr import parse
from vector.scientific.limits import STANDARD
from vector.scientific.specs import Expression, Real, Spec, UnitText, VarName, check_name

SCHEMA = "simulation.ode.v0"
Solver = Literal["RK45", "RK23", "DOP853", "Radau", "BDF", "LSODA"]
SOLVERS: dict[str, str] = {
    "RK45": "explicit Runge-Kutta 5(4), Dormand-Prince (non-stiff; default)",
    "RK23": "explicit Runge-Kutta 3(2), Bogacki-Shampine (non-stiff, loose tolerances)",
    "DOP853": "explicit Runge-Kutta 8(5,3) (non-stiff, tight tolerances)",
    "Radau": "implicit Runge-Kutta Radau IIA order 5 (stiff)",
    "BDF": "implicit backward differentiation formulas, orders 1-5 (stiff)",
    "LSODA": "Adams/BDF with automatic stiffness detection (ODEPACK)",
}
Text = Annotated[str, Field(max_length=200)]
Label = Annotated[str, Field(min_length=1, max_length=80)]


class StateVar(Spec):
    name: VarName
    initial: Real
    unit: UnitText | None = None
    description: Text = ""

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        return check_name(v)


class Parameter(Spec):
    name: VarName
    value: Real
    unit: UnitText | None = None
    description: Text = ""

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        return check_name(v)


class Invariant(Spec):
    """A quantity that the model should conserve (e.g. energy). Checked at every output
    point: ``|I(t) - I(t0)| <= tolerance * max(1, |I(t0)|)``."""

    name: Label
    expression: Expression
    tolerance: float = Field(default=1e-6, gt=0, le=1)


class Reference(Spec):
    """A known analytical solution for one state, as a function of the independent variable
    and the parameters. Used as an independent numerical check."""

    state: VarName
    expression: Expression


class SimulationSpec(Spec):
    """A structured ODE initial-value simulation."""

    schema_version: Literal["simulation.ode.v0"] = "simulation.ode.v0"
    name: Label
    independent_variable: VarName = "t"
    states: list[StateVar] = Field(min_length=1, max_length=200)
    equations: dict[str, Expression] = Field(min_length=1, max_length=200)
    parameters: list[Parameter] = Field(default_factory=list, max_length=200)
    t_span: tuple[Real, Real]
    solver: Solver = "RK45"
    rtol: float = Field(default=1e-6, ge=1e-12, le=0.1)
    atol: float = Field(default=1e-9, ge=1e-15, le=1.0)
    t_eval: list[Real] | None = Field(default=None, min_length=2, max_length=100_000)
    output_points: int = Field(default=101, ge=2, le=100_000)
    max_step: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    invariants: list[Invariant] = Field(default_factory=list, max_length=10)
    reference: list[Reference] = Field(default_factory=list, max_length=200)
    independent_unit: UnitText | None = None
    metadata: dict[Annotated[str, Field(max_length=40)], Text] = Field(
        default_factory=dict, max_length=20
    )

    @field_validator("independent_variable")
    @classmethod
    def _iv(cls, v: str) -> str:
        return check_name(v)

    @model_validator(mode="after")
    def _consistent(self) -> SimulationSpec:
        iv = self.independent_variable
        states = [s.name for s in self.states]
        params = [p.name for p in self.parameters]
        seen: set[str] = set()
        for n in [iv, *states, *params]:
            if n in seen:
                raise ValueError(
                    f"duplicate name {n!r}: the independent variable, states and "
                    "parameters must all have different names"
                )
            seen.add(n)
        missing = [s for s in states if s not in self.equations]
        extra = [k for k in self.equations if k not in states]
        if missing:
            raise ValueError(f"state(s) without an equation: {', '.join(missing)}")
        if extra:
            raise ValueError(f"equation(s) for unknown state(s): {', '.join(extra)}")
        t0, t1 = self.t_span
        if not t1 > t0:
            raise ValueError("t_span must be increasing: t1 > t0")
        if self.t_eval is not None:
            te = self.t_eval
            if any(b <= a for a, b in pairwise(te)):
                raise ValueError("t_eval must be strictly increasing")
            if te[0] < t0 or te[-1] > t1:
                raise ValueError("t_eval must lie inside t_span")
        if self.max_step is not None and self.max_step > t1 - t0:
            raise ValueError("max_step is larger than the time span")
        everything = {iv, *states, *params}
        for s in states:
            _symbols(f"equation d{s}/d{iv}", self.equations[s], everything)
        for inv in self.invariants:
            _symbols(f"invariant {inv.name!r}", inv.expression, everything)
        refs = [r.state for r in self.reference]
        if len(set(refs)) != len(refs):
            raise ValueError("at most one reference solution per state")
        for r in self.reference:
            if r.state not in states:
                raise ValueError(f"reference solution for unknown state {r.state!r}")
            _symbols(f"reference solution of {r.state}", r.expression, {iv, *params})
        return self


def _symbols(where: str, text: str, allowed: set[str]) -> None:
    try:
        p = parse(text, STANDARD)
    except ComputeError as exc:
        raise ValueError(f"{where}: {exc.message}") from exc
    unknown = [v for v in p.variables if v not in allowed]
    if unknown:
        raise ValueError(
            f"{where} uses unknown symbol(s) {', '.join(unknown)} (allowed: "
            f"{', '.join(sorted(allowed))})"
        )
