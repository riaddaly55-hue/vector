"""Detailed parametric designs (Directive #5 item B): generic machines built from features and
library components. Each design module exposes ``PARAMS`` (name -> (default, min, max, unit,
label)) and ``build(params) -> Design``; builders run only inside the forge worker."""

from __future__ import annotations

import importlib
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

# of a turntable film
TURNTABLE_MAX_PIXELS = 1920 * 1080
TURNTABLE_PIXEL_BUDGET = 1920 * 1080 * 240  # all frames together (~0.5-1 GB of PNG at most)

PARAM = tuple[float, float, float, str, str]


@dataclass
class DesignPart:
    name: str
    link: str
    shape: Any
    material: str
    kind: str  # custom part name or library component id, used to group the BOM
    density: float | None = None  # g/cm3 for custom parts; None for library parts
    mass_g: float | None = None  # datasheet mass for library parts
    library: str | None = None
    # library instances: the shape before placement and the placement (row-major 3x4), so a
    # mesher can tessellate each distinct component once and transform the copies
    local: Any = None
    placement: tuple[float, ...] | None = None
    mesh_key: str | None = None
    props: Any = None  # volume, centre and inertia, filled once by ``part_props``


@dataclass
class Joint:
    name: str
    parent: str
    child: str
    origin: tuple[float, float, float]
    axis: tuple[float, float, float]
    lower: float
    upper: float
    kind: str = "revolute"
    driver: str | None = None  # library id of the actuator
    # a linkage: this joint turns by ``ratio`` times another one and has no setting of its own
    follows: tuple[str, float] | None = None


@dataclass
class Pin:
    """The joint that closes a linkage: a pin of one link in a hole of another. The tree of joints
    leaves it out, so every motion has to show that both stay together."""

    name: str
    link_a: str
    link_b: str
    at: tuple[float, float, float]  # world, zero pose
    axis: tuple[float, float, float]
    play: float  # mm, radius of the hole less that of the pin


@dataclass
class Strut:
    """A telescope between two links: the barrel turns on a pin of one link, the rod on a pin of
    the other, and each points at the other pin. A coil spring between their seats keeps its ends
    on them. The three are links without a joint of their own: their place follows from the pins."""

    name: str
    link_a: str  # carries the pin of the barrel
    link_b: str  # carries the pin of the rod
    a: tuple[float, float, float]  # the two pins, world, zero pose
    b: tuple[float, float, float]
    barrel: str  # the links of the three parts
    rod: str
    spring: str
    seat_a: float  # distance of the spring seats from their pins, mm
    seat_b: float
    coil: tuple[float, float]  # inner and outer radius of the spring, mm
    shortest: float  # pin to pin, where the rod or the coils would strike
    longest: float  # where the rod would lose its guide


@dataclass
class Design:
    name: str
    parts: list[DesignPart]
    joints: list[Joint]
    links: list[str]
    features: list[dict[str, Any]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    # how the mass total should be read (e.g. an upper bound when housings are solid)
    mass_basis: str = "solid bodies at their material density; library parts at datasheet mass"
    # (joint names, minimum of the sum of their angles in degrees, reason): limits that depend on
    # two joints together, e.g. a folded shoulder plus elbow that would hit the base
    coupled: list[tuple[tuple[str, str], float, str]] = field(default_factory=list)
    # driving dimensions a viewer can draw and edit: parameter, link, two points (mm, home pose),
    # the direction the dimension line is pulled out, and "linear", "diameter" or "radius"
    dimensions: list[dict[str, Any]] = field(default_factory=list)

    # ready-made motions: name, label and keys of time (s) and joint angles (degrees)
    motions: list[dict[str, Any]] = field(default_factory=list)
    pins: list[Pin] = field(default_factory=list)
    struts: list[Strut] = field(default_factory=list)
    # what it stands on: link, middle of the ball (world, zero pose) and radius. A viewer lowers or
    # lifts the whole machine so that the lowest foot stays on the ground
    feet: list[tuple[str, tuple[float, float, float], float]] = field(default_factory=list)

    def pose(self, angles: dict[str, float]) -> dict[str, float]:
        """The angles with those of the joints that follow others."""
        out = {j.name: angles.get(j.name, 0.0) for j in self.joints if j.follows is None}
        for j in self.joints:
            if j.follows:
                out[j.name] = out[j.follows[0]] * j.follows[1]
        return out

    def allowed(self, angles: dict[str, float]) -> bool:
        angles = self.pose(angles)
        for j in self.joints:
            a = angles.get(j.name, 0.0)
            if not j.lower <= a <= j.upper:
                return False
        return all(sum(angles.get(n, 0.0) for n in names) >= lo for names, lo, _ in self.coupled)


def bounded(params: dict[str, Any], spec: dict[str, PARAM]) -> dict[str, float]:
    """Defaults plus overrides, each checked against its range; unknown names are refused."""
    out = {k: v[0] for k, v in spec.items()}
    for k, v in (params or {}).items():
        if k not in spec:
            raise ValueError(f"unknown parameter {k[:40]!r}")
        lo, hi = spec[k][1], spec[k][2]
        x = float(v)
        if not lo <= x <= hi:
            raise ValueError(f"{k} must be within {lo:g}-{hi:g} {spec[k][3]}")
        out[k] = x
    return out


WARM = ("arm6", "enclosure", "walker")  # the designs a spare worker can prepare


def warm(name: str, wanted: Callable[[], bool] = lambda: False) -> None:
    """Build one design with its defaults and tessellate it (draft tolerance), so the next job of
    a warm worker reuses its library parts, their meshes and every kept shape. Stops between two
    steps as soon as a request is ``wanted``."""
    from vector.forge.ops.design import _TOL, _mesh, part_props

    if name not in WARM or wanted():
        return
    design = importlib.import_module(f"vector.forge.designs.{name}").build({})
    for p in design.parts:
        if wanted():
            return
        if p.mesh_key:
            _mesh(p.mesh_key, p.shape if p.local is None else p.local, *_TOL["draft"])
            if p.local is not None:
                part_props(p)
