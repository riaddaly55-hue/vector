"""CAD layer: solid expressions (primitives, sketch extrusions and revolutions, imported meshes,
booleans), their evaluation into validated triangle solids, and the parametric plate workflow.

A solid expression is a small tree (``SolidIn``): leaves are a box, cylinder, sphere, an
extruded sketch region, a revolved profile or an inline mesh; inner nodes are booleans. Every
node may carry a rigid placement (rotate about X, then Y, then Z in degrees, then translate, as
in ``geometry.spec``). All lengths are in one declared unit (``mm`` by default) and are
converted to metres for computation; results are reported in SI and in the declared unit.

Boolean inputs must be closed, consistently oriented solids: each operand is validated before
the operation and the operation's result after it. Nothing here touches files: writing exports
is the tool service's job, through the Guardian-checked workspace path.

The **plate workflow** turns requirements (length × width × thickness, N holes of diameter d at
pitch p in one or more rows, optional corner fillets) into a sketch profile, an extruded plate,
hole tools, a boolean difference, mass properties and a validation report with independent
cross-checks: (1) the same plate built by extruding the profile *with* the holes (no booleans)
must have the same volume to 1e-9; (2) the mesh volume must equal thickness × tessellated
profile area, and its deviation from the exact (circular) volume is reported as the
tessellation error; (3) one shell whose genus equals the number of holes; (4) for a plate
without fillets, the polar moment of inertia against the closed-form value within the
tessellation bound.
"""

from __future__ import annotations

import math
import time
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from vector.geometry import csg, meshio, sketch
from vector.geometry import solid as so
from vector.geometry import transform as tf
from vector.geometry.solid import Solid

MAX_NODES = 40
MAX_DEPTH = 10
MAX_INLINE_VERTICES = 20_000
MAX_INLINE_TRIANGLES = 40_000
CAD_TOOL_IDS = (
    "geometry.boolean",
    "geometry.extrude",
    "geometry.revolve",
    "geometry.mass_properties",
    "geometry.export_mesh",
    "geometry.import_stl",
    "geometry.cad_plate",
)
NOT_MANUFACTURING = (
    "A tessellated mesh model (flat triangles approximating curved surfaces), not a B-rep CAD "
    "model, drawing or manufacturing release; tolerances, fits and material behaviour are not "
    "modelled."
)


class CADError(ValueError):
    pass


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


Pos = Annotated[float, Field(gt=0, le=1e6, allow_inf_nan=False)]
Coord = Annotated[float, Field(ge=-1e6, le=1e6, allow_inf_nan=False)]
Unit = Annotated[str, Field(min_length=1, max_length=12)]


def _unit(v: str) -> str:
    try:
        meshio.unit_factor(v)
    except meshio.MeshFormatError as exc:
        raise ValueError(f"{v!r} is not a length unit") from exc
    return v


class SegmentIn(_M):
    type: Literal["line", "arc"] = "line"
    to: tuple[Coord, Coord]
    center: tuple[Coord, Coord] | None = None
    ccw: bool = True

    @model_validator(mode="after")
    def _arc(self) -> SegmentIn:
        if (self.type == "arc") != (self.center is not None):
            raise ValueError("an arc needs a center; a line has none")
        return self


