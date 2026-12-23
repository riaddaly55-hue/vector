"""Sensor model REST routes (token required; the token holder is the owner).

``POST /sensors/{tool}`` runs ``sensor.{tool}`` through the tool service, so Guardian decides
it (``sensor.model``, R0). See docs/sensors.md.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import ValidationError

from vector.api.data import Ctx
from vector.tools import ToolError
from vector.tools.sensing import ARGS

ACTOR = "user:owner"


def build_router(api_prefix: str, deps: list[Any]) -> APIRouter:
    router = APIRouter(prefix=f"{api_prefix}/sensors", dependencies=deps)

    @router.post("/{tool}")
    async def run(tool: str, body: dict[str, Any], c: Ctx) -> dict[str, Any]:
        model = ARGS.get(tool)
        if model is None:
            raise HTTPException(
                status_code=404,
                detail={"code": "not_found", "message": "no such sensor calculation"},
            )
        if not c.settings.tools_enabled:
            raise HTTPException(
                status_code=403,
                detail={"code": "tools_disabled", "message": "tools are disabled in this profile"},
            )
        try:
            args = model.model_validate(body).model_dump(exclude_none=True)
        except ValidationError as exc:
            errors = exc.errors(include_url=False, include_input=False, include_context=False)
            raise HTTPException(status_code=422, detail=errors[:20]) from exc
        try:
            rec = await c.tools.submit(
                f"sensor.{tool}", args, actor=ACTOR, origin={"api": "sensors"}
            )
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

    return router
