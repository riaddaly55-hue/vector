"""Two-layer boards from a circuit: footprints, trace widths, Gerber and drill files, and a reader
that turns the finished files back into copper (pure, except shapely in the functions that say so).

All lengths in mm, y up."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any

from vector.electronics.circuit import MODELS, Part

CLEAR = 0.2  # copper to copper
EDGE = 0.4  # copper to the edge of the board
NARROW = 0.25  # least trace
WIDE = 2.5  # widest trace that is routed
VIA, VIA_DRILL = 0.7, 0.3
MASK = 0.05  # opening of the solder mask around a pad


@dataclass(frozen=True)
class Pad:
    pin: str
    x: float
    y: float
    w: float
    h: float
    drill: float = 0.0  # plated through hole: copper on both layers
    round: bool = False


@dataclass(frozen=True)
class Footprint:
    name: str
    pads: tuple[Pad, ...]
    body: tuple[float, float, float]  # length, width, height
    look: str  # chip, can, coil, sot, tab, ic, plug


@dataclass
class Item:
    """A part on the board."""

    name: str
    foot: Footprint
    nets: dict[str, str]  # pin to net
    label: str = ""
    x: float = 0.0
    y: float = 0.0
    turn: int = 0  # quarter turns
    marks: dict[str, str] = field(default_factory=dict)  # pin to sign: "+", "|" cathode, "." first

    def pads(self) -> list[tuple[Pad, float, float, float, float]]:
        """Pad, place on the board, width and height there."""
        out = []
        for p in self.foot.pads:
            x, y, w, h = p.x, p.y, p.w, p.h
            for _ in range(self.turn % 4):
                x, y, w, h = -y, x, h, w
            out.append((p, self.x + x, self.y + y, w, h))
        return out

    def signs(self) -> list[list[tuple[float, float]]]:
        """Lines printed beside the pins that must not be taken for another."""
        out = []
        for p, x, y, w, h in self.pads():
            sign = self.marks.get(p.pin)
            if not sign:
                continue
            dx, dy = x - self.x, y - self.y
            if abs(dx) * h >= abs(dy) * w and not (self.foot.look == "ic" and self.turn % 2 == 0):
                cx, cy, along = x + math.copysign(w / 2 + 0.75, dx or -1), y, (0.0, 1.0)
            else:
                cx, cy, along = x, y + math.copysign(h / 2 + 0.75, dy or -1), (1.0, 0.0)
            k = 0.5
            if sign == "+":
                out += [[(cx - k, cy), (cx + k, cy)], [(cx, cy - k), (cx, cy + k)]]
            elif sign == "|":
                a, b = along
                out.append([(cx - 0.9 * a, cy - 0.9 * b), (cx + 0.9 * a, cy + 0.9 * b)])
            else:
                r = 0.15
                out.append([(cx - r, cy - r), (cx + r, cy - r), (cx + r, cy + r), (cx - r, cy + r),
                            (cx - r, cy - r)])  # fmt: skip
        return out

    def box(self, room: float = 0.0) -> tuple[float, float, float, float]:
        x = [self.x - self._half(0), self.x + self._half(0)]
        y = [self.y - self._half(1), self.y + self._half(1)]
        for _, a, b, w, h in self.pads():
            x += [a - w / 2, a + w / 2]
            y += [b - h / 2, b + h / 2]
        return min(x) - room, min(y) - room, max(x) + room, max(y) + room

    def _half(self, axis: int) -> float:
        return self.foot.body[(axis + self.turn) % 2] / 2


def _two(name: str, gap: float, w: float, h: float, body: tuple[float, float, float], look: str,
         drill: float = 0.0, a: str = "1", b: str = "2") -> Footprint:  # fmt: skip
    r = drill > 0
    pads = Pad(a, -gap / 2, 0, w, h, drill, r), Pad(b, gap / 2, 0, w, h, drill, r)
    return Footprint(name, pads, body, look)


def _row(name: str, pins: str, pitch: float, w: float, h: float, drill: float,
         body: tuple[float, float, float], look: str) -> Footprint:  # fmt: skip
    k = pins.split()
    return Footprint(name, tuple(Pad(p, (i - (len(k) - 1) / 2) * pitch, 0, w, h, drill, w == h)
                                 for i, p in enumerate(k)), body, look)  # fmt: skip


CHIP = _two("1206", 3.0, 1.2, 1.8, (3.2, 1.6, 0.6), "chip")
POWER = _two("2512", 6.2, 1.6, 3.4, (6.3, 3.2, 0.6), "chip")
CEMENT = _two("axial 25 mm", 30.0, 2.4, 2.4, (25.0, 9.0, 9.0), "chip", 1.1)
CAN = _two("radial 10 mm", 5.0, 1.8, 1.8, (10.0, 10.0, 16.0), "can", 0.8)
COIL = _two("12 x 12 mm", 9.9, 3.0, 5.4, (12.0, 12.0, 8.0), "coil")
SMA = _two("SMA", 4.4, 2.2, 1.8, (4.4, 2.6, 2.2), "chip", 0.0, "A", "K")
LED = _two("LED 1206", 3.0, 1.2, 1.8, (3.2, 1.6, 0.9), "led", 0.0, "A", "K")
SOT23 = Footprint("SOT-23", (Pad("B", -0.95, -1.1, 0.7, 1.1), Pad("E", 0.95, -1.1, 0.7, 1.1),
                             Pad("C", 0.0, 1.1, 0.7, 1.1)), (2.9, 1.4, 1.1), "sot")  # fmt: skip
TO220 = _row("TO-220", "G D S", 2.54, 1.7, 2.4, 1.1, (10.2, 4.6, 15.0), "tab")
TO220D = _two("TO-220-2", 5.08, 1.9, 2.4, (10.2, 4.6, 15.0), "tab", 1.1, "A", "K")
SOIC = Footprint(
    "SOIC-8",
    tuple(Pad(str(i + 1), (i - 1.5) * 1.27, -2.7, 0.6, 1.6) for i in range(4))
    + tuple(Pad(str(i + 5), (1.5 - i) * 1.27, 2.7, 0.6, 1.6) for i in range(4)),
    (4.9, 3.9, 1.6), "ic")  # fmt: skip


def _plug(n: int) -> Footprint:
    return _row(f"terminal {n} x 5.08 mm", " ".join(str(i + 1) for i in range(n)), 5.08, 2.6, 2.6,
                1.3, (5.08 * n, 8.0, 10.0), "plug")  # fmt: skip


def items(parts: list[Part], output: str, watts: dict[str, float]) -> list[Item]:
    """Footprints for a circuit. Sources become terminals; an output terminal is added."""
    out: list[Item] = []
    supply = False
    # the supply of an op amp is a net of its own, also when a node of the circuit has its name;
    # no node can have a space in its name
    taken = {n for p in parts for n in p.nodes}
    plus, minus = ("op amp V+", "op amp V-") if taken & {"V+", "V-"} else ("V+", "V-")
    for p in parts:
        a = p.nodes
        if p.kind == "S":
            raise ValueError(f"{p.name} is an ideal switch and no part to buy: use a transistor "
                             "(M…) with its drive for a board")  # fmt: skip
        if p.kind == "R":
            if watts.get(p.name, 0.0) > 5:
                raise ValueError(f"{p.name} gives off {watts[p.name]:.3g} W: more than 5 W needs a "
                                 "heat sink, which boards here do not have")  # fmt: skip
            need = max(p.limit or 0.25, 2 * watts.get(p.name, 0.0))
            foot = CHIP if need <= 0.25 else POWER if need <= 1 else CEMENT
            nets = {"1": a[0], "2": a[1]}
        elif p.kind == "C":
            foot, nets = (CAN if p.value > 22e-6 else CHIP), {"1": a[0], "2": a[1]}
        elif p.kind == "L":
            foot, nets = COIL, {"1": a[0], "2": a[1]}
        elif p.kind == "D":
            foot = (LED if p.model.startswith("led") else TO220D if MODELS[p.model][2]["a"] > 3
                    else SMA)  # fmt: skip
            nets = {"A": a[0], "K": a[1]}
        elif p.kind == "Q":
            foot, nets = SOT23, {"C": a[0], "B": a[1], "E": a[2]}
        elif p.kind == "M":
            foot, nets = TO220, {"D": a[0], "G": a[1], "S": a[2]}
        elif p.kind == "U":
            foot = SOIC
            nets = {"6": a[0], "3": a[1], "2": a[2], "7": plus, "4": minus}
            supply = True
        else:
            foot, nets = _plug(2), {"1": a[0], "2": a[1]}
        out.append(Item(p.name, foot, nets))
    if supply:
        out.append(Item("J1", _plug(3), {"1": plus, "2": "0", "3": minus}, "op amp supply"))
    fed = {n for p in parts if p.kind in "VI" for n in p.nodes}
    if output and output not in fed and output != "0":
        out.append(Item("J2", _plug(2), {"1": output, "2": "0"}, "output"))
    return out


def trace_width(amps: float, rise_k: float = 10.0, ounce: float = 1.0) -> float:
    """IPC-2221, outer layer: width in mm for a current and a rise of temperature."""
    if amps <= 0:
        return 0.0
    area = (amps / (0.048 * rise_k**0.44)) ** (1 / 0.725)  # square mils
    return float(area / (1.378 * ounce) * 0.0254)


RHO, K_COPPER = 2.1e-8, 385.0  # ohm m at about 60 °C, W/(m K)


def stub_rise(amps: float, width: float, length: float, ounce: float = 1.0) -> float:
    """Warming at the far end of a short trace that ends in a large copper area: all its heat
    flows along the copper into the area, none into the air."""
    density = amps / (width * 1e-3 * 35e-6 * ounce)
    return RHO * density**2 * (length * 1e-3) ** 2 / (2 * K_COPPER)


# ---- files


@dataclass
class Copper:
    """What lies on one layer: pads (x, y, w, h, round), traces (points, width), filled areas."""

    pads: list[tuple[float, float, float, float, bool]] = field(default_factory=list)
    lines: list[tuple[list[tuple[float, float]], float]] = field(default_factory=list)
    areas: list[tuple[list[tuple[float, float]], list[list[tuple[float, float]]]]] = field(
        default_factory=list
    )


def _n(x: float) -> str:
    return str(round(x * 1e6))


def gerber(c: Copper, what: str) -> str:
    """RS-274X, mm, 4.6 digits."""
    shapes: dict[str, int] = {}

    def tool(text: str) -> int:
        return shapes.setdefault(text, 10 + len(shapes))

    body: list[str] = []
    for outer, holes in c.areas:
        for polarity, loop in [("D", outer), *(("C", h) for h in holes)]:
            body.append(f"%LP{polarity}*%")
            body.append("G36*")
            body.append(f"X{_n(loop[0][0])}Y{_n(loop[0][1])}D02*")
            body += [f"X{_n(x)}Y{_n(y)}D01*" for x, y in [*loop[1:], loop[0]]]
            body.append("G37*")
    if c.areas:
        body.append("%LPD*%")
    for points, width in c.lines:
        body.append(f"D{tool(f'C,{width:.6f}')}*")
        body.append(f"X{_n(points[0][0])}Y{_n(points[0][1])}D02*")
        body += [f"X{_n(x)}Y{_n(y)}D01*" for x, y in points[1:]]
    for x, y, w, h, rounded in c.pads:
        kind = (f"C,{w:.6f}" if w == h else f"O,{w:.6f}X{h:.6f}") if rounded else (
            f"R,{w:.6f}X{h:.6f}")  # fmt: skip
        body.append(f"D{tool(kind)}*")
        body.append(f"X{_n(x)}Y{_n(y)}D03*")
    head = [f"G04 {what}, made by VECTOR*", "%FSLAX46Y46*%", "%MOMM*%", "%LPD*%", "G01*"]
    head += [f"%ADD{n}{text}*%" for text, n in shapes.items()]
    return "\n".join([*head, *body, "M02*", ""])


def drill(holes: list[tuple[float, float, float]]) -> str:
    """Excellon, mm: x, y, diameter."""
    sizes = sorted({d for *_, d in holes})
    out = ["M48", "METRIC,TZ", *(f"T{i}C{d:.3f}" for i, d in enumerate(sizes, 1)), "%", "G90"]
    for i, d in enumerate(sizes, 1):
        out.append(f"T{i}")
        out += [f"X{x:.3f}Y{y:.3f}" for x, y, e in holes if e == d]
    return "\n".join([*out, "M30", ""])


def read_drill(text: str) -> list[tuple[float, float, float]]:
    size: dict[str, float] = {}
    out, now = [], 0.0
    for line in text.splitlines():
        if m := re.fullmatch(r"(T\d+)C([\d.]+)", line):
            size[m[1]] = float(m[2])
        elif re.fullmatch(r"T\d+", line):
            now = size[line]
        elif m := re.fullmatch(r"X([-\d.]+)Y([-\d.]+)", line):
            out.append((float(m[1]), float(m[2]), now))
    return out


def read_gerber(text: str) -> Any:
    """The finished file as copper (shapely): apertures, strokes, flashes, areas and what is
    cleared again, in the order of the file. Knows only what is written above."""
    from shapely import affinity
    from shapely.geometry import LineString, Point, Polygon, box
    from shapely.ops import unary_union

    tools: dict[str, tuple[str, list[float]]] = {}
    layers: list[tuple[bool, list[Any]]] = [(True, [])]
    at, tool = (0.0, 0.0), ""
    area: list[tuple[float, float]] | None = None
    for raw in text.split("\n"):
        line = raw.strip()
        if line.startswith("G04") or not line:
            continue
        if m := re.fullmatch(r"%ADD(\d+)([CRO]),([\d.X]+)\*%", line):
            tools[m[1]] = m[2], [float(x) for x in m[3].split("X")]
        elif m := re.fullmatch(r"%LP([DC])\*%", line):
            layers.append((m[1] == "D", []))
        elif line == "G36*":
            area = []
        elif line == "G37*":
            layers[-1][1].append(Polygon(area))
            area = None
        elif m := re.fullmatch(r"D(\d+)\*", line):
            tool = m[1]
        elif m := re.fullmatch(r"X(-?\d+)Y(-?\d+)D0([123])\*", line):
            to = int(m[1]) / 1e6, int(m[2]) / 1e6
            if area is not None:
                area.append(to)
            elif m[3] == "1":
                layers[-1][1].append(LineString([at, to]).buffer(tools[tool][1][0] / 2, 16))
            elif m[3] == "3":
                kind, size = tools[tool]
                w, h = size[0], size[-1]
                if kind == "R":
                    s = box(-w / 2, -h / 2, w / 2, h / 2)
                elif kind == "C":
                    s = Point(0, 0).buffer(w / 2, 32)
                else:
                    r, k = min(w, h) / 2, abs(w - h) / 2
                    ends = [(-k, 0), (k, 0)] if w > h else [(0, -k), (0, k)]
                    s = LineString(ends).buffer(r, 32)
                layers[-1][1].append(affinity.translate(s, *to))
            at = to
        elif line not in ("%FSLAX46Y46*%", "%MOMM*%", "G01*", "M02*"):
            raise ValueError(f"unknown line {line[:40]!r}")
    whole = Polygon()
    for dark, shapes in layers:
        if shapes:
            u = unary_union(shapes)
            whole = whole.union(u) if dark else whole.difference(u)
    return whole


# strokes on a grid of 4 x 6, for the names of the parts
STROKES = {
    "0": "00 40 46 06 00 46", "1": "14 26 20|10 30", "2": "05 16 36 45 43 00 40",
    "3": "06 46 24 43 41 30 10 01", "4": "30 36 02 42", "5": "46 06 04 34 43 41 30 00",
    "6": "46 16 04 01 10 30 41 42 33 03", "7": "06 46 10", "8": "13 04 05 16 36 45 44 33 13 02 01 "
    "10 30 41 42 33", "9": "43 13 04 05 16 36 45 42 30 00", "R": "00 06 36 45 44 33 03|23 40",
    "C": "45 36 16 05 01 10 30 41", "L": "06 00 40", "V": "06 20 46", "I": "20 26|10 30|16 36",
    "D": "00 06 26 44 42 20 00", "Q": "10 01 05 16 36 45 41 30 10|22 40", "M": "00 06 23 46 40",
    "U": "06 01 10 30 41 46", "J": "46 41 30 10 01", "+": "13 33|22 24", "-": "13 33",
}  # fmt: skip


def words(text: str, x: float, y: float, high: float = 1.2) -> list[list[tuple[float, float]]]:
    """Lines of a short name, its middle at x, y."""
    k, out = high / 6, []
    left = x - (len(text) * 6 - 2) * k / 2
    for i, ch in enumerate(text.upper()):
        for line in STROKES.get(ch, "").split("|"):
            if line:
                out.append([(left + (i * 6 + int(p[0])) * k, y + (int(p[1]) - 3) * k)
                            for p in line.split()])  # fmt: skip
    return out


def distance(x: float, y: float, a: tuple[float, float], b: tuple[float, float]) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    n = dx * dx + dy * dy
    t = 0.0 if n == 0 else min(1.0, max(0.0, ((x - a[0]) * dx + (y - a[1]) * dy) / n))
    return math.hypot(x - a[0] - t * dx, y - a[1] - t * dy)
