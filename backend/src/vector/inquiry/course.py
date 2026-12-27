"""Courses in time of a model written as equations.

A solver that chooses its own steps passes over short pulses, and values looked at only on a grid
miss their peaks. So every place where an expression jumps is found first (``step``, ``sign``,
``%``, ``a if x > y else b``): times that are fixed beforehand by solving for them, jumps that
depend on the course itself while it is calculated. Between jumps the equations are smooth and are
solved with LSODA. Then the course found is looked at again closely (``_Follow.audit``): a step that
passed over a switch or a short event is thrown away and taken again in small steps. Largest and
smallest values are searched on the solution itself."""

from __future__ import annotations

import ast
import itertools
import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from numpy.typing import NDArray
from scipy.integrate import LSODA, Radau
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
    border: float = 1.0  # the place held exactly on the border: 1 above, 0 below, 0.5 neither


def jumps(tree: ast.AST, moving: set[str], bound: set[str]) -> list[Jump]:
    """Jumps of an expression, inner ones first. ``bound`` names depend on the course."""
    out: list[Jump] = []
    for child in ast.iter_child_nodes(tree):
        out += jumps(child, moving, bound)
    parts: tuple[ast.AST, ast.AST] | None = None
    whole, border = False, 1.0
    match tree:
        case ast.Compare(left=a, ops=[op], comparators=[b]):
            parts = a, b
            border = 0.0 if isinstance(op, (ast.Gt, ast.LtE)) else 1.0
        case ast.Call(func=ast.Name(id="step" | "sign" as f), args=[a]):
            parts = a, ast.Constant(0.0)
            border = 1.0 if f == "step" else 0.5
        case ast.BinOp(left=a, op=ast.Mod(), right=b):
            parts, whole = (a, b), True
    if parts is None or not names(tree) & moving:
        return out
    p, q = many(parts[0]), many(parts[1])
    where = (lambda v: np.divide(p(v), q(v))) if whole else (lambda v: np.subtract(p(v), q(v)))
    return [*out, Jump(tree, where, whole, not names(tree) & bound, border)]


def smooth_parts(tree: ast.AST, moving: set[str], bound: set[str]) -> list[ast.AST]:
    """Largest parts of an expression that depend on time alone (not the bare time)."""
    n = names(tree)
    if not n & moving or (isinstance(tree, ast.Name) and tree.id == "t"):
        return []
    if not n & bound:
        return [tree]
    return [x for c in ast.iter_child_nodes(tree) for x in smooth_parts(c, moving, bound)]


def wild_terms(tree: ast.AST, moving: set[str], bound: set[str]) -> list[ast.AST]:
    """The summands of an expression that can change much faster than the states they are made of:
    those with a function, or a division by or a power of something moving."""
    match tree:
        case ast.BinOp(left=a, op=ast.Add() | ast.Sub(), right=b):
            return [*wild_terms(a, moving, bound), *wild_terms(b, moving, bound)]
        case ast.UnaryOp(operand=a):
            return wild_terms(a, moving, bound)
    if not names(tree) & bound:
        return []
    for n in ast.walk(tree):
        match n:
            case ast.Call(func=ast.Name(id=f), args=args) if f not in ("sign", "step"):
                quick = any(names(a) & moving for a in args)
            case ast.BinOp(op=ast.Div(), right=b):
                quick = bool(names(b) & moving)
            case ast.BinOp(left=a, op=ast.Pow(), right=b):
                quick = bool(names(n) & moving) and not (
                    isinstance(b, ast.Constant) and b.value in (1, 2, 3, 4)
                )
            case _:
                quick = False
        if quick:
            return [tree]
    return []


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
    wild: list[Callable[[Table], Any]]  # summands that may change faster than the states
    full: list[Callable[[Table], Any]]  # the rate of each state over many times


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


class _Step:
    """A step of the implicit method, written like those of the other solver."""

    def __init__(self, q: Any) -> None:
        self.t, self.h = float(q.t), float(q.t - q.t_old)
        c = np.c_[q.y_old, q.Q]  # powers of (t - start)/h; here from the end of the step
        n = c.shape[1]
        self.yh: Arr = c @ np.array([[math.comb(k, j) for j in range(n)] for k in range(n)], float)

    def __call__(self, t: Arr) -> Arr:
        out: Arr = self.yh @ ((t - self.t) / self.h) ** np.arange(self.yh.shape[1])[:, None]
        return out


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


