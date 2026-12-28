"""Engineering capability tools on the forge (docs/directive-4.md): materials and CAD.

* ``forge.materials`` - look up materials (cited source, units) or rank them by an Ashby
  performance index after screening; pure data in this process (R0 ``forge.compute``).
* ``forge.cad_part`` - build one parametric part (CadQuery / OpenCascade) from a validated
  feature list; mass properties, independent checks, STEP/STL/3MF artifacts.
* ``forge.cad_assembly`` - build an assembly (an explicit spec, or a generic template such as a
  two-bar linkage or a three-joint robot arm); joints, interference at sampled poses, assembly
  STEP.
* ``forge.multibody`` - multibody dynamics with MuJoCo (benchmarks with independent references,
  custom model specs, CAD assemblies exported with their masses; simulate, statics, export).
* ``forge.save_artifact`` - copy an artifact into the workspace (``fs.write`` on the target,
  new file only).

The CAD tools run in the forge worker: an isolated process with no network, writes only inside
its own job directory, child processes only for allowlisted solver binaries, wall-clock, CPU and
memory limits, and only the fixed operation catalogue on validated JSON. Outputs are kept in the
artifact store; the tool result references them and leaves meshes out (the HUD fetches the full
result, with meshes, from the artifact store).
"""

from __future__ import annotations

import asyncio
import ctypes.util
import hashlib
import importlib.util
import posixpath
import shutil
import time
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import Field, StringConstraints, model_validator

from vector.electronics.firmware import FirmwareSpec
from vector.electronics.spec import BoardSpec, CircuitSpec
from vector.forge import body, materials, templates
from vector.forge.added import MAX_ADDED, AddedSpec, unique_keys
from vector.forge.runner import ArtifactStore, ForgeRunner, new_job_id
from vector.tools.base import Args, Handler, Out, Tool, ToolContext, define
from vector.tools.models import Limits, ToolError
from vector.tools.workspace import Workspace

CAPABILITY = "forge.compute"
# A changed definition needs a new version: the registry refuses a stored id/version whose
# definition differs (an owner's existing data would stop the server from starting).
_VERSIONS = {
    "forge.cad_part": "0.2.0",
    "forge.cad_assembly": "0.2.0",
    "forge.fea": "0.6.2",
    "forge.body": "0.2.0",
    "forge.design": "0.7.1",
    "forge.render": "0.5.0",
    "forge.make": "0.2.0",
    "forge.drawing": "0.3.2",
    "forge.mill": "0.3.2",
    "forge.circuit": "0.2.0",
    "forge.board": "0.2.0",
    "forge.firmware": "0.1.1",
}
RENDER_CAPABILITY = "forge.render"

MATERIALS, CAD_PART, CAD_ASSEMBLY, SAVE = (
    "forge.materials",
    "forge.cad_part",
    "forge.cad_assembly",
    "forge.save_artifact",
)
FEA = "forge.fea"
DRAWING = "forge.drawing"
MAKE = "forge.make"
SLICE = "forge.slice"
CIRCUIT = "forge.circuit"
BOARD = "forge.board"
FIRMWARE = "forge.firmware"
MILL = "forge.mill"
OPTIMIZE = "forge.optimize"
BODY = "forge.body"
MULTIBODY = "forge.multibody"
DESIGN = "forge.design"
RENDER = "forge.render"
TEMPLATES: dict[str, Callable[..., dict[str, Any]]] = {
    "two_bar_linkage": templates.two_bar_linkage,
    "robot_arm": templates.robot_arm,
}
_SAVE_SUFFIXES = (".step", ".stp", ".stl", ".3mf", ".json", ".csv", ".md", ".svg", ".dxf")
MAX_SAVE_BYTES = 64 * 1024 * 1024

JobId = Annotated[str, Field(pattern=r"^fj_[0-9a-f]{16}$")]
ArtifactName = Annotated[str, Field(pattern=r"^[A-Za-z0-9_\-][A-Za-z0-9_.\-]{0,95}$")]
# The tools offer the quick and standard limits only. The heavy profile (6 GB, 900 s) is not
# reachable from an R0 tool: it will need its own approval-gated capability.
Profile = Literal["quick", "standard"]
Export = Literal["step", "stl", "3mf"]
_DEFAULT_EXPORTS: tuple[Export, ...] = ("step", "stl")


class ForgeService:
    """The forge runner and artifact store, or nothing when the ``forge`` extra is missing."""

    def __init__(self, artifacts_root: Path, *, enabled: bool = True, warm: bool = False) -> None:
        self.artifacts = ArtifactStore(artifacts_root)
        self.cad_available = enabled and importlib.util.find_spec("cadquery") is not None
        self.runner = ForgeRunner(self.artifacts, warm=warm) if self.cad_available else None
        # long forge jobs (turntable renders) started by an approved tool call; in memory only:
        # a restart forgets a running job (its artifacts stay if it had finished)
        self.background: dict[str, dict[str, Any]] = {}
        self._tasks: set[asyncio.Task[None]] = set()
        self.fea_available = (
            self.cad_available
            and importlib.util.find_spec("gmsh") is not None
            and shutil.which("ccx") is not None
        )

    async def aclose(self) -> None:
        """Application shutdown: stop background jobs and the spare worker. (The jobs' worker
        processes are killed with every other worker by WorkerExecutor.kill_all.)"""
        for task in list(self._tasks):
            task.cancel()
        if self.runner is not None:
            await self.runner.executor.aclose()

    def start_background(self, operation: str, args: dict[str, Any], profile: Any) -> str:
        if self.runner is None:
            raise ToolError(
                "dependency_unavailable", "the forge worker is not configured", status=503
            )
        running = [j for j, v in self.background.items() if v["status"] == "running"]
        if len(running) >= 1:
            raise ToolError(
                "busy", f"a background render is already running ({running[0]})", status=429
            )
        job = new_job_id()
        for old in [j for j, v in self.background.items() if v["status"] != "running"][:-19]:
            del self.background[old]  # keep the latest finished jobs only
        self.background[job] = {"status": "running", "operation": operation, "started": time.time()}
        runner = self.runner

        async def go() -> None:
            try:
                res = await runner.run(operation, args, profile, job=job)
            except Exception as exc:  # recorded for the status route, never raised
                res = {"ok": False, "error": {"code": "failed", "message": str(exc)[:500]}}
            entry = self.background[job]
            entry["seconds"] = round(time.time() - entry["started"], 1)
            if res.get("ok"):
                result = res.get("result") or {}
                self.artifacts.put_json(
                    job, "result.json", {**result, "engines": res.get("engines", {})}
                )
                entry.update(
                    status="succeeded",
                    result=_strip_meshes(result),
                    artifacts=[a.get("name") for a in res.get("artifacts") or []],
                )
            else:
                entry.update(status="failed", error=res.get("error"))

        task = asyncio.get_running_loop().create_task(go())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return job


# ---- arguments and output ------------------------------------------------------------------


class MaterialsArgs(Args):
    action: Literal["get", "list", "select", "indices"] = "get"
    material: str | None = Field(default=None, max_length=64)
    category: str | None = Field(default=None, max_length=24)
    index: str | None = Field(default=None, max_length=32)
    categories: list[str] | None = Field(default=None, max_length=12)
    minimum: dict[str, float] | None = None
    maximum: dict[str, float] | None = None
    limit: int = Field(default=10, ge=1, le=50)