class ProfileIn(_M):
    """A closed sketch loop: a rectangle (optional corner ``fillet``), circle, slot, polygon or
    a general loop of line and arc segments."""

    kind: Literal["rectangle", "circle", "slot", "polygon", "loop"]
    width: Pos | None = None
    height: Pos | None = None
    fillet: Annotated[float, Field(ge=0, le=1e6, allow_inf_nan=False)] = 0.0
    radius: Pos | None = None
    length: Pos | None = None
    center: tuple[Coord, Coord] = (0.0, 0.0)
    angle_deg: Annotated[float, Field(ge=-360, le=360, allow_inf_nan=False)] = 0.0
    points: list[tuple[Coord, Coord]] | None = Field(default=None, max_length=2048)
    start: tuple[Coord, Coord] | None = None
    segments: list[SegmentIn] | None = Field(default=None, max_length=1024)

    @model_validator(mode="after")
    def _need(self) -> ProfileIn:
        need = {
            "rectangle": ("width", "height"),
            "circle": ("radius",),
            "slot": ("length", "width"),
            "polygon": ("points",),
            "loop": ("start", "segments"),
        }[self.kind]
        missing = [n for n in need if getattr(self, n) is None]
        if missing:
            raise ValueError(f"a {self.kind} needs {', '.join(missing)}")
        return self

    def loop(self, k: float) -> sketch.Loop:
        """The loop in metres (``k`` metres per unit)."""
        c = (self.center[0] * k, self.center[1] * k)
        if self.kind == "rectangle":
            assert self.width is not None and self.height is not None
            lp = sketch.rectangle(self.width * k, self.height * k, self.fillet * k)
            return lp.transformed(c[0], c[1], math.radians(self.angle_deg))
        if self.kind == "circle":
            assert self.radius is not None
            return sketch.circle(self.radius * k, c)
        if self.kind == "slot":
            assert self.length is not None and self.width is not None
            return sketch.slot(self.length * k, self.width * k, c, math.radians(self.angle_deg))
        if self.kind == "polygon":
            assert self.points is not None
            return sketch.polygon([(x * k, y * k) for x, y in self.points])
        assert self.start is not None and self.segments is not None
        segs: list[sketch.Segment] = []
        for s in self.segments:
            to = (s.to[0] * k, s.to[1] * k)
            if s.type == "arc":
                assert s.center is not None
                segs.append(sketch.Arc(to, (s.center[0] * k, s.center[1] * k), s.ccw))
            else:
                segs.append(sketch.Line(to))
        return sketch.Loop((self.start[0] * k, self.start[1] * k), segs)


class RegionIn(_M):
    outer: ProfileIn
    holes: list[ProfileIn] = Field(default_factory=list, max_length=sketch.MAX_HOLES)

    def region(self, k: float) -> sketch.Region:
        return sketch.Region(self.outer.loop(k), [h.loop(k) for h in self.holes])


class SolidIn(_M):
    """One node of a solid expression (see the module docstring)."""

    kind: Literal["box", "cylinder", "sphere", "extrude", "revolve", "mesh", "boolean"]
    size: tuple[Pos, Pos, Pos] | None = None  # box x, y, z (centred)
    radius: Pos | None = None  # cylinder, sphere
    height: Pos | None = None  # cylinder (centred), extrude (from z=0)
    region: RegionIn | None = None  # extrude
    profile: list[tuple[Coord, Coord]] | None = Field(default=None, max_length=2048)  # (r, z)
    angle_deg: Annotated[float, Field(gt=0, le=360, allow_inf_nan=False)] = 360.0
    positions: list[tuple[Coord, Coord, Coord]] | None = Field(
        default=None, max_length=MAX_INLINE_VERTICES
    )
    triangles: list[tuple[int, int, int]] | None = Field(
        default=None, max_length=MAX_INLINE_TRIANGLES
    )
    op: csg.Op | None = None
    a: SolidIn | None = None
    b: SolidIn | None = None
    translate: tuple[Coord, Coord, Coord] = (0.0, 0.0, 0.0)
    rotate_deg: tuple[
        Annotated[float, Field(ge=-360, le=360)],
        Annotated[float, Field(ge=-360, le=360)],
        Annotated[float, Field(ge=-360, le=360)],
    ] = (0.0, 0.0, 0.0)

    @model_validator(mode="after")
    def _need(self) -> SolidIn:
        need = {
            "box": ("size",),
            "cylinder": ("radius", "height"),
            "sphere": ("radius",),
            "extrude": ("region", "height"),
            "revolve": ("profile",),
            "mesh": ("positions", "triangles"),
            "boolean": ("op", "a", "b"),
        }[self.kind]
        missing = [n for n in need if getattr(self, n) is None]
        if missing:
            raise ValueError(f"a {self.kind} needs {', '.join(missing)}")
        return self


