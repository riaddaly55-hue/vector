"""Multibody motion (Directive #4 capability 6): specs, the MJCF builder and closed-form references.

Data and pure functions only; nothing here imports MuJoCo. A request never carries MJCF: it
carries a ``ModelSpec`` (bodies in a tree, hinge or slide joints with limits, geoms, explicit
inertia, motors or position/velocity servos, ``connect`` loop closures), validated here, and
``build_mjcf`` writes the XML with ElementTree (every attribute is a validated number or a name
matching ``Name``). The forge worker (``vector.forge.ops.multibody``) and the digital-twin worker
(``vector.forge.twin_worker``) compile that XML with MuJoCo.

Units are SI (m, kg, s, N, N·m) except angles: hinge positions, ranges, targets and initial
values are in degrees (the CAD engine's convention); the builder converts them to radians.

Four kinds of request:

* ``benchmark``  textbook cases with independent references: ``pendulum`` (small-angle period
                 2π√(L/g) and the exact period 4√(L/g)·K(sin θ0/2) by the arithmetic-geometric
                 mean), ``double_pendulum`` (energy conservation without damping; chaotic: a
                 short-horizon comparison with an independent SciPy integration of the
                 Lagrangian equations and the separation of two nearby starts),
                 ``slider_crank`` (piston position and velocity vs the closed-form kinematics)
                 and ``arm_statics`` (gravity holding torques of the generic three-joint robot
                 arm template vs hand statics τ = Σ m g x on the CAD engine's mass properties).
* ``model``      a ``ModelSpec`` from the request: simulate (keyframed controls), statics
                 (holding torques at the initial pose) or export (the MJCF text).
* ``assembly``   a CAD assembly (a template or an ``AssemblySpec``) exported to a model with
                 the CAD engine's masses, centres of mass and inertia tensors, one hinge or
                 slide per joint and one position servo per moving joint; then simulate,
                 statics or export (the model spec the digital twin loads).
"""

from __future__ import annotations

import itertools
import math
import xml.etree.ElementTree as ET
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

G = 9.81  # m/s², MuJoCo's default gravity magnitude (used by every reference here)
MAX_BODIES = 40
MAX_GEOMS = 8  # per body
MAX_ACTUATORS = 40
MAX_EQUALITIES = 16
MAX_STEPS = 2_000_000  # duration / timestep of one simulation
MAX_FRAMES = 1200  # animation frames kept in a result
MAX_KEYFRAMES = 200

Name = Annotated[str, Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9_\-]+$")]
Num = Annotated[float, Field(ge=-1e6, le=1e6, allow_inf_nan=False)]
Len = Annotated[float, Field(ge=-100.0, le=100.0, allow_inf_nan=False)]  # m
Pos = Annotated[float, Field(gt=0, le=1e6, allow_inf_nan=False)]
NonNeg = Annotated[float, Field(ge=0, le=1e6, allow_inf_nan=False)]
Vec3 = tuple[Len, Len, Len]


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GeomSpec(_M):
    """A shape on a body (MuJoCo sizes: half-extents for boxes, radius (+ half-length))."""

    type: Literal["box", "sphere", "capsule", "cylinder"] = "capsule"
    size: list[Annotated[float, Field(gt=0, le=50, allow_inf_nan=False)]] = Field(
        default_factory=lambda: [0.01], min_length=1, max_length=3
    )
    pos: Vec3 = (0.0, 0.0, 0.0)
    quat: tuple[Num, Num, Num, Num] | None = None  # w x y z
    fromto: tuple[Len, Len, Len, Len, Len, Len] | None = None  # capsule / cylinder ends
    mass: NonNeg | None = None  # kg; None = from density (or 0 when the body has an inertial)
    density: Pos | None = None  # kg/m³

    @model_validator(mode="after")
    def _shape(self) -> GeomSpec:
        need = {"box": 3, "sphere": 1, "capsule": 1 if self.fromto else 2, "cylinder": 1}
        if self.type == "cylinder" and not self.fromto:
            need["cylinder"] = 2
        if len(self.size) < need[self.type]:
            raise ValueError(f"a {self.type} needs {need[self.type]} size value(s)")
        if self.fromto and self.type not in ("capsule", "cylinder"):
            raise ValueError("fromto is for capsules and cylinders")
        if self.fromto:
            a, b = self.fromto[:3], self.fromto[3:]
            if sum((x - y) ** 2 for x, y in zip(a, b, strict=True)) < 1e-12:
                raise ValueError("fromto needs two different points")
        if self.quat is not None and sum(c * c for c in self.quat) < 1e-12:
            raise ValueError("quat must not be zero")
        return self


