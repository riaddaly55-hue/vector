"""B3: a generic four-legged inspection machine with dense mechanical detail (Directive #5).

Twelve standard servos move four equal legs: sideways at the hip, forward at the hip, and the knee
through a parallelogram of crank and push rod. A coil spring over a telescoping strut stands across
every knee. The body is a frame of plates under layered covers with vents, cooling fins, lights
and electronics.

Each leg is drawn once for the front left corner, in a frame L with x forward, y outward, z up and
the origin where the two hip axes cross. The leg across it is its mirror image, and the rear legs
are the front ones turned half a turn. Zero pose: standing with bent knees. Units mm, Z up.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import replace
from typing import Any

from vector.forge.designs import PARAM, Design, Joint, Pin, Strut, bounded
from vector.forge.designs.kit import ONE, Builder, Mat, moved, mul, point, shift, turn_y, turn_z
from vector.forge.library import get as component

PARAMS: dict[str, PARAM] = {
    "upper_leg": (130.0, 120.0, 150.0, "mm", "Upper leg, hip axis to knee axis"),
    "lower_leg": (150.0, 135.0, 180.0, "mm", "Lower leg, knee axis to foot"),
    "body_length": (250.0, 240.0, 340.0, "mm", "Body between the bulkheads"),
    "body_width": (128.0, 126.0, 150.0, "mm", "Body width"),
    "plate_gap": (1.5, 1.0, 2.5, "mm", "Gap between cover plates"),
    "spring_coils": (8.0, 6.0, 10.0, "", "Coils of each leg spring"),
    "finish": (0.0, 0.0, 1.0, "", "Finish: 0 graphite/orange, 1 white/gold"),
}
# Directive #5 item B3, checked on every build
MINIMUMS = {"pistons": 4, "springs": 4, "vents": 10, "fasteners": 150, "motors": 12}
KINDS = {"pistons": "strut_rod", "springs": "strut_spring", "vents": "vent_plate"}

SERVO = "servo_rds3235"
AL, STEEL, ABS, RUBBER = 2.70, 7.85, 1.05, 1.15  # g/cm3
FOOT = 13.0  # mm, radius of the ball feet
BEND = 36.0  # each leg half leans this far from upright, deg
LIFTED = 0.1  # N·m, allowed for the weight of a lifted lower leg
LEAN = 28.0  # mm, sideways shift of the body in the motion
OUTWARD, SWING, KNEE = (-8.0, 20.0), (-25.0, 15.0), (-25.0, 30.0)  # deg

# across the leg, y in the frame L (mm)
FACE = 3.4  # plate behind the ears of the hip servo
INNER, OUTER, PLATE = 24.5, 53.5, 3.0  # the two side plates of the upper leg
CRANK_Y, ROD_Y = 74.6, 77.0
MID = 40.5  # middle of the strut and of the lower leg
KNEE_SERVO_Z = -30.0  # shaft of the knee servo below the hip
CRANK = 20.0
NOSE = 20.5  # plate with the front bearing of the hip, ahead of the hip axis
BACK = -31.2  # bulkhead behind the hip axis
STRUT_A = (22.0, -20.0)  # pin on the upper leg, from the hip, and
STRUT_B = (20.0, -35.0)  # on the lower leg, from the knee, for a leg of the default length
EYE = 6.5
SEAT_A, SEAT_B = 26.5, 13.0
COIL, WIRE = 8.6, 1.4  # mean radius and wire diameter of the spring
SINK = 2.2  # mm, screw heads in the cover plates
MIRROR = "mirrored_"
LINKS = ("hip", "upper", "lower", "crank", "rod", "barrel", "strutrod", "spring")

Point2 = tuple[float, float]


def _pin_b(up: float) -> Point2:
    f = min(1.0, (up - 20.0) / 110.0)
    return STRUT_B[0] * f, STRUT_B[1] * f


def _strut_length(up: float, flex: float) -> float:
    """Pin to pin of the strut at an angle of the knee."""
    bx, bz = _pin_b(up)
    ra, rb = math.hypot(STRUT_A[0], up + STRUT_A[1]), math.hypot(bx, bz)
    fixed = math.atan2(STRUT_A[0], up + STRUT_A[1]) + math.atan2(bx, -bz)
    a = math.radians(180.0 - 2 * BEND - flex) - fixed
    return math.sqrt(ra * ra + rb * rb - 2 * ra * rb * math.cos(a))


class _Leg:
    """The parts of one leg in the frame L: ``own`` solids and ``lib`` components."""

    def __init__(self, b: Builder, accent: str, wall: str, low: str) -> None:
        self.b, self.cq, self.p = b, b.cq, b.p
        self.accent, self.wall, self.low = accent, wall, low
        self.up, self.dn = b.p["upper_leg"], b.p["lower_leg"]
        self.own: list[tuple[str, str, Any, str, float]] = []
        self.libs: list[tuple[str, Mat, str, dict[str, str], dict[str, float]]] = []
        self.servos: list[tuple[Mat, Mat, str, str]] = []
        self.upper = turn_y(BEND)
        self.knee = point(self.upper, (0.0, 0.0, -self.up))
        self.lower = mul(shift(*self.knee), turn_y(-BEND))
        self.pin_b = _pin_b(self.up)
        self.a = point(self.upper, (STRUT_A[0], MID, STRUT_A[1]))
        self.c = point(self.lower, (self.pin_b[0], MID, self.pin_b[1]))
        self.long = math.dist(self.a, self.c)
        self.short, self.far = (_strut_length(self.up, k) for k in (KNEE[1], KNEE[0]))
        self._hip()
        self._upper_leg()
        self._lower_leg()
        self._strut()

    # ---- drawing in the plane of the leg (x forward, z up)
    def add(self, kind: str, link: str, solid: Any, mat: str, rho: float, at: Mat = ONE) -> None:
        shape = solid.val() if hasattr(solid, "val") else solid
        self.own.append((kind, link, moved(self.cq, shape, at) if at != ONE else shape, mat, rho))

    def lib(self, cid: str, at: Mat, link: str, links: dict[str, str] | None = None,
            **over: float) -> None:  # fmt: skip
        self.libs.append((cid, at, link, links or {}, over))

    def disc(self, x: float, z: float, r: float, y0: float, y1: float) -> Any:
        return self.cq.Workplane("XZ", origin=(x, y1, z)).circle(r).extrude(y1 - y0)

    def web(self, circles: list[tuple[float, float, float]], y0: float, y1: float) -> Any:
        """A plate around a chain of circles (x, z, r), with straight common tangents."""
        out = None
        for (x0, z0, r0), (x1, z1, r1) in itertools.pairwise(circles):
            d = math.hypot(x1 - x0, z1 - z0)
            ux, uz = (x1 - x0) / d, (z1 - z0) / d
            c = (r0 - r1) / d
            s = math.sqrt(1 - c * c)
            pts = []
            for side in (1, -1):
                nx, nz = c * ux - side * s * uz, c * uz + side * s * ux
                pair = [(x0 + r0 * nx, z0 + r0 * nz), (x1 + r1 * nx, z1 + r1 * nz)]
                pts += pair if side == 1 else pair[::-1]
            body = self.cq.Workplane("XZ", origin=(0, y1, 0)).polyline(pts).close().extrude(y1 - y0)
            body = body.union(self.disc(x0, z0, r0, y0, y1)).union(self.disc(x1, z1, r1, y0, y1))
            out = body if out is None else out.union(body)
        assert out is not None
        return out.clean()

    def box(self, x: Point2, y: Point2, z: Point2) -> Any:
        w = self.cq.Workplane("XY").box(x[1] - x[0], y[1] - y[0], z[1] - z[0], centered=False)
        return w.translate((x[0], y[0], z[0]))

    def bevel(self, body: Any, sel: str, r: float) -> Any:
        try:
            return body.faces(sel).edges().chamfer(r)
        except Exception:  # OpenCascade refuses some small edges
            return body

    def servo(self, at: Mat, horn: Mat, link: str, horn_link: str) -> None:
        self.servos.append((at, horn, link, horn_link))

    @staticmethod
    def outward(x: float, y: float, z: float) -> Mat:
        """A screw with its head outward (+y)."""
        return (1.0, 0.0, 0.0, x, 0.0, 0.0, 1.0, y, 0.0, -1.0, 0.0, z)

    @staticmethod
    def inward(x: float, y: float, z: float) -> Mat:
        return (1.0, 0.0, 0.0, x, 0.0, 0.0, -1.0, y, 0.0, 1.0, 0.0, z)

    def ear_screws(self, x: float, y: float, z: float, at: Mat, link: str) -> None:
        """Screws through the ears of a servo with its shaft along y, nuts behind the plate."""
        for dz in (-24.75, 24.75):
            self.lib("screw_m4", mul(at, self.outward(x, y, z + dz)), link, length=9.0)
            self.lib("nut_m4", mul(at, self.inward(x, y - 2.4 - PLATE, z + dz)), link)

    # ---- the parts
    def _hip(self) -> None:
        s = component(SERVO).dims
        # sideways servo in the body, shaft forward
        out = BACK - (s["tab_height"] + 2.4)
        side: Mat = (0.0, 0.0, 1.0, out, 0.0, -1.0, 0.0, 0.0, 1.0, 0.0, 0.0, -10.0)
        self.servo(side, side, "base", "hip")
        for dz in (-24.75, 24.75):
            fwd: Mat = (0.0, 0.0, 1.0, BACK + 4.0, 0.0, 1.0, 0.0, 0.0, -1.0, 0.0, 0.0, dz - 10)
            self.lib("screw_m4", fwd, "base", length=10.0)
            back: Mat = (0.0, 0.0, -1.0, BACK - 2.4, 0.0, 1.0, 0.0, 0.0, 1.0, 0.0, 0.0, dz - 10)
            self.lib("nut_m4", back, "base")
        # swing servo on its carrier, shaft outward
        bottom = FACE + PLATE - s["tab_height"]
        swing: Mat = (0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, bottom, 1.0, 0.0, 0.0, -10.0)
        self.servo(swing, swing, "hip", "upper")
        self.ear_screws(0.0, FACE + PLATE + 2.4, -10.0, ONE, "hip")
        frame = self.box((-15.5, 15.5), (FACE, FACE + PLATE), (-39, 21))
        for x0 in (-15.5, 12.5):
            frame = frame.union(self.box((x0, x0 + 3.0), (-21.6, FACE + PLATE), (-39, 21)))
        for z in (-38.0, 18.0):  # ribs between the two cheeks, clear of the ears
            frame = frame.union(self.box((-12.5, 12.5), (-14.0, FACE), (z, z + 3.0)))
        frame = frame.cut(self.box((-10.3, 10.3), (-30, 10), (-30.3, 10.3)))
        for dz in (-34.75, 14.75):
            frame = frame.cut(self.disc(0, dz, 2.15, 0, 10))
        drum = self.cq.Workplane("YZ", origin=(-20, 0, 0)).circle(38.8).extrude(40)
        for z in (-20.0, 0.0):
            hole = self.cq.Workplane("YZ", origin=(12, -10, z)).slot2D(13, 5).extrude(5)
            frame = frame.cut(hole)
        self.add("hip_carrier", "hip", frame.intersect(drum), "aluminum_brushed", AL)
        stub = self.cq.Workplane("YZ", origin=(15.5, 0, 0)).circle(5).extrude(4.4)
        stub = stub.faces(">X").workplane().circle(1.97).extrude(5.4)
        self.add("hip_stub_shaft", "hip", stub, "steel_polished", STEEL)
        sink = self.box((-10, 10), (-24, -21.8), (-28, 14))
        for k in range(11):
            z = -27.6 + 4.0 * k
            sink = sink.union(self.box((-10, 10), (-28.5, -24), (z, z + 1.4)))
        self.add("servo_heat_sink", "hip", sink.intersect(drum), "aluminum_anodized_silver", AL)
        self.lib("bearing_624", (0.0, 0.0, 1.0, NOSE, 0.0, 1.0, 0.0, 0.0,
                                 -1.0, 0.0, 0.0, 0.0), "base")  # fmt: skip

    def _outline(self, grow: float) -> list[tuple[float, float, float]]:
        return [(0.0, 0.0, 24.0 + grow), (0.0, -self.up, 15.0 + grow)]

    def _upper_leg(self) -> None:
        up, at = self.up, self.upper
        s = component(SERVO).dims
        mid = KNEE_SERVO_Z - 10.0
        body_bottom = OUTER + PLATE - s["tab_height"]
        window = self.box((-10.3, 10.3), (50, 80), (mid - 20.3, mid + 20.3))
        for name, y in (("inner", INNER), ("outer", OUTER)):
            plate = self.web(self._outline(0), y, y + PLATE)
            plate = plate.union(
                self.web([(0.0, -10.0, 12.0), (*STRUT_A, 7.0), (0.0, -50.0, 12.0)], y, y + PLATE)
            )
            plate = plate.cut(self.disc(0, -up, 9.5, y - 1, y + 9))
            if name == "outer":
                plate = plate.cut(window)
                for dz in (-24.75, 24.75):
                    plate = plate.cut(self.disc(0, mid + dz, 2.15, 50, 60))
            else:
                for z in (-34.0, -56.0):
                    plate = plate.cut(self.disc(0, z, 8.0, y - 1, y + 9))
            plate = plate.cut(self.disc(0, -up + 32, 6.0, y - 1, y + 9))
            plate = self.bevel(self.bevel(plate, "<Y", 0.5), ">Y", 0.5)
            self.add(f"upper_leg_{name}_plate", "upper", plate, "aluminum_brushed", AL, at)
        # knee servo between the plates
        servo: Mat = (0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, body_bottom, 1.0, 0.0, 0.0, mid)
        turn = mul(mul(shift(0, 0, KNEE_SERVO_Z), turn_y(-90)), shift(0, 0, -KNEE_SERVO_Z))
        self.servo(mul(at, servo), mul(at, mul(turn, servo)), "upper", "crank")
        self.ear_screws(0.0, OUTER + PLATE + 2.4, mid, at, "upper")
        # knee bearings, spacers, the pin of the strut
        for y in (INNER, OUTER - 3.0):
            self.lib("bearing_626", mul(at, self.outward(0, y, -up)), "upper")
        spots = [(-17.0, 3.0), (6.0, 17.0), (-10.5, 16.0), (-11.0, -up + 52.0)]
        for x, z in spots:
            ring = self.disc(x, z, 3.6, INNER + PLATE, OUTER).cut(self.disc(x, z, 1.6, 0, 80))
            self.add("leg_spacer", "upper", ring, "brass", 8.5, at)
        pin = self.disc(*STRUT_A, 2.5, INNER + PLATE, OUTER)
        self.add("strut_pin_upper", "upper", pin, "steel_polished", STEEL, at)
        for y0, y1 in ((INNER + PLATE, MID - 5.2), (MID + 5.2, OUTER)):
            ring = self.disc(*STRUT_A, 4.6, y0, y1).cut(self.disc(*STRUT_A, 2.52, y0, y1))
            self.add("strut_bush", "upper", ring, "brass", 8.5, at)
        self._upper_covers(at, mid)
        # crank and push rod of the knee
        top, end = (0.0, KNEE_SERVO_Z), (0.0, -up)
        for kind, link, z in (("knee_crank", "crank", top[1]), ("knee_lever", "lower", end[1])):
            r = 7.0 if kind == "knee_crank" else 8.0
            arm = self.web([(0.0, z, r), (-CRANK, z, 4.2)], CRANK_Y, CRANK_Y + 2.0)
            arm = arm.cut(self.disc(-CRANK, z, 1.55, 60, 90))
            arm = arm.cut(self.disc(0, z, 3.0 if link == "lower" else 1.3, 60, 90))
            self.add(kind, link, arm, "aluminum_anodized_silver", AL, at)
        line = [(top[1], 4.2), (top[1] - 12, 2.6), (end[1] + 12, 2.6), (end[1], 4.2)]
        rod = self.web([(-CRANK, z, r) for z, r in line], ROD_Y, ROD_Y + 3.0)
        for z in (top[1], end[1]):
            rod = rod.cut(self.disc(-CRANK, z, 1.45, 60, 90))
            pin = self.disc(-CRANK, z, 1.4, CRANK_Y - 0.6, ROD_Y + 3.6)
            pin = pin.union(self.disc(-CRANK, z, 2.8, ROD_Y + 3.05, ROD_Y + 4.4))
            self.add(
                "push_rod_pin_a" if z == top[1] else "push_rod_pin_b", "rod", pin, "brass", 8.5, at
            )
        self.add("push_rod", "rod", rod, "steel_polished", STEEL, at)
        top_y = CRANK_Y + 2.0
        self.lib("washer_m3", mul(at, self.outward(0, top_y, KNEE_SERVO_Z)), "crank")
        self.lib(
            "screw_m3", mul(at, self.outward(0, top_y + 0.5, KNEE_SERVO_Z)), "crank", length=4.0
        )

    def _upper_covers(self, at: Mat, mid: float) -> None:
        """Two layers of cover plates around the knee servo, on spacers over the outer plate."""
        up, gap = self.up, self.p["plate_gap"]
        y0 = OUTER + PLATE + 3.0
        hole = self.box((-11.6, 11.6), (50, 90), (mid - 28.6, mid + 28.6))
        lower_edge = -up + 26.0
        base = self.web(self._outline(1.5), y0, y0 + 4.0)
        base = base.cut(self.box((-40, 40), (50, 90), (-up - 40, lower_edge)))
        base = self.bevel(base.cut(hole), ">Y", 1.2)
        self.add("thigh_panel", "upper", base, self.wall, ABS, at)
        top = self.web(self._outline(-1.5), y0 + 4.0 + 0.8, y0 + 8.0)
        side = self.box((-40, 40), (50, 90), (-up - 40, lower_edge + 6))
        top = top.cut(side).cut(hole)
        for z in (-8.0, -40.0):  # gaps between the plates of the second layer
            top = top.cut(self.box((-40, 40), (50, 90), (z - gap / 2, z + gap / 2)))
        spots = [(-17.0, 3.0), (17.0, 3.0), (-15.5, -50.0), (15.5, -50.0), (0.0, 17.0)]
        for x, z in spots:  # the heads sit in the plates
            top = top.cut(self.disc(x, z, 3.1, y0 + 8.0 - SINK, y0 + 9.0))
        for k, piece in enumerate(sorted(top.solids().vals(), key=lambda q: -q.Center().z)):
            part = self.bevel(self.cq.Workplane(piece), ">Y", 0.8)
            self.add(f"thigh_armour_{k + 1}_panel", "upper", part, self.accent, ABS, at)
        for x, z in spots:
            ring = self.disc(x, z, 3.0, OUTER + PLATE, y0).cut(self.disc(x, z, 1.6, 50, 70))
            self.add("cover_spacer", "upper", ring, "brass", 8.5, at)
            self.lib("screw_m3", mul(at, self.outward(x, y0 + 8.0 - SINK, z)), "upper", length=10.0)
        # ribbed conduit of the servo lead along the rear edge of the inner plate
        tube = self.ribbed(-17.0, MID, -22.0, -52.0, 3.4, 2.4)
        self.add("leg_conduit", "upper", tube, "rubber_black", RUBBER, at)

    def ribbed(self, x: float, y: float, z0: float, z1: float, r: float, pitch: float) -> Any:
        """A ribbed tube along z."""
        n = max(3, round(abs(z1 - z0) / pitch))
        h = (z1 - z0) / n
        w = self.cq.Workplane("XZ", origin=(0, 0, 0)).moveTo(0, z0).lineTo(r * 0.78, z0)
        for k in range(n):
            a = z0 + h * k
            w = w.threePointArc((r, a + h * 0.4), (r * 0.78, a + h * 0.8)).lineTo(r * 0.78, a + h)
        tube = w.lineTo(0, z1).close().revolve(360, (0, 0, 0), (0, 1, 0))
        return tube.translate((x, y, 0))

    def _lower_leg(self) -> None:
        at, dn = self.lower, self.dn
        bx, bz = self.pin_b
        ankle = -(dn - 40.0)
        hub = self.disc(0, 0, 12.0, 31.0, 50.0)
        beam = self.web([(0.0, 0.0, 10.0), (0.0, -48.0, 9.0), (0.0, ankle, 7.0)], 33.0, 48.0)
        beam = beam.cut(self.disc(bx, bz, 16.0, 30, 52)).union(hub)
        for y0, y1 in ((31.0, MID - 5.2), (MID + 5.2, 50.0)):
            beam = beam.union(self.web([(0.0, 0.0, 6.0), (bx, bz, 5.5), (0.0, -49.5, 6.0)], y0, y1))
        for y in (28.0, 43.0):  # weight pockets
            pocket = self.web([(0.0, -58.0, 4.6), (0.0, ankle + 12, 3.6)], y, y + 10.0)
            beam = beam.cut(pocket)
        beam = beam.cut(self.disc(0, 0, 3.0, 0, 90)).cut(self.disc(bx, bz, 2.5, 0, 90))
        socket = self.cq.Workplane("XY", origin=(0, MID, -dn)).circle(4.5)
        beam = beam.cut(socket.extrude(dn + ankle + 7.0))
        self.add("lower_leg_beam", "lower", beam, "aluminum_brushed", AL, at)
        shaft = self.disc(0, 0, 2.97, INNER + 0.2, CRANK_Y + 3.0)
        shaft = shaft.union(self.disc(0, 0, 5.0, CRANK_Y + 2.05, CRANK_Y + 4.0))
        self.add("knee_shaft", "lower", shaft, "steel_polished", STEEL, at)
        pin = self.disc(bx, bz, 2.48, 30.4, 50.6)
        self.add("strut_pin_lower", "lower", pin, "steel_polished", STEEL, at)
        # calf covers in two layers with vents
        top, end = -56.0, ankle - 2.0
        for side, (y0, y1, z0, z1) in {
            "outer": (48.5, 52.0, 52.8, 55.0), "inner": (29.0, 32.5, 26.0, 28.2),
        }.items():  # fmt: skip
            shell = self.web([(0.0, top - 13, 13.0), (0.0, end + 9, 10.0)], y0, y1)
            shell = self.bevel(shell, ">Y" if side == "outer" else "<Y", 1.0)
            self.add(f"calf_{side}_panel", "lower", shell, self.wall, ABS, at)
            plate = self.web([(0.0, top - 13, 10.0), (0.0, end + 9, 7.0)], z0, z1)
            for k in range(5):
                z = top - 9.0 - 5.0 * k
                plate = plate.cut(self.web([(-4.5, z, 1.1), (4.5, z + 2, 1.1)], z0 - 1, z1 + 1))
            plate = self.bevel(plate, ">Y" if side == "outer" else "<Y", 0.6)
            self.add(f"calf_{side}_vent_plate", "lower", plate, self.accent, ABS, at)
            for z in (top - 5.0, end + 6.0):
                place = self.outward if side == "outer" else self.inward
                y = z1 if side == "outer" else z0
                self.lib("screw_m3", mul(at, place(0.0, y, z)), "lower", length=9.0)
        # ankle: rod, ribbed boot and ball foot
        rod = self.cq.Workplane("XY", origin=(0, MID, -dn + 6)).circle(4.5).extrude(dn + ankle + 1)
        self.add("ankle_rod", "lower", rod, "aluminum_anodized_silver", AL, at)
        boot = self.ribbed(0.0, MID, ankle - 9.0, -dn + 11.0, 9.0, 3.2)
        boot = boot.cut(self.cq.Workplane("XY", origin=(0, MID, -dn - 5)).circle(4.5).extrude(60))
        boot = boot.cut(self.cq.Workplane("XY").sphere(FOOT + 0.05).translate((0, MID, -dn)))
        self.add("ankle_boot", "lower", boot, "rubber_black", RUBBER, at)
        ball = self.cq.Workplane("XY").sphere(FOOT)
        for k in range(12):  # tread
            groove = self.box((-1.0, 1.0), (10.9, 15), (-13, 13))
            ball = ball.cut(groove.rotate((0, 0, 0), (1, 0, 0), 30.0 * k))
        ball = ball.translate((0, MID, -dn))
        ball = ball.cut(self.cq.Workplane("XY", origin=(0, MID, -dn + 6)).circle(4.5).extrude(60))
        self.add("foot", "lower", ball, "rubber_black", RUBBER, at)

    def _strut(self) -> None:
        cq, d = self.cq, self.long
        # the frame of the strut: origin on its upper pin (y = 0), z towards the lower pin
        z = [(self.c[k] - self.a[k]) / d for k in range(3)]
        at: Mat = (z[2], 0.0, z[0], self.a[0], 0.0, 1.0, 0.0, 0.0, -z[0], 0.0, z[2], self.a[2])

        def tube(r: float, z0: float, z1: float) -> Any:
            return cq.Workplane("XY", origin=(0, MID, z0)).circle(r).extrude(z1 - z0)

        end = self.short - 17.5
        self.rod_reach = self.far - end + 8.0
        barrel = self.disc(0, 0, EYE, MID - 5, MID + 5).union(tube(4.8, 3, 8))
        barrel = barrel.union(tube(6.0, 7, end)).union(tube(7.0, end - 6, end))
        for k in range(4):  # lock rings above the seat
            barrel = barrel.union(tube(7.4, 11.0 + 3.0 * k, 12.6 + 3.0 * k))
        seat = tube(10.2, SEAT_A - 3.0, SEAT_A)
        knurl = cq.Workplane("XY", origin=(0, MID, SEAT_A - 4)).polarArray(10.5, 7, 360, 18)
        seat = seat.cut(knurl.circle(0.8).extrude(6))
        barrel = barrel.union(seat).cut(tube(4.25, 9.0, end + 1)).cut(self.disc(0, 0, 2.6, 0, 80))
        self.add("strut_barrel", "barrel", barrel, "anodized_dark", AL, at)
        rod = tube(4.0, d - self.rod_reach, d - 3).union(self.disc(0, d, EYE, MID - 5, MID + 5))
        rod = rod.union(tube(10.2, d - SEAT_B, d - SEAT_B + 2.5))
        rod = self.bevel(rod, "<Z", 0.6).cut(self.disc(0, d, 2.6, 0, 80))
        rod = rod.cut(tube(2.4, d - self.rod_reach - 1, d - SEAT_B))
        self.add("strut_rod", "strutrod", rod, "steel_polished", STEEL, at)
        r = WIRE / 2
        z0, z1 = SEAT_A + r + 0.05, d - SEAT_B - r - 0.05
        n = round(self.p["spring_coils"])
        path = cq.Wire.makeHelix((z1 - z0) / n, z1 - z0, COIL)
        coil = (
            cq.Workplane("XZ", origin=(COIL, 0, 0))
            .circle(r)
            .sweep(cq.Workplane(path), isFrenet=True)
        )
        self.add("strut_spring", "spring", coil.translate((0, MID, z0)), self.accent, STEEL, at)


class _Body:
    """Frame, covers and equipment of the body, drawn in place."""

    def __init__(self, b: Builder, accent: str, wall: str, low: str) -> None:
        self.b, self.cq, self.p = b, b.cq, b.p
        self.accent, self.wall, self.low = accent, wall, low
        self.half = b.p["body_length"] / 2
        self.w = b.p["body_width"] / 2
        self.hip_x, self.hip_y = self.half - BACK, self.w - 14.0
        self.end = self.hip_x + NOSE + 5.0  # outside of the nose plates
        self._frame()
        self._sides()
        self._hood()
        self._ends()
        self._inside()

    def add(
        self, kind: str, solid: Any, mat: str, rho: float, name: str = "", at: Mat = ONE
    ) -> None:
        self.b.n[kind] = k = self.b.n.get(kind, 0) + 1
        shape = solid.val() if hasattr(solid, "val") else solid
        self.b.put(kind, "base", shape, mat, at, rho, name or f"{kind}_{k}")

    def box(self, x: Point2, y: Point2, z: Point2) -> Any:
        w = self.cq.Workplane("XY").box(x[1] - x[0], y[1] - y[0], z[1] - z[0], centered=False)
        return w.translate((x[0], y[0], z[0]))

    def screw(self, cid: str, at: Mat, length: float) -> None:
        self.b.lib(cid, at, {}, "base", length=length)

    @staticmethod
    def up(x: float, y: float, z: float) -> Mat:
        return shift(x, y, z)

    @staticmethod
    def down(x: float, y: float, z: float) -> Mat:
        return (1.0, 0.0, 0.0, x, 0.0, -1.0, 0.0, y, 0.0, 0.0, -1.0, z)

    @staticmethod
    def side(x: float, y: float, z: float) -> Mat:
        """Head towards +y or -y, by the sign of y."""
        s = math.copysign(1.0, y)
        return (1.0, 0.0, 0.0, x, 0.0, 0.0, s, y, 0.0, -s, 0.0, z)

    @staticmethod
    def ahead(x: float, y: float, z: float) -> Mat:
        """Head towards +x or -x, by the sign of x."""
        s = math.copysign(1.0, x)
        return (0.0, 0.0, s, x, 0.0, 1.0, 0.0, y, -s, 0.0, 0.0, z)

    def _frame(self) -> None:
        cq, w, half, y = self.cq, self.w, self.half, self.hip_y
        inside = w - 3.5
        plate = self.box((half, half + 4), (-inside, inside), (-41, 41)).edges("|X").fillet(5)
        for s in (-1, 1):
            plate = plate.cut(
                self.box((half - 1, half + 5), (s * y - 10.3, s * y + 10.3), (-30.3, 10.3))
            )
            for z in (-34.75, 14.75):
                hole = cq.Workplane("YZ", origin=(half - 1, s * y, z)).circle(2.15).extrude(6)
                plate = plate.cut(hole)
        window = self.box((half - 1, half + 5), (-y + 18, y - 18), (-26, 26))
        plate = plate.cut(window.edges("|X").fillet(6))
        nose = (
            self.box((self.end - 5, self.end), (-inside, inside), (-41, 41)).edges("|X").fillet(10)
        )
        for s in (-1, 1):
            bore = cq.Workplane("YZ", origin=(self.end - 6, s * y, 0)).circle(6.5).extrude(7)
            nose = nose.cut(bore)
            for a in range(6):  # lightening holes around the bearing
                c, d = math.cos(math.radians(60 * a)), math.sin(math.radians(60 * a))
                if s * (s * y + 11.5 * c) + 3 < inside - 1:
                    hole = cq.Workplane("YZ", origin=(self.end - 6, s * y + 11.5 * c, 11.5 * d))
                    nose = nose.cut(hole.circle(2.4).extrude(7))
        slots = [(4.5 * k, z) for k in range(-6, 7) for z in (-29.0,)]
        grille = cq.Workplane("YZ", origin=(self.end - 6, 0, 0)).pushPoints(slots)
        nose = nose.cut(grille.slot2D(12, 2.2, 90).extrude(7))  # air inlet under the sensors
        ribs = cq.Workplane("YZ", origin=(self.end - 1.2, 0, 0))
        nose = nose.cut(ribs.pushPoints([(0, 25), (0, 30), (0, 35)]).slot2D(50, 1.6).extrude(2))
        turn = turn_z(180)
        for at in (ONE, turn):
            self.add("bulkhead", plate, "aluminum_brushed", AL, at=at)
            self.add("nose_plate", nose, "aluminum_brushed", AL, at=at)
        for kind, z in (("floor_plate", -44.0), ("deck_plate", 41.0)):
            deck = self.box((-self.end, self.end), (-inside, inside), (z, z + 3))
            deck = deck.edges("|Z").fillet(8)
            pts = [(x, s * (inside - 15)) for x in range(-98, 99, 14) for s in (-1, 1)]
            slots = (
                cq.Workplane("XY", origin=(0, 0, z - 1))
                .pushPoints(pts)
                .slot2D(13, 9, 90)
                .extrude(5)
            )
            self.add(kind, deck.cut(slots), "aluminum_brushed", AL)
        for x in (half + 2, self.end - 2.5):
            for s in (-1, 1):
                for v in (12.0, inside - 8.0):
                    self.screw("screw_m3", self.up(s * x, v, 44), 9)
                    self.screw("screw_m3", self.up(s * x, -v, 44), 9)
                    self.screw("screw_m3", self.down(s * x, v, -44), 9)
                    self.screw("screw_m3", self.down(s * x, -v, -44), 9)

    def _sides(self) -> None:
        """Three cover plates a side with louvres, and a second layer over the middle one."""
        cq, w, gap = self.cq, self.w, self.p["plate_gap"]
        n = 3
        step = 2 * self.half / n
        for i in range(n):
            x0, x1 = -self.half + i * step + gap / 2, -self.half + (i + 1) * step - gap / 2
            c = (x0 + x1) / 2
            body = self.box((x0, x1), (w - 3, w), (-40, 40)).edges("|Y").chamfer(6)
            body = body.faces(">Y").edges().chamfer(1.0)
            slots = cq.Workplane("XZ", origin=(c, w + 5, 0))
            rows = [(0, -24 + 7 * k) for k in range(7)]
            body = body.cut(slots.pushPoints(rows).slot2D(step - 34, 3.2).extrude(12))
            kind = f"side_{i + 1}_vent_plate"
            heads = [(x - c, h) for x in (x0 + 8, x1 - 8) for h in (-33.5, 27.0)]
            sunk = cq.Workplane("XZ", origin=(c, w + 1, 0)).pushPoints(heads)
            body = body.cut(sunk.circle(3.1).extrude(1 + 1.5))
            # the louvres end before the servos of the hips
            far = self.half - 32.0
            b0, b1 = max(x0 + 12, -far + 3), min(x1 - 12, far - 3)
            blades = None
            for _, z in rows:  # louvre blades behind the slots
                blade = self.box((b0, b1), (-0.6, 0.6), (-4, 4))
                blade = blade.rotate((0, 0, 0), (1, 0, 0), 38).translate((0, w - 6.4, z + 1))
                blades = blade if blades is None else blades.union(blade)
            assert blades is not None
            comb = blades.union(self.box((b0 - 3, b0), (w - 10, w - 3), (-34, 34)))
            comb = comb.union(self.box((b1, b1 + 3), (w - 10, w - 3), (-34, 34)))
            trim = self.box((x0 + 6, x1 - 6), (w + 0.05, w + 2), (31, 36.5)).edges("|Y").chamfer(2)
            for at in (ONE, turn_z(180)):
                self.add(kind, body, self.wall, ABS, at=at)
                self.add("louvre_blades", comb, "aluminum_anodized_silver", AL, at=at)
                self.add("side_trim", trim, self.accent, ABS, at=at)
            for s in (-1, 1):
                for x in (x0 + 8, x1 - 8):
                    for h in (-33.5, 27.0):
                        self.screw("screw_m3", self.side(x, s * (w - 1.5), h), 6)

    def _hood(self) -> None:
        """The layered top: base covers, raised plates, cooling fins, a light strip, conduits."""
        cq, w, gap = self.cq, self.w, self.p["plate_gap"]
        z0 = 44.0 + 3.2  # over the heads of the deck screws
        n = 5
        step = 2 * self.end / n

        def across(inset: float, base: float, top: float, corner: float) -> Any:
            a = w - inset
            pts = [
                (-a, base),
                (-a, base + 4),
                (-a + corner, top),
                (a - corner, top),
                (a, base + 4),
                (a, base),
            ]
            return (
                cq.Workplane("YZ", origin=(-self.end, 0, 0))
                .polyline(pts)
                .close()
                .extrude(2 * self.end)
            )

        shell = across(0, z0, z0 + 13, 15).cut(across(3, z0 - 1, z0 + 10, 14.4))
        upper = across(17, z0 + 13.6, z0 + 17.6, 5)
        for i in range(n):
            x0, x1 = -self.end + i * step + gap / 2, -self.end + (i + 1) * step - gap / 2
            span = self.box((x0, x1), (-w - 5, w + 5), (0, 200))
            c, vent = (x0 + x1) / 2, i in (1, 3)
            cover = shell.intersect(span)
            cover = cover.cut(
                self.box((x0 - 1, x1 + 1), (-9, 9), (z0 + 5, z0 + 20))
            )  # spine channel
            ends = [q for q in cover.solids().vals()]
            for k, half in enumerate(ends):
                body = cq.Workplane(half)
                if vent:  # intake slots on the slope
                    s = 1.0 if half.Center().y > 0 else -1.0
                    pts = [
                        (x0 + 9 + 6.0 * j, s * (w - 7.0)) for j in range(int((x1 - x0 - 14) // 6))
                    ]
                    cut = cq.Workplane("XY", origin=(0, 0, z0 + 1)).pushPoints(pts)
                    body = body.cut(cut.slot2D(11, 2.6, 90).extrude(20))
                name = f"hood_{i + 1}{'ab'[k % 2]}_" + ("vent_plate" if vent else "panel")
                self.add(name, body, self.wall, ABS)
            raised = upper.intersect(self.box((x0 + 3, x1 - 3), (-w, w), (0, 200)))
            raised = raised.cut(self.box((x0, x1), (-14.2, 14.2), (z0, z0 + 40)))
            for k, half in enumerate(raised.solids().vals()):
                body = cq.Workplane(half)
                body = body.faces(">Z").edges().chamfer(0.8)
                y = half.Center().y
                top = cq.Workplane("XY", origin=(0, 0, z0 + 17.6 - SINK))
                body = body.cut(top.pushPoints([(x0 + 8, y), (x1 - 8, y)]).circle(3.1).extrude(9))
                if vent:  # metal plates with long slots between the painted ones
                    rows = [(c, y + v) for v in (-6.0, 0.0, 6.0)]
                    slot = cq.Workplane("XY", origin=(0, 0, z0)).pushPoints(rows)
                    body = body.cut(slot.slot2D(x1 - x0 - 30, 2.8).extrude(40))
                name = f"hood_raised_{i + 1}{'ab'[k % 2]}_" + ("vent_plate" if vent else "panel")
                self.add(name, body, self.low if vent else self.accent, AL if vent else ABS)
                for x in (x0 + 8, x1 - 8):
                    self.screw("screw_m3", self.up(x, y, z0 + 17.6 - SINK), 8)
            for y in (-(w - 21), w - 21):
                self.add("hood_spacer", self._ring(c, y, 44.0, z0 + 10), "brass", 8.5)
        # spine: fins, light strip
        fins = self.box((-self.half, self.half), (-8, 8), (44, 47))
        for k in range(int(2 * self.half // 5)):
            x = -self.half + 1.5 + 5 * k
            fins = fins.union(self.box((x, x + 1.6), (-8, 8), (47, z0 + 14)))
        fins = fins.cut(self.box((-self.end, self.end), (-2.2, 2.2), (z0 + 10, 90)))
        self.add("spine_heat_sink", fins, "aluminum_anodized_silver", AL)
        light = self.box((-self.half + 4, self.half - 4), (-2.0, 2.0), (z0 + 10.05, z0 + 12.5))
        self.add("spine_light", light, "emissive_soft", 1.19)
        # ribbed conduits in the open channel between spine and raised plates
        for s in (-1, 1):
            tube = self._ribbed(-self.half + 14, self.half - 14, 2.0, 2.6)
            self.add("conduit", tube, "rubber_black", RUBBER, at=shift(0, s * 11.0, z0 + 15.6))
            for x in (-self.half + 10, self.half - 14):
                nut = cq.Workplane("YZ", origin=(x, 0, 0)).polygon(6, 5.6).extrude(4)
                self.add("conduit_fitting", nut, "brass", 8.5, at=shift(0, s * 11.0, z0 + 15.6))

    def _ring(self, x: float, y: float, z0: float, z1: float) -> Any:
        w = self.cq.Workplane("XY", origin=(x, y, z0))
        return w.circle(3.4).circle(1.6).extrude(z1 - z0)

    def _ribbed(self, x0: float, x1: float, r: float, pitch: float) -> Any:
        n = round((x1 - x0) / pitch)
        h = (x1 - x0) / n
        w = self.cq.Workplane("XY").moveTo(x0, 0).lineTo(x0, r * 0.78)
        for k in range(n):
            a = x0 + h * k
            w = w.threePointArc((a + h * 0.4, r), (a + h * 0.8, r * 0.78)).lineTo(a + h, r * 0.78)
        return w.lineTo(x1, 0).close().revolve(360, (0, 0, 0), (1, 0, 0))

    def _ends(self) -> None:
        """Front: camera pair, light bars, bumper. Rear: fan behind a grille and connectors."""
        cq, w, e = self.cq, self.w, self.end
        inside = w - 6.0
        for front in (True, False):
            at = ONE if front else turn_z(180)
            for s in (-1, 1):  # layered shields over the hip bearings
                y0, y1 = sorted((s * (self.hip_y - 15), s * inside))
                shield = self.box((e + 0.05, e + 4), (y0, y1), (-37, 37)).edges("|X").chamfer(6)
                shield = shield.faces(">X").edges().chamfer(1.0)
                self.add(
                    "shield_left_panel" if s > 0 else "shield_right_panel",
                    shield,
                    self.wall,
                    ABS,
                    at=at,
                )
                over = (
                    self.box((e + 4.05, e + 7), (y0 + 5, y1 - 5), (-27, 27)).edges("|X").chamfer(4)
                )
                for k in range(5):
                    over = over.cut(
                        self.box((e, e + 9), (y0 + 7.5, y1 - 7.5), (-14 + 6 * k, -11.6 + 6 * k))
                    )
                self.add("shield_vent_plate", over, self.accent, ABS, at=at)
                for z in (-30.5, 30.5):
                    self.b.lib(
                        "screw_m3",
                        mul(at, self.ahead(e + 4, (y0 + y1) / 2, z)),
                        {},
                        "base",
                        length=8,
                    )
            bumper = (
                self.box((e - 4, e + 9), (-inside, inside), (-56, -44.1)).edges("|Y").chamfer(4)
            )
            for k in range(9):
                y = -inside + 8 + (2 * inside - 16) * k / 8
                bumper = bumper.cut(self.box((e + 7, e + 10), (y - 1.2, y + 1.2), (-60, -40)))
            self.add("bumper", bumper, "rubber_black", RUBBER, at=at)
        # sensor head
        head = self.box((e + 0.05, e + 20), (-28, 28), (-16, 18)).edges("|X").fillet(7)
        head = head.faces(">X").edges().chamfer(2.0)
        glow = []
        for y in (-14.0, 14.0):
            head = head.cut(cq.Workplane("YZ", origin=(e + 12, y, 3)).circle(9.2).extrude(20))
            ring = cq.Workplane("YZ", origin=(e + 12, y, 3)).circle(9.1).circle(6.6).extrude(11)
            for k in range(3):
                ring = ring.cut(
                    cq.Workplane("YZ", origin=(e + 13.4 + 2.2 * k, y, 3))
                    .circle(7.6)
                    .circle(6)
                    .extrude(1.0)
                )
            self.add("lens_barrel", ring, "aluminum_anodized_silver", AL)
            glass = cq.Workplane("YZ", origin=(e + 12, y, 3)).circle(6.55).extrude(5)
            self.add("lens", glass.faces(">X").edges().fillet(2.0), "display_glass", 2.5)
            glow.append(self.box((e + 19.6, e + 20.6), (y - 9, y + 9), (-12.5, -10.5)))
        for g in glow:
            head = head.cut(g)
            self.add("light_bar", g, "emissive_soft", 1.19)
        self.add("sensor_head", head, self.low, AL)
        # rear fan and grille
        ring = cq.Workplane("YZ", origin=(-e - 10, 0, 1)).circle(21).circle(18).extrude(9.95)
        hub = cq.Workplane("YZ", origin=(-e - 8, 0, 1)).circle(6).extrude(7)
        blade = self.box((-0.5, 0.5), (4.5, 17), (-3.2, 3.2)).rotate((0, 0, 0), (0, 1, 0), 52)
        for k in range(9):
            turned = blade.rotate((0, 0, 0), (1, 0, 0), 40.0 * k).translate((-e - 4.5, 0, 1))
            hub = hub.union(turned)
        self.add("fan_wheel", hub, "plastic_black", ABS)
        grille = ring
        for r in (15.0, 11.0, 7.0):
            wire = cq.Workplane("YZ", origin=(-e - 10, 0, 1)).circle(r).circle(r - 1.0).extrude(1.2)
            grille = grille.union(wire)
        for k in range(3):
            bar = self.box((-e - 10, -e - 8.8), (-19, 19), (-0.7, 0.7))
            grille = grille.union(bar.rotate((0, 0, 0), (1, 0, 0), 60.0 * k).translate((0, 0, 1)))
        self.add("fan_vent_plate", grille, "gunmetal", AL)

    def _inside(self) -> None:
        pack: Mat = (0.0, 0.0, 1.0, -80.0, 1.0, 0.0, 0.0, -30.0, 0.0, 1.0, 0.0, -29.5)
        self.b.lib("pack_3s_18650", pack, {}, "base")
        d = component("rpi4").dims
        x, y = 0.0, -d["width"] / 2
        self.b.lib("rpi4", shift(x, y, -31.0), {}, "base")
        for k in range(1, 5):
            px, py = d[f"hole{k}_x"], d[f"hole{k}_y"]
            self.add("board_spacer", self._ring(x + px, y + py, -41, -31), "brass", 8.5)
            self.b.lib("screw_m2_5", shift(x + px, y + py, -31 + d["pcb_t"]), {}, "base", length=5)


def reach(p: dict[str, float], drop: float = 0.0, out: float = 0.0) -> tuple[float, float, float]:
    """Joint angles (deg) that move a foot from its place as drawn, relative to the body:
    ``drop`` mm up and ``out`` mm sideways, never forward or back."""
    up, dn = p["upper_leg"], p["lower_leg"]
    lean = math.radians(BEND)
    x, high = (dn - up) * math.sin(lean), (up + dn) * math.cos(lean) - drop
    # sideways: the foot is MID outside the axis of the hip, whatever its angle
    h = math.sqrt((MID + out) ** 2 + high**2 - MID**2)
    side = math.atan2(MID + out, high) - math.atan2(MID, h)
    # two links in the plane of the leg, knee towards the rear
    d = math.hypot(x, h)
    at_hip = math.acos((up * up + d * d - dn * dn) / (2 * up * d))
    upper = at_hip - math.atan2(x, h)
    lower = math.asin((x + up * math.sin(upper)) / dn)
    swing, knee = math.degrees(upper) - BEND, math.degrees(upper + lower) - 2 * BEND
    return math.degrees(side), swing, knee


def _within(p: dict[str, float], drop: float) -> tuple[float, float, float]:
    """``reach`` for ``drop`` mm, or as far as the hip and knee may turn at this size."""
    while True:
        side, swing, knee = reach(p, drop)
        if SWING[0] <= swing <= SWING[1] and KNEE[0] <= knee <= KNEE[1]:
            return side, swing, knee
        drop -= math.copysign(min(0.5, abs(drop)), drop)


def sequence(p: dict[str, float]) -> list[dict[str, Any]]:
    """Crouch, rise, step twice with each diagonal pair, lean both ways, stand. The feet that
    stand keep their place on the ground: at the keys exactly, between them within a few mm."""
    legs = ("FL", "FR", "RL", "RR")

    def pose(**by_leg: tuple[float, float, float]) -> dict[str, float]:
        out = {}
        for leg in legs:
            for k, v in enumerate(by_leg.get(leg, by_leg.get("all", (0.0, 0.0, 0.0)))):
                out[f"{leg}{k + 1}"] = round(float(v), 4)
        return out

    size = (p["upper_leg"] + p["lower_leg"]) / 280.0
    stay, lift = (0.0, 0.0, 0.0), _within(p, 42.0 * size)
    low, high = lift, _within(p, -22.0 * size)
    one, two = {"FL": lift, "RR": lift}, {"FR": lift, "RL": lift}

    def lean(mm: float) -> dict[str, float]:
        away, near = reach(p, out=mm), reach(p, out=-mm)
        return pose(FL=away, RL=away, FR=near, RR=near)

    steps: list[tuple[float, dict[str, float]]] = [
        (0.0, pose(all=stay)), (1.2, pose(all=low)), (1.6, pose(all=low)),
        (2.6, pose(all=high)), (3.4, pose(all=stay)),
        (4.0, pose(**one)), (4.6, pose(all=stay)), (5.2, pose(**two)), (5.8, pose(all=stay)),
        (6.4, pose(**one)), (7.0, pose(all=stay)), (7.6, pose(**two)), (8.2, pose(all=stay)),
        (8.8, lean(LEAN)), (9.1, pose(all=stay)), (9.4, lean(-LEAN)), (10.0, pose(all=stay)),
    ]  # fmt: skip
    keys = [{"t": t, "angles": a} for t, a in steps]
    return [{"name": "crouch_step_lean", "label": "Crouch, step and lean", "keys": keys}]


_KEPT: dict[str, tuple[Any, Any]] = {}  # the last body and leg of a warm worker, with their sizes


def _body(b: Builder, *look: str) -> _Body:
    """The body with its parts in ``b``; kept for the next build, which may change only the legs."""
    sizes = (*(b.p[k] for k in ("body_length", "body_width", "plate_gap")), *look)
    if _KEPT.get("body", (None, None))[0] != sizes:
        body = _Body(b, *look)
        _KEPT["body"] = (sizes, (body, [replace(q) for q in b.parts], dict(b.n)))
    body, parts, n = _KEPT["body"][1]
    b.parts[:] = [replace(q) for q in parts]
    b.n.update(n)
    return body  # type: ignore[no-any-return]


def _leg(b: Builder, *look: str) -> tuple[_Leg, dict[int, Any]]:
    """One leg and its mirrored solids, kept for the next build, which may change only the body."""
    sizes = (*(b.p[k] for k in ("upper_leg", "lower_leg", "plate_gap", "spring_coils")), *look)
    if _KEPT.get("leg", (None, None))[0] != sizes:
        leg = _Leg(b, *look)
        _KEPT["leg"] = (sizes, (leg, {i: x[2].mirror("XZ") for i, x in enumerate(leg.own)}))
    return _KEPT["leg"][1]  # type: ignore[no-any-return]


def build(params: dict[str, Any]) -> Design:
    p = bounded(params, PARAMS)
    p["spring_coils"] = float(round(p["spring_coils"]))
    b = Builder("walker", p)
    light = p["finish"] >= 0.5
    wall = "paint_gloss_white" if light else "anodized_dark"
    accent, low = ("gold" if light else "paint_gloss_orange"), "gunmetal"
    body = _body(b, accent, wall, low)
    leg, mirror = _leg(b, accent, wall, low)
    joints: list[Joint] = []
    pins: list[Pin] = []
    struts: list[Strut] = []
    feet: list[tuple[str, tuple[float, float, float], float]] = []
    links = ["base"]
    flip: Mat = (1.0, 0.0, 0.0, 0.0, 0.0, -1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0)
    for name, side, rear in (("FL", 1.0, 0), ("FR", -1.0, 0), ("RL", -1.0, 1), ("RR", 1.0, 1)):
        place = mul(turn_z(180.0 * rear), shift(body.hip_x, side * body.hip_y, 0.0))
        reflect = side < 0
        world = mul(place, flip) if reflect else place  # of points of the frame L
        where = {k: f"{name}_{k}" for k in LINKS} | {"base": "base"}

        def lib_at(m: Mat, world: Mat = world, reflect: bool = reflect) -> Mat:
            # components are symmetric about their own y, so a mirrored one is a turned one
            return mul(mul(world, m), flip) if reflect else mul(world, m)

        seen: dict[str, int] = {}
        for i, (kind, link, solid, mat, rho) in enumerate(leg.own):
            seen[kind] = k = seen.get(kind, 0) + 1
            shape = mirror[i] if reflect else solid
            label = (MIRROR if reflect else "") + kind
            part = f"{name}_{kind}" + (f"_{k}" if k > 1 else "")
            b.put(label, where[link], shape, mat, place, rho, part)
        for at, horn, link, horn_link in leg.servos:
            b.lib(SERVO, lib_at(at), {"horn": where[horn_link]}, where[link])
            for q in b.parts[-3:]:
                if q.name.endswith("/horn"):
                    q.placement = lib_at(horn)
                    q.shape = moved(b.cq, q.local, q.placement)
        for cid, at, link, _, over in leg.libs:
            b.lib(cid, lib_at(at), {}, where[link], **over)

        def spot(q: tuple[float, float, float], world: Mat = world) -> tuple[float, float, float]:
            return point(world, q)

        turn = 180.0 * rear
        ahead = point(turn_z(turn), (1.0, 0.0, 0.0))
        out = point(turn_z(turn), (0.0, 1.0, 0.0))
        back = (-out[0], -out[1], -out[2])
        sideways = ahead if side > 0 else (-ahead[0], -ahead[1], -ahead[2])
        servo_axis = point(leg.upper, (0.0, 0.0, KNEE_SERVO_Z))
        crank_pin = point(leg.upper, (-CRANK, 0.0, KNEE_SERVO_Z))
        lever_pin = point(leg.upper, (-CRANK, ROD_Y, -leg.up))
        hip, swing, knee = (f"{name}{k}" for k in (1, 2, 3))
        joints += [
            Joint(hip, "base", where["hip"], spot((0, 0, 0)), sideways, *OUTWARD, driver=SERVO),
            Joint(swing, where["hip"], where["upper"], spot((0, 0, 0)), out, *SWING, driver=SERVO),
            Joint(knee, where["upper"], where["lower"], spot(leg.knee), back, *KNEE),
            Joint(f"{knee}_crank", where["upper"], where["crank"], spot(servo_axis), back, *KNEE,
                  driver=SERVO, follows=(knee, 1.0)),
            Joint(f"{knee}_rod", where["crank"], where["rod"], spot(crank_pin), back,
                  -KNEE[1], -KNEE[0], follows=(knee, -1.0)),
        ]  # fmt: skip
        pins.append(
            Pin(f"{knee}_pin", where["rod"], where["lower"], spot(lever_pin), out, play=0.15)
        )
        struts.append(
            Strut(f"{name}_strut", where["upper"], where["lower"], spot(leg.a), spot(leg.c),
                  where["barrel"], where["strutrod"], where["spring"], SEAT_A, SEAT_B,
                  (COIL - WIRE / 2, COIL + WIRE / 2), leg.short - 1.0, leg.far + 1.0)
        )  # fmt: skip
        feet.append((where["lower"], spot(point(leg.lower, (0.0, MID, -leg.dn))), FOOT))
        links += [where[k] for k in LINKS]
    rate = _spring_rate(p)
    return Design(
        "four-legged inspection machine",
        b.parts,
        joints,
        links,
        _features(p),
        notes=[
            "Generic machine; dimensions are parameters, not a product copy.",
            "Joints per leg: 1 sideways, 2 swing of the upper leg, 3 bend of the knee. The knee "
            "servo sits high in the leg and moves the knee through a crank and a push rod.",
            f"Leg springs: {rate:.2f} N/mm each, from the wire, the coil diameter and the number "
            "of coils. The digital twin counts the mass of the struts, not the force of the "
            "springs.",
            "Wiring, screw threads and the seals of the struts are not modelled.",
        ],
        dimensions=_dimensions(p, body, leg),
        mass_basis="covers as solid ABS, plates as solid aluminium; servos, battery and board at "
        "datasheet mass",
        motions=sequence(p),
        pins=pins,
        struts=struts,
        feet=feet,
    )


def _spring_rate(p: dict[str, float]) -> float:
    """N/mm of the coil spring, G d^4 / (8 D^3 n), steel wire with G = 79 GPa."""
    return 79_000.0 * WIRE**4 / (8 * (2 * COIL) ** 3 * p["spring_coils"])


def stance(p: dict[str, float], kg: float, feet: int) -> dict[str, float]:
    """Torque (N·m) of the servos of one leg that carries its share of the weight, standing as
    drawn. The spring is as long as its place at the straightest knee, so it never comes loose."""
    load = kg * 9.80665 / feet
    lean = math.sin(math.radians(BEND))
    up, dn = p["upper_leg"], p["lower_leg"]
    d, step = _strut_length(up, 0.0), 1e-3
    lever = -(_strut_length(up, step) - d) / math.radians(step)  # mm of strut per radian of knee
    spring = _spring_rate(p) * (_strut_length(up, KNEE[0]) - d) * lever
    return {
        "sideways": load * MID / 1000,
        "swing": abs(load * (dn - up) * lean) / 1000,
        "knee": abs(load * dn * lean - spring) / 1000,
        "spring": spring / 1000,
    }


def checks(params: dict[str, Any], mass_g: float) -> list[dict[str, Any]]:
    """Can the servos carry the machine, on four feet and on two?"""
    p = bounded(params, PARAMS)
    limit = float(component(SERVO).specs["stall_torque_kgcm"]) * 0.0980665
    rows = []
    for feet in (4, 2):
        need = stance(p, mass_g / 1000, feet)
        name = max(("sideways", "swing", "knee"), key=lambda k: need[k])
        share = need[name] / limit
        rows.append(
            {
                "name": f"servos carry the machine on {feet} feet",
                "status": "passed" if share <= 0.5 else "failed",
                "detail": f"{mass_g / 1000:.2f} kg: the {name} servo needs {need[name]:.2f} N·m, "
                f"{share:.0%} of its stall torque (limit 50%); the spring takes "
                f"{need['spring']:.2f} N·m off the knee",
            }
        )
    # a lifted leg folds its knee against the spring, with nothing on the foot to help
    up, folded = p["upper_leg"], reach(p, 42.0 * (p["upper_leg"] + p["lower_leg"]) / 280.0)[2]
    here, step = _strut_length(up, folded), 1e-3
    lever = (here - _strut_length(up, folded + step)) / math.radians(step)
    spring = _spring_rate(p) * (_strut_length(up, KNEE[0]) - here) * lever / 1000
    need_all = spring + LIFTED
    rows.append(
        {
            "name": "knee servos lift the legs against the springs",
            "status": "passed" if need_all <= 0.5 * limit else "failed",
            "detail": f"knee bent by {folded:.0f} deg: {spring:.2f} N·m from the spring and "
            f"{LIFTED:.1f} N·m for the leg itself, {need_all / limit:.0%} of the stall torque "
            "(limit 50%)",
        }
    )
    return rows


def _features(p: dict[str, float]) -> list[dict[str, Any]]:
    def row(name: str, kind: str, *names: str, **more: float) -> dict[str, Any]:
        return {"name": name, "kind": kind, "drives": {n: n for n in names},
                "dims": {n: p[n] for n in names} | more}  # fmt: skip

    return [
        row("Frame plates", "plates", "body_length", "body_width"),
        row("Covers, vents and fins", "layers", "plate_gap"),
        row("Hip carriers", "plates"),
        row("Upper legs", "plates", "upper_leg"),
        row("Knee linkages", "linkage", crank=CRANK, rod=p["upper_leg"] + KNEE_SERVO_Z),
        row("Spring struts", "spring", "spring_coils", wire=WIRE),
        row("Lower legs and feet", "plates", "lower_leg"),
    ]


def _dimensions(p: dict[str, float], body: _Body, leg: _Leg) -> list[dict[str, Any]]:
    x, y = body.hip_x, body.hip_y + 80.0
    knee = (x + leg.knee[0], y, leg.knee[2])
    foot = point(leg.lower, (0.0, 0.0, -leg.dn))
    c, s = math.cos(math.radians(BEND)), math.sin(math.radians(BEND))
    return [
        {"param": "upper_leg", "link": "FL_upper", "from": (x, y, 0.0), "to": knee,
         "out": (-50 * c, 0.0, 50 * s), "kind": "linear"},
        {"param": "lower_leg", "link": "FL_lower", "from": knee, "to": (x + foot[0], y, foot[2]),
         "out": (-50 * c, 0.0, -50 * s), "kind": "linear"},
        {"param": "body_length", "link": "base", "from": (-body.half, 0.0, 65.0),
         "to": (body.half, 0.0, 65.0), "out": (0.0, 0.0, 50.0), "kind": "linear"},
        {"param": "body_width", "link": "base", "from": (0.0, -body.w, 47.0),
         "to": (0.0, body.w, 47.0), "out": (0.0, 0.0, 45.0), "kind": "linear"},
    ]  # fmt: skip
