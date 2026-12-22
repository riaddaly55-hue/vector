"""Propulsion and flight REST routes (token required; the token holder is the owner).

``POST /flight/{propeller|hover|turbojet|brayton|simulate|vtol|design}`` runs the matching
``flight.*`` tool through the tool service, so Guardian decides it (``flight.model``, R0).
See docs/flight.md.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from vector.api.data import Ctx
from vector.tools import ToolError
from vector.tools.flight import (
    BraytonArgs,
    DesignArgs,
    HoverArgs,
    PropellerArgs,
    SimulateArgs,
    TurbojetArgs,
    VtolArgs,
)

ACTOR = "user:owner"


def build_router(api_prefix: str, deps: list[Any]) -> APIRouter:
    router = APIRouter(prefix=f"{api_prefix}/flight", dependencies=deps)

    async def run(tool: str, args: dict[str, Any], c: Ctx) -> dict[str, Any]:
        if not c.settings.tools_enabled:
            raise HTTPException(
                status_code=403,
                detail={"code": "tools_disabled", "message": "tools are disabled in this profile"},
            )
        try:
            rec = await c.tools.submit(tool, args, actor=ACTOR, origin={"api": "flight"})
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

    @router.post("/propeller")
    async def propeller(body: PropellerArgs, c: Ctx) -> dict[str, Any]:
        return await run("flight.propeller", body.model_dump(), c)

    @router.post("/hover")
    async def hover(body: HoverArgs, c: Ctx) -> dict[str, Any]:
        return await run("flight.hover", body.model_dump(), c)

    @router.post("/turbojet")
    async def turbojet(body: TurbojetArgs, c: Ctx) -> dict[str, Any]:
        return await run("flight.turbojet", body.model_dump(), c)

    @router.post("/simulate")
    async def simulate(body: SimulateArgs, c: Ctx) -> dict[str, Any]:
        return await run("flight.simulate", body.model_dump(), c)

    @router.post("/brayton")
    async def brayton(body: BraytonArgs, c: Ctx) -> dict[str, Any]:
        return await run("flight.brayton", body.model_dump(), c)

    @router.post("/vtol")
    async def vtol(body: VtolArgs, c: Ctx) -> dict[str, Any]:
        return await run("flight.vtol", body.model_dump(), c)

    @router.post("/design")
    async def design(body: DesignArgs, c: Ctx) -> dict[str, Any]:
        return await run("flight.design", body.model_dump(), c)

    return router