class BodyArgs(Args):
    """Generic adult body model: segments, ranges of motion, a sagittal pose, reach, load."""

    action: Literal["segments", "rom", "pose", "reach", "shoulder_load"] = "segments"
    height_m: float = Field(default=1.75, ge=1.0, le=2.3)
    mass_kg: float = Field(default=70.0, ge=25.0, le=250.0)
    joint: str | None = Field(default=None, max_length=24)
    angles: dict[
        Annotated[str, StringConstraints(max_length=32)], Annotated[float, Field(ge=-360, le=360)]
    ] = Field(default_factory=dict, max_length=8)
    payload_kg: float = Field(default=0.0, ge=0.0, le=100.0)
    shoulder_flexion_deg: float = Field(default=90.0, ge=-90.0, le=200.0)
    samples: int = Field(default=13, ge=3, le=41)


class DesignArgs(Args):
    """A detailed generic design (arm, enclosure, legged machine) or one library component."""

    action: Literal["build", "part", "library", "motion"] = "build"
    design: Literal["arm6", "enclosure", "walker"] = "arm6"
    params: dict[Annotated[str, StringConstraints(max_length=40)], float] = Field(
        default_factory=dict, max_length=16
    )
    step: bool = False
    quality: Literal["draft", "standard", "fine"] = "standard"
    added: list[AddedSpec] = Field(default_factory=list, max_length=MAX_ADDED)
    component: str | None = Field(default=None, max_length=40, pattern=r"^[a-z0-9_]+$")
    query: str = Field(default="", max_length=60)
    family: str | None = Field(default=None, max_length=24)
    poses: int = Field(default=25, ge=2, le=101, description="action motion: poses to check")

    @model_validator(mode="after")
    def _added_keys(self) -> DesignArgs:
        unique_keys(self.added)
        if self.action == "motion" and len(self.added) > 8:
            raise ValueError("a motion is checked with at most 8 added parts")
        return self


class RenderArgs(Args):
    """Offline photoreal render of a design with Blender Cycles (CPU)."""

    design: Literal["arm6", "enclosure", "walker"] = "arm6"
    params: dict[Annotated[str, StringConstraints(max_length=40)], float] = Field(
        default_factory=dict, max_length=16
    )
    mode: Literal["still", "turntable"] = "still"
    width: int = Field(default=1920, ge=320, le=3840)
    height: int = Field(default=1080, ge=180, le=2160)
    samples: int = Field(default=96, ge=4, le=512)
    seconds: float = Field(default=10.0, ge=1.0, le=20.0)
    fps: int = Field(default=24, ge=8, le=30)
    azimuth: float = Field(default=35.0, ge=-360, le=360)
    elevation: float = Field(default=16.0, ge=-10, le=85)
    dof: bool = True
    added: list[AddedSpec] = Field(default_factory=list, max_length=MAX_ADDED)

    @model_validator(mode="after")
    def _added_keys(self) -> RenderArgs:
        unique_keys(self.added)
        return self

    @model_validator(mode="after")
    def _turntable_budget(self) -> RenderArgs:
        from vector.forge.designs import TURNTABLE_MAX_PIXELS, TURNTABLE_PIXEL_BUDGET

        if self.mode == "turntable":
            if self.width * self.height > TURNTABLE_MAX_PIXELS:
                raise ValueError("a turntable is at most 1920 x 1080 pixels")
            if self.width * self.height * round(self.seconds * self.fps) > TURNTABLE_PIXEL_BUDGET:
                raise ValueError("turntable too large: lower the size, length or frame rate")
        return self


class PartArgs(Args):
    part: dict[str, Any]
    exports: list[Export] = Field(default_factory=lambda: list(_DEFAULT_EXPORTS), max_length=3)
    profile: Profile = "standard"


class AssemblyArgs(Args):
    assembly: dict[str, Any] | None = None
    template: Literal["two_bar_linkage", "robot_arm"] | None = None
    params: dict[str, float | str] = Field(default_factory=dict, max_length=24)
    sweep_samples: int = Field(default=7, ge=0, le=19)
    profile: Profile = "standard"


class DrawingArgs(Args):
    """A drawing of one part; the fields are those of ``vector.forge.making_spec.DrawingSpec``."""

    part: dict[str, Any]
    title: str = Field(default="", max_length=60)
    tolerance: Literal["f", "m", "c"] = "m"
    fits: dict[str, Literal["H6", "H7", "H8", "H9"]] = Field(default_factory=dict, max_length=12)
    sheet: Literal["A3", "A4"] = "A3"


class MakeArgs(Args):
    """Can a part be made, and at what cost; ``vector.forge.making_spec.MakeSpec``."""

    part: dict[str, Any]
    process: Literal["milling", "printing"] = "milling"
    quantity: int = Field(default=1, ge=1, le=10_000)
    rate_per_h: float = Field(default=60.0, ge=1, le=1000)
    setup_min: float = Field(default=20.0, ge=0, le=600)
    prepare_min: float = Field(default=45.0, ge=0, le=6000)
    smallest_tool_mm: float = Field(default=3.0, ge=0.2, le=20)
    thinnest_wall_mm: float | None = Field(default=None, ge=0.1, le=20)


class SliceArgs(Args):
    """Layers for a filament printer; ``vector.forge.making_spec.SliceSpec``."""

    part: dict[str, Any]
    plastic: Literal["PLA", "PETG", "ABS", "ASA", "TPU", "PA"] = "PLA"
    up: Literal["+z", "-z", "+x", "-x", "+y", "-y"] = "+z"
    layer_mm: float = Field(default=0.2, ge=0.05, le=0.6)
    nozzle_mm: float = Field(default=0.4, ge=0.2, le=1.2)
    walls: int = Field(default=3, ge=1, le=20)
    infill: float = Field(default=0.2, ge=0, le=1)
    pattern: Literal["grid", "gyroid", "cubic", "honeycomb", "rectilinear"] = "gyroid"
    supports: bool = False
    brim_mm: float = Field(default=0.0, ge=0, le=20)
    speed_mm_s: float = Field(default=60.0, ge=5, le=300)
    bed_mm: list[float] = Field(default_factory=lambda: [220.0, 220.0, 250.0], min_length=3,
                                max_length=3)  # fmt: skip


class MillArgs(Args):
    """Paths for a three-axis mill; ``vector.forge.making_spec.MillSpec``."""

    part: dict[str, Any]
    up: Literal["+z", "-z", "+x", "-x", "+y", "-y"] = "+z"
    tool_mm: float = Field(default=6.0, ge=1, le=25)
    flutes: int = Field(default=2, ge=1, le=8)
    step_down_mm: float | None = Field(default=None, ge=0.05, le=20)
    step_over: float = Field(default=0.4, ge=0.05, le=0.5)
    face_mm: float = Field(default=1.0, ge=0, le=5)
    max_rpm: float = Field(default=18_000.0, ge=500, le=60_000)
    tabs: bool = True
    drill: bool = True


class FeaArgs(Args):
    """A 3D FEA request; the fields are those of ``vector.forge.fea_spec.FeaSpec``."""

    analysis: Literal["static", "modal"] = "static"
    template: Literal["cantilever", "plate_with_hole", "nafems_le1", "arm6_upper_arm"] | None = None
    params: dict[str, float] = Field(default_factory=dict, max_length=12)
    part: dict[str, Any] | None = None
    material: str | None = Field(default=None, max_length=48)
    youngs_modulus_mpa: float | None = None
    poisson: float | None = None
    density_kg_m3: float | None = None
    supports: list[dict[str, Any]] = Field(default_factory=list, max_length=12)
    loads: list[dict[str, Any]] = Field(default_factory=list, max_length=12)
    mesh_size_mm: float | None = None
    refine: list[dict[str, Any]] = Field(default_factory=list, max_length=8)
    modes: int = Field(default=6, ge=1, le=20)
    convergence: bool = True
    profile: Profile = "standard"