def count(node: SolidIn, depth: int = 1) -> tuple[int, int]:
    """(nodes, depth) of an expression."""
    if node.kind != "boolean":
        return 1, depth
    assert node.a is not None and node.b is not None
    na, da = count(node.a, depth + 1)
    nb, db = count(node.b, depth + 1)
    return 1 + na + nb, max(da, db)


def evaluate(node: SolidIn, *, unit: str = "mm", segments: int = 32) -> Solid:
    """The solid (metres) of an expression; raises CADError with the failing node's path."""
    nodes, depth = count(node)
    if nodes > MAX_NODES or depth > MAX_DEPTH:
        raise CADError(f"the expression is too large ({nodes} nodes, depth {depth}; "
                       f"limits {MAX_NODES}, {MAX_DEPTH})")  # fmt: skip
    return _eval(node, meshio.unit_factor(unit), segments, "solid")


def _eval(node: SolidIn, k: float, segments: int, path: str) -> Solid:
    try:
        s = _leaf_or_op(node, k, segments, path)
    except (sketch.SketchError, csg.CSGError) as exc:
        raise CADError(f"{path}: {exc}") from exc
    if node.translate != (0.0, 0.0, 0.0) or node.rotate_deg != (0.0, 0.0, 0.0):
        t = tf.make([x * k for x in node.translate], node.rotate_deg)
        s = s.transformed(t)
    return s


def _leaf_or_op(node: SolidIn, k: float, segments: int, path: str) -> Solid:
    if node.kind == "box":
        assert node.size is not None
        x, y, z = node.size
        return so.box(x * k, y * k, z * k)
    if node.kind == "cylinder":
        assert node.radius is not None and node.height is not None
        return so.cylinder(node.radius * k, node.height * k, segments)
    if node.kind == "sphere":
        assert node.radius is not None
        return so.sphere(node.radius * k, segments)
    if node.kind == "extrude":
        assert node.region is not None and node.height is not None
        return sketch.extrude(node.region.region(k), node.height * k, segments=segments)
    if node.kind == "revolve":
        assert node.profile is not None
        return sketch.revolve(
            [(r * k, z * k) for r, z in node.profile], angle_deg=node.angle_deg, segments=segments
        )
    if node.kind == "mesh":
        assert node.positions is not None and node.triangles is not None
        n = len(node.positions)
        if any(not 0 <= i < n for t in node.triangles for i in t):
            raise CADError(f"{path}: triangle index out of range")
        return so.weld(
            so.from_arrays([(x * k, y * k, z * k) for x, y, z in node.positions], node.triangles)
        )
    assert node.a is not None and node.b is not None and node.op is not None
    a = _eval(node.a, k, segments, path + ".a")
    b = _eval(node.b, k, segments, path + ".b")
    for name, s in (("a", a), ("b", b)):
        v = so.validate(s)
        if not (v["watertight"] and v["consistently_oriented"] and v["outward"]):
            raise CADError(
                f"{path}.{name} is not a closed, outward-oriented solid: "
                + "; ".join(v["problems"][:4])
            )
    return csg.boolean(a, b, node.op)


# ---- reporting ---------------------------------------------------------------------------------


def _round(x: Any, n: int = 12) -> Any:
    if isinstance(x, float):
        return float(f"{x:.{n}g}")
    if isinstance(x, list):
        return [_round(v, n) for v in x]
    return x


