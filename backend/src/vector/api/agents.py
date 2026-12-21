"""Agent network REST routes (token required; the token holder is the owner).

Read-only inspection of agents (definitions, versions, health) and of coordination runs
(assignments, dependencies, protocol messages, results, events, memory access, report).
User-only changes: enable/disable and configure an agent, start, cancel and resume a run.
Every change is written to Guardian's audit log with ids and codes only.

Starting a run executes only the controlled agent runtime: deterministic rules by default,
or Router-mediated model calls (each one authorised by Guardian as ``agent:<id>``) when the
user asks for ``model``/``auto`` execution. Agents cannot run tools or act on anything.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from vector.agents import AgentRegistry, CoordinationError, Coordinator, RegistryError
from vector.api.data import Ctx
from vector.api.safety_gate import guard

ACTOR = "user:owner"


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EnableBody(_Body):
    enabled: bool


class ConfigBody(_Body):
    timeout_s: float | None = Field(default=None, ge=1, le=3600)


class RunBody(_Body):
    objective: str = Field(min_length=1, max_length=4000)
    project_id: str | None = Field(default=None, max_length=64)
    conversation_id: str | None = Field(default=None, max_length=64)
    parent_task_id: str | None = Field(default=None, max_length=64)
    privacy: Literal["public", "personal", "confidential"] = "personal"
    execution: Literal["rules", "model", "auto"] = "rules"
    strategy: str | None = Field(default=None, max_length=64)
    agents: list[str] | None = Field(default=None, max_length=9)
    max_parallel: int | None = Field(default=None, ge=1, le=4)


def registry(c: Any) -> AgentRegistry:
    r: AgentRegistry = c.core.agents
    return r


def coordinator(c: Any) -> Coordinator:
    co: Coordinator = c.core.coordinator
    return co


def build_router(api_prefix: str, deps: list[Any]) -> APIRouter:
    router = APIRouter(prefix=f"{api_prefix}/agents", dependencies=deps)

    def audit(c: Any, action: str, outcome: str, payload: dict[str, Any]) -> None:
        c.guardian.audit.append(ACTOR, action, outcome, payload)

    def refused(
        c: Any, action: str, exc: CoordinationError | RegistryError, **ids: Any
    ) -> HTTPException:
        audit(c, action, "refused", {**ids, "code": exc.code})
        return HTTPException(
            status_code=exc.status, detail={"code": exc.code, "message": exc.message}
        )

    @router.get("")
    def list_agents(c: Ctx) -> dict[str, Any]:
        return {"items": [registry(c).describe(e) for e in registry(c).list()]}

    @router.get("/runs")
    def list_runs(
        c: Ctx,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict[str, Any]:
        return {
            "items": [
                r.model_dump(mode="json", exclude={"report"})
                for r in coordinator(c).runs(limit=limit, offset=offset)
            ]
        }

    @router.get("/runs/{run_id}")
    def get_run(c: Ctx, run_id: str) -> dict[str, Any]:
        try:
            return coordinator(c).get(run_id)
        except CoordinationError as exc:
            raise HTTPException(status_code=exc.status, detail={"code": exc.code}) from exc

    @router.post("/runs", status_code=201)
    async def start_run(c: Ctx, body: RunBody) -> dict[str, Any]:
        guard(c, body.objective, "agents.run.create")
        try:
            run = coordinator(c).create_run(
                body.objective,
                actor=ACTOR,
                project_id=body.project_id,
                conversation_id=body.conversation_id,
                parent_task_id=body.parent_task_id,
                privacy=body.privacy,
                execution=body.execution,
                strategy=body.strategy,
                agents=body.agents,
                max_parallel=body.max_parallel,
            )
        except CoordinationError as exc:
            raise refused(c, "agents.run.create", exc) from exc
        audit(
            c,
            "agents.run.create",
            "allowed",
            {
                "run_id": run.id,
                "strategy": run.strategy,
                "categories": run.categories,
                "execution": run.execution,
            },
        )
        done = await coordinator(c).execute(run.id)
        audit(c, "agents.run.finish", "allowed", {"run_id": run.id, "status": done.status})
        return coordinator(c).get(run.id)

    @router.post("/runs/{run_id}/cancel")
    def cancel_run(c: Ctx, run_id: str) -> dict[str, Any]:
        try:
            run = coordinator(c).cancel(run_id, actor=ACTOR)
        except CoordinationError as exc:
            raise refused(c, "agents.run.cancel", exc, run_id=run_id) from exc
        audit(c, "agents.run.cancel", "allowed", {"run_id": run_id})
        return run.model_dump(mode="json")

    @router.post("/runs/{run_id}/resume")
    async def resume_run(c: Ctx, run_id: str) -> dict[str, Any]:
        try:
            run = await coordinator(c).resume(run_id, actor=ACTOR)
        except CoordinationError as exc:
            raise refused(c, "agents.run.resume", exc, run_id=run_id) from exc
        audit(c, "agents.run.resume", "allowed", {"run_id": run_id, "status": run.status})
        return coordinator(c).get(run_id)

    @router.post("/runs/{run_id}/tool-results/{execution_id}")
    async def deliver_tool_result(c: Ctx, run_id: str, execution_id: str) -> dict[str, Any]:
        """Return a finished (approved) tool execution to the agent that proposed it."""
        try:
            run = await coordinator(c).deliver_tool_result(run_id, execution_id, actor=ACTOR)
        except CoordinationError as exc:
            raise refused(c, "agents.tool_result", exc, run_id=run_id) from exc
        except Exception as exc:  # unknown execution id from the tool service
            code = getattr(exc, "code", None)
            if code is None:
                raise
            raise HTTPException(
                status_code=getattr(exc, "status", 400), detail={"code": code}
            ) from exc
        audit(
            c,
            "agents.tool_result",
            "allowed",
            {"run_id": run_id, "execution_id": execution_id, "status": run.status},
        )
        return coordinator(c).get(run_id)

    @router.get("/{agent_id}")
    def get_agent(c: Ctx, agent_id: str) -> dict[str, Any]:
        e = registry(c).get(agent_id)
        if e is None:
            raise HTTPException(status_code=404, detail={"code": "not_found"})
        return {
            **registry(c).describe(e),
            "versions": [v.model_dump(mode="json") for v in registry(c).versions(agent_id)],
        }

    @router.patch("/{agent_id}/enabled")
    def set_enabled(c: Ctx, agent_id: str, body: EnableBody) -> dict[str, Any]:
        try:
            e = registry(c).set_enabled(agent_id, body.enabled, actor=ACTOR)
        except RegistryError as exc:
            raise refused(c, "agents.enable", exc, agent_id=agent_id) from exc
        audit(c, "agents.enable", "allowed", {"agent_id": agent_id, "enabled": body.enabled})
        return registry(c).describe(e)

    @router.patch("/{agent_id}/config")
    def configure(c: Ctx, agent_id: str, body: ConfigBody) -> dict[str, Any]:
        cfg = body.model_dump(exclude_none=True)
        try:
            e = registry(c).configure(agent_id, cfg, actor=ACTOR)
        except RegistryError as exc:
            raise refused(c, "agents.configure", exc, agent_id=agent_id) from exc
        audit(c, "agents.configure", "allowed", {"agent_id": agent_id, "keys": sorted(cfg)})
        return registry(c).describe(e)

    return router
