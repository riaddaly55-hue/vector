"""Fiction-to-feasibility REST route (token required; the token holder is the owner).

``POST /feasibility/analyze`` runs ``feasibility.analyze`` through the tool service, so Guardian
decides it (``feasibility.model``, R0). docs/feasibility.md.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from vector.api.data import Ctx
from vector.tools import ToolError
from vector.tools.feasibility import FeasibilityArgs

ACTOR = "user:owner"


def build_router(api_prefix: str, deps: list[Any]) -> APIRouter:
    router = APIRouter(prefix=f"{api_prefix}/feasibility", dependencies=deps)

    @router.post("/analyze")
    async def analyze(body: FeasibilityArgs, c: Ctx) -> dict[str, Any]:
        if not c.settings.tools_enabled:
            raise HTTPException(
                status_code=403,
                detail={"code": "tools_disabled", "message": "tools are disabled in this profile"},
            )
        try:
            rec = await c.tools.submit(
                "feasibility.analyze",
                body.model_dump(),
                actor=ACTOR,
                origin={"api": "feasibility"},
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
