"""B2: a generic domed equipment enclosure whose curved panels open in stages (Directive #5).

Six sectors of four panels each: a fixed plinth and skirt panel, a petal hinged on the skirt and
a crown hinged on its petal. Twelve library servos sit on brackets, each moving one panel through
a push rod. Crank and panel lug are equally long and parallel, and so are the rod and the line
between the two axes: a parallelogram, so the panel turns by exactly the angle of the servo and
the closed chain can be drawn with ordinary joints that follow (``Joint.follows``).

All panels are cut from one shell of revolution. Edges between neighbours are planes set back by
half the gap, edges between tiers stand square on the surface, so the gap is the same everywhere.
Zero pose: closed. Units mm, Z up.
"""

from __future__ import annotations

import hashlib
import itertools
import math
from typing import Any

from vector.forge.designs import PARAM, Design, DesignPart, Joint, Pin, bounded
from vector.forge.library import get as component
from vector.forge.library.build import build_shared

PARAMS: dict[str, PARAM] = {
    "radius": (130.0, 115.0, 170.0, "mm", "Radius at the hinge line"),
    "dome_height": (165.0, 140.0, 210.0, "mm", "Dome height above the hinge line"),
    "gap": (1.5, 1.0, 2.0, "mm", "Gap between panels"),
    "thickness": (3.0, 2.4, 4.0, "mm", "Panel thickness"),
    "petal_angle": (72.0, 30.0, 80.0, "deg", "Opening angle of the petals"),
    "crown_angle": (62.0, 20.0, 75.0, "deg", "Opening angle of the crown panels"),
    "finish": (0.0, 0.0, 1.0, "", "Finish: 0 dark/orange, 1 silver/gold"),
}
# Directive #5 item B2 minimums, checked on every build
MINIMUMS = {"panels": 20, "motors": 8}

SECTORS = 6
HINGE_Z = 100.0  # height of the hinge line: the widest place, where the wall is upright
PLINTH_Z, SKIRT_Z = 14.0, 48.0  # lower edges of the two fixed tiers
CROWN_AT = math.radians(48.0)  # where the crown starts on the profile
LENS_R = 18.0
SERVO = "servo_mg90s"
AL, STEEL, ABS = 2.70, 7.85, 1.05  # g/cm3

# The linkage, in the frame of a hinge: n out of the wall, t up along it (mm)
OUT = 2.7  # hinge axis in front of the wall, just more than the knuckle radius
KNUCKLE = 2.5
LUG = (-14.0, 10.0)  # hinge axis to the pin on the panel; the crank is the same
CRANK_AXIS = (-28.0, -6.0)  # hinge axis to the servo shaft; the rod is the same, reversed
Y_PLATE = 8.0  # crank and lug lie in one plane, the rod beside it
PLATE = 2.0

Mat = tuple[float, ...]  # row-major 3x4


def _mul(a: Mat, b: Mat) -> Mat:
    out = []
    for i in range(3):
        r = a[4 * i : 4 * i + 4]
        out += [sum(r[k] * b[4 * k + j] for k in range(3)) for j in range(3)]
        out.append(sum(r[k] * b[4 * k + 3] for k in range(3)) + r[3])
    return tuple(out)


def _turn_z(deg: float) -> Mat:
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return (c, -s, 0.0, 0.0, s, c, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0)


def _point(m: Mat, p: tuple[float, float, float]) -> tuple[float, float, float]:
    x, y, z = (sum(m[4 * i + k] * p[k] for k in range(3)) + m[4 * i + 3] for i in range(3))
    return x, y, z


def _moved(cq: Any, shape: Any, m: Mat) -> Any:
    from OCP.gp import gp_Trsf

    t = gp_Trsf()
    t.SetValues(*m)
    return shape.moved(cq.Location(t))


