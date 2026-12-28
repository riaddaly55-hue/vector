"""Library parts the user adds to a detailed design (Directive #5 item C).

An added part is data: a component id, an optional screw length, and a mate that says where it
sits. The mate names a face or a circular edge of another part by its position and direction in
the design's home pose. The forge worker finds that face or edge again in the solids of every
build, so a part follows its face when a dimension changes, and the part is real CAD in the
build: it is in the assembly tree, GLB, STEP, BOM, mass and digital twin, and its overlap with
the other parts is measured.

The specification is importable in the server process; the placement runs in the worker.
"""

from __future__ import annotations

import math
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Vec = tuple[float, float, float]
MAX_ADDED = 40
MIN_OVERLAP_MM3 = 0.5  # below this a common volume is contact, not interference
MAX_BOOLEANS = 80
COS_TOL = math.cos(math.radians(2.0))

# the sign of (frame axis · mate normal): a base-side frame points into the part, so its axis
# goes along the outward normal; an outward frame (a motor's face) meets the normal head-on
_ALONG = {"seat", "bottom", "base", "back", "bore", "tab"}
_STAND_ON = ("seat", "bottom", "base", "back", "rear", "bore", "negative")


class MateSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    host: str = Field(min_length=1, max_length=80)
    kind: Literal["face", "axis"] = "face"
    normal: Vec  # outward direction of the face, or the axis of the circle
    centre: Vec  # the face's centroid, or the circle's centre (mm, home pose)
    offset: Vec = (0.0, 0.0, 0.0)  # from the centroid to the chosen spot on the face
    radius: float | None = Field(default=None, gt=0, le=1e4)
    frame: str | None = Field(default=None, max_length=16, pattern=r"^[a-z]+$")
    flip: bool = False
    spin: float = Field(default=0.0, ge=-360, le=360)
    depth: float = Field(default=0.0, ge=-500, le=500)  # along the normal; negative goes in
    # on a face that looks up: in the middle of the free strip on that side of what stands there,
    # long side along the edge. The build answers with the offset and spin that this gave
    beside: Literal["+x", "-x", "+y", "-y"] | None = None

    @field_validator("normal", "centre", "offset")
    @classmethod
    def _bounded(cls, v: Vec) -> Vec:
        if any(not math.isfinite(x) or abs(x) > 1e4 for x in v):
            raise ValueError("coordinates must be finite and within 10 m")
        return v

    @model_validator(mode="after")
    def _direction(self) -> MateSpec:
        if math.sqrt(sum(x * x for x in self.normal)) < 1e-6:
            raise ValueError("the mate direction must not be zero")
        return self


class AddedSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(min_length=1, max_length=24, pattern=r"^[a-z0-9_]+$")
    component: str = Field(min_length=2, max_length=40, pattern=r"^[a-z0-9_]+$")
    length: float | None = Field(default=None, ge=2, le=200)
    mate: MateSpec | None = None  # None: standing on the ground beside the design

    @model_validator(mode="after")
    def _known(self) -> AddedSpec:
        from vector.forge.library import CATALOGUE

        comp = CATALOGUE.get(self.component)
        if comp is None:
            raise ValueError(f"no library component {self.component!r}")
        if self.length is not None and "length" not in comp.params:
            raise ValueError(f"{self.component} has no adjustable length")
        if self.mate and self.mate.frame and self.mate.frame not in {m.name for m in comp.mates}:
            raise ValueError(f"{self.component} has no mate frame {self.mate.frame!r}")
        return self


def unique_keys(specs: list[AddedSpec]) -> list[AddedSpec]:
    if len({s.key for s in specs}) != len(specs):
        raise ValueError("each added part needs its own key")
    return specs


def node_name(name: str) -> str:
    """The name a glTF viewer gives a node (three.js drops these characters)."""
    return re.sub(r"[\[\]./:\\]", "", re.sub(r"\s", "_", name))


