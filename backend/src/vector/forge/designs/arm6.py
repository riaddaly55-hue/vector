"""B1: a generic desktop 6-axis robot arm, detailed (Directive #5 item B1).

Every part is real CadQuery/OpenCascade geometry: filleted housings with proud cover plates
(panel lines), flange adaptors, six library actuators (5 steppers and a serial bus servo), ISO
fasteners at every mount, bearings, cable runs swept along splines with clips, amber warning
labels, and a suction gripper with a three-convolution bellows. Each part belongs to one
kinematic link; joints are given at the zero pose in the world frame (mm, Z up) so a viewer can
animate them by products of exponentials.

Zero pose: upper arm vertical, forearm horizontal along +X, tool pointing down.
"""

from __future__ import annotations

import functools
import math
from collections import OrderedDict
from collections.abc import Callable, Sequence
from dataclasses import replace
from typing import Any

from vector.forge.designs import PARAM, Design, DesignPart, Joint, bounded
from vector.forge.library import get as component
from vector.forge.library.build import build_shared as build_component

PARAMS: dict[str, PARAM] = {
    "upper_arm_length": (220.0, 160.0, 320.0, "mm", "Upper arm length (J2 to J3)"),
    # shorter than 185 mm the wrist fork would run into the J4 bearing
    "forearm_length": (215.0, 185.0, 315.0, "mm", "Forearm length (J3 to J5)"),
    "base_diameter": (124.0, 104.0, 170.0, "mm", "Base tower diameter"),
    "arm_width": (40.0, 30.0, 56.0, "mm", "Upper arm thickness"),
    "housing_fillet": (8.0, 3.0, 14.0, "mm", "Housing edge fillet"),
    "plate_size": (190.0, 150.0, 260.0, "mm", "Base plate size"),
    "finish": (0.0, 0.0, 1.0, "", "Finish: 0 silver/graphite, 1 white/amber"),
}

# Directive #5 item B1 minimums, checked on every build
MINIMUMS = {"joints": 6, "parts": 40, "motors": 6, "fasteners": 24}

SHOULDER_Z = 107 + 18 + 55.0  # J2 axis height
AL, STEEL, ABS, RUBBER, BRASS = 2.70, 7.85, 1.05, 1.15, 8.5  # g/cm3


def _cq() -> Any:
    import cadquery as cq

    return cq


def _rot_to(cq: Any, shape: Any, to: tuple[float, float, float]) -> Any:
    """Rotate a shape so its +Z axis points along `to` (about the origin)."""
    z = cq.Vector(0, 0, 1)
    t = cq.Vector(*to).normalized()
    axis = z.cross(t)
    dot = max(-1.0, min(1.0, z.dot(t)))
    if axis.Length < 1e-9:
        return shape if dot > 0 else shape.rotate(cq.Vector(0, 0, 0), cq.Vector(1, 0, 0), 180)
    return shape.rotate(cq.Vector(0, 0, 0), axis, math.degrees(math.acos(dot)))


def _place_matrix(
    to: tuple[float, float, float], at: tuple[float, float, float], spin: float = 0.0
) -> tuple[float, ...]:
    """The transform `_place` applies, as a row-major 3x4 matrix (spin about Z, +Z onto `to`,
    then translate)."""

    def rot(axis: tuple[float, float, float], deg: float) -> list[list[float]]:
        x, y, z = axis
        n = math.sqrt(x * x + y * y + z * z)
        x, y, z = x / n, y / n, z / n
        c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
        C = 1 - c
        return [
            [c + x * x * C, x * y * C - z * s, x * z * C + y * s],
            [y * x * C + z * s, c + y * y * C, y * z * C - x * s],
            [z * x * C - y * s, z * y * C + x * s, c + z * z * C],
        ]

    def mul(a: list[list[float]], b: list[list[float]]) -> list[list[float]]:
        return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]

    m = rot((0, 0, 1), spin) if spin else [[1.0, 0, 0], [0, 1.0, 0], [0, 0, 1.0]]
    tn = math.sqrt(sum(v * v for v in to))
    t = (to[0] / tn, to[1] / tn, to[2] / tn)
    axis = (-t[1], t[0], 0.0)  # z x t
    dot = max(-1.0, min(1.0, t[2]))
    if math.hypot(axis[0], axis[1]) < 1e-9:
        if dot < 0:
            m = mul(rot((1, 0, 0), 180), m)
    else:
        m = mul(rot(axis, math.degrees(math.acos(dot))), m)
    return tuple(v for i in range(3) for v in (*m[i], float(at[i])))


def _place(
    cq: Any,
    shape: Any,
    to: tuple[float, float, float],
    at: tuple[float, float, float],
    spin: float = 0.0,
) -> Any:
    s = shape.rotate(cq.Vector(0, 0, 0), cq.Vector(0, 0, 1), spin) if spin else shape
    return _rot_to(cq, s, to).translate(cq.Vector(*at))


_FILLET_FAILED: list[str] = []  # fillets OpenCascade refused in the current build


def _fillet(wp: Any, sel: str, r: float) -> Any:
    try:
        return wp.edges(sel).fillet(r)
    except Exception:  # OpenCascade refuses some fillets; keep the sharp body, report it
        _FILLET_FAILED.append(f"{sel} r{r:g}")
        return wp


_KEPT = 160  # shapes kept between two builds of a warm worker


def _keep(make: Callable[..., Any]) -> Callable[..., Any]:
    """Keep the shapes of a function of plain numbers: changing one dimension leaves most of the
    arm as it was. A fillet that was refused is reported again with the kept shape."""
    kept: OrderedDict[Any, tuple[Any, list[str]]] = OrderedDict()

    @functools.wraps(make)
    def get(*args: Any, **named: Any) -> Any:
        key = (args, tuple(sorted(named.items())))
        if key in kept:
            kept.move_to_end(key)
            shape, refused = kept[key]
            _FILLET_FAILED.extend(refused)
            return shape
        before = len(_FILLET_FAILED)
        shape = make(*args, **named)
        kept[key] = (shape, _FILLET_FAILED[before:])
        if len(kept) > _KEPT:
            kept.popitem(last=False)
        return shape

    return get


