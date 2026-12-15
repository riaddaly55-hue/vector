"""Geometry REST routes (token required; the token holder is the owner).

Every action that creates or changes a geometry model, checks it, exports it or synchronises
it with its design goes through the tool service, so Guardian decides it
(``geometry.analysis``). Reading a stored model, its versions, its status and its report reads
the store. The glTF document is served only for an export that Guardian allowed: it is
regenerated from the stored specification and must match the SHA-256 that export recorded.
Deleting a model and adding a memory reference are explicit, audited owner actions.

``/geometry/cad/*`` runs the mesh CAD tools (booleans, extrude, revolve, mass properties, STL /
OBJ / glTF export into the workspace, STL import, the parametric plate workflow) through the
same tool service: export and plate exports need Guardian's ``fs.write`` on each target, STL
import ``fs.read`` on the file.
"""

from __future__ import annotations

import json
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel, Field

from vector.api.data import Ctx
from vector.geometry import TOOL_IDS, cad, csg, export, meshio, spec
from vector.geometry import project as g_project
from vector.geometry.report import TITLES
from vector.tools import GeometryService, ToolError
from vector.tools import geometry_cad as g_cad
from vector.tools.geometry import (
    CHECK,
    CREATE,
    EXPORT,
    MAX_CALLS,
    NOT_MANUFACTURING,
    SYNC,
    UPDATE,
    CheckArgs,
    CreateArgs,
    ExportArgs,
    SyncArgs,
    UpdateArgs,
    overview,
)

ACTOR = "user:owner"


class UpdateBody(UpdateArgs):
    geometry_id: str | None = None  # type: ignore[assignment]  # taken from the path


class CheckBody(CheckArgs):
    geometry_id: str | None = None  # type: ignore[assignment]


class ExportBody(ExportArgs):
    geometry_id: str | None = None  # type: ignore[assignment]


class SyncBody(SyncArgs):
    geometry_id: str | None = None  # type: ignore[assignment]


class MemoryBody(BaseModel):
    project_id: str = Field(min_length=1, max_length=64)


def geometry(c: Any) -> GeometryService:
    svc: GeometryService | None = c.tools.base.geometry
    if svc is None:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "geometry_unavailable",
                "message": "the geometry engine is not configured",
            },
        )
    return svc


def _brief(r: Any) -> dict[str, Any]:
    return {
        "geometry_id": r.id,
        "name": r.name,
        "status": r.status,
        "design_id": r.design_id,
        "design_version": r.design_version,
        "concept_id": r.concept_id,
        "spec_version": r.spec_version,
        "spec_digest": r.spec_digest,
        "actor": r.actor,
        "created_at": r.created_at.isoformat(),
        "updated_at": r.updated_at.isoformat(),
    }


