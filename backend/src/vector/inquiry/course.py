"""Courses in time of a model written as equations.

A solver that chooses its own steps passes over short pulses, and values looked at only on a grid
miss their peaks. So every place where an expression jumps is found first (``step``, ``sign``,
``%``, ``a if x > y else b``): times that are fixed beforehand by solving for them, jumps that
depend on the course itself while it is calculated. Between jumps the equations are smooth and are
solved with LSODA; largest and smallest values are searched on the solution itself."""

from __future__ import annotations

import ast
import itertools
import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from numpy.typing import NDArray
from scipy.integrate import LSODA
from scipy.optimize import brentq
from scipy.special import erf, gamma

from vector.kernel import budget

type Arr = NDArray[np.float64]
type Row = dict[str, float]
type Table = dict[str, Any]  # name: number or array over the times

MOST_JUMPS = 20_000
_BIN = {ast.Add: np.add, ast.Sub: np.subtract, ast.Mult: np.multiply, ast.Div: np.divide,
        ast.Mod: np.mod, ast.Pow: np.power}  # fmt: skip
_CMP = {ast.Lt: np.less, ast.LtE: np.less_equal, ast.Gt: np.greater, ast.GtE: np.greater_equal}
_FUN: dict[str, Callable[..., Any]] = {
    "sqrt": np.sqrt, "exp": np.exp, "log": np.log, "ln": np.log, "log10": np.log10, "sin": np.sin,
    "cos": np.cos, "tan": np.tan, "asin": np.arcsin, "acos": np.arccos, "atan": np.arctan,
    "atan2": np.arctan2, "sinh": np.sinh, "cosh": np.cosh, "tanh": np.tanh, "abs": np.abs,
    "erf": erf, "gamma": gamma, "sign": np.sign, "min": np.minimum, "max": np.maximum,
    "step": lambda x: np.where(np.asarray(x) >= 0, 1.0, 0.0),
}  # fmt: skip


class CourseError(ValueError):
    pass


def names(node: ast.AST) -> set[str]:
    calls = {id(n.func) for n in ast.walk(node) if isinstance(n, ast.Call)}
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name) and id(n) not in calls}


def many(node: ast.AST) -> Callable[[Table], Any]:
    """A checked expression for whole arrays of times."""
    match node:
        case ast.Constant(value=x):
            c = float(x)  # type: ignore[arg-type]
            return lambda v: c
        case ast.Name(id=n):
            return lambda v: v[n]
        case ast.BinOp(left=a, op=op, right=b):
            f, p, q = _BIN[type(op)], many(a), many(b)
            return lambda v: f(p(v), q(v))
        case ast.UnaryOp(op=op, operand=a):
            p = many(a)
            return (lambda v: -p(v)) if isinstance(op, ast.USub) else p
        case ast.IfExp(test=t, body=a, orelse=b):
            r, p, q = many(t), many(a), many(b)
            return lambda v: np.where(np.asarray(r(v)) != 0, p(v), q(v))
        case ast.Compare(left=a, ops=[op], comparators=[b]):
            g, p, q = _CMP[type(op)], many(a), many(b)
            return lambda v: np.asarray(g(p(v), q(v)), float)
        case ast.Call(func=ast.Name(id=name), args=args):
            h, inner = _FUN[name], [many(a) for a in args]
            return lambda v: h(*[x(v) for x in inner])
    raise CourseError("unreadable expression")  # pragma: no cover - checked before


@dataclass
class Jump:
    """A place where an expression jumps: when ``where`` crosses zero, or a whole number."""

    node: ast.AST
    where: Callable[[Table], Any]
    whole: bool  # % jumps at every whole number
    fixed: bool  # depends on time only


