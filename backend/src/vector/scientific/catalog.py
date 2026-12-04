"""The fixed catalogue of computation operations.

The worker runs only operations listed here: an operation name selects a spec model, an
implementation module inside ``vector.scientific.ops`` and a function, all fixed in code. A
request can never name a module, function or attribute of its own.
"""

from __future__ import annotations

from dataclasses import dataclass

from vector.scientific.specs import (
    DifferentiateSpec,
    DimensionalCheckSpec,
    EquivalentSpec,
    IntegrateSpec,
    LimitSpec,
    MatrixSpec,
    NumericalSpec,
    QuantitySpec,
    SeriesSpec,
    SimplifySpec,
    SolveSpec,
    Spec,
    StatisticsSpec,
    SubstituteSpec,
    UnitConvertSpec,
)


@dataclass(frozen=True)
class Operation:
    name: str
    spec: type[Spec]
    module: str  # vector.scientific.ops.<module>
    function: str
    requires: tuple[str, ...]  # optional packages the operation needs
    summary: str


_OPS = (
    Operation(
        "math.simplify",
        SimplifySpec,
        "symbolic",
        "simplify",
        ("sympy",),
        "simplify, expand, factor, cancel or combine an expression",
    ),
    Operation(
        "math.substitute",
        SubstituteSpec,
        "symbolic",
        "substitute",
        ("sympy",),
        "substitute values or expressions for variables",
    ),
    Operation(
        "math.equivalent",
        EquivalentSpec,
        "symbolic",
        "equivalent",
        ("sympy",),
        "decide whether two expressions are identical",
    ),
    Operation(
        "math.solve",
        SolveSpec,
        "symbolic",
        "solve",
        ("sympy",),
        "solve equations and systems exactly",
    ),
    Operation(
        "math.differentiate",
        DifferentiateSpec,
        "symbolic",
        "differentiate",
        ("sympy",),
        "symbolic derivatives",
    ),
    Operation(
        "math.integrate",
        IntegrateSpec,
        "symbolic",
        "integrate",
        ("sympy",),
        "indefinite and definite integrals",
    ),
    Operation("math.limit", LimitSpec, "symbolic", "limit", ("sympy",), "limits"),
    Operation("math.series", SeriesSpec, "symbolic", "series", ("sympy",), "Taylor/Laurent series"),
    Operation(
        "math.matrix",
        MatrixSpec,
        "symbolic",
        "matrix",
        ("sympy",),
        "exact matrix algebra: determinant, inverse, eigenvalues, rank, products",
    ),
    Operation(
        "science.numerical",
        NumericalSpec,
        "numerical",
        "run",
        ("numpy", "scipy"),
        "numerical evaluation, roots, integration, differentiation, optimisation, "
        "linear systems and array transformations",
    ),
    Operation(
        "science.statistics",
        StatisticsSpec,
        "statistics",
        "run",
        (),
        "descriptive statistics, correlation, regression, distribution, outliers",
    ),
    Operation(
        "science.unit_convert",
        UnitConvertSpec,
        "units",
        "convert",
        ("pint",),
        "convert a value between units",
    ),
    Operation(
        "science.quantity",
        QuantitySpec,
        "units",
        "quantity",
        ("pint",),
        "arithmetic on physical quantities with units",
    ),
    Operation(
        "science.dimensional_check",
        DimensionalCheckSpec,
        "units",
        "dimensional_check",
        ("pint",),
        "dimensional consistency of an expression or equation",
    ),
)
OPERATIONS: dict[str, Operation] = {op.name: op for op in _OPS}
