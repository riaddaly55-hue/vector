"""Stress-strain curves: stiffness, yield, strength, toughness, how the specimen failed."""

from __future__ import annotations

from typing import Any

import numpy as np
from numpy.typing import NDArray

type Arr = NDArray[np.float64]


def slope(e: Arr, s: Arr) -> tuple[float, float, float]:
    """Least squares: slope, value at zero, R²."""
    x, y = e - e.mean(), s - s.mean()
    xx, yy = float(x @ x), float(y @ y)
    if xx <= 0 or yy <= 0:
        return 0.0, float(s.mean()), 0.0
    k = float(x @ y) / xx
    return k, float(s.mean() - k * e.mean()), float(x @ y) ** 2 / xx / yy


def stiffness(e: Arr, s: Arr, method: str = "auto") -> dict[str, float]:
    """``iso``: line from 0.05 % to 0.25 % (ISO 527); ``auto``: steepest straight stretch that
    covers a fifth of the way to the greatest stress, below 60 % of it."""
    top = int(np.argmax(s))
    if method == "iso":
        m = (e >= 0.0005) & (e <= 0.0025)
        if m.sum() < 3:
            raise ValueError("ISO 527 needs at least 3 points between 0.05 % and 0.25 % strain; "
                             "use the automatic choice")  # fmt: skip
        k, c, r2 = slope(e[m], s[m])
        return {"e": k, "zero": 0.0, "r2": r2, "from": 0.0005, "to": 0.0025}
    peak = float(s[top])
    best: tuple[float, float, float, int, int] | None = None
    n = top + 1
    starts = np.unique(np.linspace(0, max(n - 3, 0), 80).astype(int))
    for i in starts:
        # first point a fifth of the peak higher; at least five points
        up = np.nonzero(s[i:n] >= s[i] + 0.2 * peak)[0]
        if not len(up):
            break
        j = i + max(int(up[0]) + 1, 5)
        if j > n or (s[j - 1] > 0.6 * peak and best is not None):
            break
        k, c, r2 = slope(e[i:j], s[i:j])
        if best is None or k * r2 > best[0] * best[2]:
            best = (k, c, r2, int(i), int(j))
    if best is None or best[0] <= 0:
        raise ValueError("no rising straight part in the curve")
    k, c, r2, i, j = best
    return {"e": k, "zero": -c / k, "r2": r2, "from": float(e[i]), "to": float(e[j - 1])}


