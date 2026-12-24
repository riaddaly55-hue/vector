"""Forge REST routes (token required; the token holder is the owner).

Every computation goes through the tool service, so Guardian decides it (``forge.compute``;
saving an artifact into the workspace also needs ``fs.write`` on the target). Artifacts are
served read-only from the artifact store: only files a Guardian-allowed forge job produced are
there, addressed by a job id and a validated file name.
"""

from __future__ import annotations

import importlib.util
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from vector.api.data import Ctx
from vector.api.free_text import guard_arguments
from vector.electronics.firmware import FirmwareSpec
from vector.electronics.spec import BoardSpec, CircuitSpec
from vector.forge import materials
from vector.forge.runner import MEDIA
from vector.tools import ToolError
from vector.tools.forge import (
    BOARD,
    BODY,
    CAD_ASSEMBLY,
    CAD_PART,
    CIRCUIT,
    DESIGN,
    DRAWING,
    FEA,
    FIRMWARE,
    MAKE,
    MATERIALS,
    MILL,
    MULTIBODY,
    OPTIMIZE,
    RENDER,
    SAVE,
    SLICE,
    TEMPLATES,
    AssemblyArgs,
    BodyArgs,
    DesignArgs,
    DrawingArgs,
    FeaArgs,
    ForgeService,
    MakeArgs,
    MaterialsArgs,
    MillArgs,
    MultibodyArgs,
    OptimizeArgs,
    PartArgs,
    RenderArgs,
    SaveArgs,
    SliceArgs,
)

ACTOR = "user:owner"
_INLINE = {".json", ".csv", ".md", ".svg"}


