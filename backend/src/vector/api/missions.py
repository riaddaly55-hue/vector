"""Mission Engine REST routes and the adapters that connect the engine to the platform.

The engine (``vector.missions``) is a pure library. This module wires its ports:

* tools — the tool service: every step is a Guardian-checked, audited tool execution proposed as
  the owning agent (``agent:<id>``); approved executions run only when the user triggers them;
* agents — the agent registry: a step's tool must be one its agent is defined to use, and a
  disabled agent owns nothing;
* storage — the ``mission`` table (document with row-version guard) and the append-only
  ``mission_event`` log; every change is also published on the event bus (``mission.*``).

A mission runs as a background task: ``start`` and ``approvals`` return at once, and the client
follows the mission through ``GET`` or the event stream. Approving a paused step needs the
administrative-actions setting, like every other approval (the token holder is the owner).
"""

from __future__ import annotations

import asyncio
import contextlib
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from vector.api.data import Ctx
from vector.core.missions import MissionLaunch
from vector.guardian.models import USER
from vector.kernel.events import Event
from vector.missions import (
    TEMPLATES,
    Execution,
    Mission,
    MissionEngine,
    MissionError,
    compile_objective,
    validate,
)
from vector.persistence.models import MissionEventRow, MissionRow
from vector.tools import ToolError

ACTOR = "user:owner"


class ToolServicePort:
    def __init__(self, tools: Any) -> None:
        self.svc = tools

    @staticmethod
    def _ex(rec: Any) -> Execution:
        out = (rec.result or {}).get("output") if rec.status == "completed" else None
        return Execution(
            execution_id=rec.id,
            status=rec.status,
            output=out,
            decision=dict(rec.decision or {}),
            approval_id=rec.approval_id,
            error=dict(rec.error or {}),
        )

    def exists(self, tool_id: str) -> bool:
        return self.svc.registry.get(tool_id) is not None

    async def submit(
        self, tool_id: str, arguments: dict[str, Any], *, actor: str, origin: dict[str, str]
    ) -> Execution:
        try:
            rec = await self.svc.submit(tool_id, arguments, actor=actor, origin=origin)
        except ToolError as exc:
            raise MissionError(exc.code, exc.message, status=exc.status) from exc
        return self._ex(rec)

    async def execute_approved(self, execution_id: str) -> Execution:
        try:
            rec = await self.svc.execute_approved(execution_id, by=ACTOR)
        except ToolError as exc:
            return Execution(execution_id, "refused", error=exc.to_dict())
        return self._ex(rec)

    def get(self, execution_id: str) -> Execution:
        return self._ex(self.svc.get_record(execution_id))


class AgentRegistryPort:
    def __init__(self, registry: Any) -> None:
        self.registry = registry

    def tools_of(self, agent_id: str) -> frozenset[str] | None:
        entry = self.registry.get(agent_id)
        if entry is None or not entry.enabled:
            return None
        return frozenset(entry.definition.tools)