class OptimizeArgs(Args):
    """A structural optimization; the fields are those of ``vector.forge.opt_spec.OptSpec``."""

    kind: Literal["truss", "topology", "fea_sizing"]
    truss: dict[str, Any] | None = None
    topology: dict[str, Any] | None = None
    sizing: dict[str, Any] | None = None
    profile: Profile = "standard"


class MultibodyArgs(Args):
    """Multibody dynamics (MuJoCo); the fields are those of
    ``vector.forge.multibody.MultibodySpec``."""

    kind: Literal["benchmark", "model", "assembly"] = "benchmark"
    analysis: Literal["simulate", "statics", "export"] = "simulate"
    benchmark: dict[str, Any] | None = None
    model: dict[str, Any] | None = None
    assembly: dict[str, Any] | None = None
    simulation: dict[str, Any] | None = None
    profile: Profile = "standard"


class SaveArgs(Args):
    job: JobId
    name: ArtifactName
    path: str = Field(min_length=1, max_length=512)


class ForgeOut(Out):
    tool: str
    verdict: Literal["verified", "not_verified", "failed", "data"]
    data: dict[str, Any]
    artifacts: list[dict[str, Any]] = Field(default_factory=list)
    files: list[dict[str, Any]] = Field(default_factory=list)
    text: str = ""


# ---- helpers -------------------------------------------------------------------------------


def _forge(ctx: ToolContext) -> ForgeService:
    svc = ctx.forge
    if svc is None:
        raise ToolError("unavailable", "the forge is not configured", status=503)
    out: ForgeService = svc
    return out


def _runner(ctx: ToolContext) -> ForgeRunner:
    svc = _forge(ctx)
    if svc.runner is None:
        raise ToolError(
            "dependency_unavailable",
            "the CAD engine is not installed (install the backend 'forge' extra)",
            status=503,
        )
    return svc.runner


def _strip_meshes(result: dict[str, Any]) -> dict[str, Any]:
    # drop drawable geometry (CAD "mesh" with positions, FEA "display", topology "density")
    # and the topology "history" (up to 600 numbers; the planner gets the final objective);
    # keep FEA mesh statistics; the HUD reads the full result.json artifact
    out = {
        k: v
        for k, v in result.items()
        if k not in ("display", "density", "history", "course")
        and not (k == "mesh" and (v is None or "positions_b64" in v))
    }
    if isinstance(out.get("parts"), dict):
        out["parts"] = {
            name: {k: v for k, v in part.items() if k != "mesh"} if isinstance(part, dict) else part
            for name, part in out["parts"].items()
        }
    return out


async def _run_cad(
    ctx: ToolContext,
    tool: str,
    operation: str,
    args: dict[str, Any],
    profile: Profile | Literal["render", "long"],
    describe: Callable[[dict[str, Any]], str] | None = None,
) -> ForgeOut:
    svc = _forge(ctx)
    response = await _runner(ctx).run(operation, args, profile)
    job = response.get("job", "")
    if not response.get("ok"):
        err = response.get("error") or {}
        code = str(err.get("code", "failed"))
        message = str(err.get("message", "the operation failed"))
        return ForgeOut(
            tool=tool,
            verdict="failed",
            data={"job": job, "error": {"code": code, "message": message[:2000]}},
            text=f"{tool} failed ({code}): {message[:300]}",
        )
    result: dict[str, Any] = response.get("result") or {}
    artifacts = list(response.get("artifacts") or [])
    # the HUD views read result.json alone, so it carries the engine versions too
    full = svc.artifacts.put_json(
        job, "result.json", {**result, "engines": response.get("engines", {})}
    )
    if full:
        artifacts.append(full)
    verified = bool(result.get("verified"))
    checks = result.get("checks") or []
    failed = [c.get("name") for c in checks if isinstance(c, dict) and c.get("status") != "passed"]
    mp = result.get("mass_properties") or {}
    body = (
        describe(result)
        if describe
        else f"mass {mp.get('mass_kg', 0):.4g} kg, volume {mp.get('volume_mm3', 0):.6g} mm³"
    )
    summary = f"{tool}: {'verified' if verified else 'NOT verified'}; {body}" + (
        f"; failed checks: {', '.join(map(str, failed))}" if failed else ""
    )
    files = [str(a["name"]) for a in artifacts if a.get("name") and a["name"] != "result.json"]
    if files:
        summary += f"; files: {', '.join(files)} (job {job})"
    data = {"job": job, "engines": response.get("engines", {}), **_strip_meshes(result)}
    return ForgeOut(
        tool=tool,
        verdict="verified" if verified else "not_verified",
        data=data,
        artifacts=artifacts,
        text=summary,
    )


def _target(ws: Workspace, rel: str) -> str:
    parent = posixpath.dirname(rel)
    base = ws.resolve(parent) if parent not in ("", ".") else ws.root
    ws.resolve(rel)
    return str(base / posixpath.basename(rel))


def _ws(ctx: ToolContext) -> Workspace:
    if ctx.workspace is None:
        raise ToolError("unavailable", "no workspace is configured", status=503)
    ws: Workspace = ctx.workspace
    return ws


# ---- handlers ------------------------------------------------------------------------------


_SUMMARY_PROPS = (
    ("density_kg_m3", "density", "kg/m³"),
    ("youngs_modulus_gpa", "E", "GPa"),
    ("yield_strength_mpa", "yield", "MPa"),
    ("ultimate_strength_mpa", "UTS", "MPa"),
    ("thermal_conductivity_w_mk", "k", "W/(m·K)"),
    ("cte_um_mk", "CTE", "µm/(m·K)"),
    ("max_service_c", "max service", "°C"),
    ("lap_shear_mpa", "lap shear", "MPa"),
)


def _material_text(m: Any) -> str:
    """One-line summary of the main properties (typical values) with the cited source."""
    vals = [
        f"{label} {getattr(m, attr):g} {unit}"
        for attr, label, unit in _SUMMARY_PROPS
        if getattr(m, attr, None) is not None
    ]
    src = materials.SOURCES.get(m.source, m.source)
    return f"{m.name}: {', '.join(vals)} (typical values; source {src})"


async def _materials(a: MaterialsArgs, ctx: ToolContext) -> Out:
    if a.action == "indices":
        data: dict[str, Any] = {
            "indices": {k: v[4] for k, v in materials.INDICES.items()},
            "property_units": materials.PROPERTY_UNITS,
        }
        return ForgeOut(tool=MATERIALS, verdict="data", data=data, text="Ashby indices listed")
    if a.action == "get":
        if not a.material:
            raise ToolError("invalid_input", "give a material id or name", status=422)
        m = materials.get(a.material)
        if m is None:
            raise ToolError("not_found", f"no material {a.material!r} in the database", status=404)
        return ForgeOut(
            tool=MATERIALS,
            verdict="data",
            data={"material": m.as_dict(), "property_units": materials.PROPERTY_UNITS},
            text=_material_text(m),
        )
    if a.action == "list":
        rows = [
            {"id": m.id, "name": m.name, "category": m.category, "source": m.source}
            for m in materials.all_materials()
            if a.category is None or m.category == a.category
        ]
        return ForgeOut(
            tool=MATERIALS, verdict="data", data={"materials": rows}, text=f"{len(rows)} materials"
        )
    if not a.index:
        raise ToolError("invalid_input", "select needs an index (see action 'indices')", status=422)
    try:
        sel = materials.select(
            a.index,
            categories=a.categories,
            minimum=a.minimum,
            maximum=a.maximum,
            limit=a.limit,
        )
    except KeyError as exc:
        raise ToolError("invalid_input", str(exc).strip("'\""), status=422) from exc
    top = ", ".join(r["id"] for r in sel.get("ranked", [])[:5])
    return ForgeOut(tool=MATERIALS, verdict="data", data=sel, text=f"{a.index}: {top}")