def build_router(api_prefix: str, deps: list[Any]) -> APIRouter:
    router = APIRouter(prefix=f"{api_prefix}/forge", dependencies=deps)

    def forge(c: Any) -> ForgeService:
        svc = getattr(getattr(c.tools, "base", None), "forge", None)
        if svc is None:
            raise HTTPException(
                status_code=503,
                detail={"code": "unavailable", "message": "the forge is not configured"},
            )
        out: ForgeService = svc
        return out

    async def run(c: Any, tool_id: str, args: dict[str, Any]) -> dict[str, Any]:
        if not c.settings.tools_enabled:
            raise HTTPException(
                status_code=403,
                detail={"code": "tools_disabled", "message": "tools are disabled in this profile"},
            )
        forge(c)
        await guard_arguments(c, args, tool_id)
        try:
            rec = await c.tools.submit(tool_id, args, actor=ACTOR, origin={"api": "forge"})
        except ToolError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.to_dict()) from exc
        return {
            "execution": {
                "id": rec.id,
                "status": rec.status,
                "approval_id": rec.approval_id,
                "error": rec.error or None,
            },
            "output": (rec.result or {}).get("output"),
        }

    @router.get("/status")
    def status(c: Ctx) -> dict[str, Any]:
        svc = forge(c)
        return {
            "cad_available": svc.cad_available,
            "fea_available": svc.fea_available,
            "opt_available": svc.runner is not None,
            "multibody_available": svc.runner is not None
            and importlib.util.find_spec("mujoco") is not None,
            "templates": sorted(TEMPLATES),
            "materials": len(materials.all_materials()),
            "indices": {k: v[4] for k, v in materials.INDICES.items()},
            "tools_enabled": bool(c.settings.tools_enabled),
        }

    @router.post("/materials")
    async def materials_route(body: MaterialsArgs, c: Ctx) -> dict[str, Any]:
        return await run(c, MATERIALS, body.model_dump(mode="json", exclude_none=True))

    @router.post("/body")
    async def body_route(body: BodyArgs, c: Ctx) -> dict[str, Any]:
        return await run(c, BODY, body.model_dump(mode="json", exclude_none=True))

    @router.post("/design")
    async def design_route(body: DesignArgs, c: Ctx) -> dict[str, Any]:
        return await run(c, DESIGN, body.model_dump())

    @router.post("/render")
    async def render_route(body: RenderArgs, c: Ctx) -> dict[str, Any]:
        return await run(c, RENDER, body.model_dump())

    @router.post("/warm")
    def warm_route(c: Ctx) -> dict[str, Any]:
        """Start the spare forge worker now (the studio calls this when it opens), when the
        ``forge_warm_worker`` setting is on. Runs no request data; isolation is unchanged."""
        svc = forge(c)
        if svc.runner is None or svc.runner.executor.warm_args is None:
            return {"warm": False}
        svc.runner.executor.warm()
        return {"warm": True}

    @router.get("/jobs/{job}")
    def background_job(job: str, c: Ctx) -> dict[str, Any]:
        entry = forge(c).background.get(job)
        if entry is None:
            raise HTTPException(
                status_code=404, detail={"code": "not_found", "message": "no such background job"}
            )
        return {"job": job, **entry}

    @router.post("/cad/part")
    async def part(body: PartArgs, c: Ctx) -> dict[str, Any]:
        return await run(c, CAD_PART, body.model_dump(mode="json"))

    @router.post("/cad/assembly")
    async def assembly(body: AssemblyArgs, c: Ctx) -> dict[str, Any]:
        return await run(c, CAD_ASSEMBLY, body.model_dump(mode="json", exclude_none=True))

    @router.post("/drawing")
    async def drawing(body: DrawingArgs, c: Ctx) -> dict[str, Any]:
        return await run(c, DRAWING, body.model_dump(mode="json"))

    @router.post("/make")
    async def make(body: MakeArgs, c: Ctx) -> dict[str, Any]:
        return await run(c, MAKE, body.model_dump(mode="json", exclude_none=True))

    @router.post("/slice")
    async def slice_route(body: SliceArgs, c: Ctx) -> dict[str, Any]:
        return await run(c, SLICE, body.model_dump(mode="json"))

    @router.post("/mill")
    async def mill_route(body: MillArgs, c: Ctx) -> dict[str, Any]:
        return await run(c, MILL, body.model_dump(mode="json", exclude_none=True))

    @router.post("/circuit")
    async def circuit(body: CircuitSpec, c: Ctx) -> dict[str, Any]:
        return await run(c, CIRCUIT, body.model_dump(mode="json", exclude_none=True))

    @router.post("/board")
    async def board(body: BoardSpec, c: Ctx) -> dict[str, Any]:
        return await run(c, BOARD, body.model_dump(mode="json", exclude_none=True))

    @router.post("/firmware")
    async def firmware(body: FirmwareSpec, c: Ctx) -> dict[str, Any]:
        return await run(c, FIRMWARE, body.model_dump(mode="json"))

    @router.post("/fea")
    async def fea(body: FeaArgs, c: Ctx) -> dict[str, Any]:
        return await run(c, FEA, body.model_dump(mode="json", exclude_none=True))

    @router.post("/optimize")
    async def optimize(body: OptimizeArgs, c: Ctx) -> dict[str, Any]:
        return await run(c, OPTIMIZE, body.model_dump(mode="json", exclude_none=True))

    @router.post("/multibody")
    async def multibody(body: MultibodyArgs, c: Ctx) -> dict[str, Any]:
        return await run(c, MULTIBODY, body.model_dump(mode="json", exclude_none=True))

    @router.post("/artifacts/save")
    async def save(body: SaveArgs, c: Ctx) -> dict[str, Any]:
        return await run(c, SAVE, body.model_dump(mode="json"))

    @router.get("/artifacts/{job}/{name}")
    def artifact(job: str, name: str, c: Ctx) -> FileResponse:
        p = forge(c).artifacts.path(job, name)
        if p is None:
            raise HTTPException(
                status_code=404, detail={"code": "not_found", "message": "no such artifact"}
            )
        suffix = p.suffix.lower()
        return FileResponse(
            p,
            media_type=MEDIA.get(suffix, "application/octet-stream"),
            filename=name,
            content_disposition_type="inline" if suffix in _INLINE else "attachment",
            headers={
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "sandbox; default-src 'none'",
                "Cache-Control": "private, max-age=60",
            },
        )

    return router
