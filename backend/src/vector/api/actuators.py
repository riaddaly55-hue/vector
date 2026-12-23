"""Actuator and machine-element REST routes (token required; the token holder is the owner).

``POST /actuators/{tool}`` runs ``actuator.{tool}`` through the tool service, so Guardian decides
it (``actuator.model``, R0). See docs/actuators.md.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import ValidationError

from vector.api.data import Ctx
from vector.tools import ToolError
from vector.tools.actuators import ARGS

ACTOR = "user:owner"


def build_router(api_prefix: str, deps: list[Any]) -> APIRouter:
    router = APIRouter(prefix=f"{api_prefix}/actuators", dependencies=deps)

    @router.post("/{tool}")
    async def run(tool: str, body: dict[str, Any], c: Ctx) -> dict[str, Any]:
        model = ARGS.get(tool)
        if model is None:
            raise HTTPException(
                status_code=404,
                detail={"code": "not_found", "message": "no such actuator calculation"},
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
                f"actuator.{tool}", args, actor=ACTOR, origin={"api": "actuators"}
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
