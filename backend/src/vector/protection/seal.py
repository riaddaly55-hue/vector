"""O-ring grooves, flat gaskets and the code of protection by enclosures (IP, IEC 60529)."""

from __future__ import annotations

import math
from typing import Any

#: hardness Shore A usual, °C low, °C high, expansion 1e-6/K, swell or note; to check
RUBBERS = {
    "nbr": ("nitrile (NBR)", 70, -30, 100, 230),
    "hnbr": ("hydrogenated nitrile (HNBR)", 70, -30, 150, 200),
    "epdm": ("EPDM", 70, -45, 130, 220),
    "fkm": ("fluororubber (FKM)", 75, -15, 200, 230),
    "vmq": ("silicone (VMQ)", 60, -55, 200, 300),
    "cr": ("chloroprene (CR)", 70, -35, 100, 230),
}
#: widths of common cords, mm (AS 568 and metric)
CORDS = [1.0, 1.5, 1.78, 2.0, 2.5, 2.62, 3.0, 3.53, 4.0, 5.0, 5.33, 6.0, 6.99, 8.0]


def modulus(shore: float) -> float:
    """MPa from Shore A (Gent 1958)."""
    return 0.0981 * (56 + 7.62336 * shore) / (0.137505 * (254 - 2.54 * shore))


def line_load(cord: float, squeeze: float, shore: float) -> float:
    """N per mm of seal (Lindley 1967)."""
    return float(cord * modulus(shore) * (1.25 * squeeze**1.5 + 50 * squeeze**6))


#: widest slit on one side, mm, by cord (up to 2, 3, 5, 7, more) and pressure in bar; makers'
#: tables for still seals, typed from memory: to check
SLIT = {
    70: [(35, (0.08, 0.09, 0.10, 0.13, 0.15)), (70, (0.05, 0.07, 0.08, 0.09, 0.10)),
         (100, (0.03, 0.04, 0.05, 0.07, 0.08))],
    90: [(35, (0.13, 0.15, 0.20, 0.23, 0.25)), (70, (0.10, 0.13, 0.15, 0.18, 0.20)),
         (100, (0.07, 0.09, 0.10, 0.13, 0.15)), (175, (0.05, 0.07, 0.08, 0.09, 0.10)),
         (210, (0.04, 0.05, 0.07, 0.08, 0.09)), (350, (0.02, 0.03, 0.04, 0.07, 0.08))],
}  # fmt: skip


def slit(cord: float, shore: float, bar: float) -> float:
    """Widest slit in mm that does not pinch the ring; 0: a back-up ring is needed."""
    col = sum(cord > c for c in (2, 3, 5, 7))

    def at(hard: int) -> float:
        return next((row[col] for p, row in SLIT[hard] if bar <= p), 0.0)

    x = min(1.0, max(0.0, (shore - 70) / 20))
    a, b = at(70), at(90)
    return a + (b - a) * x


def ring(
    kind: str, bore: float, cord: float, inner: float, depth: float, width: float, gap: float,
    rubber: str, shore: float, pressure: float, low_c: float, high_c: float,
) -> dict[str, Any]:  # fmt: skip
    """O-ring in a groove. ``kind``: piston (groove in the inner part, seals on the ``bore``),
    rod (groove in the housing, seals on a rod of diameter ``bore``) or face. mm, bar, °C.
    ``depth``: groove depth measured to the mating surface without the ``gap`` (radial)."""
    room = depth + gap
    if kind == "piston":
        seat = bore - 2 * room  # floor of the groove
        stretch = seat / inner - 1
    elif kind == "rod":
        seat = bore + 2 * room
        stretch = max(0.0, bore / inner - 1)
    else:
        seat = bore
        stretch = seat / inner - 1
    # a stretched cord gets thinner at constant volume
    thin = cord / math.sqrt(1 + max(0.0, stretch))
    grow = RUBBERS[rubber][4] * 1e-6
    out: dict[str, Any] = {}
    for name, t in (("cold", low_c), ("room", 20.0), ("hot", high_c)):
        d = thin * (1 + grow * (t - 20))
        out[name] = {
            "cord": d, "squeeze": 1 - room / d, "fill": math.pi / 4 * d * d / (room * width),
        }  # fmt: skip
    sq = max(0.0, out["room"]["squeeze"])
    load = line_load(thin, sq, shore)
    # contact as of a rubber cylinder between plates (Hertz): width and mean pressure
    contact = 2.4 * sq * thin
    press = load / contact if contact else 0.0
    allowed = slit(thin, shore, pressure)
    around = math.pi * (bore if kind != "face" else inner + cord)
    return {
        **out, "stretch": stretch, "thin_cord": thin, "line_n_mm": load, "force_n": load * around,
        "contact_mm": contact, "contact_mpa": press,
        "gap_allowed": allowed,
        "modulus_mpa": modulus(shore),
    }  # fmt: skip


