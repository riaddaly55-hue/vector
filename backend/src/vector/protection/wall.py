"""Heat through layered walls: steady, in time, condensation, and foil blankets in vacuum."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from numpy.typing import NDArray

from vector.kernel import budget

type Arr = NDArray[np.float64]
SIGMA = 5.670374e-8

#: name, W/(m K), kg/m³, J/(kg K), vapour resistance µ, highest temperature °C. Usual handbook
#: values, typed from memory: to check
LAYERS: dict[str, tuple[str, float, float, float, float, float]] = {
    "aerogel": ("aerogel blanket", 0.015, 150, 1000, 5, 650),
    "vip": ("vacuum panel, whole", 0.005, 190, 800, 1e6, 70),
    "pir": ("rigid PIR/PUR foam", 0.024, 32, 1400, 60, 110),
    "xps": ("extruded polystyrene", 0.034, 33, 1450, 150, 75),
    "eps": ("expanded polystyrene", 0.036, 20, 1450, 40, 75),
    "mineral_wool": ("mineral wool", 0.036, 50, 1030, 1, 600),
    "ceramic_fibre": ("ceramic fibre blanket, about 600 °C", 0.12, 128, 1050, 1, 1200),
    "silica_felt": ("silica felt, about 600 °C", 0.09, 150, 1000, 1, 1000),
    "cork": ("cork", 0.045, 120, 1700, 10, 110),
    "wood": ("softwood", 0.13, 500, 1600, 50, 120),
    "plywood": ("plywood", 0.13, 500, 1600, 200, 110),
    "gypsum": ("gypsum board", 0.25, 800, 1000, 10, 80),
    "brick": ("brick", 0.6, 1600, 850, 10, 900),
    "concrete": ("concrete", 1.8, 2300, 900, 100, 300),
    "glass": ("glass", 1.0, 2500, 750, 1e6, 300),
    "pc": ("polycarbonate", 0.2, 1200, 1200, 5000, 120),
    "abs": ("ABS", 0.17, 1050, 1400, 8000, 80),
    "silicone": ("silicone rubber", 0.2, 1200, 1100, 5000, 200),
    "gfrp": ("glass fibre laminate", 0.3, 1850, 900, 10000, 120),
    "steel": ("steel", 50, 7850, 470, 1e6, 500),
    "stainless": ("stainless steel", 15, 7900, 500, 1e6, 800),
    "aluminium": ("aluminium", 200, 2700, 900, 1e6, 200),
    "foil": ("vapour barrier foil", 0.3, 950, 1800, 100000, 80),
    "air_gap": ("still air gap, with radiation", 0.0, 1.2, 1006, 1, 1000),
}


#: conductivity over absolute temperature: exponent, °C the table value holds at. Fibres and
#: powders carry more heat by radiation when hot
WARMER = {"aerogel": (1.3, 20), "mineral_wool": (1.37, 20), "ceramic_fibre": (1.2, 600),
          "silica_felt": (1.2, 600), "pir": (0.9, 20), "xps": (0.9, 20), "eps": (0.9, 20),
          "cork": (0.9, 20)}  # fmt: skip


def conductivity(key: str, mean_c: float) -> float:
    """W/(m K) at the mean temperature of the layer; 0 for an air gap."""
    n, ref = WARMER.get(key, (0.0, 20))
    return float(LAYERS[key][1] * (max(mean_c, -260.0) + 273.15) ** n / (ref + 273.15) ** n)


def gap_r(thick: float, warm: float, cold: float, e: float = 0.9) -> float:
    """m²K/W of an upright air gap: conduction or free convection (Hollands et al. 1976,
    vertical), and radiation between surfaces of emissivity ``e``."""
    t = (warm + cold) / 2 + 273.15
    k = 0.0241 * (t / 273.15) ** 0.82
    nu = 1.458e-6 * t**1.5 / (t + 110.4) / (101325 / (287.05 * t))
    ra = 9.80665 * abs(warm - cold) / t * thick**3 / nu**2 * 0.71
    low = (1 + (0.104 * ra**0.293 / (1 + (6310 / max(ra, 1e-9)) ** 1.36)) ** 3) ** (1 / 3)
    n = max(1.0, 0.0605 * ra ** (1 / 3), low)
    rad = 4 * SIGMA * t**3 / (2 / e - 1)
    return float(1 / (n * k / thick + rad))


def saturation(t: float) -> float:
    """Vapour pressure in Pa over water (Magnus, over ice below 0 °C)."""
    a, b = (17.62, 243.12) if t >= 0 else (22.46, 272.62)
    return 611.2 * math.exp(a * t / (b + t))


def dew_point(t: float, humid: float) -> float:
    x = math.log(max(1e-6, humid) * saturation(t) / 611.2)
    if x < 0:
        return 272.62 * x / (22.46 - x)
    return 243.12 * x / (17.62 - x)


def steady(
    layers: list[tuple[str, float]], hot: float, cold: float, h_hot: float, h_cold: float,
    given: dict[str, float] | None = None,
) -> dict[str, Any]:  # fmt: skip
    """Layers from the hot to the cold side (key, metres). Temperatures of every face."""
    rs = [t / (LAYERS[k][1] or 0.025) for k, t in layers]
    faces: list[float] = []
    for _ in range(40):
        total = 1 / h_hot + sum(rs) + 1 / h_cold
        q = (hot - cold) / total
        faces = [hot - q / h_hot]
        for r in rs:
            faces.append(faces[-1] - q * r)
        new = [
            gap_r(t, faces[i], faces[i + 1]) if k == "air_gap"
            else t / conductivity(k, (faces[i] + faces[i + 1]) / 2)
            for i, (k, t) in enumerate(layers)
        ]  # fmt: skip
        done = max((abs(a - b) / b for a, b in zip(new, rs, strict=True)), default=0) < 1e-7
        rs = [(a + b) / 2 for a, b in zip(new, rs, strict=True)]
        if done:
            break
    return {"flux": q, "u": 1 / total, "r": total, "faces": faces, "layer_r": rs}


def condense(
    layers: list[tuple[str, float]], faces: list[float], hot: float, cold: float, rh_hot: float,
    rh_cold: float,
) -> dict[str, Any]:  # fmt: skip
    """Glaser's method: vapour pressure against saturation, steady, at the faces and at 60 depths
    inside each layer (saturation is a curved function, so a layer can be wet with dry faces)."""
    sd = [LAYERS[k][4] * t for k, t in layers]
    p1, p2 = rh_hot * saturation(hot), rh_cold * saturation(cold)
    total = sum(sd) or 1e-9
    run, at = 0.0, [p1]
    for s in sd:
        run += s
        at.append(p1 + (p2 - p1) * run / total)
    sat = [saturation(t) for t in faces]
    depth, damp, full, inside = [0.0], [at[0]], [sat[0]], []
    for i in range(len(layers)):
        worst, where = 1.0 + 1e-6, None
        for j in range(1, 61):
            x = j / 60
            p = at[i] + x * (at[i + 1] - at[i])
            s = saturation(faces[i] + x * (faces[i + 1] - faces[i]))
            if j < 60 and p / s > worst:
                worst, where = p / s, x
            if j % 6 == 0:
                depth.append(i + x)
                damp.append(p)
                full.append(s)
        ends = max(at[i] / sat[i], at[i + 1] / sat[i + 1], 1.0)
        if where is not None and worst > ends * 1.0001:
            inside.append({"layer": i, "at": where, "ratio": worst})
    wet = [i for i, (a, b) in enumerate(zip(at, sat, strict=True)) if a > b * (1 + 1e-9)]
    return {
        "vapour": at,
        "saturated": sat,
        "wet": wet,
        "inside": inside,
        "depth": depth,
        "damp": damp,
        "full": full,
        "dew_c": dew_point(hot, rh_hot),
    }


def warm_up(
    layers: list[tuple[str, float]], start: float, hot: float, cold: float, h_hot: float,
    h_cold: float, seconds: float, limit: float, mean: list[float] | None = None,
) -> dict[str, Any]:  # fmt: skip
    """The wall at ``start`` meets ``hot`` on one side: finite volumes, exact in time.
    ``mean``: temperature of each layer in the end, for its conductivity (the unsafe side less)."""
    dx: list[float] = []
    k: list[float] = []
    c: list[float] = []
    cells = []
    for layer, (key, thick) in enumerate(layers):
        _, lam, rho, cp, *_ = LAYERS[key]
        lam = conductivity(key, mean[layer]) if mean else lam
        lam = lam or thick / gap_r(thick, hot, start)
        n = max(3, min(40, math.ceil(thick / 0.001)))
        dx += [thick / n] * n
        k += [lam] * n
        c += [rho * cp] * n
        cells.append(n)
    d, kk, cc = np.array(dx), np.array(k), np.array(c)
    link = 1 / (d[:-1] / 2 / kk[:-1] + d[1:] / 2 / kk[1:])
    g0, g1 = 1 / (1 / h_hot + d[0] / 2 / kk[0]), 1 / (1 / h_cold + d[-1] / 2 / kk[-1])
    n = len(d)
    a = np.zeros((n, n))
    i = np.arange(n - 1)
    a[i, i] += link
    a[i, i + 1] -= link
    a[i + 1, i + 1] += link
    a[i + 1, i] -= link
    a[0, 0] += g0
    a[-1, -1] += g1
    b = np.zeros(n)
    b[0], b[-1] = g0 * hot, g1 * cold
    # exact step in time: eigenvectors of the symmetric form
    root = np.sqrt(cc * d)
    w, v = np.linalg.eigh(a / root[:, None] / root[None, :])
    end = np.linalg.solve(a, b)
    first = v.T @ ((np.full(n, start) - end) * root)
    times = np.linspace(0, seconds, 241)

    def inner(t: Any) -> Any:
        """Temperature of the cold face at the times ``t``."""
        last = end[-1] + ((v[-1] * first) @ np.exp(-np.outer(w, t))) / root[-1]
        return last + (cold - last) * (g1 * d[-1] / 2 / kk[-1])

    face = inner(times)
    when = None
    final = float(inner(np.array([1e9 * 1.0]))[0]) if w[0] > 0 else limit
    if final > limit:
        lo, hi = 0.0, 1.0
        while float(inner(np.array([hi]))[0]) < limit:
            lo, hi = hi, hi * 2
        for _ in range(60):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if float(inner(np.array([mid]))[0]) < limit else (lo, mid)
        when = hi
    shots = np.linspace(0, seconds, 7)
    x = np.cumsum(d) - d / 2
    fields = (end[:, None] + (v @ (first[:, None] * np.exp(-np.outer(w, shots)))) / root[:, None]).T
    return {"t": times, "face": face, "when": when, "final": final, "x": x, "shots": shots,
            "fields": fields}  # fmt: skip


def blanket(hot: float, cold: float, layers: int, e_shield: float, e_wall: float, support: float,
            pressure: float) -> dict[str, float]:  # fmt: skip
    """Heat through foil shields (W/m²): radiation between grey plates, contact ``support`` in
    W/(m² K) per gap, free-molecular gas (Kennard, air, accommodation 0.9)."""
    t1, t2 = hot + 273.15, cold + 273.15
    gaps = layers + 1

    def pass_(ta: float, tb: float, end: bool) -> float:
        f = 1 / (1 / (e_wall if end else e_shield) + 1 / e_shield - 1) if layers else (
            1 / (2 / e_wall - 1))  # fmt: skip
        gas = 0.82 * 1.2 * pressure  # W/(m² K) for air near 300 K, pressure in Pa
        return SIGMA * f * (ta**4 - tb**4) + (support * (1 if layers else 0) + gas) * (ta - tb)

    # one flux through all gaps: march from the cold side, bisect on the flux
    def top(q: float) -> float:
        t = t2
        for i in range(gaps):
            lo, hi = t, t + 5000.0
            for _ in range(60):
                m = (lo + hi) / 2
                lo, hi = (m, hi) if pass_(m, t, i in (0, gaps - 1)) < q else (lo, m)
            t = hi
            if t > t1 + 1:
                break
        return t

    lo, hi = 0.0, pass_(t1, t2, True)
    for _ in range(60):
        budget.check()
        m = (lo + hi) / 2
        lo, hi = (m, hi) if top(m) < t1 else (lo, m)
    bare = SIGMA / (2 / e_wall - 1) * (t1**4 - t2**4)
    return {"flux": hi, "bare": bare, "effective_emissivity": hi / (SIGMA * (t1**4 - t2**4))}