class InertialSpec(_M):
    """Explicit mass properties of a body (about its centre of mass, body axes)."""

    mass: Pos
    pos: Vec3 = (0.0, 0.0, 0.0)
    # ixx iyy izz (principal, body axes) or ixx iyy izz ixy ixz iyz (full tensor), kg·m²
    inertia: list[Annotated[float, Field(ge=-1e4, le=1e4, allow_inf_nan=False)]] = Field(
        default_factory=lambda: [1e-9, 1e-9, 1e-9], min_length=3, max_length=6
    )

    @model_validator(mode="after")
    def _tensor(self) -> InertialSpec:
        if len(self.inertia) not in (3, 6):
            raise ValueError("inertia has 3 (diagonal) or 6 (full tensor) values")
        if any(v <= 0 for v in self.inertia[:3]):
            raise ValueError("the diagonal of the inertia tensor must be positive")
        return self


class JointSpec(_M):
    name: Name
    type: Literal["hinge", "slide"] = "hinge"
    axis: Vec3 = (0.0, 1.0, 0.0)
    pos: Vec3 = (0.0, 0.0, 0.0)  # in the body frame
    range: tuple[Num, Num] | None = None  # degrees (hinge) or m (slide); None = unlimited
    damping: NonNeg = 0.0
    armature: NonNeg = 0.0
    frictionloss: NonNeg = 0.0

    @model_validator(mode="after")
    def _ok(self) -> JointSpec:
        if sum(c * c for c in self.axis) < 1e-12:
            raise ValueError(f"joint {self.name}: axis must not be zero")
        if self.range is not None and self.range[0] >= self.range[1]:
            raise ValueError(f"joint {self.name}: range lower must be below upper")
        return self


class BodySpec(_M):
    name: Name
    parent: Name | None = None  # None = the world
    pos: Vec3 = (0.0, 0.0, 0.0)  # in the parent frame at the reference pose (all joints 0)
    quat: tuple[Num, Num, Num, Num] | None = None
    joint: JointSpec | None = None  # None = welded to its parent
    inertial: InertialSpec | None = None
    geoms: list[GeomSpec] = Field(default_factory=list, max_length=MAX_GEOMS)


class ActuatorSpec(_M):
    """``motor``: ctrl is a torque (N·m) or force (N) times ``gear``; ``position``: a servo with
    stiffness ``kp`` and damping ``kv`` towards a target in degrees or m; ``velocity``: a
    velocity servo with gain ``kv`` towards a speed in deg/s or m/s."""

    name: Name
    joint: Name
    kind: Literal["motor", "position", "velocity"] = "position"
    gear: Annotated[float, Field(gt=0, le=1e4)] = 1.0
    kp: NonNeg = 50.0
    kv: NonNeg = 2.0
    ctrlrange: tuple[Num, Num] | None = None  # in the control's unit (see above)
    forcerange: tuple[Num, Num] | None = None  # N·m or N (saturation)

    @model_validator(mode="after")
    def _ok(self) -> ActuatorSpec:
        for r in (self.ctrlrange, self.forcerange):
            if r is not None and r[0] >= r[1]:
                raise ValueError(f"actuator {self.name}: a range needs lower < upper")
        if self.kind == "velocity" and self.kv <= 0:
            raise ValueError(f"actuator {self.name}: a velocity servo needs kv > 0")
        if self.kind == "position" and self.kp <= 0:
            raise ValueError(f"actuator {self.name}: a position servo needs kp > 0")
        return self


class ConnectSpec(_M):
    """Loop closure: the point ``anchor`` (body1 frame) stays on the same point of body2 (the
    point that coincides with it at the reference pose)."""

    body1: Name
    body2: Name
    anchor: Vec3 = (0.0, 0.0, 0.0)
    # constraint softness: time constant (s) and damping ratio (MuJoCo solref)
    timeconst: Annotated[float, Field(ge=1e-4, le=1.0)] = 0.02
    dampratio: Annotated[float, Field(ge=0.1, le=10.0)] = 1.0