class _Builder:
    def __init__(self, p: dict[str, float]) -> None:
        self.cq = _cq()
        self.p = p
        self.parts: list[DesignPart] = []
        self.features: list[dict[str, Any]] = []
        self.n: dict[str, int] = {}
        self.drills: list[tuple[str, Any]] = []  # a hole for every screw: link, cylinder
        white = p["finish"] >= 0.5
        self.housing = "paint_gloss_white" if white else "aluminum_anodized_silver"
        self.accent = "anodized_orange" if white else "anodized_dark"
        self.cover = "anodized_dark" if white else "gunmetal"

    def add(
        self,
        name: str,
        link: str,
        shape: Any,
        material: str,
        kind: str | None = None,
        density: float | None = AL,
    ) -> None:
        self.parts.append(DesignPart(name, link, shape, material, kind or name, density))

    def feature(
        self, name: str, kind: str, drives: dict[str, str] | None = None, **dims: float
    ) -> None:
        """``drives``: which design parameter sets a dimension (dimension name -> parameter)."""
        self.features.append({"name": name, "kind": kind, "dims": dims, "drives": drives or {}})

    def lib(
        self,
        cid: str,
        link: str,
        to: tuple[float, float, float],
        at: tuple[float, float, float],
        spin: float = 0.0,
        tag: str = "",
        **over: float,
    ) -> None:
        comp = component(cid)
        k = self.n.get(cid, 0) + 1
        self.n[cid] = k
        matrix = _place_matrix(to, at, spin)
        key = cid + "".join(f";{a}={over[a]:g}" for a in sorted(over))
        for sub, shape, mat in build_component(cid, **over):
            placed = _place(self.cq, shape, to, at, spin)
            name = f"{tag or cid}_{k}/{sub}"
            self.parts.append(
                DesignPart(
                    name,
                    link,
                    placed,
                    mat,
                    cid,
                    None,
                    comp.mass_g,
                    cid,
                    local=shape,
                    placement=matrix,
                    mesh_key=f"{key}/{sub}",
                )
            )

    def wire(
        self,
        name: str,
        link: str,
        a: tuple[Point, Point],
        b: tuple[Point, Point],
        via: Sequence[Point] = (),
        r: float = 2.6,
        straight: tuple[Point, Point] | None = None,
    ) -> None:
        """A cable from one surface to another: a gland at each end (point, outward normal)
        and the cable between them, square to both surfaces. ``straight`` is a stretch that
        lies flat, with ``via`` after it."""
        cq = self.cq
        cable = _wire(cq, a, b, tuple(via), r, straight)
        self.add(name, link, cable, "rubber_black", density=RUBBER)
        # the mesh of a kept cable is kept too (it is the slowest one of the arm)
        self.parts[-1].mesh_key = f"wire:{(a, b, tuple(via), r, straight)!r}"
        for i, (at, normal) in enumerate((a, b), 1):
            gland = _place(cq, _gland(cq, r).val(), normal, at)
            self.add(f"{name}_gland_{i}", link, gland, "plastic_black", "cable_gland", ABS)

    def screw(
        self,
        size: str,
        length: float,
        link: str,
        normal: tuple[float, float, float],
        at: tuple[float, float, float],
    ) -> None:
        self.lib(f"screw_{size}", link, normal, at, length=length)
        r = float(size[1:].replace("_", ".")) / 2 + 0.02
        hole = self.cq.Workplane("XY", origin=(0, 0, -length - 0.5)).circle(r).extrude(length + 0.5)
        self.drills.append((link, _place(self.cq, hole.val(), normal, at)))

    def drill(self) -> None:
        """Cut the hole of every screw into the parts it goes through and into."""
        holes = [(link, h, _box(h)) for link, h in self.drills]
        for i, p in enumerate(self.parts):
            if p.library or p.material == "rubber_black":  # cables: no screw goes through
                continue
            bb = _box(p.shape)
            mine = [h for link, h, hb in holes if link == p.link and _touch(bb, hb)]
            if mine:
                self.parts[i] = replace(p, shape=p.shape.cut(*mine))


