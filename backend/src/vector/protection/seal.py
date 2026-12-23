"""O-ring grooves, ring gaskets between flanges and the code of protection by enclosures (IP)."""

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

    if shore < 70:  # no tables: a softer ring is pinched sooner
        return at(70) * max(0.0, 1 - (70 - shore) / 30)
    x = min(1.0, (shore - 70) / 20)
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
        # a ring larger than the rod must be pushed together in the groove
        stretch = bore / inner - 1 if inner <= bore else -(inner - bore) / seat
    else:  # lies against the outer wall of the groove
        seat = bore
        stretch = (bore - 2 * cord) / inner - 1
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
    "rod": {"squeeze": (0.10, 0.25), "fill": (0.60, 0.85), "stretch": (-0.03, 0.03)},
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


def groove(kind: str, cord: float, gap: float = 0.0) -> tuple[float, float]:
    """Depth and width of a usual static groove for a cord; the depth leaves out the ``gap``."""
    squeeze = {"piston": 0.18, "rod": 0.18, "face": 0.23}[kind]
    depth = cord * (1 - squeeze)
    return round(max(depth - gap, 0.3 * cord), 3), round(
        math.pi / 4 * cord * cord / depth / 0.75, 1
    )


def bolts(perimeter: float, line: float, pressure_bar: float, area_mm2: float, pitch: float,
          flange_mm: float, e_gpa: float, width_mm: float) -> dict[str, float]:  # fmt: skip
    """Screw load that holds a cover on its seal, and how far the cover bows between screws."""
    count = max(2, math.ceil(perimeter / pitch))
    pitch = perimeter / count
    # pressure_bar above zero: from the inside, it lifts the cover
    hold = line * perimeter + max(0.0, pressure_bar) * 0.1 * area_mm2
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


def pressed(bar: float, length: float, width: float, thick: float, e_gpa: float) -> tuple[
    float, float]:  # fmt: skip
    """Cover held at its edge under an even pressure from outside: middle moves mm, stress MPa
    (Navier's series, ν = 0.33)."""
    nu, p = 0.33, bar * 0.1
    d = e_gpa * 1000 * thick**3 / 12 / (1 - nu**2)
    w = mx = my = 0.0
    for m in range(1, 40, 2):
        for n in range(1, 40, 2):
            a, b = (m / length) ** 2, (n / width) ** 2
            q = 16 * p / math.pi**6 / d / (m * n * (a + b) ** 2) * (-1) ** ((m + n) // 2 - 1)
            w += q
            mx += q * math.pi**2 * d * (a + nu * b)
            my += q * math.pi**2 * d * (b + nu * a)
    return w, 6 * max(mx, my) / thick**2


#: gaskets: name, factor m, least seating stress y in MPa (ASME VIII, appendix 2), °C lowest and
#: highest, stress it is crushed at in MPa; typed from memory: to check
GASKETS = {
    "rubber": ("rubber below 75 Shore A", 0.50, 0.0, -30, 100, 7),
    "rubber_hard": ("rubber of 75 Shore A or more", 1.00, 1.4, -30, 100, 14),
    "fibre": ("compressed fibre sheet, 1.5 mm", 2.75, 25.5, -100, 250, 140),
    "fibre_thick": ("compressed fibre sheet, 3 mm", 2.00, 11.0, -100, 250, 90),
    "graphite": ("expanded graphite sheet", 2.00, 17.0, -200, 450, 140),
    "spiral": ("spiral wound, stainless steel and graphite", 3.00, 69.0, -200, 450, 300),
    "aluminium": ("flat soft aluminium", 4.00, 60.7, -200, 300, 200),
    "copper": ("flat soft copper", 4.75, 89.6, -200, 350, 300),
}
#: stress area of coarse threads, mm²
THREADS = [(5, 14.2), (6, 20.1), (8, 36.6), (10, 58.0), (12, 84.3), (16, 157), (20, 245), (24, 353),
           (30, 561), (36, 817), (42, 1120), (48, 1470), (56, 2030), (64, 2680)]  # fmt: skip


def gasket(kind: str, inner: float, outer: float, bar: float, screws: int, allowed: float) -> dict[
    str, Any]:  # fmt: skip
    """Ring gasket inside the bolt circle, ASME VIII division 1 appendix 2: load to seat it and load
    to keep it tight under pressure; smallest thread whose stress stays under ``allowed`` MPa."""
    _, m, y, *_ = GASKETS[kind]
    n = (outer - inner) / 2
    b0 = n / 2
    b = b0 if b0 <= 6.35 else 2.52 * math.sqrt(b0)
    g = (inner + outer) / 2 if b0 <= 6.35 else outer - 2 * b
    p = bar * 0.1
    lift = math.pi / 4 * g**2 * p
    grip = 2 * b * math.pi * g * m * p
    seat = math.pi * b * g * y
    need = max(seat, lift + grip)
    size = next((d for d, area in THREADS if need / screws <= allowed * area), None)
    return {"width_mm": n, "active_mm": b, "mean_mm": g, "lift_n": lift, "grip_n": grip,
            "seat_n": seat, "need_n": need, "each_n": need / screws, "thread": size,
            "ruled_by": "seat" if seat >= lift + grip else "pressure",
            "gasket_mpa": need / (math.pi / 4 * (outer**2 - inner**2))}  # fmt: skip


def ip(solid: str, water: str, depth_m: float = 1.0) -> dict[str, Any]:
    # jets hit a small spot with a force of newtons: no pressure on the whole cover
    bar = 0.0981 * depth_m if water in "78" else 0.0
    notes = []
    if water in "78":
        notes.append("immersion does not include jets: ask for both, such as IPX5/IPX7")
    if water == "9":
        notes.append("hot jets do not include immersion")
    if solid in "012" and water in "56789":
        notes.append("unusual: a case tight against water keeps dust out as well")
    return {"solid": SOLID[solid], "water": WATER[water], "bar": bar, "notes": notes}