LIMITS = {
    "piston": {"squeeze": (0.10, 0.25), "fill": (0.60, 0.85), "stretch": (0.0, 0.05)},
    "rod": {"squeeze": (0.10, 0.25), "fill": (0.60, 0.85), "stretch": (0.0, 0.03)},
    "face": {"squeeze": (0.15, 0.30), "fill": (0.60, 0.85), "stretch": (-0.03, 0.05)},
}


def judge(
    kind: str, r: dict[str, Any], rubber: str, gap: float, low: float, high: float
) -> list[str]:
    """What is wrong, as short keys."""
    lim, bad = LIMITS[kind], []
    if r["cold"]["squeeze"] < lim["squeeze"][0] * 0.7 or r["room"]["squeeze"] < lim["squeeze"][0]:
        bad.append("squeeze_low")
    if r["hot"]["squeeze"] > lim["squeeze"][1] * 1.2 or r["room"]["squeeze"] > lim["squeeze"][1]:
        bad.append("squeeze_high")
    if r["hot"]["fill"] > 0.9 or r["room"]["fill"] > lim["fill"][1]:
        bad.append("fill_high")
    if r["stretch"] > lim["stretch"][1]:
        bad.append("stretch_high")
    if r["stretch"] < lim["stretch"][0] - 1e-9:
        bad.append("ring_loose")
    if gap > r["gap_allowed"]:
        bad.append("gap_wide")
    _, _, lo, hi, _ = RUBBERS[rubber]
    if low < lo:
        bad.append("too_cold")
    if high > hi:
        bad.append("too_hot")
    return bad


def groove(kind: str, cord: float) -> tuple[float, float]:
    """Depth (to the mating surface) and width of a usual static groove for a cord."""
    squeeze = {"piston": 0.18, "rod": 0.18, "face": 0.23}[kind]
    depth = cord * (1 - squeeze)
    return round(depth, 2), round(math.pi / 4 * cord * cord / depth / 0.75, 1)


def bolts(perimeter: float, line: float, pressure_bar: float, area_mm2: float, pitch: float,
          flange_mm: float, e_gpa: float, width_mm: float) -> dict[str, float]:  # fmt: skip
    """Screw load that holds a cover on its seal, and how far the cover bows between screws."""
    count = max(2, math.ceil(perimeter / pitch))
    pitch = perimeter / count
    hold = line * perimeter + pressure_bar * 0.1 * area_mm2
    second = width_mm * flange_mm**3 / 12
    # continuous beam over the screws under an even line load: q L⁴ / 384 E I
    bow = (hold / perimeter) * pitch**4 / (384 * e_gpa * 1000 * second)
    return {
        "count": count,
        "pitch_mm": pitch,
        "each_n": hold / count,
        "total_n": hold,
        "bow_mm": bow,
    }


SOLID = {
    "0": "no protection", "1": "objects of 50 mm, back of a hand",
    "2": "objects of 12.5 mm, finger",
    "3": "objects of 2.5 mm, tool", "4": "objects of 1 mm, wire",
    "5": "dust, harmless amounts may enter", "6": "dust-tight", "X": "not stated",
}  # fmt: skip
WATER = {
    "0": "no protection", "1": "drops falling straight down", "2": "drops, tilted by 15°",
    "3": "spray up to 60° from above", "4": "splashes from all sides",
    "5": "jets, 6.3 mm nozzle, 12.5 l/min", "6": "strong jets, 12.5 mm nozzle, 100 l/min",
    "7": "30 minutes under water, 1 m", "8": "longer or deeper, as agreed with the maker",
    "9": "hot high-pressure jets, 80 to 100 bar, 80 °C", "X": "not stated",
}  # fmt: skip
#: water pressure on the seal in each test, bar (static head or stagnation pressure of the jet)
HEAD = {"5": 0.2, "6": 0.9, "7": 0.1, "9": 90.0}


def ip(solid: str, water: str, depth_m: float = 1.0) -> dict[str, Any]:
    bar = 0.0981 * depth_m if water in "78" else HEAD.get(water, 0.0)
    notes = []
    if water in "78":
        notes.append("immersion does not include jets: ask for both, such as IPX5/IPX7")
    if water in "9":
        notes.append("hot jets do not include immersion")
    if solid in "012" and water in "56789":
        notes.append("unusual: a case tight against water keeps dust out as well")
    return {"solid": SOLID[solid], "water": WATER[water], "bar": bar, "notes": notes}