class _Profile:
    """The outer line of the enclosure in the (r, z) plane, by the angle phi from the hinge line."""

    def __init__(self, p: dict[str, float]) -> None:
        self.a, self.up, self.th = p["radius"], p["dome_height"], p["thickness"]

    def b(self, phi: float) -> float:
        return self.up if phi > 0 else self.a

    def normal(self, phi: float) -> tuple[float, float]:
        n = (math.cos(phi) / self.a, math.sin(phi) / self.b(phi))
        k = math.hypot(*n)
        return n[0] / k, n[1] / k

    def at(self, phi: float, inward: float = 0.0) -> tuple[float, float]:
        n = self.normal(phi)
        return (
            self.a * math.cos(phi) - inward * n[0],
            HINGE_Z + self.b(phi) * math.sin(phi) - inward * n[1],
        )

    def step(self, phi: float, mm: float) -> float:
        """The angle ``mm`` further along the line."""
        b = self.up if phi > 0 or (phi == 0 and mm > 0) else self.a
        return phi + mm / math.hypot(self.a * math.sin(phi), b * math.cos(phi))

    def phi_of(self, z: float) -> float:
        return math.asin((z - HINGE_Z) / (self.up if z > HINGE_Z else self.a))

    def ring(self, cq: Any, lo: float, hi: float, outer: float, inner: float) -> Any:
        """The body of revolution between two angles and two depths below the surface."""
        phis = [lo + (hi - lo) * k / 14 for k in range(15)]
        a = [self.at(f, outer) for f in phis]
        b = [self.at(f, inner) for f in reversed(phis)]
        if hi > math.radians(89.9):  # closes on the axis
            a[-1], b[0] = (0.0, a[-1][1]), (0.0, b[0][1])
        w = cq.Workplane("XZ").moveTo(*a[0]).spline(a[1:], includeCurrent=True).lineTo(*b[0])
        return w.spline(b[1:], includeCurrent=True).close().revolve(360, (0, 0, 0), (0, 1, 0))


class _Builder:
    def __init__(self, p: dict[str, float]) -> None:
        import cadquery as cq

        self.cq, self.p, self.line = cq, p, _Profile(p)
        self.parts: list[DesignPart] = []
        self.features: list[dict[str, Any]] = []
        self.n: dict[str, int] = {}
        text = ";".join(f"{k}={p[k]:.6g}" for k in sorted(p))
        self.key = "enclosure-" + hashlib.sha256(text.encode()).hexdigest()[:12]
        silver = p["finish"] >= 0.5
        self.wall = "aluminum_anodized_silver" if silver else "anodized_dark"
        self.low = "gunmetal"
        self.accent = "gold" if silver else "paint_gloss_orange"

    def put(
        self, kind: str, link: str, shape: Any, material: str, m: Mat, density: float, name: str
    ) -> None:
        """One copy of a part of our own; copies share their mesh and mass properties."""
        self.parts.append(
            DesignPart(name, link, _moved(self.cq, shape, m), material, kind, density,
                       local=shape, placement=m, mesh_key=f"{self.key}/{kind}")
        )  # fmt: skip

    def lib(self, cid: str, m: Mat, links: dict[str, str], link: str, **over: float) -> None:
        """One library component; ``links`` gives a piece (the horn of a servo) another link."""
        comp = component(cid)
        self.n[cid] = k = self.n.get(cid, 0) + 1
        key = cid + "".join(f";{a}={over[a]:g}" for a in sorted(over))
        for sub, shape, mat in build_shared(cid, **over):
            self.parts.append(
                DesignPart(f"{cid}_{k}/{sub}", links.get(sub, link), _moved(self.cq, shape, m),
                           mat, cid, None, comp.mass_g, cid,
                           local=shape, placement=m, mesh_key=f"{key}/{sub}")
            )  # fmt: skip


