"""Cooling of LEDs: a vertical plate-fin heat sink in still air, and the chain to the junction."""

from __future__ import annotations

import math
from typing import Any

from vector.lighting.leds import Led, Point, at

SIGMA = 5.670374e-8


def air(t_c: float) -> tuple[float, float, float]:
    """Conductivity W/(m K), kinematic viscosity m²/s, Prandtl number of dry air at 1 atm."""
    t = t_c + 273.15
    mu = 1.458e-6 * t**1.5 / (t + 110.4)  # Sutherland
    k = 2.64638e-3 * t**1.5 / (t + 245.4 * 10 ** (-12 / t))
    rho = 101325 / (287.05 * t)
    cp = 1006.0
    return k, mu / rho, mu * cp / k


def gap_h(rise: float, ambient_c: float, gap_m: float, height_m: float) -> float:
    """Heat transfer between vertical plates (Bar-Cohen and Rohsenow 1984, equal temperatures)."""
    if rise <= 0:
        return 0.0
    k, nu, pr = air(ambient_c + rise / 2)
    ra = 9.80665 * rise / (ambient_c + rise / 2 + 273.15) * gap_m**3 / nu**2 * pr
    el = ra * gap_m / height_m
    return float((576 / el**2 + 2.873 / math.sqrt(el)) ** -0.5 * k / gap_m)


def flat_h(rise: float, ambient_c: float, height_m: float) -> float:
    """Vertical plate (Churchill and Chu 1975, laminar and turbulent)."""
    if rise <= 0:
        return 0.0
    k, nu, pr = air(ambient_c + rise / 2)
    ra = 9.80665 * rise / (ambient_c + rise / 2 + 273.15) * height_m**3 / nu**2 * pr
    n = (0.825 + 0.387 * ra ** (1 / 6) / (1 + (0.492 / pr) ** (9 / 16)) ** (8 / 27)) ** 2
    return float(n * k / height_m)


def best_gap(rise: float, ambient_c: float, height_m: float) -> float:
    """Gap with the most heat per volume: 2.714 (height / P)^(1/4), P = Ra/s⁴·s (Bar-Cohen)."""
    _, nu, pr = air(ambient_c + rise / 2)
    p = 9.80665 * rise / (ambient_c + rise / 2 + 273.15) * pr / nu**2
    return float(2.714 * (height_m / p) ** 0.25)


def sink_heat(
    rise: float, ambient_c: float, width: float, height: float, base: float, fin: float,
    thick: float, count: int, k: float, emissivity: float,
) -> dict[str, float]:  # fmt: skip
    """Watts a plate-fin sink gives off at ``rise`` kelvin above the air; lengths in metres.
    The LED side counts as covered."""
    gap = (width - count * thick) / (count - 1) if count > 1 else 0.0
    t1, t0 = ambient_c + rise + 273.15, ambient_c + 273.15
    outer = flat_h(rise, ambient_c, height)
    if count < 2 or fin <= 0:
        conv = outer * (width * height + 2 * base * height) * rise
        rad = emissivity * SIGMA * (width * height + 2 * base * (height + width)) * (t1**4 - t0**4)
        return {"watt": conv + rad, "convection_w": conv, "radiation_w": rad, "fin_share": 1.0,
                "gap_mm": 0.0, "h": outer}  # fmt: skip
    h = gap_h(rise, ambient_c, gap, height)
    m = math.sqrt(2 * h / (k * thick)) if h else 0.0
    length = fin + thick / 2
    share = math.tanh(m * length) / (m * length) if m else 1.0
    inside = (count - 1) * (gap + 2 * fin * share) * height * h
    outside = (2 * fin * share * height + 2 * base * height) * outer
    conv = (inside + outside) * rise
    # the gaps are deep: the sink radiates like the box around it
    box = width * height + 2 * (base + fin) * (height + width)
    rad = emissivity * SIGMA * box * (t1**4 - t0**4)
    return {"watt": conv + rad, "convection_w": conv, "radiation_w": rad, "fin_share": share,
            "gap_mm": gap * 1000, "h": h}  # fmt: skip


def sink_rise(watt: float, ambient_c: float, **sink: Any) -> tuple[float, dict[str, float]]:
    """How warm the sink gets with this heat."""
    lo, hi = 0.0, 1.0
    while sink_heat(hi, ambient_c, **sink)["watt"] < watt:
        hi *= 2
        if hi > 600:
            raise ValueError("the heat sink is far too small for this heat")
    for _ in range(80):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if sink_heat(mid, ambient_c, **sink)["watt"] < watt else (lo, mid)
    return hi, sink_heat(hi, ambient_c, **sink)


def chain(
    x: Led, count: int, amp: float, ambient_c: float, board: float, paste: float,
    sink: dict[str, Any],
) -> dict[str, Any]:  # fmt: skip
    """Junction, board and sink temperature: heat, light and voltage depend on the temperature.
    ``board``: K/W per LED from its solder point to the sink side; ``paste``: K/W for all."""
    tj = ambient_c + 20
    p: Point = at(x, amp, tj)
    rise = 0.0
    s: dict[str, float] = {}
    for _ in range(200):
        p = at(x, amp, min(tj, 300))
        heat = count * p.heat_w
        rise, s = sink_rise(heat, ambient_c, **sink)
        ts = ambient_c + rise
        tb = ts + heat * paste
        tc = tb + p.heat_w * board
        new = tc + p.heat_w * x.rth
        if abs(new - tj) < 1e-4:
            break
        tj = 0.5 * (tj + new)
    if tj > 250:
        raise ValueError(f"the junction would reach {tj:.0f} °C: more cooling or less current")
    return {
        "point": p, "heat_w": count * p.heat_w, "junction_c": tj, "solder_c": tc, "board_c": tb,
        "sink_c": ts, "ambient_c": ambient_c, "sink": s, "sink_k_per_w": rise / (count * p.heat_w),
    }  # fmt: skip
