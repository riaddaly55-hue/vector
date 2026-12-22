"""Declarative parametric CAD: part and assembly specifications (validated, no heavy imports).

A **part** is a feature list applied in order to an empty or starting solid, the way a CAD
feature tree works:

* primitives: ``box``, ``cylinder``, ``sphere``;
* sketch features: ``extrude`` (a 2D profile on a work plane, added or cut), ``revolve``,
  ``loft`` (through profiles at several offsets), ``sweep`` (a profile along a 3D polyline or
  helix);
* dress-up: ``fillet``, ``chamfer`` (edges chosen by a CadQuery selector), ``shell``;
* ``hole`` (through or blind, at points on a face), ``pattern`` (linear or polar copies of a
  tool body, added or cut), ``boolean`` with another part, ``transform``.

Profiles are rectangles, circles, slots, regular polygons or closed polylines (with optional
inner circular holes). All lengths are in the part's ``unit`` (mm by default); angles in degrees.

An **assembly** is a tree of named part instances. Each child is attached to its parent by a
joint: ``fixed`` or ``revolute`` (an axis through a point, with a range) or ``prismatic``.
The joint frame is given in the parent's coordinates and, for the child, the point of the child
that sits on the joint (mate: child point coincides with the parent point, child axis aligned
with the parent axis). Joint values place the child (rotation about / travel along the axis).

Selectors (for edges and faces) use CadQuery's selector language and are restricted to its
characters; they are parsed by CadQuery, never evaluated as code.
"""

from __future__ import annotations

import re
from itertools import pairwise
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Length = Annotated[float, Field(gt=0, le=10_000, allow_inf_nan=False)]
Coord = Annotated[float, Field(ge=-10_000, le=10_000, allow_inf_nan=False)]
Angle = Annotated[float, Field(ge=-3600, le=3600, allow_inf_nan=False)]
Vec2 = tuple[Coord, Coord]
Vec3 = tuple[Coord, Coord, Coord]
Name = Annotated[str, Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9_\-]+$")]

_SELECTOR = re.compile(r"^[A-Za-z0-9<>|#+\-%\[\]\(\)., ]{1,64}$")
# faces whose centre lies in an axis-aligned box (FEA supports and loads): six numbers, mm
_NUM = r"-?\d{1,6}(?:\.\d{1,6})?"
_BOX = re.compile(rf"^box:{_NUM}(?:,{_NUM}){{5}}$")
MAX_FEATURES = 60
MAX_POLY_POINTS = 400
MAX_PARTS = 40
UNITS = {"mm": 1e-3, "cm": 1e-2, "m": 1.0, "in": 0.0254}

Plane = Literal["XY", "YZ", "XZ", "YX", "ZY", "ZX"]


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


def selector(v: str | None) -> str | None:
    if v is not None and not (_SELECTOR.match(v) or _BOX.match(v)):
        raise ValueError(f"invalid selector {v!r}")
    return v


class Rect(_M):
    kind: Literal["rect"] = "rect"
    width: Length
    height: Length
    center: Vec2 = (0.0, 0.0)


class Circle(_M):
    kind: Literal["circle"] = "circle"
    radius: Length
    center: Vec2 = (0.0, 0.0)


class Slot(_M):
    kind: Literal["slot"] = "slot"
    length: Length  # centre-to-centre
    width: Length
    center: Vec2 = (0.0, 0.0)
    angle: Angle = 0.0


class Polygon(_M):
    kind: Literal["polygon"] = "polygon"
    sides: int = Field(ge=3, le=64)
    diameter: Length  # circumscribed
    center: Vec2 = (0.0, 0.0)


class Polyline(_M):
    kind: Literal["polyline"] = "polyline"
    points: list[Vec2] = Field(min_length=3, max_length=MAX_POLY_POINTS)
    holes: list[Circle] = Field(default_factory=list, max_length=50)


Profile = Annotated[Rect | Circle | Slot | Polygon | Polyline, Field(discriminator="kind")]


class Box(_M):
    op: Literal["box"] = "box"
    x: Length
    y: Length
    z: Length
    centered: bool = True