def _panels(b: _Builder) -> dict[str, Any]:
    """The four panels and the two trims of one sector, centred on the +X axis."""
    cq, line, p = b.cq, b.line, b.p
    gap, th = p["gap"], p["thickness"]
    half = math.pi / SECTORS

    def wedge(setback: float) -> Any:
        x0 = setback / math.sin(half)
        r = 2.0 * line.a
        pts = [(x0, 0.0), (x0 + r, r * math.tan(half)), (x0 + r, -r * math.tan(half))]
        return cq.Workplane("XY", origin=(0, 0, -50)).polyline(pts).close().extrude(600)

    def panel(lo: float, hi: float) -> Any:
        lo, hi = line.step(lo, gap / 2), line.step(hi, -gap / 2)
        return line.ring(cq, lo, hi, 0.0, th).intersect(wedge(gap / 2))

    def groove(body: Any, phi: float) -> Any:  # a panel line, 1.2 mm wide and 1 mm deep
        lo, hi = line.step(phi, -0.6), line.step(phi, 0.6)
        return body.cut(line.ring(cq, lo, hi, -1.0, 1.0))

    lens = math.acos(LENS_R / line.a)
    edges = [line.phi_of(PLINTH_Z), line.phi_of(SKIRT_Z), 0.0, CROWN_AT, lens]
    plinth, skirt, petal, crown = (panel(a, c) for a, c in itertools.pairwise(edges))
    slots = (
        cq.Workplane("YZ", origin=(line.a * 0.7, 0, 0))
        .pushPoints([(y, 69.0) for y in (-28, -20, -12, -4, 4, 12, 20, 28)])
        .slot2D(26.0, 3.2, 90)
        .extrude(line.a)
    )
    skirt = skirt.cut(slots)
    petal = groove(groove(petal, line.phi_of(HINGE_Z + 24)), CROWN_AT * 0.80)
    crown = groove(crown, CROWN_AT + (lens - CROWN_AT) * 0.45)

    def trim(lo: float, hi: float, width: float) -> Any:
        bar = cq.Workplane("XY", origin=(line.a, 0, -50)).rect(2 * line.a, width).extrude(600)
        bar = bar.edges("|Z").fillet(min(4.0, width / 3))
        return line.ring(cq, lo, hi, -1.4, 0.0).intersect(bar)

    up = line.phi_of(HINGE_Z + 24)
    return {
        "plinth_panel": plinth.val(),
        "skirt_panel": skirt.val(),
        "petal_panel": petal.val(),
        "crown_panel": crown.val(),
        "petal_trim": trim(line.step(up, 5), line.step(CROWN_AT * 0.80, -5), 26.0).val(),
        "crown_trim": trim(line.step(CROWN_AT, 14), line.step(lens, -26), 10.0).val(),
    }