def analyse(e: Arr, s: Arr, method: str = "auto", offset: float = 0.002) -> dict[str, Any]:
    """``e`` strain (1), ``s`` stress (MPa) in the order they were measured."""
    if len(e) < 8:
        raise ValueError("a curve needs at least 8 points")
    peak = float(np.max(s))
    if not peak > 0:
        raise ValueError("the stress never rises above zero")
    top = int(np.argmax(s))
    # the break: the curve falls away; points after it are the empty machine
    low = np.nonzero(s[top:] < 0.2 * peak)[0]
    last = top + int(low[0]) - 1 if len(low) else len(s) - 1
    last = max(last, top)
    e, s = e[: last + 1], s[: last + 1]
    fit = stiffness(e, s, method)
    k, zero = fit["e"], fit["zero"]
    toe = zero if method == "auto" and abs(zero) < 0.5 * float(e[top] if e[top] > 0 else 1) else 0.0
    x = e - toe
    start = max(int(np.searchsorted(np.maximum.accumulate(x), 0.0)), 0)
    # yield by the parallel line
    gap = s - k * (x - offset)
    after = np.nonzero((gap <= 0) & (x > offset) & (s > 0.1 * peak))[0]
    proof = proof_e = None
    if len(after) and after[0] > 0:
        i = int(after[0])
        w = gap[i - 1] / (gap[i - 1] - gap[i]) if gap[i - 1] != gap[i] else 0.0
        proof, proof_e = (
            float(s[i - 1] + w * (s[i] - s[i - 1])),
            float(x[i - 1] + w * (x[i] - x[i - 1])),
        )
    # yield as the first maximum (plastics): the stress falls at least 2 % of the peak, then goes on
    first = None
    high, where = float(s[0]), 0
    for i in range(len(s)):
        if s[i] > high:
            high, where = float(s[i]), i
        elif s[i] < high - 0.02 * peak and high > 0.3 * peak:
            first = where
            break
    if first == top and k > 10_000:
        first = None  # metals: there the neck starts, they yielded before
    broke_e, broke_s = float(x[-1]), float(s[-1])
    tough = float(np.trapezoid(s[start:], x[start:]))
    drop = 1 - broke_s / peak
    plastic = broke_e - broke_s / k
    drawn = first is not None and broke_e > 3 * float(x[first]) and broke_e > 0.2
    if k < 60 and broke_e > 1.0 and not drawn:
        kind = "rubber"
    elif first is None and (
        plastic < 0.005 or (k <= 10_000 and broke_e < 0.1 and broke_s > 0.95 * peak)
    ):
        kind = "brittle"
    elif drawn:
        kind = "drawn"
    elif drop > 0.05:
        kind = "necked"
    else:
        kind = "ductile"
    out: dict[str, Any] = {
        "e_mpa": k, "r2": fit["r2"], "fit_from": fit["from"] - toe, "fit_to": fit["to"] - toe,
        "toe": toe, "proof_mpa": proof, "proof_strain": proof_e,
        "yield_mpa": float(s[first]) if first is not None else None,
        "yield_strain": float(x[first]) if first is not None else None,
        "strength_mpa": peak, "strength_strain": float(x[top]), "break_mpa": broke_s,
        "break_strain": broke_e, "left_strain": plastic, "tough_mj": tough,
        "resilience_mj": (proof or peak) ** 2 / 2 / k, "kind": kind, "strain": x, "stress": s,
    }  # fmt: skip
    # hardening of the true curve between yield and the greatest force (metals)
    out["n"] = out["k_mpa"] = None
    if proof is not None and proof_e is not None and kind in ("ductile", "necked"):
        i0 = int(np.searchsorted(x[: top + 1], max(2 * proof_e, 0.01)))
        if top - i0 >= 5 and x[top] > 0.03:
            te, ts = np.log1p(x[i0 : top + 1]), s[i0 : top + 1] * (1 + x[i0 : top + 1])
            n, c, r2 = slope(np.log(te), np.log(ts))
            if r2 > 0.9:
                out["n"], out["k_mpa"] = n, float(np.exp(c))
    if kind == "rubber":
        out["m100_mpa"] = float(np.interp(1.0, x, s))
    return out


def example(kind: str) -> tuple[Arr, Arr]:
    """Calculated curve with noise, only to show the tool: strain, stress in MPa."""
    rng = np.random.default_rng(7)
    if kind == "metal":  # aluminium 6061-T6, Ramberg-Osgood up to the neck
        s = np.linspace(0, 310, 260)
        e = s / 69000 + 0.002 * (s / 276) ** 28
        neck = np.linspace(0, 1, 60)[1:]
        e, s = np.append(e, e[-1] + 0.055 * neck), np.append(s, 310 * (1 - 0.18 * neck**2))
    elif kind == "plastic":  # polypropylene: yield, drop, cold drawing
        e = np.linspace(0, 3.0, 900) ** 1.6 / 3.0**0.6
        s = 33 * np.tanh(e / 0.021) * (1 - 0.32 * (1 - np.exp(-((e / 0.18) ** 2)))) + 3.2 * e
    elif kind == "rubber":
        e = np.linspace(0, 4.5, 300)
        x = 1 + e
        s = 0.55 * (x - 1 / x**2) + 0.0009 * (x**4 - 1 / x**2)
    else:  # brittle: acrylic
        e = np.linspace(0, 0.045, 200)
        s = 3100 * e * (1 - 7.2 * e)
    return e, s + rng.normal(0, 0.0015 * float(s.max()), len(s))