def jumps(tree: ast.AST, moving: set[str], bound: set[str]) -> list[Jump]:
    """Jumps of an expression, inner ones first. ``bound`` names depend on the course."""
    out: list[Jump] = []
    for child in ast.iter_child_nodes(tree):
        out += jumps(child, moving, bound)
    parts: tuple[ast.AST, ast.AST] | None = None
    whole = False
    match tree:
        case ast.Compare(left=a, comparators=[b]):
            parts = a, b
        case ast.Call(func=ast.Name(id="step" | "sign"), args=[a]):
            parts = a, ast.Constant(0.0)
        case ast.BinOp(left=a, op=ast.Mod(), right=b):
            parts, whole = (a, b), True
    if parts is None or not names(tree) & moving:
        return out
    p, q = many(parts[0]), many(parts[1])
    where = (lambda v: np.divide(p(v), q(v))) if whole else (lambda v: np.subtract(p(v), q(v)))
    return [*out, Jump(tree, where, whole, not names(tree) & bound)]


def smooth_parts(tree: ast.AST, moving: set[str], bound: set[str]) -> list[ast.AST]:
    """Largest parts of an expression that depend on time alone (not the bare time)."""
    n = names(tree)
    if not n & moving or (isinstance(tree, ast.Name) and tree.id == "t"):
        return []
    if not n & bound:
        return [tree]
    return [x for c in ast.iter_child_nodes(tree) for x in smooth_parts(c, moving, bound)]


@dataclass
class System:
    """What the solver needs to know of a model."""

    states: list[str]
    start: list[float]
    #: one row of all values from the states; ``modes`` holds jumps in the place they have now
    rate: Callable[[float, Arr, dict[int, float]], list[float]]
    #: all moving values over many times, in order
    values: list[tuple[str, Callable[[Table], Any]]]
    held: Row
    clock: list[tuple[str, Callable[[Table], Any]]]  # moving values that depend on time only
    jumps: list[Jump]
    forced: list[Callable[[Table], Any]]  # smooth functions of time in the equations
    lone: bool  # some value depends on time only: look at it closely, too


@dataclass
class Pieces:
    """The solution, step by step."""

    t0: list[float] = field(default_factory=list)
    t1: list[float] = field(default_factory=list)
    of: list[Any] = field(default_factory=list)
    _all: tuple[Arr, Arr, Arr, Arr] | None = None

    def at(self, t: Arr) -> Arr:
        if self._all is None or len(self._all[0]) != len(self.of):
            # every step is a polynomial in (t - its end)/h (Nordsieck form of the solver)
            m = max(q.yh.shape[1] for q in self.of)
            c = np.zeros((m, len(self.of), self.of[0].yh.shape[0]))
            for k, q in enumerate(self.of):
                c[: q.yh.shape[1], k] = q.yh.T
            ends = np.array([[q.t, q.h] for q in self.of])
            self._all = ends[:, 0], ends[:, 1], c, np.array(self.t0)
        end, h, c, begin = self._all
        i = np.clip(np.searchsorted(begin, t, side="right") - 1, 0, len(end) - 1)
        x = ((t - end[i]) / h[i])[:, None]
        out = c[-1][i]
        for power in c[-2::-1]:
            out = out * x + power[i]
        back: Arr = out.T
        return back


def _spread(a: float, b: float, n: int) -> Arr:
    """Points from a to b, not evenly, so that no rhythm hides between them."""
    u = np.arange(1, n - 1) + 0.6 * (np.modf(np.arange(1, n - 1) * 0.6180339887)[0] - 0.5)
    out: Arr = np.r_[a, a + (b - a) * u / (n - 1), b]
    return out


def _inside(a: float, b: float) -> tuple[float, float]:
    d = max(1e-9 * (b - a), 4 * math.ulp(max(abs(a), abs(b))))
    return a + d, b - d


def _merge(breaks: Iterable[float], end: float) -> list[float]:
    out = [0.0]
    for t in sorted(breaks):
        if t - out[-1] > 1e-13 * end and end - t > 1e-13 * end:
            out.append(t)
    return [*out, end]


def _look(s: System, t: Arr) -> Table:
    v: Table = {**s.held, "t": t}
    for k, f in s.clock:
        v[k] = f(v)
    return v