class _Hinge:
    """One hinge with its servo, crank, rod and lug, drawn in the frame (n, y, t)."""

    def __init__(self, b: _Builder, phi: float, carrier: Any, moving: Any) -> None:
        self.b, self.phi = b, phi
        n = b.line.normal(phi)
        o = b.line.at(phi, -OUT)
        # columns: n = (nr, 0, nz), y, t = n turned a quarter up; the frame is right-handed
        self.frame: Mat = (n[0], 0.0, -n[1], o[0], 0.0, 1.0, 0.0, 0.0, n[1], 0.0, n[0], o[1])
        back = (n[0], 0.0, n[1], 0.0, 0.0, 1.0, 0.0, 0.0, -n[1], 0.0, n[0], 0.0)
        self.back = (*back[:3], -(n[0] * o[0] + n[1] * o[1]), *back[4:11],
                     -(-n[1] * o[0] + n[0] * o[1]))  # fmt: skip
        self.carrier = _moved(b.cq, carrier, self.back)
        self.moving = _moved(b.cq, moving, self.back)

    def wall(self, t: float) -> float:
        """n of the middle of the wall at height t along it."""
        phi = b_phi = self.phi
        for _ in range(12):  # fixed point on the arc length
            r, z = self.b.line.at(phi, self.b.p["thickness"] / 2)
            got = self.back[8] * r + self.back[10] * z + self.back[11]
            phi = self.b.line.step(phi, t - got)
            if abs(phi - b_phi) < 1e-7:
                break
            b_phi = phi
        r, z = self.b.line.at(phi, self.b.p["thickness"] / 2)
        return self.back[0] * r + self.back[2] * z + self.back[3]

    def _plate(self, pts: list[tuple[float, float]], y: float, th: float) -> Any:
        return self.b.cq.Workplane("XZ", origin=(0, y + th, 0)).polyline(pts).close().extrude(th)

    def _bore(self, at: tuple[float, float], r: float) -> Any:
        return self.b.cq.Workplane("XZ", origin=(at[0], 60, at[1])).circle(r).extrude(120)

    def _bar(self, a: tuple[float, float], c: tuple[float, float], w: float, y: float,
             th: float, hole: float) -> Any:  # fmt: skip
        """A flat bar with round ends between two points of the (n, t) plane."""
        cq = self.b.cq
        d = (c[0] - a[0], c[1] - a[1])
        mid = ((a[0] + c[0]) / 2, (a[1] + c[1]) / 2)
        bar = (
            cq.Workplane("XZ", origin=(0, y + th, 0))
            .center(*mid)
            .slot2D(math.hypot(*d) + w, w, math.degrees(math.atan2(d[1], d[0])))
            .extrude(th)
        )
        return bar.cut(self._bore(a, hole)).cut(self._bore(c, hole))

    def solids(self, foot: float | None) -> dict[str, tuple[str, Any, str, float]]:
        """kind -> (which link, solid, material, density). ``foot``: height of the deck the
        bracket of the servo stands on, else it reaches out to the wall."""
        cq, acc = self.b.cq, self.b.accent
        an, at = CRANK_AXIS
        lug = LUG
        tip = (an + lug[0], at + lug[1])

        def knuckle(y0: float, y1: float) -> Any:
            w = cq.Workplane("XZ", origin=(0, y1, 0))
            return w.circle(KNUCKLE).circle(1.1).extrude(y1 - y0)

        def leaf(y0: float, y1: float, t0: float, t1: float) -> Any:
            box = cq.Workplane("XY").box(3.6, y1 - y0, t1 - t0, centered=False)
            box = box.translate((-3.8, y0, t0))
            holes = cq.Workplane("YZ", origin=(-10, (y0 + y1) / 2, (t0 + t1) / 2 +
                                 (2.0 if t1 > 0 else -2.0))).circle(1.1).extrude(20)  # fmt: skip
            return box.cut(self._bore((0.0, 0.0), 1.1)).cut(holes)

        fixed = [
            knuckle(s0, s1).union(leaf(s0, s1, -12.0, -0.3)) for s0, s1 in ((-13, -5), (5, 13))
        ]
        turning = knuckle(-4.6, 4.6).union(leaf(-4.6, 4.6, 0.3, 12.0))
        out: dict[str, tuple[str, Any, str, float]] = {
            "hinge_leaf_a": ("carrier", fixed[0].cut(cq.Workplane(self.carrier)), acc, STEEL),
            "hinge_leaf_b": ("carrier", fixed[1].cut(cq.Workplane(self.carrier)), acc, STEEL),
            "hinge_leaf_c": ("moving", turning.cut(cq.Workplane(self.moving)), acc, STEEL),
            "hinge_pin": ("carrier", cq.Workplane("XZ", origin=(0, 13.5, 0)).circle(1.0)
                          .extrude(27.0), "steel_polished", STEEL),
        }  # fmt: skip
        # lug on the panel, let into the middle of its wall
        ears = [(lug[0] - 3, lug[1] - 3), (self.wall(5), 5), (self.wall(24), 24),
                (lug[0] - 3, lug[1] + 3)]  # fmt: skip
        plate = self._plate(ears, Y_PLATE, PLATE).cut(self._bore(lug, 1.15))
        out["panel_lug"] = ("moving", plate.cut(cq.Workplane(self.moving)), "aluminum_brushed", AL)
        out["crank"] = ("crank", self._bar((an, at), tip, 6.4, Y_PLATE, PLATE, 1.15),
                        "aluminum_brushed", AL)  # fmt: skip
        y_rod = Y_PLATE + PLATE + 0.4
        rod = self._bar(tip, lug, 5.6, y_rod, 2.4, 1.05)
        out["push_rod"] = ("rod", rod, "steel_polished", STEEL)
        for name, c in (("rod_pin_a", tip), ("rod_pin_b", lug)):
            pin = cq.Workplane("XZ", origin=(c[0], y_rod + 3.2, c[1])).circle(1.0).extrude(6.4)
            out[name] = ("rod", pin, "brass", 8.5)
        # bracket: a plate behind the ears of the servo with a window for its body
        s = component(SERVO).dims
        y0 = self.servo_bottom() + s["tab_height"] - PLATE
        mid = at - (s["body_length"] / 2 - s["shaft_offset"])
        lo, hi = mid - s["tab_span"] / 2 - 2, mid + s["tab_span"] / 2 + 2
        if foot is not None:
            pts = [(an - 10, foot), (an - 10, hi), (an + 10, hi), (an + 10, foot)]
        else:
            pts = [(an - 9, lo), (an - 9, hi), (an + 9, hi), (self.wall(-16), -16),
                   (self.wall(-52), -52)]  # fmt: skip
        window = (
            cq.Workplane("XY")
            .box(s["body_width"] + 0.6, 40, s["body_length"] + 0.6)
            .translate((an, y0, mid))
        )
        arm = self._plate(pts, y0, PLATE).cut(window)
        for dt in (-1, 1):
            arm = arm.cut(self._bore((an, mid + dt * s["mount_hole_pitch"] / 2), 0.8))
        if foot is not None:
            base = cq.Workplane("XY").box(20, 14, 2.4, centered=False)
            base = base.translate((an - 10, y0 - 12, foot)).cut(
                cq.Workplane("XY", origin=(an, y0 - 6, foot - 1)).circle(1.6).extrude(5)
            )
            arm = arm.union(base)
        else:
            arm = arm.cut(cq.Workplane(self.carrier))
        out["servo_bracket"] = ("carrier", arm, "aluminum_brushed", AL)
        return out

    @staticmethod
    def servo_bottom() -> float:
        return Y_PLATE - component(SERVO).dims["body_height"] - 5.6  # top of the horn at the crank

    def servo_places(self) -> tuple[Mat, Mat]:
        """The servo in the hinge frame, and its horn turned along the crank."""
        s = component(SERVO).dims
        an, at = CRANK_AXIS
        shaft = s["body_length"] / 2 - s["shaft_offset"]
        y0 = self.servo_bottom()
        body: Mat = (0.0, 1.0, 0.0, an, 0.0, 0.0, 1.0, y0, 1.0, 0.0, 0.0, at - shaft)
        a = math.atan2(LUG[0], LUG[1])  # from t to the crank, about y
        c, sn = math.cos(a), math.sin(a)
        about: Mat = (c, 0.0, sn, an - c * an - sn * at, 0.0, 1.0, 0.0, 0.0,
                      -sn, 0.0, c, at + sn * an - c * at)  # fmt: skip
        return body, _mul(about, body)


