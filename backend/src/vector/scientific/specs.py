"""Structured computation requests (the declarative computation specification).

Every computation is one of these models: a named operation with typed, bounded fields.
Expressions inside them are text in the safe language of ``vector.scientific.expr``; they are
parsed and validated in the worker, never evaluated as code. Unknown fields are rejected.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from vector.scientific.expr import name_ok

Expression = Annotated[str, Field(min_length=1, max_length=2000)]
VarName = Annotated[str, Field(min_length=1, max_length=24)]
Assume = Literal["complex", "real", "positive"]
UnitText = Annotated[str, Field(min_length=1, max_length=64)]
Real = Annotated[float, Field(allow_inf_nan=False)]


class Spec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


def check_name(name: str) -> str:
    if not name_ok(name):
        raise ValueError(
            f"{name!r} is not a valid variable name (a letter, then letters, digits or _; "
            "not a function or constant name)"
        )
    return name


def _names(values: list[str] | None) -> list[str] | None:
    if values is None:
        return None
    for v in values:
        check_name(v)
    if len(set(values)) != len(values):
        raise ValueError("variable names must be unique")
    return values


# ---- symbolic ---------------------------------------------------------------------------------


class SimplifySpec(Spec):
    """Simplify, expand, factor or otherwise rewrite one expression."""

    expression: Expression
    mode: Literal["simplify", "expand", "factor", "cancel", "together", "trigsimp"] = "simplify"
    assume: Assume = "complex"


class SubstituteSpec(Spec):
    """Substitute values (numbers or expressions) for variables."""

    expression: Expression
    values: dict[str, Expression] = Field(min_length=1, max_length=10)
    numeric: bool = True  # also give a decimal approximation when the result is a number

    @field_validator("values")
    @classmethod
    def _keys(cls, v: dict[str, str]) -> dict[str, str]:
        _names(list(v))
        return v


class EquivalentSpec(Spec):
    """Decide whether two expressions are equal for all values of their variables."""

    left: Expression
    right: Expression
    assume: Assume = "complex"


class SolveSpec(Spec):
    """Solve one equation or a system (linear, polynomial or other closed-form cases)."""

    equations: list[Expression] = Field(min_length=1, max_length=10)
    variables: list[VarName] | None = Field(default=None, max_length=10)
    domain: Literal["complex", "real"] = "complex"
    numeric: bool = True  # also give decimal approximations of exact solutions

    @field_validator("variables")
    @classmethod
    def _vars(cls, v: list[str] | None) -> list[str] | None:
        return _names(v)


class DifferentiateSpec(Spec):
    expression: Expression
    variable: VarName = "x"
    order: int = Field(default=1, ge=1, le=10)
    at: Expression | None = None  # evaluate the derivative at variable = at

    @field_validator("variable")
    @classmethod
    def _var(cls, v: str) -> str:
        return check_name(v)


class IntegrateSpec(Spec):
    """Indefinite integral, or definite when both bounds are given (bounds may be oo)."""

    expression: Expression
    variable: VarName = "x"
    lower: Expression | None = None
    upper: Expression | None = None

    @field_validator("variable")
    @classmethod
    def _var(cls, v: str) -> str:
        return check_name(v)

    @model_validator(mode="after")
    def _bounds(self) -> IntegrateSpec:
        if (self.lower is None) != (self.upper is None):
            raise ValueError("give both bounds for a definite integral, or neither")
        return self


class LimitSpec(Spec):
    expression: Expression
    variable: VarName = "x"
    point: Expression = "0"
    direction: Literal["+", "-", "+-"] = "+-"

    @field_validator("variable")
    @classmethod
    def _var(cls, v: str) -> str:
        return check_name(v)


class SeriesSpec(Spec):
    expression: Expression
    variable: VarName = "x"
    point: Expression = "0"
    order: int = Field(default=6, ge=1, le=40)

    @field_validator("variable")
    @classmethod
    def _var(cls, v: str) -> str:
        return check_name(v)


MatrixRows = Annotated[
    list[Annotated[list[Annotated[str, Field(min_length=1, max_length=200)]], Field(min_length=1)]],
    Field(min_length=1, max_length=30),
]


class MatrixSpec(Spec):
    """Exact matrix algebra. Entries are numbers or expressions in the safe language."""

    operation: Literal[
        "determinant",
        "inverse",
        "eigen",
        "rank",
        "transpose",
        "trace",
        "rref",
        "multiply",
        "add",
        "subtract",
        "solve",
    ]
    a: MatrixRows
    b: MatrixRows | None = None

    @model_validator(mode="after")
    def _shape(self) -> MatrixSpec:
        for name, m in (("a", self.a), ("b", self.b)):
            if m is not None and len({len(r) for r in m}) != 1:
                raise ValueError(f"matrix {name} is ragged: every row needs the same length")
        if self.operation in ("multiply", "add", "subtract", "solve") and self.b is None:
            raise ValueError(f"{self.operation} needs a second matrix b")
        return self


# ---- numerical --------------------------------------------------------------------------------

NumericMethod = Literal[
    "evaluate",
    "root",
    "integrate",
    "differentiate",
    "minimize",
    "linear_system",
    "array",
]
ArrayOp = Literal[
    "sum", "cumsum", "diff", "sort", "normalize", "zscore", "minmax", "log", "dot", "scale"
]


class NumericalSpec(Spec):
    """Floating-point numerical methods (NumPy/SciPy). Results carry error estimates and
    convergence status; they are never presented as exact."""

    method: NumericMethod
    expression: Expression | None = None
    variables: list[VarName] = Field(default_factory=lambda: ["x"], min_length=1, max_length=10)
    values: dict[str, Real] | None = None  # evaluate: variable values
    bracket: tuple[Real, Real] | None = None  # root: sign-change interval
    x0: list[Real] | None = Field(default=None, max_length=10)  # root / minimize start
    lower: Real | None = None  # integrate / minimize bounds
    upper: Real | None = None
    point: Real | None = None  # differentiate at
    matrix: list[list[Real]] | None = None  # linear_system A
    rhs: list[Real] | None = None  # linear_system b
    data: list[Real] | None = None  # array input
    other: list[Real] | None = None  # array: dot
    array_op: ArrayOp | None = None
    factor: Real | None = None  # array: scale
    tolerance: float = Field(default=1e-10, gt=0, le=1e-2)

    @field_validator("variables")
    @classmethod
    def _vars(cls, v: list[str] | None) -> list[str] | None:
        return _names(v)

    @model_validator(mode="after")
    def _needs(self) -> NumericalSpec:
        m = self.method
        if m == "evaluate" and self.values and "variables" not in self.model_fields_set:
            # evaluate names its variables in ``values``: the ["x"] default would reject
            # "a * 7" with {"a": 3} (a live planner failure); explicit variables still rule
            self.__dict__["variables"] = _names(list(self.values)[:10])
        need: dict[str, tuple[str, ...]] = {
            "evaluate": ("expression", "values"),
            "root": ("expression",),
            "integrate": ("expression", "lower", "upper"),
            "differentiate": ("expression", "point"),
            "minimize": ("expression",),
            "linear_system": ("matrix", "rhs"),
            "array": ("data", "array_op"),
        }
        missing = [f for f in need[m] if getattr(self, f) is None]
        if missing:
            raise ValueError(f"method {m} needs: {', '.join(missing)}")
        if m == "root" and self.bracket is None and self.x0 is None:
            raise ValueError("root needs a bracket [a, b] with a sign change, or a start x0")
        if m in ("integrate", "differentiate") and len(self.variables) != 1:
            raise ValueError(f"{m} works on one variable")
        if m == "minimize" and self.x0 is None and (self.lower is None or self.upper is None):
            raise ValueError("minimize needs bounds (lower, upper) or a start x0")
        bounded = self.lower is not None and self.upper is not None
        if bounded and m != "integrate" and not self.lower < self.upper:  # type: ignore[operator]
            raise ValueError("lower must be below upper")
        if m == "array" and self.array_op == "dot" and self.other is None:
            raise ValueError("dot needs a second vector other")
        if m == "array" and self.array_op == "scale" and self.factor is None:
            raise ValueError("scale needs a factor")
        return self


# ---- statistics -------------------------------------------------------------------------------

Sample = Annotated[list[Real | None], Field(min_length=1, max_length=100_000)]


class StatisticsSpec(Spec):
    """Descriptive statistics and simple inference. ``None`` entries are missing values; they
    are counted and removed (pairwise for two-variable analyses), never imputed."""

    analysis: Literal[
        "describe",
        "percentiles",
        "correlation",
        "covariance",
        "regression",
        "distribution",
        "outliers",
    ]
    x: Sample
    y: Sample | None = None
    percentiles: list[Annotated[float, Field(ge=0, le=100)]] = Field(
        default_factory=lambda: [25.0, 50.0, 75.0], max_length=20
    )
    sample: bool = True  # sample (n-1) or population (n) variance
    confidence: float = Field(default=0.95, gt=0.5, lt=1.0)

    @model_validator(mode="after")
    def _pairs(self) -> StatisticsSpec:
        if self.analysis in ("correlation", "covariance", "regression"):
            if self.y is None:
                raise ValueError(f"{self.analysis} needs a second variable y")
            if len(self.y) != len(self.x):
                raise ValueError("x and y must have the same length (use null for missing)")
        return self


# ---- units ------------------------------------------------------------------------------------


class QuantityIn(Spec):
    value: Real
    unit: UnitText


class UnitConvertSpec(Spec):
    value: Real
    from_unit: UnitText
    to_unit: UnitText


class QuantitySpec(Spec):
    """Arithmetic on named quantities: ``expression`` uses the quantity names as variables
    (for example quantities m=2 kg, a=3 m/s^2 and expression "m*a")."""

    quantities: dict[str, QuantityIn] = Field(min_length=1, max_length=10)
    expression: Expression
    to_unit: UnitText | None = None

    @field_validator("quantities")
    @classmethod
    def _keys(cls, v: dict[str, QuantityIn]) -> dict[str, QuantityIn]:
        _names(list(v))
        return v


class DimensionalCheckSpec(Spec):
    """Check the dimensional consistency of an expression or an equation over named
    quantities, optionally against an expected unit."""

    quantities: dict[str, QuantityIn] = Field(min_length=1, max_length=10)
    expression: Expression | None = None
    equation: Expression | None = None  # "lhs = rhs": both sides must share a dimension
    expected_unit: UnitText | None = None

    @field_validator("quantities")
    @classmethod
    def _keys(cls, v: dict[str, QuantityIn]) -> dict[str, QuantityIn]:
        _names(list(v))
        return v

    @model_validator(mode="after")
    def _one(self) -> DimensionalCheckSpec:
        if (self.expression is None) == (self.equation is None):
            raise ValueError("give exactly one of expression or equation")
        return self


# ---- model evaluation (Day 15) ----------------------------------------------------------------

CaseId = Annotated[str, Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9_.:-]+$")]


class Definition(Spec):
    name: VarName
    expression: Expression

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        return check_name(v)


class Case(Spec):
    id: CaseId
    values: dict[VarName, Real] = Field(default_factory=dict, max_length=60)

    @field_validator("values")
    @classmethod
    def _keys(cls, v: dict[str, float]) -> dict[str, float]:
        for k in v:
            check_name(k)
        return v


class ModelSpec(Spec):
    """Evaluate a set of named algebraic definitions (each may use inputs and earlier
    definitions) for several cases of input values, in dependency order. A definition whose
    inputs are missing in a case, or whose evaluation leaves its domain, is reported for that
    case, not guessed."""

    definitions: list[Definition] = Field(min_length=1, max_length=40)
    cases: list[Case] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def _unique(self) -> ModelSpec:
        names = [d.name for d in self.definitions]
        dup = sorted({n for n in names if names.count(n) > 1})
        if dup:
            raise ValueError(f"duplicate definitions: {', '.join(dup)}")
        ids = [c.id for c in self.cases]
        if len(set(ids)) != len(ids):
            raise ValueError("case ids must be unique")
        for c in self.cases:
            clash = sorted(set(c.values) & set(names))
            if clash:
                raise ValueError(f"case {c.id} gives values for defined names: {', '.join(clash)}")
        return self