class ModelSpec(_M):
    name: Name = "model"
    gravity: Vec3 = (0.0, 0.0, -G)
    timestep: Annotated[float, Field(ge=1e-5, le=0.05)] = 0.001
    integrator: Literal["RK4", "implicitfast", "Euler"] = "RK4"
    contacts: bool = False  # collisions between geoms (off: mechanisms with clearance)
    bodies: list[BodySpec] = Field(min_length=1, max_length=MAX_BODIES)
    actuators: list[ActuatorSpec] = Field(default_factory=list, max_length=MAX_ACTUATORS)
    connects: list[ConnectSpec] = Field(default_factory=list, max_length=MAX_EQUALITIES)
    initial: dict[Name, Num] = Field(default_factory=dict, max_length=MAX_BODIES)  # q
    initial_velocity: dict[Name, Num] = Field(default_factory=dict, max_length=MAX_BODIES)

    @model_validator(mode="after")
    def _tree(self) -> ModelSpec:
        bodies: set[str] = set()
        joints: dict[str, JointSpec] = {}
        for b in self.bodies:  # parents first: a tree without cycles
            if b.name in bodies or b.name == "world":
                raise ValueError(f"body name {b.name!r} is used twice (or is 'world')")
            if b.parent is not None and b.parent not in bodies:
                raise ValueError(f"body {b.name}: parent {b.parent!r} must be listed before it")
            bodies.add(b.name)
            if b.joint is not None:
                if b.joint.name in joints:
                    raise ValueError(f"joint name {b.joint.name!r} is used twice")
                joints[b.joint.name] = b.joint
            if b.joint is not None and b.inertial is None and not b.geoms:
                raise ValueError(f"body {b.name} moves but has no mass (no inertial, no geoms)")
        names = set()
        for a in self.actuators:
            if a.name in names:
                raise ValueError(f"actuator name {a.name!r} is used twice")
            names.add(a.name)
            if a.joint not in joints:
                raise ValueError(f"actuator {a.name}: no joint {a.joint!r}")
        for c in self.connects:
            for n in (c.body1, c.body2):
                if n not in bodies and n != "world":
                    raise ValueError(f"connect: no body {n!r}")
            if c.timeconst < 2 * self.timestep:
                raise ValueError("connect timeconst must be at least twice the timestep")
        for key in (*self.initial, *self.initial_velocity):
            if key not in joints:
                raise ValueError(f"initial value for unknown joint {key!r}")
        return self

    def joints(self) -> list[JointSpec]:
        return [b.joint for b in self.bodies if b.joint is not None]


class Keyframe(_M):
    t: Annotated[float, Field(ge=0, le=600)]
    values: dict[Name, Num] = Field(max_length=MAX_ACTUATORS)  # actuator → control


class SimSpec(_M):
    duration_s: Annotated[float, Field(gt=0, le=60)] = 5.0
    sample_hz: Annotated[float, Field(ge=1, le=500)] = 60.0
    controls: list[Keyframe] = Field(default_factory=list, max_length=MAX_KEYFRAMES)
    interpolation: Literal["linear", "step"] = "linear"

    @model_validator(mode="after")
    def _sorted(self) -> SimSpec:
        ts = [k.t for k in self.controls]
        if ts != sorted(ts):
            raise ValueError("control keyframes must be in time order")
        return self


