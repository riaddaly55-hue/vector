"""Behaviour of polymers in time: relaxation curves as springs and dampers (Prony series)."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from numpy.typing import NDArray
from scipy.optimize import nnls

type Arr = NDArray[np.float64]


def fit(t: Arr, e: Arr) -> dict[str, Any]:
    """E(t) = E∞ + Σ Ei·exp(−t/τi) with one time each decade and only positive parts, so it can
    never create energy."""
    m = (t > 0) & (e > 0)
    t, e = t[m], e[m]
    if len(t) < 6 or t.max() / t.min() < 10:
        raise ValueError("relaxation needs at least 6 times that span a factor of 10")
    lo, hi = math.log10(float(t.min())), math.log10(float(t.max()))
    count = min(max(math.ceil(hi - lo) + 1, 3), max(len(t) // 2, 3), 14)
    tau = np.logspace(lo, hi, count)
    a = np.column_stack([np.ones_like(t), np.exp(-t[:, None] / tau)])
    x, _ = nnls(a / e[:, None], np.ones_like(e))
    keep = x[1:] > 1e-6 * x.sum()
    tau, parts, rest = tau[keep], x[1:][keep], float(x[0])
    rms = float(np.sqrt(np.mean((a @ x / e - 1) ** 2)))
    return {
        "tau": tau,
        "parts": parts,
        "rest": rest,
        "start": rest + float(parts.sum()),
        "rms": rms,
    }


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