def properties(s: Solid, *, unit: str = "mm", density: float | None = None) -> dict[str, Any]:
    """Mass properties in SI and in the display unit, plus the validation report."""
    k = meshio.unit_factor(unit)
    mp = so.mass_properties(s, density if density is not None else 1.0)
    lo, hi = s.bbox()
    si: dict[str, Any] = {
        "volume_m3": mp["volume"],
        "surface_area_m2": mp["surface_area"],
        "centroid_m": mp["centroid"],
        "bbox_m": [list(lo), list(hi)],
    }
    if density is not None:
        si |= {
            "density_kg_m3": density,
            "mass_kg": mp["mass"],
            "inertia_centroid_kg_m2": mp["inertia_centroid"],
            "principal_moments_kg_m2": mp["principal_moments"],
        }
    else:
        si |= {
            "inertia_centroid_m5": mp["inertia_centroid"],  # per unit density
            "principal_moments_m5": mp["principal_moments"],
        }
    disp = {
        "unit": unit,
        "volume": mp["volume"] / k**3,
        "surface_area": mp["surface_area"] / k**2,
        "centroid": [c / k for c in mp["centroid"]],
        "bbox": [[c / k for c in lo], [c / k for c in hi]],
        "size": [(hi[i] - lo[i]) / k for i in range(3)],
    }
    return {
        "si": {key: _round(v) for key, v in si.items()},
        "display": {key: _round(v) for key, v in disp.items()},
        "validation": so.validate(s),
        "triangles": len(s.triangles),
        "vertices": len(s.positions),
    }


def mesh_payload(s: Solid, unit: str = "mm") -> dict[str, Any]:
    k = 1.0 / meshio.unit_factor(unit)
    return {
        "unit": unit,
        "positions": [[_round(c * k, 10) for c in p] for p in s.positions],
        "triangles": [list(t) for t in s.triangles],
    }


def buffers(s: Solid) -> dict[str, Any]:
    """Flat-shaded render buffers (metres, Z up) in the Reality viewer's base64-le layout."""
    import base64
    import struct

    pos, nor, idx = so.flat_buffers(s)
    return {
        "encoding": "base64-le",
        "vertex_count": len(pos),
        "index_count": len(idx),
        "positions": base64.b64encode(
            struct.pack(f"<{3 * len(pos)}f", *(c for p in pos for c in p))
        ).decode("ascii"),
        "normals": base64.b64encode(
            struct.pack(f"<{3 * len(nor)}f", *(c for p in nor for c in p))
        ).decode("ascii"),
        "indices": base64.b64encode(struct.pack(f"<{len(idx)}I", *idx)).decode("ascii"),
    }


# ---- parametric plate workflow -------------------------------------------------------------------


class PlateRequirements(_M):
    """A rectangular plate with a pattern of through holes (``hole_count`` per row, ``rows``
    rows, centred). All lengths in ``unit``."""

    name: Annotated[str, Field(min_length=1, max_length=60, pattern=r"^[A-Za-z0-9_.-]+$")] = "plate"
    length: Pos
    width: Pos
    thickness: Pos
    hole_count: Annotated[int, Field(ge=0, le=100)] = 0
    hole_diameter: Pos | None = None
    pitch: Pos | None = None
    rows: Annotated[int, Field(ge=1, le=20)] = 1
    row_pitch: Pos | None = None
    corner_fillet: Annotated[float, Field(ge=0, le=1e6, allow_inf_nan=False)] = 0.0
    unit: Unit = "mm"
    segments: Annotated[int, Field(ge=8, le=128)] = 32
    density_kg_m3: Annotated[float, Field(gt=0, le=1e5, allow_inf_nan=False)] | None = None

    @field_validator("unit")
    @classmethod
    def _u(cls, v: str) -> str:
        return _unit(v)

    @field_validator("segments")
    @classmethod
    def _even(cls, v: int) -> int:
        if v % 4:
            raise ValueError("segments must be a multiple of 4 (circles and fillets share it)")
        return v

    @model_validator(mode="after")
    def _holes(self) -> PlateRequirements:
        if self.hole_count and self.hole_diameter is None:
            raise ValueError("holes need a hole_diameter")
        if self.hole_count > 1 and self.pitch is None:
            raise ValueError("more than one hole per row needs a pitch")
        if self.rows > 1 and (self.row_pitch is None or not self.hole_count):
            raise ValueError("more than one row needs holes and a row_pitch")
        return self