def _inside(b: _Builder) -> None:
    """Base, deck and the equipment in the middle."""
    cq, line = b.cq, b.line
    one: Mat = (1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0)
    r_base = line.at(line.phi_of(PLINTH_Z), 0.0)[0]
    r_deck = line.at(line.phi_of(SKIRT_Z), line.th)[0] - 2.0

    def add(kind: str, solid: Any, mat: str, dens: float) -> None:
        b.put(kind, "base", solid.val(), mat, one, dens, kind)

    disc = cq.Workplane("XY", origin=(0, 0, 5)).circle(r_base + 4).extrude(8.2)
    add("base_plate", disc.edges("%CIRCLE").fillet(2.0), b.low, AL)
    feet = cq.Workplane("XY").polarArray(r_base - 16, 30, 360, SECTORS).circle(9).extrude(5)
    add("feet", feet, "rubber_black", 1.15)
    posts = cq.Workplane("XY", origin=(0, 0, 13.2)).polarArray(r_deck - 34, 30, 360, SECTORS)
    add("deck_posts", posts.circle(4).extrude(33.8), "steel_zinc", STEEL)
    deck = cq.Workplane("XY", origin=(0, 0, 47)).circle(r_deck).extrude(3.0)
    deck = deck.faces(">Z").workplane().polarArray(r_deck - 46, 0, 360, 12).hole(9.0)
    add("deck", deck, "aluminum_brushed", AL)
    top = line.at(math.acos(7.5 / line.a), line.th)[1]  # under the lens at the rim of the mast
    drum = cq.Workplane("XY", origin=(0, 0, 50)).circle(34).extrude(52).faces(">Z").chamfer(4)
    for slot in (62, 74, 86):
        drum = drum.cut(cq.Workplane("XY", origin=(0, 0, slot)).circle(40).circle(31).extrude(3.0))
    add("core_drum", drum, b.low, AL)
    mast = cq.Workplane("XY", origin=(0, 0, 102)).circle(7).extrude(top - 102)
    add("core_mast", mast, "steel_polished", STEEL)
    ring = cq.Workplane("XY")
    zs = [110.0 + k * (top - 138.0) / 4 for k in range(5)]
    for k, z in enumerate(zs):
        disc = cq.Workplane("XY", origin=(0, 0, z)).circle(26 - 3 * k).circle(7).extrude(5)
        ring = disc if k == 0 else ring.union(disc)
    b.put("core_fins", "base", cq.Compound.makeCompound(ring.solids().vals()), b.accent, one, AL,
          "core_fins")  # fmt: skip
    glow = [
        cq.Workplane("XY", origin=(0, 0, z + 5)).circle(22 - 3 * k).circle(7).extrude(2.5).val()
        for k, z in enumerate(zs)
    ]
    b.put("core_lights", "base", cq.Compound.makeCompound(glow), "emissive_soft", one, ABS,
          "core_lights")  # fmt: skip
    lens = line.ring(
        cq, line.step(math.acos(LENS_R / line.a), b.p["gap"] / 2), math.pi / 2, 0, line.th
    )
    add("top_lens", lens, "emissive_soft", 1.19)


