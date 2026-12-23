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


def effects(names: list[str], x: Arr, y: Arr) -> dict[str, Any]:
    """Main effects and pairs by least squares. ``x``: factors as measured; the effect is the change
    of the result from the lowest to the highest setting."""
    n, k = x.shape
    lo, hi = x.min(axis=0), x.max(axis=0)
    if np.any(hi <= lo):
        bad = names[int(np.nonzero(hi <= lo)[0][0])]
        raise ValueError(f"the factor {bad} never changes")
    z = 2 * (x - lo) / (hi - lo) - 1
    cols, labels = [np.ones(n)], [""]
    for i in range(k):
        cols.append(z[:, i])
        labels.append(names[i])
    if np.linalg.matrix_rank(np.column_stack(cols)) < k + 1:
        raise ValueError("two factors always change together: their effects cannot be separated")
    if n < k + 2:
        raise ValueError("more runs than factors are needed")
    mixed = []
    for i, j in itertools.combinations(range(k), 2):
        test = np.column_stack([*cols, z[:, i] * z[:, j]])
        if test.shape[1] < n - 1 and np.linalg.matrix_rank(test, tol=1e-7 * n) == test.shape[1]:
            cols.append(z[:, i] * z[:, j])
            labels.append(f"{names[i]} × {names[j]}")
        else:
            mixed.append(f"{names[i]} × {names[j]}")
    a = np.column_stack(cols)
    b, *_ = np.linalg.lstsq(a, y, rcond=None)
    rest = y - a @ b
    df = n - a.shape[1]
    s2 = float(rest @ rest) / df
    se = np.sqrt(np.diag(np.linalg.inv(a.T @ a)) * s2)
    q = float(stats.t.ppf(0.975, df))
    rows = []
    for i in range(1, len(labels)):
        t = abs(float(b[i])) / max(float(se[i]), 1e-300)
        rows.append({"name": labels[i], "effect": 2 * float(b[i]), "range": 2 * q * float(se[i]),
                     "p": 2 * float(stats.t.sf(t, df))})  # fmt: skip
    ss = float(np.sum((y - y.mean()) ** 2))
    best = z[int(np.argmax(y))]
    return {"rows": sorted(rows, key=lambda r: -abs(float(r["effect"]))), "mean": float(b[0]),
            "s": math.sqrt(s2), "df": df, "r2": 1 - float(rest @ rest) / ss if ss else 0.0,
            "mixed": mixed, "fit": a @ b, "best": best, "z": z, "b": b,
            "labels": labels}  # fmt: skip
