"""CAD tools on triangle solids (``vector.geometry.cad``): ``geometry.boolean``,
``geometry.extrude``, ``geometry.revolve``, ``geometry.mass_properties``,
``geometry.export_mesh``, ``geometry.import_stl`` and ``geometry.cad_plate``.

The computing tools are pure (R0 ``geometry.analysis``, no side effect): they evaluate a solid
expression, validate the result and report mass properties. Files are touched only through the
workspace, with the Guardian capability that every other workspace writer uses:

* ``geometry.export_mesh`` and ``geometry.cad_plate`` (when asked to export) need ``fs.write``
  scoped to each target path, write atomically with ``mode=create`` (an existing file is never
  overwritten: choose a new name), and only the mesh formats' suffixes (``.stl``, ``.obj``,
  ``.gltf``) plus the plate's Markdown report are written;
* ``geometry.import_stl`` needs ``fs.read`` scoped to the file, reads at most
  ``MAX_IMPORT_BYTES`` and validates the mesh before reporting on it.

The heavy computation runs in a worker thread with the tool's timeout; inputs are bounded by
the expression limits (nodes, depth, inline vertices) and by the boolean engine's polygon limit.
"""

from __future__ import annotations

import asyncio
import posixpath
from collections.abc import Callable
from typing import Annotated, Any, Literal

from pydantic import Field, field_validator

from vector.geometry import cad, csg, meshio, sketch
from vector.geometry import solid as so
from vector.tools.base import Args, Handler, Out, Tool, ToolContext, define
from vector.tools.models import Limits, ToolError
from vector.tools.workspace import Workspace

(BOOLEAN, EXTRUDE, REVOLVE, MASS, EXPORT_MESH, IMPORT_STL, PLATE) = cad.CAD_TOOL_IDS
CAPABILITY = "geometry.analysis"
INLINE_MESH_TRIANGLES = 20_000  # larger meshes are exported, not returned inline
INLINE_BUFFER_TRIANGLES = 15_000

Segments = Annotated[int, Field(ge=8, le=128)]
Density = Annotated[float, Field(gt=0, le=1e5, allow_inf_nan=False)]
Path = Annotated[str, Field(min_length=1, max_length=512)]
Unit = Annotated[str, Field(min_length=1, max_length=12)]
MeshFormat = Literal["stl_binary", "stl_ascii", "obj", "gltf"]


def _unit_ok(v: str) -> str:
    try:
        meshio.unit_factor(v)
    except meshio.MeshFormatError as exc:
        raise ValueError(f"{v!r} is not a length unit") from exc
    return v


class _Common(Args):
    unit: Unit = "mm"
    segments: Segments = 32
    density_kg_m3: Density | None = None
    include_mesh: bool = False
    include_buffers: bool = False

    @field_validator("unit")
    @classmethod
    def _u(cls, v: str) -> str:
        return _unit_ok(v)


class BooleanArgs(_Common):
    op: csg.Op
    a: cad.SolidIn
    b: cad.SolidIn


class ExtrudeArgs(_Common):
    region: cad.RegionIn
    height: cad.Pos


class RevolveArgs(_Common):
    profile: list[tuple[cad.Coord, cad.Coord]] = Field(min_length=3, max_length=2048)
    angle_deg: Annotated[float, Field(gt=0, le=360, allow_inf_nan=False)] = 360.0


class MassArgs(_Common):
    solid: cad.SolidIn


class ExportArgs(Args):
    solid: cad.SolidIn
    format: Literal["stl_binary", "stl_ascii", "obj", "gltf"] = "stl_binary"
    path: Path
    unit: Unit = "mm"  # unit of the expression's numbers
    file_unit: Unit = "mm"  # unit written into STL/OBJ coordinates (glTF is always metres)
    segments: Segments = 32
    require_valid: bool = True

    @field_validator("unit", "file_unit")
    @classmethod
    def _u(cls, v: str) -> str:
        return _unit_ok(v)


class ImportArgs(Args):
    path: Path
    unit: Unit = "mm"  # unit the STL's numbers are in (STL carries none)
    density_kg_m3: Density | None = None
    include_mesh: bool = False
    include_buffers: bool = False

    @field_validator("unit")
    @classmethod
    def _u(cls, v: str) -> str:
        return _unit_ok(v)


