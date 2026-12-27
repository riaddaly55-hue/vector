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

from vector.inquiry import course

CONSTANTS = {
    "pi": math.pi, "g0": 9.80665, "c0": 299_792_458.0, "kB": 1.380649e-23,
    "NA": 6.02214076e23, "h_planck": 6.62607015e-34,
    "sigma_sb": 5.670374419e-8, "G_newton": 6.6743e-11, "q_e": 1.602176634e-19,
    "eps0": 8.8541878128e-12, "mu0": 1.25663706212e-6,
}  # fmt: skip
#: names of constants that also stand for something in every other model: never filled in silently
UNSURE = {
    "R": "the gas constant, write 'R = 8.314462618'", "e": "Euler's number, write exp(1)",
}  # fmt: skip
MEANING = {
    "pi": "circle constant", "g0": "standard gravity, m/s²", "c0": "speed of light, m/s",
    "kB": "Boltzmann constant, J/K", "NA": "Avogadro constant, 1/mol",
    "h_planck": "Planck constant, J·s", "sigma_sb": "Stefan-Boltzmann constant, W/m²K⁴",
    "G_newton": "constant of gravitation, m³/kg·s²", "q_e": "elementary charge, C",
    "eps0": "electric constant, F/m", "mu0": "magnetic constant, N/A²",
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


def _built(node: ast.AST, held: dict[int, int] | None = None,
           modes: list[dict[int, float]] | None = None) -> Fn:  # fmt: skip
    """The checked expression as nested functions: nothing is ever run as Python code, and the
    tree is read once, not at every time step. Jumps named in ``held`` (node: number) stay in the
    place that ``modes[0]`` gives them, so that the solver meets smooth equations."""
    if held and modes and id(node) in held:
        return _still(node, held, modes)

    def _built(node: ast.AST) -> Fn:
        return _made(node, held, modes)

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


_made = _built


def _still(node: ast.AST, held: dict[int, int], modes: list[dict[int, float]]) -> Fn:
    """A jump that keeps its place while ``modes`` holds it, and is free otherwise."""
    i = held[id(node)]
    plain = _made(node, {k: v for k, v in held.items() if v != i}, modes)
    match node:
        case ast.BinOp(left=a, right=b):
            p, q = _made(a, held, modes), _made(b, held, modes)

            def rest(v: dict[str, float]) -> float:
                n = modes[0].get(i)
                return plain(v) if n is None else p(v) - n * q(v)

            return rest
        case ast.Compare(ops=[op]):
            up = isinstance(op, (ast.Gt, ast.GtE))
            # held exactly on the border the mode says which side the comparison counts it to
            return lambda v: plain(v) if i not in modes[0] else float(bool(modes[0][i]) == up)
        case ast.Call(func=ast.Name(id="sign")):
            return lambda v: plain(v) if i not in modes[0] else 2 * modes[0][i] - 1
    return lambda v: plain(v) if i not in modes[0] else modes[0][i]


_names = course.names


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
            for k in sorted(lack & set(UNSURE)):
                raise FormulaError(f"{k} has no value: add '{k} = …'. If you mean {UNSURE[k]}")
            if lack:
                raise FormulaError(f"{min(lack)} has no value: add '{min(lack)} = …'")
        self.order = self._sort()
        self._value = {k: _built(x) for k, x in self.values.items()}
        #: constants taken because no line gives them a value
        self.constants = {
            k: CONSTANTS[k] for k in sorted(set(CONSTANTS) - set(self.values) - set(self.rates))
            if any(k in _names(t) for t in (*self.values.values(), *self.rates.values(),
                                            *self.starts.values()))}  # fmt: skip
        # what does not change in time is calculated once for a course
        self._moving = [k for k in self.order if self._late(k)]
        self._time()

    def _time(self) -> None:
        """What a course needs: the jumps of the equations, and the equations with them held."""
        if not self.rates:
            return
        bound, moving = set(self.rates), {"t", *self.rates, *self._moving}
        for k in self._moving:
            if _names(self.values[k]) & bound:
                bound.add(k)
        trees = [*(self.values[k] for k in self._moving), *self.rates.values()]
        self._jumps = [j for t in trees for j in course.jumps(t, moving, bound)]
        held = {id(j.node): i for i, j in enumerate(self._jumps) if not j.fixed}
        self._modes: list[dict[int, float]] = [{}]
        self._tight = {k: _built(self.values[k], held, self._modes) for k in self._moving}
        self._rate = {k: _built(x, held, self._modes) for k, x in self.rates.items()}
        self._wide = [(k, course.many(self.values[k])) for k in self._moving]
        self._clock = [(k, f) for k, f in self._wide if k not in bound]
        self._forced = [
            course.many(p) for t in trees for p in course.smooth_parts(t, moving, bound)
        ]

        self._full = [course.many(x) for x in self.rates.values()]
        self._wild = [course.many(p) for t in trees for p in course.wild_terms(t, moving, bound)]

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
            if not _names(tree) - set(self.constants):
                out[k] = _built(tree)(dict(CONSTANTS))
        return out

    def roots(self) -> dict[str, tuple[str, float]]:
        """Values that are only another value times a plain number ("w = d/1000"): that value and
        the number. Given numbers count as plain, unless the value is made of nothing else."""
        given = self.given()
        near: dict[str, tuple[str, float]] = {}
        for k in self.order:
            used = _names(self.values[k]) - set(self.constants)
            made = used - set(given) or used
            # times a constant of nature (a weight, m*g0) is a calculation, not a unit
            nature = _names(self.values[k]) & set(self.constants) - {"pi"}
            if len(made) != 1 or "t" in used or k in given or nature:
                continue
            (of,) = made
            fn, held = _built(self.values[k]), {**CONSTANTS, **given}
            tries = (1.0, 2.0, 3.7, 0.3 if given.get(of, 0.0) > 0 else -1.3)
            try:
                y = [fn({**held, of: x}) for x in tries]
            except (ValueError, ZeroDivisionError, OverflowError, KeyError):
                continue
            if y[0] and all(math.isclose(a, b * y[0], rel_tol=1e-12)
                            for a, b in zip(y, tries, strict=True)):  # fmt: skip
                far, times = near.get(of, (of, 1.0))
                near[k] = (far, times * y[0])
        return near

    def run(
        self, changed: dict[str, float], end: float = 10.0, points: int = 300, rtol: float = 1e-9,
        peaks: set[str] | None = None, at: list[float] | None = None,
    ) -> dict[str, Any]:  # fmt: skip
        """All values; with rates also the course in time up to ``end``. ``most`` and ``least``
        belong to the course itself, not to the points returned. With ``peaks`` only these names
        get them and the line is left out, which saves time in a study. ``at``: times the line
        must hold, instead of evenly spread ones."""
        lost = set(changed) - set(self.values)
        if lost:
            raise FormulaError(f"{min(lost)[:32]} is not a value of this model")
        v0 = {k: x for k, x in CONSTANTS.items() if k not in self.rates}
        for k in self.order:
            if k not in self._moving:
                v0[k] = self._start(k, changed, v0)
        if not self.rates:
            return {"values": {k: v0[k] for k in self.values}}
        states = list(self.rates)
        start = self._starts(v0)
        fixed = {k: changed[k] for k in self._moving if k in changed}
        wide = [(k, _constant(fixed[k]) if k in fixed else f) for k, f in self._wide]

        def rate(t: float, y: Any, modes: dict[int, float]) -> list[float]:
            self._modes[0] = modes
            v = {**v0, "t": t, **dict(zip(states, map(float, y), strict=True))}
            for k in self._moving:
                try:
                    v[k] = fixed[k] if k in fixed else self._tight[k](v)
                except (ValueError, ZeroDivisionError, OverflowError) as exc:
                    hint = f": {exc}"
                    if "range" in hint or isinstance(exc, OverflowError):
                        hint = (": a value grows beyond all numbers; limit it, for example "
                                "exp(min(x, 50)) instead of exp(x)")  # fmt: skip
                    raise FormulaError(f"{k} cannot be calculated{hint}") from exc
            return [self._rate[k](v) for k in states]

        s = course.System(
            states, start, rate, wide, v0, [(k, f) for k, f in wide if k in dict(self._clock)],
            self._jumps, self._forced, self._wild, self._full,
        )  # fmt: skip
        shown = [*states, *self._moving]
        try:
            with np.errstate(all="ignore"):
                p, seen, last, sure = course.solve(s, end, rtol)
                most, least, when = course.extremes(
                    s, p, seen, shown if peaks is None else [k for k in shown if k in peaks]
                )
                if peaks is not None:
                    points = 2
                t = np.linspace(0, end, points)
                t = np.unique(np.r_[t, when]) if len(when) <= 60 else t
                if at is not None:
                    t = np.unique(np.asarray(at, dtype=float))
                line = course.table(s, p, t)
        except course.CourseError as exc:
            raise FormulaError(str(exc)) from exc
        except (ZeroDivisionError, OverflowError, ValueError) as exc:
            if isinstance(exc, FormulaError):
                raise
            raise FormulaError(f"the course cannot be calculated: {exc}") from exc
        for k in shown:
            if not np.isfinite(line[k]).all() or not math.isfinite(
                most.get(k, 0.0) - least.get(k, 0.0)
            ):
                raise FormulaError(f"{k} cannot be calculated over the whole time")
        final = {k: float(line[k][-1]) for k in shown}
        final.update(zip(states, map(float, last), strict=True))
        return {
            "values": {k: v0[k] for k in self.values if k not in self._moving},
            "final": final, "most": most, "least": least,
            "line": {"t": t.tolist(), **{k: np.asarray(line[k]).tolist() for k in shown}},
            "jumps": max(0, len(seen) - 2), "starts": dict(zip(states, start, strict=True)),
            "sure": sure,
        }  # fmt: skip

    def still(self) -> list[str]:
        """States that can never move: their rate is zero whatever the values are."""
        v0 = {k: x for k, x in CONSTANTS.items() if k not in self.rates}
        for k in self.order:
            if k not in self._moving:
                v0[k] = self._start(k, {}, v0)
        out = set(self.rates)
        for t, a, b in ((0.37, 0.71, 1.0), (1.9, -1.37, 0.6), (0.83, 2.9, -2.3)):
            v = {**v0, "t": t}
            v.update({k: a + b * i for i, k in enumerate(self.rates, 1)})
            try:
                for k in self._moving:
                    v[k] = self._tight[k](v)
                out -= {k for k in self.rates if self._rate[k](v) != 0}
            except (ValueError, ZeroDivisionError, OverflowError, KeyError):
                return []
        return sorted(out)

    def begins(self) -> dict[str, float]:
        """The states and their start values."""
        v0 = {k: x for k, x in CONSTANTS.items() if k not in self.rates}
        for k in self.order:
            if k not in self._moving:
                v0[k] = self._start(k, {}, v0)
        return dict(zip(self.rates, self._starts(v0), strict=True))

    def _starts(self, v0: dict[str, float]) -> list[float]:
        """Start values; one may use the start of another."""
        v, left = dict(v0), dict(self.starts)
        while left:
            ready = [k for k, tree in left.items() if not _names(tree) & set(left)]
            if not ready:
                raise FormulaError(f"the start values depend on each other: {', '.join(left)}")
            got = {}
            for k in ready:
                try:
                    got[k] = _built(left.pop(k))(v)
                except KeyError as exc:
                    raise FormulaError(
                        f"a start value uses {exc.args[0]}, which changes in time"
                    ) from exc
                except (ValueError, ZeroDivisionError, OverflowError) as exc:
                    raise FormulaError(f"{k}(0) cannot be calculated: {exc}") from exc
                if not math.isfinite(got[k]):
                    raise FormulaError(f"{k}(0) is not finite")
            v |= got
        return [v[k] for k in self.rates]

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


def _constant(x: float) -> Callable[[dict[str, Any]], Any]:
    return lambda _v: x
