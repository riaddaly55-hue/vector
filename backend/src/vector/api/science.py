"""Scientific computing REST routes (token required).

Read-only: engine status (installed packages, available operations, limits), an isolation
probe that starts a worker and reports which isolation properties the operating system
actually enforced, and computation records. There is deliberately no endpoint that computes
directly: computations run as ``math.*`` / ``science.*`` tools through
``POST /tools/proposals``, i.e. through the Tool Registry and Guardian.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from vector.api.data import Ctx
from vector.tools import ComputeService, ToolError

ACTOR = "user:owner"


class MemoryBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str = Field(min_length=1, max_length=64)


def remember(c: Any, computation_id: str, project_id: str) -> dict[str, Any]:
    """Reference a computation or simulation from a project's memory (the owner's action)."""
    try:
        out = compute(c).remember(
            computation_id, project_id=project_id, actor=ACTOR, memory=c.core.memory
        )
    except ToolError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.to_dict()) from exc
    c.guardian.audit.append(
        ACTOR,
        "computation.memory_reference",
        "ok",
        {"computation_id": computation_id, "project_id": project_id},
    )
    return out


def compute(c: Any) -> ComputeService:
    svc: ComputeService | None = c.tools.base.compute
    if svc is None:
        raise HTTPException(
            status_code=503,
            detail={"code": "compute_disabled", "message": "scientific computing is disabled"},
        )
    return svc


def build_router(api_prefix: str, deps: list[Any]) -> APIRouter:
    router = APIRouter(prefix=f"{api_prefix}/science", dependencies=deps)

    @router.get("/status")
    def status(c: Ctx) -> dict[str, Any]:
        return compute(c).engine.status()

    @router.get("/isolation")
    async def isolation(c: Ctx) -> dict[str, Any]:
        return await compute(c).engine.probe()

    @router.get("/computations")
    def computations(
        c: Ctx,
        operation: Annotated[str | None, Query(max_length=64)] = None,
        execution_id: Annotated[str | None, Query(max_length=64)] = None,
        research_id: Annotated[str | None, Query(max_length=64)] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict[str, Any]:
        rows = compute(c).list(
            operation=operation,
            execution_id=execution_id,
            research_id=research_id,
            limit=limit,
            offset=offset,
        )
        return {"items": [r.model_dump(mode="json", exclude={"record"}) for r in rows]}

    @router.get("/computations/{computation_id}")
    def computation(c: Ctx, computation_id: str) -> dict[str, Any]:
        row = compute(c).get(computation_id)
        if row is None:
            raise HTTPException(
                status_code=404, detail={"code": "not_found", "message": "no such computation"}
            )
        return row.model_dump(mode="json")

    @router.post("/computations/{computation_id}/memory", status_code=201)
    def remember_(c: Ctx, computation_id: str, body: MemoryBody) -> dict[str, Any]:
        return remember(c, computation_id, body.project_id)

    @router.get("/computations/{computation_id}/memory")
    def memory_references(
        c: Ctx,
        computation_id: str,
        project_id: Annotated[str | None, Query(max_length=64)] = None,
    ) -> dict[str, Any]:
        items = compute(c).memory_references(
            computation_id, project_id=project_id, memory=c.core.memory
        )
        return {"items": items}

    return router