class PlateExport(Args):
    directory: Annotated[str, Field(min_length=1, max_length=400)] = "."
    formats: list[MeshFormat] = Field(
        default_factory=lambda: list[MeshFormat](["stl_binary", "gltf"]), min_length=1, max_length=4
    )
    report: bool = True


class PlateArgs(Args):
    requirements: cad.PlateRequirements
    export: PlateExport | None = None
    include_buffers: bool = False


class CadOut(Out):
    tool: str
    verdict: Literal["valid", "invalid"]
    data: dict[str, Any]
    files: list[dict[str, Any]] = Field(default_factory=list)
    text: str = ""


# ---- helpers -----------------------------------------------------------------------------------


def _ws(ctx: ToolContext) -> Workspace:
    if ctx.workspace is None:
        raise ToolError("unavailable", "no workspace is configured", status=503)
    ws: Workspace = ctx.workspace
    return ws


def _fail(exc: Exception) -> ToolError:
    code = "invalid_geometry"
    if isinstance(exc, meshio.MeshFormatError):
        code = "invalid_mesh_file"
    elif isinstance(exc, csg.CSGError):
        code = "boolean_failed"
    return ToolError(code, str(exc)[:1000], status=422)


async def _compute(fn: Callable[[], CadOut]) -> CadOut:
    try:
        return await asyncio.to_thread(fn)
    except (cad.CADError, sketch.SketchError, csg.CSGError, meshio.MeshFormatError) as exc:
        raise _fail(exc) from exc


def _result(
    tool: str, s: so.Solid, *, unit: str, density: float | None, mesh: bool, bufs: bool,
    extra: dict[str, Any] | None = None,
) -> CadOut:  # fmt: skip
    props = cad.properties(s, unit=unit, density=density)
    data: dict[str, Any] = {"properties": props, **(extra or {})}
    n = len(s.triangles)
    if mesh:
        data["mesh"] = (
            cad.mesh_payload(s, unit)
            if n <= INLINE_MESH_TRIANGLES
            else {"omitted": f"{n} triangles; export the solid with geometry.export_mesh"}
        )
    if bufs:
        data["buffers"] = (
            cad.buffers(s)
            if n <= INLINE_BUFFER_TRIANGLES
            else {"omitted": f"{n} triangles; more than {INLINE_BUFFER_TRIANGLES}"}
        )
    v = props["validation"]
    d = props["display"]
    text = (
        f"{tool}: {'valid' if v['valid'] else 'INVALID'} solid, {n} triangles, volume "
        f"{d['volume']:.9g} {unit}³, area {d['surface_area']:.9g} {unit}², shells {v['shells']}"
        + (f", genus {v['genus']}" if v["genus"] is not None else "")
        + ("" if v["valid"] else "; problems: " + "; ".join(v["problems"][:4]))
        + ". " + cad.NOT_MANUFACTURING
    )  # fmt: skip
    return CadOut(
        tool=tool, verdict="valid" if v["valid"] else "invalid", data=data, text=text[:3000]
    )


def _target(ws: Workspace, rel: str) -> str:
    """The real path a write to ``rel`` would create (validated: traversal, sensitive names,
    symlink escapes), as the ``fs.write`` scope."""
    parent = posixpath.dirname(rel)
    base = ws.resolve(parent) if parent not in ("", ".") else ws.root
    ws.resolve(rel)
    return str(base / posixpath.basename(rel))


def _suffix_ok(path: str, fmt: str) -> None:
    want = meshio.FORMATS[fmt]
    if not path.lower().endswith(want):
        raise ToolError("unsupported_file_type", f"a {fmt} file must end with {want}", status=422)