class BenchmarkSpec(_M):
    name: Literal["pendulum", "double_pendulum", "slider_crank", "arm_statics"]
    # pendulum
    length_m: Annotated[float, Field(ge=0.05, le=10)] = 1.0
    amplitudes_deg: list[Annotated[float, Field(ge=0.1, le=179)]] = Field(
        default_factory=lambda: [2.0, 120.0], min_length=1, max_length=4
    )
    # double pendulum (absolute angles from the downward vertical)
    masses_kg: tuple[Pos, Pos] = (1.0, 1.0)
    lengths_m: tuple[
        Annotated[float, Field(ge=0.05, le=10)], Annotated[float, Field(ge=0.05, le=10)]
    ] = (1.0, 1.0)
    angles_deg: tuple[
        Annotated[float, Field(ge=-180, le=180)], Annotated[float, Field(ge=-180, le=180)]
    ] = (120.0, -10.0)
    duration_s: Annotated[float, Field(gt=0, le=30)] = 20.0
    horizon_s: Annotated[float, Field(gt=0, le=10)] = 5.0
    perturbation_rad: Annotated[float, Field(ge=1e-12, le=1e-3)] = 1e-9
    # slider-crank
    crank_m: Annotated[float, Field(ge=0.005, le=2)] = 0.05
    rod_m: Annotated[float, Field(ge=0.01, le=5)] = 0.2
    rpm: Annotated[float, Field(ge=1, le=1200)] = 120.0
    # arm statics: robot_arm template parameters and poses {joint: degrees}
    params: dict[Name, float] = Field(default_factory=dict, max_length=16)
    poses: list[dict[Name, Annotated[float, Field(ge=-360, le=360)]]] = Field(
        default_factory=list, max_length=6
    )

    @model_validator(mode="after")
    def _ok(self) -> BenchmarkSpec:
        if self.name == "slider_crank" and self.rod_m <= 1.2 * self.crank_m:
            raise ValueError("the connecting rod must be longer than 1.2 × the crank")
        if self.name == "double_pendulum" and self.horizon_s > self.duration_s:
            raise ValueError("the comparison horizon must not exceed the duration")
        return self


class AssemblyRef(_M):
    template: Literal["robot_arm", "two_bar_linkage"] | None = None
    params: dict[Name, float] = Field(default_factory=dict, max_length=24)
    spec: dict[str, Any] | None = None  # an AssemblySpec (validated by the CAD spec model)
    pose: dict[Name, Annotated[float, Field(ge=-360, le=360)]] = Field(
        default_factory=dict, max_length=MAX_BODIES
    )
    kp: Annotated[float, Field(gt=0, le=1e5)] = 200.0  # servo gains for the exported joints
    kv: Annotated[float, Field(ge=0, le=1e4)] = 5.0
    damping: Annotated[float, Field(ge=0, le=1e3)] = 0.05

    @model_validator(mode="after")
    def _one(self) -> AssemblyRef:
        if (self.template is None) == (self.spec is None):
            raise ValueError("give exactly one of 'template' or 'spec'")
        return self


class MultibodySpec(_M):
    kind: Literal["benchmark", "model", "assembly"]
    analysis: Literal["simulate", "statics", "export"] = "simulate"
    benchmark: BenchmarkSpec | None = None
    model: ModelSpec | None = None
    assembly: AssemblyRef | None = None
    simulation: SimSpec = Field(default_factory=SimSpec)

    @model_validator(mode="after")
    def _one(self) -> MultibodySpec:
        given = {"benchmark": self.benchmark, "model": self.model, "assembly": self.assembly}
        if given[self.kind] is None:
            if self.kind == "benchmark":
                self.benchmark = BenchmarkSpec(name="pendulum")
            elif self.kind == "assembly":
                self.assembly = AssemblyRef(template="robot_arm")
            else:
                raise ValueError("kind 'model' needs a model spec")
        others = [k for k, v in given.items() if k != self.kind and v is not None]
        if others:
            raise ValueError(f"'{self.kind}' takes no {others[0]} spec")
        if self.model is not None:
            steps = self.simulation.duration_s / self.model.timestep
            if steps > MAX_STEPS:
                raise ValueError(f"duration / timestep may be at most {MAX_STEPS:,} steps")
            acts = {a.name for a in self.model.actuators}
            for k in self.simulation.controls:
                bad = [n for n in k.values if n not in acts]
                if bad:
                    raise ValueError(f"control keyframe names unknown actuator {bad[0]!r}")
        return self


# ---- MJCF ---------------------------------------------------------------------------------


def _f(*xs: float) -> str:
    return " ".join(f"{float(x):.12g}" for x in xs)


def _unit_scale(joint: JointSpec) -> float:
    """Spec unit → MuJoCo unit for positions of this joint (degrees → radians for hinges)."""
    return math.pi / 180.0 if joint.type == "hinge" else 1.0