class MissionService:
    def __init__(self, ctx: Any) -> None:
        self.ctx = ctx
        self.store = ctx.db
        self.engine = MissionEngine(
            ToolServicePort(ctx.tools), AgentRegistryPort(ctx.core.agents), self._save
        )
        self._tasks: dict[str, asyncio.Task[Any]] = {}
        self._docs: dict[str, Mission] = {}  # live documents of running missions

    # ---- storage -----------------------------------------------------------------------

    def _save(self, m: Mission, kind: str, detail: dict[str, Any]) -> None:
        now = datetime.now(UTC)
        m.updated_at = now
        with self.store.transaction() as uow:
            row = uow.missions.get_mission(m.id)
            doc = m.model_dump(mode="json")
            if row is None:
                uow.missions.insert_mission(
                    MissionRow(
                        id=m.id,
                        title=m.title,
                        template=m.template,
                        status=m.status,
                        digest=m.definition_digest(),
                        actor=m.created_by,
                        document=doc,
                        created_at=m.created_at,
                        updated_at=now,
                    )
                )
            else:
                new = row.model_copy(
                    update={
                        "status": m.status,
                        "document": doc,
                        "version": row.version + 1,
                        "updated_at": now,
                    }
                )
                if not uow.missions.update_mission(new, expected_version=row.version):
                    raise MissionError("conflict", "the mission changed concurrently", status=409)
            seq = uow.missions.last_seq(m.id) + 1
            uow.missions.add_mission_event(
                MissionEventRow(
                    id=str(uuid4()),
                    mission_id=m.id,
                    seq=seq,
                    kind=kind,
                    detail=detail,
                    created_at=now,
                )
            )
        self.ctx.bus.publish(
            Event(
                topic=f"mission.{kind}",
                source="missions",
                payload={"mission_id": m.id, "status": m.status, "seq": seq, **detail},
            )
        )

    def load(self, mission_id: str) -> Mission:
        if mission_id in self._docs:
            return self._docs[mission_id]
        with self.store.read() as uow:
            row = uow.missions.get_mission(mission_id)
        if row is None:
            raise MissionError("not_found", "mission not found", status=404)
        return Mission.model_validate(row.document)

    def running(self, mission_id: str) -> bool:
        t = self._tasks.get(mission_id)
        return t is not None and not t.done()

    # ---- lifecycle -----------------------------------------------------------------------

    def create(self, objective: str, *, template: str | None, research: bool) -> Mission:
        m = compile_objective(
            objective, now=datetime.now(UTC), template=template, research=research
        )
        validate(m, self.engine.tools, self.engine.agents)
        self._save(m, "created", {"template": m.template, "digest": m.definition_digest()})
        self.ctx.guardian.audit.append(
            ACTOR, "mission.create", "ok", {"mission_id": m.id, "template": m.template}
        )
        return m

    def _spawn(self, m: Mission, coro: Any) -> None:
        if self.running(m.id):
            coro.close()
            raise MissionError("busy", "the mission is already running", status=409)
        self._docs[m.id] = m

        async def run() -> None:
            try:
                await coro
            except Exception as exc:  # recorded, never silently lost
                m.status = "failed"
                m.verification = {
                    **m.verification,
                    "error": {"code": "engine_error", "message": str(exc)[:300]},
                }
                self._save(m, "error", {"message": str(exc)[:300]})
            finally:
                self._docs.pop(m.id, None)

        self._tasks[m.id] = asyncio.get_running_loop().create_task(run())

    def start(self, mission_id: str) -> Mission:
        m = self.load(mission_id)
        if m.status != "draft":
            raise MissionError("invalid_state", f"mission is {m.status}", status=409)
        self.ctx.guardian.audit.append(ACTOR, "mission.start", "ok", {"mission_id": m.id})
        self._spawn(m, self.engine.start(m))
        return m

    def decide(self, mission_id: str, approve: list[str], deny: list[str]) -> Mission:
        m = self.load(mission_id)
        if self.running(m.id):
            raise MissionError("busy", "the mission is still running", status=409)
        if m.status != "awaiting_approval":
            raise MissionError("invalid_state", f"mission is {m.status}", status=409)
        waiting = {s.id: s for s in m.steps if s.status == "awaiting_approval"}
        unknown = [s for s in [*approve, *deny] if s not in waiting]
        if unknown or set(approve) & set(deny):
            raise MissionError("not_pending", f"not awaiting approval: {unknown}", status=404)
        for sid, ok in [*((s, True) for s in approve), *((s, False) for s in deny)]:
            aid = waiting[sid].approval_id
            if aid:
                # expired or lost: the tool service reports it when executing
                with contextlib.suppress(KeyError):
                    self.ctx.guardian.resolve(aid, ok, by=USER)
        self.ctx.guardian.audit.append(
            ACTOR, "mission.approvals", "ok", {"mission_id": m.id, "approve": approve, "deny": deny}
        )
        decisions = {**dict.fromkeys(approve, True), **dict.fromkeys(deny, False)}
        self._spawn(m, self.engine.resume(m, decisions))
        return m

    def cancel(self, mission_id: str) -> Mission:
        m = self.load(mission_id)
        self.engine.cancel(m)
        self.ctx.guardian.audit.append(ACTOR, "mission.cancel", "ok", {"mission_id": m.id})
        return m

    async def wait(self, mission_id: str) -> None:
        t = self._tasks.get(mission_id)
        if t is not None:
            await asyncio.shield(t)


class CoreMissionPort:
    """The Core's mission port: compile, validate, store and start through the service."""

    def __init__(self, get_service: Any) -> None:
        self.get_service = get_service

    async def launch(self, objective: str, *, conversation_id: str) -> MissionLaunch:
        svc: MissionService = self.get_service()
        if not svc.ctx.settings.tools_enabled:
            return MissionLaunch("refused", error={"message": "tools are disabled"})
        try:
            m = svc.create(objective, template=None, research=True)
            svc.start(m.id)
        except MissionError as exc:
            if exc.code == "needs_input":
                return MissionLaunch(
                    "needs_input",
                    missing=list(exc.detail.get("missing", [])),
                    question=str(exc.detail.get("question", "")),
                )
            return MissionLaunch("refused", error=exc.to_dict())
        return MissionLaunch(
            "started",
            mission_id=m.id,
            title=m.title,
            template=m.template,
            digest=m.definition_digest(),
            steps=[
                {"id": s.id, "title": s.title, "owner": s.owner, "tool_id": s.tool_id}
                for s in m.steps
            ],
        )


