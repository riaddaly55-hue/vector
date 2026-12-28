"""A small three-axis robot arm (yaw, shoulder, elbow) from reach and payload: loads, drives,
sections, CAD description, a pick and place, bill of materials. Hand formulas in SI units; the
heavy solvers are called by ``vector.tools.machine``, which checks these numbers with them."""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field
from typing import Any

from vector.actuators import servo
from vector.actuators.motor import Motor
from vector.systems import heat

G = 9.80665
STEEL = 7870.0  # kg/m³
GAP = 1.0  # mm between the links
FLANGE = (20.0, 10.0)  # radius, thickness, mm
RATIOS = (30.0, 50.0, 80.0, 100.0, 120.0)
MARGIN = 1.25  # least margin of the motor current that may flow all the time
EFFICIENCY = 0.8  # of the gearbox
WARM = 75.0  # °C, housing at most, air at 25: the grease and the encoder live long
COLUMN_SHARE = 0.25  # of the allowed sag, at most
SHOULDER, ELBOW = 110.0, 100.0  # range to both sides, degrees


@dataclass(frozen=True)
class Drive:
    """Motor with planetary gearbox, encoder and brake: typical of its size, no maker's data."""

    name: str
    motor: Motor
    diameter_mm: float
    length_mm: float
    mass_kg: float
    peak_nm: float  # at the output, limit of the gearbox
    cost_usd: float


def _drive(d: float, ln: float, kg: float, peak: float, usd: float, *m: float) -> Drive:
    ohm, kt, idle, inertia, wh, ha = m
    motor = Motor(24.0, ohm, kt, idle, ha, wh, 125.0, inertia)
    return Drive(f"{d:.0f} mm servo drive, 24 V", motor, d, ln, kg, peak, usd)


DRIVES = (
    _drive(28, 70, 0.20, 4, 90, 1.5, 0.020, 0.10, 1.0e-6, 4.0, 14.0),
    _drive(36, 85, 0.42, 12, 130, 0.8, 0.030, 0.15, 5.0e-6, 2.5, 8.5),
    _drive(42, 95, 0.75, 25, 170, 0.4, 0.045, 0.20, 1.5e-5, 1.8, 5.5),
    _drive(57, 110, 1.50, 60, 240, 0.2, 0.060, 0.30, 5.0e-5, 1.2, 3.5),
    _drive(80, 130, 3.20, 150, 420, 0.09, 0.080, 0.50, 2.0e-4, 0.8, 2.0),
    _drive(100, 150, 5.50, 280, 650, 0.05, 0.100, 0.70, 6.0e-4, 0.5, 1.3),
)


@dataclass(frozen=True)
class Need:
    reach_mm: float = 450.0  # shoulder axis to the flange, arm straight
    payload_kg: float = 1.0
    move_s: float = 1.0  # time for a quarter turn of any axis
    hours: float = 2.0
    sag_mm: float = 0.9  # elastic, arm stretched out with its payload
    safety: float = 2.0  # against yield
    upper: float | None = None  # shoulder to elbow; else 55 % of the reach

    @property
    def upper_mm(self) -> float:
        return self.upper or round(0.55 * self.reach_mm)

    @property
    def fore_mm(self) -> float:
        return self.reach_mm - self.upper_mm

    @property
    def cube_mm(self) -> float:
        """Side of the payload, drawn as a steel cube."""
        return round(1000 * float((self.payload_kg / STEEL) ** (1 / 3)), 1)


@dataclass(frozen=True)
class Metal:
    id: str
    name: str
    e_mpa: float
    rho: float
    yield_mpa: float
    fatigue_mpa: float | None
    usd_kg: float


