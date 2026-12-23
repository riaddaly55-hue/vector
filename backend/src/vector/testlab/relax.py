"""Behaviour of polymers in time: relaxation curves as springs and dampers (Prony series)."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from numpy.typing import NDArray
from scipy.optimize import least_squares, lsq_linear, nnls

from vector.kernel import budget

type Arr = NDArray[np.float64]


def fit(t: Arr, e: Arr) -> dict[str, Any]:
    """E(t) = E∞ + Σ Ei·exp(−t/τi) with only positive parts, so it can never create energy. The
    times come from a dense row (eight each decade); neighbours are merged and then moved freely."""
    m = (t > 0) & (e > 0)
    t, e = t[m], e[m]
    if len(t) < 6 or t.max() / t.min() < 10:
        raise ValueError("relaxation needs at least 6 times that span a factor of 10")
    if t.max() / t.min() > 1e30:
        raise ValueError("these times span more than any test: check the time column")
    o = np.argsort(t)
    t, e = t[o], e[o]
    third = max(2, len(t) // 3)
    if e[-third:].mean() > 1.03 * e[:third].mean():
        raise ValueError("the stiffness rises in time: this is no relaxation")
    if len(t) > 1500:
        at = np.unique(np.searchsorted(np.log(t), np.linspace(0, 1, 1500)
                      * math.log(t[-1] / t[0]) + math.log(t[0])).clip(0, len(t) - 1))  # fmt: skip
        t, e = t[at], e[at]
    lo, hi = math.log10(float(t[0])), math.log10(float(t[-1]))

    def shape(tau: Arr) -> Arr:
        a = np.column_stack([np.ones_like(t), np.exp(-t[:, None] / tau.reshape(1, -1))])
        return np.asarray(a / e[:, None])

    def solve(tau: Arr) -> tuple[Arr, float]:
        a = shape(tau)
        try:
            x, _ = nnls(a, np.ones_like(e), maxiter=30 * a.shape[1])
        except RuntimeError:  # it can go round in circles on data without noise
            x = np.maximum(lsq_linear(a, np.ones_like(e), (0, np.inf)).x, 0)
        return np.asarray(x), float(np.sqrt(np.mean((a @ x - 1) ** 2)))

    dense = np.logspace(lo - 0.3, hi + 0.3, math.ceil(8 * (hi - lo)) + 6)
    x, floor = solve(dense)
    on = np.nonzero(x[1:] > 1e-6 * x.sum())[0].tolist()
    w = x[1:]
    # as few times as describe the data about as well as the dense row does
    for reach in (99, 8, 6, 4, 3, 2, 1):
        runs: list[list[int]] = []
        for q in on:
            if runs and q - runs[-1][-1] <= 2 and q - runs[-1][0] < reach:
                runs[-1].append(q)
            else:
                runs.append([q])
        tau = np.array([math.exp(float(np.average(np.log(dense[g]), weights=w[g]))) for g in runs])
        x, rms = solve(tau)
        if len(tau) and len(tau) <= 14:
            base = np.log(tau)

            def miss(q: Arr) -> Arr:
                budget.check()
                return np.asarray(shape(np.exp(q)) @ solve(np.exp(q))[0] - 1)

            moved = np.exp(least_squares(miss, base, bounds=(base - 0.6, base + 0.6),
                                         max_nfev=30).x)  # fmt: skip
            x1, rms1 = solve(moved)
            if rms1 < rms:
                tau, x, rms = moved, x1, rms1
        if rms <= 1.15 * floor + 5e-4:
            break
    keep = x[1:] > 1e-6 * x.sum()
    o = np.argsort(tau[keep])
    parts, rest = x[1:][keep][o], float(x[0])
    return {"tau": tau[keep][o], "parts": parts, "rest": rest, "start": rest + float(parts.sum()),
            "rms": rms}  # fmt: skip


def relax(r: dict[str, Any], t: Arr) -> Arr:
    return np.asarray(r["rest"] + np.exp(-t[:, None] / r["tau"]) @ r["parts"])


def swing(r: dict[str, Any], w: Arr) -> tuple[Arr, Arr]:
    """Storage and loss modulus at angular frequency ``w``."""
    q = (w[:, None] * r["tau"]) ** 2
    stored = r["rest"] + (q / (1 + q)) @ r["parts"]
    lost = (np.sqrt(q) / (1 + q)) @ r["parts"]
    return np.asarray(stored), np.asarray(lost)


def creep(r: dict[str, Any], t: Arr) -> Arr:
    """Compliance for a constant stress: exact for this series. The strain in each damper follows
    dqi/dt = (ε − qi)/τi with 1 = E∞·ε + Σ Ei·(ε − qi)."""
    n, start = len(r["tau"]), r["start"]
    if n == 0:
        return np.full_like(t, 1 / start)
    e, tau = r["parts"], r["tau"]
    # ε = (1 + Σ Ei qi)/E0, so q' = A q + b
    a = np.outer(1 / tau, e / start) - np.diag(1 / tau)
    b = 1 / tau / start
    # similar to a symmetric matrix: real, never positive
    s = np.sqrt(e * tau)
    w, v = np.linalg.eigh((s[:, None] * a) / s[None, :])
    c = v.T @ (s * b)
    grow = np.where(np.abs(w)[None, :] * t[:, None] < 1e-9, t[:, None],
                    np.expm1(np.minimum(w, 0)[None, :] * t[:, None])
                    / np.where(np.abs(w) < 1e-300, -1e-300, w)[None, :])  # fmt: skip
    q = (grow * c) @ v.T / s
    return np.asarray((1 + q @ e) / start)


def example() -> str:
    """Calculated relaxation of a soft plastic, 1.5 % noise."""
    rng, rows = np.random.default_rng(5), ["time (s),relaxation modulus (MPa)"]
    for t in np.logspace(-1, 5, 37):
        e = 620 + 980 * math.exp(-((t / 900) ** 0.32))
        rows.append(f"{t:.4g},{e * (1 + rng.normal(0, 0.015)):.1f}")
    return "\n".join(rows)
