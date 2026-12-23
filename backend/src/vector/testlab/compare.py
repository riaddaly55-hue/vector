"""Groups of results compared, and the effects of the factors of a plan."""

from __future__ import annotations

import itertools
import math
from typing import Any

import numpy as np
from numpy.typing import NDArray
from scipy import stats

type Arr = NDArray[np.float64]


def describe(v: Arr) -> dict[str, Any]:
    n, mean = len(v), float(v.mean())
    sd = float(v.std(ddof=1)) if n > 1 else None
    half = float(stats.t.ppf(0.975, n - 1)) * sd / math.sqrt(n) if sd is not None else None
    return {"n": n, "mean": mean, "sd": sd,
            "cv": sd / abs(mean) if sd is not None and mean else None,
            "low": mean - half if half is not None else None,
            "high": mean + half if half is not None else None,
            "least": float(v.min()), "most": float(v.max())}  # fmt: skip


def welch(gs: list[Arr]) -> tuple[float, float]:
    """Welch's analysis of variance (unequal spread): F and p."""
    k = len(gs)
    n = np.array([len(g) for g in gs], dtype=float)
    m, v = np.array([g.mean() for g in gs]), np.array([g.var(ddof=1) for g in gs])
    if np.any(v <= 0):
        raise ValueError("a group has no spread at all: give the results as measured")
    w = n / v
    mean = float(np.sum(w * m) / w.sum())
    a = float(np.sum(w * (m - mean) ** 2) / (k - 1))
    lam = float(np.sum((1 - w / w.sum()) ** 2 / (n - 1)))
    f = a / (1 + 2 * (k - 2) / (k * k - 1) * lam)
    return f, float(stats.f.sf(f, k - 1, (k * k - 1) / 3 / lam))


def pairs(gs: list[Arr]) -> list[dict[str, Any]]:
    """Welch's t test of each pair, p after Holm, difference with 95 % range, Hedges' g."""
    out = []
    for i, j in itertools.combinations(range(len(gs)), 2):
        a, b = gs[i], gs[j]
        va, vb = float(a.var(ddof=1)) / len(a), float(b.var(ddof=1)) / len(b)
        se, d = math.sqrt(va + vb), float(b.mean() - a.mean())
        df = (va + vb) ** 2 / (va**2 / (len(a) - 1) + vb**2 / (len(b) - 1))
        q = float(stats.t.ppf(0.975, df)) * se
        n = len(a) + len(b) - 2
        pool = math.sqrt(((len(a) - 1) * a.var(ddof=1) + (len(b) - 1) * b.var(ddof=1)) / n)
        out.append({"a": i, "b": j, "diff": d, "low": d - q, "high": d + q,
                    "p": 2 * float(stats.t.sf(abs(d) / se, df)),
                    "g": d / pool * (1 - 3 / (4 * n - 1))})  # fmt: skip
    run = 0.0
    for rank, r in enumerate(sorted(out, key=lambda x: float(x["p"]))):
        run = max(run, min(1.0, r["p"] * (len(out) - rank)))
        r["holm"] = run
    return out


def precision(gs: list[Arr]) -> dict[str, float]:
    """ISO 5725-2: repeatability (one laboratory) and reproducibility (different ones)."""
    p = len(gs)
    n = np.array([len(g) for g in gs], dtype=float)
    total = float(n.sum())
    sr2 = float(sum((len(g) - 1) * g.var(ddof=1) for g in gs) / (total - p))
    grand = float(sum(g.sum() for g in gs) / total)
    sd2 = float(sum(len(g) * (g.mean() - grand) ** 2 for g in gs) / (p - 1))
    nn = (total - float((n**2).sum()) / total) / (p - 1)
    sl2 = max(0.0, (sd2 - sr2) / nn)
    return {"sr": math.sqrt(sr2), "sl": math.sqrt(sl2), "s_r": math.sqrt(sl2 + sr2),
            "r": 2.8 * math.sqrt(sr2), "big_r": 2.8 * math.sqrt(sl2 + sr2)}  # fmt: skip