class Cylinder(_M):
    op: Literal["cylinder"] = "cylinder"
    radius: Length
    height: Length
    axis: Literal["X", "Y", "Z"] = "Z"
    centered: bool = True


class Sphere(_M):
    op: Literal["sphere"] = "sphere"
    radius: Length


class Extrude(_M):
    op: Literal["extrude"] = "extrude"
    profile: Profile
    distance: Annotated[float, Field(ge=-10_000, le=10_000, allow_inf_nan=False)]
    plane: Plane = "XY"
    offset: Coord = 0.0  # plane offset along its normal
    both: bool = False  # symmetric about the plane
    taper: Annotated[float, Field(ge=-45, le=45)] = 0.0
    mode: Literal["add", "cut"] = "add"

    @field_validator("distance")
    @classmethod
    def _nonzero(cls, v: float) -> float:
        if abs(v) < 1e-9:
            raise ValueError("distance must not be zero")
        return v


class Revolve(_M):
    """A closed polyline profile in the plane's local (x, y), revolved about the local y axis
    (through the origin) by ``angle`` degrees."""

    op: Literal["revolve"] = "revolve"
    profile: Polyline
    angle: Annotated[float, Field(gt=0, le=360)] = 360.0
    plane: Plane = "XZ"
    mode: Literal["add", "cut"] = "add"


class LoftSection(_M):
    profile: Rect | Circle | Polygon | Polyline = Field(discriminator="kind")
    offset: Coord


class Loft(_M):
    op: Literal["loft"] = "loft"
    sections: list[LoftSection] = Field(min_length=2, max_length=12)
    plane: Plane = "XY"
    ruled: bool = False
    mode: Literal["add", "cut"] = "add"

    @model_validator(mode="after")
    def _increasing(self) -> Loft:
        offs = [s.offset for s in self.sections]
        if any(b <= a for a, b in pairwise(offs)):
            raise ValueError("loft section offsets must increase")
        return self


class PolylinePath(_M):
    kind: Literal["polyline"] = "polyline"
    points: list[Vec3] = Field(min_length=2, max_length=200)


class HelixPath(_M):
    kind: Literal["helix"] = "helix"
    pitch: Length
    height: Length
    radius: Length


class Sweep(_M):
    """A profile (on the plane normal to the path's start) swept along a path."""

    op: Literal["sweep"] = "sweep"
    profile: Rect | Circle = Field(discriminator="kind")
    path: PolylinePath | HelixPath = Field(discriminator="kind")
    mode: Literal["add", "cut"] = "add"


class Fillet(_M):
    op: Literal["fillet"] = "fillet"
    radius: Length
    edges: str | None = None  # CadQuery selector, e.g. "|Z"; None = all edges

    _sel = field_validator("edges")(selector)


class Chamfer(_M):
    op: Literal["chamfer"] = "chamfer"
    length: Length
    edges: str | None = None

    _sel = field_validator("edges")(selector)


class Shell(_M):
    op: Literal["shell"] = "shell"
    thickness: Annotated[float, Field(ge=-1000, le=1000, allow_inf_nan=False)]
    faces: str | None = ">Z"  # faces removed (open); None = closed hollow

    _sel = field_validator("faces")(selector)


class Hole(_M):
    op: Literal["hole"] = "hole"
    diameter: Length
    points: list[Vec2] = Field(default_factory=lambda: [(0.0, 0.0)], min_length=1, max_length=200)
    face: str = ">Z"
    depth: Length | None = None  # None = through all
    counterbore_diameter: Length | None = None
    counterbore_depth: Length | None = None

    _sel = field_validator("face")(selector)


class Pattern(_M):
    """Copies of a tool body (``tool``: primitives / extrude features applied to an empty
    part) placed linearly or around an axis, then added to or cut from the part."""

    op: Literal["pattern"] = "pattern"
    tool: list[Box | Cylinder | Sphere | Extrude] = Field(min_length=1, max_length=8)
    kind: Literal["linear", "polar"] = "linear"
    count: int = Field(ge=1, le=200)
    step: Vec3 = (10.0, 0.0, 0.0)  # linear: offset between copies
    axis: Vec3 = (0.0, 0.0, 1.0)  # polar: about this axis through the origin
    total_angle: Annotated[float, Field(gt=0, le=360)] = 360.0
    mode: Literal["add", "cut"] = "cut"


