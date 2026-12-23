"""A model written as equations: ``name = expression``, ``dx/dt = expression``, ``x(0) = value``.

The text is parsed with ``ast`` and only arithmetic, comparisons and the listed functions are
evaluated, on floats; nothing is executed as Python."""

from __future__ import annotations

import ast
import math
import operator
import re
from collections.abc import Callable
from typing import Any

import numpy as np
from scipy.integrate import solve_ivp

from vector.kernel import budget

CONSTANTS = {
    "pi": math.pi, "e": math.e, "g0": 9.80665, "c0": 299_792_458.0, "kB": 1.380649e-23,
    "NA": 6.02214076e23, "R": 8.31446261815324, "h_planck": 6.62607015e-34,
    "sigma_sb": 5.670374419e-8, "G_newton": 6.6743e-11, "q_e": 1.602176634e-19,
    "eps0": 8.8541878128e-12, "mu0": 1.25663706212e-6,
}  # fmt: skip
FUNCTIONS: dict[str, tuple[int, Callable[..., float]]] = {
    "sqrt": (1, math.sqrt), "exp": (1, math.exp), "log": (1, math.log), "ln": (1, math.log),
    "log10": (1, math.log10), "sin": (1, math.sin), "cos": (1, math.cos), "tan": (1, math.tan),
    "asin": (1, math.asin), "acos": (1, math.acos), "atan": (1, math.atan),
    "atan2": (2, math.atan2), "sinh": (1, math.sinh), "cosh": (1, math.cosh),
    "tanh": (1, math.tanh), "abs": (1, abs), "erf": (1, math.erf), "gamma": (1, math.gamma),
    "sign": (1, lambda x: float(np.sign(x))), "step": (1, lambda x: 1.0 if x >= 0 else 0.0),
    "min": (2, min), "max": (2, max),
}  # fmt: skip
_BIN: dict[type, Callable[[float, float], float]] = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.Mod: operator.mod, ast.Pow: math.pow,
}  # fmt: skip
_CMP: dict[type, Callable[[float, float], bool]] = {
    ast.Lt: operator.lt, ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge,
}  # fmt: skip
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,31}\Z")
_RATE = re.compile(r"\s*(?:d([A-Za-z_]\w*)\s*/\s*dt|([A-Za-z_]\w*)\s*')\s*\Z")
_START = re.compile(r"\s*([A-Za-z_]\w*)\s*\(\s*0\s*\)\s*\Z")
_UNIT = re.compile(r"\[([^\[\]]{0,24})\]\s*\Z")


class FormulaError(ValueError):
    pass


def _check(node: ast.AST, line: int, depth: int = 0) -> None:
    where = f"line {line}: "
    if depth > 60:
        raise FormulaError(where + "the expression is nested too deeply")
    match node:
        case ast.Constant(value=v) if isinstance(v, (int, float)) and not isinstance(v, bool):
            return
        case ast.Name():
            return
        case ast.BinOp(op=op) if type(op) in _BIN:
            pass
        case ast.UnaryOp(op=ast.USub() | ast.UAdd()):
            pass
        case ast.IfExp():
            pass
        case ast.Compare(ops=[op]) if type(op) in _CMP:
            pass
        case ast.Call(func=ast.Name(id=f), args=args, keywords=[]) if f in FUNCTIONS:
            if len(args) != FUNCTIONS[f][0]:
                raise FormulaError(f"{where}{f} takes {FUNCTIONS[f][0]} value(s)")
            for a in args:
                _check(a, line, depth + 1)
            return
        case ast.Call(func=ast.Name(id=f)):
            raise FormulaError(f"{where}unknown function {f[:32]}; known: {', '.join(FUNCTIONS)}")
        case ast.operator() | ast.unaryop() | ast.cmpop() | ast.expr_context():
            return
        case _:
            raise FormulaError(where + "only arithmetic, functions and 'a if x > y else b' work")
    for child in ast.iter_child_nodes(node):
        _check(child, line, depth + 1)


Fn = Callable[[dict[str, float]], float]


