"""Plan review REST routes (token required).

Plans are created through the chat socket (``chat.send`` with ``mode: "plan"``), where the
full Core lifecycle applies. These routes let the user inspect, edit, approve, reject or send
back a plan. None of them executes a task: approval is a recorded review decision tied to an
exact version and digest, and it grants no permission (Guardian decides every action an
executor proposes later). Every decision and edit is also written to Guardian's audit log.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from vector.api.data import Ctx
from vector.core.plans import PlanError, PlanView
from vector.planning import catalogue
from vector.planning.schemas import Edit
from vector.reasoning.schemas import ReasoningResult

ACTOR = "user:owner"  # the token holder is the owner (single-user gateway)


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EditsBody(_Body):
    base_version: int = Field(ge=1)
    edits: list[Annotated[Edit, Field(discriminator="op")]] = Field(min_length=1, max_length=50)
    summary: str = Field(default="", max_length=500)


class ApproveBody(_Body):
    version: int = Field(ge=1)
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    note: str = Field(default="", max_length=2000)


class DecisionBody(_Body):
    version: int = Field(ge=1)
    note: str = Field(default="", max_length=2000)


class ReviseBody(_Body):
    base_version: int = Field(ge=1)
    strategy: str | None = Field(default=None, max_length=64)
    note: str = Field(default="", max_length=2000)


def view_dict(v: PlanView, *, history: bool = False) -> dict[str, Any]:
    active = v.active_approval()
    out: dict[str, Any] = {
        **v.record.model_dump(mode="json"),
        "version": {
            k: val for k, val in v.version.model_dump(mode="json").items() if k not in ("content",)
        },
        "plan": v.version.content,
        "tasks": [t.model_dump(mode="json") for t in v.tasks],
        "edges": [{"from": e.from_task, "to": e.to_task} for e in v.edges],
        "approval": active.model_dump(mode="json") if active else None,
        "approvals": [a.model_dump(mode="json") for a in v.approvals],
        "executed": False,
    }
    if history:
        out["events"] = [e.model_dump(mode="json") for e in v.events]
    return out


def build_router(api_prefix: str, deps: list[Any]) -> APIRouter:
    router = APIRouter(prefix=f"{api_prefix}/plans", dependencies=deps)

    def audit(c: Any, action: str, outcome: str, payload: dict[str, Any]) -> None:
        c.guardian.audit.append(ACTOR, action, outcome, payload)

    def refused(c: Any, action: str, plan_id: str, exc: PlanError) -> HTTPException:
        audit(c, action, "refused", {"plan_id": plan_id, "code": exc.code})
        return HTTPException(status_code=exc.status, detail=exc.to_dict())

    @router.get("/strategies")
    def strategies() -> dict[str, Any]:
        """Every planning strategy with its real status: implemented, partial or planned."""
        return {"items": catalogue()}

    @router.get("")
    def plans(
        c: Ctx,
        conversation_id: Annotated[str | None, Query(max_length=64)] = None,
        project_id: Annotated[str | None, Query(max_length=64)] = None,
        status: Annotated[str | None, Query(max_length=32)] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict[str, Any]:
        items = c.core.plans.list(
            conversation_id=conversation_id,
            project_id=project_id,
            status=status,
            limit=limit,
            offset=offset,
        )
        return {"items": [r.model_dump(mode="json") for r in items]}

    @router.get("/{plan_id}")
    def plan(
        plan_id: str, c: Ctx, version: Annotated[int | None, Query(ge=1)] = None
    ) -> dict[str, Any]:
        v = c.core.plans.get(plan_id, version=version)
        if v is None:
            raise HTTPException(status_code=404, detail="plan or version not found")
        return view_dict(v, history=True)

    @router.get("/{plan_id}/versions")
    def versions(plan_id: str, c: Ctx) -> dict[str, Any]:
        items = c.core.plans.versions(plan_id)
        if not items:
            raise HTTPException(status_code=404, detail="plan not found")
        return {
            "items": [
                v.model_dump(mode="json", exclude={"content"}) | {"tasks": len(v.content["tasks"])}
                for v in items
            ]
        }

    @router.post("/{plan_id}/edits")
    def edits(plan_id: str, body: EditsBody, c: Ctx) -> dict[str, Any]:
        try:
            v = c.core.plans.edit(
                plan_id,
                body.edits,
                base_version=body.base_version,
                actor=ACTOR,
                summary=body.summary,
            )
        except PlanError as exc:
            raise refused(c, "plan.edit", plan_id, exc) from exc
        audit(
            c,
            "plan.edit",
            "ok",
            {"plan_id": plan_id, "version": v.version.version, "ops": [e.op for e in body.edits]},
        )
        return view_dict(v)

    @router.post("/{plan_id}/approve")
    def approve(plan_id: str, body: ApproveBody, c: Ctx) -> dict[str, Any]:
        try:
            v = c.core.plans.approve(
                plan_id, version=body.version, digest=body.digest, actor=ACTOR, note=body.note
            )
        except PlanError as exc:
            raise refused(c, "plan.approve", plan_id, exc) from exc
        audit(
            c,
            "plan.approve",
            "ok",
            {"plan_id": plan_id, "version": body.version, "digest": body.digest},
        )
        return view_dict(v)

    @router.post("/{plan_id}/reject")
    def reject(plan_id: str, body: DecisionBody, c: Ctx) -> dict[str, Any]:
        try:
            v = c.core.plans.reject(plan_id, version=body.version, actor=ACTOR, note=body.note)
        except PlanError as exc:
            raise refused(c, "plan.reject", plan_id, exc) from exc
        audit(c, "plan.reject", "ok", {"plan_id": plan_id, "version": body.version})
        return view_dict(v)

    @router.post("/{plan_id}/request-revision")
    def request_revision(plan_id: str, body: DecisionBody, c: Ctx) -> dict[str, Any]:
        try:
            v = c.core.plans.request_revision(
                plan_id, version=body.version, actor=ACTOR, note=body.note
            )
        except PlanError as exc:
            raise refused(c, "plan.request_revision", plan_id, exc) from exc
        audit(c, "plan.request_revision", "ok", {"plan_id": plan_id, "version": body.version})
        return view_dict(v)

    @router.post("/{plan_id}/revise")
    def revise(plan_id: str, body: ReviseBody, c: Ctx) -> dict[str, Any]:
        """A new version drafted again by the rules from the stored reasoning result
        (optionally with another strategy). No model is called."""
        head = c.core.plans.get(plan_id)
        if head is None:
            raise HTTPException(status_code=404, detail="plan not found")
        reasoning: ReasoningResult | None = None
        if head.record.reasoning_id:
            found = c.core.reasoning_record(head.record.reasoning_id)
            if found is not None and found[0].result:
                reasoning = ReasoningResult.model_validate(found[0].result)
        try:
            v = c.core.plans.revise(
                plan_id,
                base_version=body.base_version,
                actor=ACTOR,
                reasoning=reasoning,
                strategy=body.strategy,
                note=body.note,
            )
        except PlanError as exc:
            raise refused(c, "plan.revise", plan_id, exc) from exc
        audit(c, "plan.revise", "ok", {"plan_id": plan_id, "version": v.version.version})
        return view_dict(v)

    return router