@dataclass
class Design:
    need: Need
    metal: Metal
    height_mm: float = 30.0
    thick_mm: float = 10.0
    pin_mm: float = 10.0
    column_mm: float = 40.0
    shoulder: Drive = DRIVES[2]
    elbow: Drive = DRIVES[1]
    yaw: Drive = DRIVES[1]
    ratios: dict[str, float] = field(default_factory=dict)
    loads: dict[str, dict[str, float]] = field(default_factory=dict)

    @property
    def boss_mm(self) -> float:
        return max(self.height_mm / 2 + 4, self.pin_mm / 2 + 8)

    @property
    def shoulder_z(self) -> float:
        """Shoulder axis above the turret's underside: folded forearm stays above the base."""
        need = max(0.36 * self.need.reach_mm, self.shoulder.diameter_mm / 2 + 30)
        return round(need + self.boss_mm)

    @property
    def base_mm(self) -> tuple[float, float]:
        """Radius and height of the base; the yaw drive sits inside."""
        return max(60.0, self.yaw.diameter_mm / 2 + 32), self.yaw.length_mm + 12

    @property
    def axis_z(self) -> float:
        """Shoulder axis above the table."""
        return self.base_mm[1] + 0.5 + self.shoulder_z


def masses(d: Design) -> list[tuple[str, float, float]]:
    """(what, kg, metres from the shoulder axis with the arm stretched out)."""
    n, m = d.need, 1e-3
    bar = d.metal.rho * d.thick_mm * d.height_mm * 1e-6
    flange = d.metal.rho * math.pi * FLANGE[0] ** 2 * FLANGE[1] * 1e-9
    return [
        ("upper arm", bar * n.upper_mm * m, n.upper_mm / 2 * m),
        ("elbow drive", d.elbow.mass_kg, n.upper_mm * m),
        ("forearm", bar * n.fore_mm * m, (n.upper_mm + n.fore_mm / 2) * m),
        ("flange", flange, (n.reach_mm - FLANGE[1] / 2) * m),
        ("payload", n.payload_kg, (n.reach_mm + n.cube_mm / 2) * m),
    ]


def _axis(rows: list[tuple[float, float]]) -> dict[str, float]:
    """Holding torque and moment of inertia of (kg, m) about their axis."""
    return {
        "hold_nm": G * sum(k * x for k, x in rows),
        "inertia": sum(k * x * x for k, x in rows) * 1.05,  # own inertia of the parts
    }


def loads(d: Design, rows: list[tuple[str, float, float]] | None = None) -> dict[str, Any]:
    rows = rows or masses(d)
    ln = d.need.upper_mm * 1e-3
    sh = _axis([(k, x) for _, k, x in rows])
    el = _axis([(k, x - ln) for _, k, x in rows if x > ln + 1e-9])
    return {
        "shoulder": sh,
        "elbow": el,
        "yaw": {"hold_nm": 0.0, "inertia": sh["inertia"] + 0.008},
    }


def warmth(
    drive: Drive, load: dict[str, float], ratio: float, move_s: float, copper_w: float
) -> dict[str, float]:
    """Mean losses of one drive over the sizing cycle, W, and its steady temperatures, °C. The
    copper warms the winding; the gearbox (lifting, speeding up and braking) and the idle running
    of the motor warm the housing."""
    way, cycle = math.pi / 2, 1.5 * move_s
    swing = load["inertia"] * speed(move_s)[0] ** 2 / 2
    lost = 1 / EFFICIENCY - 1
    gear = (load["hold_nm"] * way * lost + swing * (lost + 1 - EFFICIENCY)) / cycle
    m = drive.motor
    idle = m.kt_nm_a * m.no_load_a * way * ratio / cycle
    net = heat.Net(
        [heat.Part("winding", copper_w, 1.0), heat.Part("housing", gear + idle, 1.0)],
        [heat.Link("winding", "housing", 1 / m.r_winding_housing),
         heat.Link("housing", "air", 0.0, surface(drive), drive.length_mm / 1e3, 0.85)],
        25.0,
    )  # fmt: skip
    winding, housing = heat.steady(net)["temps"]
    return {"copper_w": copper_w, "gear_w": gear, "idle_w": idle,
            "winding_c": float(winding), "housing_c": float(housing)}  # fmt: skip