def _built(node: ast.AST) -> Fn:
    """The checked expression as nested functions: nothing is ever run as Python code, and the
    tree is read once, not at every time step."""
    match node:
        case ast.Constant(value=x):
            c = float(x)  # type: ignore[arg-type]
            return lambda v: c
        case ast.Name(id=n):
            return operator.itemgetter(n)
        case ast.BinOp(left=a, op=op, right=b):
            f, p, q = _BIN[type(op)], _built(a), _built(b)
            return lambda v: f(p(v), q(v))
        case ast.UnaryOp(op=op, operand=a):
            p = _built(a)
            return (lambda v: -p(v)) if isinstance(op, ast.USub) else p
        case ast.IfExp(test=t, body=a, orelse=b):
            r, p, q = _built(t), _built(a), _built(b)
            return lambda v: p(v) if r(v) else q(v)
        case ast.Compare(left=a, ops=[op], comparators=[b]):
            g, p, q = _CMP[type(op)], _built(a), _built(b)
            return lambda v: float(g(p(v), q(v)))
        case ast.Call(func=ast.Name(id=name), args=args):
            h, inner = FUNCTIONS[name][1], [_built(a) for a in args]
            if len(inner) == 1:
                one = inner[0]
                return lambda v: float(h(one(v)))
            return lambda v: float(h(*[x(v) for x in inner]))
    raise FormulaError("unreadable expression")  # pragma: no cover - _check refused it


def _names(node: ast.AST) -> set[str]:
    calls = {id(n.func) for n in ast.walk(node) if isinstance(n, ast.Call)}
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name) and id(n) not in calls}


