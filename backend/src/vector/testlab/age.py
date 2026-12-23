"""Ageing: loss of a property at several temperatures, and the life at the temperature of use."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from numpy.typing import NDArray

from vector.testlab.flow import R

type Arr = NDArray[np.float64]


def _loss(kind: str, y: Arr) -> Arr:
    """What grows evenly in time for a share ``y`` of the first value."""
    if kind == "zero":
        return 1 - y
    if kind == "first":
        return np.asarray(-np.log(np.maximum(y, 1e-3)))
    return np.asarray((1 - y) ** 2)  # diffusion: the loss follows the root of time


def _back(kind: str, z: Arr) -> Arr:
    if kind == "zero":
        return np.asarray(np.maximum(1 - z, 0))
    if kind == "first":
        return np.asarray(np.exp(-z))
    return np.asarray(np.maximum(1 - np.sqrt(z), 0))


def rates(temps: list[float], time: list[Arr], share: list[Arr], kind: str) -> tuple[Arr, float]:
    """Rate at each temperature by least squares on the property; sum of squares."""
    ks, sse = [], 0.0
    for t, y in zip(time, share, strict=True):
        use = t > 0
        z = _loss(kind, np.clip(y[use], 0.0, 1.0))
        k = max(float(t[use] @ z / (t[use] @ t[use])), 1e-15)
        # a few Gauss-Newton steps on the property itself
        for _ in range(25):
            f = _back(kind, k * t[use])
            d = (_back(kind, k * 1.0001 * t[use]) - f) / math.log(1.0001)
            dd = float(d @ d)
            if dd < 1e-18:
                break
            k *= math.exp(float(np.clip(d @ (y[use] - f) / dd, -1, 1)))
        ks.append(k)
        sse += float(np.sum((y[use] - _back(kind, k * t[use])) ** 2))
    _ = temps
    return np.array(ks), sse


def arrhenius(temps_c: Arr, life: Arr, use_c: float) -> dict[str, Any]:
    """ln(life) = c + Ea/(R·T), least squares; the life at ``use_c`` with the 95 % range in which
    another test there would fall."""
    from scipy.stats import t as student

    x, y = 1 / (temps_c + 273.15), np.log(life)
    n, x0 = len(x), 1 / (use_c + 273.15)
    if n < 2 or float(np.ptp(temps_c)) < 5:
        raise ValueError("ageing needs at least two temperatures, 5 K or more apart")
    xm, sxx = float(x.mean()), float(np.sum((x - x.mean()) ** 2))
    b = float(np.sum((x - xm) * y) / sxx)
    c = float(y.mean() - b * xm)
    at = c + b * x0
    out: dict[str, Any] = {"ea": b * R / 1000, "c": c, "b": b, "life": math.exp(min(at, 300)),
                           "low": None, "high": None, "ea_err": None, "r2": 1.0}  # fmt: skip
    rest = y - c - b * x
    syy = float(np.sum((y - y.mean()) ** 2))
    out["r2"] = 1 - float(rest @ rest) / syy if syy > 0 else 0.0
    if n > 2:
        s2 = float(rest @ rest) / (n - 2)
        q = float(student.ppf(0.975, n - 2))
        half = q * math.sqrt(s2 * (1 + 1 / n + (x0 - xm) ** 2 / sxx))
        out["low"] = math.exp(max(min(at - half, 300), -300))
        out["high"] = math.exp(min(at + half, 300))
        out["ea_err"] = q * math.sqrt(s2 / sxx) * R / 1000
        # does the line bend? (another process may rule at low temperature)
        if n > 3:
            q2 = np.polyfit((x - xm) / math.sqrt(sxx), y, 2)
            r2 = y - np.polyval(q2, (x - xm) / math.sqrt(sxx))
            f = (float(rest @ rest) - float(r2 @ r2)) / max(float(r2 @ r2) / (n - 3), 1e-30)
            out["bends"] = bool(f > float(student.ppf(0.975, n - 3)) ** 2)
    return out


def analyse(temps_c: Arr, time: Arr, value: Arr, limit: float, use_c: float,
            kind: str = "auto") -> dict[str, Any]:  # fmt: skip
    """``limit``: share of the first value at which the part is worn out."""
    levels = sorted({round(float(t), 2) for t in temps_c})
    ts, ys = [], []
    start = value[time <= 0]
    for t in levels:
        m = np.abs(temps_c - t) < 0.006
        tt, vv = time[m], value[m]
        own = vv[tt <= 0]
        base = float(own.mean()) if len(own) else (float(start.mean()) if len(start) else None)
        if base is None or base <= 0:
            raise ValueError("give the value at time 0 as well: the loss is counted from it")
        if (tt > 0).sum() < 2:
            raise ValueError(f"at least two times are needed at {t:g} °C")
        o = np.argsort(tt)
        ts.append(tt[o])
        ys.append(vv[o] / base)
    if len(levels) < 2:
        raise ValueError("ageing needs at least two temperatures, 5 K or more apart")
    # a life needs a loss: at each temperature, the mean of the last third against the start
    kept = [float(np.mean(y[-max(1, len(y) // 3) :])) for y in ys]
    if min(kept) > 0.95:
        raise ValueError(
            f"the property does not fall in these tests ({100 * min(kept):.0f}% of the first value "
            "at least): no life can be calculated"
        )
    if max(kept) >= 1:
        t0 = levels[int(np.argmax(kept))]
        raise ValueError(f"the property does not fall at {t0:g} °C: test longer there, or leave "
                         "this temperature out")  # fmt: skip
    kinds = ["zero", "first", "root"] if kind == "auto" else [kind]
    tried = {k: rates(levels, ts, ys, k) for k in kinds}
    best = min(tried, key=lambda k: tried[k][1])
    ks, sse = tried[best]
    need = float(_loss(best, np.array([limit]))[0])
    life = need / ks
    out = arrhenius(np.array(levels), life, use_c)
    n = sum(int((t > 0).sum()) for t in ts)
    # temperatures at which the limit was really reached in the test
    seen = [bool(np.min(y) <= limit) for y in ys]
    out |= {"kind": best, "rms": math.sqrt(sse / n), "levels": levels, "lives": life.tolist(),
            "seen": seen, "peak": max(float(y.max()) for y in ys),
            "curves": list(zip(ts, ys, strict=True)), "rates": ks.tolist(),
            "tried": {k: math.sqrt(v[1] / n) for k, v in tried.items()}}  # fmt: skip
    return out


def course(kind: str, limit: float, life: float, time: Arr) -> Arr:
    """Share left over time for a part that reaches ``limit`` at ``life``."""
    return _back(kind, float(_loss(kind, np.array([limit]))[0]) * time / life)


def example() -> str:
    """Calculated: Ea 95 kJ/mol, first order, 2 % noise."""
    rng, rows = np.random.default_rng(3), ["temperature (C),time (h),strength (MPa)"]
    for t in (65, 80, 95, 110):
        k = 0.0028 * math.exp(95e3 / R * (1 / 368.15 - 1 / (t + 273.15)))
        for h in (0, 24, 72, 168, 336, 504, 1000):
            rows.append(f"{t},{h},{42 * math.exp(-k * h) * (1 + rng.normal(0, 0.02)):.2f}")
    return "\n".join(rows)