def sequence(p: dict[str, float]) -> list[dict[str, Any]]:
    """Crowns first, then the petals, every second sector a little later; the same way back."""
    even, odd = range(0, SECTORS, 2), range(1, SECTORS, 2)

    def pose(ce: float, co: float, pe: float, po: float) -> dict[str, float]:
        out = {}
        for which, c, q in ((even, ce, pe), (odd, co, po)):
            for i in which:
                out[f"C{i + 1}"], out[f"P{i + 1}"] = c * p["crown_angle"], q * p["petal_angle"]
        return out

    opening = [(0.0, (0, 0, 0, 0)), (1.0, (0.6, 0, 0, 0)), (1.8, (1, 0.6, 0, 0)),
               (2.6, (1, 1, 0.45, 0)), (3.6, (1, 1, 1, 0.55)), (4.4, (1, 1, 1, 1)),
               (5.6, (1, 1, 1, 1))]  # fmt: skip
    keys = [{"t": t, "angles": pose(*q)} for t, q in opening]
    end = 5.6 + 4.4
    keys += [{"t": round(end - t, 3), "angles": pose(*q)} for t, q in reversed(opening[:-2])]
    return [{"name": "open_close", "label": "Open and close", "keys": keys}]


def build(params: dict[str, Any]) -> Design:
    p = bounded(params, PARAMS)
    b = _Builder(p)
    cq = b.cq
    panels = _panels(b)
    _inside(b)
    hinges = {
        "petal": _Hinge(b, 0.0, panels["skirt_panel"], panels["petal_panel"]),
        "crown": _Hinge(b, CROWN_AT, panels["petal_panel"], panels["crown_panel"]),
    }
    kit = {
        k: {n: (w, s.val(), m, d) for n, (w, s, m, d) in h.solids(
            50.0 - HINGE_Z if k == "petal" else None).items()}
        for k, h in hinges.items()
    }  # fmt: skip
    joints: list[Joint] = []
    pins: list[Pin] = []
    links = ["base"]
    screw_len = 4.0
    for i in range(SECTORS):
        turn = _turn_z(i * 360.0 / SECTORS)
        axis = _point(turn, (0.0, 1.0, 0.0))
        petal, crown = f"petal{i + 1}", f"crown{i + 1}"
        for kind, link, mat in (
            ("plinth_panel", "base", b.low), ("skirt_panel", "base", b.low),
            ("petal_panel", petal, b.wall), ("crown_panel", crown, b.wall),
            ("petal_trim", petal, b.accent), ("crown_trim", crown, b.accent),
        ):  # fmt: skip
            b.put(kind, link, panels[kind], mat, turn, AL if "trim" in kind else ABS,
                  f"{kind}_{i + 1}")  # fmt: skip
        for which, carrier, moving, letter, top in (
            ("petal", "base", petal, "P", p["petal_angle"]),
            ("crown", petal, crown, "C", p["crown_angle"]),
        ):
            h = hinges[which]
            m = _mul(turn, h.frame)
            crank, rod = f"{moving}_crank", f"{moving}_rod"
            where = {"carrier": carrier, "moving": moving, "crank": crank, "rod": rod}
            for kind, (part_of, solid, mat, dens) in kit[which].items():
                b.put(f"{which}_{kind}", where[part_of], solid, mat, m, dens,
                      f"{which}_{kind}_{i + 1}")  # fmt: skip
            body, horn = h.servo_places()
            b.lib(SERVO, _mul(m, body), {"horn": crank}, carrier)
            b.parts[-2].placement = horn_m = _mul(m, horn)  # the horn points along the crank
            b.parts[-2].shape = _moved(cq, b.parts[-2].local, horn_m)
            s = component(SERVO).dims
            mid = CRANK_AXIS[1] - (s["body_length"] / 2 - s["shaft_offset"])
            y_tab = h.servo_bottom() + s["tab_height"] + 2.4
            for dt in (-1, 1):  # servo ears: heads towards the horn
                at = (CRANK_AXIS[0], y_tab, mid + dt * s["mount_hole_pitch"] / 2)
                face: Mat = (1.0, 0.0, 0.0, at[0], 0.0, 0.0, 1.0, at[1], 0.0, -1.0, 0.0, at[2])
                b.lib("screw_m2", _mul(m, face), {}, carrier, length=5.0)
            for y, t_at, link in (
                (-9.0, -8.15, carrier),
                (9.0, -8.15, carrier),
                (0.0, 8.15, moving),
            ):
                out: Mat = (0.0, 0.0, 1.0, -0.2, 0.0, 1.0, 0.0, y, -1.0, 0.0, 0.0, t_at)
                b.lib("screw_m2", _mul(m, out), {}, link, length=screw_len)
            o = _point(m, (0.0, 0.0, 0.0))
            a = _point(m, (CRANK_AXIS[0], 0.0, CRANK_AXIS[1]))
            c = _point(m, (CRANK_AXIS[0] + LUG[0], 0.0, CRANK_AXIS[1] + LUG[1]))
            name = f"{letter}{i + 1}"
            joints += [
                Joint(name, carrier, moving, o, axis, 0.0, top),
                Joint(
                    f"{name}_crank",
                    carrier,
                    crank,
                    a,
                    axis,
                    0.0,
                    top,
                    driver=SERVO,
                    follows=(name, 1.0),
                ),
                Joint(f"{name}_rod", crank, rod, c, axis, -top, 0.0, follows=(name, -1.0)),
            ]
            end = _point(m, (LUG[0], 0.0, LUG[1]))
            pins.append(Pin(f"{name}_pin", rod, moving, end, axis, play=0.15))
            links += [moving, crank, rod]
    b.features = _features(p)
    _board(b)
    return Design(
        "opening panel enclosure",
        b.parts,
        joints,
        links,
        b.features,
        notes=[
            "Generic equipment enclosure; dimensions are parameters, not a product copy.",
            "Each servo moves its panel through a parallelogram linkage: servo, crank and panel "
            "turn by the same angle, the push rod keeps its direction.",
            "Servo cables, wiring and the seals between the panels are not modelled.",
            "Collisions along the opening motion were checked with exact solids for the default "
            "sizes and for combinations of the smallest and largest ones, not for this build.",
        ],
        dimensions=_dimensions(p),
        mass_basis="printed ABS panels, aluminium brackets and frame as solid bodies; servos and "
        "electronics at datasheet mass",
        motions=sequence(p),
        pins=pins,
    )