def frame_of(comp: Any, mate: MateSpec) -> tuple[Any, int]:
    """The part's mate frame for this mate and the sign of its axis along the normal."""
    by = {m.name: m for m in comp.mates}
    name = mate.frame
    if name is None and mate.kind == "axis" and comp.family in ("stepper", "bearing"):
        name = "face"  # a motor's face on the plate; a bearing flush in its seat
    if name is None:
        name = next((n for n in _STAND_ON if n in by), comp.mates[0].name)
    along = name in _ALONG or (comp.family == "bearing" and name == "face")
    sign = 1 if along else -1
    return by[name], -sign if mate.flip else sign


def _unit(v: Vec) -> Vec:
    n = math.sqrt(sum(x * x for x in v))
    return (v[0] / n, v[1] / n, v[2] / n)


def _dot(a: Vec, b: Vec) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def placement(
    comp: Any, spec: AddedSpec, mate: MateSpec, target: Vec, normal: Vec
) -> tuple[Vec, Vec]:
    """Where the part's +Z points and where its origin goes, so that the chosen frame's origin
    lands on ``target`` and its axis lies along the normal."""
    from vector.forge.designs.arm6 import _place_matrix

    frame, sign = frame_of(comp, mate)
    s = sign * (1.0 if frame.axis[2] > 0 else -1.0)
    z = (normal[0] * s, normal[1] * s, normal[2] * s)
    o = frame.origin
    if frame.name == "tip" and spec.length is not None:
        o = (0.0, 0.0, -spec.length)
    m = _place_matrix(z, (0.0, 0.0, 0.0), mate.spin)
    r = [sum(m[4 * i + k] * o[k] for k in range(3)) for i in range(3)]
    at = tuple(target[k] + normal[k] * mate.depth - r[k] for k in range(3))
    return z, (at[0], at[1], at[2])


def _in_the_strip(
    design: Any, comp: Any, spec: AddedSpec, mate: MateSpec, host: Any, pieces: Any
) -> MateSpec:
    """The mate with offset and spin set, so that the part stands beside what is already there."""
    import cadquery as cq

    from vector.forge.designs.arm6 import _place

    side = mate.beside or "+x"
    along, sign = (0 if side[1] == "x" else 1), (1.0 if side[0] == "+" else -1.0)
    across = 1 - along
    c = mate.centre
    seen = []
    for spin in (0.0, 90.0):
        turned = mate.model_copy(update={"spin": spin, "offset": (0.0, 0.0, 0.0)})
        z, at = placement(comp, spec, turned, c, (0.0, 0.0, 1.0))
        bs = [_place(cq, s, z, at, spin).BoundingBox() for _, s, _ in pieces]
        lo = [min(getattr(b, k) for b in bs) for k in ("xmin", "ymin", "zmin")]
        hi = [max(getattr(b, k) for b in bs) for k in ("xmax", "ymax", "zmax")]
        seen.append((hi[along] - lo[along], spin, lo, hi))
    deep, spin, lo, hi = min(seen, key=lambda x: (round(x[0], 3), x[1]))
    half = (hi[across] - lo[across]) / 2
    plate = _box(host.shape)
    edge = sign * plate[along + 3 if sign > 0 else along]  # outward positive from here on
    inner = -math.inf
    for p in design.parts:
        if p is host or p.link != host.link:
            continue
        b = _box(p.shape)
        if b[2] >= hi[2] or b[5] <= c[2] + 0.1:  # above the part, or in the plate
            continue
        if b[across] >= c[across] + half or b[across + 3] <= c[across] - half:
            continue
        inner = max(inner, sign * b[along + 3 if sign > 0 else along])
    middle = (inner + edge) / 2 if inner > -math.inf else edge - deep / 2 - 0.5
    middle = min(middle, edge - deep / 2 - 0.2)  # rather too close to the others than over the edge
    offset = [0.0, 0.0, 0.0]
    offset[along] = sign * middle - (lo[along] + hi[along]) / 2
    offset[across] = c[across] - (lo[across] + hi[across]) / 2
    return mate.model_copy(
        update={"offset": (offset[0], offset[1], 0.0), "spin": spin, "beside": None}
    )


