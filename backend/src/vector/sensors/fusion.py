"""Combining several range sensors: weighted mean with a consistency test, and a Kalman track."""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Callable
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
    way: Callable[[Arr], Arr],
    seconds: float,
    sensors: list[dict[str, float]],
    accel_sd: float,
    tau_s: float,
    seed: int = 0,
    gate: float = 4.0,
) -> dict[str, Any]:
    """Constant-velocity Kalman filter over simulated readings of ``way(t)``, each at its own time.
    The target accelerates by ``accel_sd`` (RMS) and keeps that up for about ``tau_s``. Each sensor:
    ``sd`` (m), ``rate`` (Hz), ``wrong`` (share of false readings), ``near`` and ``far`` (m).

    The track starts, and starts again, where at least three of the last eight readings agree with
    each other and outnumber those that fit the track: one false reading can neither start nor hold
    it."""
    rng = np.random.default_rng(seed)
    due = [np.arange(int(seconds * s["rate"] + 1e-9) + 1) / s["rate"] for s in sensors]
    times = np.concatenate(due)
    if len(times) < 2:
        raise ValueError("no time step: choose a longer time or a faster sensor")
    who = np.concatenate([np.full(len(d), k) for k, d in enumerate(due)])
    order = np.argsort(times, kind="stable")
    times, who = times[order], who[order]
    truth = way(times)
    qc = 2 * accel_sd**2 * tau_s
    fast = 3 * accel_sd * tau_s  # speeds up to three standard deviations
    reads: list[list[tuple[float, float]]] = [[] for _ in sensors]
    est, sd = np.full(len(times), np.nan), np.full(len(times), np.nan)
    last: deque[tuple[float, float, float, bool]] = deque(maxlen=8)  # time, value, sd, used
    x = v = pxx = pxv = pvv = 0.0
    on, starts, refused, seen = False, 0, 0, 0
    nis: list[float] = []
    before = 0.0
    draw, false, far = rng.normal(size=len(times)), rng.random(len(times)), rng.random(len(times))
    for i, (t, k) in enumerate(zip(times.tolist(), who.tolist(), strict=True)):
        if i % 256 == 0:
            check()
        s, dt, before = sensors[k], t - before, t
        if on:
            x += dt * v
            pxx += 2 * dt * pxv + dt * dt * pvv + qc * dt**3 / 3
            pxv += dt * pvv + qc * dt * dt / 2
            pvv += qc * dt
        if s["near"] <= truth[i] <= s["far"]:
            seen += 1
            z = float(truth[i] + s["sd"] * draw[i])
            if false[i] < s["wrong"]:
                z = float(s["near"] + (s["far"] - s["near"]) * far[i])
            reads[k].append((t, z))
            r = s["sd"] ** 2
            c, d = pxx + r, z - x
            if on and d * d <= gate**2 * c:
                nis.append(d * d / c)
                gx, gv = pxx / c, pxv / c
                x, v = x + gx * d, v + gv * d
                pxx, pxv, pvv = (1 - gx) * pxx, (1 - gx) * pxv, pvv - gv * pxv
                last.append((t, z, s["sd"], True))
            else:
                refused += on
                last.append((t, z, s["sd"], False))
                same = [
                    q for q in last
                    if not q[3] and abs(q[1] - z) <= gate * math.hypot(q[2], s["sd"])
                    + fast * (t - q[0])
                ]  # fmt: skip
                if len(same) >= 3 and len(same) > sum(q[3] for q in last):
                    w = [1 / (q[2] ** 2 + (fast / 3 * (t - q[0])) ** 2) for q in same]
                    x = sum(a * q[1] for a, q in zip(w, same, strict=True)) / sum(w)
                    v, pxx, pxv, pvv = 0.0, 1 / sum(w), 0.0, (accel_sd * tau_s) ** 2
                    on, starts = True, starts + 1
                    last.clear()
        if on:
            est[i], sd[i] = x, math.sqrt(max(pxx, 0.0))
    return {
        "t": times,
        "truth": truth,
        "estimate": est,
        "sd": sd,
        "readings": reads,
        "refused": refused,
        "taken": seen,
        "restarts": max(0, starts - 1),
        "started": starts > 0,
        "seen_share": seen / len(times),
        "nis": float(np.mean(nis)) if nis else None,
    }