def build_mjcf(model: ModelSpec) -> str:
    """The MJCF document of a validated model (never text from a request)."""
    root = ET.Element("mujoco", model=model.name)
    ET.SubElement(root, "compiler", angle="radian", inertiafromgeom="auto", autolimits="true")
    opt = ET.SubElement(
        root,
        "option",
        timestep=_f(model.timestep),
        integrator=model.integrator,
        gravity=_f(*model.gravity),
    )
    ET.SubElement(opt, "flag", energy="enable", contact="enable" if model.contacts else "disable")
    world = ET.SubElement(root, "worldbody")
    nodes: dict[str, ET.Element] = {}
    for b in model.bodies:
        parent = world if b.parent is None else nodes[b.parent]
        attrs = {"name": b.name, "pos": _f(*b.pos)}
        if b.quat is not None:
            attrs["quat"] = _f(*b.quat)
        el = ET.SubElement(parent, "body", attrs)
        nodes[b.name] = el
        if b.inertial is not None:
            i = b.inertial
            key = "diaginertia" if len(i.inertia) == 3 else "fullinertia"
            ET.SubElement(
                el, "inertial", {"mass": _f(i.mass), "pos": _f(*i.pos), key: _f(*i.inertia)}
            )
        if b.joint is not None:
            j = b.joint
            ja = {
                "name": j.name,
                "type": j.type,
                "axis": _f(*j.axis),
                "pos": _f(*j.pos),
                "damping": _f(j.damping),
                "armature": _f(j.armature),
                "frictionloss": _f(j.frictionloss),
            }
            if j.range is not None:
                s = _unit_scale(j)
                ja["range"] = _f(j.range[0] * s, j.range[1] * s)
                ja["limited"] = "true"
            ET.SubElement(el, "joint", ja)
        for k, g in enumerate(b.geoms):
            ga = {"name": f"{b.name}__g{k}", "type": g.type, "size": _f(*g.size)}
            if g.fromto is not None:
                ga["fromto"] = _f(*g.fromto)
            else:
                ga["pos"] = _f(*g.pos)
                if g.quat is not None:
                    ga["quat"] = _f(*g.quat)
            if g.mass is not None:
                ga["mass"] = _f(g.mass)
            elif g.density is not None:
                ga["density"] = _f(g.density)
            elif b.inertial is not None:
                ga["mass"] = "0"
            ET.SubElement(el, "geom", ga)
    joints = {j.name: j for j in model.joints()}
    if model.actuators:
        acts = ET.SubElement(root, "actuator")
        for a in model.actuators:
            j = joints[a.joint]
            s = _unit_scale(j)
            aa = {"name": a.name, "joint": a.joint, "gear": _f(a.gear)}
            if a.kind == "position":
                aa["kp"] = _f(a.kp)
                aa["kv"] = _f(a.kv)
            elif a.kind == "velocity":
                aa["kv"] = _f(a.kv)
            if a.ctrlrange is not None:
                cs = s if a.kind != "motor" else 1.0
                aa["ctrlrange"] = _f(a.ctrlrange[0] * cs, a.ctrlrange[1] * cs)
                aa["ctrllimited"] = "true"
            if a.forcerange is not None:
                aa["forcerange"] = _f(*a.forcerange)
                aa["forcelimited"] = "true"
            ET.SubElement(acts, a.kind, aa)
    if model.connects:
        eq = ET.SubElement(root, "equality")
        for c in model.connects:
            ET.SubElement(
                eq,
                "connect",
                body1=c.body1,
                body2=c.body2,
                anchor=_f(*c.anchor),
                solref=_f(c.timeconst, c.dampratio),
            )
    return ET.tostring(root, encoding="unicode")


def control_scale(model: ModelSpec) -> dict[str, float]:
    """Request control unit → MuJoCo ctrl, per actuator (degrees → radians for servos on
    hinges; motors take N·m or N as given)."""
    joints = {j.name: j for j in model.joints()}
    return {
        a.name: (_unit_scale(joints[a.joint]) if a.kind != "motor" else 1.0)
        for a in model.actuators
    }


def controls_at(sim: SimSpec, t: float) -> dict[str, float]:
    """Keyframed controls at time ``t`` (request units), linear or held between keyframes."""
    out: dict[str, float] = {}
    names = {n for k in sim.controls for n in k.values}
    for n in names:
        pts = [(k.t, k.values[n]) for k in sim.controls if n in k.values]
        if t <= pts[0][0]:
            out[n] = pts[0][1]
            continue
        if t >= pts[-1][0]:
            out[n] = pts[-1][1]
            continue
        for (t0, v0), (t1, v1) in itertools.pairwise(pts):
            if t0 <= t <= t1:
                if sim.interpolation == "step" or t1 <= t0:
                    out[n] = v0
                else:
                    out[n] = v0 + (v1 - v0) * (t - t0) / (t1 - t0)
                break
    return out