def _over_the_edge(host: Any, placed: list[Any]) -> float:
    """How far the part reaches over the edge of the face-up plate it stands on, mm."""
    plate = _box(host.shape)
    out = 0.0
    for s in placed:
        b = _box(s)
        out = max(out, plate[0] - b[0], plate[1] - b[1], b[3] - plate[3], b[4] - plate[4])
    return round(out, 2)


def _find_face(shape: Any, mate: MateSpec) -> tuple[Vec, Vec] | None:
    """The planar face with the same direction whose centroid is nearest: (centroid, normal)."""
    want = _unit(mate.normal)
    best: tuple[float, Vec, Vec] | None = None
    for f in shape.Faces():
        if f.geomType() != "PLANE":
            continue
        n = f.normalAt().toTuple()
        if _dot(n, want) < COS_TOL:
            continue
        c = f.Center().toTuple()
        d = math.dist(c, mate.centre)
        if best is None or d < best[0]:
            best = (d, c, n)
    return None if best is None else (best[1], best[2])


def _find_circle(shape: Any, mate: MateSpec) -> tuple[Vec, float] | None:
    """The full circular edge with the same axis that is nearest in place and radius."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve

    want = _unit(mate.normal)
    best: tuple[float, Vec, float] | None = None
    for e in shape.Edges():
        if e.geomType() != "CIRCLE" or (e.startPoint() - e.endPoint()).Length > 1e-6:
            continue
        circle = BRepAdaptor_Curve(e.wrapped).Circle()
        a, p = circle.Axis().Direction(), circle.Location()
        if abs(_dot((a.X(), a.Y(), a.Z()), want)) < COS_TOL:
            continue
        c, r = (p.X(), p.Y(), p.Z()), circle.Radius()
        d = math.dist(c, mate.centre) + (10 * abs(r - mate.radius) if mate.radius else 0.0)
        if best is None or d < best[0]:
            best = (d, c, r)
    return None if best is None else (best[1], best[2])


def _box(shape: Any) -> tuple[float, ...]:
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    b = Bnd_Box()
    BRepBndLib.Add_s(shape.wrapped, b)
    out: tuple[float, ...] = b.Get()
    return out


def _apart(a: tuple[float, ...], b: tuple[float, ...]) -> bool:
    return any(a[k] >= b[k + 3] or b[k] >= a[k + 3] for k in range(3))


def _overlaps(design: Any, instance: str, boxes: dict[str, Any], budget: list[int]) -> list[Any]:
    """Common volume of one added part with every other part of the build (home pose)."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    mine = [p for p in design.parts if p.name.split("/")[0] == instance]
    found: dict[str, float] = {}
    for p in design.parts:
        other = p.name.split("/")[0]
        if other == instance:
            continue
        for q in mine:
            if _apart(boxes[p.name], boxes[q.name]):
                continue
            if budget[0] <= 0:
                return [{"with": "(check stopped: too many close parts)", "volume_mm3": None}]
            budget[0] -= 1
            gp = GProp_GProps()
            BRepGProp.VolumeProperties_s(
                BRepAlgoAPI_Common(q.shape.wrapped, p.shape.wrapped).Shape(), gp
            )
            if gp.Mass() > MIN_OVERLAP_MM3:
                found[other] = found.get(other, 0.0) + gp.Mass()
    return [
        {"with": k, "volume_mm3": round(v, 1)}
        for k, v in sorted(found.items(), key=lambda x: -x[1])
    ]