def _plate_paths(a: PlateArgs) -> list[tuple[str, str]]:
    """(format or 'report', workspace-relative path) of every file the plate tool writes."""
    if a.export is None:
        return []
    d = a.export.directory.strip().rstrip("/") or "."
    name = a.requirements.name
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for fmt in a.export.formats:
        if fmt in seen:
            continue
        seen.add(fmt)
        stem = f"{name}.ascii" if fmt == "stl_ascii" else name
        out.append((fmt, posixpath.join(d, stem + meshio.FORMATS[fmt])))
    if a.export.report:
        out.append(("report", posixpath.join(d, f"{name}.report.md")))
    return out


# ---- handlers ------------------------------------------------------------------------------------


async def _boolean(a: BooleanArgs, ctx: ToolContext) -> Out:
    def run() -> CadOut:
        node = cad.SolidIn(kind="boolean", op=a.op, a=a.a, b=a.b)
        s = cad.evaluate(node, unit=a.unit, segments=a.segments)
        return _result(BOOLEAN, s, unit=a.unit, density=a.density_kg_m3,
                       mesh=a.include_mesh, bufs=a.include_buffers, extra={"op": a.op})  # fmt: skip

    return await _compute(run)


async def _extrude(a: ExtrudeArgs, ctx: ToolContext) -> Out:
    def run() -> CadOut:
        k = meshio.unit_factor(a.unit)
        region = a.region.region(k)
        s = sketch.extrude(region, a.height * k, segments=a.segments)
        exact = region.exact_area() * a.height * k
        extra = {
            "profile": {
                "exact_area": region.exact_area() / k**2,
                "holes": len(region.holes),
                "exact_volume": exact / k**3,
                "note": "exact = line and arc geometry; the mesh uses chords",
            }
        }
        return _result(EXTRUDE, s, unit=a.unit, density=a.density_kg_m3,
                       mesh=a.include_mesh, bufs=a.include_buffers, extra=extra)  # fmt: skip

    return await _compute(run)


async def _revolve(a: RevolveArgs, ctx: ToolContext) -> Out:
    def run() -> CadOut:
        k = meshio.unit_factor(a.unit)
        prof = [(r * k, z * k) for r, z in a.profile]
        s = sketch.revolve(prof, angle_deg=a.angle_deg, segments=a.segments)
        extra = {"pappus_volume": sketch.pappus_volume(prof, a.angle_deg) / k**3}
        return _result(REVOLVE, s, unit=a.unit, density=a.density_kg_m3,
                       mesh=a.include_mesh, bufs=a.include_buffers, extra=extra)  # fmt: skip

    return await _compute(run)


async def _mass(a: MassArgs, ctx: ToolContext) -> Out:
    def run() -> CadOut:
        s = cad.evaluate(a.solid, unit=a.unit, segments=a.segments)
        return _result(MASS, s, unit=a.unit, density=a.density_kg_m3,
                       mesh=a.include_mesh, bufs=a.include_buffers)  # fmt: skip

    return await _compute(run)


async def _export(a: ExportArgs, ctx: ToolContext) -> Out:
    ws = _ws(ctx)

    def run() -> CadOut:
        s = cad.evaluate(a.solid, unit=a.unit, segments=a.segments)
        props = cad.properties(s, unit=a.unit)
        v = props["validation"]
        if a.require_valid and not v["valid"]:
            raise ToolError(
                "invalid_solid",
                "the solid is not a valid closed manifold; nothing was written: "
                + "; ".join(v["problems"][:4]),
                status=422,
            )
        data = meshio.write(a.format, s, unit=a.file_unit,
                            name=posixpath.splitext(posixpath.basename(a.path))[0])  # fmt: skip
        if len(data) > meshio.MAX_IMPORT_BYTES:
            raise ToolError("limit_exceeded", f"{len(data)} bytes: export too large", status=413)
        real, _prev = ws.write_atomic(a.path, data, mode="create", expected_sha256=None)
        f: dict[str, Any] = {
            "path": ws.relative(real),
            "format": a.format,
            "unit": "m" if a.format == "gltf" else a.file_unit,
            "bytes": len(data),
            "sha256": meshio.sha256(data),
            "media_type": meshio.MEDIA_TYPES[a.format],
        }
        return CadOut(
            tool=EXPORT_MESH,
            verdict="valid" if v["valid"] else "invalid",
            data={"properties": props},
            files=[f],
            text=f"Wrote {f['path']} ({a.format}, {len(data)} bytes, sha256 {f['sha256'][:12]}).",
        )

    return await _compute(run)