def requirement_checks(r: PlateRequirements) -> list[dict[str, Any]]:
    """Geometric feasibility of the requirements, each with its value, limit and verdict."""
    out: list[dict[str, Any]] = []

    def chk(name: str, value: float, limit: float, ok: bool, text: str) -> None:
        out.append({"check": name, "value": value, "limit": limit, "passed": ok, "text": text})

    half = min(r.length, r.width) / 2
    chk(
        "corner_fillet",
        r.corner_fillet,
        half,
        r.corner_fillet <= half,
        "fillet ≤ half the short side",
    )
    if r.hole_count:
        d = r.hole_diameter or 0.0
        n, p = r.hole_count, r.pitch or 0.0
        span_x = (n - 1) * p + d
        chk("edge_margin_x", (r.length - span_x) / 2, 0.0, span_x < r.length,
            "material between the outer holes and the plate ends")  # fmt: skip
        if n > 1:
            chk("ligament_x", p - d, 0.0, p > d, "material between neighbouring holes (pitch − d)")
        span_y = (r.rows - 1) * (r.row_pitch or 0.0) + d
        chk("edge_margin_y", (r.width - span_y) / 2, 0.0, span_y < r.width,
            "material between the outer rows and the plate sides")  # fmt: skip
        if r.rows > 1:
            rp = r.row_pitch or 0.0
            chk("ligament_y", rp - d, 0.0, rp > d, "material between rows (row pitch − d)")
    return out


def hole_centres(r: PlateRequirements) -> list[tuple[float, float]]:
    p, rp = r.pitch or 0.0, r.row_pitch or 0.0
    return [
        ((i - (r.hole_count - 1) / 2) * p, (j - (r.rows - 1) / 2) * rp)
        for j in range(r.rows)
        for i in range(r.hole_count)
    ]


def _polar_moment_exact(r: PlateRequirements, k: float) -> float:
    """Izz per unit density about the centroid axis of a plate without fillets, exact circles."""
    L, W, T = r.length * k, r.width * k, r.thickness * k
    i = L * W * T * (L * L + W * W) / 12
    rad = (r.hole_diameter or 0.0) * k / 2
    for x, y in hole_centres(r):
        m = math.pi * rad * rad * T
        i -= m * rad * rad / 2 + m * ((x * k) ** 2 + (y * k) ** 2)
    return i


