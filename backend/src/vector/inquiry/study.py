"""Experiments on a model that turns numbers into numbers.

A study is a generator: it yields a batch of settings, gets their results back and returns the
analysis at the end. Who runs the model (a tool, a formula, a test) is not its concern. A result
is a list with one number per output, or None when the model refused the setting."""

from __future__ import annotations

import math
from collections.abc import Generator
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
from numpy.typing import NDArray
from scipy.interpolate import RBFInterpolator
from scipy.optimize import minimize
from scipy.special import ndtri
from scipy.stats import qmc

type Arr = NDArray[np.float64]
type Batch = list[list[float]]
type Results = list[list[float] | None]
type Study = Generator[Batch, Results, dict[str, Any]]
Kind = Literal["sweep", "map", "sensitivity", "scatter", "best", "limits", "reduced"]


@dataclass(frozen=True)
class Factor:
    name: str
    low: float
    high: float
    log: bool = False
    base: float | None = None  # today's value: where the other factors stay in a limit search
    normal: bool = False  # scatter: low to high holds 95 % of a normal spread; else even

    def at(self, u: float) -> float:
        """Value at the share ``u`` of the range."""
        if self.log:
            return float(self.low * (self.high / self.low) ** u)
        return self.low + (self.high - self.low) * u

    def share(self, x: float) -> float:
        if self.log:
            return math.log(x / self.low) / math.log(self.high / self.low)
        return (x - self.low) / (self.high - self.low)

    @property
    def middle(self) -> float:
        return self.at(0.5) if self.base is None else self.base


@dataclass(frozen=True)
class Output:
    """A number of the result, with the limits it must keep (used by best, scatter, limits)."""

    name: str
    least: float | None = None
    most: float | None = None

    def excess(self, y: Arr) -> Arr:
        """How far outside the limits, 0 inside."""
        over = np.zeros_like(y)
        if self.least is not None:
            over = np.maximum(over, self.least - y)
        if self.most is not None:
            over = np.maximum(over, y - self.most)
        return over

    @property
    def limited(self) -> bool:
        return self.least is not None or self.most is not None


def _table(fs: list[Factor], shares: Arr) -> Batch:
    return [[f.at(float(u)) for f, u in zip(fs, row, strict=True)] for row in shares]


def _split(got: Results) -> tuple[Arr, NDArray[np.bool_]]:
    """Numbers and a mask of the settings that worked."""
    width = next((len(r) for r in got if r is not None), 1)
    ok = np.array([r is not None and all(math.isfinite(v) for v in r) for r in got], bool)
    y = np.array([r if good and r is not None else [np.nan] * width
                  for r, good in zip(got, ok, strict=True)], float)  # fmt: skip
    return y, ok


def _need(ok: NDArray[np.bool_], least: int) -> None:
    if int(ok.sum()) < least:
        raise ValueError(
            f"the model answered only {int(ok.sum())} of {len(ok)} settings, {least} are needed: "
            "check the ranges"
        )


def _latin(k: int, n: int, seed: int) -> Arr:
    return np.asarray(qmc.LatinHypercube(k, rng=np.random.default_rng(seed)).random(n), float)


# ---- one and two factors