def _short_sources(srcs: list[str]) -> str:
    return "; ".join(x.split(",")[0] for x in srcs)


def _design_text(r: dict[str, Any]) -> str:
    c = r.get("counts") or {}
    text = (
        f"{c.get('parts', 0)} parts ({c.get('solids', 0)} solids), {c.get('joints', 0)} joints, "
        f"{c.get('motors', 0)} motors, {c.get('fasteners', 0)} fasteners, "
        f"{c.get('triangles', 0)} triangles, mass {r.get('mass_g', 0) / 1000:.3g} kg, "
        f"built in {(r.get('timing_s') or {}).get('total', 0)} s"
    )
    if r.get("render"):
        rr = r["render"]
        text += f"; rendered {rr['width']}x{rr['height']} {rr['mode']} in {rr['seconds']} s"
    return text


async def _design(a: DesignArgs, ctx: ToolContext) -> Out:
    from vector.forge import library

    if a.action == "library":
        rows = library.search(a.query, family=a.family)
        per = {f: sum(c.family == f for c in library.CATALOGUE.values()) for f in library.FAMILIES}
        fams = ", ".join(f"{k} {v}" for k, v in per.items())
        return ForgeOut(
            tool=DESIGN,
            verdict="data",
            data={"count": len(library.CATALOGUE), "families": per, "parts": rows},
            text=f"{len(rows)} of {len(library.CATALOGUE)} library parts ({fams})",
        )
    if a.action == "part":
        if not a.component or a.component not in library.CATALOGUE:
            raise ToolError("invalid_input", "name a library component id", status=422)
        return await _run_cad(
            ctx,
            DESIGN,
            "design.part",
            {"component": a.component},
            "standard",
            lambda r: f"{r['component']['name']}, {r['component']['triangles']} triangles",
        )
    if a.action == "motion":
        return await _run_cad(
            ctx,
            DESIGN,
            "design.motion",
            {"design": a.design, "params": a.params, "poses": a.poses,
             "added": [x.model_dump() for x in a.added]},
            "long",
            lambda r: f"{r['motion']}: {r['checks'][0]['detail']}",
        )  # fmt: skip
    return await _run_cad(
        ctx,
        DESIGN,
        "design.build",
        {
            "design": a.design,
            "params": a.params,
            "step": a.step,
            "quality": a.quality,
            "added": [x.model_dump() for x in a.added],
        },
        "standard",
        _design_text,
    )


async def _render(a: RenderArgs, ctx: ToolContext) -> Out:
    if a.mode == "turntable":
        # minutes of CPU: runs as a background forge job; poll GET /forge/jobs/{job}
        job = _forge(ctx).start_background("design.render", a.model_dump(), "render_long")
        frames = round(a.seconds * a.fps)
        return ForgeOut(
            tool=RENDER,
            verdict="data",
            data={
                "job": job,
                "status": "running",
                "frames": frames,
                "poll": f"/api/v1/forge/jobs/{job}",
            },
            text=f"turntable render started in the background ({frames} frames at "
            f"{a.width}x{a.height}); job {job}",
        )
    return await _run_cad(ctx, RENDER, "design.render", a.model_dump(), "render", _design_text)


async def _body(a: BodyArgs, ctx: ToolContext) -> Out:
    who = f"{a.height_m:g} m, {a.mass_kg:g} kg"
    try:
        if a.action == "rom":
            data = body.rom(a.joint)
            vals = [
                f"{r['joint']} {r['motion'].replace('_', ' ')} {r['typical_max_deg']:g}°"
                + (
                    f" (model limit {r['rajagopal_model_limit_deg']:g}°)"
                    if r["rajagopal_model_limit_deg"] not in (None, r["typical_max_deg"])
                    else ""
                )
                for r in data["ranges"]
            ]
            text = "typical active range of motion: " + "; ".join(vals)
        elif a.action == "pose":
            data = body.pose(a.height_m, a.mass_kg, a.angles)
            text = (
                f"centre of mass {data['com_m'][1]:.3f} m high "
                f"({data['com_height_fraction']:.3f} of stature) and "
                f"{data['com_m'][0]:+.3f} m forward of the ankle, "
                f"{'over' if data['com_over_foot'] else 'NOT over'} the feet; hip flexion "
                f"{data['hip_flexion_deg']:.0f}° ({who})"
            )
        elif a.action == "reach":
            data = body.reach(a.height_m, a.samples)
            text = (
                f"maximum reach {data['max_reach_m']:.3f} m from the shoulder; overhead "
                f"fingertip height {data['overhead_fingertip_height_m']:.3f} m "
                f"(stature {a.height_m:g} m)"
            )
        elif a.action == "shoulder_load":
            data = body.shoulder_load(a.height_m, a.mass_kg, a.payload_kg, a.shoulder_flexion_deg)
            text = (
                f"static shoulder moment {data['shoulder_moment_nm']:.2f} N·m with "
                f"{a.payload_kg:g} kg in the hand, straight arm at {a.shoulder_flexion_deg:g}° "
                f"flexion ({who}; gravity only, no muscle forces; positive = the load "
                "pulls the arm down, negative = an arm raised behind the body)"
            )
        else:
            data = body.segments(a.height_m, a.mass_kg)
            vals = [
                f"{r['segment'].replace('_', ' ')} {r['mass_kg']:.2f} kg"
                + (f", {r['length_m']:.3f} m" if r["length_m"] is not None else "")
                for r in data["segments"]
            ]
            text = f"segments for {who}: " + "; ".join(vals)
    except body.BodyError as exc:
        raise ToolError("invalid_input", str(exc), status=422) from exc
    if data.get("warnings"):
        text += ". Warnings: " + "; ".join(data["warnings"])
    text += f". Generic adult model (sources: {_short_sources(data['sources'])})"
    return ForgeOut(tool=BODY, verdict="data", data=data, text=text)


async def _part(a: PartArgs, ctx: ToolContext) -> Out:
    return await _run_cad(
        ctx, CAD_PART, "cad.part", {"part": a.part, "exports": list(a.exports)}, a.profile
    )


def _drawing_text(r: dict[str, Any]) -> str:
    table = r.get("holes") or []
    return (
        f"drawing of {r.get('name')}, three views on {r.get('sheet')}, general tolerance "
        f"{r.get('tolerance')}, {len(table)} holes and slots"
        + (f" in tables on {r['sheets']} sheets" if (r.get("sheets") or 1) > 1 else "")
        + "; a draft, not released"
        + (f"; not drawn: {', '.join(map(str, r['not_drawn']))}" if r.get("not_drawn") else "")
    )


async def _drawing(a: DrawingArgs, ctx: ToolContext) -> Out:
    from vector.forge.making_spec import DrawingSpec

    spec = a.model_dump()
    try:
        DrawingSpec.model_validate(spec)
    except ValueError as exc:
        raise ToolError("invalid_input", f"drawing: {exc}"[:1500], status=422) from exc
    return await _run_cad(ctx, DRAWING, "cad.drawing", {"drawing": spec}, "standard", _drawing_text)


async def _make(a: MakeArgs, ctx: ToolContext) -> Out:
    from vector.forge.making_spec import MakeSpec

    spec = a.model_dump()
    try:
        MakeSpec.model_validate(spec)
    except ValueError as exc:
        raise ToolError("invalid_input", f"manufacture: {exc}"[:1500], status=422) from exc
    out = await _run_cad(ctx, MAKE, "cad.make", {"make": spec}, "standard", lambda r: "")
    if out.verdict == "failed":
        return out
    r = out.data
    bad = [f"{f['text']} ({f['fix']})" for f in r["findings"] if not f["ok"]]
    # the findings are measured, the cost is a rough estimate: neither is a verification
    out.verdict = "data"
    out.text = (
        f"{r['name']} by {r['process']}: "
        + ("nothing found against it" if not bad else "problems: " + "; ".join(bad))
        + f". About {r['minutes']:.0f} minutes and {r['cost_usd']:.0f} USD each for "
        f"{r['quantity']}; a first estimate with typical rates, not a quotation."
    )
    return out


