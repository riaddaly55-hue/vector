"""Batteries, wires and power budgets.

Cells are typical ones of their size, typed in from general knowledge, not a maker's data. A pack
is a cell with a voltage that depends on its charge and an inner resistance; heat goes to one
temperature of the whole pack."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np

from vector.kernel import budget as clock

#: open-circuit voltage over the state of charge 0, 0.05, 0.1, 0.2 … 1
_SOC = np.array([0, 0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0])
_OCV = {
    "nmc": np.array([3.00, 3.30, 3.42, 3.53, 3.60, 3.65, 3.71, 3.80, 3.90, 4.00, 4.08, 4.20]),
    "lfp": np.array([2.50, 3.00, 3.16, 3.22, 3.26, 3.29, 3.30, 3.31, 3.33, 3.34, 3.35, 3.50]),
}


@dataclass(frozen=True)
class Cell:
    key: str
    name: str
    kind: str
    ah: float
    ohm: float
    max_a: float  # continuous
    charge_a: float
    kg: float
    low_v: float
    high_v: float
    cycles: int  # to 80 % at full use

    def ocv(self, soc: float) -> float:
        return float(np.interp(soc, _SOC, _OCV[self.kind]))

    @property
    def nominal_v(self) -> float:
        return float(np.trapezoid(_OCV[self.kind], _SOC))


CELLS = (
    Cell("energy_18650", "18650, high energy", "nmc", 3.4, 0.040, 8, 1.7, 0.048, 2.8, 4.2, 400),
    Cell("power_18650", "18650, high current", "nmc", 2.5, 0.020, 20, 2.5, 0.046, 2.8, 4.2, 300),
    Cell("energy_21700", "21700, high energy", "nmc", 5.0, 0.025, 10, 2.5, 0.069, 2.8, 4.2, 500),
    Cell("power_21700", "21700, high current", "nmc", 4.0, 0.013, 35, 4.0, 0.070, 2.8, 4.2, 300),
    Cell("lfp_26650", "26650, iron phosphate", "lfp", 3.3, 0.012, 20, 3.3, 0.085, 2.5, 3.6, 2000),
)
BY_KEY = {c.key: c for c in CELLS}
#: holders, straps, protection board and case on top of the cells (typical share of the cell mass)
PACKING = 0.30
C_CELL = 1000.0  # J/kg·K


def run(
    cell: Cell,
    s: int,
    p: int,
    watts: float,
    *,
    ambient_c: float = 25.0,
    w_per_k: float | None = None,
    most_h: float = 200.0,
) -> dict[str, Any]:
    """Constant power until a cell reaches its lowest voltage."""
    n = s * p
    mass = n * cell.kg
    # still air on the outside of a compact pack (surface grows with the 2/3 power)
    out = w_per_k if w_per_k is not None else 8.0 * 6 * (n * cell.kg / 2000.0) ** (2 / 3)
    ah, r = cell.ah * p, cell.ohm * s / p
    q, temp, t = ah, ambient_c, 0.0
    guess = ah * cell.nominal_v * s / max(watts, 1e-9)
    dt = min(guess, most_h) / 600
    rows: list[tuple[float, float, float, float, float]] = []
    wh = lost = 0.0
    why = "time"
    while t <= most_h:
        clock.check()
        v0 = cell.ocv(q / ah) * s
        root = v0 * v0 - 4 * r * watts
        if root < 0:
            why = "power"  # more than the pack can give at all
            break
        i = 2 * watts / (v0 + math.sqrt(root))
        v = v0 - i * r
        if v < cell.low_v * s or q <= 0:
            why = "empty"
            break
        rows.append((t, v, i, 100 * q / ah, temp))
        heat = i * i * r
        temp += (heat - out * (temp - ambient_c)) * dt * 3600 / (mass * C_CELL)
        q -= i * dt
        wh += watts * dt
        lost += heat * dt
        t += dt
    keep = rows[:: max(1, len(rows) // 200)]
    return {
        "hours": t if rows else 0.0,
        "wh_out": wh,
        "wh_lost": lost,
        "ended": why,
        "t": [x[0] for x in keep],
        "v": [x[1] for x in keep],
        "a": [x[2] for x in keep],
        "soc": [x[3] for x in keep],
        "temp": [x[4] for x in keep],
        "amp_most": max((x[2] for x in rows), default=0.0),
        "temp_end": rows[-1][4] if rows else ambient_c,
    }


def pack(
    volts: float,
    watts: float,
    peak_watts: float,
    hours: float,
    *,
    cell: Cell,
    reserve: float = 0.2,
    ambient_c: float = 25.0,
    window: tuple[float, float] | None = None,
) -> dict[str, Any]:
    """Smallest pack of this cell that runs ``hours`` at ``watts`` with a reserve and stands the
    peak when it is nearly empty."""
    s = max(1, round(volts / cell.nominal_v))
    if window and not (s * cell.low_v >= window[0] and s * cell.high_v <= window[1]):
        fit = [
            k for k in range(1, 200) if k * cell.low_v >= window[0] and k * cell.high_v <= window[1]
        ]
        if not fit:
            raise ValueError(
                f"no number of {cell.name} cells in a row stays between "
                f"{window[0]:g} and {window[1]:g} V from empty to full"
            )
        s = min(fit, key=lambda k: abs(k - s))
    need = hours / (1 - reserve)

    def good(p: int) -> bool:
        if run(cell, s, p, watts, ambient_c=ambient_c)["hours"] < need:
            return False
        i = _peak(cell, s, p, peak_watts, reserve)
        return i is not None and i <= cell.max_a * p

    hi = 1
    while not good(hi):
        hi *= 2
        if hi > 4096:
            raise ValueError("no pack of up to 4096 cells side by side does this")
    lo = hi // 2
    while hi - lo > 1:
        mid = (lo + hi) // 2
        lo, hi = (lo, mid) if good(mid) else (mid, hi)
    p = hi
    r = run(cell, s, p, watts, ambient_c=ambient_c)
    amp = _peak(cell, s, p, peak_watts, reserve) or 0.0
    cells_kg = s * p * cell.kg
    return {
        "cell": cell.key,
        "cell_name": cell.name,
        "series": s,
        "parallel": p,
        "cells": s * p,
        "volts": s * cell.nominal_v,
        "volts_empty": s * cell.low_v,
        "volts_full": s * cell.high_v,
        "ah": p * cell.ah,
        "wh": s * p * cell.ah * cell.nominal_v,
        "kg": cells_kg * (1 + PACKING),
        "cells_kg": cells_kg,
        "milliohm": 1000 * cell.ohm * s / p,
        "hours": r["hours"],
        "hours_with_reserve": r["hours"] * (1 - reserve),
        "peak_a": amp,
        "peak_allowed_a": cell.max_a * p,
        "charge_a": cell.charge_a * p,
        "cycles": cell.cycles,
        "course": r,
        "protection": protection(cell, s, p, amp),
    }


def _peak(cell: Cell, s: int, p: int, watts: float, soc: float) -> float | None:
    """Current at the peak power with only the reserve left, or None when the voltage falls below
    its limit."""
    v0, r = cell.ocv(soc) * s, cell.ohm * s / p
    root = v0 * v0 - 4 * r * watts
    if root < 0:
        return None
    i = 2 * watts / (v0 + math.sqrt(root))
    return i if v0 - i * r >= cell.low_v * s else None


def protection(cell: Cell, s: int, p: int, peak_a: float) -> list[dict[str, Any]]:
    """What the protection board must watch, with typical limits of the chemistry."""
    nmc = cell.kind == "nmc"
    return [
        {
            "what": "cell voltage, highest",
            "limit": cell.high_v + 0.05,
            "unit": "V",
            "does": "stops charging",
        },
        {
            "what": "cell voltage, lowest",
            "limit": cell.low_v,
            "unit": "V",
            "does": "opens the output",
        },
        {
            "what": "current",
            "limit": min(cell.max_a * p, max(1.25 * peak_a, 1.0)),
            "unit": "A",
            "does": "opens the output after 1 s; a short circuit in under 1 ms",
        },
        {
            "what": "temperature when discharging",
            "limit": 60.0,
            "unit": "°C",
            "does": "opens the output",
        },
        {
            "what": "temperature when charging",
            "limit": 45.0,
            "unit": "°C",
            "does": "stops charging; also below 0 °C",
        },
        {
            "what": "difference between cells",
            "limit": 0.03 if nmc else 0.05,
            "unit": "V",
            "does": f"balances the {s} groups while charging",
        },
    ]


# ---- wires

RHO_CU, ALPHA_CU = 1.724e-8, 0.00393
SIZES = (0.14, 0.25, 0.34, 0.5, 0.75, 1.0, 1.5, 2.5, 4.0, 6.0, 10.0, 16.0, 25.0, 35.0, 50.0)
FUSES = (0.5, 1, 2, 3, 4, 5, 7.5, 10, 15, 20, 25, 30, 40, 50, 60, 80, 100, 125, 150, 200, 250)


def heat_of_wire(mm2: float, amps: float, ambient_c: float) -> float:
    """Temperature of one insulated copper wire in still air (own heat balance, 0.6 mm
    insulation, 12 W/m²K at its outside, insulation 0.17 W/mK)."""
    d = 2 * math.sqrt(mm2 * 1.15 / math.pi) / 1000  # strands leave gaps
    outer = d + 0.0012
    k = 1 / (1 / (12 * math.pi * outer) + math.log(outer / d) / (2 * math.pi * 0.17))  # W/mK
    a = amps * amps * RHO_CU / (mm2 * 1e-6)
    left = k - a * ALPHA_CU
    if left <= 0:
        return math.inf
    return ambient_c + a * (1 + ALPHA_CU * (ambient_c - 20)) / left


def wire(
    amps: float,
    volts: float,
    metres: float,
    *,
    drop_pct: float = 3.0,
    ambient_c: float = 25.0,
    most_c: float = 70.0,
) -> dict[str, Any]:
    """Thinnest wire that stays cool and loses little voltage (there and back)."""
    for a in SIZES:
        temp = heat_of_wire(a, amps, ambient_c)
        if temp > most_c:
            continue
        ohm = 2 * metres * RHO_CU / (a * 1e-6) * (1 + ALPHA_CU * (temp - 20))
        if 100 * ohm * amps / volts > drop_pct:
            continue
        fuse = next((f for f in FUSES if f >= 1.25 * amps), None)
        safe = fuse is not None and heat_of_wire(a, fuse, ambient_c) <= most_c + 40
        if not safe:
            continue  # the fuse would let the wire burn
        return {
            "mm2": a,
            "temp_c": temp,
            "drop_v": ohm * amps,
            "drop_pct": 100 * ohm * amps / volts,
            "loss_w": ohm * amps * amps,
            "fuse_a": fuse,
            "kg": 2 * metres * a * 1e-6 * 8960,
        }
    raise ValueError("no wire up to 50 mm² does this: raise the voltage or shorten the way")


def budget(loads: list[dict[str, float | str]]) -> dict[str, Any]:
    """Mean and greatest power from the battery; each load: watts, share of the time, peak watts,
    efficiency of its converter."""
    rows, mean, idle = [], 0.0, 0.0
    peaks = []
    for x in loads:
        e = float(x["efficiency"])
        m = float(x["watts"]) * float(x["share"]) / e
        top = max(float(x["peak_watts"]), float(x["watts"])) / e
        rows.append({"name": x["name"], "mean_w": m, "peak_w": top, "loss_w": m * (1 - e)})
        mean += m
        peaks.append(top)
        idle += m * (1 - e)
    return {"rows": rows, "mean_w": mean, "peak_w": sum(peaks), "converter_loss_w": idle}
