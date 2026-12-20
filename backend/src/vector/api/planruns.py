"""Core plan runs: model-planned engine missions as durable records (docs/core.md).

``GET  /core/plans``                       recent runs (the HUD's mission list)
``GET  /core/plans/{id}``                  one run with its plan, step runs and checks
``POST /core/plans/{id}/resume``           continue a run paused for approval or interrupted
``POST /core/plans/by-execution/{eid}/resume``  the same, found by the held tool execution

Resuming never grants anything: the held tool call runs only when the owner's Guardian approval
is already granted (Guardian checks the single-use grant again); a pending approval leaves the
run paused and a denied one ends it as refused. Completed steps are not run again.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query

from vector.api.data import Ctx

ACTOR = "user:owner"


def build_router(api_prefix: str, deps: list[Any]) -> APIRouter:
    router = APIRouter(prefix=f"{api_prefix}/core/plans", dependencies=deps)

    @router.get("")
    def list_runs(
        c: Ctx,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        conversation_id: str | None = None,
    ) -> dict[str, Any]:
        runs = c.core.planruns.list(limit=limit, conversation_id=conversation_id)
        return {"items": [r.public() for r in runs]}

    @router.get("/{run_id}")
    def get_run(c: Ctx, run_id: str) -> dict[str, Any]:
        run = c.core.planruns.get(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail={"code": "not_found"})
        return dict(run.public())

    async def _resume(c: Any, run_id: str) -> dict[str, Any]:
        try:
            out = await c.core.resume_plan(run_id, by=ACTOR)
        except KeyError:
            raise HTTPException(status_code=404, detail={"code": "not_found"}) from None
        c.guardian.audit.append(
            ACTOR,
            "core.plan.resume",
            "ok" if out.get("resumed") else "not_resumed",
            {"run_id": run_id, "reason": out.get("reason"), "status": out["run"]["status"]},
        )
        return dict(out)

    @router.post("/{run_id}/resume")
    async def resume(c: Ctx, run_id: str) -> dict[str, Any]:
        return await _resume(c, run_id)

    @router.post("/by-execution/{execution_id}/resume")
    async def resume_by_execution(c: Ctx, execution_id: str) -> dict[str, Any]:
        run = c.core.planruns.by_execution(execution_id)
        if run is None:
            raise HTTPException(status_code=404, detail={"code": "not_found"})
        return await _resume(c, run.id)

    return router