def _hm(seconds: float) -> str:
    m = round(seconds / 60)
    return f"{m // 60} h {m % 60} min" if m >= 60 else f"{m} min"


def _slice_text(r: dict[str, Any]) -> str:
    return (
        f"{r['name']} in {r['plastic']}: {r['layers']} layers of {r['layer_mm']:g} mm, "
        f"{_hm(r['seconds'])}, {r['grams']:.1f} g ({r['metres']:.1f} m of filament, about "
        f"{r['cost_usd']:.2f} USD); sliced and read again, not printed"
    )


def _mill_text(r: dict[str, Any]) -> str:
    tools = ", ".join(f"{t['kind']} {t['diameter_mm']:g} mm" for t in r["tools"])
    return (
        f"{r['name']} with {tools}: {r['levels']} levels, {_hm(r['seconds'])}, "
        f"{r['rpm']:.0f} rpm, {r['feed_mm_min']:.0f} mm/min, {r['power_kw']:.2g} kW in a full "
        f"slot; {r['left_mm3']:.0f} mm³ left in places the cutter does not reach; simulated, "
        "not machined"
    )


async def _slice(a: SliceArgs, ctx: ToolContext) -> Out:
    from vector.forge.making_spec import SliceSpec

    spec = a.model_dump()
    try:
        SliceSpec.model_validate(spec)
    except ValueError as exc:
        raise ToolError("invalid_input", f"slicing: {exc}"[:1500], status=422) from exc
    return await _run_cad(ctx, SLICE, "cad.slice", {"slice": spec}, "standard", _slice_text)


async def _mill(a: MillArgs, ctx: ToolContext) -> Out:
    from vector.forge.making_spec import MillSpec

    spec = a.model_dump(exclude_none=True)
    try:
        MillSpec.model_validate(spec)
    except ValueError as exc:
        raise ToolError("invalid_input", f"milling: {exc}"[:1500], status=422) from exc
    return await _run_cad(ctx, MILL, "cad.mill", {"mill": spec}, "standard", _mill_text)


class CircuitArgs(CircuitSpec, Args):
    pass


class BoardArgs(BoardSpec, Args):
    pass


class FirmwareArgs(FirmwareSpec, Args):
    pass


def _circuit_text(r: dict[str, Any]) -> str:
    out = r["output"]
    if r["analysis"] == "frequency":
        said = f"gain at {out} {r['gain_most_db']:.2f} dB at most (at {r['peak_hz']:.4g} Hz)"
        for key, word in (("low_edge_hz", "below"), ("high_edge_hz", "above")):
            if r.get(key):
                said += f", 3 dB less {word} {r[key]:.4g} Hz"
        return said + "; simulated, not measured"
    m = r["measured"]
    said = f"{out} is at {m['mean']:.4g} V"
    if r["analysis"] == "time":
        said += f" on average in the last part of {r['end_s']:.3g} s, ripple {m['ripple']:.3g} V"
        said += "" if r["settled"] else "; it has not settled yet, simulate longer"
    warnings = [x["text"] for x in r["rules"]]
    return said + "".join(f"; {w}" for w in warnings[:3]) + "; simulated, not measured"


def _board_text(r: dict[str, Any]) -> str:
    w, h = r["size_mm"]
    return (
        f"{w:g} x {h:g} mm board with {r['parts']} parts, {len(r['nets'])} nets, two layers, "
        f"{r['vias']} vias, {r['track_mm']:.0f} mm of traces; the finished Gerber and drill files "
        "were read again and checked; nothing was made"
        + (f"; not connected: {', '.join(r['missing'])}" if r["missing"] else "")
    )


def _firmware_text(r: dict[str, Any]) -> str:
    said = (
        f"program for {r['chip']}: {r['flash']} bytes, longest step {r['step_us']:.0f} µs "
        f"({r['load']:.0%} of the time)"
    )
    if r["mode"] != "monitor":
        said += (
            f"; the machine stands at {r['end']:.4g} after the disturbance, target {r['target']:g}"
        )
    return said + "; compiled and run on a simulated chip, not on hardware"


async def _circuit(a: CircuitArgs, ctx: ToolContext) -> Out:
    spec = a.model_dump(exclude_none=True)
    return await _run_cad(ctx, CIRCUIT, "circuit.run", {"circuit": spec}, "standard", _circuit_text)


async def _board(a: BoardArgs, ctx: ToolContext) -> Out:
    spec = a.model_dump(exclude_none=True)
    return await _run_cad(ctx, BOARD, "circuit.board", {"board": spec}, "standard", _board_text)


async def _firmware(a: FirmwareArgs, ctx: ToolContext) -> Out:
    spec = {"firmware": a.model_dump()}
    return await _run_cad(ctx, FIRMWARE, "firmware.build", spec, "standard", _firmware_text)


def _assembly_spec(a: AssemblyArgs) -> dict[str, Any]:
    if (a.assembly is None) == (a.template is None):
        raise ToolError("invalid_input", "give exactly one of 'assembly' or 'template'", status=422)
    if a.assembly is not None:
        return a.assembly
    assert a.template is not None
    try:
        return TEMPLATES[a.template](**a.params)
    except TypeError as exc:
        raise ToolError("invalid_input", f"template parameters: {exc}", status=422) from exc


async def _assembly(a: AssemblyArgs, ctx: ToolContext) -> Out:
    spec = _assembly_spec(a)
    out = await _run_cad(
        ctx,
        CAD_ASSEMBLY,
        "cad.assembly",
        {"assembly": spec, "sweep_samples": a.sweep_samples},
        a.profile,
    )
    if a.template:
        out.data["template"] = {"name": a.template, "params": dict(a.params)}
    return out


def _fea_text(r: dict[str, Any]) -> str:
    mesh = r.get("mesh") or {}
    parts = [f"{r.get('analysis')} analysis of {r.get('name')}"]
    if r.get("analysis") == "modal":
        f = r.get("frequencies_hz") or []
        parts.append("frequencies " + ", ".join(f"{x:.4g}" for x in f[:6]) + " Hz")
    else:
        parts.append(f"max displacement {r.get('max_displacement_mm', 0):.4g} mm")
        parts.append(
            f"peak von Mises {r.get('max_von_mises_away_from_supports_mpa', 0):.4g} MPa "
            "away from supports"
            + (
                f" ({r.get('max_von_mises_mpa', 0):.4g} MPa at a support, likely a singularity)"
                if r.get("max_von_mises_at_support")
                else ""
            )
        )
        sf = r.get("safety_factor_yield")
        if sf:
            parts.append(f"safety factor on yield {sf:.3g}")
    ref = r.get("reference")
    if ref:
        parts.append(
            f"{ref.get('basis', 'closed form')} {ref['expected']:.5g} "
            f"vs computed {ref['computed']:.5g} "
            f"({ref['difference_pct']:+.2f} %)"
        )
    parts.append(f"{mesh.get('nodes', 0)} nodes, C3D10")
    return "; ".join(parts)