def plate(
    r: PlateRequirements, formats: tuple[str, ...] = ()
) -> tuple[Solid, dict[str, Any], dict[str, bytes]]:
    """Run the workflow. Returns the solid (metres), the report and the export payloads."""
    t_all = time.perf_counter()
    steps: list[dict[str, Any]] = []

    def step(name: str, t0: float, **info: Any) -> None:
        steps.append({"step": name, "ms": round((time.perf_counter() - t0) * 1000, 2), **info})

    checks = requirement_checks(r)
    if not all(c["passed"] for c in checks):
        failed = [c["check"] for c in checks if not c["passed"]]
        raise CADError("requirements are not geometrically feasible: " + ", ".join(failed))
    k = meshio.unit_factor(r.unit)
    n = r.segments
    t0 = time.perf_counter()
    outer = sketch.rectangle(r.length * k, r.width * k, r.corner_fillet * k)
    prof = sketch.Region(outer)
    problems = prof.check(n)
    if problems:
        raise CADError("profile: " + "; ".join(problems))
    step("profile", t0, exact_area_m2=prof.exact_area())
    t0 = time.perf_counter()
    body = sketch.extrude(prof, r.thickness * k, segments=n)
    step("extrude", t0, triangles=len(body.triangles))
    centres = hole_centres(r)
    t0 = time.perf_counter()
    rad = (r.hole_diameter or 0.0) * k / 2
    T = r.thickness * k
    tools = [so.cylinder(rad, 1.2 * T, n, (x * k, y * k, T / 2)) for x, y in centres]
    tool = csg.union_all(tools) if tools else Solid()
    step("hole_tools", t0, holes=len(tools), triangles=len(tool.triangles))
    t0 = time.perf_counter()
    result = csg.boolean(body, tool, "difference") if tools else body
    step("boolean_difference", t0, triangles=len(result.triangles))
    t0 = time.perf_counter()
    props = properties(result, unit=r.unit, density=r.density_kg_m3)
    val = props["validation"]
    step("mass_properties_and_validation", t0)
    # ---- independent cross-checks
    t0 = time.perf_counter()
    holes = [sketch.circle(rad, (x * k, y * k)) for x, y in centres]
    direct_region = sketch.Region(outer, holes)
    direct = sketch.extrude(direct_region, T, segments=n)
    v_mesh = props["si"]["volume_m3"]
    v_direct = so.mass_properties(direct)["volume"]
    rings = direct_region.rings(n)
    a_tess = sketch.signed_area(rings[0]) + sum(sketch.signed_area(h) for h in rings[1:])
    v_tess = T * a_tess
    v_exact = T * direct_region.exact_area()
    cross: list[dict[str, Any]] = []

    def rel(a: float, b: float) -> float:
        return abs(a - b) / max(abs(b), 1e-300)

    cross.append({"check": "boolean_vs_direct_extrusion", "boolean_m3": v_mesh,
                  "direct_m3": v_direct, "relative_difference": rel(v_mesh, v_direct),
                  "tolerance": 1e-9, "passed": rel(v_mesh, v_direct) <= 1e-9})  # fmt: skip
    cross.append({"check": "volume_equals_thickness_times_tessellated_area", "mesh_m3": v_mesh,
                  "expected_m3": v_tess, "relative_difference": rel(v_mesh, v_tess),
                  "tolerance": 1e-9, "passed": rel(v_mesh, v_tess) <= 1e-9})  # fmt: skip
    tess_bound = abs(v_tess - v_exact) * 1.000001 + 1e-12 * v_exact
    cross.append({"check": "volume_vs_exact_geometry", "mesh_m3": v_mesh, "exact_m3": v_exact,
                  "relative_difference": rel(v_mesh, v_exact),
                  "tessellation_bound_m3": tess_bound,
                  "passed": abs(v_mesh - v_exact) <= tess_bound,
                  "note": f"curves are {n}-gon chords: the deviation is tessellation"})  # fmt: skip
    cross.append({"check": "topology", "shells": val["shells"], "genus": val["genus"],
                  "expected_genus": len(centres),
                  "passed": val["shells"] == 1 and val["genus"] == len(centres)})  # fmt: skip
    c = props["si"]["centroid_m"]
    off = math.dist(c, (0.0, 0.0, T / 2))
    cross.append({"check": "centroid_on_symmetry_axes", "centroid_m": c,
                  "expected_m": [0.0, 0.0, T / 2],
                  "passed": off <= 1e-9 * r.length * k})  # fmt: skip
    if r.corner_fillet == 0:
        mp = so.mass_properties(result)
        izz = mp["inertia_centroid"][2][2]
        exact = _polar_moment_exact(r, k)
        hole_share = sum(
            math.pi * rad**2 * T * (rad**2 / 2 + (x * k) ** 2 + (y * k) ** 2) for x, y in centres
        )
        bound = 2 * (1 - so.polygon_area_factor(n)) * hole_share + 1e-9 * exact
        cross.append({"check": "polar_moment_vs_closed_form", "mesh_m5": izz,
                      "closed_form_m5": exact, "relative_difference": rel(izz, exact),
                      "bound_m5": bound, "passed": abs(izz - exact) <= bound,
                      "note": "per unit density; closed form uses exact circles"})  # fmt: skip
    step("cross_checks", t0)
    files: dict[str, bytes] = {}
    exports: list[dict[str, Any]] = []
    for fmt in formats:
        t0 = time.perf_counter()
        data = meshio.write(fmt, result, unit=r.unit, name=r.name,
                            extras={"requirements": r.model_dump(mode="json")})  # fmt: skip
        files[fmt] = data
        info: dict[str, Any] = {"format": fmt, "bytes": len(data), "sha256": meshio.sha256(data)}
        if fmt.startswith("stl"):
            back, _rep = meshio.read_stl(data, unit=r.unit)
            vb = so.mass_properties(back)["volume"]
            info["reread"] = {"volume_m3": vb, "relative_difference": rel(vb, v_mesh),
                              "watertight": so.validate(back)["watertight"]}  # fmt: skip
        exports.append(info)
        step(f"export_{fmt}", t0)
    valid = val["valid"] and all(x["passed"] for x in cross)
    report = {
        "requirements": r.model_dump(mode="json"),
        "requirement_checks": checks,
        "holes": [[x, y] for x, y in centres],
        "steps": steps,
        "properties": props,
        "cross_checks": cross,
        "exports": exports,
        "verdict": "valid" if valid else "invalid",
        "total_ms": round((time.perf_counter() - t_all) * 1000, 2),
        "note": NOT_MANUFACTURING,
    }
    report["markdown"] = plate_markdown(report)
    return result, report, files


