"""A mass falling on a foam cushion: crush, deceleration pulse, rebound."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray

from vector.kernel import budget

type Arr = NDArray[np.float64]
G = 9.80665
_E = np.linspace(0, 0.95, 1901)  # strain grid of every curve


@dataclass(frozen=True)
class Foam:
    """Stress = A(1−exp(−E/A·ε(1−ε)^m)) + B(ε/(1−ε))^n (Avalle, Belingardi and Ibba 2007). MPa.
    ``rate``: exponent of the strain rate; ``loss``: share of the energy kept; ``left``: share of
    the greatest strain that stays."""

    key: str
    name: str
    density: float
    modulus: float
    plateau: float
    lock: float  # B
    n: float = 2.6
    m: float = 1.0
    rate: float = 0.04
    loss: float = 0.8
    left: float = 0.5

    def stress(self, strain: Any) -> Any:
        e = np.clip(strain, 0, 0.95)
        a = self.plateau
        return (
            a * (1 - np.exp(-self.modulus / a * e * (1 - e) ** self.m))
            + self.lock * (e / (1 - e)) ** self.n
        )


#: typical values, typed from memory of data sheets and papers: to check before building
FOAMS = [
    Foam("eps20", "expanded polystyrene, 20 kg/m³", 20, 5.0, 0.10, 0.020, left=0.8, loss=0.85),
    Foam("eps40", "expanded polystyrene, 40 kg/m³", 40, 13.0, 0.27, 0.045, left=0.8, loss=0.85),
    Foam("eps60", "expanded polystyrene, 60 kg/m³", 60, 22.0, 0.45, 0.080, left=0.8, loss=0.85),
    Foam("epp30", "expanded polypropylene, 30 kg/m³", 30, 3.5, 0.14, 0.030, left=0.15, loss=0.65),
    Foam("epp60", "expanded polypropylene, 60 kg/m³", 60, 10.0, 0.32, 0.070, left=0.15, loss=0.65),
    Foam("epp90", "expanded polypropylene, 90 kg/m³", 90, 20.0, 0.60, 0.120, left=0.15, loss=0.65),
    Foam("pe35", "polyethylene, closed cells, 35 kg/m³", 35, 0.6, 0.035, 0.050, rate=0.03,
         left=0.05, loss=0.45),
    Foam("eva100", "EVA, 100 kg/m³", 100, 2.0, 0.12, 0.16, rate=0.03, left=0.05, loss=0.45),
    Foam("pu30", "soft polyurethane, open cells, 30 kg/m³", 30, 0.10, 0.004, 0.004, n=1.8,
         rate=0.08, left=0.02, loss=0.5),
    Foam("pur80", "rigid polyurethane, 80 kg/m³", 80, 18.0, 0.65, 0.10, left=0.9, loss=0.9),
    Foam("al8", "aluminium foam, 220 kg/m³", 220, 200.0, 1.8, 0.45, rate=0.0, left=0.95,
         loss=0.95),
]  # fmt: skip
BY_KEY = {f.key: f for f in FOAMS}


def hic(t: Arr, a: Arr, window: float = 0.015) -> float:
    """Head injury criterion of a pulse ``a`` in g over windows up to ``window`` seconds."""
    v = np.concatenate([[0.0], np.cumsum((a[1:] + a[:-1]) / 2 * np.diff(t))])
    step = max(1, len(t) // 400)
    ts, vs, best = t[::step], v[::step], 0.0
    for i in range(len(ts) - 1):
        d = ts[i + 1 :] - ts[i]
        ok = d <= window + 1e-12
        mean = (vs[i + 1 :][ok] - vs[i]) / d[ok]
        if mean.size:
            best = max(best, float(np.max(np.maximum(mean, 0) ** 2.5 * d[ok])))
    return best


def _force(foam: Foam, thick: float, area: float, ball: float | None) -> Arr:
    """Force in N at each strain of the grid, slow loading. ``ball``: radius of a round body; the
    pad then has the radius √(area/π)."""
    sigma = foam.stress(_E) * 1e6
    if ball is None:
        return np.asarray(sigma * area)
    # a ring at radius r is pressed by x − r²/2R: F = 2πRt·[W(ε) − W(ε at the pad's edge)]
    w = np.concatenate([[0.0], np.cumsum((sigma[1:] + sigma[:-1]) / 2 * np.diff(_E))])
    edge = min(area / math.pi, ball**2) / (2 * ball) / thick
    return np.asarray(2 * math.pi * ball * thick * (w - np.interp(_E - edge, _E, w)))


def drop(
    foam: Foam, mass: float, speed: float, thick: float, area: float, ball: float | None = None
) -> dict[str, Any]:
    """Crush and rebound, in time. Lengths in metres; ``speed`` at contact."""
    curve = _force(foam, thick, area, ball)
    ref = 0.01  # strain rate of the slow curve, 1/s
    x, v, t, limit = 0.0, speed, 0.0, 0.95 * thick
    dt = min(thick / max(speed, 0.05), 0.05) / 1500
    # a stiff pad under a light body stops it in a very short time: step within its swing
    work = np.concatenate([[0.0], np.cumsum((curve[1:] + curve[:-1]) / 2 * np.diff(_E))]) * thick
    end = min(int(np.searchsorted(work, 1.2 * (mass * speed**2 / 2 + mass * G * limit))) + 2,
              len(_E))  # fmt: skip
    steep = float(np.max(np.diff(curve[:end]) / np.diff(_E[:end]))) / thick
    dt = min(dt, 0.04 * math.sqrt(mass / max(steep, 1e-9)))
    T, X, V, F = [0.0], [0.0], [speed], [0.0]

    def pull(x: float, v: float) -> float:
        f = float(np.interp(x / thick, _E, curve))
        return f * max(1.0, v / thick / ref) ** foam.rate if foam.rate else f

    def put(*row: float) -> None:
        for column, value in zip((T, X, V, F), row, strict=True):
            column.append(value)

    bottom = False
    for step in range(60000):
        if step % 256 == 0:
            budget.check()
        # midpoint rule
        a1 = G - pull(x, v) / mass
        xm, vm = x + v * dt / 2, v + a1 * dt / 2
        a2 = G - pull(xm, vm) / mass
        x, v, t = x + vm * dt, v + a2 * dt, t + dt
        if x >= limit:
            bottom = True
        put(t, x, v, pull(x, max(v, 0.0)))
        if v <= 0 or bottom:
            break
    top_x, top_f = max(X), F[-1]
    taken = float(np.trapezoid(F, X))
    k = len(T)
    back = 0.0
    if not bottom and v <= 0:
        # unloading: F = F₁((x − x₀)/(x₁ − x₀))^q with the energy that comes back
        x0 = foam.left * top_x
        given = (1 - foam.loss) * taken
        q = max(1.0, top_f * (top_x - x0) / given - 1) if given > 0 else 50.0
        given = top_f * (top_x - x0) / (q + 1)

        dt = min(dt, 0.04 * math.sqrt(mass * (top_x - x0) / max(top_f * q, 1e-9)))

        def push(x: float) -> float:
            return float(top_f * max(0.0, (x - x0) / (top_x - x0)) ** q)

        v = 0.0
        for step in range(60000):
            if step % 256 == 0:
                budget.check()
            a1 = G - push(x) / mass
            xm, vm = x + v * dt / 2, v + a1 * dt / 2
            v += (G - push(xm) / mass) * dt
            x += vm * dt
            t += dt
            put(t, x, v, push(x))
            if x <= x0 or v > 0:
                break
        back = max(0.0, -v)
    step = max(1, len(T) // 400)
    a = np.array(F) / mass / G
    tt = np.array(T)
    out = {
        "peak_g": float(a.max()), "crush": top_x, "strain": top_x / thick, "bottomed": bottom,
        "taken_j": taken, "stop_s": T[k - 1], "rebound": back, "hic15": hic(tt, a),
        "t": tt[::step], "g": a[::step], "x": np.array(X)[::step], "v": np.array(V)[::step],
        "curve_force": curve,
    }  # fmt: skip
    return out


def least_thickness(
    foam: Foam, mass: float, speed: float, area: float, ball: float | None, limit_g: float,
    most: float,
) -> float | None:  # fmt: skip
    """Thinnest pad that stays under ``limit_g`` without crushing through; None if none does."""
    lo, hi = None, None
    for t in np.geomspace(0.002, most, 18):
        r = drop(foam, mass, speed, float(t), area, ball)
        if not r["bottomed"] and r["peak_g"] <= limit_g:
            hi = float(t)
            break
        lo = float(t)
    if hi is None or lo is None:
        return hi
    for _ in range(7):
        mid = (lo + hi) / 2
        r = drop(foam, mass, speed, mid, area, ball)
        if not r["bottomed"] and r["peak_g"] <= limit_g:
            hi = mid
        else:
            lo = mid
    return hi