async def _fea(a: FeaArgs, ctx: ToolContext) -> Out:
    from vector.forge.fea_spec import FeaSpec

    spec = a.model_dump(exclude={"profile"}, exclude_none=True)
    try:
        FeaSpec.model_validate(spec)
    except ValueError as exc:
        raise ToolError("invalid_input", f"FEA specification: {exc}"[:1500], status=422) from exc
    return await _run_cad(ctx, FEA, "fea.solve", {"fea": spec}, a.profile, _fea_text)


def _opt_text(r: dict[str, Any]) -> str:
    obj = r.get("objective") or {}
    kind = r.get("kind")
    if kind == "truss":
        head = f"truss sizing ({r.get('benchmark') or 'custom truss'})"
    elif kind == "topology":
        head = (
            f"topology optimization ({r.get('problem')}), material fraction "
            f"{r.get('volume_fraction', 0):.3f}, {r.get('iterations')} iterations"
        )
    else:
        head = (
            f"FEA sizing of the {r.get('template')} {r.get('variable')} for "
            f"{r.get('quantity')} ≤ {r.get('limit')}, {len(r.get('runs') or [])} FEA runs"
        )
    parts = [head, f"{obj.get('name')} {obj.get('value', 0):.6g}"]
    ref = r.get("reference")
    if ref:
        parts.append(
            f"reference {ref['expected']:.6g} vs computed {ref['computed']:.6g} "
            f"({ref['difference_pct']:+.2f} %)"
        )
    return "; ".join(parts)


async def _optimize(a: OptimizeArgs, ctx: ToolContext) -> Out:
    from vector.forge.opt_spec import OptSpec

    spec = a.model_dump(exclude={"profile"}, exclude_none=True)
    try:
        OptSpec.model_validate(spec)
    except ValueError as exc:
        raise ToolError(
            "invalid_input", f"optimization specification: {exc}"[:1500], status=422
        ) from exc
    return await _run_cad(ctx, OPTIMIZE, "opt.solve", {"opt": spec}, a.profile, _opt_text)


def _multibody_text(r: dict[str, Any]) -> str:
    parts = [str(r.get("title") or "multibody")]
    bench = r.get("benchmark")
    if bench == "pendulum":
        for run in r.get("runs") or []:
            parts.append(
                f"{run['amplitude_deg']:g}°: period {run['period_s']:.6f} s vs exact "
                f"{run['exact_period_s']:.6f} s (small-angle 2π√(L/g) "
                f"{run['small_angle_period_s']:.6f} s)"
            )
    elif bench == "double_pendulum":
        sens = r.get("sensitivity") or {}
        drift = r.get("energy_drift_rel") or {}
        parts.append(f"energy drift {drift.get('mujoco', 0):.2e} (relative)")
        parts.append(f"max deviation from SciPy {r.get('short_horizon_max_dev_rad', 0):.2e} rad")
        lyap = sens.get("lyapunov_estimate_per_s")
        parts.append(
            f"{sens.get('regime')}"
            + (f", Lyapunov estimate {lyap:.3g} /s" if isinstance(lyap, float) else "")
        )
    elif bench == "slider_crank":
        parts.append(
            f"max piston position error {r.get('max_position_error_m', 0) * 1e3:.3g} mm over "
            f"{r.get('revolutions', 0):.2f} revolutions"
        )
    elif bench == "arm_statics" or r.get("holding_torques"):
        ref = r.get("reference") or {}
        if ref:
            parts.append(
                f"{ref.get('quantity')}: MuJoCo {ref.get('computed', 0):.6g} vs hand "
                f"{ref.get('expected', 0):.6g}"
            )
        for k, v in (r.get("holding_torques") or {}).items():
            parts.append(f"{k} {v:.4g}")
    elif r.get("analysis") == "export":
        parts.append(
            f"{r.get('dof')} DOF, {r.get('bodies')} bodies, {r.get('actuators')} actuators, "
            f"{r.get('mass_kg', 0):.4g} kg"
        )
    else:
        fq = r.get("final_q") or {}
        parts.append(
            f"{r.get('samples')} samples over {r.get('duration_s', 0):.3g} s; final "
            + ", ".join(f"{k} {v:.4g}" for k, v in fq.items())
        )
        if r.get("evidence"):
            parts.append(str(r["evidence"]))
    return "; ".join(parts)


async def _multibody(a: MultibodyArgs, ctx: ToolContext) -> Out:
    from vector.forge.multibody import MultibodySpec

    spec = a.model_dump(exclude={"profile"}, exclude_none=True)
    try:
        MultibodySpec.model_validate(spec)
    except ValueError as exc:
        raise ToolError(
            "invalid_input", f"multibody specification: {exc}"[:1500], status=422
        ) from exc
    return await _run_cad(
        ctx, MULTIBODY, "multibody.run", {"multibody": spec}, a.profile, _multibody_text
    )


async def _save(a: SaveArgs, ctx: ToolContext) -> Out:
    svc = _forge(ctx)
    src = svc.artifacts.path(a.job, a.name)
    if src is None:
        raise ToolError("not_found", f"no artifact {a.job}/{a.name}", status=404)
    if src.stat().st_size > MAX_SAVE_BYTES:
        raise ToolError("limit_exceeded", "artifact too large to save", status=413)
    ws = _ws(ctx)
    data = src.read_bytes()
    real, _prev = ws.write_atomic(a.path, data, mode="create", expected_sha256=None)
    f = {"path": ws.relative(real), "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    return ForgeOut(
        tool=SAVE, verdict="data", data={"saved": f}, files=[f], text=f"saved {f['path']}"
    )


# ---- scopes, health, registration ----------------------------------------------------------


def _compute_scope(tool_id: str) -> Callable[[Any, ToolContext], list[tuple[str, str | None]]]:
    return lambda args, ctx: [(CAPABILITY, tool_id)]


def _save_scope(a: SaveArgs, ctx: ToolContext) -> list[tuple[str, str | None]]:
    if not a.path.lower().endswith(_SAVE_SUFFIXES):
        raise ToolError(
            "unsupported_file_type",
            f"saved artifacts must end with one of {', '.join(_SAVE_SUFFIXES)}",
            status=422,
        )
    if posixpath.splitext(a.path.lower())[1] != posixpath.splitext(a.name.lower())[1]:
        raise ToolError("invalid_input", "the target must keep the artifact's suffix", status=422)
    return [(CAPABILITY, SAVE), ("fs.write", _target(_ws(ctx), a.path))]


def _sources(args: Any, out: Any) -> tuple[str, str, str | None, list[str]]:
    digest = out.artifacts[0].get("sha256") if getattr(out, "artifacts", None) else None
    return ("tool", f"forge:{out.tool}", digest, [getattr(out, "text", "")])


def _data_health(ctx: ToolContext) -> tuple[str, list[str]]:
    return "available", []


def _cad_health(ctx: ToolContext) -> tuple[str, list[str]]:
    svc = ctx.forge
    if svc is None:
        return "unavailable", ["the forge is not configured"]
    if not svc.cad_available:
        return "unavailable", ["CadQuery/OpenCascade not installed (backend 'forge' extra)"]
    return "available", []


def _slice_health(ctx: ToolContext) -> tuple[str, list[str]]:
    status, notes = _cad_health(ctx)
    if status == "available" and shutil.which("prusa-slicer") is None:
        return "unavailable", ["PrusaSlicer not installed (system package prusa-slicer)"]
    return status, notes


def _needs(*programs: tuple[str, str]) -> Callable[[ToolContext], tuple[str, list[str]]]:
    def health(ctx: ToolContext) -> tuple[str, list[str]]:
        if ctx.forge is None:
            return "unavailable", ["the forge is not configured"]
        if importlib.util.find_spec("numpy") is None:
            return "unavailable", ["numpy not installed (backend 'forge' extra)"]
        gone = [f"{p} not installed (system package {k})" for p, k in programs if not _there(p)]
        return ("unavailable", gone) if gone else ("available", [])

    return health


