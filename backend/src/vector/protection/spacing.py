"""Spacing of live parts after IEC 60664-1 and strength of solid insulation."""

from __future__ import annotations

import itertools
import math
from collections.abc import Sequence
from typing import Any

import numpy as np

# The tables were typed from memory of IEC 60664-1 (F.1, F.2, F.5, A.2) and must be compared with
# the current edition before a design is released.

#: rated impulse voltage, V, by line-to-neutral voltage and overvoltage category I to IV
IMPULSE = [(50, (330, 500, 800, 1500)), (100, (500, 800, 1500, 2500)),
           (150, (800, 1500, 2500, 4000)), (300, (1500, 2500, 4000, 6000)),
           (600, (2500, 4000, 6000, 8000)), (1000, (4000, 6000, 8000, 12000))]  # fmt: skip
STEPS = [330, 500, 800, 1500, 2500, 4000, 6000, 8000, 12000]
#: clearance, mm, inhomogeneous field, to 2000 m
CLEAR = [(330, 0.01), (400, 0.02), (500, 0.04), (600, 0.06), (800, 0.10), (1000, 0.15),
         (1200, 0.25), (1500, 0.5), (2000, 1.0), (2500, 1.5), (3000, 2.0), (4000, 3.0),
         (5000, 4.0), (6000, 5.5), (8000, 8.0), (10000, 11.0), (12000, 14.0), (15000, 18.0),
         (20000, 25.0)]  # fmt: skip
LEAST = {1: 0.0, 2: 0.2, 3: 0.8}
#: creepage, mm: V rms, degree 1, degree 2 groups I II III, degree 3 groups I II III
CREEP = [
    (10, 0.08, 0.4, 0.4, 0.4, 1, 1, 1), (12.5, 0.09, 0.42, 0.42, 0.42, 1.05, 1.05, 1.05),
    (16, 0.1, 0.45, 0.45, 0.45, 1.1, 1.1, 1.1), (20, 0.11, 0.48, 0.48, 0.48, 1.2, 1.2, 1.2),
    (25, 0.125, 0.5, 0.5, 0.5, 1.25, 1.25, 1.25), (32, 0.14, 0.53, 0.53, 0.53, 1.3, 1.3, 1.3),
    (40, 0.16, 0.56, 0.8, 1.1, 1.4, 1.6, 1.8), (50, 0.18, 0.6, 0.85, 1.2, 1.5, 1.7, 1.9),
    (63, 0.2, 0.63, 0.9, 1.25, 1.6, 1.8, 2), (80, 0.22, 0.67, 0.95, 1.3, 1.7, 1.9, 2.1),
    (100, 0.25, 0.71, 1, 1.4, 1.8, 2, 2.2), (125, 0.28, 0.75, 1.05, 1.5, 1.9, 2.1, 2.4),
    (160, 0.32, 0.8, 1.1, 1.6, 2, 2.2, 2.5), (200, 0.42, 1, 1.4, 2, 2.5, 2.8, 3.2),
    (250, 0.56, 1.25, 1.8, 2.5, 3.2, 3.6, 4), (320, 0.75, 1.6, 2.2, 3.2, 4, 4.5, 5),
    (400, 1, 2, 2.8, 4, 5, 5.6, 6.3), (500, 1.3, 2.5, 3.6, 5, 6.3, 7.1, 8),
    (630, 1.8, 3.2, 4.5, 6.3, 8, 9, 10), (800, 2.4, 4, 5.6, 8, 10, 11, 12.5),
    (1000, 3.2, 5, 7.1, 10, 12.5, 14, 16),
]  # fmt: skip
ALTITUDE = [(2000, 1.0), (3000, 1.14), (4000, 1.29), (5000, 1.48), (6000, 1.70), (7000, 1.95),
            (8000, 2.25), (9000, 2.62), (10000, 3.02), (15000, 6.67), (20000, 14.5)]  # fmt: skip

#: kV/mm at 1 mm, exponent of thickness, comparative tracking index; to check
SOLIDS = {
    "fr4": ("FR-4 laminate", 40.0, 0.5, 175),
    "polyimide": ("polyimide film", 118.0, 0.35, 150),
    "ptfe": ("PTFE", 24.0, 0.5, 600),
    "pet": ("polyester film", 65.0, 0.4, 400),
    "pc": ("polycarbonate", 30.0, 0.5, 225),
    "abs": ("ABS", 25.0, 0.5, 600),
    "nylon": ("polyamide 66", 26.0, 0.5, 600),
    "silicone": ("silicone rubber", 20.0, 0.4, 600),
    "epoxy": ("epoxy casting resin", 20.0, 0.5, 600),
    "alumina": ("alumina ceramic", 17.0, 0.5, 600),
    "glass": ("glass", 30.0, 0.5, 600),
}