def _box(shape: Any) -> tuple[float, ...]:
    """A quick box, a little too large at most, which is enough to pick the holes: (x, y, z) of
    the low corner, then of the high one."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    box = Bnd_Box()
    BRepBndLib.Add_s(shape.wrapped, box, False)
    return tuple(box.Get())


def _touch(a: tuple[float, ...], b: tuple[float, ...]) -> bool:
    return all(a[i] < b[i + 3] and b[i] < a[i + 3] for i in range(3))


@_keep
def _rounded_box(
    cq: Any,
    x: tuple[float, float],
    y: tuple[float, float],
    z: tuple[float, float],
    r: float,
    top: float = 0.0,
) -> Any:
    b = (
        cq.Workplane("XY")
        .box(x[1] - x[0], y[1] - y[0], z[1] - z[0], centered=False)
        .translate((x[0], y[0], z[0]))
    )
    if r:
        b = _fillet(b, "|Z", r)
    if top:
        b = _fillet(b, ">Z", top)
    return b


@_keep
def _link_profile(cq: Any, r0: float, r1: float, length: float, y0: float, width: float) -> Any:
    """A two-hub link in the XZ plane from z=0 to z=length, extruded from y0 by -width."""
    k = 0.86
    wp = (
        cq.Workplane("XZ", origin=(0, y0, 0))
        .polyline([(-r0 * k, 0), (r0 * k, 0), (r1 * k, length), (-r1 * k, length)])
        .close()
        .extrude(width)
    )
    hub0 = cq.Workplane("XZ", origin=(0, y0, 0)).circle(r0).extrude(width)
    hub1 = cq.Workplane("XZ", origin=(0, y0, 0)).center(0, length).circle(r1).extrude(width)
    return wp.union(hub0).union(hub1)


BORE_J2, BORE_J3 = 11.0, 9.0  # bearing-seat bores in the upper arm hubs (radius, mm)
JUNCTION_FILLET = 8.0  # web-to-hub fillet of the upper arm (mm)


@_keep
def upper_arm(cq: Any, length: float, width: float, fillet: float, y0: float = 0.0) -> Any:
    """The upper arm link with J2 at the origin and J3 at z = length: a two-hub profile with
    filleted web-to-hub junctions and outline edges, bearing-seat bores through both hubs and
    two lightening holes in the web, their edges broken with 1 mm fillets."""
    # the concave web-to-hub junctions get a real fillet (a sharp re-entrant corner is a stress
    # raiser the FEA shows growing with every mesh refinement), then the outline edges
    profile = _fillet(_link_profile(cq, 40, 34, length, y0, width), "|Y", JUNCTION_FILLET)
    arm = _fillet(profile, "#Y", fillet)
    holes = (
        cq.Workplane("XZ", origin=(0, y0 + 1, 0))
        .pushPoints([(0, 0)])
        .circle(BORE_J2)
        .pushPoints([(0, length)])
        .circle(BORE_J3)
        .pushPoints([(0, length * 0.38)])
        .circle(13.0)
        .pushPoints([(0, length * 0.66)])
        .circle(10.0)
        .extrude(width + 2)
    )
    cut = arm.cut(holes)
    # break the new hole edges (the small circles in the two side faces)
    edges = [e for e in cut.edges("%CIRCLE").vals() if e.radius() < 20.0]
    try:
        return cut.newObject(edges).fillet(1.0)
    except Exception:  # OpenCascade refuses some fillets; keep the sharp holes
        return cut


Point = tuple[float, float, float]


def _sweep(cq: Any, path: Any, start: Any, tangent: Any, r: float) -> Any:
    """A round cable along a path."""
    side = tangent.cross(cq.Vector(0, 0, 1))
    xdir = side.normalized() if abs(tangent.z) < 0.95 else cq.Vector(1, 0, 0)
    plane = cq.Plane(origin=start, xDir=xdir, normal=tangent)
    return cq.Workplane(plane).circle(r).sweep(path, isFrenet=False, transition="round")


def _bend(cq: Any, a: Any, from_: Any, b: Any, to: Any) -> Any:
    """A round bend from ``a`` along ``from_`` to ``b`` along ``to``: a Bézier curve with the
    handles of a circular arc of that turning angle, so the cable is never bent sharply."""
    turn = math.acos(max(-1.0, min(1.0, from_.dot(to))))
    k = (b - a).Length / (3 * math.cos(turn / 4) ** 2)
    return cq.Edge.makeBezier([a, a + from_ * k, b - to * k, b])


@_keep
def _wire(
    cq: Any,
    a: tuple[Point, Point],
    b: tuple[Point, Point],
    via: tuple[Point, ...],
    r: float,
    straight: tuple[Point, Point] | None,
) -> Any:
    """The cable of ``_Builder.wire`` between two (point, outward normal)."""
    v = cq.Vector
    out, back = v(*a[1]), v(*b[1]) * -1
    p0, p1 = v(*a[0]), v(*b[0])
    start, end = p0 + out * GLAND, p1 - back * GLAND
    stops = [(v(*p), None) for p in via] + [(end, back)]
    edges = [cq.Edge.makeLine(p0, start)]
    here, along = start, out
    if straight:
        p, q = v(*straight[0]), v(*straight[1])
        flat = (q - p).normalized()
        edges += [_bend(cq, here, along, p, flat), cq.Edge.makeLine(p, q)]
        here, along = q, flat
    for i, (p, way) in enumerate(stops):
        if way is None:  # a point in between: on towards the next one
            way = (stops[i + 1][0] - here).normalized()
        edges.append(_bend(cq, here, along, p, way))
        here, along = p, way
    edges.append(cq.Edge.makeLine(end, p1))
    path = cq.Workplane("XY").newObject([cq.Wire.assembleEdges(edges)])
    return _sweep(cq, path, p0, out, r).val()


def _cable(cq: Any, pts: Sequence[Point], r: float = 3.2) -> Any:
    path = cq.Workplane("XY").spline([cq.Vector(*p) for p in pts], includeCurrent=False)
    start, nxt = cq.Vector(*pts[0]), cq.Vector(*pts[1])
    return _sweep(cq, path, start, (nxt - start).normalized(), r)


PILOT, SHAFT = 11.1, 2.6  # holes for the centring rim and the shaft of the steppers (radius, mm)
GLAND = 8.0  # height of a cable gland (mm)


@_keep
def _gland(cq: Any, r: float) -> Any:
    """A cable gland standing on z = 0: a hexagon with a rounded cap nut round the cable."""
    base = cq.Workplane("XY").polygon(6, 2 * r + 7.5).extrude(3.0)
    cap = _fillet(cq.Workplane("XY", origin=(0, 0, 3)).circle(r + 2.6).extrude(5.0), ">Z", 1.4)
    return base.union(cap).cut(cq.Workplane("XY", origin=(0, 0, -1)).circle(r).extrude(10.0))


def _bore(cq: Any, wp: Any, at: Point, along: Point, r: float, depth: float) -> Any:
    """Cut a round hole of radius ``r`` that starts 1 mm before ``at`` and goes ``along``."""
    drill = cq.Workplane("XY", origin=(0, 0, -1)).circle(r).extrude(depth + 1)
    return wp.cut(cq.Workplane(obj=_place(cq, drill.val(), along, at)))


def _axle(
    cq: Any, at: Point, along: Point, steps: Sequence[tuple[float, float]], shaft: float
) -> Any:
    """A stepped shaft from ``at``: (length, radius) of each step. The motor's shaft sits in a
    hole ``shaft`` mm deep in its first end."""
    axle: Any = None
    z = 0.0
    for length, r in steps:
        step = cq.Workplane("XY", origin=(0, 0, z)).circle(r).extrude(length)
        axle, z = (step if axle is None else axle.union(step)), z + length
    hole = cq.Workplane("XY", origin=(0, 0, -1)).circle(SHAFT - 0.05).extrude(shaft + 1)
    return _place(cq, axle.cut(hole).val(), along, at)


def _bush(cq: Any, at: Point, along: Point, inner: float, outer: float, length: float) -> Any:
    ring = cq.Workplane("XY").circle(outer).circle(inner).extrude(length)
    return _place(cq, ring.val(), along, at)


@_keep
def _label(
    cq: Any, at: tuple[float, float, float], normal: tuple[float, float, float], size: float = 18.0
) -> Any:
    tri = (
        cq.Workplane("XY")
        .polyline([(-size / 2, -size * 0.36), (size / 2, -size * 0.36), (0, size * 0.5)])
        .close()
        .extrude(0.5)
    )
    tri = _fillet(tri, "|Z", 1.2)
    return _place(cq, tri.val(), normal, at)


def _dimensions(
    p: dict[str, float], z2: float, z3: float, y_in: float, y_out: float, yc: float
) -> list[dict[str, Any]]:
    """The driving dimensions, each measured between two points of the geometry it sets."""
    r, s, x5 = p["base_diameter"] / 2, p["plate_size"] / 2, p["forearm_length"]

    def dim(
        param: str, link: str, a: Any, b: Any, out: Any, kind: str = "linear"
    ) -> dict[str, Any]:
        return {"param": param, "link": link, "from": a, "to": b, "out": out, "kind": kind}

    zf = z2 + p["upper_arm_length"] * 0.5
    side = 0.86 * 37.0  # the web's half width at mid length (_link_profile)
    return [
        dim("upper_arm_length", "link2", (0, y_out, z2), (0, y_out, z3), (-95, 0, 0)),
        dim("forearm_length", "link3", (0, yc, z3), (x5, yc, z3), (0, 0, 75)),
        dim("base_diameter", "base", (-r, 0, 60), (r, 0, 60), (0, -r - 45, 0), "diameter"),
        dim("arm_width", "link2", (0, y_out, z3), (0, y_in, z3), (0, 0, 62)),
        dim(
            "housing_fillet", "link2", (side, y_out, zf), (side, y_out, zf), (55, -10, 0), "radius"
        ),
        dim("plate_size", "base", (-s, -s, 0), (s, -s, 0), (0, -35, 0)),
    ]


def pick_and_place(p: dict[str, float]) -> list[dict[str, Any]]:
    """Down to the left, take, over to the right, put down, back: the cup looks down at every
    stop, for every length of the arm. The angles follow from the triangle of the two links."""
    up, fore = p["upper_arm_length"], p["forearm_length"]
    cup = 161.6  # mm from the wrist down to the lip of the cup, as built
    reach = 0.8 * (up + fore)

    def stop(j1: float, tip: float, turn: float) -> dict[str, float]:
        rise = tip + cup - SHOULDER_Z  # of the wrist over the shoulder
        far = math.hypot(reach, rise)
        elbow = math.acos((up**2 + fore**2 - far**2) / (2 * up * fore))
        first = math.acos((up**2 + far**2 - fore**2) / (2 * up * far))
        j2 = math.degrees(math.atan2(rise, reach) + first) - 90.0
        j3 = math.degrees(elbow) - 90.0
        a = {"J1": j1, "J2": j2, "J3": j3, "J4": 0.0, "J5": -j2 - j3, "J6": turn}
        return {k: round(v, 3) for k, v in a.items()}

    rest = dict.fromkeys(("J1", "J2", "J3", "J4", "J5", "J6"), 0.0)
    high, low = 180.0, 90.0
    steps: list[tuple[float, dict[str, float]]] = [
        (0.0, rest), (1.6, stop(45, high, 0)), (2.4, stop(45, low, 0)), (2.8, stop(45, low, 0)),
        (3.6, stop(45, high, 0)), (6.0, stop(-45, high, 90)), (6.8, stop(-45, low, 90)),
        (7.2, stop(-45, low, 90)), (8.0, stop(-45, high, 90)), (10.0, rest),
    ]  # fmt: skip
    return [{"name": "pick_and_place", "label": "Pick and place",
             "keys": [{"t": t, "angles": a} for t, a in steps]}]  # fmt: skip


def build(params: dict[str, Any] | None = None) -> Design:
    p = bounded(params or {}, PARAMS)
    _FILLET_FAILED.clear()
    b = _Builder(p)
    cq = b.cq
    L2, L3, R = p["upper_arm_length"], p["forearm_length"], p["base_diameter"] / 2
    W, F, S = p["arm_width"], p["housing_fillet"], p["plate_size"]
    wall = 4.0

    # ---- base: plate, tower with flange, J1 motor and bearing --------------------------------
    plate = _rounded_box(cq, (-S / 2, S / 2), (-S / 2, S / 2), (0, 8), 14, 1.5)
    hole = S / 2 - 14
    plate = (
        plate.faces(">Z")
        .workplane()
        .pushPoints([(hole, hole), (-hole, hole), (hole, -hole), (-hole, -hole)])
        .hole(6.6)
    )
    b.add("base_plate", "base", plate.val(), b.cover, density=AL)
    b.feature("base_plate", "box", {"size": "plate_size"}, size=S, thickness=8.0)
    for sx in (-1, 1):
        for sy in (-1, 1):
            b.lib("washer_m6", "base", (0, 0, 1), (sx * hole, sy * hole, 8.0))
            b.screw("m6", 16.0, "base", (0, 0, 1), (sx * hole, sy * hole, 9.6))
    flange = cq.Workplane("XY", origin=(0, 0, 8)).circle(R + 9).extrude(6)
    flange = _fillet(flange, ">Z", 1.5)
    tower = cq.Workplane("XY", origin=(0, 0, 14)).circle(R).extrude(86)
    tower = _fillet(tower, ">Z", 6)
    inner = cq.Workplane("XY", origin=(0, 0, 8 + wall)).circle(R - wall).extrude(100 - 2 * wall - 8)
    groove = cq.Workplane("XY", origin=(0, 0, 56)).circle(R + 1).circle(R - 0.7).extrude(0.8)
    tower = flange.union(tower).cut(inner).cut(groove)
    tower = _bore(cq, tower, (0, 0, 100), (0, 0, -1), 15.6, 6)
    b.add("base_tower", "base", tower.val(), b.housing)
    b.feature(
        "base_tower",
        "cylinder",
        {"diameter": "base_diameter"},
        diameter=2 * R,
        height=92.0,
        wall=wall,
    )
    for i in range(6):
        a = math.radians(30 + 60 * i)
        b.screw(
            "m4", 10.0, "base", (0, 0, 1), ((R + 4.5) * math.cos(a), (R + 4.5) * math.sin(a), 14.0)
        )
    b.lib("nema17_48", "base", (0, 0, 1), (0, 0, 8 + wall), tag="J1_motor")
    b.lib("bearing_6806", "base", (0, 0, 1), (0, 0, 100.0))
    b.add(
        "base_label",
        "base",
        _label(cq, (R + 0.05, 0, 40), (1, 0, 0)),
        "plastic_yellow",
        density=ABS,
    )

    # ---- link1: turret and shoulder block, J2 flange and motor ---------------------------------
    z2 = SHOULDER_Z
    axle = _axle(cq, (0, 0, 64), (0, 0, 1), [(26, 8.0), (17, 14.95)], 23)
    b.add("J1_axle", "link1", axle, "steel_polished", density=STEEL)
    turret = cq.Workplane("XY", origin=(0, 0, 107)).circle(R - 2).extrude(18)
    turret = _fillet(turret, ">Z or <Z", 2.5)
    block = _rounded_box(cq, (-44, 44), (-50, 50), (125, z2 + 35), 16, 12)
    shoulder = turret.union(block)
    shoulder = _bore(cq, shoulder, (0, 50, z2), (0, -1, 0), SHAFT, 20)
    shoulder = _bore(cq, shoulder, (0, -50, z2), (0, 1, 0), 12.0, 95)
    b.add("turret", "link1", shoulder.val(), b.housing)
    for i, y in enumerate((-50.0, 30.0), 1):
        bush = _bush(cq, (0, y, z2), (0, 1, 0), 10.0, 12.0, 12.0)
        b.add(f"J2_bushing_{i}", "link1", bush, "brass", "J2_bushing", BRASS)
    b.feature("turret", "rounded_box", length=88.0, width=100.0, height=z2 + 35 - 125)
    cover = _fillet(_rounded_box(cq, (44, 46), (-30, 30), (138, z2 + 18), 0), "|X", 6)
    b.add("turret_cover", "link1", cover.val(), b.cover)
    for dy in (-24, 24):
        for dz in (144, z2 + 12):
            b.screw("m3", 8.0, "link1", (1, 0, 0), (46, dy, dz))
    b.add(
        "turret_label",
        "link1",
        _label(cq, (46.05, 0, z2 - 12), (1, 0, 0), 14),
        "plastic_yellow",
        density=ABS,
    )
    fl2 = cq.Workplane("XZ", origin=(0, 50, 0)).center(0, z2).rect(56, 56).extrude(-6)
    fl2 = _fillet(fl2, "|Y", 6)
    fl2 = _bore(cq, fl2, (0, 56, z2), (0, -1, 0), PILOT, 7)
    b.add("J2_flange", "link1", fl2.val(), b.accent)
    for dx in (-23.0, 23.0):
        for dz in (-23.0, 23.0):
            b.screw("m3", 10.0, "link1", (0, 1, 0), (dx, 56, z2 + dz))
    b.lib("nema17_48", "link1", (0, -1, 0), (0, 56 + 48, z2), tag="J2_motor")
    motor17, motor14 = 21.15, 17.6  # half the width of the motor bodies
    b.wire(
        "link1_cable", "link1",
        ((0, 30, z2 + 35), (0, 0, 1)), ((0, 88, z2 + motor17), (0, 0, 1)),
        [(0, 60, z2 + 53)], 3.2,
    )  # fmt: skip

    # ---- link2: upper arm with cover, hub cap, J3 flange and motor, cable with clips ---------
    y_in, y_out = -52.0, -52.0 - W
    arm = upper_arm(cq, L2, W, F, y_in).translate((0, 0, z2))
    b.add("upper_arm", "link2", arm.val(), b.housing)
    axle = _axle(cq, (0, 44, z2), (0, -1, 0), [(96, 9.95), (W, BORE_J2 - 0.05)], 15)
    b.add("J2_axle", "link2", axle, "steel_polished", density=STEEL)
    b.feature(
        "upper_arm",
        "link",
        {"length": "upper_arm_length", "width": "arm_width", "fillet": "housing_fillet"},
        length=L2,
        width=W,
        hub_r0=40.0,
        hub_r1=34.0,
        fillet=F,
    )
    b.feature("upper_arm_bores", "hole", J2_bore=2 * BORE_J2, J3_bore=2 * BORE_J3, edge=1.0)
    b.feature("upper_arm_pockets", "hole", count=2.0, diameter_1=26.0, diameter_2=20.0)
    cov = (
        cq.Workplane("XZ", origin=(0, y_out, 0))
        .polyline([(-24, z2 + 46), (24, z2 + 46), (20, z2 + L2 - 50), (-20, z2 + L2 - 50)])
        .close()
        .extrude(1.6)
    )
    cov = _fillet(cov, "|Y", 5)
    b.add("upper_arm_cover", "link2", cov.val(), b.cover)
    for sx, zz in ((-17, z2 + 54), (17, z2 + 54), (-14, z2 + L2 - 58), (14, z2 + L2 - 58)):
        b.screw("m3", 8.0, "link2", (0, -1, 0), (sx, y_out - 1.6, zz))
    cap = cq.Workplane("XZ", origin=(0, y_out, 0)).center(0, z2).circle(26).extrude(3)
    cap = _fillet(cap, "%CIRCLE", 1.0)
    b.add("J2_cap", "link2", cap.val(), b.accent)
    b.add(
        "upper_arm_label",
        "link2",
        _label(cq, (0, y_out - 1.65, z2 + L2 * 0.5), (0, -1, 0), 14),
        "plastic_yellow",
        density=ABS,
    )
    z3 = z2 + L2
    fl3 = cq.Workplane("XZ", origin=(0, y_out, 0)).center(0, z3).rect(52, 52).extrude(6)
    fl3 = _fillet(fl3, "|Y", 6)
    fl3 = _bore(cq, fl3, (0, y_out - 6, z3), (0, 1, 0), PILOT, 7)
    b.add("J3_flange", "link2", fl3.val(), b.accent)
    for i, y in enumerate((y_out + 1.5, y_in - 9.5), 1):
        bush = _bush(cq, (0, y, z3), (0, 1, 0), 8.0, BORE_J3, 8.0)
        b.add(f"J3_bushing_{i}", "link2", bush, "brass", "J3_bushing", BRASS)
    for dx in (-21.5, 21.5):
        for dz in (-21.5, 21.5):
            b.screw("m3", 10.0, "link2", (0, -1, 0), (dx, y_out - 6, z3 + dz))
    b.lib("nema17_40", "link2", (0, 1, 0), (0, y_out - 6 - 40, z3), tag="J3_motor")

    # the cable leaves the link near the shoulder, runs along its -X side (the tangent line
    # between the r40 and r34 hubs) and ends at the J3 motor; the clips are seated in the link
    def side_x(z: float) -> float:
        return -0.86 * (40.0 - 6.0 * (z - z2) / L2)  # _link_profile web, k = 0.86

    rc, yc2 = 3.2, y_in - W * 0.35  # cable radius and its plane
    off = 12.0  # from the link to the middle of the cable: room for a round bend at the gland
    lo, hi = z2 + 74, z3 - 52
    zg, ym = z2 + 42, y_out - 6 - 26
    b.wire(
        "link2_cable", "link2",
        ((side_x(zg), yc2, zg), (-1, 0, 0)), ((-motor17, ym, z3), (-1, 0, 0)),
        [(-43, (yc2 + y_out) / 2, z3 - 20)], rc,  # round the hub of J3
        straight=((side_x(lo) - off, yc2, lo), (side_x(hi) - off, yc2, hi)),
    )  # fmt: skip
    for t in (0.3, 0.7):
        zk = lo + (hi - lo) * t
        sxk = side_x(zk)
        clip = _rounded_box(
            cq,
            (sxk - off - rc - 2.5, sxk + 1.0),
            (yc2 - rc - 2, yc2 + rc + 2),
            (zk - 4, zk + 4),
            1.2,
        )
        clip = clip.cut(
            cq.Workplane("XY")
            .center(sxk - off, yc2)
            .circle(rc)
            .extrude(12)
            .translate((0, 0, zk - 6))
        )
        b.add(f"cable_clip_{int(t * 10)}", "link2", clip.val(), "plastic_black", density=ABS)

    # ---- link3: elbow and proximal forearm, J4 motor at the back, J4 bearing ----------------
    yc = -31.0  # forearm centre plane
    elbow = cq.Workplane("XZ", origin=(0, -12, 0)).center(0, z3).circle(36).extrude(38)
    beam = _rounded_box(cq, (-60, 110), (-50, -12), (z3 - 24, z3 + 24), 10)
    beam = _fillet(beam, ">Z or <Z", 6)
    # a flat square end for the flange of the J4 motor, up to the plane of the upper arm
    pad = _fillet(_rounded_box(cq, (-60, -51), (yc - 19, yc + 19), (z3 - 26, z3 + 26), 0), "|X", 4)
    fore = elbow.union(beam).union(pad)
    fore = _bore(cq, fore, (-60, yc, z3), (1, 0, 0), 6.3, 171)
    fore = _bore(cq, fore, (110, yc, z3), (-1, 0, 0), 12.8, 7)
    fore = _bore(cq, fore, (0, -50, z3), (0, 1, 0), 8.0, 10)
    b.add("forearm", "link3", fore.val(), b.housing)
    axle = _axle(cq, (0, y_out, z3), (0, 1, 0), [(W + 12, 7.95)], 21)
    b.add("J3_axle", "link3", axle, "steel_polished", density=STEEL)
    b.feature("forearm", "beam", length=170.0, width=38.0, height=48.0)
    # in front of the round elbow, which stands higher than the beam
    top = _rounded_box(cq, (30, 104), (-44, -18), (z3 + 24, z3 + 25.4), 5)
    b.add("forearm_cover", "link3", top.val(), b.cover)
    for xx in (36, 98):
        for yy in (-39, -23):
            b.screw("m3", 6.0, "link3", (0, 0, 1), (xx, yy, z3 + 25.4))
    fl4 = cq.Workplane("YZ", origin=(-60, 0, 0)).center(yc, z3).rect(38, 52).extrude(-6)
    fl4 = _fillet(fl4, "|X", 4)
    fl4 = _bore(cq, fl4, (-66, yc, z3), (1, 0, 0), PILOT, 7)
    b.add("J4_flange", "link3", fl4.val(), b.accent)
    for dy in (-13, 13):  # above and below the motor, not under it
        for dz in (-21.5, 21.5):
            b.screw("m3", 12.0, "link3", (-1, 0, 0), (-66, yc + dy, z3 + dz))
    b.lib("nema14_34", "link3", (1, 0, 0), (-66 - 34, yc, z3), tag="J4_motor")
    b.lib("bearing_6805", "link3", (1, 0, 0), (110.0, yc, z3))
    b.wire(
        "link3_cable", "link3",
        ((-44, yc, z3 + 24), (0, 0, 1)), ((-84, yc, z3 + motor14), (0, 0, 1)),
        [(-64, yc, z3 + 44)],
    )  # fmt: skip

    # ---- link4: distal forearm and wrist yoke, J5 motor -----------------------------------
    x5 = L3  # J5 axis x
    tube = cq.Workplane("YZ", origin=(118, 0, 0)).center(yc, z3).circle(22).extrude(x5 - 118 - 60)
    yoke = cq.Workplane("XY")
    for y0, y1 in ((yc - 24, yc - 18), (yc + 18, yc + 24)):
        cheek = _rounded_box(cq, (x5 - 62, x5), (y0, y1), (z3 - 22, z3 + 22), 0)
        hub = cq.Workplane("XZ", origin=(0, y1, 0)).center(x5, z3).circle(22).extrude(y1 - y0)
        yoke = yoke.union(cheek).union(hub)
    # the bridge sits behind the wrist body's swept circle (r = 55 mm) so J5 can swing both ways
    bridge = _rounded_box(cq, (x5 - 66, x5 - 58), (yc - 24, yc + 24), (z3 - 22, z3 + 22), 0)
    bridge = bridge.faces("<X").edges().fillet(3.0)
    axle = _axle(cq, (-58, yc, z3), (1, 0, 0), [(162, 6.0), (14, 12.45)], 19)
    b.add("J4_axle", "link4", axle, "steel_polished", density=STEEL)
    # a wider place on the motor's side, so the screws of the flange stand beside the motor
    seat = _rounded_box(cq, (x5 - 27, x5 + 27), (yc - 24, yc - 18), (z3 - 19, z3 + 19), 0)
    dist = tube.union(yoke).union(bridge).union(_fillet(seat, "|Y", 5))
    dist = _bore(cq, dist, (x5, yc - 24, z3), (0, 1, 0), SHAFT, 7)
    b.add("wrist_yoke", "link4", dist.val(), b.housing)
    b.feature(
        "wrist_yoke",
        "yoke",
        {"J3_to_J5": "forearm_length"},
        J3_to_J5=L3,
        cheek_gap=36.0,
        tube_r=22.0,
    )
    ring = cq.Workplane("YZ", origin=(118, 0, 0)).center(yc, z3).circle(24).circle(22).extrude(6)
    ring = ring.cut(dist)  # with the shortest forearm the fork reaches into the ring
    b.add("J4_ring", "link4", ring.val(), b.accent)
    fl5 = cq.Workplane("XZ", origin=(0, yc - 24, 0)).center(x5, z3).rect(54, 38).extrude(5)
    fl5 = _fillet(fl5, "|Y", 5)
    fl5 = _bore(cq, fl5, (x5, yc - 29, z3), (0, 1, 0), PILOT, 6)
    b.add("J5_flange", "link4", fl5.val(), b.accent)
    for dx in (-21.5, 21.5):
        for dz in (-13, 13):
            b.screw("m3", 8.0, "link4", (0, -1, 0), (x5 + dx, yc - 29, z3 + dz))
    b.lib("nema14_28", "link4", (0, 1, 0), (x5, yc - 29 - 28, z3), tag="J5_motor")
    b.wire(
        "link4_cable", "link4",
        ((x5 - 43, yc - 24, z3), (0, -1, 0)), ((x5 - motor14, yc - 48, z3), (-1, 0, 0)),
        [(x5 - 38, yc - 44, z3)], 2.2,
    )  # fmt: skip

    # ---- link5: wrist body and J6 servo ----------------------------------------------------
    z6 = z3 - 52.0  # wrist body bottom / servo top
    wb_hub = cq.Workplane("XZ", origin=(0, yc + 17, 0)).center(x5, z3).circle(20).extrude(34)
    wb = _rounded_box(cq, (x5 - 17, x5 + 17), (yc - 17, yc + 17), (z6, z3), 6)
    wrist = wb_hub.union(wb)
    bore = cq.Workplane("XZ", origin=(0, yc - 17, 0)).center(x5, z3).circle(2.6).extrude(-20)
    wrist = wrist.cut(bore)  # J5 motor shaft bore (5 mm shaft, 0.1 mm clearance)
    b.add("wrist_body", "link5", wrist.val(), b.housing)
    b.feature("wrist_body", "block", width=34.0, depth=34.0, height=52.0)
    sts = component("servo_sts3215").dims
    shaft_x = sts["body_length"] / 2 - sts["shaft_offset"]
    # flip the servo upside down about Y so its output points down (local +x -> -x)
    servo_at = (x5 + shaft_x, yc, z6)
    for sub, shape, mat in build_component("servo_sts3215"):
        flipped = shape.rotate(cq.Vector(0, 0, 0), cq.Vector(0, 1, 0), 180).translate(
            cq.Vector(*servo_at)
        )
        link = "link6" if sub == "horn" else "link5"
        b.parts.append(
            DesignPart(
                f"J6_servo_1/{sub}",
                link,
                flipped,
                mat,
                "servo_sts3215",
                None,
                component("servo_sts3215").mass_g if sub == "case" else None,
                "servo_sts3215",
            )
        )
    b.add(
        "wrist_label",
        "link5",
        _label(cq, (x5 + 17.05, yc, z3 - 26), (1, 0, 0), 10),
        "plastic_yellow",
        density=ABS,
    )

    # ---- link6: tool flange and suction gripper -------------------------------------------
    horn_bottom = z6 - sts["body_height"] - 4.0 - 1.6
    zf = horn_bottom
    tool = cq.Workplane("XY", origin=(x5, yc, zf - 6)).circle(19).extrude(6)
    tool = _fillet(tool, "%CIRCLE", 0.8)
    b.add("tool_flange", "link6", tool.val(), b.accent)
    for i in range(4):
        a = math.radians(90 * i)
        at = (x5 + 15.8 * math.cos(a), yc + 15.8 * math.sin(a), zf - 9)
        b.screw("m2_5", 8.0, "link6", (0, 0, -1), at)
    ad = _rounded_box(cq, (x5 - 13, x5 + 13), (yc - 13, yc + 13), (zf - 6 - 20, zf - 6), 4)
    ad = ad.union(cq.Workplane("XY", origin=(x5, yc, zf - 9)).circle(19).extrude(3))
    b.add("vacuum_adapter", "link6", ad.val(), "aluminum_brushed")
    zs = zf - 26
    stem = cq.Workplane("XY", origin=(x5, yc, zs - 16)).circle(4).extrude(16)
    b.add("vacuum_stem", "link6", stem.val(), "steel_polished", density=STEEL)
    prof = [(0, 0), (16.5, 0), (16.5, 1.2), (10.5, 6.0)]
    zz = 6.0
    for _ in range(3):
        prof += [(14.0, zz + 3.0), (10.0, zz + 6.5)]
        zz += 6.5
    prof += [(5.0, zz + 1.5), (0, zz + 1.5)]
    bellows = (
        cq.Workplane("XZ")
        .polyline(prof)
        .close()
        .revolve(360, (0, 0, 0), (0, 1, 0))
        .translate((x5, yc, zs - 16 - zz - 1.5))
    )
    b.add("suction_bellows", "link6", bellows.val(), "rubber_black", density=RUBBER)
    # the vacuum port faces +Y, away from the arm plane, so the hose clears the upper arm
    fit = cq.Workplane("XZ", origin=(0, yc + 13, 0)).center(x5, zf - 16).circle(3).extrude(-8)
    b.add("vacuum_fitting", "link6", fit.val(), "brass", density=8.5)
    # the hose stays below the J6 servo so it turns with the tool without touching link5
    b.add(
        "vacuum_hose",
        "link6",
        _cable(
            cq,
            [(x5, yc + 21, zf - 16), (x5 + 3, yc + 33, zf - 19), (x5 + 6, yc + 42, zf - 30)],
            2.4,
        ).val(),
        "rubber_black",
        density=RUBBER,
    )
    coupler = _place(
        cq,
        cq.Workplane("XY").circle(4.2).extrude(9).edges().chamfer(0.6).val(),
        (0.2, 0.5, -0.84),
        (x5 + 6, yc + 42, zf - 30),
    )
    b.add("hose_coupler", "link6", coupler, "brass", density=8.5)

    b.drill()
    joints = [
        Joint("J1", "base", "link1", (0, 0, 100), (0, 0, 1), -170, 170, driver="nema17_48"),
        Joint("J2", "link1", "link2", (0, 0, z2), (0, -1, 0), -80, 85, driver="nema17_48"),
        Joint("J3", "link2", "link3", (0, 0, z3), (0, -1, 0), -40, 65, driver="nema17_40"),
        Joint("J4", "link3", "link4", (114, yc, z3), (1, 0, 0), -180, 180, driver="nema14_34"),
        Joint("J5", "link4", "link5", (x5, yc, z3), (0, -1, 0), -55, 110, driver="nema14_28"),
        Joint("J6", "link5", "link6", (x5, yc, zf), (0, 0, -1), -180, 180, driver="servo_sts3215"),
    ]
    design = Design(
        "desktop 6-axis arm",
        b.parts,
        joints,
        ["base", "link1", "link2", "link3", "link4", "link5", "link6"],
        b.features,
        notes=[
            "Generic desktop arm; dimensions are parameters, not a product copy.",
            "Each motor's shaft sits in the axle of its joint; gearboxes are not drawn, and "
            "torque sizing is a separate analysis.",
            "Joint limits J2 -80..85, J3 -40..65, J5 -55..110 and J2+J3 >= -100 were chosen with "
            "the interference sweep; recorded checks: the test grid (45 degree steps) and an "
            "independent review run (15 degree steps, corner and 20 random poses: 150 poses, 0 "
            "clashes), all at the standard size. A much smaller arm can touch itself inside these "
            "limits: check it with the sweep. Parts of the same link are compared in a test, not "
            "in the sweep.",
            "The sweep checks the arm against itself. Joint limits do not keep the tool above "
            "the table or off the base plate; the sweep counts such poses separately.",
        ],
        coupled=[
            (("J2", "J3"), -100.0, "shoulder and elbow folded back together reach the base tower")
        ],
        motions=pick_and_place(p),
        dimensions=_dimensions(p, z2, z3, y_in, y_out, yc),
        mass_basis="upper bound: the housings, turret and links are modelled as solid bodies "
        "(no internal shelling or ribs); motors, bearings and fasteners at datasheet or "
        "computed steel mass",
    )
    design.notes.append(
        f"Fillets refused by OpenCascade (left sharp): {', '.join(_FILLET_FAILED)}."
        if _FILLET_FAILED
        else "Every exterior fillet was applied (none refused by OpenCascade)."
    )
    return design
