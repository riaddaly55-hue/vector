"""Infrared sensors: blackbody band radiance, NETD scaling, spot size and detection ranges."""

from __future__ import annotations

import math

import numpy as np
from numpy.typing import NDArray

type Arr = NDArray[np.float64]
H, C0, KB = 6.62607015e-34, 299792458.0, 1.380649e-23
SIGMA = 5.670374419e-8


def _bernoulli(x: Arr) -> Arr:
    """Integral of t³/(eᵗ−1) from x to infinity (series, Chang & Rhee 1984)."""
    n = np.arange(1, 200)[:, None]
    x = np.maximum(np.atleast_1d(np.asarray(x, float)), 1e-3)
    out: Arr = np.sum(np.exp(-n * x) * (x**3 / n + 3 * x**2 / n**2 + 6 * x / n**3 + 6 / n**4), 0)
    return out


def band_exitance(t_k: Arr | float, lo_um: float, hi_um: float) -> Arr:
    """W/m² that a blackbody emits between two wavelengths."""
    t = np.atleast_1d(np.asarray(t_k, float))
    c2 = H * C0 / KB
    k = 2 * math.pi * KB**4 / (H**3 * C0**2) * t**4
    out: Arr = k * (_bernoulli(c2 / (hi_um * 1e-6 * t)) - _bernoulli(c2 / (lo_um * 1e-6 * t)))
    return out


def contrast(t_k: float, lo_um: float, hi_um: float) -> float:
    """dM/dT of the band, W/m²K: what a small temperature difference is worth."""
    h = 0.05
    a = band_exitance(np.array([t_k - h, t_k + h]), lo_um, hi_um)
    return float((a[1] - a[0]) / (2 * h))


def netd_at(
    netd_mk: float,
    *,
    f_ref: float,
    f: float,
    t_ref_k: float = 300.0,
    t_k: float = 300.0,
    band: tuple[float, float] = (8.0, 14.0),
    frames: int = 1,
    transmission: float = 1.0,
) -> float:
    """NETD in other conditions: grows with F², falls with scene temperature, optics
    transmission and the root of the number of averaged frames (uncorrelated noise only)."""
    warm = contrast(t_ref_k, *band) / contrast(t_k, *band)
    return netd_mk * (f / f_ref) ** 2 * warm / transmission / math.sqrt(frames)


def apparent(
    t_obj_k: float,
    emissivity: float,
    t_around_k: float,
    band: tuple[float, float],
    air: float = 1.0,
    t_air_k: float = 293.15,
) -> float:
    """Temperature a sensor set to emissivity 1 would show."""
    m = band_exitance(np.array([t_obj_k, t_around_k, t_air_k]), *band)
    seen = air * (emissivity * m[0] + (1 - emissivity) * m[1]) + (1 - air) * m[2]
    lo, hi = 100.0, 5000.0
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if float(band_exitance(mid, *band)[0]) < seen else (lo, mid)
    return (lo + hi) / 2


def pixels_on(size_m: float, distance_m: float, ifov_mrad: float) -> float:
    return size_m / (distance_m * ifov_mrad / 1000)


#: line pairs across the smaller target size for a 50 % chance (Johnson 1958); two pixels each
JOHNSON = {"detection": 1.0, "recognition": 4.0, "identification": 6.4}


def johnson_ranges(size_m: float, ifov_mrad: float) -> dict[str, float]:
    return {k: size_m / (2 * n * ifov_mrad / 1000) for k, n in JOHNSON.items()}


def johnson_probability(size_m: float, distance_m: float, ifov_mrad: float, task: str) -> float:
    """Target transfer probability function."""
    r = pixels_on(size_m, distance_m, ifov_mrad) / 2 / JOHNSON[task]
    e = 2.7 + 0.7 * r
    return float(r**e / (1 + r**e))
