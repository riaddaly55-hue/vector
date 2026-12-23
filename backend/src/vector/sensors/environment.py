"""Environmental sensors: temperature, humidity, pressure, gas and particulates."""

from __future__ import annotations

import itertools
import math

import numpy as np
from numpy.typing import NDArray

type Arr = NDArray[np.float64]

# ---- temperature

#: IEC 60751 platinum
PT_A, PT_B, PT_C = 3.9083e-3, -5.775e-7, -4.183e-12


def rtd_ohm(t_c: float, r0: float = 100.0) -> float:
    c = PT_C if t_c < 0 else 0.0
    return r0 * (1 + PT_A * t_c + PT_B * t_c**2 + c * (t_c - 100) * t_c**3)


def rtd_celsius(ohm: float, r0: float = 100.0) -> float:
    t = (ohm / r0 - 1) / PT_A
    for _ in range(50):
        h = 1e-3
        slope = (rtd_ohm(t + h, r0) - rtd_ohm(t - h, r0)) / (2 * h)
        t -= (rtd_ohm(t, r0) - ohm) / slope
    return t


def rtd_tolerance(t_c: float, grade: str = "B") -> float:
    """Permitted error in K for resistors and thermometers (IEC 60751)."""
    a, b = {"AA": (0.1, 0.0017), "A": (0.15, 0.002), "B": (0.3, 0.005), "C": (0.6, 0.01)}[grade]
    return a + b * abs(t_c)


def steinhart(ohm: Arr, t_c: Arr) -> tuple[Arr, float]:
    """Steinhart-Hart coefficients from three or more points and the largest residual in K."""
    x = np.log(np.asarray(ohm, float))
    m = np.stack([np.ones_like(x), x, x**3], 1)
    y = 1 / (np.asarray(t_c, float) + 273.15)
    scale = np.linalg.norm(m, axis=0)
    c = np.linalg.lstsq(m / scale, y, rcond=None)[0] / scale
    return c, float(np.max(np.abs(1 / (m @ c) - 1 / y)))


def steinhart_celsius(ohm: float, c: Arr) -> float:
    x = math.log(ohm)
    return float(1 / (c[0] + c[1] * x + c[2] * x**3) - 273.15)


def beta_ohm(t_c: float, r25: float, beta: float) -> float:
    return r25 * math.exp(beta * (1 / (t_c + 273.15) - 1 / 298.15))


#: type K, 0 to 1372 °C, ITS-90 (NIST Monograph 175): mV as a polynomial and one exponential
_K = (
    -1.7600413686e-2,
    3.8921204975e-2,
    1.8558770032e-5,
    -9.9457592874e-8,
    3.1840945719e-10,
    -5.6072844889e-13,
    5.6075059059e-16,
    -3.2020720003e-19,
    9.7151147152e-23,
    -1.2104721275e-26,
)
_KE = (1.185976e-1, -1.183432e-4, 1.269686e2)


def type_k_mv(t_c: float) -> float:
    if not 0 <= t_c <= 1372:
        raise ValueError("the type K polynomial covers 0 to 1372 °C")
    return sum(c * t_c**i for i, c in enumerate(_K)) + _KE[0] * math.exp(
        _KE[1] * (t_c - _KE[2]) ** 2
    )


def type_k_celsius(mv: float) -> float:
    lo, hi = 0.0, 1372.0
    if not type_k_mv(lo) <= mv <= type_k_mv(hi):
        raise ValueError("outside the type K range of 0 to 1372 °C")
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if type_k_mv(mid) < mv else (lo, mid)
    return (lo + hi) / 2


# ---- humidity


def saturation_hpa(t_c: float) -> float:
    """Magnus formula over water (Sonntag 1990), −45 to 60 °C."""
    return 6.112 * math.exp(17.62 * t_c / (243.12 + t_c))


def dew_point(t_c: float, rh: float) -> float:
    g = math.log(rh / 100) + 17.62 * t_c / (243.12 + t_c)
    return 243.12 * g / (17.62 - g)


def absolute_humidity(t_c: float, rh: float) -> float:
    """g/m³ of water vapour."""
    return 216.68 * rh / 100 * saturation_hpa(t_c) / (273.15 + t_c)


def rh_shift(t_c: float, rh: float, warmer_k: float) -> float:
    """What a sensor reads when its own board is warmer than the air."""
    return rh * saturation_hpa(t_c) / saturation_hpa(t_c + warmer_k)


# ---- pressure


def altitude(hpa: float, sea_hpa: float = 1013.25) -> float:
    """International standard atmosphere, up to 11 km."""
    return float(44330.77 * (1 - (hpa / sea_hpa) ** 0.190263))


def pressure_at(alt_m: float, sea_hpa: float = 1013.25) -> float:
    return float(sea_hpa * (1 - alt_m / 44330.77) ** (1 / 0.190263))


def altitude_noise(noise_pa: float, hpa: float = 1013.25) -> float:
    """Metres of altitude noise that belong to a pressure noise."""
    h = 0.01
    return abs(altitude(hpa + h) - altitude(hpa - h)) / (2 * h) * noise_pa / 100


# ---- gas


def mos_fit(ppm: Arr, ratio: Arr) -> tuple[float, float, float]:
    """Metal-oxide sensor: Rs/R0 = a·ppm^b on log axes; gives a, b and R²."""
    x, y = np.log10(np.asarray(ppm, float)), np.log10(np.asarray(ratio, float))
    b, a = np.polyfit(x, y, 1)
    left = np.sum((y - (a + b * x)) ** 2)
    total = np.sum((y - y.mean()) ** 2)
    return float(10**a), float(b), float(1 - left / total) if total > 0 else 1.0


def mos_ppm(ratio: float, a: float, b: float) -> float:
    return float((ratio / a) ** (1 / b))


def ndir_signal(ppm: float, path_mm: float, per_ppm_m: float, span: float = 1.0) -> float:
    """Share of light an infrared gas cell absorbs: span·(1 − exp(−αcL)) (Beer-Lambert)."""
    return span * -math.expm1(-per_ppm_m * ppm * path_mm / 1000)


def ppm_from_mg(mg_m3: float, molar_g: float, t_c: float = 25.0, hpa: float = 1013.25) -> float:
    return mg_m3 * 8.314462618 * (t_c + 273.15) / (molar_g * hpa * 100) * 1e3


# ---- particulates


def particle_mass(
    counts_cm3: list[float], edges_um: list[float], density: float = 1.65
) -> list[float]:
    """µg/m³ of each size bin of an optical counter: spheres of the geometric mean diameter."""
    if len(edges_um) != len(counts_cm3) + 1 or any(b <= a for a, b in itertools.pairwise(edges_um)):
        raise ValueError("a counter with n bins needs n+1 rising edges")
    out = []
    for n, lo, hi in zip(counts_cm3, edges_um[:-1], edges_um[1:], strict=True):
        d = math.sqrt(lo * hi)
        out.append(n * math.pi / 6 * d**3 * density)
    return out


def count_error(counts_cm3: float, flow_l_min: float, seconds: float) -> float:
    """Relative error of a particle count (Poisson)."""
    n = counts_cm3 * flow_l_min * 1000 / 60 * seconds
    return 1 / math.sqrt(n) if n > 0 else math.inf


def coincidence(counts_cm3: float, flow_l_min: float, transit_us: float) -> float:
    """Share of particles lost because two are in the beam at once."""
    return -math.expm1(-counts_cm3 * flow_l_min * 1000 / 60 * transit_us * 1e-6)
