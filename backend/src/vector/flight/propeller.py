"""Blade-element momentum theory (BEMT) for propellers.

The element equations follow the robust single-unknown form of Ning (2014, "A simple solution
method for the blade element momentum equations with guaranteed convergence", Wind Energy
17:1327), written in the propeller convention: axial inflow Vx(1 + a), tangential Ωr(1 - a').
With k = σ'cn / (4F sin²φ) and k' = σ'ct / (4F sinφ cosφ), the residual

    R(φ) = sinφ (1 - k) - (Vx / Vy) cosφ (1 + k')

has one root in (0, π/2) for a working propeller, and stays defined at Vx = 0 (hover), where
it reduces to the classic σ'cn = 4F sin²φ. Prandtl tip and hub losses. Coefficients use the
UIUC propeller-database convention: J = V/(nD), CT = T/(ρn²D⁴), CP = P/(ρn³D⁵), η = J·CT/CP.

The airfoil model is a generic low-Reynolds cambered section (lift slope, zero-lift angle,
Reynolds-dependent drag and stall, flat-plate post-stall). There is one section per propeller
family; nothing is tuned per propeller. The section parameters are effective values fitted to
UIUC wind-tunnel data on training propellers and checked on held-out ones (docs/flight.md).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field

AIR_RHO = 1.225  # kg/m³, ISA sea level
AIR_MU = 1.81e-5  # Pa·s


@dataclass(frozen=True)
class Airfoil:
    """A generic thin cambered low-Reynolds section (lift and drag as functions of α and Re)."""

    cl_alpha: float = 5.7  # per rad (2D, low Reynolds, below thin-airfoil 2π)
    alpha0_deg: float = -3.0  # zero-lift angle (camber)
    cl_max_1e5: float = 1.15  # maximum lift at Re = 1e5
    cd_min_1e5: float = 0.019  # minimum drag at Re = 1e5
    cd_re_exp: float = -0.4  # cd_min ∝ Re^exp (laminar-bubble range)
    k_cd: float = 0.018  # drag rise with (cl - cl_cdmin)²
    cl_cdmin: float = 0.45
    alpha0_re_deg: float = 0.0  # change of the zero-lift angle per e-fold of Re, from 6e4

    def coefficients(self, alpha: float, re: float) -> tuple[float, float]:
        re = max(re, 1e4)
        cl_max = self.cl_max_1e5 * (re / 1e5) ** 0.1
        cd_min = self.cd_min_1e5 * (re / 1e5) ** self.cd_re_exp
        # lift grows with Reynolds number as the laminar separation bubble shrinks
        re_f = math.log(min(max(re, 2e4), 3e5) / 6e4)
        a0 = math.radians(self.alpha0_deg + self.alpha0_re_deg * re_f)
        cl_lin = self.cl_alpha * (alpha - a0)
        # flat plate beyond stall
        cl_fp = 2.0 * math.sin(alpha) * math.cos(alpha)
        cd_fp = 2.0 * math.sin(alpha) ** 2 + cd_min
        if -0.6 * cl_max <= cl_lin <= cl_max:
            cl = cl_lin
            cd = cd_min + self.k_cd * (cl - self.cl_cdmin) ** 2
            return cl, cd
        # stalled: blend from the stall value toward the flat plate over 10°
        a_st = a0 + (cl_max if cl_lin > 0 else -0.6 * cl_max) / self.cl_alpha
        w = min(1.0, abs(alpha - a_st) / math.radians(10.0))
        cl_st = cl_max if cl_lin > 0 else -0.6 * cl_max
        cd_st = cd_min + self.k_cd * (cl_st - self.cl_cdmin) ** 2
        return (1 - w) * cl_st + w * cl_fp, (1 - w) * cd_st + w * max(cd_fp, cd_st)


AIRFOILS: dict[str, Airfoil] = {
    # scripts/fit_propeller_sections.py on APC Thin Electric 9x6, 10x5, 11x7, 11x10 and 14x12
    "thin_electric": Airfoil(5.9707, -2.928, 1.751, 0.0236, -0.4, 0.0815, alpha0_re_deg=-1.9189),
    # the same on APC Slow Flyer 9x4.7, 10x7, 11x3.8 and 11x7
    "slow_flyer": Airfoil(5.7499, -5.3102, 2.2, 0.0186, -0.4, 0.0875, alpha0_re_deg=-1.5238),
}

FAMILY_NOTE = {
    "thin_electric": "BEMT with a section fitted to UIUC data for APC Thin Electric propellers. "
    "On six held-out propellers (9-11 in and 17x12, 2000-6900 rpm) with their measured blades "
    "the mean errors of thrust and power are 1-10 % per propeller and 11 % in the worst run. "
    "The 19x12 is off by about 24 %",
    "slow_flyer": "BEMT with a section fitted to UIUC data for APC Slow Flyer propellers. On "
    "three held-out propellers static thrust and power are within 4-8 %, but forward flight is "
    "off by 23-32 %: use it for hover only",
}


@dataclass(frozen=True)
class Propeller:
    """Blade geometry in UIUC form: r/R stations with chord c/R and twist β (degrees)."""

    diameter_m: float
    blades: int
    r_R: Sequence[float]
    c_R: Sequence[float]
    beta_deg: Sequence[float]
    hub_r_R: float = 0.12
    airfoil: Airfoil = field(default_factory=Airfoil)

    @property
    def radius(self) -> float:
        return self.diameter_m / 2


# typical chord distributions c/R (APC 10x7 E and 10x7 SF, UIUC propeller database)
_R = [
    0.15,
    0.2,
    0.25,
    0.3,
    0.35,
    0.4,
    0.45,
    0.5,
    0.55,
    0.6,
    0.65,
    0.7,
    0.75,
    0.8,
    0.85,
    0.9,
    0.95,
    1.0,
]
_CHORD = {
    "thin_electric": [
        0.138,
        0.154,
        0.175,
        0.190,
        0.198,
        0.202,
        0.200,
        0.195,
        0.186,
        0.174,
        0.161,
        0.145,
        0.129,
        0.112,
        0.096,
        0.081,
        0.061,
        0.040,
    ],
    "slow_flyer": [
        0.109,
        0.132,
        0.155,
        0.175,
        0.192,
        0.206,
        0.216,
        0.222,
        0.225,
        0.224,
        0.219,
        0.210,
        0.197,
        0.180,
        0.159,
        0.133,
        0.092,
        0.049,
    ],
}


def generic_propeller(
    diameter_m: float, pitch_m: float, blades: int = 2, family: str = "thin_electric"
) -> Propeller:
    """Constant-pitch twist β = atan(P / 2πr) with the family's typical chord distribution."""
    radius = diameter_m / 2
    beta = [math.degrees(math.atan(pitch_m / (2 * math.pi * x * radius))) for x in _R]
    return Propeller(diameter_m, blades, _R, _CHORD[family], beta, airfoil=AIRFOILS[family])