def surface(d: Drive) -> float:
    r = d.diameter_mm / 2e3
    return 2 * math.pi * r * (r + d.length_mm / 1e3)


def choose(load: dict[str, float], move_s: float, least_nm: float = 0.0) -> tuple[Drive, float]:
    """Lightest drive that holds and moves the axis, with the ratio that heats it least."""
    move = servo.Move(90.0, move_s, move_s / 2)
    # a loop that swings a little asks for more than the plan; most for an axis without weight,
    # whose whole torque comes from the motion
    spare = 1.35 if load["hold_nm"] else 1.5
    for d in DRIVES:
        best: tuple[float, float] | None = None
        for r in RATIOS:
            ax = servo.Axis(r, EFFICIENCY, 0.0, load["inertia"], 0.0, load["hold_nm"])
            s = servo.size(d.motor, ax, move)
            peak = output_peak(load, move_s)
            ok = (
                s["ok"]
                and (s["current_margin"] or 0) >= MARGIN
                and s["voltage_needed_v"] <= 0.9 * d.motor.voltage_v
                and max(peak * spare, least_nm) <= d.peak_nm
            )
            if ok:
                copper = s["rms_current_a"] ** 2 * s["hot_resistance_ohm"]
                warm = warmth(d, load, r, move_s, copper)
                ok = warm["housing_c"] <= WARM and warm["winding_c"] <= d.motor.winding_max_c - 10
            if ok and (best is None or s["rms_current_a"] < best[0]):
                best = (s["rms_current_a"], r)
        if best:
            return d, best[1]
    raise ValueError(
        "no drive of the list carries this axis: a shorter reach, a smaller payload or a slower "
        "move is needed"
    )


def speed(move_s: float) -> tuple[float, float]:
    """Highest speed and acceleration of a quarter turn, rad/s and rad/s²."""
    ta = move_s / 3
    w = math.pi / 2 / (move_s - ta)
    return w, w / ta


def output_peak(load: dict[str, float], move_s: float) -> float:
    return load["hold_nm"] + load["inertia"] * speed(move_s)[1]


def tip_load(d: Design) -> float:
    """Force at the end of the stretched arm that gives neither less moment at the shoulder nor
    less sag than the spread weights. A weight at a before the end L is replaced by a/L of it (its
    sag would be a²(3L−a)/2L³); one beyond the end, as the payload, by (3a−L)/2L."""
    ln = d.need.reach_mm * 1e-3
    return G * sum(k * max(a / ln, (3 * a - ln) / (2 * ln)) for _, k, a in masses(d))


def swing(d: Design) -> float:
    """Largest torque of a move over the holding torque: the stress grows as much."""
    load = d.loads["shoulder"]
    return output_peak(load, d.need.move_s) / load["hold_nm"]


def least_height(d: Design) -> float:
    """Bar that carries the peak torque: safe against yield, 1.5 against fatigue; 2.2 for the
    edges of holes and slots."""
    limit = d.metal.yield_mpa / d.need.safety
    if d.metal.fatigue_mpa:
        limit = min(limit, 2 * d.metal.fatigue_mpa / 1.5)
    moment = tip_load(d) * d.need.reach_mm * swing(d) * 2.2
    return even(math.sqrt(6 * moment / (d.thick_mm * limit)))


def way_of(d: Design) -> dict[str, float]:
    """Farthest point and highest speed of the payload when all three axes run at once."""
    n, w = d.need, speed(d.need.move_s)[0]
    side = 0.71 * n.cube_mm
    far = math.hypot(n.reach_mm + n.cube_mm, side) * 1e-3
    fore = math.hypot(n.fore_mm + n.cube_mm, side) * 1e-3
    return {"far_m": far, "speed": w * math.hypot(far + fore, far)}