# ---- closed-form references (independent of MuJoCo) ----------------------------------------


def agm(a: float, b: float) -> float:
    """Arithmetic-geometric mean (quadratic convergence)."""
    for _ in range(60):
        a, b = (a + b) / 2.0, math.sqrt(a * b)
        if abs(a - b) <= 1e-16 * a:
            break
    return a


def ellipk(k: float) -> float:
    """Complete elliptic integral of the first kind K(k) (modulus k) = π / (2 AGM(1, √(1−k²)))."""
    return math.pi / (2.0 * agm(1.0, math.sqrt(1.0 - k * k)))


def pendulum_period_small(length: float, g: float = G) -> float:
    return 2.0 * math.pi * math.sqrt(length / g)


def pendulum_period_exact(length: float, amplitude_rad: float, g: float = G) -> float:
    """Exact period of a simple pendulum released from rest at ``amplitude_rad``."""
    return 4.0 * math.sqrt(length / g) * ellipk(math.sin(amplitude_rad / 2.0))


def slider_crank_x(crank: float, rod: float, theta: float) -> float:
    """Piston pin distance from the crank axis (in-line slider-crank, crank angle θ)."""
    return crank * math.cos(theta) + math.sqrt(rod * rod - (crank * math.sin(theta)) ** 2)


def slider_crank_v(crank: float, rod: float, theta: float, omega: float) -> float:
    s = math.sin(theta)
    root = math.sqrt(rod * rod - (crank * s) ** 2)
    return -crank * omega * s * (1.0 + crank * math.cos(theta) / root)


def double_pendulum_rhs(m1: float, m2: float, l1: float, l2: float, g: float = G) -> Any:
    """Lagrangian equations of the planar double pendulum (point masses, absolute angles φ1, φ2
    from the downward vertical), state (φ1, φ2, ω1, ω2)."""

    def rhs(_t: float, y: Any) -> list[float]:
        p1, p2, w1, w2 = y
        d = p1 - p2
        den = 2 * m1 + m2 - m2 * math.cos(2 * d)
        a1 = (
            -g * (2 * m1 + m2) * math.sin(p1)
            - m2 * g * math.sin(p1 - 2 * p2)
            - 2 * math.sin(d) * m2 * (w2 * w2 * l2 + w1 * w1 * l1 * math.cos(d))
        ) / (l1 * den)
        a2 = (
            2
            * math.sin(d)
            * (
                w1 * w1 * l1 * (m1 + m2)
                + g * (m1 + m2) * math.cos(p1)
                + w2 * w2 * l2 * m2 * math.cos(d)
            )
        ) / (l2 * den)
        return [w1, w2, a1, a2]

    return rhs


def double_pendulum_energy(
    m1: float,
    m2: float,
    l1: float,
    l2: float,
    p1: float,
    p2: float,
    w1: float,
    w2: float,
    g: float = G,
) -> float:
    kinetic = (
        0.5 * (m1 + m2) * l1 * l1 * w1 * w1
        + 0.5 * m2 * l2 * l2 * w2 * w2
        + m2 * l1 * l2 * w1 * w2 * math.cos(p1 - p2)
    )
    potential = -(m1 + m2) * g * l1 * math.cos(p1) - m2 * g * l2 * math.cos(p2)
    return kinetic + potential


# ---- assembly → model ----------------------------------------------------------------------


