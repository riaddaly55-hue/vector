"""Spatial REST routes (WP-SPATIAL; token required; the token holder is the owner).

Every computation and every anchor write goes through the tool service, so Guardian decides it
(``spatial.compute`` R0, ``spatial.anchor_write`` R1). Listing anchors reads the store;
deleting one is an explicit, audited owner action. No route accepts an image: the browser
sends corner coordinates it extracted from a frame the user captured.

* ``GET /capabilities``
* ``POST /calibrate`` · ``/pose`` · ``/measure`` · ``/depth``
* ``GET /anchors`` · ``POST /anchors`` · ``POST /anchors/project`` · ``DELETE /anchors/{id}``
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from vector.api.data import Ctx
from vector.spatial import TOOL_IDS
from vector.spatial.anchors import AnchorStore
from vector.tools import ToolError
from vector.tools.spatial import (
    ANCHOR_CREATE,
    ANCHOR_PROJECT,
    CALIBRATE,
    DEPTH,
    MEASURE,
    POSE,
    AnchorCreateArgs,
    AnchorProjectArgs,
    CalibrateArgs,
    DepthArgs,
    MeasureArgs,
    PoseArgs,
)

ACTOR = "user:owner"


def anchor_store(c: Any) -> AnchorStore:
    return AnchorStore(c.db)


def build_router(api_prefix: str, deps: list[Any]) -> APIRouter:
    router = APIRouter(prefix=f"{api_prefix}/spatial", dependencies=deps)

    async def run(c: Any, tool_id: str, body: Any) -> dict[str, Any]:
        if not c.settings.tools_enabled:
            raise HTTPException(
                status_code=403,
                detail={"code": "tools_disabled", "message": "tools are disabled in this profile"},
            )
        args = body.model_dump(mode="json", exclude_none=True)
        try:
            rec = await c.tools.submit(tool_id, args, actor=ACTOR, origin={"api": "spatial"})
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

    @router.get("/capabilities")
    def capabilities(c: Ctx) -> dict[str, Any]:
        return {
            "tools": list(TOOL_IDS),
            "processing": "server computes geometry from corner coordinates; frames stay in "
            "the browser",
            "calibration": "Zhang (planar checkerboard), 2 radial distortion terms",
            "depth": "geometric estimates (known size, ground plane); no learned depth model",
            "tracking": "none: anchors live in a calibration target's frame, no tracker",
            "face_recognition": False,
        }

    @router.post("/calibrate")
    async def calibrate(body: CalibrateArgs, c: Ctx) -> dict[str, Any]:
        return await run(c, CALIBRATE, body)

    @router.post("/pose")
    async def pose(body: PoseArgs, c: Ctx) -> dict[str, Any]:
        return await run(c, POSE, body)

    @router.post("/measure")
    async def measure(body: MeasureArgs, c: Ctx) -> dict[str, Any]:
        return await run(c, MEASURE, body)

    @router.post("/depth")
    async def depth(body: DepthArgs, c: Ctx) -> dict[str, Any]:
        return await run(c, DEPTH, body)

    @router.post("/anchors")
    async def create_anchor(body: AnchorCreateArgs, c: Ctx) -> dict[str, Any]:
        return await run(c, ANCHOR_CREATE, body)

    @router.post("/anchors/project")
    async def project(body: AnchorProjectArgs, c: Ctx) -> dict[str, Any]:
        return await run(c, ANCHOR_PROJECT, body)

    @router.get("/anchors")
    def list_anchors(
        c: Ctx,
        frame: str | None = Query(default=None, max_length=72),
        limit: int = Query(default=200, ge=1, le=2000),
    ) -> dict[str, Any]:
        return {"items": [a.as_dict() for a in anchor_store(c).list(frame=frame, limit=limit)]}

    @router.delete("/anchors/{anchor_id}")
    def delete_anchor(anchor_id: str, c: Ctx) -> dict[str, Any]:
        ok = anchor_store(c).delete(anchor_id)
        c.guardian.audit.append(
            ACTOR, "spatial.anchor_delete", "ok" if ok else "unknown", {"id": anchor_id[:40]}
        )
        if not ok:
            raise HTTPException(404, {"code": "not_found", "message": "no such anchor"})
        return {"deleted": True}

    return router