def sweep(f: Factor, outs: list[Output], n: int) -> Study:
    """Half of the settings evenly spread, the others where the curves bend most."""
    first = max(5, n // 2)
    u = np.linspace(0, 1, first)
    y, ok = _split((yield _table([f], u[:, None])))
    _need(ok, 3)
    while len(u) < n:
        order = np.argsort(u)
        u, y, ok = u[order], y[order], ok[order]
        a, b = u[ok], y[ok]
        span = np.ptp(b, axis=0)
        span[span == 0] = 1
        z = b / span
        # bend of each inner point: distance from the straight line between its neighbours
        w = (a[1:-1] - a[:-2]) / (a[2:] - a[:-2])
        bend = np.abs(z[1:-1] - (z[:-2] + w[:, None] * (z[2:] - z[:-2]))).max(axis=1)
        gap = np.diff(a)
        score = gap * 0.02
        score[:-1] += bend
        score[1:] += bend
        score[gap < 1 / (20 * n)] = 0
        # the edge between answered and refused settings is worth a closer look, too
        room = min(n - len(u), 4)
        best = np.argsort(score)[::-1][:room]
        new = (a[best] + a[best + 1]) / 2
        if not len(new) or score[best[0]] <= 0:
            break
        y1, ok1 = _split((yield _table([f], new[:, None])))
        if y1.shape[1] != y.shape[1]:
            y1 = np.full((len(new), y.shape[1]), np.nan)
        u, y, ok = np.r_[u, new], np.r_[y, y1], np.r_[ok, ok1]
    order = np.argsort(u)
    u, y, ok = u[order], y[order], ok[order]
    x = np.array([f.at(float(s)) for s in u])
    out: dict[str, Any] = {"x": x.tolist(), "y": {}, "refused": x[~ok].tolist(), "facts": []}
    for i, o in enumerate(outs):
        q, p = y[ok, i], x[ok]
        out["y"][o.name] = [float(v) if g else None for v, g in zip(y[:, i], ok, strict=True)]
        top, low = int(np.argmax(q)), int(np.argmin(q))
        step = np.diff(q)
        wide = np.ptp(q) or 1
        up, down = bool((step >= -1e-6 * wide).all()), bool((step <= 1e-6 * wide).all())
        fact = {
            "output": o.name, "most": float(q[top]), "most_at": float(p[top]),
            "least": float(q[low]), "least_at": float(p[low]),
            "course": "even" if up and down else "rises" if up else "falls" if down else "turns",
            "power": _power(p, q),
        }  # fmt: skip
        out["facts"].append(fact)
    return out


def _power(x: Arr, y: Arr) -> float | None:
    """Exponent n of y = a·xⁿ, only when that describes the curve within 2 %."""
    if (x <= 0).any() or not ((y > 0).all() or (y < 0).all()) or np.ptp(np.log(x)) < 0.4:
        return None
    n, a = np.polyfit(np.log(x), np.log(np.abs(y)), 1)
    off = np.abs(np.exp(a + n * np.log(x)) / np.abs(y) - 1).max()
    return float(n) if off < 0.02 else None


def grid(fs: list[Factor], outs: list[Output], n: int) -> Study:
    side = max(4, int(math.sqrt(n)))
    s = np.linspace(0, 1, side)
    a, b = np.meshgrid(s, s)
    y, ok = _split((yield _table(fs, np.c_[a.ravel(), b.ravel()])))
    _need(ok, 3)
    z = {o.name: [[float(v) if g else None for v, g in zip(r, q, strict=True)]
                  for r, q in zip(y[:, i].reshape(side, side), ok.reshape(side, side), strict=True)]
         for i, o in enumerate(outs)}  # fmt: skip
    i = int(np.nanargmax(y[:, 0]))
    j = int(np.nanargmin(y[:, 0]))
    where = _table(fs, np.c_[a.ravel(), b.ravel()])
    return {
        "x": [fs[0].at(float(u)) for u in s], "y": [fs[1].at(float(u)) for u in s], "z": z,
        "most": {"value": float(y[i, 0]), "at": where[i]},
        "least": {"value": float(y[j, 0]), "at": where[j]}, "refused": int((~ok).sum()),
    }  # fmt: skip


# ---- which factor matters


def sensitivity(fs: list[Factor], outs: list[Output], n: int, seed: int = 1) -> Study:
    """Shares of the variance (Saltelli's plan, Jansen's estimators) when the budget allows at
    least 64 base points, otherwise Morris' screening."""
    k = len(fs)
    m = 2 ** int(math.log2(max(1, n // (k + 2))))
    if m >= 64 and k > 1:
        return (yield from _sobol(fs, outs, m, seed))
    return (yield from _morris(fs, outs, max(4, n // (k + 1)), seed))


def _sobol(fs: list[Factor], outs: list[Output], m: int, seed: int) -> Study:
    k = len(fs)
    ab = np.asarray(qmc.Sobol(2 * k, rng=np.random.default_rng(seed)).random(m), float)
    a, b = ab[:, :k], ab[:, k:]
    mixed = [np.where(np.arange(k) == i, b, a) for i in range(k)]
    y, ok = _split((yield _table(fs, np.concatenate([a, b, *mixed]))))
    y = y.reshape(k + 2, m, -1)
    good = ok.reshape(k + 2, m).all(axis=0)
    _need(good, max(16, m // 2))
    y = y[:, good]
    rng, count = np.random.default_rng(seed), int(good.sum())
    tables = []
    for o, out in enumerate(outs):
        fa, fb, fm = y[0, :, o], y[1, :, o], y[2:, :, o]

        def shares(i: Any, fa: Arr = fa, fb: Arr = fb, fm: Arr = fm) -> tuple[Arr, Arr]:
            var = np.var(np.r_[fa[i], fb[i]]) or 1.0
            alone = 1 - ((fb[i] - fm[:, i]) ** 2).mean(axis=1) / 2 / var
            whole = ((fa[i] - fm[:, i]) ** 2).mean(axis=1) / 2 / var
            return alone, whole

        s1, st = shares(slice(None))
        again = [shares(rng.integers(0, count, count)) for _ in range(200)]
        e1, et = (1.96 * np.std([r[j] for r in again], axis=0) for j in (0, 1))
        rows = [{"factor": f.name, "alone": float(s1[i]), "alone_err": float(e1[i]),
                 "whole": float(st[i]), "whole_err": float(et[i])}
                for i, f in enumerate(fs)]  # fmt: skip
        rows.sort(key=lambda r: -float(str(r["whole"])))
        tables.append({"output": out.name, "rows": rows, "sd": float(np.std(np.r_[fa, fb])),
                       "still": bool(np.ptp(np.r_[fa, fb]) == 0)})  # fmt: skip
    return {"method": "sobol", "base": count, "tables": tables, "refused": int((~ok).sum())}


def _morris(fs: list[Factor], outs: list[Output], paths: int, seed: int) -> Study:
    k, step = len(fs), 2 / 3
    rng = np.random.default_rng(seed)
    rows: list[Arr] = []
    order = [rng.permutation(k) for _ in range(paths)]
    for turn in order:
        x = rng.integers(0, 2, k) / 3
        x = np.where(rng.random(k) < 0.5, x, 1 - x)
        rows.append(x.copy())
        for i in turn:
            x[i] += step if x[i] < 0.5 else -step
            rows.append(x.copy())
    shares = np.array(rows)
    y, ok = _split((yield _table(fs, shares)))
    _need(ok, k + 2)
    tables = []
    for o, out in enumerate(outs):
        found: list[list[float]] = [[] for _ in fs]
        for p, turn in enumerate(order):
            for s, i in enumerate(turn):
                a = p * (k + 1) + s
                if ok[a] and ok[a + 1]:
                    found[i].append(
                        float((y[a + 1, o] - y[a, o]) / (shares[a + 1, i] - shares[a, i]))
                    )
        rows1 = [{"factor": f.name, "effect": float(np.mean(np.abs(e))) if e else None,
                  "signed": float(np.mean(e)) if e else None,
                  "spread": float(np.std(e, ddof=1)) if len(e) > 1 else None}
                 for f, e in zip(fs, found, strict=True)]  # fmt: skip
        rows1.sort(key=lambda r: -float(r["effect"] or 0))
        tables.append({"output": out.name, "rows": rows1,
                       "still": bool(np.ptp(y[ok, o]) == 0)})  # fmt: skip
    return {"method": "morris", "base": paths, "tables": tables, "refused": int((~ok).sum())}


# ---- scatter and limits


def scatter(fs: list[Factor], outs: list[Output], n: int, seed: int = 1) -> Study:
    """What the scatter of the inputs does to the results, and how often a limit is broken."""
    u = _latin(len(fs), n, seed)
    for i, f in enumerate(fs):
        if f.normal:  # low to high are ±1.96 standard deviations
            u[:, i] = 0.5 + ndtri(u[:, i]) / 1.959964 / 2
    y, ok = _split((yield _table(fs, u)))
    _need(ok, max(10, n // 2))
    good = y[ok]
    rows = []
    for i, o in enumerate(outs):
        q = good[:, i]
        lo, mid, hi = (float(v) for v in np.percentile(q, [2.5, 50, 97.5]))
        row: dict[str, Any] = {
            "output": o.name, "mean": float(q.mean()), "sd": float(q.std(ddof=1)), "low": lo,
            "middle": mid, "high": hi, "least": float(q.min()), "most": float(q.max()),
        }  # fmt: skip
        counts, edges = np.histogram(q, bins=min(40, max(8, int(math.sqrt(len(q))))))
        row["bars"] = {"edges": edges.tolist(), "count": counts.tolist()}
        ranks = np.argsort(np.argsort(q))
        row["link"] = {}
        if np.ptp(q) > 0:
            row["link"] = {
                f.name: float(np.corrcoef(np.argsort(np.argsort(u[ok, j])), ranks)[0, 1])
                for j, f in enumerate(fs)
            }
        if o.limited:
            bad, m = int((o.excess(q) > 0).sum()), len(q)
            row["breaks"] = bad / m
            row["breaks_low"], row["breaks_high"] = wilson(bad, m)
        rows.append(row)
    return {"rows": rows, "n": int(ok.sum()), "refused": int((~ok).sum())}


def wilson(bad: int, n: int, z: float = 1.959964) -> tuple[float, float]:
    """95 % range of a share."""
    p, d = bad / n, 1 + z * z / n
    mid, half = p + z * z / 2 / n, z * math.sqrt(p * (1 - p) / n + z * z / 4 / n / n)
    return max(0.0, (mid - half) / d), min(1.0, (mid + half) / d)


def limits(fs: list[Factor], outs: list[Output], n: int) -> Study:
    """From today's setting: how far may each factor move before a limit is broken?"""
    held = [i for i, o in enumerate(outs) if o.limited]
    if not held:
        raise ValueError("give an output a limit: least or most")
    base = [f.middle for f in fs]
    y0, ok0 = _split((yield [base]))
    if not ok0[0]:
        raise ValueError("the model refuses today's setting")

    def broken(y: Arr, ok: bool) -> str | None:
        if not ok:
            return "refused"
        for i in held:
            if outs[i].excess(y[i : i + 1])[0] > 0:
                return outs[i].name
        return None

    first = broken(y0[0], True)
    per = max(3, min(9, n // (4 * len(fs))))
    turns = max(4, min(18, (n - 1) // (2 * len(fs)) - per))
    rows: list[dict[str, Any]] = []
    for i, f in enumerate(fs):
        row: dict[str, Any] = {"factor": f.name, "base": base[i]}
        for side, end in (("down", f.low), ("up", f.high)):
            row[side] = None
            if first or math.isclose(end, base[i]):
                continue
            s0, s1 = f.share(base[i]), f.share(end)
            shares = np.linspace(s0, s1, per + 1)[1:]

            def put(u: float, i: int = i, f: Factor = f) -> list[float]:
                return [*base[:i], f.at(u), *base[i + 1 :]]

            y, ok = _split((yield [put(float(u)) for u in shares]))
            state = [broken(r, bool(g)) for r, g in zip(y, ok, strict=True)]
            hit = next((j for j, s in enumerate(state) if s), None)
            if hit is None:
                continue
            good, bad, why = float(shares[hit - 1]) if hit else s0, float(shares[hit]), state[hit]
            for _ in range(turns):
                mid = (good + bad) / 2
                y, ok = _split((yield [put(mid)]))
                now = broken(y[0], bool(ok[0]))
                if now:
                    bad, why = mid, now
                else:
                    good = mid
                if abs(bad - good) < 1e-4:
                    break
            far = (f.at(good) - base[i]) / abs(base[i]) if base[i] else None
            row[side] = {"value": f.at(good), "breaks": why, "change": far}
        rows.append(row)
    return {
        "base": {"factors": dict(zip([f.name for f in fs], base, strict=True)),
                 "outputs": {o.name: float(v) for o, v in zip(outs, y0[0], strict=True)}},
        "broken_now": first, "rows": rows,
    }  # fmt: skip


# ---- best values


def best(fs: list[Factor], outs: list[Output], n: int, goal: str = "least",
         target: float = 0.0, seed: int = 1) -> Study:  # fmt: skip
    """Best setting for the first output that keeps every limit. A spread-out start, then settings
    proposed by a smooth model of what is known so far (stochastic radial basis functions, Regis
    and Shoemaker 2007). Every setting reported was really run."""
    k = len(fs)
    rng = np.random.default_rng(seed)
    first = min(max(8, 3 * k + 2), max(6, n // 2))
    u = _latin(k, first, seed)
    y, ok = _split((yield _table(fs, u)))

    def score(q: Arr) -> Arr:
        v = q[:, 0]
        return np.abs(v - target) if goal == "target" else -v if goal == "most" else v

    def over(q: Arr) -> Arr:
        total = np.zeros(len(q))
        for i, o in enumerate(outs):
            if o.limited:
                scale = max(abs(o.least or 0), abs(o.most or 0)) or 1.0
                total += o.excess(q[:, i]) / scale
        return total

    def rank(q: Arr) -> Arr:
        """Settings that keep the limits come first."""
        s, x = score(q), over(q)
        keep = x <= 0
        worst = s[keep].max() if keep.any() else 0.0
        spread = (np.ptp(s) if len(s) else 0.0) or 1.0
        return np.where(keep, s, worst + spread * (1 + x))

    def exact(a: Arr, q: Arr, top: Arr, radius: float) -> Arr | None:
        """Best point of the smooth model near the best run, with the limits kept."""
        near = np.argsort(np.linalg.norm(a - top, axis=1))[: max(12, 6 * k)]
        scale = q[near].std(axis=0)
        scale[scale == 0] = 1
        fine = RBFInterpolator(a[near], q[near] / scale, kernel="cubic", degree=1)

        def aim(x: Arr) -> float:
            v = float(fine(x[None])[0, 0])
            if goal == "target":
                return float((v - target / scale[0]) ** 2)
            return -v if goal == "most" else v

        def room(x: Arr, i: int, bound: float, sign: float) -> float:
            v = float(fine(x[None])[0, i])
            return sign * (v - bound / float(scale[i])) - 1e-4 * abs(bound / float(scale[i]))

        ends = [(i, b, s) for i, o in enumerate(outs)
                for b, s in ((o.least, 1.0), (o.most, -1.0)) if b is not None]  # fmt: skip
        keep = [{"type": "ineq", "fun": room, "args": e} for e in ends]
        box = [(max(0.0, t - radius), min(1.0, t + radius)) for t in top]
        got = minimize(aim, top, method="SLSQP", bounds=box, constraints=keep,
                       options={"maxiter": 40, "ftol": 1e-10})  # fmt: skip
        return np.clip(got.x, 0, 1) if np.isfinite(got.x).all() else None

    cycle, turn, radius, stuck = (0.3, 0.6, 0.85, 0.97), 0, 0.2, 0
    history: list[float | None] = []

    def note() -> None:
        r = rank(y[ok]) if ok.any() else np.array([])
        good = ok.any() and over(y[ok])[int(np.argmin(r))] <= 0
        history.append(float(y[ok][int(np.argmin(r)), 0]) if good else None)

    note()
    while len(u) < n and int(ok.sum()) >= k + 2:
        a, q = u[ok], y[ok]
        top = a[int(np.argmin(rank(q)))]
        far = rng.random((400 * min(k, 4), k))
        near = np.clip(top + rng.normal(0, radius, (400 * min(k, 4), k))
                       * (rng.random((400 * min(k, 4), k)) < max(0.4, 2 / k)), 0, 1)  # fmt: skip
        pool = np.r_[far, near, np.clip(top + rng.normal(0, radius / 20, (200, k)), 0, 1)]
        scale = q.std(axis=0)
        scale[scale == 0] = 1
        near_by = 120 if len(a) > 300 else None
        rough = RBFInterpolator(a, q / scale, kernel="cubic", degree=1, neighbors=near_by)
        guess = np.asarray(rough(pool)) * scale
        fake = rank(np.r_[q, guess])[len(q) :]
        new: list[Arr] = []
        step = exact(a, q, top, radius)
        if step is not None and np.min(np.linalg.norm(u - step, axis=1)) > 1e-6:
            new.append(step)
        for _ in range(min(4, n - len(u)) - len(new)):
            seen = np.r_[u, np.array(new).reshape(-1, k)]
            gap = np.min(np.linalg.norm(pool[:, None] - seen[None], axis=2), axis=1)
            f1 = (fake - fake.min()) / (np.ptp(fake) or 1)
            g1 = 1 - gap / (gap.max() or 1)
            w = cycle[turn % 4]
            total = w * f1 + (1 - w) * g1 + 10.0 * (gap < 1e-5)
            new.append(pool[int(np.argmin(total))])
            turn += 1
        y1, ok1 = _split((yield _table(fs, np.array(new))))
        if y1.shape[1] != y.shape[1]:
            y1 = np.full((len(new), y.shape[1]), np.nan)
        u, y, ok = np.r_[u, np.array(new)], np.r_[y, y1], np.r_[ok, ok1]
        r = rank(y[ok])
        if r.min() < r[: len(q)].min() - 1e-9 * abs(r.min()):
            radius, stuck = min(0.3, 2 * radius), 0
        else:
            stuck += 1
        if stuck >= 2:
            radius, stuck = radius / 2 if radius > 2e-3 else 0.2, 0
        note()
    if not ok.any():
        raise ValueError("the model refused every setting: check the ranges")
    r = rank(y[ok])
    i = int(np.argmin(r))
    kept = bool(over(y[ok])[i] <= 0)
    x = _table(fs, u[ok][i : i + 1])[0]
    order = np.argsort(r)[:8]
    return {
        "found": kept, "setting": dict(zip([f.name for f in fs], x, strict=True)),
        "outputs": {o.name: float(v) for o, v in zip(outs, y[ok][i], strict=True)},
        "edge": [f.name for f, s in zip(fs, u[ok][i], strict=True) if s < 0.005 or s > 0.995],
        "history": history, "runs": len(u), "refused": int((~ok).sum()),
        "next": [{"setting": _table(fs, u[ok][j : j + 1])[0], "outputs": y[ok][j].tolist()}
                 for j in order],
        "tried": {"settings": _table(fs, u[ok]), "outputs": y[ok].tolist(),
                  "kept": (over(y[ok]) <= 0).tolist()},
    }  # fmt: skip


# ---- a small model instead of the large one


def _terms(z: Arr, square: bool) -> tuple[Arr, list[tuple[int, ...]]]:
    """1, x, and with ``square`` also x² and x·y; ``z`` runs from −1 to 1."""
    k = z.shape[1]
    keys: list[tuple[int, ...]] = [(), *((i,) for i in range(k))]
    if square:
        keys += [(i, j) for i in range(k) for j in range(i, k)]
    return np.stack(
        [np.prod(z[:, list(c)], axis=1) if c else np.ones(len(z)) for c in keys], 1
    ), keys


def _tried(kind: str, miss: Arr, coef: list[float], keys: list[tuple[int, ...]]) -> dict[str, Any]:
    return {"kind": kind, "coef": coef, "keys": [list(c) for c in keys],
            "rms": float(np.sqrt((miss**2).mean())),
            "worst": float(np.abs(miss).max())}  # fmt: skip


def reduced(fs: list[Factor], outs: list[Output], n: int, seed: int = 1) -> Study:
    """Reduced models fitted to runs of the full one; their error is measured on runs that were
    left out of the fit."""
    u = _latin(len(fs), n, seed)
    y, ok = _split((yield _table(fs, u)))
    z, q = 2 * u[ok] - 1, y[ok]
    k = len(fs)
    _need(ok, 2 * (k + 1) + 2)
    folds = np.arange(len(z)) % 8
    models = []
    for o, out in enumerate(outs):
        v = q[:, o]
        size = float(np.ptp(v)) or 1.0
        tries: list[dict[str, Any]] = []
        for name, square in (("line", False), ("square", True)):
            for power in (False, True):
                if power and (v <= 0).any():
                    continue
                t, keys = _terms(z, square)
                if len(z) < 1.5 * t.shape[1] + 2:
                    continue
                w = np.log(v) if power else v
                back = np.exp if power else np.asarray

                def fit(rows: Any, t: Arr = t, w: Arr = w) -> Arr:
                    return np.asarray(np.linalg.lstsq(t[rows], w[rows], rcond=None)[0])

                miss = np.concatenate([back(t[folds == j] @ fit(folds != j)) - v[folds == j]
                                       for j in range(8)])  # fmt: skip
                kind = name + ("_log" if power else "")
                tries.append(_tried(kind, miss, fit(slice(None)).tolist(), keys))
                tries[-1]["miss"] = miss
        if (v > 0).all() and all(f.low > 0 for f in fs) and len(z) >= k + 6:
            # the form of most laws of physics: c·x^a·y^b
            t = np.c_[np.ones(len(z)), np.log(np.array(_table(fs, u[ok]), float))]
            w = np.log(v)
            part = [np.linalg.lstsq(t[folds != j], w[folds != j], rcond=None)[0] for j in range(8)]
            miss = np.concatenate([np.exp(t[folds == j] @ part[j]) - v[folds == j]
                                   for j in range(8)])  # fmt: skip
            full = np.linalg.lstsq(t, w, rcond=None)[0]
            tries.append(_tried("power", miss, full.tolist(), [(), *((i,) for i in range(k))]))
            tries[-1]["miss"] = miss
        if len(z) >= 3 * (k + 1):
            miss = np.concatenate([
                np.asarray(RBFInterpolator(z[folds != j], v[folds != j], kernel="cubic", degree=1)(
                    z[folds == j])) - v[folds == j] for j in range(8)])  # fmt: skip
            tries.append(_tried("smooth", miss, [], []))
            tries[-1]["miss"] = miss
        if not tries:
            raise ValueError("too few runs for these factors")
        for m in tries:
            m["share"] = m["rms"] / size
        tries.sort(key=lambda m: m["rms"])
        # the shortest formula that is about as good as the best, or good to a thousandth
        fair = max(1.5 * tries[0]["rms"], 1e-3 * size)
        short = sorted((m for m in tries if m["coef"] and m["rms"] <= fair),
                       key=lambda m: (len(m["coef"]), m["kind"] != "power"))  # fmt: skip
        chosen = short[0] if short else tries[0]
        # what the formula said for each run while that run was left out of the fit
        order = np.concatenate([np.flatnonzero(folds == j) for j in range(8)])
        pred = np.empty(len(v))
        pred[order] = v[order] + chosen["miss"]
        for m in tries:
            del m["miss"]
        models.append({"output": out.name, "chosen": chosen, "others": [
            {"kind": m["kind"], "share": m["share"]} for m in tries], "real": v.tolist(),
            "fitted": pred.tolist(), "range": [float(v.min()), float(v.max())]})  # fmt: skip
    return {"models": models, "n": int(ok.sum()), "refused": int((~ok).sum()),
            "ranges": {f.name: [f.low, f.high] for f in fs}}  # fmt: skip


def small(model: dict[str, Any], fs: list[Factor], x: list[float]) -> float:
    """Value of a reduced model with coefficients at a setting."""
    c = model["chosen"]
    if c["kind"] == "power":
        return math.exp(
            c["coef"][0] + sum(a * math.log(v) for a, v in zip(c["coef"][1:], x, strict=True))
        )
    z = np.array([[2 * f.share(v) - 1 for f, v in zip(fs, x, strict=True)]])
    t, _ = _terms(z, c["kind"].startswith("square"))
    v = float((t @ np.array(c["coef"]))[0])
    return math.exp(v) if c["kind"].endswith("_log") else v


def make(kind: Kind, fs: list[Factor], outs: list[Output], n: int, goal: str = "least",
         target: float = 0.0, seed: int = 1) -> Study:  # fmt: skip
    if kind == "sweep":
        if len(fs) != 1:
            raise ValueError("a sweep changes one factor; use map for two, sensitivity for more")
        return sweep(fs[0], outs, n)
    if kind == "map":
        if len(fs) != 2:
            raise ValueError("a map changes two factors")
        return grid(fs, outs, n)
    if kind == "best":
        return best(fs, outs, n, goal, target, seed)
    if kind == "limits":
        return limits(fs, outs, n)
    make_one = {"sensitivity": sensitivity, "scatter": scatter, "reduced": reduced}[kind]
    return make_one(fs, outs, n, seed)