def weibull(v: Arr) -> dict[str, float]:
    """Strength of brittle parts: shape m and scale by maximum likelihood."""
    if np.any(v <= 0):
        raise ValueError("strengths must be positive")
    x = v / v.mean()
    m = 1.2 / max(float(np.std(np.log(x), ddof=1)), 1e-6)
    for _ in range(80):
        w = x**m
        lx = np.log(x)
        f = float((w @ lx) / w.sum() - 1 / m - lx.mean())
        d = float((w @ lx**2) / w.sum() - ((w @ lx) / w.sum()) ** 2 + 1 / m**2)
        step = float(np.clip(f / d, -0.5 * m, 0.5 * m))
        m -= step
        if abs(step) < 1e-10 * m:
            break
    scale = float(np.mean(x**m) ** (1 / m) * v.mean())
    return {"m": m, "scale": scale, "one_percent": scale * (-math.log(0.99)) ** (1 / m)}


def effects(names: list[str], x: Arr, y: Arr, blocks: list[str] | None = None) -> dict[str, Any]:
    """Main effects, pairs and, for factors with three or more settings, squares by least squares.
    ``x``: factors as measured; the effect is the change of the result from the lowest to the
    highest setting, for a square the height of both ends above the middle. ``blocks``: days or
    batches; their means are fitted as well, so that they do not count as scatter."""
    n, k = x.shape
    lo, hi = x.min(axis=0), x.max(axis=0)
    if np.any(hi <= lo):
        bad = names[int(np.nonzero(hi <= lo)[0][0])]
        raise ValueError(f"the factor {bad} never changes")
    z = 2 * (x - lo) / (hi - lo) - 1
    cols, labels = [np.ones(n), *z.T], ["", *names]

    def full(more: list[Arr], spare: int = 1) -> bool:
        a = np.column_stack(more)
        return a.shape[1] <= n - spare and bool(
            np.linalg.matrix_rank(a, tol=1e-7 * n) == a.shape[1]
        )

    if not full(cols, 0):
        raise ValueError("two factors always change together: their effects cannot be separated")
    if n < k + 2:
        raise ValueError("more runs than factors are needed")
    days: list[Arr] = []
    kinds = sorted(set(blocks or []))
    if blocks and len(kinds) > 1:
        shares = [np.array([b == q for b in blocks], dtype=float) for q in kinds[1:]]
        if full([*cols, *shares]):
            days = [q - q.mean() for q in shares]
    mixed: list[str] = []
    more: list[tuple[str, Arr]] = []
    for i, j in itertools.combinations(range(k), 2):
        name, col = f"{names[i]} × {names[j]}", z[:, i] * z[:, j]
        if full([*cols, *days, col], 0) and _free([*cols, *days, *(c for _, c in more), col], n):
            more.append((name, col))
        else:
            mixed.append(name)
    many = [i for i in range(k) if len(np.unique(np.round(z[:, i], 6))) > 2]
    squares = [(f"{names[i]}²", z[:, i] ** 2) for i in many]
    if squares and not _free([*cols, *days, *(c for _, c in squares)], n):
        mixed += [name for name, _ in squares]
        squares = []
    found: list[tuple[str, Arr]] = [*more, *squares]
    searched: list[str] = []
    if found and not full([*cols, *days, *(c for _, c in found)], 2):
        # too few runs for all of them: take in the one that explains most, while it stands out
        # among all candidates (Bonferroni)
        left, found = found, []
        while left and len(cols) + len(days) + len(found) + 1 <= n - 2:
            a = np.column_stack([*cols, *days, *(c for _, c in found)])
            before = float(np.sum((y - a @ np.linalg.lstsq(a, y, rcond=None)[0]) ** 2))
            tries = []
            for q, (_, col) in enumerate(left):
                b1 = np.column_stack([a, col])
                if np.linalg.matrix_rank(b1, tol=1e-7 * n) == b1.shape[1]:
                    after = float(np.sum((y - b1 @ np.linalg.lstsq(b1, y, rcond=None)[0]) ** 2))
                    tries.append((after, q))
            if not tries:
                break
            after, q = min(tries)
            spare = n - a.shape[1] - 1
            f = (before - after) / max(after / spare, 1e-300)
            if float(stats.f.sf(f, 1, spare)) * len(left) > 0.05:
                break
            found.append(left.pop(q))
        searched = [name for name, _ in left]
    curved = any(name.endswith("²") for name, _ in found)
    cols += [c for _, c in found]
    labels += [name for name, _ in found]
    a = np.column_stack([*cols, *days])
    b, *_ = np.linalg.lstsq(a, y, rcond=None)
    rest = y - a @ b
    df = n - a.shape[1]
    s2 = float(rest @ rest) / df
    # does the model miss something? the scatter of repeats against the rest
    key: dict[tuple[float, ...], list[int]] = {}
    for row, q in enumerate(np.round(a, 6).tolist()):
        key.setdefault(tuple(q), []).append(row)
    pure_df = n - len(key)
    pure = float(sum(np.sum((y[g] - y[g].mean()) ** 2) for g in key.values()))
    miss_df, lack = df - pure_df, None
    if miss_df > 0 and pure_df > 0 and pure > 1e-20 * float(np.sum(y**2) + 1e-300):
        f = max(float(rest @ rest) - pure, 0) / miss_df / (pure / pure_df)
        lack = float(stats.f.sf(f, miss_df, pure_df))
    se = np.sqrt(np.diag(np.linalg.inv(a.T @ a)) * s2)
    q95 = float(stats.t.ppf(0.975, df))
    rows = []
    for i in range(1, len(labels)):
        t = abs(float(b[i])) / max(float(se[i]), 1e-300)
        size = 1 if labels[i].endswith("²") else 2
        rows.append({"name": labels[i], "effect": size * float(b[i]),
                     "range": size * q95 * float(se[i]),
                     "p": 2 * float(stats.t.sf(t, df))})  # fmt: skip
    ss = float(np.sum((y - y.mean()) ** 2))
    top = _top(k, z, b[: len(labels)], labels, names) if curved else None
    shift = np.r_[0.0, b[len(labels) :]] if days else np.zeros(0)
    return {"rows": sorted(rows, key=lambda r: -abs(float(r["effect"]))), "mean": float(b[0]),
            "s": math.sqrt(s2), "df": df, "r2": 1 - float(rest @ rest) / ss if ss else 0.0,
            "mixed": mixed, "searched": searched, "fit": a @ b, "z": z, "b": b[: len(labels)],
            "labels": labels,
            "lack_p": lack, "repeat_s": math.sqrt(pure / pure_df) if pure_df else None,
            "blocks": len(kinds) if days else 0, "block_range": float(np.ptp(shift)) if days else 0,
            "top": {n: float(lo[i] + (top[0][i] + 1) / 2 * (hi[i] - lo[i]))
                    for i, n in enumerate(names)} if top else None,
            "top_value": top[1] if top else None}  # fmt: skip