def add_parts(design: Any, specs: list[AddedSpec]) -> list[dict[str, Any]]:
    """Place the added parts in a built design (in the worker) and report each one: the mate
    found, a lost face, and the overlap with the other parts."""
    import cadquery as cq

    from vector.forge.designs import DesignPart
    from vector.forge.designs.arm6 import _place, _place_matrix
    from vector.forge.library import CATALOGUE
    from vector.forge.library.build import build_shared

    if not specs:
        return []
    base = design.links[0]
    beside: float | None = None  # where the next free part goes, measured when one needs it
    floor = 0.0
    out: list[dict[str, Any]] = []
    for spec in specs:
        comp = CATALOGUE[spec.component]
        over = {"length": spec.length} if spec.length is not None else {}
        pieces = build_shared(spec.component, **over)
        resolved: MateSpec | None = None
        status, link = "ground", base
        host: Any = None
        if spec.mate is not None:
            host = next(
                (p for p in design.parts if node_name(p.name) == node_name(spec.mate.host)), None
            )
            status = "lost"
            if host is not None and spec.mate.kind == "face":
                face = _find_face(host.shape, spec.mate)
                if face is not None:
                    resolved = spec.mate.model_copy(update={"centre": face[0], "normal": face[1]})
            elif host is not None:
                ring = _find_circle(host.shape, spec.mate)
                if ring is not None:
                    resolved = spec.mate.model_copy(update={"centre": ring[0], "radius": ring[1]})
            if resolved is not None and host is not None:
                status, link = "mated", host.link
                if resolved.beside and _unit(resolved.normal)[2] > COS_TOL:
                    resolved = _in_the_strip(design, comp, spec, resolved, host, pieces)
        if resolved is not None:
            n = _unit(resolved.normal)
            c, o = resolved.centre, resolved.offset
            target = (c[0] + o[0], c[1] + o[1], c[2] + o[2])
            z, at = placement(comp, spec, resolved, target, n)
            spin = resolved.spin
        else:
            # the exact box: the quick one is loose around splines
            exact = [s.BoundingBox() for _, s, _ in pieces]
            boxes = [(b.xmin, b.ymin, b.zmin, b.xmax, b.ymax, b.zmax) for b in exact]
            lo = [min(b[k] for b in boxes) for k in range(3)]
            hi = [max(b[k + 3] for b in boxes) for k in range(3)]
            z, spin = (0.0, 0.0, 1.0), 0.0
            if beside is None:
                around = [p.shape.BoundingBox() for p in design.parts if p.link == base]
                beside = max(b.xmax for b in around) + 30.0
                # mounting screws reach into the table, so the plate sets the floor
                floor = min(
                    b.zmin
                    for p, b in zip(
                        [p for p in design.parts if p.link == base], around, strict=True
                    )
                    if not p.name.startswith("screw")
                )
            at = (beside - lo[0], -(lo[1] + hi[1]) / 2, floor - lo[2])
            beside += hi[0] - lo[0] + 10.0
        instance = f"added_{spec.key}"
        first = len(design.parts)
        key = spec.component + "".join(f";{a}={v:g}" for a, v in over.items())
        for sub, shape, mat in pieces:
            design.parts.append(
                DesignPart(
                    f"{instance}/{sub}",
                    link,
                    _place(cq, shape, z, at, spin),
                    mat,
                    spec.component,
                    None,
                    comp.mass_g,
                    spec.component,
                    local=shape,
                    placement=_place_matrix(z, at, spin),
                    mesh_key=f"{key}/{sub}",
                )
            )
        out.append(
            {
                **spec.model_dump(),
                "mate": (resolved or spec.mate).model_dump() if spec.mate else None,
                "name": comp.name,
                "status": status,
                "link": link,
                "instance": instance,
                "over_edge_mm": _over_the_edge(host, [p.shape for p in design.parts[first:]])
                if status == "mated" and spec.mate and spec.mate.beside and host is not None
                else None,
            }
        )
    boxes_of = {p.name: _box(p.shape) for p in design.parts}
    budget = [MAX_BOOLEANS]
    for row in out:
        row["overlaps"] = _overlaps(design, row["instance"], boxes_of, budget)
    return out
