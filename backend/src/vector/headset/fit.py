"""Does a head-worn device fit people, and what does it weigh on the neck?"""

from __future__ import annotations

import math
from typing import Any

#: mean and standard deviation in mm: adults, after the ANSUR surveys. Typed from memory: to check.
PEOPLE = {
    "men": {"ipd": (64.0, 3.4), "circumference": (574.0, 16.0), "breadth": (154.0, 5.5),
            "length": (199.0, 7.0)},
    "women": {"ipd": (61.7, 3.6), "circumference": (561.0, 18.0), "breadth": (148.0, 6.0),
              "length": (190.0, 7.5)},
}  # fmt: skip


def share(lo: float, hi: float, mean: float, sd: float) -> float:
    """Share of a normal distribution inside a range."""

    def below(x: float) -> float:
        return 0.5 * math.erfc((mean - x) / sd / math.sqrt(2))

    return max(0.0, below(hi) - below(lo))


def percentile(p: float, mean: float, sd: float) -> float:
    from statistics import NormalDist

    return NormalDist(mean, sd).inv_cdf(p / 100)


def check_fit(
    *,
    ipd_mm: tuple[float, float],
    eyebox_mm: float,
    circumference_mm: tuple[float, float],
    mass_g: float,
    forward_mm: float,
    head_kg: float,
) -> dict[str, Any]:
    """``forward_mm``: centre of mass of the device ahead of the pivot of the head (the joint at the
    top of the neck, about at the ear canal). ``ipd_mm``: range the lens distance can be set to."""
    # each eye may stand half an eyebox off its lens
    lo, hi = ipd_mm[0] - eyebox_mm, ipd_mm[1] + eyebox_mm
    out: dict[str, Any] = {}
    for who, d in PEOPLE.items():
        eyes = share(lo, hi, *d["ipd"])
        band = share(*circumference_mm, *d["circumference"])
        out[who] = {"eyes": eyes, "band": band, "both": eyes * band}
    g = 9.80665
    torque = mass_g / 1000 * g * forward_mm / 1000
    # the head's own centre of mass lies about 20 mm ahead of the same pivot
    own = head_kg * g * 0.020
    return {
        "people": out,
        "ipd_served_mm": [lo, hi],
        "bodies": {who: {k: d[k] for k in ("ipd", "circumference")} for who, d in PEOPLE.items()},
        "torque_nm": torque,
        "head_torque_nm": own,
        "neck_load_ratio": (own + torque) / own,
        "counterweight_g_at_100mm": max(0.0, mass_g * forward_mm / 100),
    }


# ---- surroundings


def heat_index(t_c: float, rh: float) -> float:
    """Rothfusz regression of the US National Weather Service, °C; below 27 °C a simple mean."""
    t = t_c * 9 / 5 + 32
    simple = 0.5 * (t + 61 + (t - 68) * 1.2 + rh * 0.094)
    if (simple + t) / 2 < 80:
        return (simple - 32) * 5 / 9
    h = (
        -42.379 + 2.04901523 * t + 10.14333127 * rh - 0.22475541 * t * rh - 6.83783e-3 * t * t
        - 5.481717e-2 * rh * rh + 1.22874e-3 * t * t * rh + 8.5282e-4 * t * rh * rh
        - 1.99e-6 * t * t * rh * rh
    )  # fmt: skip
    if rh < 13 and 80 <= t <= 112:
        h -= (13 - rh) / 4 * math.sqrt((17 - abs(t - 95)) / 17)
    elif rh > 85 and 80 <= t <= 87:
        h += (rh - 85) / 10 * (87 - t) / 5
    return (h - 32) * 5 / 9


#: warning and alarm values: (unit, caution, alarm, low is bad, source)
LEVELS = {
    "heat_index_c": ("°C", 32.0, 41.0, False, "US National Weather Service heat index"),
    "co_ppm": ("ppm", 35.0, 200.0, False, "NIOSH: 35 ppm over 10 h, 200 ppm ceiling"),
    "co2_ppm": ("ppm", 5000.0, 30000.0, False, "NIOSH: 5000 ppm over 10 h, 30 000 ppm for 15 min"),
    "h2s_ppm": ("ppm", 1.0, 10.0, False, "ACGIH 1 ppm over 8 h; NIOSH 10 ppm ceiling"),
    "oxygen_percent": ("%", 20.0, 19.5, True, "OSHA: below 19.5 % is oxygen-deficient"),
    "pm25_ug_m3": ("µg/m³", 15.0, 75.0, False, "WHO 2021: 15 over 24 h; 75 is its first target"),
    "noise_dba": ("dBA", 85.0, 100.0, False, "NIOSH: 85 dBA for 8 h, 100 dBA for 15 min"),
}


def monitor(readings: dict[str, float]) -> list[dict[str, Any]]:
    out = []
    for key, value in readings.items():
        unit, warn, alarm, low, source = LEVELS[key]
        bad, near = (value < alarm, value < warn) if low else (value >= alarm, value >= warn)
        state = "alarm" if bad else "caution" if near else "ok"
        row = {"key": key, "value": value, "unit": unit, "caution": warn, "alarm": alarm}
        out.append({**row, "state": state, "source": source})
    return out