def plate_markdown(rep: dict[str, Any]) -> str:
    r = rep["requirements"]
    p = rep["properties"]
    u = r["unit"]
    v = p["validation"]
    lines = [
        f"# Plate workflow report: {r['name']}",
        "",
        f"Verdict: **{rep['verdict']}**. {rep['note']}",
        "",
        "## Requirements",
        f"- plate {r['length']} × {r['width']} × {r['thickness']} {u}, corner fillet "
        f"{r['corner_fillet']} {u}",
        f"- holes: {r['hole_count']} per row × {r['rows']} row(s), diameter "
        f"{r['hole_diameter']} {u}, pitch {r['pitch']} {u}, row pitch {r['row_pitch']} {u}",
        f"- tessellation: {r['segments']} segments per circle",
        "",
        "## Requirement checks",
        *[f"- {c['check']}: {c['value']:.6g} (limit {c['limit']:.6g}) — "
          f"{'pass' if c['passed'] else 'FAIL'}; {c['text']}" for c in rep["requirement_checks"]],
        "",
        "## Steps",
        *[f"- {s['step']}: {s['ms']} ms" for s in rep["steps"]],
        "",
        "## Mass properties",
        f"- volume {p['display']['volume']:.9g} {u}³ ({p['si']['volume_m3']:.9g} m³)",
        f"- surface area {p['display']['surface_area']:.9g} {u}²",
        f"- centroid {[round(c, 9) for c in p['display']['centroid']]} {u}",
        *([f"- mass {p['si']['mass_kg']:.6g} kg at {p['si']['density_kg_m3']} kg/m³"]
          if "mass_kg" in p["si"] else ["- mass: no density given"]),
        "",
        "## Mesh validation",
        f"- valid: {v['valid']}; watertight {v['watertight']}, consistently oriented "
        f"{v['consistently_oriented']}, outward {v['outward']}, shells {v['shells']}, genus "
        f"{v['genus']}, {v['triangles']} triangles; self-intersection {v['self_intersection']}",
        *[f"- problem: {x}" for x in v["problems"]],
        "",
        "## Cross-checks",
        *[f"- {c['check']}: {'pass' if c['passed'] else 'FAIL'}"
          + (f" (relative difference {c['relative_difference']:.3g})"
             if "relative_difference" in c else "") for c in rep["cross_checks"]],
        "",
        "## Exports",
        *[f"- {e['format']}: {e['bytes']} bytes, sha256 {e['sha256']}" for e in rep["exports"]],
    ]  # fmt: skip
    return "\n".join(lines) + "\n"