def inertias(d: Design) -> tuple[float, float]:
    """Least and largest inertia that the shoulder motor has to turn: folded and empty, and
    stretched out with the payload; the turning motor included."""
    motor = d.shoulder.motor.inertia_kg_m2 * d.ratios["shoulder"] ** 2
    ln, bend = d.need.upper_mm * 1e-3, math.radians(ELBOW)
    least = 0.0
    for what, k, x in masses(d):
        s = max(0.0, x - ln)
        if what != "payload":
            least += k * (x * x if x <= ln else ln * ln + s * s + 2 * ln * s * math.cos(bend))
    return least + motor, d.loads["shoulder"]["inertia"] + motor


def beam(d: Design, load_n: float) -> dict[str, float]:
    """Timoshenko cantilever of the plain bar: sag and bending stress."""
    ln, b, h, e = d.need.reach_mm, d.thick_mm, d.height_mm, d.metal.e_mpa
    i = b * h**3 / 12
    shear = load_n * ln / (5 / 6 * e / 2.66 * b * h)
    return {"sag_mm": load_n * ln**3 / (3 * e * i) + shear, "mpa": load_n * ln * h / 2 / i}


def column(d: Design) -> dict[str, float]:
    """Column under the shoulder moment: stress, and what its bending adds to the sag."""
    a, m = d.column_mm, loads(d)["shoulder"]["hold_nm"] * 1e3
    i = a**4 / 12
    tilt = m * d.shoulder_z / (d.metal.e_mpa * i)
    return {"mpa": m * a / 2 / i, "sag_mm": tilt * d.need.reach_mm}


def even(x: float) -> float:
    return 2.0 * math.ceil(x / 2 - 1e-9)


def first(need: Need, metal: Metal) -> Design:
    """Drives and bar that fit each other: the drives' mass bends the bar, whose mass loads them."""
    d = Design(need, metal)
    for _ in range(12):
        was = (d.height_mm, d.thick_mm, d.shoulder, d.elbow, d.yaw, d.pin_mm)
        w = loads(d)
        for name in ("elbow", "shoulder", "yaw"):
            drive, d.ratios[name] = choose(w[name], need.move_s)
            setattr(d, name, drive)
        d.loads = loads(d)
        hold = d.loads["shoulder"]["hold_nm"]
        d.thick_mm = 8.0 if hold < 6 else 10.0 if hold < 20 else 15.0 if hold < 60 else 20.0
        # pin in torsion at a third of the shear yield of 4340 steel (470 MPa)
        peak = output_peak(d.loads["shoulder"], need.move_s) * 1e3
        d.pin_mm = max(8.0, even((16 * peak / (math.pi * 0.577 * 470 / 3)) ** (1 / 3)))
        d.column_mm = max(40.0, even(d.shoulder.diameter_mm * 0.7))
        most = COLUMN_SHARE * need.sag_mm
        d.column_mm = max(d.column_mm, even(d.column_mm * (column(d)["sag_mm"] / most) ** 0.25))
        p = tip_load(d)
        h = (4 * p * need.reach_mm**3 / (metal.e_mpa * d.thick_mm * need.sag_mm)) ** (1 / 3)
        d.height_mm = max(16.0, even(h * 1.02), least_height(d))
        if was == (d.height_mm, d.thick_mm, d.shoulder, d.elbow, d.yaw, d.pin_mm):
            break
    return d


# ---- CAD -------------------------------------------------------------------------------------
GOLD, BRONZE, GREY, DARK = "#d9a441", "#c27c1e", "#9a9a9a", "#3a3a3a"


def _circle(r: float, x: float, y: float, plane: str, dist: float, cut: bool) -> dict[str, Any]:
    return {
        "op": "extrude",
        "plane": plane,
        "profile": {"kind": "circle", "radius": r, "center": [x, y]},
        "distance": dist,
        "both": plane == "XZ",
        "mode": "cut" if cut else "add",
    }


def _slot(at: float, length: float, h: float, t: float) -> dict[str, Any]:
    return {
        "op": "extrude",
        "plane": "XZ",
        "profile": {
            "kind": "slot",
            "length": length * 0.4,
            "width": h * 0.36,
            "center": [0, at],
            "angle": 90,
        },
        "distance": t,
        "both": True,
        "mode": "cut",
    }


