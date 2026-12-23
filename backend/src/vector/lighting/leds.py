# ruff: noqa: E501
"""LEDs with typical values, and what they give at another current and temperature.

Typed from memory of the makers' data sheets: every entry is "to check" before buying."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

#: light per watt of radiation of a white LED spectrum, lm/W, by colour rendering (typical)
LER = {70: 330.0, 80: 320.0, 90: 295.0}
#: at most this share of the electrical power leaves as light (about the best white LEDs measured)
MOST_LIGHT = 0.85
#: share of the test current where non-radiative losses take half of the light
LEAK = 0.02


@dataclass(frozen=True)
class Led:
    key: str
    name: str
    maker: str
    kind: str  # high_power, mid_power, cob, indicator, colour
    cct: int  # 0: coloured
    cri: int
    lm: float  # at test_a and test_c
    test_a: float
    test_c: float
    vf: float
    ohm: float  # slope of the voltage at the test current
    max_a: float
    rth: float  # junction to solder point (COB: case), K/W
    max_c: float
    w_mm: float  # light-emitting surface
    h_mm: float
    ler: float = 0.0  # coloured parts: light per watt of radiation
    droop: float = 0.86  # light grows with this power of the current
    fade: float = 0.0022  # light lost per kelvin
    nm: float = 0.0  # wavelength of coloured parts
    to_check: bool = True


W, M, C, S, K = "high_power", "mid_power", "cob", "indicator", "colour"
LEDS = [
    Led("xpg3", "XP-G3 class", "Cree", W, 4000, 70, 165, 0.35, 85, 2.73, 0.25, 2.0, 3.0, 150, 2.3, 2.3),
    Led("xpe2", "XP-E2 class", "Cree", W, 4000, 80, 105, 0.35, 85, 2.9, 0.4, 1.0, 5.0, 150, 1.4, 1.4),
    Led("xhp50", "XHP50 class, 6 V", "Cree", W, 5000, 70, 820, 1.4, 85, 5.6, 0.25, 3.0, 1.2, 150, 3.8, 3.8),
    Led("oslon80", "Oslon SSL 80 class", "ams OSRAM", W, 3000, 80, 110, 0.35, 85, 2.9, 0.4, 1.0, 6.0, 135, 1.0, 1.0),
    Led("nichia219", "219C class, high colour rendering", "Nichia", W, 4000, 90, 105, 0.35, 85, 2.9, 0.35, 1.8, 1.6, 150, 1.9, 1.9),
    Led("lm301b", "LM301B class 3030", "Samsung", M, 4000, 80, 38, 0.065, 25, 2.75, 2.2, 0.2, 7.0, 125, 2.6, 2.6),
    Led("lm561c", "LM561C class 5630", "Samsung", M, 3000, 80, 32, 0.065, 25, 2.85, 2.6, 0.2, 14.0, 110, 4.2, 2.4),
    Led("nichia757", "757 class 3030", "Nichia", M, 4000, 80, 34, 0.065, 25, 2.9, 2.5, 0.2, 12.0, 120, 2.6, 2.6),
    Led("generic2835", "generic 2835, 0.2 W", "generic", M, 4000, 80, 23, 0.06, 25, 3.1, 4.0, 0.09, 25.0, 105, 2.6, 1.8),
    Led("generic5730", "generic 5730, 0.5 W", "generic", M, 6000, 70, 50, 0.15, 25, 3.2, 1.6, 0.18, 18.0, 105, 4.6, 2.4),
    Led("cxb1512", "COB CXB1512 class, 36 V", "Cree", C, 3000, 80, 1150, 0.3, 85, 34.0, 8.0, 0.7, 1.0, 150, 8.9, 8.9),
    Led("vero10", "COB Vero 10 class, 27 V", "Bridgelux", C, 3000, 80, 1000, 0.35, 25, 26.9, 6.0, 0.7, 1.1, 125, 6.0, 6.0),
    Led("cob3838", "generic COB 38 mm, 36 V", "generic", C, 5000, 80, 4500, 1.05, 25, 36.0, 3.0, 1.4, 0.5, 115, 30.0, 30.0),
    Led("white5mm", "5 mm lamp, white", "generic", S, 6500, 70, 7, 0.02, 25, 3.2, 15.0, 0.03, 260.0, 100, 1.0, 1.0),
    Led("white0603", "0603, white", "generic", S, 6000, 70, 2.2, 0.02, 25, 3.1, 14.0, 0.025, 300.0, 100, 0.6, 0.4),
    Led("xpg3_27", "XP-G3 class, warm", "Cree", W, 2700, 80, 134, 0.35, 85, 2.73, 0.25, 2.0, 3.0, 150, 2.3, 2.3),
    Led("xpg3_65", "XP-G3 class, cool", "Cree", W, 6500, 70, 172, 0.35, 85, 2.73, 0.25, 2.0, 3.0, 150, 2.3, 2.3),
    Led("nichia219_27", "219C class, warm, high colour rendering", "Nichia", W, 2700, 90, 88, 0.35, 85, 2.9, 0.35, 1.8, 1.6, 150, 1.9, 1.9),
    Led("lm301b_27", "LM301B class 3030, warm", "Samsung", M, 2700, 80, 34, 0.065, 25, 2.75, 2.2, 0.2, 7.0, 125, 2.6, 2.6),
    Led("lm301b_65", "LM301B class 3030, cool", "Samsung", M, 6500, 80, 38, 0.065, 25, 2.75, 2.2, 0.2, 7.0, 125, 2.6, 2.6),
    Led("red_xpe", "XP-E2 class, red 620 nm", "Cree", K, 0, 0, 50, 0.35, 85, 2.1, 0.7, 1.0, 5.0, 150, 1.4, 1.4, 265, 0.9, 0.006, 620),
    Led("amber_xpe", "XP-E2 class, amber 590 nm", "Cree", K, 0, 0, 36, 0.35, 85, 2.15, 0.7, 0.5, 6.0, 150, 1.4, 1.4, 490, 0.85, 0.009, 590),
]  # fmt: skip
BY_KEY = {x.key: x for x in LEDS}


@dataclass(frozen=True)
class Point:
    amp: float
    volt: float
    lumen: float
    watt: float
    heat_w: float
    lm_per_w: float


def ler(x: Led) -> float:
    return x.ler or LER[90 if x.cri >= 90 else 80 if x.cri >= 80 else 70]


def at(x: Led, amp: float, junction_c: float) -> Point:
    """One LED at a current and junction temperature. The voltage follows a diode (ideality 2) with
    a series resistance and falls 2 mV/K per 3 V of forward voltage. Light per watt has its best value
    at a small current: above it falls by droop, below it by losses in the crystal (``LEAK``)."""
    cells = max(1, round(x.vf / 3))
    vt = 2 * 0.0257 * cells  # ideality 2
    series = max(0.0, x.ohm - vt / x.test_a)  # ``ohm`` is the slope at the test current
    volt = x.vf + vt * math.log(amp / x.test_a) + series * (amp - x.test_a)
    volt -= 0.002 * cells * (junction_c - x.test_c)
    part = amp / x.test_a
    lumen = x.lm * part**x.droop * (1 + LEAK) / (1 + LEAK / part)
    lumen *= max(0.05, 1 - x.fade * (junction_c - x.test_c))
    watt = amp * volt
    lumen = min(lumen, MOST_LIGHT * ler(x) * watt)
    return Point(amp, volt, lumen, watt, watt - lumen / ler(x), lumen / watt)


def settle(x: Led, amp: float, case_c: float) -> tuple[Point, float]:
    """Junction temperature with a known case temperature: heat and light depend on it."""
    tj = case_c + 5
    for _ in range(60):
        p = at(x, amp, min(tj, 400))
        new = case_c + p.heat_w * x.rth
        if abs(new - tj) < 1e-6:
            break
        tj = new
    return p, tj


def choose(
    lumen: float, case_c: float, cct: float | None, cri: int, kind: str, share: float
) -> list[dict[str, Any]]:
    """Every fitting LED at ``share`` of its highest current: how many it takes and what they use."""
    out = []
    for x in LEDS:
        if kind != "any" and x.kind != kind:
            continue
        p, tj = settle(x, x.max_a * share, case_c)
        n = math.ceil(lumen / p.lumen - 1e-9)
        why = []
        if tj > x.max_c:
            why.append("too hot")
        white = kind != "colour"  # a coloured LED has no colour temperature or rendering
        if white and x.cri < cri:
            why.append("colour rendering")
        if white and cct is not None and (not x.cct or abs(1e6 / x.cct - 1e6 / cct) > 25):
            why.append("colour")
        if n > 2000:
            why.append("too many")
        out.append(
            {
                "key": x.key, "name": x.name, "maker": x.maker, "kind": x.kind, "cct": x.cct,
                "cri": x.cri, "count": n, "ma": 1000 * p.amp, "volt": p.volt,
                "lumen_each": p.lumen, "lm_per_w": p.lm_per_w, "watt": n * p.watt,
                "heat_w": n * p.heat_w, "junction_c": tj, "max_c": x.max_c, "missing": why,
                "fits": not why, "to_check": x.to_check,
            }
        )  # fmt: skip
    return sorted(out, key=lambda r: (not r["fits"], r["watt"]))


# ---- colour of light


def _cmf(nm: float) -> tuple[float, float, float]:
    """Colour matching functions of CIE 1931 in the fit of Wyman, Sloan and Shirley (2013)."""

    def g(mu: float, a: float, b: float) -> float:
        t = (nm - mu) * (a if nm < mu else b)
        return math.exp(-0.5 * t * t)

    return (
        0.362 * g(442.0, 0.0624, 0.0374) + 1.056 * g(599.8, 0.0264, 0.0323)
        - 0.065 * g(501.1, 0.0490, 0.0382),
        0.821 * g(568.8, 0.0213, 0.0247) + 0.286 * g(530.9, 0.0613, 0.0322),
        1.217 * g(437.0, 0.0845, 0.0278) + 0.681 * g(459.0, 0.0385, 0.0725),
    )  # fmt: skip


def _rgb(x: float, y: float, z: float) -> tuple[float, float, float]:
    """Linear sRGB, largest value 1; what the screen cannot show is cut."""
    rgb = [
        3.2406 * x - 1.5372 * y - 0.4986 * z,
        -0.9689 * x + 1.8758 * y + 0.0415 * z,
        0.0557 * x - 0.2040 * y + 1.0570 * z,
    ]
    top = max(rgb)
    r, gr, b = (max(0.0, c) / top for c in rgb)
    return r, gr, b


def planck_rgb(cct: float) -> tuple[float, float, float]:
    """Linear sRGB of a black body, largest value 1."""
    xyz = [0.0, 0.0, 0.0]
    for nm in range(380, 781, 5):
        e = 1 / (nm**5 * (math.exp(1.4387769e7 / (nm * cct)) - 1))
        for i, c in enumerate(_cmf(nm)):
            xyz[i] += e * c
    return _rgb(*xyz)


def _hex(rgb: tuple[float, float, float]) -> str:
    def enc(c: float) -> int:
        v = 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055
        return round(255 * v)

    return "#" + "".join(f"{enc(c):02x}" for c in rgb)


def srgb_hex(cct: float) -> str:
    return _hex(planck_rgb(cct))


def colour_of(x: Led) -> str:
    return srgb_hex(x.cct) if x.cct else _hex(_rgb(*_cmf(x.nm)))