def _free(cols: list[Arr], n: int) -> bool:
    """Can all of these be told apart, whatever the number of runs left?"""
    a = np.column_stack(cols)
    return bool(np.linalg.matrix_rank(a, tol=1e-7 * n) == min(a.shape[1], n))


def _top(k: int, z: Arr, b: Arr, labels: list[str], names: list[str]) -> tuple[Arr, float]:
    """Highest value of the fitted surface inside the tested ranges."""
    lin, quad = b[1 : k + 1], np.zeros((k, k))
    pair = {f"{names[i]} × {names[j]}": (i, j) for i, j in itertools.combinations(range(k), 2)}
    pair |= {f"{names[i]}²": (i, i) for i in range(k)}
    for name, value in zip(labels[k + 1 :], b[k + 1 :], strict=True):
        i, j = pair[name]
        quad[i, j] += value / 2
        quad[j, i] += value / 2
    best, high = z[0], -math.inf
    starts = list(itertools.product((-1.0, 0.0, 1.0), repeat=min(k, 5)))
    for s in starts:
        x = np.r_[np.array(s), np.zeros(k - len(s))]
        for _ in range(200):  # one factor after the other, each to its own best value
            old = x.copy()
            for i in range(k):
                slope = lin[i] + 2 * float(quad[i] @ x) - 2 * quad[i, i] * x[i]
                c = quad[i, i]
                ends = [-1.0, 1.0] + ([float(np.clip(-slope / 2 / c, -1, 1))] if c < 0 else [])
                x[i] = max(ends, key=lambda v: slope * v + c * v * v)
            if np.abs(x - old).max() < 1e-9:
                break
        v = float(b[0] + lin @ x + x @ quad @ x)
        if v > high:
            best, high = x, v
    return best, high