def _bar(d: Design, name: str, length: float, far: bool, color: str) -> dict[str, Any]:
    t, h = d.thick_mm, d.height_mm
    feats: list[dict[str, Any]] = [
        {"op": "box", "x": h, "y": t, "z": length},
        {"op": "transform", "translate": [0, 0, length / 2]},
    ]
    ends = [0.0, length] if far else [0.0]
    feats += [_circle(d.boss_mm, 0, z, "XZ", t / 2, False) for z in ends]
    feats += [_circle(d.pin_mm / 2, 0, z, "XZ", t, True) for z in ends]
    feats += [_slot(length / 2, length, h, t), {"op": "fillet", "radius": 2, "edges": "|Y"}]
    return {"name": name, "material": d.metal.id, "color": color, "features": feats}


def _rod(name: str, r: float, length: float, axis: str, material: str) -> dict[str, Any]:
    f = {"op": "cylinder", "radius": r, "height": length, "axis": axis}
    return {"name": name, "material": material, "color": GREY, "features": [f]}


def _motor(d: Drive, name: str, axis: str) -> dict[str, Any]:
    """Drive as a cylinder with its real mass."""
    r, ln = d.diameter_mm / 2, d.length_mm
    part = _rod(name, r, ln, axis, "steel-1018")
    del part["material"]
    return {**part, "color": DARK, "density_kg_m3": d.mass_kg / (math.pi * r * r * ln * 1e-9)}


def parts(d: Design) -> dict[str, dict[str, Any]]:
    """The parts to be made."""
    (r, h), z, a = d.base_mm, d.shoulder_z, d.column_mm
    yaw = d.yaw
    bolts = [(r - 11, 0.0), (0.0, r - 11), (11 - r, 0.0), (0.0, 11 - r)]
    top = z + d.boss_mm
    return {
        "base": {
            "name": "base",
            "material": d.metal.id,
            "color": DARK,
            "features": [
                _circle(r, 0, 0, "XY", 10, False),  # foot with the screws
                _circle(r - 22, 0, 0, "XY", h, False),
                _circle(yaw.diameter_mm / 2 + 0.5, 0, 0, "XY", yaw.length_mm + 2, True),
                _circle(d.pin_mm / 2 + 0.5, 0, 0, "XY", h, True),
                *[_circle(3.3, x, y, "XY", h, True) for x, y in bolts],
            ],
        },
        "turret": {
            "name": "turret",
            "material": d.metal.id,
            "color": GREY,
            "features": [
                {"op": "box", "x": a, "y": a, "z": top - 10},
                {"op": "transform", "translate": [0, 0, 10 + (top - 10) / 2]},
                _circle(r - 6, 0, 0, "XY", 20, False),
                _circle(d.pin_mm / 2 + 0.5, 0, z, "XZ", a, True),
            ],
        },
        "upper_arm": _bar(d, "upper_arm", d.need.upper_mm, True, GOLD),
        "forearm": _bar(d, "forearm", d.need.fore_mm - FLANGE[1], False, BRONZE),
        "flange": _rod("flange", FLANGE[0], FLANGE[1], "Z", d.metal.id),
    }


def shoulder_range(d: Design) -> float:
    """Range of the shoulder to both sides, degrees: as far as the payload keeps clear of the base
    at every angle of the elbow."""
    radius, top = d.base_mm
    half = d.need.cube_mm * 0.71 + 3

    def clear(q1: float) -> bool:
        for q2 in range(0, int(ELBOW) + 1, 5):
            x, z = tip(d, q1, q2)
            if z - half < top and abs(x) - half < radius:
                return False
        return True

    good = 0.0
    for q1 in range(0, int(SHOULDER) + 1, 5):
        if not clear(q1):
            break
        good = float(q1)
    return good