def mat_to_quat(r: Any) -> tuple[float, float, float, float]:
    """Unit quaternion (w, x, y, z) of a 3x3 rotation matrix (Shepperd's method)."""
    m = [[float(r[i][j]) for j in range(3)] for i in range(3)]
    tr = m[0][0] + m[1][1] + m[2][2]
    if tr > 0:
        s = math.sqrt(tr + 1.0) * 2
        q = (0.25 * s, (m[2][1] - m[1][2]) / s, (m[0][2] - m[2][0]) / s, (m[1][0] - m[0][1]) / s)
    elif m[0][0] > m[1][1] and m[0][0] > m[2][2]:
        s = math.sqrt(1.0 + m[0][0] - m[1][1] - m[2][2]) * 2
        q = ((m[2][1] - m[1][2]) / s, 0.25 * s, (m[0][1] + m[1][0]) / s, (m[0][2] + m[2][0]) / s)
    elif m[1][1] > m[2][2]:
        s = math.sqrt(1.0 + m[1][1] - m[0][0] - m[2][2]) * 2
        q = ((m[0][2] - m[2][0]) / s, (m[0][1] + m[1][0]) / s, 0.25 * s, (m[1][2] + m[2][1]) / s)
    else:
        s = math.sqrt(1.0 + m[2][2] - m[0][0] - m[1][1]) * 2
        q = ((m[1][0] - m[0][1]) / s, (m[0][2] + m[2][0]) / s, (m[1][2] + m[2][1]) / s, 0.25 * s)
    n = math.sqrt(sum(c * c for c in q))
    w, x, y, z = (c / n for c in q)
    return (w, x, y, z) if w >= 0 else (-w, -x, -y, -z)


def assembly_model(
    instances: list[dict[str, Any]],
    *,
    name: str,
    kp: float,
    kv: float,
    damping: float,
) -> dict[str, Any]:
    """A ``ModelSpec`` dict from CAD instances.

    Each instance dict has ``name``, ``parent``, ``joint`` (type, lower, upper, value,
    ``rel`` = the 4x4 parent→child transform at joint value 0 in mm, ``pos_mm`` = the joint point
    in the child frame, ``axis`` = the joint axis in the child frame) and ``mass`` (``mass_kg``,
    ``com_mm``, ``inertia`` 3x3 about the centre of mass in kg·m², ``bbox`` min/max mm).
    """
    bodies: list[dict[str, Any]] = []
    actuators: list[dict[str, Any]] = []
    initial: dict[str, float] = {}
    for inst in instances:
        mp = inst["mass"]
        i3 = mp["inertia"]
        lo, hi = mp["bbox"]
        half = [max((h - l_) / 2000.0, 1e-4) for l_, h in zip(lo, hi, strict=True)]
        center = [(h + l_) / 2000.0 for l_, h in zip(lo, hi, strict=True)]
        body: dict[str, Any] = {
            "name": inst["name"],
            "parent": inst["parent"],
            "inertial": {
                "mass": mp["mass_kg"],
                "pos": [c / 1000.0 for c in mp["com_mm"]],
                "inertia": [i3[0][0], i3[1][1], i3[2][2], i3[0][1], i3[0][2], i3[1][2]],
            },
            "geoms": [{"type": "box", "size": half, "pos": center}],
        }
        j = inst.get("joint")
        if inst["parent"] is not None and j is not None:
            rel = j["rel"]
            body["pos"] = [rel[k][3] / 1000.0 for k in range(3)]
            body["quat"] = list(mat_to_quat([row[:3] for row in rel[:3]]))
            if j["type"] in ("revolute", "prismatic"):
                jname = f"{inst['name']}"
                hinge = j["type"] == "revolute"
                lower, upper = j["lower"], j["upper"]
                if not hinge:  # spec length unit → m
                    lower, upper = lower * j["m_per_unit"], upper * j["m_per_unit"]
                body["joint"] = {
                    "name": jname,
                    "type": "hinge" if hinge else "slide",
                    "axis": j["axis"],
                    "pos": [c / 1000.0 for c in j["pos_mm"]],
                    "range": [lower, upper] if upper > lower else None,
                    "damping": damping,
                }
                value = j["value"] if hinge else j["value"] * j["m_per_unit"]
                initial[jname] = value
                actuators.append(
                    {
                        "name": f"servo_{inst['name']}"[:48],
                        "joint": jname,
                        "kind": "position",
                        "kp": kp,
                        "kv": kv,
                        "ctrlrange": [lower, upper] if upper > lower else None,
                    }
                )
        bodies.append(body)
    return {
        "name": name,
        "bodies": bodies,
        "actuators": actuators,
        "initial": initial,
        "timestep": 0.001,
        "integrator": "implicitfast",
    }


# ---- textbook models (ModelSpec dicts) -----------------------------------------------------

_D = math.pi / 180.0