def _interp(x: float, xs: Sequence[float], ys: Sequence[float]) -> float:
    if x <= xs[0]:
        return ys[0]
    for i in range(1, len(xs)):
        if x <= xs[i]:
            t = (x - xs[i - 1]) / (xs[i] - xs[i - 1])
            return ys[i - 1] + t * (ys[i] - ys[i - 1])
    return ys[-1]


@dataclass(frozen=True)
class Element:
    r: float
    phi: float
    alpha: float
    cl: float
    cd: float
    dT: float  # N per metre of span, all blades
    dQ: float  # N·m per metre


def _element(p: Propeller, r: float, v: float, omega: float, rho: float) -> Element:
    rr = r / p.radius
    c = _interp(rr, p.r_R, p.c_R) * p.radius
    beta = math.radians(_interp(rr, p.r_R, p.beta_deg))
    sigma = p.blades * c / (2 * math.pi * r)
    vy = omega * r
    vx = v

    def loads(phi: float) -> tuple[float, float, float, float, float]:
        alpha = beta - phi
        w_est = math.hypot(vx, vy)
        cl, cd = p.airfoil.coefficients(alpha, rho * w_est * c / AIR_MU)
        cn = cl * math.cos(phi) - cd * math.sin(phi)
        ct = cl * math.sin(phi) + cd * math.cos(phi)
        s, co = math.sin(phi), math.cos(phi)
        ftip = (
            2
            / math.pi
            * math.acos(min(1.0, math.exp(-p.blades / 2 * (p.radius - r) / (r * max(s, 1e-9)))))
        )
        rh = p.hub_r_R * p.radius
        fhub = (
            2
            / math.pi
            * math.acos(min(1.0, math.exp(-p.blades / 2 * (r - rh) / (rh * max(s, 1e-9)))))
        )
        f = max(ftip * fhub, 1e-6)
        k = sigma * cn / (4 * f * s * s)
        kp = sigma * ct / (4 * f * s * co)
        return k, kp, cl, cd, alpha

    def resid(phi: float) -> float:
        k, kp, *_ = loads(phi)
        return math.sin(phi) * (1 - k) - (vx / vy) * math.cos(phi) * (1 + kp)

    from scipy.optimize import brentq  # optional 'numerical' extra: loaded on first use

    lo, hi = 1e-5, math.pi / 2 - 1e-5
    phi = None
    # scan for the first sign change (the propeller-branch root)
    n = 60
    prev_x, prev_r = lo, resid(lo)
    for i in range(1, n + 1):
        x = lo + (hi - lo) * i / n
        rx = resid(x)
        if prev_r == 0:
            phi = prev_x
            break
        if prev_r * rx < 0:
            phi = brentq(resid, prev_x, x, xtol=1e-10)
            break
        prev_x, prev_r = x, rx
    if phi is None:  # no root: element unloaded (windmilling region)
        return Element(r, 0.0, beta, 0.0, 0.0, 0.0, 0.0)
    _k, kp, cl, cd, _alpha = loads(phi)
    # inflow factors; W from the tangential side stays finite in hover
    ap = kp / (1 + kp)
    w = vy * (1 - ap) / math.cos(phi)
    cn = cl * math.cos(phi) - cd * math.sin(phi)
    ct = cl * math.sin(phi) + cd * math.cos(phi)
    q = 0.5 * rho * w * w * c * p.blades
    return Element(r, phi, beta - phi, cl, cd, q * cn, q * ct * r)