def assembly(d: Design) -> dict[str, Any]:
    p, n, t, a = parts(d), d.need, d.thick_mm, d.column_mm
    cube = n.cube_mm
    turn = {"type": "revolute", "axis": [0, 1, 0], "child_axis": [0, 1, 0]}

    def fixed(x: float, y: float, z: float) -> dict[str, Any]:
        return {"type": "fixed", "origin": [x, y, z]}

    wide = shoulder_range(d)
    first_pin = a + GAP + t + 1  # through the column and the link
    second = 2 * t + GAP + 1
    r = d.pin_mm / 2 - 0.05
    return {
        "name": "robot_arm",
        "unit": "mm",
        "instances": [
            {"name": "base", "part": p["base"]},
            {
                "name": "yaw_drive",
                "part": _motor(d.yaw, "yaw_drive", "Z"),
                "parent": "base",
                "joint": fixed(0, 0, d.yaw.length_mm / 2),
            },
            {
                "name": "turret",
                "part": p["turret"],
                "parent": "base",
                "joint": {
                    "type": "revolute",
                    "origin": [0, 0, d.base_mm[1] + 0.5],
                    "axis": [0, 0, 1],
                    "lower": -170.0,
                    "upper": 170.0,
                },
            },
            {
                "name": "shoulder_drive",
                "part": _motor(d.shoulder, "shoulder_drive", "Y"),
                "parent": "turret",
                "joint": fixed(0, -a / 2 - d.shoulder.length_mm / 2, d.shoulder_z),
            },
            {
                "name": "upper_arm",
                "part": p["upper_arm"],
                "parent": "turret",
                "joint": {
                    **turn,
                    "origin": [0, a / 2 + GAP + t / 2, d.shoulder_z],
                    "lower": -wide,
                    "upper": wide,
                    "value": 30.0,
                },
            },
            {
                "name": "shoulder_pin",
                "part": _rod("shoulder_pin", r, first_pin, "Y", "steel-4340"),
                "parent": "upper_arm",
                "joint": fixed(0, t / 2 + 1 - first_pin / 2, 0),
            },
            {
                "name": "elbow_drive",
                "part": _motor(d.elbow, "elbow_drive", "Y"),
                "parent": "upper_arm",
                "joint": fixed(0, -t / 2 - d.elbow.length_mm / 2, n.upper_mm),
            },
            {
                "name": "elbow_pin",
                "part": _rod("elbow_pin", r, second, "Y", "steel-4340"),
                "parent": "upper_arm",
                "joint": fixed(0, second / 2 - t / 2, n.upper_mm),
            },
            {
                "name": "forearm",
                "part": p["forearm"],
                "parent": "upper_arm",
                "joint": {
                    **turn,
                    "origin": [0, t + GAP, n.upper_mm],
                    "lower": -ELBOW,
                    "upper": ELBOW,
                    "value": 75.0,
                },
            },
            {
                "name": "flange",
                "part": p["flange"],
                "parent": "forearm",
                "joint": fixed(0, 0, n.fore_mm - FLANGE[1] / 2),
            },
            {
                "name": "payload",
                "part": {
                    "name": "payload",
                    "color": "#6b6b6b",
                    "density_kg_m3": n.payload_kg / (cube**3 * 1e-9),
                    "features": [{"op": "box", "x": cube, "y": cube, "z": cube}],
                },
                "parent": "flange",
                "joint": fixed(0, 0, FLANGE[1] / 2 + cube / 2),
            },
        ],
        "check_poses": [
            {"turret": 90.0, "upper_arm": -wide, "forearm": ELBOW},
            {"turret": -90.0, "upper_arm": wide, "forearm": -ELBOW},
        ],
    }


#: where each moving part of the assembly hangs with the arm stretched: name, along the arm
def places(d: Design) -> dict[str, float]:
    n = d.need
    return {
        "upper_arm": 0.0,
        "shoulder_pin": 0.0,
        "elbow_drive": n.upper_mm,
        "elbow_pin": n.upper_mm,
        "forearm": n.upper_mm,
        "flange": n.reach_mm - FLANGE[1] / 2,
        "payload": n.reach_mm + n.cube_mm / 2,
    }