def pendulum_model(length: float, amplitude_deg: float, dt: float = 1e-3) -> dict[str, Any]:
    """A point mass on a massless rod (inertia 1e-9 kg·m² about the bob), released from rest."""
    return {
        "name": "simple_pendulum",
        "timestep": dt,
        "integrator": "RK4",
        "bodies": [
            {
                "name": "pendulum",
                "joint": {"name": "swing", "type": "hinge", "axis": [0, 1, 0]},
                "inertial": {"mass": 1.0, "pos": [0, 0, -length], "inertia": [1e-9] * 3},
                "geoms": [
                    {"type": "capsule", "size": [0.01], "fromto": [0, 0, 0, 0, 0, -length]},
                    {"type": "sphere", "size": [0.04], "pos": [0, 0, -length]},
                ],
            }
        ],
        "initial": {"swing": amplitude_deg},
    }


def double_pendulum_model(
    m1: float, m2: float, l1: float, l2: float, p1: float, p2: float, dt: float = 1e-4
) -> dict[str, Any]:
    """Two point masses on massless rods; ``p1``, ``p2`` absolute angles (rad) from the
    downward vertical. MuJoCo's elbow angle is relative: φ2 − φ1."""

    def link(name: str, mass: float, length: float) -> dict[str, Any]:
        return {
            "name": name,
            "inertial": {"mass": mass, "pos": [0, 0, -length], "inertia": [1e-9] * 3},
            "geoms": [
                {"type": "capsule", "size": [0.01], "fromto": [0, 0, 0, 0, 0, -length]},
                {"type": "sphere", "size": [0.04], "pos": [0, 0, -length]},
            ],
        }

    return {
        "name": "double_pendulum",
        "timestep": dt,
        "integrator": "RK4",
        "bodies": [
            {**link("link1", m1, l1), "joint": {"name": "shoulder", "axis": [0, 1, 0]}},
            {
                **link("link2", m2, l2),
                "parent": "link1",
                "pos": [0, 0, -l1],
                "joint": {"name": "elbow", "axis": [0, 1, 0]},
            },
        ],
        "initial": {"shoulder": p1 / _D, "elbow": (p2 - p1) / _D},
    }


def slider_crank_model(crank: float, rod: float, omega: float, dt: float = 1e-4) -> dict[str, Any]:
    """In-line slider-crank in the x-z plane (gravity off: a horizontal mechanism). The crank
    carries a small flywheel and is driven by a velocity servo; the rod-piston pin is a connect
    constraint. It starts at 90° (away from dead centre) with consistent joint velocities: the
    rod end on the axis, the rod not rotating and the piston moving at −r ω."""
    r = crank
    return {
        "name": "slider_crank",
        "timestep": dt,
        "integrator": "RK4",
        "gravity": [0, 0, 0],
        "bodies": [
            {
                "name": "crank",
                "joint": {"name": "crank", "axis": [0, 1, 0]},
                "inertial": {"mass": 0.2, "inertia": [1e-3, 1e-3, 1e-3]},
                "geoms": [{"type": "capsule", "size": [0.006], "fromto": [0, 0, 0, r, 0, 0]}],
            },
            {
                "name": "rod",
                "parent": "crank",
                "pos": [r, 0, 0],
                "joint": {"name": "crank_pin", "axis": [0, 1, 0]},
                "geoms": [
                    {
                        "type": "capsule",
                        "size": [0.005],
                        "fromto": [0, 0, 0, rod, 0, 0],
                        "mass": 0.05,
                    }
                ],
            },
            {
                "name": "piston",
                "pos": [r + rod, 0, 0],
                "joint": {"name": "slide", "type": "slide", "axis": [1, 0, 0]},
                "geoms": [{"type": "box", "size": [0.02, 0.015, 0.015], "mass": 0.1}],
            },
        ],
        "actuators": [{"name": "drive", "joint": "crank", "kind": "velocity", "kv": 0.5}],
        "initial": {
            "crank": 90.0,
            "crank_pin": (-math.asin(r / rod) - math.pi / 2) / _D,
            "slide": math.sqrt(rod * rod - r * r) - r - rod,
        },
        "initial_velocity": {"crank": omega / _D, "crank_pin": -omega / _D, "slide": -r * omega},
        "connects": [
            {"body1": "rod", "body2": "piston", "anchor": [rod, 0, 0], "timeconst": 4 * dt}
        ],
    }