def _there(program: str) -> bool:
    if program.startswith("lib"):
        return ctypes.util.find_library(program[3:]) is not None
    return shutil.which(program) is not None


def _fea_health(ctx: ToolContext) -> tuple[str, list[str]]:
    status, notes = _cad_health(ctx)
    if status != "available":
        return status, notes
    if importlib.util.find_spec("gmsh") is None:
        return "unavailable", ["gmsh not installed (backend 'forge' extra)"]
    if shutil.which("ccx") is None:
        return "unavailable", ["CalculiX (ccx) not installed (system package calculix-ccx)"]
    return "available", []


def _opt_health(ctx: ToolContext) -> tuple[str, list[str]]:
    svc = ctx.forge
    if svc is None or svc.runner is None:
        return "unavailable", ["the forge worker is not configured"]
    if importlib.util.find_spec("scipy") is None:
        return "unavailable", ["SciPy not installed (backend 'numerical' extra)"]
    return "available", []


def _multibody_health(ctx: ToolContext) -> tuple[str, list[str]]:
    svc = ctx.forge
    if svc is None or svc.runner is None:
        return "unavailable", ["the forge worker is not configured"]
    if importlib.util.find_spec("mujoco") is None:
        return "unavailable", ["MuJoCo not installed (backend 'forge' extra)"]
    return "available", []


def _render_health(ctx: ToolContext) -> tuple[str, list[str]]:
    status, notes = _cad_health(ctx)
    if status != "available":
        return status, notes
    from vector.forge.worker import blender_python

    if blender_python() is None:
        return "unavailable", ["Blender (bpy) not installed: run scripts/setup-blender.sh"]
    if shutil.which("ffmpeg") is None:
        return "degraded", ["ffmpeg missing: stills work, turntable MP4s do not"]
    return "available", []


def _save_health(ctx: ToolContext) -> tuple[str, list[str]]:
    if ctx.forge is None or ctx.workspace is None:
        return "unavailable", ["the forge or the workspace is not configured"]
    return "available", []


_DOC = (
    " Runs in the isolated forge worker (no network; writes only in its job directory; solver "
    "processes from an allowlist only; time, CPU and memory limits). Every result names the "
    "engine and version and lists its independent checks (mesh volume vs exact B-rep volume, "
    "closed mesh, B-rep validity, STEP round trip; for assemblies also interference at sampled "
    "joint poses). 'verified' means every check passed."
)


_FEA_DOC = (
    " Runs in the isolated forge worker; CalculiX runs as an allowlisted solver with its own "
    "time limit. Peak stresses at supports are usually singular, so the result also gives the "
    "peak away from supports (used for the safety factor). 'verified' means every check "
    "passed; for a part without a closed-form reference the evidence is numerical only "
    "(mesh volume, equilibrium, convergence) and the result says so."
)


_OPT_DOC = (
    " Runs in the isolated forge worker (FEA sizing starts CalculiX as an allowlisted solver "
    "with its own time limit). 'verified' means every check passed: for trusses the KKT "
    "optimality conditions, constraints and equilibrium; for topology the volume, "
    "convergence and a finite-difference check of the sensitivities; for FEA sizing the "
    "limit, the FEA run's own checks and, for the cantilever deflection, the Timoshenko "
    "closed form. Benchmarks are compared with published or closed-form optima."
)


_MB_DOC = (
    " Runs in the isolated forge worker; the model is always built from the validated spec "
    "(never MJCF from a request). 'verified' means every check passed: benchmarks are compared "
    "with independent references (closed-form periods, a SciPy integration of the Lagrangian "
    "equations, closed-form slider-crank kinematics, hand statics); a custom model has "
    "numerical evidence only (finite results; energy conservation when it is conservative) "
    "and the result says so. Hinge angles are in degrees, everything else SI."
)


_Def = tuple[str, str, str, type[Args], Handler, Any, tuple[str, ...], int, str, Any, float]


