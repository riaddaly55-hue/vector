"""Joints: peel curves, and the stresses along a lap joint."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray

type Arr = NDArray[np.float64]


def peel(x: Arr, f: Arr, width: float, angle: float, skip: float, kind: str = "strap") -> dict[
    str, Any]:  # fmt: skip
    """``x`` travel (mm), ``f`` force (N), ``width`` mm. The first ``skip`` mm are left out, as in
    ISO 8510 and ASTM D1876 (25 mm). G for arms that do not stretch: (P/b)(1−cosθ), T peel 2P/b."""
    if len(x) < 8:
        raise ValueError("a peel curve needs at least 8 points")
    order = np.argsort(x, kind="stable")
    x, f = x[order] - float(x.min()), f[order]
    end = float(x[-1])
    # the end of the bond: the force falls to a tenth
    whole = np.nonzero(f > 0.1 * float(np.max(f)))[0]
    last = float(x[whole[-1]])
    m = (x >= skip) & (x <= last)
    if m.sum() < 5 or last - skip < 5:
        raise ValueError(f"after the first {skip:g} mm there is too little of the curve "
                         f"(it ends at {end:.3g} mm)")  # fmt: skip
    xs, fs = x[m], f[m]
    mean = float(np.trapezoid(fs, xs) / (xs[-1] - xs[0]))
    sd = float(np.sqrt(np.trapezoid((fs - mean) ** 2, xs) / (xs[-1] - xs[0])))
    # tops and valleys that differ by more than a tenth of the mean
    tops, valleys, up, seen = [], [], True, float(fs[0])
    for v in fs:
        v = float(v)
        if up:
            if v > seen:
                seen = v
            elif seen - v > 0.1 * mean:
                tops.append(seen)
                up, seen = False, v
        elif v < seen:
            seen = v
        elif v - seen > 0.1 * mean:
            valleys.append(seen)
            up, seen = True, v
    swing = (float(np.mean(tops)) - float(np.mean(valleys))) / mean if tops and valleys else 0.0
    share = 2.0 if kind == "t" else 1 - math.cos(math.radians(angle))
    return {
        "mean_n": mean, "sd_n": sd, "least_n": float(fs.min()), "most_n": float(fs.max()),
        "n_mm": mean / width, "g_j_m2": mean / width * share * 1000, "jumps": len(tops),
        "swing": swing, "sticks": len(tops) >= 3 and swing > 0.3,
        "used_from": float(xs[0]), "used_to": float(xs[-1]), "x": x, "f": f,
    }  # fmt: skip


@dataclass(frozen=True)
class Glue:
    """E GPa, Poisson, shear and tensile strength MPa, strain at break in shear, usual bond line."""

    key: str
    name: str
    e: float
    nu: float
    shear: float
    pull: float
    stretch: float
    line: float

    @property
    def g(self) -> float:
        return self.e / 2 / (1 + self.nu)


GLUES = [
    Glue("epoxy", "stiff epoxy", 3.5, 0.38, 35, 45, 0.05, 0.15),
    Glue("epoxy_tough", "toughened epoxy", 2.2, 0.38, 32, 38, 0.5, 0.2),
    Glue("acrylic", "structural acrylic (MMA)", 0.9, 0.40, 22, 20, 0.9, 0.3),
    Glue("pu", "polyurethane", 0.05, 0.45, 12, 10, 1.8, 1.0),
    Glue("cyano", "cyanoacrylate", 2.5, 0.36, 22, 28, 0.03, 0.05),
    Glue("hot_melt", "hot melt", 0.15, 0.42, 4, 4, 1.5, 0.3),
    Glue("silicone", "silicone", 0.002, 0.49, 1.5, 1.5, 2.5, 1.0),
]
G_BY_KEY = {g.key: g for g in GLUES}


def stresses(p: float, long: float, e1: float, t1: float, e2: float, t2: float, glue_g: float,
             line: float, points: int = 201) -> tuple[Arr, Arr]:  # fmt: skip
    """Shear along the joint after Volkersen (1938). ``p``: load per width N/m, SI units."""
    s1, s2, c = e1 * t1, e2 * t2, long / 2
    w = math.sqrt(glue_g / line * (1 / s1 + 1 / s2))
    x = np.linspace(-c, c, points)
    # scaled so that long joints do not overflow
    a, wc = np.abs(w * x), w * c
    ch = (np.exp(a - wc) + np.exp(-a - wc)) / (1 - math.exp(-2 * wc))
    sh = np.sign(x) * (np.exp(a - wc) - np.exp(-a - wc)) / (1 + math.exp(-2 * wc))
    uneven = glue_g / line * p * (1 / s2 - 1 / s1) / 2 / w
    return x, np.asarray(p * w / 2 * ch + uneven * sh)


def bending(p: float, long: float, e: float, t: float, nu: float = 0.33) -> tuple[float, float]:
    """Goland and Reissner (1944): moment factor k, and the shear force at the end over p."""
    d = 1 - nu**2
    u = math.sqrt(1.5 * d) / t * math.sqrt(p / t / e) * long / 2 if p > 0 else 0.0
    k = 1 / (1 + 2 * math.sqrt(2) * math.tanh(u))
    return k, k * math.sqrt(3 * d * p / t / e)


def opening(p: float, long: float, e: float, t: float, glue_e: float, line: float,
            nu: float = 0.33, points: int = 201) -> tuple[Arr, Arr]:  # fmt: skip
    """Peel stress of equal adherends: beams on the elastic glue, loaded by the end moment and
    shear force of :func:`bending`; both ends added (each end dies away before the other)."""
    k, v = bending(p, long, e, t, nu)
    d = e * t**3 / 12 / (1 - nu**2)
    b = (glue_e / 2 / d / line) ** 0.25
    m0, v0 = k * p * t / 2, v * p
    c = long / 2
    x = np.linspace(-c, c, points)

    def side(s: Arr) -> Arr:
        q = b * s
        return np.asarray(np.exp(-q) * (b * v0 * np.cos(q) + b * b * m0 * (np.cos(q) - np.sin(q))))

    return x, side(x + c) + side(c - x)


def lap(glue: Glue, load: float, long: float, width: float, e1: float, t1: float, e2: float,
        t2: float, line: float, yield1: float, yield2: float, double: bool = False) -> dict[
    str, Any]:  # fmt: skip
    """SI units. ``double``: the inner sheet is 2, held on both faces (half of it to each side)."""
    faces = 2 if double else 1
    g, eg = glue.g * 1e9, glue.e * 1e9
    inner = t2 / faces

    def at(force: float, size: float = long) -> dict[str, float]:
        p = force / width / faces
        _, tau = stresses(p, size, e1, t1, e2, inner, g, line)
        peel = 0.0
        k = 0.0
        if not double:
            # the thinner, softer sheet bends most
            e, t = (e1, t1) if e1 * t1**3 <= e2 * t2**3 else (e2, t2)
            _, s = opening(p, size, e, t, eg, line)
            peel, k = float(s.max()), bending(p, size, e, t)[0]
        bend1 = p / t1 * (1 + 3 * k)
        bend2 = p / inner * (1 + 3 * k)
        return {"mean": p / size, "shear": float(tau.max()), "peel": peel, "k": k,
                "sheet1": bend1, "sheet2": bend2}  # fmt: skip

    def limit(test: Any, size: float = long) -> float:
        lo, hi = 0.0, 1.0
        while test(at(hi, size)) < 1 and hi < 1e10:
            hi *= 4
        for _ in range(50):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if test(at(mid, size)) < 1 else (lo, mid)
        return lo

    def first(r: dict[str, float]) -> float:
        return max(r["shear"] / glue.shear / 1e6, r["peel"] / glue.pull / 1e6)

    def sheet(r: dict[str, float]) -> float:
        return max(r["sheet1"] / yield1, r["sheet2"] / yield2)

    def strength(size: float) -> tuple[float, float, float]:
        return (limit(first, size), glue.shear * 1e6 * size * width * faces, limit(sheet, size))

    ends, full, metal = strength(long)
    tough = glue.stretch >= 0.2
    glue_holds = full if tough else ends
    r = at(load)
    p = load / width / faces
    x, tau = stresses(p, long, e1, t1, e2, inner, g, line)
    e, t = (e1, t1) if e1 * t1**3 <= e2 * t2**3 else (e2, t2)
    s = opening(p, long, e, t, eg, line)[1] if not double else np.zeros_like(x)
    sizes = np.linspace(0.2, 3.0, 24) * long
    sweep = []
    for size in sizes:
        a, b, c = strength(float(size))
        sweep.append(min(b if tough else a, c))
    return {
        **r, "peak": r["shear"] / r["mean"], "ends_n": ends, "full_n": full, "sheet_n": metal,
        "holds_n": min(glue_holds, metal), "weak": "sheet" if metal < glue_holds else "glue",
        "tough": tough, "x": x, "tau": tau, "sigma": s, "sizes": sizes, "sweep": np.array(sweep),
    }  # fmt: skip