def _board(b: _Builder) -> None:
    """Controller on spacers and battery in a cradle, both on the deck and clear of the brackets."""
    cq = b.cq
    one: Mat = (*_turn_z(0.0)[:3], 0.0, *_turn_z(0.0)[4:7], 0.0, 0.0, 0.0, 1.0, 0.0)
    for cid, x, y, z in (("esp32_devkitc", -27.0, 40.0, 53.0),
                         ("pack_2s_18650", -20.5, -60.5, 50.0)):  # fmt: skip
        b.lib(cid, (1.0, 0.0, 0.0, x, 0.0, 1.0, 0.0, y, 0.0, 0.0, 1.0, z), {}, "base")
    posts = cq.Workplane("XY", origin=(0, 54, 50)).rect(48, 14, forConstruction=True).vertices()
    b.put("board_spacers", "base", posts.circle(2.5).extrude(3.0).val(), "brass", one, 8.5,
          "board_spacers")  # fmt: skip
    cradle = (
        cq.Workplane("XY", origin=(0, -50, 50)).rect(46, 26).extrude(14.0).edges("|Z").fillet(2)
    )
    cradle = cradle.cut(cq.Workplane("XY", origin=(0, -50, 49)).rect(43, 23).extrude(20))
    b.put("battery_cradle", "base", cradle.val(), b.low, one, ABS, "battery_cradle")