def forge_tools() -> list[Tool]:
    limits = Limits(max_input_bytes=1_000_000, max_output_bytes=4_000_000)
    defs: list[_Def] = [
        (MATERIALS, "Forge Materials",
         "Engineering materials database (metals, polymers, composites, fibres, elastomers, "
         "adhesives, soft matter): look up typical properties with units and cited sources, "
         "list by category, or screen by property limits and rank by an Ashby performance "
         "index (stiff/strong light tie, beam, panel; strong cheap beam; spring; heat spreader).",
         MaterialsArgs, _materials, _compute_scope(MATERIALS), (CAPABILITY,), 0, "compute",
         _data_health, 10.0),
        (BODY, "Forge Body Model",
         "Generic adult human body model (not any person; not medical advice): segment "
         "lengths, masses, centres of mass and inertia scaled from stature and mass "
         "(Dempster/Winter, Drillis & Contini), typical joint ranges of motion (AAOS), a "
         "sagittal posture with whole-body centre of mass and range warnings, the arm's reach "
         "envelope, and the static shoulder moment of a held load.",
         BodyArgs, _body, _compute_scope(BODY), (CAPABILITY,), 0, "compute", _data_health,
         10.0),
        (CAD_PART, "Forge CAD Part",
         "Parametric B-rep part (CadQuery/OpenCascade): box, cylinder, sphere, extrude, revolve, "
         "loft, sweep (polyline or helix), fillet, chamfer, shell, holes (counterbore), linear "
         "and polar patterns, booleans, transforms; material from the database; exact mass "
         "properties; STEP/STL/3MF artifacts.",
         PartArgs, _part, _compute_scope(CAD_PART), (CAPABILITY,), 0, "compute", _cad_health,
         150.0),
        (CAD_ASSEMBLY, "Forge CAD Assembly",
         "Assembly of parametric parts with fixed, revolute and prismatic joints (explicit spec "
         "or a generic template: two_bar_linkage, robot_arm); assembly mass and inertia, "
         "interference checks at check poses and over sampled joint ranges, assembly STEP.",
         AssemblyArgs, _assembly, _compute_scope(CAD_ASSEMBLY), (CAPABILITY,), 0, "compute",
         _cad_health, 150.0),
        (DRAWING, "Forge Drawing",
         "Workshop drawing of one part (same part specification as forge.cad_part): three views "
         "in first-angle projection with hidden lines from the solid, overall sizes, table of "
         "holes and slots with positions, ISO 2768-1 general tolerances, ISO 286 hole fits "
         "(fits: nominal diameter to H6-H9), title block with mass; SVG and DXF.",
         DrawingArgs, _drawing, _compute_scope(DRAWING), (CAPABILITY,), 0, "compute",
         _cad_health, 150.0),
        (MAKE, "Forge Manufacture Check",
         "Can a part be milled or printed, and roughly at what cost: walls, sharp inner corners, "
         "cutter radius, deep holes, overhangs measured on the solid, with a remedy for each "
         "problem; clampings, block, time and cost for a quantity. "
         "Tool paths: forge.mill, forge.slice.",
         MakeArgs, _make, _compute_scope(MAKE), (CAPABILITY,), 0, "compute", _cad_health, 150.0),
        (SLICE, "Forge Slicer",
         "Layers and G-code of one part for a filament printer (PrusaSlicer): plastic, layer, "
         "nozzle, walls, infill, supports, brim, side up; printing time and weight of plastic. "
         "The finished file is read again and its outlines are compared with sections of the "
         "solid. Starts no printer.",
         SliceArgs, _slice, _compute_scope(SLICE), (CAPABILITY,), 0, "compute", _slice_health,
         150.0),
        (MILL, "Forge Milling Paths",
         "Tool paths and G-code of one part for a three-axis mill, one clamping, flat end mill "
         "and drills: levels, speeds, feed, time. The finished file is simulated on a height map "
         "and compared with the part: cut too deep, material left, rapid moves through "
         "material, overhangs. Starts no machine.",
         MillArgs, _mill, _compute_scope(MILL), (CAPABILITY,), 0, "compute", _cad_health, 150.0),
        (CIRCUIT, "Circuit Simulation",
         "Simulates a circuit given as text, one part per line (ngspice): over time, frequency "
         "response or direct current. Lines: 'R1 a b 1k', 'C1 a b 100n', 'L1 a b 10u', "
         "'V1 plus minus 12' or '... sine 1 1k' / 'pulse 0 5 20k 0.5' / 'step 0 5 1m', "
         "'D1 anode cathode 1N4148', 'Q1 collector base emitter 2N3904', "
         "'M1 drain gate source nmos_logic', 'S1 a b 100k 0.42' (ideal switch: Hz, duty), "
         "'U1 out plus minus opamp'; node 0 is ground. Checks the wiring, repeats the run finer, "
         "compares linear circuits with a second solver, balances the power, and holds every part "
         "against its limits.",
         CircuitArgs, _circuit, _compute_scope(CIRCUIT), (CAPABILITY,), 0, "compute",
         _needs(("ngspice", "ngspice")), 150.0),
        (BOARD, "Circuit Board",
         "Lays out a two-layer board for a circuit (same text as forge.circuit): footprints, "
         "placement, traces as wide as the simulated currents need, ground area, Gerber and "
         "drill files, parts list. The finished files are read again and checked: nets in one "
         "piece, shorts, distances, edge, rings, warming of the traces. Orders nothing.",
         BoardArgs, _board, _compute_scope(BOARD), (CAPABILITY,), 0, "compute",
         _needs(("ngspice", "ngspice")), 150.0),
        (FIRMWARE, "Firmware For A Controller",
         "Writes a C program for an ATmega328P (PID, on/off switch with a band, or readings only) "
         "with sensor check, watchdog and serial frames, compiles it, and runs the machine code on "
         "a simulated chip against a first-order machine: timing, output compared with a "
         "reference, broken sensor, target held. Flashes no device.",
         FirmwareArgs, _firmware, _compute_scope(FIRMWARE), (CAPABILITY,), 0, "compute",
         _needs(("avr-gcc", "gcc-avr"), ("libsimavr", "libsimavr2")), 150.0),
        (FEA, "Forge 3D FEA",
         "3D finite-element analysis (gmsh second-order tetrahedra, CalculiX): linear static "
         "(displacement, von Mises stress, reactions, safety factor on yield) or modal "
         "(natural frequencies and mode shapes) of a part spec or a textbook benchmark "
         "(cantilever, plate_with_hole, nafems_le1) or the desktop arm link with fillets and "
         "holes (arm6_upper_arm, three-mesh convergence); supports and loads (force, pressure) on "
         "faces chosen by CadQuery selectors ('A then B' filters A by B); material from the "
         "database. Checks: mesh volume, equilibrium, mesh convergence, closed-form or NAFEMS "
         "reference (benchmarks).",
         FeaArgs, _fea, _compute_scope(FEA), (CAPABILITY,), 0, "compute", _fea_health, 150.0),
        (OPTIMIZE, "Forge Structural Optimization",
         "Structural optimization: minimum-weight truss sizing under stress and displacement "
         "limits (custom 2D truss or the three_bar, ten_bar, ten_bar_stress benchmarks; SLSQP, "
         "several load cases); 2D minimum-compliance topology optimization (SIMP with density "
         "filter and Heaviside projection; mbb, cantilever, tie_bar); and sizing one cantilever "
         "dimension "
         "so a 3D FEA result meets a limit (gmsh + CalculiX runs).",
         OptimizeArgs, _optimize, _compute_scope(OPTIMIZE), (CAPABILITY,), 0, "compute",
         _opt_health, 150.0),
        (MULTIBODY, "Forge Multibody Dynamics",
         "Multibody dynamics with MuJoCo: textbook benchmarks with independent references "
         "(pendulum period vs 2π√(L/g) and the elliptic-integral period; double pendulum energy "
         "conservation and short-horizon match, chaotic; slider-crank vs closed-form "
         "kinematics; robot-arm holding torques vs hand statics), a custom model spec (bodies, "
         "hinge/slide joints with limits, geoms, inertia, motors and position/velocity servos, "
         "loop closures; keyframed controls) or a CAD assembly (robot_arm, two_bar_linkage or a "
         "spec) exported with its CAD masses; simulate, gravity statics or export (MJCF and "
         "the model spec the digital twin loads).",
         MultibodyArgs, _multibody, _compute_scope(MULTIBODY), (CAPABILITY,), 0, "compute",
         _multibody_health, 150.0),
        (DESIGN, "Forge Detailed Design",
         "Detailed generic designs and the components library. build: real CadQuery geometry with "
         "library parts of the desktop 6-axis robot arm (arm6: link lengths, base diameter, arm "
         "width, fillet, plate size, finish), a domed equipment enclosure (enclosure) with 24 "
         "curved panels that 12 servos open through linkages (radius, dome height, gap, thickness, "
         "opening angles, finish), or a four-legged inspection machine (walker) with 12 servos, "
         "spring struts and layered covers (leg lengths, body length and width, plate gap, spring "
         "coils, finish); returns joints with limits, assembly tree, BOM, mass, a GLB for the "
         "studio (STEP on request); added: library parts mated to a face or a circular edge. "
         "library: search the 74 parametric parts (servos, steppers, bearings, fasteners, "
         "boards, displays, cells) with datasheet dimensions. part: one component. "
         "motion: collisions along the ready-made motion.",
         DesignArgs, _design, _compute_scope(DESIGN), (CAPABILITY,), 0, "compute", _cad_health,
         300.0),
        (RENDER, "Forge Photoreal Render",
         "Offline photoreal render of a detailed design with Blender Cycles on the CPU: studio "
         "lights, seamless backdrop, physically based materials, depth of field, denoising; "
         "a 1920x1080 still or a turntable MP4. Takes up to 5 minutes and uses every core.",
         RenderArgs, _render, lambda a, c: [(RENDER_CAPABILITY, RENDER)], (RENDER_CAPABILITY,),
         1, "compute", _render_health, 300.0),
        (SAVE, "Forge Save Artifact",
         "Copy a forge artifact (STEP, STL, 3MF, JSON, CSV, report) into the workspace as a new "
         "file (fs.write on the target; never overwrites).",
         SaveArgs, _save, _save_scope, (CAPABILITY, "fs.write"), 1, "local_write",
         _save_health, 20.0),
    ]  # fmt: skip
    tools: list[Tool] = []
    for tid, name, desc, a_model, handler, scopes, caps, risk, side, health, timeout in defs:
        d = define(
            id=tid,
            name=name,
            description=desc,
            category="forge",
            input_model=a_model,
            output_model=ForgeOut,
            capabilities=caps,
            risk=risk,
            side_effect=side,
            status="implemented",
            timeout_s=timeout,
            limits=limits,
            idempotent=side != "local_write",
            documentation=desc
            + {
                CAD_PART: _DOC,
                CAD_ASSEMBLY: _DOC,
                FEA: _FEA_DOC,
                OPTIMIZE: _OPT_DOC,
                MULTIBODY: _MB_DOC,
            }.get(tid, ""),
            # 0.2.0: the heavy profile was removed from the CAD tools (stored definitions differ)
            version=_VERSIONS.get(tid, "0.1.0"),
        )
        tools.append(Tool(d, a_model, ForgeOut, handler, scopes, _sources, health))
    return tools