def build_router(api_prefix: str, deps: list[Any]) -> APIRouter:
    router = APIRouter(prefix=f"{api_prefix}/geometry", dependencies=deps)

    def enabled(c: Any) -> None:
        if not c.settings.tools_enabled:
            raise HTTPException(
                status_code=403,
                detail={"code": "tools_disabled", "message": "tools are disabled in this profile"},
            )

    async def run(c: Any, tool_id: str, args: dict[str, Any]) -> dict[str, Any]:
        enabled(c)
        geometry(c)
        try:
            rec = await c.tools.submit(tool_id, args, actor=ACTOR, origin={"api": "geometry"})
        except ToolError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.to_dict()) from exc
        c.guardian.audit.append(ACTOR, f"{tool_id}.request", rec.status, {"execution_id": rec.id})
        return {
            "execution": {
                "id": rec.id,
                "status": rec.status,
                "approval_id": rec.approval_id,
                "error": rec.error or None,
            },
            "output": (rec.result or {}).get("output"),
        }

    def row(c: Any, geometry_id: str) -> Any:
        r = geometry(c).get(geometry_id)
        if r is None:
            raise HTTPException(
                status_code=404, detail={"code": "not_found", "message": "no such geometry model"}
            )
        return r

    def body(b: Any, geometry_id: str) -> dict[str, Any]:
        data: dict[str, Any] = b.model_dump(mode="json", exclude_none=True)
        data["geometry_id"] = geometry_id
        return data

    def fail(exc: ToolError) -> HTTPException:
        return HTTPException(status_code=exc.status, detail=exc.to_dict())

    @router.get("/capabilities")
    def capabilities(c: Ctx) -> dict[str, Any]:
        return {
            "tools": list(TOOL_IDS),
            "schema": spec.SCHEMA,
            "primitives": list(spec.REQUIRED),
            "lifecycle": list(g_project.STATES),
            "conventions": {
                "axes": "right-handed, Z up",
                "internal_unit": "m",
                "rotation": "degrees about the parent's X, then Y, then Z (R = Rz·Ry·Rx)",
                "primitives": "centred on their local origin; cylinders, cones and extrusions "
                "along local Z",
                "export": "glTF 2.0, metres, Y up (one root node rotates -90° about X)",
            },
            "interference_outcomes": ["separated", "touching", "overlapping", "overlap_suspected"],
            "export_formats": ["gltf"],
            "not_supported": [
                "STEP",
                "IGES",
                "B-rep",
                "booleans",
                "fillets",
                "tolerances",
                "drawings",
                "mass properties beyond volume",
            ],
            "limits": {
                "parts": spec.MAX_PARTS,
                "assemblies": spec.MAX_ASSEMBLIES,
                "mates": spec.MAX_MATES,
                "rules": spec.MAX_RULES,
                "depth": spec.MAX_DEPTH,
                "triangles": export.MAX_TRIANGLES,
                "buffer_bytes": export.MAX_BUFFER_BYTES,
                "nested_calls_per_tool_call": MAX_CALLS,
            },
            "report_sections": len(TITLES),
            "available_engines": sorted(geometry(c).available()),
            "note": NOT_MANUFACTURING,
        }

    @router.post("/models", status_code=201)
    async def create(c: Ctx, b: CreateArgs) -> dict[str, Any]:
        return await run(c, CREATE, b.model_dump(mode="json", exclude_none=True, by_alias=True))

    @router.get("/models")
    def list_(
        c: Ctx,
        design_id: str | None = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict[str, Any]:
        items = geometry(c).list(design_id=design_id, limit=limit, offset=offset)
        return {"items": [_brief(r) for r in items]}

    @router.get("/models/{geometry_id}")
    def get(c: Ctx, geometry_id: str) -> dict[str, Any]:
        r = row(c, geometry_id)
        return {**_brief(r), "overview": overview(r), "state": r.state}

    @router.delete("/models/{geometry_id}", status_code=204, response_model=None)
    def delete(c: Ctx, geometry_id: str) -> None:
        enabled(c)
        try:
            geometry(c).delete(geometry_id, actor=ACTOR)
        except ToolError as exc:
            raise fail(exc) from exc
        c.guardian.audit.append(ACTOR, "geometry.delete", "ok", {"geometry_id": geometry_id})

    @router.get("/models/{geometry_id}/versions")
    def versions(c: Ctx, geometry_id: str) -> dict[str, Any]:
        row(c, geometry_id)
        return {
            "items": [
                {
                    "spec_version": v.spec_version,
                    "spec_digest": v.spec_digest,
                    "actor": v.actor,
                    "reason": v.reason,
                    "spec": v.spec,
                    "created_at": v.created_at.isoformat(),
                }
                for v in geometry(c).versions(geometry_id)
            ]
        }

    @router.get("/models/{geometry_id}/status")
    def status(c: Ctx, geometry_id: str) -> dict[str, Any]:
        row(c, geometry_id)
        return geometry(c).status(geometry_id)

    @router.post("/models/{geometry_id}/update")
    async def update(c: Ctx, geometry_id: str, b: UpdateBody) -> dict[str, Any]:
        row(c, geometry_id)
        return await run(c, UPDATE, body(b, geometry_id))

    @router.post("/models/{geometry_id}/check")
    async def check(c: Ctx, geometry_id: str, b: CheckBody) -> dict[str, Any]:
        row(c, geometry_id)
        return await run(c, CHECK, body(b, geometry_id))

    @router.post("/models/{geometry_id}/export")
    async def export_(c: Ctx, geometry_id: str, b: ExportBody) -> dict[str, Any]:
        row(c, geometry_id)
        return await run(c, EXPORT, body(b, geometry_id))

    @router.get("/models/{geometry_id}/export.gltf", response_model=None)
    def download(c: Ctx, geometry_id: str) -> Response:
        row(c, geometry_id)
        try:
            doc, summary = geometry(c).document(geometry_id)
        except ToolError as exc:
            raise fail(exc) from exc
        return Response(
            json.dumps(doc, sort_keys=True, separators=(",", ":")),
            media_type="model/gltf+json",
            headers={
                "X-Content-SHA256": summary["sha256"],
                "Content-Disposition": f'attachment; filename="{geometry_id}.gltf"',
            },
        )

    @router.post("/models/{geometry_id}/sync")
    async def sync(c: Ctx, geometry_id: str, b: SyncBody) -> dict[str, Any]:
        row(c, geometry_id)
        return await run(c, SYNC, body(b, geometry_id))

    @router.post("/models/{geometry_id}/memory")
    def remember(c: Ctx, geometry_id: str, b: MemoryBody) -> dict[str, Any]:
        enabled(c)
        row(c, geometry_id)
        try:
            out = geometry(c).remember(geometry_id, project_id=b.project_id, actor=ACTOR)
        except ToolError as exc:
            raise fail(exc) from exc
        c.guardian.audit.append(ACTOR, "geometry.memory", "ok", {"geometry_id": geometry_id})
        return out

    @router.get("/models/{geometry_id}/report", response_model=None)
    def report(c: Ctx, geometry_id: str, format: Literal["json", "markdown"] = "markdown") -> Any:
        row(c, geometry_id)
        rep = geometry(c).report(geometry_id)
        if format == "markdown":
            return PlainTextResponse(rep["markdown"], media_type="text/markdown; charset=utf-8")
        return rep

    # ---- mesh CAD (vector.geometry.cad): every call is a Guardian-checked tool call ----------

    async def run_cad(c: Any, tool_id: str, b: Any) -> dict[str, Any]:
        enabled(c)
        args = b.model_dump(mode="json", exclude_none=True)
        try:
            rec = await c.tools.submit(tool_id, args, actor=ACTOR, origin={"api": "geometry.cad"})
        except ToolError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.to_dict()) from exc
        c.guardian.audit.append(ACTOR, f"{tool_id}.request", rec.status, {"execution_id": rec.id})
        return {
            "execution": {
                "id": rec.id,
                "status": rec.status,
                "approval_id": rec.approval_id,
                "error": rec.error or None,
            },
            "output": (rec.result or {}).get("output"),
        }

    @router.get("/cad/capabilities")
    def cad_capabilities(c: Ctx) -> dict[str, Any]:
        return {
            "tools": list(cad.CAD_TOOL_IDS),
            "representation": "closed triangle meshes (curves as chords), metres internally",
            "booleans": ["union", "difference", "intersection"],
            "solids": ["box", "cylinder", "sphere", "extrude", "revolve", "mesh", "boolean"],
            "profiles": ["rectangle (fillets)", "circle", "slot", "polygon", "line/arc loop"],
            "export_formats": list(meshio.FORMATS),
            "import_formats": ["stl_binary", "stl_ascii"],
            "validation": [
                "watertight",
                "consistently oriented",
                "outward",
                "manifold vertices",
                "degenerate triangles",
                "shells and genus",
            ],
            "not_supported": [
                "B-rep / exact surfaces",
                "STEP / IGES",
                "edge fillets and chamfers on solids",
                "self-intersection test",
                "tolerances",
            ],
            "limits": {
                "expression_nodes": cad.MAX_NODES,
                "expression_depth": cad.MAX_DEPTH,
                "inline_vertices": cad.MAX_INLINE_VERTICES,
                "boolean_polygons": csg.MAX_POLYGONS,
                "import_bytes": meshio.MAX_IMPORT_BYTES,
                "import_triangles": meshio.MAX_IMPORT_TRIANGLES,
            },
            "note": cad.NOT_MANUFACTURING,
        }

    @router.post("/cad/boolean")
    async def cad_boolean(c: Ctx, b: g_cad.BooleanArgs) -> dict[str, Any]:
        return await run_cad(c, g_cad.BOOLEAN, b)

    @router.post("/cad/extrude")
    async def cad_extrude(c: Ctx, b: g_cad.ExtrudeArgs) -> dict[str, Any]:
        return await run_cad(c, g_cad.EXTRUDE, b)

    @router.post("/cad/revolve")
    async def cad_revolve(c: Ctx, b: g_cad.RevolveArgs) -> dict[str, Any]:
        return await run_cad(c, g_cad.REVOLVE, b)

    @router.post("/cad/mass-properties")
    async def cad_mass(c: Ctx, b: g_cad.MassArgs) -> dict[str, Any]:
        return await run_cad(c, g_cad.MASS, b)

    @router.post("/cad/export")
    async def cad_export(c: Ctx, b: g_cad.ExportArgs) -> dict[str, Any]:
        return await run_cad(c, g_cad.EXPORT_MESH, b)

    @router.post("/cad/import-stl")
    async def cad_import(c: Ctx, b: g_cad.ImportArgs) -> dict[str, Any]:
        return await run_cad(c, g_cad.IMPORT_STL, b)

    @router.post("/cad/plate")
    async def cad_plate(c: Ctx, b: g_cad.PlateArgs) -> dict[str, Any]:
        return await run_cad(c, g_cad.PLATE, b)

    return router
