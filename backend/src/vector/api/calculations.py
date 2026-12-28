"""REST routes of the calculation families (token required; the token holder is the owner).

``POST /{family}/{tool}`` runs one tool through the tool service, so Guardian decides it (R0
capabilities: actuator, robot, sensor, headset, light and protection models, ``forge.compute``;
keeping an investigation or a project is R1).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import ValidationError

from vector.api.data import Ctx
from vector.api.free_text import guard_arguments
from vector.tools import (
    ToolError,
    actuators,
    headset,
    lab,
    lighting,
    machine,
    projects,
    protection,
    robotics,
    sensing,
    studio,
    systems,
    telemetry,
    testlab,
)

ACTOR = "user:owner"
#: path: (prefix of the tool ids, argument model of each tool)
FAMILIES: dict[str, tuple[str, dict[str, Any]]] = {
    "actuators": ("actuator", dict(actuators.ARGS)),
    "robotics": ("robot", dict(robotics.ARGS)),
    "sensors": ("sensor", dict(sensing.ARGS)),
    "headset": ("headset", dict(headset.ARGS)),
    "lighting": ("light", dict(lighting.ARGS)),
    "protection": ("protect", dict(protection.ARGS)),
    "testlab": ("testlab", dict(testlab.ARGS)),
    "systems": ("system", dict(systems.ARGS)),
    "telemetry": ("telemetry", dict(telemetry.ARGS)),
    "machine": ("machine", {**machine.ARGS, **studio.ARGS}),
    "lab": ("lab", dict(lab.ARGS)),
    "project-board": ("project", dict(projects.ARGS)),
}


def build_router(api_prefix: str, deps: list[Any], family: str) -> APIRouter:
    router = APIRouter(prefix=f"{api_prefix}/{family}", dependencies=deps)
    prefix, models = FAMILIES[family]

    @router.post("/{tool}")
    async def run(tool: str, body: dict[str, Any], c: Ctx) -> dict[str, Any]:
        model = models.get(tool)
        if model is None:
            raise HTTPException(
                status_code=404,
                detail={"code": "not_found", "message": "no such calculation"},
            )
        if not c.settings.tools_enabled:
            raise HTTPException(
                status_code=403,
                detail={"code": "tools_disabled", "message": "tools are disabled in this profile"},
            )
        try:
            # only what was given, so a tool can tell its own defaults from the owner's values
            args = model.model_validate(body).model_dump(exclude_unset=True, exclude_none=True)
        except ValidationError as exc:
            errors = exc.errors(include_url=False, include_input=False, include_context=False)
            raise HTTPException(status_code=422, detail=errors[:20]) from exc
        await guard_arguments(c, args, f"{prefix}.{tool}")  # names and questions, not only numbers
        try:
            rec = await c.tools.submit(
                f"{prefix}.{tool}", args, actor=ACTOR, origin={"api": family}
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