def _short(t: Arr, x: Arr) -> list[tuple[float, float]]:
    """Where a value does something short, at every width: neighbours at growing distance. A large
    event must not hide a smaller one, so what is found is left out and the rest looked at again."""
    marks: list[tuple[float, float]] = []
    if not np.isfinite(x).all():
        return marks
    least = 1e-6 * np.ptp(x) + 1e-12 * np.abs(x).max()
    left = np.ones(len(t), bool)
    for _ in range(6):
        span = np.ptp(x[left]) if left.any() else 0.0
        if span <= least:
            break
        before = len(marks)
        for m in (1, 6, 36, 216):
            if len(t) < 8 * m:
                break
            q, y, new = t[::m], x[::m], left[::m]
            w = (q[1:-1] - q[:-2]) / (q[2:] - q[:-2])
            off = np.abs(y[1:-1] - (y[:-2] + w * (y[2:] - y[:-2]))) > 0.002 * span
            # only where nothing was found yet, also not beside it
            off &= new[1:-1] & new[:-2] & new[2:]
            if not off.any() or off.mean() > 0.5:
                continue  # slow everywhere, or lively everywhere: the solver sees it
            at = np.flatnonzero(off) + 1
            for g in np.split(at, np.flatnonzero(np.diff(at) > 6) + 1):
                marks.append((q[max(0, g[0] - 3)], q[min(len(q) - 1, g[-1] + 3)]))
        if len(marks) == before or len(marks) > 3000:
            break
        for a, b in marks[before:]:
            left[np.searchsorted(t, a) : np.searchsorted(t, b, "right")] = False
    return marks


