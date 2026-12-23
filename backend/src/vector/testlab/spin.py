"""Theory of fibre spinning: a melt drawn and cooled in air, and a solution that dries in air."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray
from scipy.integrate import solve_ivp
from scipy.optimize import brentq

from vector.kernel import budget
from vector.testlab.flow import Polymer, R

#: density of the solid fibre, kg/m³
SOLID = {"pp": 905, "hdpe": 955, "ps": 1050, "abs": 1040, "pa6": 1130, "pet": 1360, "pla": 1240,
         "pc": 1200, "tpu": 1120}  # fmt: skip
type Arr = NDArray[np.float64]
#: draw ratio at which a Newtonian thread of constant temperature starts to pulse
RESONANCE = 20.218


def _air(t_c: float) -> tuple[float, float]:
    """Kinematic viscosity m²/s and heat conductivity W/(m K) of air at 1 bar."""
    t = t_c + 273.15
    mu = 1.458e-6 * t**1.5 / (t + 110.4)
    return mu * 287.05 * t / 101325, 0.0241 * (t / 273.15) ** 0.9


def melt(p: Polymer, melt_c: float, hole: float, kg_s: float, speed: float, length: float,
         air_c: float = 20.0, cross: float = 0.3, *, cool: bool = True, drag: bool = True,
         inertia: bool = True, eta: float | None = None) -> dict[str, Any]:  # fmt: skip
    """Steady thread of uniform temperature in each cut: stretching viscosity 3·η0(T), cooling after
    Kase and Matsuo (1965), air drag after Matsui (1976), weight and inertia. It stops thinning
    below the freezing temperature. Finds the pull that gives ``speed`` (m/s) at ``length``."""
    v0 = kg_s / p.rho / (math.pi * hole**2 / 4)
    if speed <= v0:
        raise ValueError(f"take-up {speed:.3g} m/s is not faster than the hole, {v0:.3g} m/s")

    def thick(t_c: float) -> float:
        if eta is not None:
            return eta
        a = p.ea * 1000 / R * (1 / (t_c + 273.15) - 1 / (p.ref_c + 273.15))
        return p.eta0 * math.exp(min(a, 60))

    def rhs(_z: float, y: Arr) -> list[float]:
        budget.check()
        v, t, f = max(float(y[0]), 1e-9), float(y[1]), float(y[2])
        area = kg_s / p.rho / v
        d = math.sqrt(4 * area / math.pi)
        hard = cool and t <= p.freeze_c
        dv = 0.0 if hard else max(f, 0.0) / area / 3 / thick(t)
        film = (t + air_c) / 2
        nu, ka = _air(film)
        re = max(v * d / nu, 1e-9)
        h = 0.42 * ka / d * re**0.334 * (1 + (8 * cross / v) ** 2) ** (1 / 6)
        dt = -math.pi * d * h * (t - air_c) / kg_s / p.cp if cool else 0.0
        rho_a = 101325 / 287.05 / (film + 273.15)
        pull = 0.5 * rho_a * v**2 * 0.37 * re**-0.61 * math.pi * d if drag else 0.0
        df = (kg_s * dv if inertia else 0.0) + pull - (kg_s / v * 9.80665 if inertia else 0.0)
        return [dv, dt, df]

    def fast(_z: float, y: Arr) -> float:
        return float(y[0]) - 50 * speed

    fast.terminal = True  # type: ignore[attr-defined]

    def run(log_f: float, points: Arr | None = None) -> Any:
        budget.check()
        return solve_ivp(rhs, (0, length), [v0, melt_c, math.exp(log_f)], method="LSODA",
                         rtol=1e-7, atol=[1e-9, 1e-6, 1e-14], t_eval=points,
                         events=None if points is not None else fast)  # fmt: skip

    def miss(log_f: float) -> float:
        v = float(run(log_f).y[0, -1])
        return math.log(v / speed)

    guess = math.log(3 * thick(melt_c) * kg_s / p.rho * math.log(speed / v0) / length)
    lo = hi = guess
    for _ in range(60):
        if miss(lo) < 0:
            break
        lo -= 1.0
    for _ in range(60):
        if miss(hi) > 0:
            break
        hi += 1.0
    if miss(lo) > 0 or miss(hi) < 0:
        raise ValueError("no steady thread at this speed: gravity alone pulls it faster, or it "
                         "freezes before it can be drawn")  # fmt: skip
    root = brentq(miss, lo, hi, xtol=1e-9)
    z = np.linspace(0, 1, 161) ** 1.6 * length
    y = run(root, z).y
    v, t, f = y[0], y[1], np.maximum(y[2], 0)
    area = kg_s / p.rho / v
    cold = np.nonzero(t <= p.freeze_c)[0] if cool else np.zeros(0, dtype=int)
    return {"z": z, "v": v, "t": t, "force": f, "d": np.sqrt(4 * area / math.pi), "v0": v0,
            "stress": f / area, "slack": bool(y[2].min() < 0), "ratio": float(v[-1] / v0),
            "freeze": float(z[cold[0]]) if len(cold) else None}  # fmt: skip


@dataclass(frozen=True)
class Solvent:
    """Antoine constants for mmHg and °C, molar mass kg/mol, heat of evaporation J/kg, diffusion in
    air at 25 °C m²/s, density, molar volume follows, χ with the polymer."""

    key: str
    name: str
    a: float
    b: float
    c: float
    molar: float
    heat: float
    air: float
    rho: float
    cp: float

    def pressure(self, t_c: float) -> float:
        return float(133.322 * 10 ** (self.a - self.b / (self.c + t_c)))


SOLVENTS = [
    Solvent("water", "water", 8.07131, 1730.63, 233.426, 0.018015, 2.44e6, 2.5e-5, 997, 4180),
    Solvent("ethanol", "ethanol", 8.20417, 1642.89, 230.300, 0.046069, 0.92e6, 1.2e-5, 787, 2440),
    Solvent("acetone", "acetone", 7.11714, 1210.595, 229.664, 0.05808, 0.53e6, 1.05e-5, 786, 2160),
    Solvent("dmf", "dimethylformamide",
            6.92796, 1400.869, 196.434, 0.073095, 0.64e6, 0.9e-5, 944, 2060),
    Solvent("ethyl_acetate", "ethyl acetate",
            7.10179, 1244.95, 217.881, 0.08811, 0.40e6, 0.86e-5, 897, 1940),
]  # fmt: skip
S_BY_KEY = {s.key: s for s in SOLVENTS}


def dry(s: Solvent, solid: float, d0: float, speed: float, air_c: float, start_c: float,
        diffusion: float, chi: float = 0.45, cross: float = 0.0, humid: float = 0.0,
        target: float = 0.05, longest: float = 30.0, rho_p: float = 1300.0,
        shells: int = 24) -> dict[str, Any]:  # fmt: skip
    """Thread of a solution (``solid``: mass share of polymer) moving at ``speed`` through hot air.
    Solvent moves through shells of constant polymer mass by diffusion (constant coefficient) and
    leaves at the surface by its Flory-Huggins activity; the thread cools as it evaporates."""
    r0 = d0 / 2
    rho0 = 1 / (solid / rho_p + (1 - solid) / s.rho)
    poly = math.pi * r0**2 * rho0 * solid  # kg of polymer per metre at the start length
    m = poly / shells
    x0 = (1 - solid) / solid  # solvent per polymer
    edges_in = np.arange(1, shells)

    def radii(x: Arr) -> Arr:
        vol = m * (1 / rho_p + x / s.rho)
        return np.asarray(np.sqrt(np.concatenate([[0.0], np.cumsum(vol)]) / math.pi))

    def surface(x: Arr, t: float, r: Arr) -> tuple[float, float, float]:
        """Flux kg/(m² s), heat transfer, share of solvent volume at the surface."""
        nu, ka = _air((t + air_c) / 2)
        d = 2 * float(r[-1])
        re = max(speed * d / nu, 1e-9)
        h = 0.42 * ka / d * re**0.334 * (1 + (8 * cross / speed) ** 2) ** (1 / 6)
        # mass by the same law (Chilton-Colburn): Sh/Nu = (Sc/Pr)^(1/3), Sc/Pr = α/D
        move = s.air * (((t + air_c) / 2 + 273.15) / 298.15) ** 1.75
        kc = h / ka * move * (nu / 0.7 / move) ** (1 / 3)
        psat, p_air = s.pressure(t), humid * s.pressure(air_c)
        mid = float(r[-1] - (r[-1] - r[-2]) / 2)
        thin = max(float(r[-1]) - mid, 1e-12)

        def flux(w: float) -> tuple[float, float]:
            phi = w / s.rho / (w / s.rho + 1 / rho_p)
            act = phi * math.exp((1 - phi) + chi * (1 - phi) ** 2) if phi > 0 else 0.0
            out = kc * (act * psat - p_air) * s.molar / R / (t + 273.15)
            # from the middle of the last shell to the surface
            conc = 1 / (1 / rho_p + (w + float(x[-1])) / 2 / s.rho)
            inside = diffusion * conc * (float(x[-1]) - w) / thin
            return out, inside

        top = max(float(x[-1]), 1e-12)
        lo, hi = 0.0, top if flux(0.0)[0] < flux(0.0)[1] else 1e-12
        if humid > 0 and flux(top)[0] < 0:
            lo, hi = top, 50.0
        for _ in range(48):
            w = (lo + hi) / 2
            o, i = flux(w)
            if o < i:
                lo = w
            else:
                hi = w
        w = (lo + hi) / 2
        return flux(w)[0], h, w

    def rhs(_t: float, y: Arr) -> Arr:
        x, t = np.maximum(y[:-1], 0.0), max(float(y[-1]), -150.0)
        r = radii(x)
        mid = (r[1:] + r[:-1]) / 2
        conc = 1 / (1 / rho_p + (x[1:] + x[:-1]) / 2 / s.rho)  # polymer per volume
        # flux relative to the polymer: ρp·D·∂x/∂r
        go = -diffusion * conc * np.diff(x) / np.diff(mid) * 2 * math.pi * r[edges_in]
        out, h, _ = surface(x, t, r)
        leave = out * 2 * math.pi * float(r[-1])
        flow = np.concatenate([[0.0], go, [leave]])
        heat = poly * 1500 + m * float(x.sum()) * s.cp
        dt = (2 * math.pi * float(r[-1]) * h * (air_c - t) - leave * s.heat) / heat
        return np.append(-np.diff(flow) / m, dt)

    goal = target / (1 - target)

    def done(_t: float, y: Arr) -> float:
        budget.check()
        return float(np.mean(y[:-1])) - goal

    done.terminal = True  # type: ignore[attr-defined]
    y0 = np.append(np.full(shells, x0), start_c)
    sol = solve_ivp(rhs, (0, longest), y0, method="BDF", rtol=1e-5, atol=1e-8, events=done,
                    dense_output=True, max_step=longest / 20)  # fmt: skip
    if not sol.success:
        raise ValueError("the drying thread could not be followed")
    end = float(sol.t[-1])
    ts = np.linspace(0, 1, 121) ** 2 * end
    ys = sol.sol(ts)
    x = np.maximum(ys[:-1], 0)
    r = np.array([radii(x[:, i]) for i in range(len(ts))])
    mean = x.mean(axis=0)
    return {"time": ts, "wet": mean / (1 + mean), "d": 2 * r[:, -1], "t": ys[-1],
            "skin": x[-1] / (1 + x[-1]), "core": x[0] / (1 + x[0]),
            "dry_s": end if len(sol.t_events[0]) else None, "end_s": end,
            "final_d": 2 * math.sqrt(poly / rho_p / math.pi), "x": x, "r": r}  # fmt: skip