@dataclass(frozen=True)
class Performance:
    J: float
    CT: float
    CP: float
    eta: float
    thrust_n: float
    torque_nm: float
    power_w: float
    rpm: float
    v_ms: float


def analyze(
    p: Propeller, rpm: float, v: float = 0.0, rho: float = AIR_RHO, n_el: int = 40
) -> Performance:
    """Thrust, torque and power at one operating point."""

    if rpm <= 0 or p.diameter_m <= 0:
        raise ValueError("rpm and diameter must be positive")
    n = rpm / 60
    omega = 2 * math.pi * n
    r0 = p.hub_r_R * p.radius
    dr = (p.radius - r0) / n_el
    t = q = 0.0
    for i in range(n_el):
        r = r0 + (i + 0.5) * dr
        e = _element(p, r, v, omega, rho)
        t += e.dT * dr
        q += e.dQ * dr
    d = p.diameter_m
    ct = t / (rho * n * n * d**4)
    power = q * omega
    cp = power / (rho * n**3 * d**5)
    j = v / (n * d)
    eta = j * ct / cp if cp > 0 and ct > 0 else 0.0
    return Performance(j, ct, cp, eta, t, q, power, rpm, v)


def sweep(
    p: Propeller, rpm: float, j_values: Sequence[float], rho: float = AIR_RHO
) -> list[Performance]:
    """A UIUC-style advance-ratio sweep at constant rpm."""
    n = rpm / 60
    return [analyze(p, rpm, j * n * p.diameter_m, rho) for j in j_values]