def clock_jumps(s: System, end: float) -> list[float]:
    """Times at which something jumps by the clock."""
    breaks = [0.0, end]
    for j in s.jumps:
        if not j.fixed:
            continue
        found: list[float] = []

        def q(t: Arr, j: Jump = j) -> Arr:
            x = np.broadcast_to(np.asarray(j.where(_look(s, t)), float), t.shape)
            return np.where(np.isfinite(x), x, np.nan)

        count = max(9, 4000 // len(breaks))
        for a0, b0 in itertools.pairwise(breaks):
            budget.check()
            a, b = _inside(a0, b0)
            if b <= a:
                continue
            t = np.linspace(a, b, 5)
            x = q(t)
            if np.isnan(x).any():
                continue
            size = np.abs(x).max() or 1.0
            if np.abs(x - np.linspace(x[0], x[-1], 5)).max() <= 1e-9 * size:
                # a straight line: solved exactly
                if x[-1] == x[0]:
                    continue
                lo, hi = sorted((x[0], x[-1]))
                if j.whole and hi - lo > MOST_JUMPS:
                    raise CourseError(_TOO_OFTEN)
                marks = np.arange(math.ceil(lo), math.floor(hi) + 1.0) if j.whole else [0.0]
                found += [a + (b - a) * (m - x[0]) / (x[-1] - x[0]) for m in marks if lo <= m <= hi]
                continue
            n, before = count, -1
            while True:
                t = _spread(a, b, n)
                x = q(t)
                level = np.floor(x) if j.whole else np.where(x >= 0, 1.0, 0.0)
                cross = np.flatnonzero(np.abs(np.diff(level)) > 0)
                if n > count and len(cross) == before:
                    break
                before = len(cross)
                n *= 4
                if n > 300_000 or len(cross) > MOST_JUMPS:
                    raise CourseError(_TOO_OFTEN)
            if not len(cross):
                continue
            lo_t, hi_t = t[cross].copy(), t[cross + 1].copy()
            for _ in range(60):
                mid = (lo_t + hi_t) / 2
                z = q(mid)
                same = (np.floor(z) if j.whole else np.where(z >= 0, 1.0, 0.0)) == level[cross]
                lo_t, hi_t = np.where(same, mid, lo_t), np.where(same, hi_t, mid)
            found += hi_t.tolist()
        breaks = _merge([*breaks, *found], end)
        if len(breaks) > MOST_JUMPS:
            raise CourseError(_TOO_OFTEN)
    return breaks


_TOO_OFTEN = (f"something switches more than {MOST_JUMPS} times by the clock: take a shorter time, "
              "or the mean of the fast switching")  # fmt: skip


def quick_places(s: System, breaks: list[float], end: float) -> tuple[list[float], list[float]]:
    """Short smooth events (a narrow bell curve): borders around them, and the longest step
    allowed in each piece."""
    marks: list[tuple[float, float]] = []
    if s.forced and len(breaks) < 2000:
        per = max(12, 20_000 // (len(breaks) - 1))
        for a0, b0 in itertools.pairwise(breaks):
            a, b = _inside(a0, b0)
            if b <= a:
                continue
            t = _spread(a, b, per)
            v = _look(s, t)
            for f in s.forced:
                x = np.broadcast_to(np.asarray(f(v), float), t.shape)
                span = np.ptp(x)
                if not np.isfinite(span) or span <= 1e-12 * np.abs(x).max():
                    continue
                w = (t[1:-1] - t[:-2]) / (t[2:] - t[:-2])
                off = np.abs(x[1:-1] - (x[:-2] + w * (x[2:] - x[:-2]))) > 0.002 * span
                if not off.any() or off.mean() > 0.2:
                    continue  # slow everywhere, or lively everywhere: the solver sees it
                at = np.flatnonzero(off) + 1
                for g in np.split(at, np.flatnonzero(np.diff(at) > 6) + 1):
                    marks.append((t[max(0, g[0] - 3)], t[min(len(t) - 1, g[-1] + 3)]))
    if len(marks) > 3000:
        marks = []
    cuts = _merge([*breaks[1:-1], *(x for m in marks for x in m)], end)
    steps = []
    for a, b in itertools.pairwise(cuts):
        mid = (a + b) / 2
        steps.append((b - a) / 16 if any(m[0] < mid < m[1] for m in marks) else np.inf)
    return cuts, steps


def solve(s: System, end: float, rtol: float = 1e-9) -> tuple[Pieces, list[float], Arr]:
    """The course, times of all jumps, and the states at the end."""
    budget.check()
    cuts, longest = quick_places(s, clock_jumps(s, end), end)
    y0 = np.array(s.start, float)
    with np.errstate(all="ignore"):
        slope = np.abs(np.array(s.rate(_inside(0, cuts[1])[0], y0, {}), float))
    # how small a value may matter: each state on its own scale
    near = np.minimum(np.where(y0 != 0, np.abs(y0), np.inf),
                      np.where(slope > 0, slope * end, np.inf))  # fmt: skip
    atol = 1e-10 * np.clip(np.where(np.isfinite(near), near, 1.0), 1e-280, 1.0)
    for _ in range(3):
        got = _follow(s, cuts, longest, y0, rtol, atol)
        size = got[3]
        coarse = (size > 0) & (atol > 1e-7 * size)
        if not coarse.any():
            break
        atol = np.where(coarse, 1e-11 * size, atol)
    return got[0], got[1], got[2]


def _follow(s: System, cuts: list[float], longest: list[float], y0: Arr, rtol: float,
            atol: Arr) -> tuple[Pieces, list[float], Arr, Arr]:  # fmt: skip
    pieces, seen = Pieces(), list(cuts)
    y, size = y0, np.abs(y0)
    free = [(i, j) for i, j in enumerate(s.jumps) if not j.fixed]
    end = cuts[-1]
    flips = quick = stuck = 0

    def look(t: Arr, x: Arr) -> Table:
        v: Table = {**s.held, "t": t, **dict(zip(s.states, x, strict=True))}
        for k, f in s.values:
            v[k] = f(v)
        return v

    for a0, b0, most in zip(cuts[:-1], cuts[1:], longest, strict=True):
        lo, hi = _inside(a0, b0)
        if hi <= lo:
            continue
        now = a0
        modes: dict[int, float] = {}
        if free:
            v0 = look(np.array([lo]), y[:, None])
            for i, j in free:
                x = float(np.asarray(j.where(v0)).ravel()[0])
                modes[i] = math.floor(x) if j.whole else float(x >= 0)
        while now < b0:

            def rate(t: float, x: Arr, lo: float = lo, hi: float = hi,
                     modes: dict[int, float] = modes) -> list[float]:  # fmt: skip
                budget.check()
                return s.rate(min(max(t, lo), hi), x, modes)

            solver = LSODA(rate, now, y, b0, max_step=min(most, b0 - now), rtol=rtol, atol=atol)
            hit: tuple[float, int, float] | None = None
            while solver.status == "running" and hit is None:
                solver.step()
                if solver.status == "failed" or not np.isfinite(solver.y).all():
                    raise CourseError("the course runs away or cannot be followed to the end")
                of, t0, t1 = solver.dense_output(), float(solver.t_old), float(solver.t)
                stuck = stuck + 1 if t1 - t0 < 1e-13 * end else 0
                if stuck > 1000:
                    raise CourseError(
                        f"the course cannot be followed beyond t = {t1:.6g}: something there "
                        "changes without bound"
                    )
                if free:
                    ts = np.linspace(t0, t1, 9)
                    v = look(np.clip(ts, lo, hi), of(ts))
                    for i, j in free:
                        q = np.broadcast_to(np.asarray(j.where(v), float), ts.shape)
                        got = _crossed(q, modes[i], j.whole)
                        if got is None:
                            continue
                        k, level, side = got

                        def g(t: float, j: Jump = j, level: float = level, of: Any = of) -> float:
                            one = look(np.array([min(max(t, lo), hi)]), of(np.array([t])))  # noqa: B023
                            return float(np.asarray(j.where(one)).ravel()[0]) - level

                        ga, gb = g(ts[k - 1]), g(ts[k])
                        at = float(ts[k - 1])
                        if ga * gb < 0:
                            at = brentq(g, ts[k - 1], ts[k], xtol=1e-15 * end)
                        if hit is None or at < hit[0]:
                            hit = at, i, side
                stop = t1 if hit is None else hit[0]
                if stop > t0:
                    pieces.t0.append(t0)
                    pieces.t1.append(stop)
                    pieces.of.append(of)
                y = np.asarray(of(stop) if hit else solver.y, float)
                size = np.maximum(size, np.abs(y))
            if hit is None:
                break
            at, i, side = hit
            flips += 1
            quick = quick + 1 if at - now < 1e-9 * end else 0
            if quick > 8 or flips > MOST_JUMPS:
                raise CourseError(
                    "a switch flips back and forth without end, because it has no band between on "
                    "and off: let it change gradually, for example min(1, max(0, (20 - T)/0.1)) "
                    "instead of 1 if T < 20 else 0"
                )
            modes[i] = side
            seen.append(at)
            now = at
    return pieces, sorted(seen), y, size


def _crossed(x: Arr, mode: float, whole: bool) -> tuple[int, float, float] | None:
    """First point beyond the place where the jump is held: its index, the level crossed and the
    new place. The start itself does not count: right after a jump it lies on the border."""
    x = np.r_[mode + 0.5 if whole else 0.0, x[1:]]
    if whole:
        up, down = np.flatnonzero(x > mode + 1), np.flatnonzero(x < mode)
        first = min((a[0] for a in (up, down) if len(a)), default=None)
        if first is None:
            return None
        rises = bool(x[first] > mode + 1)
        return int(first), mode + rises, mode + 1 if rises else mode - 1
    away = np.flatnonzero(x < 0 if mode else x > 0)
    return (int(away[0]), 0.0, 1.0 - mode) if len(away) else None


def table(s: System, p: Pieces, t: Arr, at: Arr | None = None) -> Table:
    """All values at these times; ``at`` moves a time to one side of a jump."""
    v: Table = {**s.held, "t": t if at is None else at}
    v.update(zip(s.states, p.at(t), strict=True))
    for k, f in s.values:
        v[k] = np.broadcast_to(np.asarray(f(v), float), t.shape)
    return v


def extremes(s: System, p: Pieces, seen: list[float], shown: list[str]
             ) -> tuple[dict[str, float], dict[str, float], list[float]]:  # fmt: skip
    """Largest and smallest values of the course itself, and when they occur."""
    if not shown:
        return {}, {}, []
    a, b = np.array(p.t0), np.array(p.t1)
    u = np.linspace(0, 1, 8 if len(a) < 20_000 else 3)
    t = (a[:, None] + (b - a)[:, None] * u).ravel()
    edge = np.array(seen)
    # both sides of every jump
    d = np.maximum(1e-9 * np.r_[np.diff(edge), 0], 4 * np.spacing(np.abs(edge)))
    sides = np.r_[edge[:-1] + d[:-1], edge[1:] - d[:-1]]
    more = [_spread(0, b[-1], 20_000)] if s.lone else []
    t = np.unique(np.clip(np.concatenate([t, sides, *more]), 0, b[-1]))
    v = table(s, p, t)
    most: dict[str, float] = {}
    least: dict[str, float] = {}
    when: list[float] = []
    for k in shown:
        x = np.asarray(v[k])
        for sign, out in ((1.0, most), (-1.0, least)):
            i = int(np.argmax(sign * x))
            top, at = float(x[i]), float(t[i])
            lo, hi = float(t[max(0, i - 1)]), float(t[min(len(t) - 1, i + 1)])
            for _ in range(3):
                if hi - lo <= 8 * math.ulp(hi):
                    break
                fine = np.linspace(lo, hi, 41)
                y = np.asarray(table(s, p, fine)[k])
                m = int(np.argmax(sign * y))
                if sign * y[m] > sign * top:
                    top, at = float(y[m]), float(fine[m])
                lo, hi = float(fine[max(0, m - 1)]), float(fine[min(40, m + 1)])
            out[k] = top
            when.append(at)
    return most, least, when
