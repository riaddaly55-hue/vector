"""The structural simulation specification (``simulation.structural.v0``).

A plane (2D) linear-elastic frame or truss: nodes, materials, cross-sections, bar elements
(axial only, pin-ended) and Euler-Bernoulli beam elements (axial and bending), supports, nodal
point loads and uniform distributed loads on beam elements.

Units are SI and fixed: metres (m), newtons (N), pascals (Pa = N/m^2), newton-metres (N m),
newtons per metre (N/m) and radians. Angles and rotations are counter-clockwise positive; a
force is positive along the global axis it names. The specification is data only: every field
is typed and bounded, unknown fields are rejected and every reference is resolved here,
before any worker starts.
"""

from __future__ import annotations

import math
from typing import Annotated, Literal

from pydantic import Field, model_validator

from vector.scientific.specs import Real, Spec

SCHEMA = "simulation.structural.v0"
UNITS = {
    "length": "m",
    "force": "N",
    "moment": "N*m",
    "stress": "Pa",
    "modulus": "Pa",
    "area": "m^2",
    "second_moment": "m^4",
    "distributed_load": "N/m",
    "rotation": "rad",
}
# hard schema limits (the worker applies smaller ones per resource profile)
MAX_NODES = 300
MAX_ELEMENTS = 600
MAX_LOADS = 600

Id = Annotated[str, Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9_.:-]+$")]
Label = Annotated[str, Field(min_length=1, max_length=80)]
Positive = Annotated[float, Field(gt=0, allow_inf_nan=False)]
NonNegative = Annotated[float, Field(ge=0, allow_inf_nan=False)]
Coordinate = Annotated[float, Field(ge=-1e6, le=1e6, allow_inf_nan=False)]


class Node(Spec):
    id: Id
    x: Coordinate  # m
    y: Coordinate  # m


class Material(Spec):
    id: Id
    elastic_modulus: Annotated[float, Field(gt=0, le=1e15, allow_inf_nan=False)]  # E, Pa
    yield_strength: Annotated[float, Field(gt=0, le=1e13, allow_inf_nan=False)] | None = None
    description: Annotated[str, Field(max_length=200)] = ""


class Section(Spec):
    id: Id
    area: Annotated[float, Field(gt=0, le=1e4, allow_inf_nan=False)]  # A, m^2
    second_moment: Annotated[float, Field(ge=0, le=1e4, allow_inf_nan=False)] = 0.0  # I, m^4
    extreme_fibre: Annotated[float, Field(gt=0, le=1e3, allow_inf_nan=False)] | None = None  # c
    description: Annotated[str, Field(max_length=200)] = ""


class Element(Spec):
    """``bar``: axial force only, pin-ended (truss member). ``beam``: Euler-Bernoulli frame
    element with axial and bending stiffness, rigidly connected at both nodes."""

    id: Id
    type: Literal["bar", "beam"]
    start: Id
    end: Id
    material: Id
    section: Id


class Support(Spec):
    """Restrained degrees of freedom of a node: ``ux``/``uy`` translations, ``rz`` rotation.
    A pin is ``ux, uy``; a roller one translation; a fixed support all three."""

    node: Id
    ux: bool = False
    uy: bool = False
    rz: bool = False


class PointLoad(Spec):
    node: Id
    fx: Real = 0.0  # N
    fy: Real = 0.0  # N
    mz: Real = 0.0  # N m, counter-clockwise positive


class DistributedLoad(Spec):
    """A uniform load of intensity ``w`` (N per metre of member length) on a beam element.
    ``global_x``/``global_y`` act along the global axes; ``local_x`` along the member (from
    start to end), ``local_y`` perpendicular to it (90 degrees counter-clockwise)."""

    element: Id
    w: Real  # N/m
    direction: Literal["global_x", "global_y", "local_x", "local_y"] = "global_y"