def _features(p: dict[str, float]) -> list[dict[str, Any]]:
    shape = {"radius": "radius", "height": "dome_height"}
    return [
        {"name": "Shell", "kind": "revolve", "drives": shape,
         "dims": {"radius": p["radius"], "height": p["dome_height"]}},
        {"name": "Panel split", "kind": "cut", "drives": {"gap": "gap", "thickness": "thickness"},
         "dims": {"gap": p["gap"], "thickness": p["thickness"], "panels": 4.0 * SECTORS}},
        {"name": "Petal hinges", "kind": "hinge", "drives": {"angle": "petal_angle"},
         "dims": {"angle": p["petal_angle"]}},
        {"name": "Crown hinges", "kind": "hinge", "drives": {"angle": "crown_angle"},
         "dims": {"angle": p["crown_angle"]}},
        {"name": "Linkages", "kind": "linkage", "drives": {},
         "dims": {"crank": round(math.hypot(*LUG), 2), "rod": round(math.hypot(*CRANK_AXIS), 2)}},
    ]  # fmt: skip


def _dimensions(p: dict[str, float]) -> list[dict[str, Any]]:
    r, top = p["radius"], HINGE_Z + p["dome_height"]
    return [
        {"param": "radius", "link": "base", "from": (0, 0, HINGE_Z), "to": (r, 0, HINGE_Z),
         "out": (0, 0, -HINGE_Z - 20), "kind": "radius"},
        {"param": "dome_height", "link": "base", "from": (0, 0, HINGE_Z), "to": (0, 0, top),
         "out": (0, -r - 40, 0), "kind": "linear"},
    ]  # fmt: skip