class Model:
    """Equations in any order. ``rates`` make it a model in time ``t``."""

    def __init__(self, text: str) -> None:
        self.values: dict[str, ast.expr] = {}
        self.rates: dict[str, ast.expr] = {}
        self.starts: dict[str, ast.expr] = {}
        self.units: dict[str, str] = {}
        lines = text.replace(";", "\n").splitlines()
        if len(lines) > 80:
            raise FormulaError("at most 80 lines")
        for n, raw in enumerate(lines, 1):
            row = raw.split("#")[0].strip()
            if not row:
                continue
            unit = _UNIT.search(row)
            if unit:
                row = row[: unit.start()].strip()
            left, eq, right = row.partition("=")
            if not eq or not right.strip():
                raise FormulaError(f"line {n}: write 'name = expression'")
            if len(right) > 500:
                raise FormulaError(f"line {n}: the expression is too long")
            rate, start = _RATE.match(left), _START.match(left)
            name = (rate[1] or rate[2]) if rate else start[1] if start else left.strip()
            if not NAME.match(name) or name in FUNCTIONS or name in ("t", "if", "else"):
                raise FormulaError(f"line {n}: {name[:32]!r} cannot be a name")
            try:
                tree = ast.parse(right.strip().replace("^", "**"), mode="eval").body
            except (SyntaxError, ValueError, RecursionError, MemoryError) as exc:
                raise FormulaError(f"line {n}: the right side cannot be read") from exc
            _check(tree, n)
            into = self.rates if rate else self.starts if start else self.values
            if name in into:
                raise FormulaError(f"line {n}: {name} is given twice")
            into[name] = tree
            if unit:
                self.units[name] = unit[1].strip()
        if not self.values and not self.rates:
            raise FormulaError("no equation given")
        both = set(self.values) & set(self.rates)
        if both:
            raise FormulaError(f"{min(both)} has a value and a rate of change")
        lost = set(self.rates) - set(self.starts)
        if lost:
            raise FormulaError(f"{min(lost)} needs a start: {min(lost)}(0) = …")
        if set(self.starts) - set(self.rates):
            raise FormulaError(f"{min(set(self.starts) - set(self.rates))}(0) has no rate")
        if len(self.rates) > 12:
            raise FormulaError("at most 12 rates of change")
        known = (
            set(self.values) | set(self.rates) | set(CONSTANTS) | ({"t"} if self.rates else set())
        )
        for tree in (*self.values.values(), *self.rates.values(), *self.starts.values()):
            lack = _names(tree) - known
            if lack:
                raise FormulaError(f"{min(lack)} has no value: add '{min(lack)} = …'")
        self.order = self._sort()
        self._value = {k: _built(x) for k, x in self.values.items()}
        self._rate = {k: _built(x) for k, x in self.rates.items()}
        # what does not change in time is calculated once for a course
        self._moving = [k for k in self.order if self._late(k)]

    def _sort(self) -> list[str]:
        """Values so that each comes after what it needs."""
        left = {k: _names(v) & set(self.values) for k, v in self.values.items()}
        out: list[str] = []
        while left:
            ready = [k for k, need in left.items() if not need - set(out)]
            if not ready:
                raise FormulaError("these depend on each other: " + ", ".join(sorted(left)[:6]))
            out += ready
            for k in ready:
                del left[k]
        return out

    def given(self) -> dict[str, float]:
        """Names that are plain numbers: what an experiment can change."""
        out = {}
        for k, tree in self.values.items():
            if not _names(tree) - set(CONSTANTS):
                out[k] = _built(tree)(dict(CONSTANTS))
        return out

    def _all(self, state: dict[str, float], changed: dict[str, float],
             held: dict[str, float] | None = None) -> dict[str, float]:  # fmt: skip
        v = {**(held or CONSTANTS), **state}
        for k in self._moving if held else self.order:
            try:
                v[k] = changed[k] if k in changed else self._value[k](v)
            except (ValueError, ZeroDivisionError, OverflowError) as exc:
                raise FormulaError(f"{k} cannot be calculated: {exc}") from exc
            if not math.isfinite(v[k]):
                raise FormulaError(f"{k} is not finite")
        return v

    def run(
        self, changed: dict[str, float], end: float = 10.0, points: int = 300
    ) -> dict[str, Any]:
        """All values; with rates also the course in time up to ``end``."""
        lost = set(changed) - set(self.values)
        if lost:
            raise FormulaError(f"{min(lost)[:32]} is not a value of this model")
        if not self.rates:
            v = self._all({}, changed)
            return {"values": {k: v[k] for k in self.values}}
        names = list(self.rates)
        # start values may use the constants of the model, not the states
        early = [k for k in self.order if k not in self._moving]
        v0 = {**CONSTANTS}
        for k in early:
            v0[k] = self._start(k, changed, v0)
        try:
            start = [_built(self.starts[k])(v0) for k in names]
        except KeyError as exc:
            raise FormulaError(f"a start value uses {exc.args[0]}, which changes in time") from exc

        def rate(t: float, y: np.ndarray) -> list[float]:
            budget.check()
            v = self._all({"t": t, **dict(zip(names, map(float, y), strict=True))}, changed, v0)
            return [self._rate[k](v) for k in names]

        try:
            sol = solve_ivp(rate, (0, end), start, "LSODA", np.linspace(0, end, points),
                            rtol=1e-8, atol=1e-10)  # fmt: skip
        except (ZeroDivisionError, OverflowError) as exc:
            raise FormulaError(f"the course cannot be calculated: {exc}") from exc
        if sol.status != 0 or not np.isfinite(sol.y).all():
            raise FormulaError("the course runs away or cannot be followed to the end")
        line: dict[str, list[float]] = {"t": sol.t.tolist()}
        late = self._moving
        for i, k in enumerate(names):
            line[k] = sol.y[i].tolist()
        rows = [self._all({"t": t, **{k: line[k][i] for k in names}}, changed, v0)
                for i, t in enumerate(line["t"])]  # fmt: skip
        for k in late:
            line[k] = [r[k] for r in rows]
        shown = [*names, *late]
        return {
            "values": {k: rows[0][k] for k in self.values if k not in late},
            "final": {k: line[k][-1] for k in shown}, "most": {k: max(line[k]) for k in shown},
            "least": {k: min(line[k]) for k in shown}, "line": line,
        }  # fmt: skip

    def _start(self, k: str, changed: dict[str, float], v: dict[str, float]) -> float:
        try:
            x = changed[k] if k in changed else self._value[k](v)
        except (ValueError, ZeroDivisionError, OverflowError) as exc:
            raise FormulaError(f"{k} cannot be calculated: {exc}") from exc
        if not math.isfinite(x):
            raise FormulaError(f"{k} is not finite")
        return x

    def _late(self, name: str) -> bool:
        """Does this value change in time?"""
        seen, todo = set(), [name]
        while todo:
            for n in _names(self.values[todo.pop()]):
                if n == "t" or n in self.rates:
                    return True
                if n in self.values and n not in seen:
                    seen.add(n)
                    todo.append(n)
        return False