async def _import(a: ImportArgs, ctx: ToolContext) -> Out:
    ws = _ws(ctx)

    def run() -> CadOut:
        raw, _st, real = ws.read_bytes(a.path, meshio.MAX_IMPORT_BYTES)
        s, rep = meshio.read_stl(raw, unit=a.unit)
        out = _result(IMPORT_STL, s, unit=a.unit, density=a.density_kg_m3,
                      mesh=a.include_mesh, bufs=a.include_buffers,
                      extra={"file": {"path": ws.relative(real), "bytes": len(raw),
                                      "sha256": meshio.sha256(raw), **rep}})  # fmt: skip
        return out

    return await _compute(run)


async def _plate(a: PlateArgs, ctx: ToolContext) -> Out:
    paths = _plate_paths(a)
    ws = _ws(ctx) if paths else None

    def run() -> CadOut:
        fmts = tuple(f for f, _ in paths if f != "report")
        s, rep, payloads = cad.plate(a.requirements, fmts)
        files: list[dict[str, Any]] = []
        if ws is not None:
            if rep["verdict"] != "valid":
                raise ToolError(
                    "invalid_solid",
                    "the plate did not pass validation; nothing was written",
                    status=422,
                    report=rep["markdown"][:4000],
                )
            existing = [rel for _f, rel in paths if ws.resolve(rel).exists()]
            if existing:
                raise ToolError(
                    "already_exists",
                    "export files exist (choose another name or directory); nothing was "
                    "written: " + ", ".join(existing),
                    status=409,
                )
            for fmt, rel in paths:
                blob = rep["markdown"].encode("utf-8") if fmt == "report" else payloads[fmt]
                real, _prev = ws.write_atomic(rel, blob, mode="create", expected_sha256=None)
                files.append({"path": ws.relative(real), "format": fmt, "bytes": len(blob),
                              "sha256": meshio.sha256(blob)})  # fmt: skip
        data: dict[str, Any] = {"report": rep}
        if a.include_buffers:
            data["buffers"] = (
                cad.buffers(s)
                if len(s.triangles) <= INLINE_BUFFER_TRIANGLES
                else {"omitted": f"{len(s.triangles)} triangles"}
            )
        p = rep["properties"]
        text = (
            f"Plate '{a.requirements.name}': {rep['verdict']}; volume "
            f"{p['display']['volume']:.9g} {a.requirements.unit}³, "
            f"{p['validation']['triangles']} triangles, genus {p['validation']['genus']}; "
            f"{len(files)} file(s) written. {cad.NOT_MANUFACTURING}"
        )
        return CadOut(tool=PLATE, verdict=rep["verdict"], data=data, files=files, text=text)

    return await _compute(run)


# ---- scopes, health, registration ------------------------------------------------------------


def _analysis(tool_id: str) -> Callable[[Any, ToolContext], list[tuple[str, str | None]]]:
    return lambda args, ctx: [(CAPABILITY, tool_id)]


def _export_scope(a: ExportArgs, ctx: ToolContext) -> list[tuple[str, str | None]]:
    _suffix_ok(a.path, a.format)
    return [(CAPABILITY, EXPORT_MESH), ("fs.write", _target(_ws(ctx), a.path))]


def _import_scope(a: ImportArgs, ctx: ToolContext) -> list[tuple[str, str | None]]:
    if not a.path.lower().endswith(".stl"):
        raise ToolError("unsupported_file_type", "only .stl files can be imported", status=422)
    return [(CAPABILITY, IMPORT_STL), ("fs.read", str(_ws(ctx).resolve(a.path)))]


def _plate_scope(a: PlateArgs, ctx: ToolContext) -> list[tuple[str, str | None]]:
    out: list[tuple[str, str | None]] = [(CAPABILITY, PLATE)]
    paths = _plate_paths(a)
    if paths:
        ws = _ws(ctx)
        out += [("fs.write", _target(ws, rel)) for _f, rel in paths]
    return out