# ---- routes ------------------------------------------------------------------------------------


class CreateBody(BaseModel):
    objective: str = Field(min_length=1, max_length=4000)
    template: str | None = Field(default=None, max_length=64)
    research: bool = True
    start: bool = False


class ApprovalsBody(BaseModel):
    approve: list[str] = Field(default_factory=list, max_length=20)
    deny: list[str] = Field(default_factory=list, max_length=20)


def service(c: Any) -> MissionService:
    svc: MissionService | None = getattr(c, "missions", None)
    if svc is None:
        svc = MissionService(c)
        c.missions = svc
    return svc


def view(svc: MissionService, m: Mission) -> dict[str, Any]:
    return {**m.model_dump(mode="json"), "running": svc.running(m.id),
            "digest": m.definition_digest()}  # fmt: skip


def build_router(api_prefix: str, deps: list[Any]) -> APIRouter:
    router = APIRouter(prefix=f"{api_prefix}/missions", dependencies=deps)

    def enabled(c: Any) -> None:
        if not c.settings.tools_enabled:
            raise HTTPException(
                status_code=403,
                detail={"code": "tools_disabled", "message": "tools are disabled in this profile"},
            )

    def fail(exc: MissionError) -> HTTPException:
        return HTTPException(status_code=exc.status, detail=exc.to_dict())

    @router.get("/templates")
    def templates() -> dict[str, Any]:
        return {"templates": list(TEMPLATES), "schema": "mission.v0"}

    @router.post("", status_code=201)
    async def create(c: Ctx, body: CreateBody) -> dict[str, Any]:
        enabled(c)
        svc = service(c)
        try:
            m = svc.create(body.objective, template=body.template, research=body.research)
            if body.start:
                m = svc.start(m.id)
        except MissionError as exc:
            raise fail(exc) from exc
        return view(svc, m)

    @router.get("")
    def list_(
        c: Ctx, limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0)
    ) -> dict[str, Any]:
        with c.db.read() as uow:
            rows = uow.missions.missions(limit=limit, offset=offset)
        return {
            "items": [
                {
                    "id": r.id,
                    "title": r.title,
                    "template": r.template,
                    "status": r.status,
                    "updated_at": r.updated_at.isoformat(),
                }
                for r in rows
            ]
        }

    @router.get("/{mission_id}")
    def get(c: Ctx, mission_id: str) -> dict[str, Any]:
        svc = service(c)
        try:
            return view(svc, svc.load(mission_id))
        except MissionError as exc:
            raise fail(exc) from exc

    @router.get("/{mission_id}/events")
    def events(c: Ctx, mission_id: str, after: int = Query(0, ge=0)) -> dict[str, Any]:
        with c.db.read() as uow:
            rows = uow.missions.mission_events(mission_id, after=after)
        return {
            "items": [
                {"seq": r.seq, "kind": r.kind, "detail": r.detail, "at": r.created_at.isoformat()}
                for r in rows
            ]
        }

    @router.get("/{mission_id}/report", response_class=PlainTextResponse)
    def report(c: Ctx, mission_id: str) -> str:
        svc = service(c)
        try:
            m = svc.load(mission_id)
        except MissionError as exc:
            raise fail(exc) from exc
        if not m.report:
            raise HTTPException(status_code=409, detail={"code": "not_finished"})
        return m.report

    @router.post("/{mission_id}/start", status_code=202)
    async def start(c: Ctx, mission_id: str) -> dict[str, Any]:
        enabled(c)
        svc = service(c)
        try:
            return view(svc, svc.start(mission_id))
        except MissionError as exc:
            raise fail(exc) from exc

    @router.post("/{mission_id}/approvals", status_code=202)
    async def approvals(c: Ctx, mission_id: str, body: ApprovalsBody) -> dict[str, Any]:
        enabled(c)
        if not c.settings.admin_actions_enabled:
            c.guardian.audit.append(
                ACTOR, "mission.approvals", "denied", {"reason": "admin actions disabled"}
            )
            raise HTTPException(status_code=403, detail="administrative actions are disabled")
        svc = service(c)
        try:
            return view(svc, svc.decide(mission_id, body.approve, body.deny))
        except MissionError as exc:
            raise fail(exc) from exc

    @router.post("/{mission_id}/cancel")
    def cancel(c: Ctx, mission_id: str) -> dict[str, Any]:
        svc = service(c)
        try:
            return view(svc, svc.cancel(mission_id))
        except MissionError as exc:
            raise fail(exc) from exc

    return router
