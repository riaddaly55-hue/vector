"""Viscosity of melts, solutions and pastes: models fitted to data, temperature, flow in dies."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray
from scipy.optimize import least_squares

type Arr = NDArray[np.float64]
R = 8.314462


@dataclass(frozen=True)
class Law:
    """Viscosity (Pa·s) of a shear rate (1/s); ``p``: natural logs of positive parameters, except
    those named in ``plain``."""

    key: str
    names: tuple[str, ...]
    eta: Callable[[Arr, Arr], Arr]
    start: Callable[[Arr, Arr], list[list[float]]]
    plain: tuple[str, ...] = ()


def _s(g: Arr, eta: Arr) -> tuple[float, float, float]:
    """Slope of log viscosity, its value at 1/s, greatest viscosity."""
    n, c = np.polyfit(np.log(g), np.log(eta), 1)
    return float(np.clip(n, -0.98, 0.5)), float(c), float(np.max(eta))


def _yield0(g: Arr, eta: Arr) -> float:
    return math.log(max(0.5 * float(np.min(g * eta)), 1e-9))


LAWS = [
    Law("newton", ("eta0",), lambda g, p: np.full_like(g, np.exp(p[0])),
        lambda g, e: [[float(np.mean(np.log(e)))]]),
    Law("power", ("k", "n"), lambda g, p: np.exp(p[0]) * g ** (p[1] - 1),
        lambda g, e: [[_s(g, e)[1], 1 + _s(g, e)[0]]], ("n",)),
    Law("cross", ("eta0", "lam", "m"),
        lambda g, p: np.exp(p[0]) / (1 + (np.exp(p[1]) * g) ** p[2]),
        lambda g, e: [[math.log(1.2 * _s(g, e)[2]), -math.log(float(q)), 0.7]
                      for q in np.quantile(g, [0.1, 0.5, 0.9])], ("m",)),
    Law("carreau", ("eta0", "lam", "n"),
        lambda g, p: np.exp(p[0]) * (1 + (np.exp(p[1]) * g) ** 2) ** ((p[2] - 1) / 2),
        lambda g, e: [[math.log(1.2 * _s(g, e)[2]), -math.log(float(q)), 0.4]
                      for q in np.quantile(g, [0.1, 0.5, 0.9])], ("n",)),
    Law("bingham", ("tau0", "eta"), lambda g, p: np.exp(p[0]) / g + np.exp(p[1]),
        lambda g, e: [[_yield0(g, e), math.log(float(np.min(e)))]]),
    Law("casson", ("tau0", "eta"),
        lambda g, p: (np.sqrt(np.exp(p[0]) / g) + np.sqrt(np.exp(p[1]))) ** 2,
        lambda g, e: [[_yield0(g, e), math.log(float(np.min(e)))]]),
    Law("herschel", ("tau0", "k", "n"),
        lambda g, p: np.exp(p[0]) / g + np.exp(p[1]) * g ** (p[2] - 1),
        lambda g, e: [[_yield0(g, e), _s(g, e)[1], n] for n in (0.4, 0.7)], ("n",)),
]  # fmt: skip
BY_KEY = {x.key: x for x in LAWS}
BOUNDS = {"n": (0.02, 2.5), "m": (0.02, 1.5)}


def shift(t_c: Arr, ref_c: float, kind: str, q: Arr) -> Arr:
    """ln aT. ``arrhenius``: q = [Ea in kJ/mol]; ``wlf``: q = [C1, C2 in K]."""
    if kind == "arrhenius":
        return np.asarray(q[0] * 1000 / R * (1 / (t_c + 273.15) - 1 / (ref_c + 273.15)))
    return np.asarray(-math.log(10) * q[0] * (t_c - ref_c) / (q[1] + t_c - ref_c))


def fit(law: Law, g: Arr, eta: Arr, t_c: Arr | None = None, ref_c: float = 0.0,
        kind: str = "") -> dict[str, Any]:  # fmt: skip
    """Least squares on the log of the viscosity. With temperatures: one curve for all, moved by
    aT (rate times aT, viscosity divided by aT)."""
    y, k = np.log(eta), len(law.names)
    warm = np.zeros(0) if t_c is None else t_c

    def model(p: Arr) -> Arr:
        if t_c is None:
            return np.log(law.eta(g, p))
        a = shift(warm, ref_c, kind, p[k:])
        return np.asarray(np.log(law.eta(g * np.exp(a), p[:k])) + a)

    lo = [BOUNDS[n][0] if n in law.plain else -60.0 for n in law.names]
    hi = [BOUNDS[n][1] if n in law.plain else 60.0 for n in law.names]
    more: list[list[float]] = [[]]
    if t_c is not None and kind == "arrhenius":
        lo, hi, more = [*lo, -50.0], [*hi, 900.0], [[30.0], [120.0]]
    elif t_c is not None:
        # the pole must stay below the coldest measurement
        lo, hi = [*lo, 0.0, ref_c - float(warm.min()) + 1.0], [*hi, 200.0, 5000.0]
        more = [[8.0, max(100.0, lo[-1] + 50)], [17.0, max(52.0, lo[-1] + 5)]]
    best = None
    for s0 in law.start(g, eta):
        for s1 in more:
            p0 = np.clip(np.array([*s0, *s1]), np.array(lo) + 1e-6, np.array(hi) - 1e-6)
            r = least_squares(lambda p: model(p) - y, p0, bounds=(lo, hi), max_nfev=400)
            if best is None or r.cost < best.cost:
                best = r
    assert best is not None
    n, m = len(y), len(best.x)
    sse = max(2 * float(best.cost), 1e-24)
    aicc = n * math.log(sse / n) + 2 * (m + 1) + 2 * (m + 1) * (m + 2) / max(n - m - 2, 0.5)
    try:
        cov = np.linalg.inv(best.jac.T @ best.jac) * sse / max(n - m, 1)
        err = np.sqrt(np.maximum(np.diag(cov), 0))
    except np.linalg.LinAlgError:
        err = np.full(m, np.inf)
    values = {}
    for i, name in enumerate(law.names):
        v = float(best.x[i])
        # share of the value for logs, absolute for exponents
        values[name] = (v, float(err[i])) if name in law.plain else (
            math.exp(v), float(math.exp(min(v + err[i], 300)) - math.exp(v)))  # fmt: skip
    return {"key": law.key, "p": best.x[:k], "q": best.x[k:], "q_err": err[k:], "values": values,
            "rms": math.sqrt(sse / n), "aicc": aicc, "count": m}  # fmt: skip


def fit_all(g: Arr, eta: Arr, t_c: Arr | None = None, ref_c: float = 0.0, kind: str = "") -> list[
    dict[str, Any]]:  # fmt: skip
    """All laws the data can carry, best first (AICc, small-sample criterion)."""
    from vector.kernel import budget

    rows = []
    for law in LAWS:
        budget.check()
        if len(g) >= len(law.names) + (0 if t_c is None else (1 if kind == "arrhenius" else 2)) + 3:
            rows.append(fit(law, g, eta, t_c, ref_c, kind))
    if not rows:
        raise ValueError("at least 4 points are needed to fit a flow law")
    return sorted(rows, key=lambda r: float(r["aicc"]))


# ---- flow in a round or flat channel


def die(eta: Callable[[Arr], Arr], shape: str, size: float, length: float, flow: float,
        width: float = 0.0) -> dict[str, Any]:  # fmt: skip
    """Developed laminar flow of ``flow`` m³/s. ``size``: diameter or height, m. The flow law is
    integrated over the wall stress (Rabinowitsch), so any law with a rising stress works."""
    half = size / 2
    rough = 4 * flow / (math.pi * half**3) if shape == "pipe" else 6 * flow / (width * size**2)
    g = np.concatenate([[0.0], np.geomspace(rough * 1e-7, rough * 1e3, 6000)])
    tau = np.concatenate([[0.0], g[1:] * eta(g[1:])])
    if np.any(np.diff(tau) <= 0):
        raise ValueError("this flow law has a falling stress: no steady flow")
    m = 2 if shape == "pipe" else 1
    f = tau**m * g
    part = np.concatenate([[0.0], np.cumsum((f[1:] + f[:-1]) / 2 * np.diff(tau))])
    with np.errstate(divide="ignore", invalid="ignore"):
        q = (math.pi * half**3 * part / tau**3 if shape == "pipe"
             else width * size**2 / 2 * part / tau**2)  # fmt: skip
    q[0] = 0.0
    if q[-1] < flow:
        raise ValueError("flow out of the range of this law")
    i = int(np.searchsorted(q, flow))
    w = (flow - q[i - 1]) / (q[i] - q[i - 1])
    wall = float(tau[i - 1] + w * (tau[i] - tau[i - 1]))
    # speed from the wall inwards
    y = np.linspace(0, 1, 81)
    rate = np.interp(wall * y, tau, g)
    speed = np.concatenate([[0.0], np.cumsum((rate[1:] + rate[:-1])[::-1] / 2 * half / 80)])[::-1]
    return {
        "dp": (2 if shape == "pipe" else 1) * wall * length / half, "wall": wall,
        "wall_rate": float(np.interp(wall, tau, g)), "rough_rate": rough,
        "mean": flow / (math.pi * half**2 if shape == "pipe" else width * size),
        "y": y, "speed": speed,
    }  # fmt: skip


@dataclass(frozen=True)
class Polymer:
    """Typical melt: Cross law at ``ref_c``, activation energy, heat values, temperatures °C."""

    key: str
    name: str
    eta0: float
    tau: float
    n: float
    ref_c: float
    ea: float
    rho: float
    cp: float
    k: float
    freeze_c: float
    mould_c: float
    out_c: float
    glass_c: float
    melt_c: float | None

    def eta(self, t_c: float) -> Callable[[Arr], Arr]:
        a = math.exp(self.ea * 1000 / R * (1 / (t_c + 273.15) - 1 / (self.ref_c + 273.15)))
        eta0 = self.eta0 * a
        return lambda g: eta0 / (1 + (eta0 * g / self.tau) ** (1 - self.n))


POLYMERS = [
    Polymer("pp", "polypropylene",
            2500, 2.5e4, 0.30, 230, 42, 750, 2700, 0.17, 125, 40, 90, -10, 165),
    Polymer("hdpe", "polyethylene HDPE",
            4000, 6e4, 0.40, 200, 27, 760, 2600, 0.25, 118, 35, 85, -110, 132),
    Polymer("ps", "polystyrene",
            6000, 2.6e4, 0.27, 220, 95, 950, 2000, 0.15, 100, 45, 85, 100, None),
    Polymer("abs", "ABS", 5000, 4.0e4, 0.29, 240, 90, 940, 2200, 0.17, 105, 60, 90, 105, None),
    Polymer("pa6", "polyamide 6",
            300, 1.5e5, 0.45, 260, 60, 970, 2700, 0.23, 190, 80, 140, 50, 222),
    Polymer("pet", "polyester PET",
            250, 2.0e5, 0.60, 285, 57, 1180, 1900, 0.21, 90, 20, 80, 75, 255),
    Polymer("pla", "polylactide PLA",
            1800, 1.0e5, 0.33, 200, 80, 1080, 2000, 0.17, 60, 25, 50, 60, 165),
    Polymer("pc", "polycarbonate",
            900, 4.0e5, 0.25, 290, 110, 1030, 1950, 0.21, 148, 85, 125, 148, None),
    Polymer("tpu", "polyurethane TPU 95A",
            1500, 8e4, 0.45, 215, 120, 1080, 1900, 0.19, 90, 35, 60, -35, 180),
]  # fmt: skip
P_BY_KEY = {p.key: p for p in POLYMERS}


def cooling(p: Polymer, thick: float, melt_c: float) -> float:
    """Seconds until the middle of a plate reaches the temperature it can be taken out at."""
    if melt_c <= p.out_c:
        return 0.0
    if p.mould_c >= p.out_c:
        raise ValueError("the mould is warmer than the part may be when it is taken out")
    alpha = p.k / p.rho / p.cp
    return thick**2 / math.pi**2 / alpha * math.log(
        4 / math.pi * (melt_c - p.mould_c) / (p.out_c - p.mould_c))  # fmt: skip