def _sources(args: Any, out: Any) -> tuple[str, str, str | None, list[str]]:
    digest = out.files[0]["sha256"] if getattr(out, "files", None) else None
    return ("tool", f"geometry-cad:{out.tool}", digest, [getattr(out, "text", "")])


def _pure_health(ctx: ToolContext) -> tuple[str, list[str]]:
    return "available", []


def _ws_health(ctx: ToolContext) -> tuple[str, list[str]]:
    if ctx.workspace is None:
        return "unavailable", ["no workspace configured"]
    return "available", []


_DOC = (
    " Solids are triangle meshes (curves as chords; ``segments`` per full circle), validated "
    "after every operation (watertight, consistently oriented, outward, manifold vertices; "
    "self-intersection not tested). Mass properties by the divergence theorem. Not a B-rep CAD "
    "kernel: no exact surfaces, fillets of edges, tolerances or STEP."
)


def cad_tools() -> list[Tool]:
    limits = Limits(max_input_bytes=1_000_000, max_output_bytes=4_000_000)
    defs: list[tuple[str, str, str, type[Args], Handler, Any, tuple[str, ...], int, str, Any]] = [
        (BOOLEAN, "Geometry Boolean",
         "Union, difference or intersection of two closed solids (primitives, extruded or "
         "revolved sketches, inline meshes or nested booleans) by BSP CSG; the result is "
         "validated and its mass properties reported.",
         BooleanArgs, _boolean, _analysis(BOOLEAN), (CAPABILITY,), 0, "compute", _pure_health),
        (EXTRUDE, "Geometry Extrude",
         "Extrude a sketch region (rectangle with fillets, circle, slot, polygon or line/arc "
         "loop; with holes) to a solid; validated, with exact and tessellated area.",
         ExtrudeArgs, _extrude, _analysis(EXTRUDE), (CAPABILITY,), 0, "compute", _pure_health),
        (REVOLVE, "Geometry Revolve",
         "Revolve a closed (r, z) profile about the Z axis (full or partial, capped); validated, "
         "with the Pappus volume for comparison.",
         RevolveArgs, _revolve, _analysis(REVOLVE), (CAPABILITY,), 0, "compute", _pure_health),
        (MASS, "Geometry Mass Properties",
         "Volume, surface area, centroid, inertia tensor and principal moments of a solid "
         "expression, with its mesh validation report.",
         MassArgs, _mass, _analysis(MASS), (CAPABILITY,), 0, "compute", _pure_health),
        (EXPORT_MESH, "Geometry Export Mesh",
         "Write a validated solid to the workspace as binary or ASCII STL, OBJ or glTF 2.0 "
         "(new file only; fs.write on the target).",
         ExportArgs, _export, _export_scope, (CAPABILITY, "fs.write"), 1, "local_write",
         _ws_health),
        (IMPORT_STL, "Geometry Import STL",
         "Read an STL file (binary or ASCII) from the workspace with size limits, weld it, "
         "validate it and report its mass properties (fs.read on the file).",
         ImportArgs, _import, _import_scope, (CAPABILITY, "fs.read"), 0, "none", _ws_health),
        (PLATE, "Geometry CAD Plate",
         "Parametric plate workflow: requirements (L×W×T, N holes of diameter d at pitch p, "
         "rows, corner fillets) → profile → extrude → boolean holes → mass properties → "
         "validation with independent cross-checks → optional exports and report written to "
         "the workspace (fs.write per file).",
         PlateArgs, _plate, _plate_scope, (CAPABILITY, "fs.write"), 1, "local_write",
         _pure_health),
    ]  # fmt: skip
    tools: list[Tool] = []
    for tid, name, desc, a_model, handler, scopes, caps, risk, side, health in defs:
        d = define(
            id=tid,
            name=name,
            description=desc,
            category="geometry",
            input_model=a_model,
            output_model=CadOut,
            capabilities=caps,
            risk=risk,
            side_effect=side,
            status="implemented",
            timeout_s=120.0,
            limits=limits,
            idempotent=side != "local_write",
            documentation=desc + _DOC,
        )
        tools.append(Tool(d, a_model, CadOut, handler, scopes, _sources, health))
    return tools
