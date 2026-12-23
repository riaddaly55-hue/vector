"""Combining several range sensors: weighted mean with a consistency test, and a Kalman track."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from numpy.typing import NDArray

from vector.kernel.budget import check

type Arr = NDArray[np.float64]


def combine(values: list[float], sds: list[float], limit: float = 3.0) -> dict[str, Any]:
    """Inverse-variance mean. While the readings contradict each other (chi-square test at 1 %) the
    one that lies furthest from the others is left out, if ``limit`` standard deviations away."""
    from scipy.stats import chi2

    v, s = np.array(values, float), np.array(sds, float)
    use = list(range(len(v)))
    out: list[int] = []
    while True:
        w = 1 / s[use] ** 2
        mean = float(np.sum(w * v[use]) / w.sum())
        q = float(np.sum(w * (v[use] - mean) ** 2))
        p = float(chi2.sf(q, len(use) - 1)) if len(use) > 1 else 1.0
        if p >= 0.01 or len(use) < 3:
            break
        far = []
        for i in use:
            rest = [j for j in use if j != i]
            wr = 1 / s[rest] ** 2
            m = float(np.sum(wr * v[rest]) / wr.sum())
            far.append(abs(v[i] - m) / math.sqrt(s[i] ** 2 + 1 / wr.sum()))
        if max(far) < limit:
            break
        out.append(use.pop(int(np.argmax(far))))
    return {
        "value": mean,
        "sd": float(1 / math.sqrt(w.sum())),
        "chi2": q,
        "p": p,
        "agree": p >= 0.01,
        "left_out": out,
        "weights": {i: float(a) for i, a in zip(use, w / w.sum(), strict=True)},
    }


def track(
    times: Arr,
    truth: Arr,
    sensors: list[dict[str, float]],
    accel_sd: float,
    tau_s: float,
    seed: int = 0,
    gate: float = 4.0,
) -> dict[str, Any]:
    """Constant-velocity Kalman filter over simulated readings. The target accelerates by
    ``accel_sd`` (RMS) and keeps that up for about ``tau_s``. Each sensor: ``sd`` (m),
    ``every`` (time steps), ``wrong`` (share of false readings), ``near`` and ``far`` (m)."""
    if len(times) < 2:
        raise ValueError("no time step: choose a longer time or a faster sensor")
    rng = np.random.default_rng(seed)
    dt = float(times[1] - times[0])
    f = np.array([[1, dt], [0, 1]])
    q = 2 * accel_sd**2 * tau_s * np.array([[dt**3 / 3, dt**2 / 2], [dt**2 / 2, dt]])
    x, p = np.array([truth[0], 0.0]), np.diag([1.0, 1.0])
    est, sd = np.zeros(len(times)), np.zeros(len(times))
    reads: list[list[tuple[float, float]]] = [[] for _ in sensors]
    refused, nis = 0, []
    for i, t in enumerate(times):
        if i % 256 == 0:
            check()
        x, p = f @ x, f @ p @ f.T + q
        for k, s in enumerate(sensors):
            if i % int(s["every"]) or not s["near"] <= truth[i] <= s["far"]:
                continue
            z = truth[i] + rng.normal(0, s["sd"])
            if rng.random() < s["wrong"]:
                z = rng.uniform(s["near"], s["far"])
            reads[k].append((float(t), float(z)))
            v = p[0, 0] + s["sd"] ** 2
            d = z - x[0]
            if d * d > gate**2 * v:
                refused += 1
                continue
            nis.append(d * d / v)
            g = p[:, 0] / v
            x = x + g * d
            a = np.eye(2) - np.outer(g, [1, 0])
            p = a @ p @ a.T + np.outer(g, g) * s["sd"] ** 2
        est[i], sd[i] = x[0], math.sqrt(p[0, 0])
    return {
        "estimate": est,
        "sd": sd,
        "readings": reads,
        "refused": refused,
        "nis": float(np.mean(nis)) if nis else None,
    }