def _joined(marks: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """The same event found at several distances is one event."""
    out: list[tuple[float, float]] = []
    for a, b in sorted(marks):
        if out and a <= out[-1][1]:
            out[-1] = out[-1][0], max(b, out[-1][1])
        else:
            out.append((a, b))
    return out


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
                marks += _short(t, x)
    if len(_joined(marks)) > 3000:
        marks = []  # ``solve`` then sees that something is missing and takes short steps
    cuts = _merge([*breaks[1:-1], *(x for m in marks for x in m)], end)
    edges = np.array(cuts)
    mid = (edges[1:] + edges[:-1]) / 2
    opened = np.searchsorted(np.sort([m[0] for m in marks]), mid)
    closed = np.searchsorted(np.sort([m[1] for m in marks]), mid)
    steps: Arr = np.where(opened > closed, np.diff(edges) / 16, np.inf)
    return cuts, steps.tolist()


def solve(s: System, end: float, rtol: float = 1e-9) -> tuple[Pieces, list[float], Arr, bool]:
    """The course, times of all jumps, the states at the end, and whether the course agrees with
    its own rates. If not, something was passed over: it is followed again in shorter steps."""
    budget.check()
    cuts, longest = quick_places(s, clock_jumps(s, end), end)
    f = _follow(s, cuts, longest, rtol)
    off = _missing(s, f, end)
    for step in (end / 1_000, end / 10_000):
        if off <= 1:
            break
        try:
            again = _follow(s, cuts, [min(x, step) for x in longest], rtol)
        except CourseError:
            break
        now = _missing(s, again, end)
        if now < off:
            f, off = again, now
    return f.pieces, sorted(f.seen), f.y, off <= 1


def _missing(s: System, f: _Follow, end: float) -> float:
    """What each rate adds up to along the course found, against how far the state moved, as a
    multiple of what the coarse sum can explain."""
    # evenly, and where the solver took its steps: a steep front needs looks of its own
    a, b = np.array(f.pieces.t0), np.array(f.pieces.t1)
    if len(a) > 100_000:
        a = b = np.zeros(0)
    t = np.unique(np.r_[_spread(0, end, 60_001), *(a + (b - a) * u for u in (0, 0.25, 0.5, 0.75))])
    v = table(s, f.pieces, t)
    wide = np.diff(t)
    worst = 0.0
    for k, rate in enumerate(s.full):
        r = np.broadcast_to(np.asarray(rate(v), float), t.shape)
        if not np.isfinite(r).all():
            continue
        total = float(((r[1:] + r[:-1]) / 2 * wide).sum())
        whole = float((np.abs(r[1:] + r[:-1]) / 2 * wide).sum())
        # a jump lies anywhere between two looks: such errors add up like random ones
        jumps = float(np.sqrt((np.square(np.diff(r) * wide)).sum()))
        moved = float(f.y[k] - s.start[k])
        # against what flowed, not against the size: a full tank must not hide a missed dose
        room = 1e-3 * whole + 1e-12 * float(f.size[k]) + 2 * jumps + 100 * float(f.used[k])
        if room > 0:
            worst = max(worst, abs(total - moved) / room)
    return worst


def _follow(s: System, cuts: list[float], longest: list[float], rtol: float) -> _Follow:
    top = np.full(len(s.start), np.inf)  # greatest absolute tolerance, once sizes are known
    failed = False
    for _ in range(4):
        f = _Follow(s, cuts, longest, rtol, top)
        try:
            f.go()
        except CourseError:
            if failed:
                raise
            # the sizes were guessed: too coarse a guess can drive a stiff course away
            failed, top = True, np.where(f.used > 0, 1e-4 * f.used, top)
            continue
        real = f.reach(f.low, f.high, f.size)
        coarse = (real > 0) & (f.used > 1e3 * rtol * real) & (f.used > 1e-13 * f.size)
        coarse &= f.used > 1e-300
        if not coarse.any():
            break
        top = np.where(coarse, 0.01 * rtol * real, top)
    return f


#: looks at a course: this many over the whole time, and at least this many in each step
LOOKS, IN_STEP = 20_000, 33


class _Follow:
    """One way through the time, from cut to cut."""

    def __init__(self, s: System, cuts: list[float], longest: list[float], rtol: float,
                 top: Arr) -> None:  # fmt: skip
        self.s, self.cuts, self.longest, self.rtol, self.top = s, cuts, longest, rtol, top
        self.end = cuts[-1]
        self.y = np.array(s.start, float)
        self.size = np.abs(self.y)  # largest so far
        self.low, self.high = self.y.copy(), self.y.copy()
        self.used = np.zeros(len(self.y))  # largest absolute tolerance used
        self.pieces, self.seen = Pieces(), list(cuts)
        self.free = [(i, j) for i, j in enumerate(s.jumps) if not j.fixed]
        self.flips = self.quick = self.stuck = 0
        self.doubt = [6.0] * len(s.wild)  # looks again that changed nothing, still allowed
        self.loud = [0.0] * len(s.wild)  # largest value of each summand so far
        self.events, self.last = 0, -math.inf  # short events found, and the last jump
        self.lo = self.hi = 0.0
        self.modes: dict[int, float] = {}
        self.move: Arr = np.zeros(len(self.y))  # how far each state may go in this stretch

    def look(self, t: Arr, x: Arr) -> Table:
        s = self.s
        v: Table = {**s.held, "t": np.clip(t, self.lo, self.hi)}
        v.update(zip(s.states, x, strict=True))
        for k, f in s.values:
            v[k] = f(v)
        return v

    def rate(self, t: float, x: Arr) -> list[float]:
        budget.check()
        return self.s.rate(min(max(t, self.lo), self.hi), x, self.modes)

    def tolerance(self, a: float, b: float) -> Arr:
        """How small a value may matter from here on: each state on its own scale. A state at rest
        or still nearly at rest gets the size that its rate, or the states that move it, will soon
        give it. What counts for a large value is how far it moves (a temperature in kelvin)."""
        move = np.zeros(len(self.y))
        for _ in range(len(move)):
            before = move
            for t in np.linspace(a, b, 9)[1:-1]:
                try:
                    f = np.abs(np.array(self.rate(t, self.y + before / 16), float))
                except ValueError:  # outside the model there: nothing to learn
                    continue
                # a state whose size is already known is not guessed again
                f = np.where(np.isfinite(f) & (before == 0), f, 0)
                move = np.maximum(move, f * (b - a))
            if ((move > 0) == (before > 0)).all():
                break
        self.move = move
        y = self.reach(self.low, self.high, np.abs(self.y), move)
        size = self.reach(self.low, self.high, self.size, move)
        scale = np.maximum(y, 1e-3 * size)
        scale = np.where(y > 0, np.maximum(scale, 1e-6 * move), np.maximum(scale, move))
        scale = np.where(scale > 0, scale, 1.0)
        out: Arr = np.minimum(0.1 * self.rtol * np.clip(scale, 1e-270, 1e30), self.top)
        self.used = np.maximum(self.used, out)
        return out

    @staticmethod
    def reach(low: Arr, high: Arr, size: Arr, move: Arr | float = 0.0) -> Arr:
        """The size of a value, or how far it moves, whichever is less."""
        way = np.maximum(high - low, move)
        return np.where(way > 1e-13 * size, np.minimum(size, way), size)

    def go(self) -> None:
        for a0, b0, most in zip(self.cuts[:-1], self.cuts[1:], self.longest, strict=True):
            self.lo, self.hi = _inside(a0, b0)
            if self.hi <= self.lo:
                continue
            if self.free:
                v0 = self.look(np.array([self.lo]), self.y[:, None])
                self.modes = {}
                for i, j in self.free:
                    x = float(np.asarray(j.where(v0)).ravel()[0])
                    self.modes[i] = (
                        math.floor(x) if j.whole else j.border if x == 0 else float(x > 0)
                    )
            now = a0
            # short events found by looking again: until when, longest step, how often refined,
            # which summand showed it, and the states the hasty way had given there
            small: list[tuple[float, float, int, int, Arr]] = []
            while now < b0:
                to, step, deep = (small[-1][0], small[-1][1], small[-1][2]) if small else (
                    b0, most, 0)  # fmt: skip
                if self.events > 5:  # many events: no use in solving to the end after each
                    to = min(to, now + self.end / 50)
                way, hit = self.stretch(now, to, step)
                found = self.audit(way, hit, deep)
                if isinstance(found, _Event):
                    # the whole step is taken again: up to the event, then through it
                    self.keep(way, found.start)
                    until = min(found.until, to)
                    hasty = way.at(np.array([until]))[:, 0]
                    self.events += 1
                    small.append((until, min(step, found.step), deep + 1, found.which, hasty))
                    if found.opens > found.start:
                        small.append((found.opens, step, deep + 1, -1, hasty))
                    now = found.start
                    continue
                hit = found
                if hit is None:
                    self.keep(way, to)
                    self.doubt = [min(6.0, n + 100 * (to - now) / self.end) for n in self.doubt]
                    now = to
                    if small and now >= small[-1][0]:
                        *_, which, hasty = small.pop()
                        off = np.abs(self.y - hasty)
                        if (
                            which >= 0
                            and (
                                off <= 100 * self.rtol * self.reach(self.low, self.high, self.size)
                            ).all()
                        ):
                            self.doubt[which] -= 1
                        elif which >= 0:
                            self.doubt[which] = 6
                    while small and now >= small[-1][0]:
                        small.pop()
                    continue
                at, i, side = hit
                self.keep(way, at)
                self.flips += 1
                self.quick = self.quick + 1 if at - self.last < 1e-9 * self.end else 0
                self.last = at
                if self.quick > 8 or self.flips > MOST_JUMPS:
                    raise CourseError(
                        f"at t = {at:.6g} a switch flips back and forth without end, because it "
                        "has no band between on and off: let it change gradually, for example "
                        "tanh(v/0.01) instead of sign(v), or min(1, max(0, (20 - T)/0.1)) instead "
                        "of 1 if T < 20 else 0"
                    )
                self.modes = {**self.modes, i: side}
                self.seen.append(at)
                now = at
                while small and now >= small[-1][0]:
                    small.pop()

    def keep(self, way: Pieces, until: float) -> None:
        """Take over what was calculated up to here."""
        p = self.pieces
        for a, b, of in zip(way.t0, way.t1, way.of, strict=True):
            if a >= until:
                break
            p.t0.append(a)
            p.t1.append(min(b, until))
            p.of.append(of)
        if way.of and until > way.t0[0]:
            self.y = np.asarray(way.at(np.array([until]))[:, 0], float)
            ends = way.at(np.minimum(np.array(way.t1), until))
            self.size = np.maximum(self.size, np.abs(ends).max(axis=1))
            self.low = np.minimum(self.low, ends.min(axis=1))
            self.high = np.maximum(self.high, ends.max(axis=1))

    def stretch(self, a: float, b: float, most: float
                ) -> tuple[Pieces, tuple[float, int, float] | None]:  # fmt: skip
        """Solve until ``b`` or until something jumps."""
        way = Pieces()
        base = self.tolerance(a, b)
        low, high = self.low.copy(), self.high.copy()
        # the solver would take its accuracy from the size of a value; here it comes from how far
        # the value has moved, so it is given anew for every step (the solver reads this array)
        allowed = base.copy()
        solver = LSODA(self.rate, a, self.y, b, max_step=min(most, b - a), rtol=3e-14,
                       atol=allowed)  # fmt: skip
        solver._lsoda_solver._integrator.call_args[1] = allowed
        steps = 0
        while solver.status == "running":
            steps += 1
            if steps % 1500 == 0 and isinstance(solver, LSODA) and self.held_back(solver, b):
                solver = Radau(self.rate, solver.t, solver.y, b, max_step=min(most, b - a),
                               rtol=3e-14, atol=allowed)  # fmt: skip
            near = self.reach(low, high, np.abs(solver.y), self.move)
            allowed[:] = base + self.rtol * near + 1e-13 * np.abs(solver.y)
            solver.step()
            low, high = np.minimum(low, solver.y), np.maximum(high, solver.y)
            if solver.status == "failed" or not np.isfinite(solver.y).all():
                raise CourseError("the course runs away or cannot be followed to the end")
            t0, t1 = float(solver.t_old), float(solver.t)
            self.stuck = self.stuck + 1 if t1 - t0 < 1e-13 * self.end else 0
            if self.stuck > 1000:
                raise CourseError(
                    f"the course cannot be followed beyond t = {t1:.6g}: the steps needed there "
                    "become too small, as when a value grows without bound"
                )
            if t1 <= t0:
                continue
            way.t0.append(t0)
            way.t1.append(t1)
            q = solver.dense_output()
            way.of.append(q if isinstance(solver, LSODA) else _Step(q))
            if self.free:
                ts = np.linspace(t0, t1, 9)
                hit = self.first(way, ts, way.of[-1](ts))
                if hit is not None:
                    return way, hit
        return way, None

    def held_back(self, solver: Any, b: float) -> bool:
        """Whether the tiny steps come from the method and not from the course. Near a balance of
        very fast rates the solver sees only rounding errors, never notices that the model is
        stiff, and creeps along at the edge of its stability."""
        h = float(solver.t - solver.t_old)
        if h <= 0 or (b - solver.t) / h < 20_000:
            return False
        y, n = np.array(solver.y, float), len(solver.y)
        there = np.array(self.rate(solver.t, y), float)
        slopes = np.zeros((n, n))
        for k in range(n):
            d = 1e-7 * max(abs(y[k]), self.size[k], self.move[k]) or 1e-7
            moved = y.copy()
            moved[k] += d
            try:
                slopes[:, k] = (np.array(self.rate(solver.t, moved), float) - there) / d
            except ValueError:
                return False
        if not np.isfinite(slopes).all():
            return False
        fast = np.linalg.eigvals(slopes)
        worst = fast[np.argmax(np.abs(fast))]
        return bool(-worst.real * h > 0.02 and abs(worst.imag) < -worst.real)

    def first(self, way: Pieces, ts: Arr, x: Arr) -> tuple[float, int, float] | None:
        """The first jump over these times."""
        v = self.look(ts, x)
        hit: tuple[float, int, float] | None = None
        for i, j in self.free:
            q = np.broadcast_to(np.asarray(j.where(v), float), ts.shape)
            # so near behind the last jump rounding decides, not the course
            q = np.where(ts - ts[0] < 1e-12 * self.end, q[0], q)
            got = _crossed(q, self.modes[i], j.whole)
            if got is None:
                continue
            k, level, side = got

            def g(t: float, j: Jump = j, level: float = level) -> float:
                at = np.array([t])
                return float(np.asarray(j.where(self.look(at, way.at(at)))).ravel()[0]) - level

            at, ga, gb = float(ts[k - 1]), g(ts[k - 1]), g(ts[k])
            if ga * gb < 0:
                at = float(brentq(g, ts[k - 1], ts[k], xtol=1e-15 * self.end))
            if hit is None or at < hit[0]:
                hit = at, i, side
        return hit

    def gaps(self, way: Pieces, v: Table, ts: Arr, x: Arr, step: Any, first: Any, n: Any) -> Arr:
        """How far each step is from what its own rates add up to, against what is allowed: the
        largest difference on the way, not only at the end, where an event that pushes and pulls
        alike leaves nothing. A step that saw everything agrees; one that passed over does not."""
        out = np.zeros(len(n))
        wide = np.diff(ts, append=ts[-1])
        wide[first[1:] - 1] = 0  # between two steps
        begin = np.repeat(first[:-1], np.diff(first))
        moved = x - x[:, begin]
        # a very fast rate turns the last digits of a value into a large change of the rate
        near = np.maximum(self.size[:, None], np.abs(x))
        near = self.reach(self.low[:, None], self.high[:, None], near)
        shift = 10 * (self.used[:, None] + self.rtol * near) + 1e-13 * np.abs(x)
        others = []
        for j in range(len(x)):
            y = x.copy()
            y[j] += shift[j]
            others.append(self.look(ts, y))
        for k, f in enumerate(self.s.full):
            r = np.broadcast_to(np.asarray(f(v), float), ts.shape)
            pair = (r + np.append(r[1:], r[-1])) / 2 * wide
            total = np.cumsum(np.r_[0.0, pair[:-1]])
            total = total - total[begin]
            # Richardson: the same with every other point, where the count allows it
            rough = np.add.reduceat(np.abs(pair), first[:-1])
            h = wide[first[:-1]]
            slope = np.gradient(r)
            total = total - np.repeat(h, np.diff(first)) / 12 * (slope - slope[begin])
            ends = first[1:] - 1
            most = np.maximum(self.size[k], np.maximum.accumulate(np.abs(x[k]))[ends])
            low = np.minimum(self.low[k], np.minimum.accumulate(x[k])[ends])
            high = np.maximum(self.high[k], np.maximum.accumulate(x[k])[ends])
            most = self.reach(low, high, most)
            room = np.maximum(1e-5 * rough, 100 * self.rtol * most)
            for u in others:
                off = np.abs(np.broadcast_to(np.asarray(f(u), float), ts.shape) - r)
                # its usual size within the step (median): an event is only a small part of one
                off = np.where(np.isfinite(off), off, 0)[np.lexsort((off, step))]
                room = room + off[first[:-1] + n // 2] * h * n
            with np.errstate(all="ignore"):
                part = np.maximum.reduceat(np.abs(total - moved[k]), first[:-1]) / room
            out = np.maximum(out, np.where(np.isfinite(part), part, np.where(rough > 0, 2, 0)))
        return out

    def audit(self, way: Pieces, hit: tuple[float, int, float] | None, deep: int
              ) -> tuple[float, int, float] | _Event | None:  # fmt: skip
        """Look at the course found much closer than the solver did."""
        wild = [i for i, n in enumerate(self.doubt) if n >= 1] if deep < 4 else []
        if not way.of or not (self.free or wild):
            return hit
        a, b = np.array(way.t0), np.array(way.t1)
        if hit is not None:
            b = np.minimum(b, hit[0])
        n = np.maximum(IN_STEP, np.ceil((b - a) / self.end * LOOKS)).astype(int)
        first = np.r_[0, np.cumsum(n)]
        step = np.repeat(np.arange(len(n)), n)
        u = (np.arange(first[-1]) - first[step]) / (n[step] - 1)
        ts = a[step] + (b - a)[step] * u
        x = way.at(ts)
        if self.free:
            sooner = self.first(way, ts, x)
            if sooner is not None and (hit is None or sooner[0] < hit[0]):
                hit = sooner
        event: _Event | None = None
        gap: Arr | None = None
        if wild:
            v = self.look(ts, x)
        for i in wild:
            q = np.broadcast_to(np.asarray(self.s.wild[i](v), float), ts.shape)
            large = np.abs(q).max()
            if not np.isfinite(large) or large == 0:
                continue
            large = self.loud[i] = max(self.loud[i], float(large))
            span = np.maximum.reduceat(q, first[:-1]) - np.minimum.reduceat(q, first[:-1])
            found: tuple[float, float, float, float] | None = None
            m = 1  # bends of every width, from two looks to a sixteenth of the step
            while IN_STEP * m <= n.max():
                mid = step[m:-m]
                off = np.flatnonzero(
                    (step[: -2 * m] == step[2 * m :])
                    & (n[mid] >= IN_STEP * m)
                    & (np.abs(q[m:-m] - (q[: -2 * m] + q[2 * m :]) / 2)
                       > np.maximum(0.01 * span[mid], 1e-9 * large))
                    & (span[mid] > 1e-9 * large)
                )  # fmt: skip
                if len(off):
                    if gap is None:
                        gap = self.gaps(way, v, ts, x, step, first, n)
                    off = off[gap[step[off + m]] > 1]
                if len(off):
                    at = off + m
                    k = step[at[0]]
                    group = at[step[at] == k]
                    wide = np.flatnonzero(np.diff(group) > 8 * m)
                    last = group[wide[0]] if len(wide) else group[-1]
                    width = last - group[0] + 6 * m  # and its tails on both sides
                    found = (
                        float(ts[max(first[k], group[0] - 2 * width)]),
                        float(ts[min(first[k + 1] - 1, last + 2 * width)]),
                        float((ts[first[k] + 1] - ts[first[k]]) * width / 16),
                        float(ts[first[k]]),
                    )
                    break
                m *= 4
            if found is None:
                continue
            lo, hi, pace, begin = found
            if hi - lo < 1e-12 * self.end or (hit is not None and lo >= hit[0]):
                continue
            if event is None or lo < event.opens:
                event = _Event(begin, lo, hi, pace, i)
        return hit if event is None else event


@dataclass
class _Event:
    """A short event that a step passed over."""

    start: float  # of the step
    opens: float
    until: float
    step: float
    which: int


def _crossed(x: Arr, mode: float, whole: bool) -> tuple[int, float, float] | None:
    """First point beyond the place where the jump is held: its index, the level crossed and the
    new place. The start itself does not count: right after a jump it lies on the border."""
    x = np.where(x == x[0], mode + 0.5 if whole else 0.0, x)
    if whole:
        up, down = np.flatnonzero(x > mode + 1), np.flatnonzero(x < mode)
        first = min((a[0] for a in (up, down) if len(a)), default=None)
        if first is None:
            return None
        rises = bool(x[first] > mode + 1)
        return int(first), mode + rises, mode + 1 if rises else mode - 1
    away = np.flatnonzero(x != 0 if mode == 0.5 else x < 0 if mode else x > 0)
    return (int(away[0]), 0.0, float(x[away[0]] > 0)) if len(away) else None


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
    # a state is as smooth as the steps; what is calculated from it need not be
    more = [_spread(0, b[-1], LOOKS)] if set(shown) - set(s.states) else []
    t = np.unique(np.clip(np.concatenate([t, sides, *more]), 0, b[-1]))
    v = table(s, p, t)
    most: dict[str, float] = {}
    least: dict[str, float] = {}
    when: list[float] = []
    for k in shown:
        for sign, out in ((1.0, most), (-1.0, least)):
            x = sign * np.asarray(v[k])
            i = int(np.argmax(x))
            top, at = float(x[i]), float(t[i])
            for m in _tops(x, t, i):
                lo, hi = float(t[max(0, m - 1)]), float(t[min(len(t) - 1, m + 1)])
                for _ in range(3):
                    if hi - lo <= 8 * math.ulp(hi):
                        break
                    fine = np.linspace(lo, hi, 41)
                    y = sign * np.asarray(table(s, p, fine)[k])
                    n = int(np.argmax(y))
                    if y[n] > top:
                        top, at = float(y[n]), float(fine[n])
                    lo, hi = float(fine[max(0, n - 1)]), float(fine[min(40, n + 1)])
            out[k] = sign * top
            when.append(at)
    return most, least, when


def _tops(x: Arr, t: Arr, best: int) -> list[int]:
    """The largest value and the few other peaks that may be higher between two looks."""
    a, b, c = x[:-2], x[1:-1], x[2:]
    peak = np.flatnonzero((b >= a) & (b > c)) if len(x) > 2 else np.array([], int)
    if len(peak) < 2:
        return [best]
    # top of the parabola through the three looks, which are not evenly spaced
    h, k = t[peak + 1] - t[peak], t[peak + 2] - t[peak + 1]
    up, down = (b[peak] - a[peak]) / h, (c[peak] - b[peak]) / k
    slope, bend = (up * k + down * h) / (h + k), np.maximum(2 * (up - down) / (h + k), 1e-300)
    guess = b[peak] + slope**2 / (2 * bend)
    near = peak[np.argsort(-guess)[:8]] + 1
    return [best, *(int(m) for m in near if m != best)]