def weighed(d: Design, cad: dict[str, Any]) -> list[tuple[str, float, float]]:
    """Mass rows of :func:`loads` from the mass and centre of every CAD part."""
    out = []
    for name, at in places(d).items():
        m = cad[name]["mass_properties"]
        out.append((name, m["mass_kg"], (at + m["center_of_mass_mm"][2]) * 1e-3))
    return out


def stretched(d: Design, load_n: float) -> dict[str, Any]:
    """Finite-element model: both links as one bar, clamped at the shoulder axis."""
    n, t, h = d.need, d.thick_mm, d.height_mm
    u = n.upper_mm
    feats = [
        {"op": "box", "x": h, "y": t, "z": n.reach_mm},
        {"op": "transform", "translate": [0, 0, n.reach_mm / 2]},
        _circle(d.boss_mm, 0, u, "XZ", t / 2, False),
        _circle(d.pin_mm / 2, 0, u, "XZ", t, True),
        _slot(u / 2, u, h, t),
        _slot(u + n.fore_mm / 2, n.fore_mm, h, t),
    ]
    return {
        "part": {"name": "stretched_arm", "material": d.metal.id, "features": feats},
        "supports": [{"faces": "<Z"}],
        "loads": [{"kind": "force", "faces": ">Z", "vector": [-load_n, 0, 0]}],
    }


# ---- pick and place --------------------------------------------------------------------------
def tip(d: Design, q1: float, q2: float) -> tuple[float, float]:
    """Centre of the payload: from the yaw axis and above the table, mm; angles in degrees."""
    a, b, n = math.radians(q1), math.radians(q1 + q2), d.need
    far = n.fore_mm + n.cube_mm / 2
    x = n.upper_mm * math.sin(a) + far * math.sin(b)
    return x, d.axis_z + n.upper_mm * math.cos(a) + far * math.cos(b)


def angles(d: Design, x: float, z: float) -> tuple[float, float]:
    """Shoulder and elbow angle for a payload centre, elbow up."""
    n = d.need
    a, b, dz = n.upper_mm, n.fore_mm + n.cube_mm / 2, z - d.axis_z
    c = (x * x + dz * dz - a * a - b * b) / (2 * a * b)
    if abs(c) > 1:
        raise ValueError("the place is out of reach")
    q2 = math.acos(c)
    q1 = math.atan2(x, dz) - math.atan2(b * math.sin(q2), a + b * math.cos(q2))
    return math.degrees(q1), math.degrees(q2)


def pick_and_place(d: Design) -> dict[str, Any]:
    """Way points (degrees) and key frames of one cycle, moved as the drives were sized for."""
    n = d.need
    lift, wide = 0.25 * n.reach_mm, shoulder_range(d) - 5

    def fits(x: float, z: float) -> bool:
        try:
            return all(angles(d, x, h)[0] < wide for h in (z, z + lift))
        except ValueError:
            return False

    # the nearest place that keeps away from the ends of the joints; a short arm needs a stand
    spots = [
        (0.01 * x * n.reach_mm, 0.05 * h * n.reach_mm) for h in range(15) for x in range(70, 96, 5)
    ]
    found = next(((x, h) for x, h in spots if fits(x, h + n.cube_mm / 2 + 5)), None)
    if found is None:
        raise ValueError("no place for the payload is within the range of the joints")
    far, stand = found
    low = stand + n.cube_mm / 2 + 5
    stops = []
    for what, yaw, z in (
        ("above the part", -45.0, low + lift),
        ("at the part", -45.0, low),
        ("lifted", -45.0, low + lift),
        ("above the place", 45.0, low + lift),
        ("at the place", 45.0, low),
        ("lifted", 45.0, low + lift),
    ):
        q1, q2 = angles(d, far, z)
        stops.append({"what": what, "turret": yaw, "upper_arm": q1, "forearm": q2, "z_mm": z})
    keys: list[dict[str, Any]] = []
    t, joints = 0.2, ("turret", "upper_arm", "forearm")
    keys.append({"t": 0.0, "values": {f"servo_{j}": stops[0][j] for j in joints}})
    for a, b in itertools.pairwise(stops):
        most = max(abs(float(b[j]) - float(a[j])) for j in joints)  # type: ignore[arg-type]
        span = max(0.35, math.sqrt(most / 90)) * n.move_s
        for i in range(39):
            s = servo.profile(servo.Move(1.0, 1.0), i / 38)[0] / math.radians(1.0)
            v = {f"servo_{j}": float(a[j]) + s * (float(b[j]) - float(a[j])) for j in joints}  # type: ignore[arg-type]
            keys.append({"t": round(t + i / 38 * span, 4), "values": v})
        t += span + 0.2
    lowest = min(
        tip(d, k["values"]["servo_upper_arm"], k["values"]["servo_forearm"])[1] for k in keys
    )
    return {
        "stops": stops,
        "keys": keys,
        "seconds": round(t, 3),
        "lowest_mm": lowest,
        "far_mm": far,
        "stand_mm": stand,
    }