def group(cti: float) -> int:
    """Material group: 1, 2 or 3 (IIIa and IIIb share a column)."""
    return 1 if cti >= 600 else 2 if cti >= 400 else 3


def _between(table: Sequence[tuple[float, float]], x: float) -> float:
    """Straight line between rows, as the standard allows; first row below, line on beyond."""
    if x <= table[0][0]:
        return table[0][1]
    for (a, fa), (b, fb) in itertools.pairwise(table):
        if x <= b:
            return fa + (fb - fa) * (x - a) / (b - a)
    (a, fa), (b, fb) = table[-2:]
    return fb + (fb - fa) * (x - b) / (b - a)


def spacing(
    working_v: float, mains_v: float | None, category: int, degree: int, cti: float,
    altitude: float, reinforced: bool, impulse: float | None = None,
) -> dict[str, Any]:  # fmt: skip
    """Clearance and creepage in mm for basic or reinforced insulation."""
    if impulse is None:
        line = mains_v or working_v
        row = next((r for v, r in IMPULSE if line <= v), None)
        if row is None:
            raise ValueError("line-to-neutral voltage above 1000 V: outside the table")
        impulse = row[category - 1]
    basic = float(impulse)
    if reinforced:
        up = next((s for s in STEPS if s > impulse), None)
        impulse = up if impulse in STEPS and up else 1.6 * impulse
    steady = working_v * math.sqrt(2) * (2.0 if reinforced else 1.0)
    rises = _between(CLEAR, impulse)
    factor = _between(ALTITUDE, altitude)
    # the working voltage's own peak, as the clearance that holds it for long (F.8, close)
    lasting = _between(CLEAR, steady * 1.25)
    clear = max(rises, lasting, LEAST[degree]) * factor
    column = 1 if degree == 1 else (1 + group(cti) if degree == 2 else 4 + group(cti))
    creep = _between([(r[0], r[column]) for r in CREEP], working_v) * (2 if reinforced else 1)
    return {
        "impulse_v": basic, "designed_impulse_v": float(impulse), "clearance_mm": clear,
        "table_creepage_mm": creep, "creepage_mm": max(creep, clear), "altitude_factor": factor,
        "group": group(cti),
        "ruled_by": "pollution" if LEAST[degree] >= max(rises, lasting)
        else "impulse" if rises >= lasting else "working voltage",
    }  # fmt: skip


def paschen(gap_mm: float, bar: float) -> float:
    """Breakdown voltage (V, peak) of an even field in air (A = 11.25 1/(Pa m), B = 273.75
    V/(Pa m), secondary emission 0.01); its smallest value left of the minimum. From
    0.1 mm at 1 bar the measured law 24.22 d + 6.08 sqrt(d) kV (d in cm at 20 °C)
    where that is lower."""
    a, b, gamma = 11.25, 273.75, 0.01
    pd = bar * 1e5 * gap_mm / 1000
    k = math.log(1 / gamma + 1)
    low = math.e * k / a
    pd = max(pd, low)
    volt = b * pd / (math.log(a * pd) - math.log(k))
    cm = bar / 1.01325 * gap_mm / 10
    return float(min(volt, 24220 * cm + 6080 * math.sqrt(cm)) if cm >= 0.01 else volt)


def solid(key: str, thick_mm: float) -> float:
    """Short-time strength of a sheet, kV; strength falls with thickness as t^−n."""
    _, e, n, _ = SOLIDS[key]
    return float(e * thick_mm ** (1 - n))


def curves(degree: int, cti: float, reinforced: bool) -> dict[str, list[float]]:
    v = np.linspace(20, 1000, 50)
    column = 1 if degree == 1 else (1 + group(cti) if degree == 2 else 4 + group(cti))
    t = [(r[0], r[column]) for r in CREEP]
    return {"v": [float(x) for x in v],
            "creep": [_between(t, float(x)) * (2 if reinforced else 1) for x in v]}  # fmt: skip
