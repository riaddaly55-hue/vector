"""The geometry specification (``geometry.spec.v0``).

A geometry model gives the components of a parametric design (``vector.design``) a spatial
representation: bounded, mathematically defined primitives placed in a hierarchy of coordinate
frames, with mates (relative placement), clearance and containment rules.

**Conventions** (see ``docs/geometry-engine.md``):

* right-handed coordinates, **Z up**; lengths are computed in metres; every dimension and
  placement carries its own length unit (mm, cm, m, in, ...);
* a primitive is defined in its part's local frame, centred on the origin: a box spans
  ``±x/2, ±y/2, ±z/2``; a cylinder, cone or extrusion has its axis along local Z from
  ``-height/2`` to ``+height/2``; a cone's ``radius`` is at ``z = -height/2``;
* a placement is a rigid transform relative to the parent frame: rotate (Euler angles in
  degrees, applied about the parent's fixed X, then Y, then Z axes: ``R = Rz·Ry·Rx``), then
  translate.

**Provenance is mandatory.** Every dimension has an origin (the design engine's origins) and a
source, or is bound to a design parameter whose provenance it carries. A dimension without a
value is ``unknown``: it is never filled to make an assembly look complete.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator

from vector.concepts.dimensions import dims_of_unit
from vector.design.spec import NEEDS_REFERENCE, Note, Origin, Real, Source, Spec, Text

SCHEMA = "geometry.spec.v0"
LENGTH = dims_of_unit("m")

MAX_PARTS = 120
MAX_ASSEMBLIES = 40
MAX_MATES = 120
MAX_RULES = 120
MAX_DEPTH = 8
MAX_POLYGON = 64
MAX_EXTENT_M = 1000.0  # no part larger than a kilometre
MIN_EXTENT_M = 1e-6  # nor smaller than a micrometre

Id = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_.-]{0,31}$")]
Kind = Literal["box", "hollow_box", "cylinder", "sphere", "cone", "extrusion"]
Anchor = Literal[
    "center",
    "+x",
    "-x",
    "+y",
    "-y",
    "+z",
    "-z",
    "inner+x",
    "inner-x",
    "inner+y",
    "inner-y",
    "inner+z",
    "inner-z",
]

REQUIRED: dict[str, tuple[str, ...]] = {
    "box": ("x", "y", "z"),
    "hollow_box": ("x", "y", "z", "wall"),
    "cylinder": ("radius", "height"),
    "sphere": ("radius",),
    "cone": ("radius", "height"),  # optional "top_radius" makes a frustum (default 0)
    "extrusion": ("height",),  # plus a profile: "radius" (circle), "x"+"y" or a polygon
}
OPTIONAL: dict[str, tuple[str, ...]] = {
    "cone": ("top_radius",),
    "extrusion": ("radius", "x", "y", "profile_scale"),
}


def _length_unit(u: str) -> str:
    if dims_of_unit(u) != LENGTH:
        raise ValueError(f"{u!r} is not a length unit")
    return u


LengthUnit = Annotated[str, Field(min_length=1, max_length=12)]


class Dim(Spec):
    """One dimension. ``parameter`` binds it to a design parameter (its value, unit, origin
    and source are then copied from the design and refreshed only by an explicit sync)."""

    value: Real | None = None
    unit: LengthUnit = "mm"
    origin: Origin = "unknown"
    source: Source = Field(default_factory=Source)
    parameter: Annotated[str, Field(max_length=24)] | None = None
    required_source: Note = ""
    note: Note = ""

    @field_validator("unit")
    @classmethod
    def _u(cls, v: str) -> str:
        return _length_unit(v)

    @model_validator(mode="after")
    def _rules(self) -> Dim:
        if self.value is None:
            self.origin = "unknown"
        elif self.origin == "unknown":
            raise ValueError("an unknown dimension cannot carry a value")
        elif self.value <= 0:
            raise ValueError("a dimension must be positive")
        if (
            self.value is not None
            and self.origin in NEEDS_REFERENCE
            and not self.source.ref
            and not self.parameter
        ):
            raise ValueError(f"a {self.origin} dimension needs a source reference")
        if self.origin == "estimated" and not (self.source.note or self.note):
            raise ValueError("an estimated dimension needs a note saying how it was estimated")
        return self


class Placement(Spec):
    """Rigid placement relative to the parent frame. ``translation`` None means the part has
    no position yet (unplaced), unless a mate places it."""

    translation: tuple[Real, Real, Real] | None = None
    unit: LengthUnit = "mm"
    rotation_deg: tuple[Real, Real, Real] = (0.0, 0.0, 0.0)
    origin: Origin = "assumed"
    source: Source = Field(default_factory=lambda: Source(kind="user"))

    @field_validator("unit")
    @classmethod
    def _u(cls, v: str) -> str:
        return _length_unit(v)

    @field_validator("rotation_deg")
    @classmethod
    def _rot(cls, v: tuple[float, float, float]) -> tuple[float, float, float]:
        if any(abs(a) > 360 for a in v):
            raise ValueError("rotation angles are limited to ±360 degrees")
        return v


class Part(Spec):
    id: Id
    name: Text
    component_id: Annotated[str, Field(max_length=32)] | None = None
    assembly: Id = "root"
    kind: Kind = "box"
    dims: dict[Annotated[str, Field(max_length=16)], Dim] = Field(
        default_factory=dict, max_length=8
    )
    polygon: list[tuple[Real, Real]] | None = Field(default=None, max_length=MAX_POLYGON)
    polygon_unit: LengthUnit = "mm"
    placement: Placement = Field(default_factory=Placement)
    role: Literal["component", "envelope", "external"] = "component"
    color: Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")] | None = None
    note: Note = ""

    @field_validator("polygon_unit")
    @classmethod
    def _pu(cls, v: str) -> str:
        return _length_unit(v)

    @model_validator(mode="after")
    def _shape(self) -> Part:
        allowed = set(REQUIRED[self.kind]) | set(OPTIONAL.get(self.kind, ()))
        extra = sorted(set(self.dims) - allowed)
        if extra:
            raise ValueError(f"part {self.id}: a {self.kind} has no dimension {', '.join(extra)}")
        for name in REQUIRED[self.kind]:  # a missing dimension is recorded as unknown
            self.dims.setdefault(name, Dim())
        if self.kind == "extrusion":
            profiles = sum(
                [
                    self.polygon is not None,
                    "radius" in self.dims,
                    "x" in self.dims or "y" in self.dims,
                ]
            )
            if profiles != 1:
                raise ValueError(
                    f"part {self.id}: an extrusion needs exactly one profile "
                    "(polygon, radius, or x and y)"
                )
            if "x" in self.dims or "y" in self.dims:
                self.dims.setdefault("x", Dim())
                self.dims.setdefault("y", Dim())
            if self.polygon is not None and len(self.polygon) < 3:
                raise ValueError(f"part {self.id}: a polygon needs at least 3 points")
        elif self.polygon is not None:
            raise ValueError(f"part {self.id}: only an extrusion has a polygon")
        return self


class AssemblyNode(Spec):
    """A sub-assembly: a coordinate frame placed in its parent. ``envelope`` names a part
    (box or hollow box) every other part of this sub-assembly must lie inside."""

    id: Id
    name: Text
    parent: Id | None = None
    placement: Placement = Field(default_factory=lambda: Placement(translation=(0.0, 0.0, 0.0)))
    envelope: Id | None = None
    subsystem: Annotated[str, Field(max_length=32)] | None = None


class Gap(Spec):
    value: Annotated[float, Field(ge=0, allow_inf_nan=False)] = 0.0
    unit: LengthUnit = "mm"
    origin: Origin = "assumed"

    @field_validator("unit")
    @classmethod
    def _u(cls, v: str) -> str:
        return _length_unit(v)


class Mate(Spec):
    """Relative placement: ``contact`` moves ``part`` so that its ``anchor`` sits on
    ``target``'s ``target_anchor``, ``gap`` away along that anchor's outward normal (the part's
    orientation is kept, and the normals must be opposite). ``coincident`` puts the two
    anchor points together without the normal check (e.g. centres). ``offset`` shifts the
    target point along the target's own axes. A hollow box also has ``inner±x/y/z`` anchors:
    the centres of its cavity faces, with normals pointing into the cavity."""

    id: Id
    kind: Literal["contact", "coincident"] = "contact"
    part: Id
    anchor: Anchor = "-z"
    target: Id
    target_anchor: Anchor = "+z"
    gap: Gap = Field(default_factory=Gap)
    offset: tuple[float, float, float] = (0.0, 0.0, 0.0)  # target axes, in the gap's unit
    interface: Annotated[str, Field(max_length=32)] | None = None  # design interface id


class Rule(Spec):
    """``clearance``: the parts ``a`` and ``b`` keep at least ``min`` apart. ``contained``:
    ``a`` lies inside ``b`` (a box, or a hollow box's cavity) with at least ``min`` to its
    boundary."""

    id: Id
    kind: Literal["clearance", "contained"] = "clearance"
    a: Id
    b: Id
    min: Annotated[float, Field(ge=0, allow_inf_nan=False)] = 0.0
    unit: LengthUnit = "mm"
    hard: bool = True
    requirement: Annotated[str, Field(max_length=32)] = ""
    text: Note = ""

    @field_validator("unit")
    @classmethod
    def _u(cls, v: str) -> str:
        return _length_unit(v)


class InterfaceRef(Spec):
    """A design interface between two components (copied from the design for traceability;
    a mate naming it realises it geometrically)."""

    id: Annotated[str, Field(max_length=32)]
    source: Annotated[str, Field(max_length=32)]
    target: Annotated[str, Field(max_length=32)]
    kind: Annotated[str, Field(max_length=40)] = ""


class GeometrySpec(Spec):
    schema_: Literal["geometry.spec.v0"] = Field(default="geometry.spec.v0", alias="schema")
    title: Annotated[str, Field(min_length=1, max_length=200)]
    design_id: Annotated[str, Field(max_length=64)] | None = None
    design_version: int | None = None
    concept_id: Annotated[str, Field(max_length=64)] | None = None
    configuration: Annotated[str, Field(max_length=16)] | None = None
    parts: list[Part] = Field(default_factory=list, max_length=MAX_PARTS)
    assemblies: list[AssemblyNode] = Field(default_factory=list, max_length=MAX_ASSEMBLIES)
    mates: list[Mate] = Field(default_factory=list, max_length=MAX_MATES)
    rules: list[Rule] = Field(default_factory=list, max_length=MAX_RULES)
    design_interfaces: list[InterfaceRef] = Field(default_factory=list, max_length=80)
    segments: Annotated[int, Field(ge=8, le=64)] = 24  # tessellation of curved surfaces
    notes: list[Note] = Field(default_factory=list, max_length=20)

    model_config = Spec.model_config | {"populate_by_name": True}

    @model_validator(mode="after")
    def _refs(self) -> GeometrySpec:
        ids = [p.id for p in self.parts] + [a.id for a in self.assemblies]
        dup = sorted({i for i in ids if ids.count(i) > 1} | ({"root"} & {p.id for p in self.parts}))
        if dup:
            raise ValueError(f"ids used more than once (or 'root' as a part): {', '.join(dup)}")
        for group in (self.mates, self.rules):
            gid = [x.id for x in group]
            again = sorted({i for i in gid if gid.count(i) > 1})
            if again:
                raise ValueError(f"ids used more than once: {', '.join(again)}")
        return self
