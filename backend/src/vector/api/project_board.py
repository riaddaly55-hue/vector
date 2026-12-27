"""Deleting a project with its plan: the owner's HUD only, no tool can do it (docs/projects.md).
Reading and changing go through ``POST /project-board/{tool}`` (api.calculations)."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException

from vector.api.data import Ctx


def build_router(api_prefix: str, deps: list[Any]) -> APIRouter:
    router = APIRouter(prefix=f"{api_prefix}/project-board", dependencies=deps)

    @router.delete("/{project}")
    async def delete(project: str, c: Ctx) -> dict[str, Any]:
        svc = c.tools.base.projects
        if not await asyncio.to_thread(svc.store.delete, project):
            raise HTTPException(
                status_code=404,
                detail={"code": "not_found", "message": "there is no such project"},
            )
        c.guardian.audit.append("user:owner", "project.delete", "allowed", {"project": project})
        return {"deleted": project}

    return router