class Transform(_M):
    op: Literal["transform"] = "transform"
    rotate: Vec3 = (0.0, 0.0, 0.0)  # degrees about X, then Y, then Z
    translate: Vec3 = (0.0, 0.0, 0.0)


class BooleanOp(_M):
    op: Literal["boolean"] = "boolean"
    kind: Literal["union", "cut", "intersect"]
    other: PartSpec


Feature = Annotated[
    Box
    | Cylinder
    | Sphere
    | Extrude
    | Revolve
    | Loft
    | Sweep
    | Fillet
    | Chamfer
    | Shell
    | Hole
    | Pattern
    | Transform
    | BooleanOp,
    Field(discriminator="op"),
]


class PartSpec(_M):
    name: Name = "part"
    unit: Literal["mm", "cm", "m", "in"] = "mm"
    material: str | None = Field(default=None, max_length=48)  # id in the materials database
    density_kg_m3: Annotated[float, Field(gt=0, le=30_000)] | None = None
    color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    features: list[Feature] = Field(min_length=1, max_length=MAX_FEATURES)


BooleanOp.model_rebuild()


class Joint(_M):
    type: Literal["fixed", "revolute", "prismatic"] = "fixed"
    origin: Vec3 = (0.0, 0.0, 0.0)  # on the parent, parent coordinates
    axis: Vec3 = (0.0, 0.0, 1.0)  # parent coordinates
    child_origin: Vec3 = (0.0, 0.0, 0.0)  # the child's point that sits on the joint
    child_axis: Vec3 = (0.0, 0.0, 1.0)  # the child's axis aligned with ``axis``
    lower: Angle = -180.0  # degrees (revolute) or length (prismatic)
    upper: Angle = 180.0
    value: Angle = 0.0

    @model_validator(mode="after")
    def _range(self) -> Joint:
        if self.lower > self.upper:
            raise ValueError("joint lower limit above upper limit")
        if not self.lower <= self.value <= self.upper:
            raise ValueError("joint value outside its limits")
        for v in (self.axis, self.child_axis):
            if sum(c * c for c in v) < 1e-12:
                raise ValueError("joint axis must not be zero")
        return self


class Instance(_M):
    name: Name
    part: PartSpec
    parent: Name | None = None  # None = the root (fixed in the world)
    joint: Joint = Field(default_factory=Joint)


class AssemblySpec(_M):
    name: Name = "assembly"
    unit: Literal["mm", "cm", "m", "in"] = "mm"
    instances: list[Instance] = Field(min_length=1, max_length=MAX_PARTS)
    # joint values at which to check interference (each a {joint name: value} map)
    check_poses: list[dict[Name, float]] = Field(default_factory=list, max_length=12)

    @model_validator(mode="after")
    def _tree(self) -> AssemblySpec:
        names = [i.name for i in self.instances]
        if len(set(names)) != len(names):
            raise ValueError("instance names must be unique")
        roots = [i for i in self.instances if i.parent is None]
        if len(roots) != 1:
            raise ValueError("an assembly has exactly one root instance (parent: null)")
        known: set[str] = set()
        for inst in self.instances:  # parents must be listed before their children
            if inst.parent is not None and inst.parent not in known:
                raise ValueError(f"{inst.name}: parent {inst.parent!r} must be listed before it")
            known.add(inst.name)
        by_name = {i.name: i for i in self.instances}
        for pose in self.check_poses:
            for key, value in pose.items():
                if key not in known:
                    raise ValueError(f"check pose names unknown instance {key!r}")
                j = by_name[key].joint
                if not j.lower <= value <= j.upper:
                    raise ValueError(
                        f"check pose {key}={value:g} is outside the joint limits "
                        f"[{j.lower:g}, {j.upper:g}]"
                    )
        return self
