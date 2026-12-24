"""Tool REST routes (token required; the token holder is the owner).

Read-only: list tools, inspect definitions and versions, health, execution history and
execution detail (status, Guardian decision, approval reference, provenance, events).

Changes: submit a tool proposal as the user, run an execution whose Guardian approval was
granted through the existing ``/guardian/approvals/{id}`` endpoint, cancel, enable/disable.
There is no endpoint that runs a tool without the full pipeline (schema validation, scope
checks, Guardian). Executing tools is off when ``tools_enabled`` is false (preview profile).
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from vector.api.data import Ctx
from vector.api.free_text import guard_arguments
from vector.tools import ToolError, ToolService

ACTOR = "user:owner"


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProposalBody(_Body):
    tool_id: str = Field(pattern=r"^[a-z]+\.[a-z_]+$", max_length=64)
    arguments: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=100)
    derived_from: list[str] = Field(default_factory=list, max_length=20)
    conversation_id: str | None = Field(default=None, max_length=64)


class EnableBody(_Body):
    enabled: bool


def svc(c: Any) -> ToolService:
    s: ToolService = c.tools
    return s


def build_router(api_prefix: str, deps: list[Any]) -> APIRouter:
    router = APIRouter(prefix=f"{api_prefix}/tools", dependencies=deps)

    def fail(c: Any, action: str, exc: ToolError, **ids: Any) -> HTTPException:
        c.guardian.audit.append(ACTOR, action, "refused", {**ids, "code": exc.code})
        return HTTPException(status_code=exc.status, detail=exc.to_dict())

    def require_enabled(c: Any) -> None:
        if not c.settings.tools_enabled:
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "tools_disabled",
                    "message": "tool execution is disabled in this profile",
                },
            )

    @router.get("")
    def list_tools(c: Ctx) -> dict[str, Any]:
        ctx = svc(c)._ctx()
        reg = svc(c).registry
        return {
            "items": [reg.describe(t, ctx) for t in reg.list()],
            "execution_enabled": c.settings.tools_enabled,
            "max_concurrent": svc(c).max_concurrent,
        }

    @router.get("/health")
    def health(c: Ctx) -> dict[str, Any]:
        return {"items": svc(c).health()}

    @router.get("/executions")
    def executions(
        c: Ctx,
        status: Annotated[list[str] | None, Query()] = None,
        tool_id: Annotated[str | None, Query(max_length=64)] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict[str, Any]:
        rows = svc(c).history(statuses=status, tool_id=tool_id, limit=limit, offset=offset)
        return {"items": [r.model_dump(mode="json", exclude={"result", "arguments"}) for r in rows]}

    @router.get("/executions/{execution_id}")
    def execution(c: Ctx, execution_id: str) -> dict[str, Any]:
        try:
            return svc(c).view(execution_id)
        except ToolError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.to_dict()) from exc

    @router.post("/proposals", status_code=201)
    async def propose(c: Ctx, body: ProposalBody) -> dict[str, Any]:
        require_enabled(c)
        if body.tool_id.startswith(("lab.", "system.", "machine.", "forge.")):
            await guard_arguments(c, body.arguments, body.tool_id)
        try:
            rec = await svc(c).submit(
                body.tool_id,
                body.arguments,
                actor=ACTOR,
                origin={"conversation_id": body.conversation_id},
                derived_from=body.derived_from,
                idempotency_key=body.idempotency_key,
            )
        except ToolError as exc:
            raise fail(c, "tools.propose", exc, tool_id=body.tool_id) from exc
        return svc(c).view(rec.id)

    @router.post("/executions/{execution_id}/execute")
    async def execute(c: Ctx, execution_id: str) -> dict[str, Any]:
        """Run an execution whose Guardian approval the user already granted."""
        require_enabled(c)
        try:
            rec = await svc(c).execute_approved(execution_id, by=ACTOR)
        except ToolError as exc:
            raise fail(c, "tools.execute", exc, execution_id=execution_id) from exc
        return svc(c).view(rec.id)

    @router.post("/executions/{execution_id}/cancel")
    def cancel(c: Ctx, execution_id: str) -> dict[str, Any]:
        try:
            svc(c).cancel(execution_id, by=ACTOR)
        except ToolError as exc:
            raise fail(c, "tools.cancel", exc, execution_id=execution_id) from exc
        return svc(c).view(execution_id)

    @router.get("/{tool_id}")
    def get_tool(c: Ctx, tool_id: str) -> dict[str, Any]:
        t = svc(c).registry.get(tool_id)
        if t is None:
            raise HTTPException(status_code=404, detail={"code": "not_found"})
        return {
            **svc(c).registry.describe(t, svc(c)._ctx()),
            "versions": [v.model_dump(mode="json") for v in svc(c).registry.versions(tool_id)],
        }

    @router.patch("/{tool_id}/enabled")
    def set_enabled(c: Ctx, tool_id: str, body: EnableBody) -> dict[str, Any]:
        if not c.settings.admin_actions_enabled:
            raise HTTPException(status_code=403, detail={"code": "admin_actions_disabled"})
        try:
            svc(c).registry.set_enabled(tool_id, body.enabled, actor=ACTOR)
        except ToolError as exc:
            raise fail(c, "tools.enable", exc, tool_id=tool_id) from exc
        c.guardian.audit.append(
            ACTOR, "tools.enable", "ok", {"tool_id": tool_id, "enabled": body.enabled}
        )
        t = svc(c).registry.get(tool_id)
        assert t is not None
        return svc(c).registry.describe(t, svc(c)._ctx())

    return router