# ---- bill of materials -----------------------------------------------------------------------
def bom(d: Design, made: dict[str, dict[str, Any]], cad: dict[str, Any], battery: Any) -> Any:
    rows: list[dict[str, Any]] = []

    def add(item: str, qty: float, what: str, kg: float, usd: float, how: str) -> None:
        rows.append(
            {
                "item": item,
                "qty": qty,
                "what": what,
                "kg": round(kg, 3),
                "usd": round(usd, 2),
                "how": how,
            }
        )

    for name in parts(d):
        m = made.get(name)
        kg = cad[name]["mass_properties"]["mass_kg"]
        add(name.replace("_", " "), 1, f"{d.metal.name}, milled", kg,
            m["cost_usd"] if m else 0.0, "estimate" if m else "not estimated")  # fmt: skip
    for axis in ("yaw", "shoulder", "elbow"):
        drive: Drive = getattr(d, axis)
        add(f"{axis} drive", 1, f"{drive.name}, {d.ratios[axis]:g}:1, encoder, brake",
            drive.mass_kg, drive.cost_usd, "typical")  # fmt: skip
    for name in ("shoulder_pin", "elbow_pin"):
        kg = cad[name]["mass_properties"]["mass_kg"]
        add(name.replace("_", " "), 1, f"steel 4340, {d.pin_mm:g} mm", kg, 6, "typical")
    if battery:
        add("battery", 1, f"{battery['cells']} × {battery['cell_name']}, protected",
            battery["kg"], 40 + 6 * battery["cells"], "typical")  # fmt: skip
    add("axis controllers", 3, "24 V motor drivers with position loop", 0.05, 55, "typical")
    add("main controller", 1, "small computer or microcontroller", 0.08, 45, "typical")
    add("emergency stop", 1, "button, two channels, with relay", 0.25, 60, "typical")
    add("wiring and screws", 1, "cables, plugs, fuse, M6 and M4 screws", 0.3, 45, "typical")
    return rows


def csv(rows: list[dict[str, Any]]) -> str:
    out = ["item,quantity,description,mass each (kg),cost each (USD),basis of the cost"]
    for r in rows:
        item, what, how = (
            '"' + str(r[k]).replace('"', '""') + '"' for k in ("item", "what", "how")
        )
        out.append(f"{item},{r['qty']:g},{what},{r['kg']:g},{r['usd']:.2f},{how}")
    kg, usd = total(rows)
    return "\n".join([*out, f"total,,,{kg:.3f},{usd:.2f},"]) + "\n"


def total(rows: list[dict[str, Any]]) -> tuple[float, float]:
    return sum(r["qty"] * r["kg"] for r in rows), sum(r["qty"] * r["usd"] for r in rows)