class StructuralSpec(Spec):
    """A linear-elastic plane frame/truss analysed by the direct stiffness method."""

    schema_version: Literal["simulation.structural.v0"] = "simulation.structural.v0"
    name: Label
    units: Literal["SI"] = "SI"
    nodes: list[Node] = Field(min_length=2, max_length=MAX_NODES)
    materials: list[Material] = Field(min_length=1, max_length=50)
    sections: list[Section] = Field(min_length=1, max_length=50)
    elements: list[Element] = Field(min_length=1, max_length=MAX_ELEMENTS)
    supports: list[Support] = Field(min_length=1, max_length=MAX_NODES)
    point_loads: list[PointLoad] = Field(default_factory=list, max_length=MAX_LOADS)
    distributed_loads: list[DistributedLoad] = Field(default_factory=list, max_length=MAX_LOADS)
    analytic_tolerance: float = Field(default=1e-6, gt=0, le=0.1)
    metadata: dict[Annotated[str, Field(max_length=40)], Annotated[str, Field(max_length=200)]] = (
        Field(default_factory=dict, max_length=20)
    )

    @model_validator(mode="after")
    def _consistent(self) -> StructuralSpec:
        def unique(kind: str, ids: list[str]) -> set[str]:
            seen: set[str] = set()
            for i in ids:
                if i in seen:
                    raise ValueError(f"duplicate {kind} id {i!r}")
                seen.add(i)
            return seen

        nodes = unique("node", [n.id for n in self.nodes])
        mats = {m.id: m for m in self.materials}
        unique("material", [m.id for m in self.materials])
        secs = {s.id: s for s in self.sections}
        unique("section", [s.id for s in self.sections])
        elems = {e.id: e for e in self.elements}
        unique("element", [e.id for e in self.elements])
        where = {n.id: (n.x, n.y) for n in self.nodes}
        coords: dict[tuple[float, float], str] = {}
        for n in self.nodes:
            if (n.x, n.y) in coords:
                raise ValueError(f"nodes {coords[(n.x, n.y)]!r} and {n.id!r} coincide")
            coords[(n.x, n.y)] = n.id
        pairs: set[frozenset[str]] = set()
        for e in self.elements:
            for ref, kind, table in (
                (e.start, "node", nodes),
                (e.end, "node", nodes),
                (e.material, "material", mats),
                (e.section, "section", secs),
            ):
                if ref not in table:
                    raise ValueError(f"element {e.id!r} refers to unknown {kind} {ref!r}")
            if e.start == e.end:
                raise ValueError(f"element {e.id!r} starts and ends at the same node")
            (x1, y1), (x2, y2) = where[e.start], where[e.end]
            if math.hypot(x2 - x1, y2 - y1) <= 0:
                raise ValueError(f"element {e.id!r} has zero length")
            if e.type == "beam" and secs[e.section].second_moment <= 0:
                raise ValueError(
                    f"beam element {e.id!r} needs a section with second_moment (I) > 0"
                )
            pair = frozenset((e.start, e.end))
            if pair in pairs:
                raise ValueError(
                    f"element {e.id!r} duplicates another element between the same two nodes"
                )
            pairs.add(pair)
        connected = {e.start for e in self.elements} | {e.end for e in self.elements}
        orphans = [n for n in nodes if n not in connected]
        if orphans:
            raise ValueError(f"node(s) not connected to any element: {', '.join(orphans[:10])}")
        unique("support node", [s.node for s in self.supports])
        for s in self.supports:
            if s.node not in nodes:
                raise ValueError(f"support at unknown node {s.node!r}")
            if not (s.ux or s.uy or s.rz):
                raise ValueError(f"support at {s.node!r} restrains nothing")
        for p in self.point_loads:
            if p.node not in nodes:
                raise ValueError(f"point load at unknown node {p.node!r}")
        for d in self.distributed_loads:
            if d.element not in elems:
                raise ValueError(f"distributed load on unknown element {d.element!r}")
            if elems[d.element].type != "beam":
                raise ValueError(
                    f"distributed load on bar element {d.element!r}: a bar carries axial force "
                    "only; model the member as a beam or apply nodal loads"
                )
        if not self.point_loads and not self.distributed_loads:
            raise ValueError("the model has no loads")
        return self
