"""The fixed catalogue of computation operations.

The worker runs only operations listed here: an operation name selects a spec model, an
implementation module and a function, all fixed in code. A request can never name a module,
function or attribute of its own.

``EXTENSIONS`` names the packages above this one that contribute operations (the simulation
engine). The list is fixed in code; each entry is imported by name so that this package does
not depend on the packages built on it. A request cannot add to it.
"""

from __future__ import annotations

import importlib
from collections.abc import Iterator, Mapping
from dataclasses import dataclass

from vector.scientific.specs import (
    DifferentiateSpec,
    DimensionalCheckSpec,
    EquivalentSpec,
    IntegrateSpec,
    LimitSpec,
    MatrixSpec,
    ModelSpec,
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
    module: str  # full module path of the implementation
    function: str
    requires: tuple[str, ...]  # optional packages the operation needs
    summary: str
    preload: tuple[str, ...] = ()  # imported in the worker before the audit hook is armed


_OPS = (
    Operation(
        "math.simplify",
        SimplifySpec,
        "vector.scientific.ops.symbolic",
        "simplify",
        ("sympy",),
        "simplify, expand, factor, cancel or combine an expression",
    ),
    Operation(
        "math.substitute",
        SubstituteSpec,
        "vector.scientific.ops.symbolic",
        "substitute",
        ("sympy",),
        "substitute values or expressions for variables",
    ),
    Operation(
        "math.equivalent",
        EquivalentSpec,
        "vector.scientific.ops.symbolic",
        "equivalent",
        ("sympy",),
        "decide whether two expressions are identical",
    ),
    Operation(
        "math.solve",
        SolveSpec,
        "vector.scientific.ops.symbolic",
        "solve",
        ("sympy",),
        "solve equations and systems exactly",
    ),
    Operation(
        "math.differentiate",
        DifferentiateSpec,
        "vector.scientific.ops.symbolic",
        "differentiate",
        ("sympy",),
        "symbolic derivatives",
    ),
    Operation(
        "math.integrate",
        IntegrateSpec,
        "vector.scientific.ops.symbolic",
        "integrate",
        ("sympy",),
        "indefinite and definite integrals",
    ),
    Operation(
        "math.limit", LimitSpec, "vector.scientific.ops.symbolic", "limit", ("sympy",), "limits"
    ),
    Operation(
        "math.series",
        SeriesSpec,
        "vector.scientific.ops.symbolic",
        "series",
        ("sympy",),
        "Taylor/Laurent series",
    ),
    Operation(
        "math.matrix",
        MatrixSpec,
        "vector.scientific.ops.symbolic",
        "matrix",
        ("sympy",),
        "exact matrix algebra: determinant, inverse, eigenvalues, rank, products",
    ),
    Operation(
        "science.numerical",
        NumericalSpec,
        "vector.scientific.ops.numerical",
        "run",
        ("numpy", "scipy"),
        "numerical evaluation, roots, integration, differentiation, optimisation, "
        "linear systems and array transformations",
    ),
    Operation(
        "science.statistics",
        StatisticsSpec,
        "vector.scientific.ops.statistics",
        "run",
        (),
        "descriptive statistics, correlation, regression, distribution, outliers",
    ),
    Operation(
        "science.unit_convert",
        UnitConvertSpec,
        "vector.scientific.ops.units",
        "convert",
        ("pint",),
        "convert a value between units",
    ),
    Operation(
        "science.quantity",
        QuantitySpec,
        "vector.scientific.ops.units",
        "quantity",
        ("pint",),
        "arithmetic on physical quantities with units",
    ),
    Operation(
        "science.dimensional_check",
        DimensionalCheckSpec,
        "vector.scientific.ops.units",
        "dimensional_check",
        ("pint",),
        "dimensional consistency of an expression or equation",
    ),
    Operation(
        "science.evaluate_model",
        ModelSpec,
        "vector.scientific.ops.model",
        "run",
        (),
        "evaluate named algebraic definitions for several cases, in dependency order",
    ),
)
_PRELOAD = {
    "vector.scientific.ops.symbolic": ("sympy",),
    "vector.scientific.ops.numerical": ("numpy", "scipy.optimize", "scipy.integrate"),
    "vector.scientific.ops.statistics": ("numpy", "scipy.stats"),
    "vector.scientific.ops.units": ("pint",),
    "vector.scientific.ops.model": ("sympy",),  # only for the independent check
}
EXTENSIONS = ("vector.simulation.operations",)


class _Catalogue(Mapping[str, Operation]):
    """The operation table. Extensions are imported on first use, not at import time, so a
    package built on this one (and importing it) can contribute operations."""

    def __init__(self) -> None:
        self._table: dict[str, Operation] | None = None

    def _load(self) -> dict[str, Operation]:
        if self._table is None:
            ops = [
                Operation(
                    o.name, o.spec, o.module, o.function, o.requires, o.summary, _PRELOAD[o.module]
                )
                for o in _OPS
            ]
            for name in EXTENSIONS:
                ops.extend(importlib.import_module(name).OPERATIONS)
            table: dict[str, Operation] = {}
            for op in ops:
                if op.name in table:
                    raise RuntimeError(f"duplicate operation {op.name}")
                table[op.name] = op
            self._table = table
        return self._table

    def __getitem__(self, key: str) -> Operation:
        return self._load()[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._load())

    def __len__(self) -> int:
        return len(self._load())


OPERATIONS: Mapping[str, Operation] = _Catalogue()
