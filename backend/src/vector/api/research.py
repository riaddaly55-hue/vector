"""Research REST routes (token required; the token holder is the owner).

Read: list research projects, inspect a research project, runs (every stage output, evidence,
claims, contradictions, hypotheses), the report (JSON or Markdown), sources and extracted
documents.

Changes (off when ``research_enabled`` is false): start research, continue it (a new run with
the same specification), upload a document (stored as untrusted), resolve the research's
pending network retrievals (Guardian ``resolve`` as the user, then the tool service runs the
approved execution through its full pipeline), record the user's verdict on evidence, and run a
``math.*``/``science.*`` tool for the research (a linked calculation, never evidence).
Resolving approvals additionally needs ``admin_actions_enabled``, like Guardian's endpoint.
"""

from __future__ import annotations

import base64
import binascii
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field

from vector.api.data import Ctx
from vector.guardian import USER, ApprovalStatus, PermissionDenied
from vector.research import ResearchEngine, ResearchError
from vector.tools import ToolError

ACTOR = "user:owner"
MAX_UPLOAD = 10 * 1024 * 1024


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Options(_Body):
    max_sources: int | None = Field(default=None, ge=1, le=20)
    mode: Literal["rules", "model"] = "rules"
    agents: bool = True


class CreateBody(_Body):
    question: str = Field(min_length=1, max_length=4000)
    project_id: str | None = Field(default=None, max_length=64)
    privacy: Literal["public", "personal", "confidential"] = "personal"
    options: Options = Field(default_factory=Options)
    # Return the running run at once instead of waiting; poll GET /research/runs/{id}.
    background: bool = False


class ContinueBody(_Body):
    options: Options = Field(default_factory=Options)
    background: bool = False


class UploadBody(_Body):
    filename: str = Field(min_length=1, max_length=200)
    content_base64: str = Field(min_length=1, max_length=(MAX_UPLOAD * 4) // 3 + 8)


class ApprovalsBody(_Body):
    approve: list[str] = Field(default_factory=list, max_length=50)
    deny: list[str] = Field(default_factory=list, max_length=50)


class ComputeBody(_Body):
    tool_id: str = Field(min_length=1, max_length=64, pattern=r"^(math|science)\.[a-z_]+$")
    arguments: dict[str, Any]
    purpose: str = Field(min_length=1, max_length=300)
    inputs_from: list[str] = Field(default_factory=list, max_length=50)


class EvidenceBody(_Body):
    status: Literal["user_verified", "rejected", "established_fact"]
    note: str = Field(default="", max_length=500)


def eng(c: Any) -> ResearchEngine:
    e: ResearchEngine = c.research
    return e


def build_router(api_prefix: str, deps: list[Any]) -> APIRouter:
    router = APIRouter(prefix=f"{api_prefix}/research", dependencies=deps)

    def fail(c: Any, action: str, exc: ResearchError | ToolError, **ids: Any) -> HTTPException:
        c.guardian.audit.append(ACTOR, action, "refused", {**ids, "code": exc.code})
        detail = (
            exc.to_dict()
            if isinstance(exc, ToolError)
            else {"code": exc.code, "message": exc.message}
        )
        return HTTPException(status_code=exc.status, detail=detail)

    def require_enabled(c: Any) -> None:
        if not c.settings.research_enabled:
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "research_disabled",
                    "message": "starting or changing research is disabled in this profile",
                },
            )

    @router.get("")
    def list_research(
        c: Ctx,
        project_id: str | None = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
    ) -> dict[str, Any]:
        return {
            "items": eng(c).index(project_id=project_id, limit=limit),
            "enabled": c.settings.research_enabled,
        }

    @router.post("", status_code=201)
    async def create(c: Ctx, body: CreateBody) -> dict[str, Any]:
        require_enabled(c)
        try:
            out = await eng(c).create(
                body.question,
                actor=ACTOR,
                project_id=body.project_id,
                privacy=body.privacy,
                options=body.options.model_dump(),
                background=body.background,
            )
        except ResearchError as exc:
            raise fail(c, "research.create", exc) from exc
        c.guardian.audit.append(
            ACTOR,
            "research.create",
            "ok",
            {"research_id": out["run"]["research_id"], "run_id": out["run"]["id"]},
        )
        return out

    @router.get("/sources/{source_id}")
    def source(
        c: Ctx, source_id: str, around: Annotated[int | None, Query(ge=0)] = None
    ) -> dict[str, Any]:
        try:
            return eng(c).source(source_id, around=around)
        except ResearchError as exc:
            raise HTTPException(status_code=exc.status, detail={"code": exc.code}) from exc

    @router.get("/runs/{run_id}")
    def run(c: Ctx, run_id: str) -> dict[str, Any]:
        try:
            return eng(c).get_run(run_id)
        except ResearchError as exc:
            raise HTTPException(status_code=exc.status, detail={"code": exc.code}) from exc

    @router.get("/runs/{run_id}/report", response_model=None)
    def report(
        c: Ctx, run_id: str, format: Literal["json", "markdown"] = "json"
    ) -> dict[str, Any] | PlainTextResponse:
        try:
            view = eng(c).get_run(run_id)
        except ResearchError as exc:
            raise HTTPException(status_code=exc.status, detail={"code": exc.code}) from exc
        rep = view["report"]
        if rep is None:
            raise HTTPException(status_code=404, detail={"code": "no_report"})
        if format == "markdown":
            return PlainTextResponse(rep["markdown"], media_type="text/markdown; charset=utf-8")
        return {k: v for k, v in rep.items() if k != "markdown"}

    @router.patch("/evidence/{evidence_id}")
    def evidence(c: Ctx, evidence_id: str, body: EvidenceBody) -> dict[str, Any]:
        require_enabled(c)
        try:
            out = eng(c).set_evidence_status(evidence_id, body.status, actor=ACTOR, note=body.note)
        except ResearchError as exc:
            raise fail(c, "research.evidence", exc, evidence_id=evidence_id) from exc
        c.guardian.audit.append(
            ACTOR, "research.evidence", "ok", {"evidence_id": evidence_id, "status": body.status}
        )
        return out

    @router.get("/{research_id}")
    def get(c: Ctx, research_id: str) -> dict[str, Any]:
        try:
            out = eng(c).get(research_id)
        except ResearchError as exc:
            raise HTTPException(status_code=exc.status, detail={"code": exc.code}) from exc
        out["pending_approvals"] = [
            {"execution_id": e, "approval_id": a or None}
            for e, a in eng(c).pending_executions(research_id).items()
        ]
        return out

    @router.post("/{research_id}/continue")
    async def continue_(c: Ctx, research_id: str, body: ContinueBody) -> dict[str, Any]:
        require_enabled(c)
        try:
            out = await eng(c).run(
                research_id,
                actor=ACTOR,
                options=body.options.model_dump(),
                background=body.background,
            )
        except ResearchError as exc:
            raise fail(c, "research.continue", exc, research_id=research_id) from exc
        c.guardian.audit.append(
            ACTOR,
            "research.continue",
            "ok",
            {"research_id": research_id, "run_id": out["run"]["id"]},
        )
        return out

    @router.post("/{research_id}/computations")
    async def compute(c: Ctx, research_id: str, body: ComputeBody) -> dict[str, Any]:
        """Run a math.*/science.* tool for this research (through the tool service, so
        Guardian decides it) and link the computation as a calculation, kept apart from
        evidence and findings."""
        require_enabled(c)
        try:
            out = await eng(c).compute(
                research_id,
                body.tool_id,
                body.arguments,
                actor=ACTOR,
                purpose=body.purpose,
                inputs_from=body.inputs_from,
            )
        except (ResearchError, ToolError) as exc:
            raise fail(c, "research.compute", exc, research_id=research_id) from exc
        c.guardian.audit.append(
            ACTOR,
            "research.compute",
            out["execution"]["status"],
            {"research_id": research_id, "computation_id": out["computation_id"]},
        )
        return out

    @router.post("/{research_id}/documents", status_code=201)
    def upload(c: Ctx, research_id: str, body: UploadBody) -> dict[str, Any]:
        require_enabled(c)
        try:
            data = base64.b64decode(body.content_base64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise HTTPException(status_code=422, detail={"code": "invalid_base64"}) from exc
        if len(data) > MAX_UPLOAD:
            raise HTTPException(status_code=413, detail={"code": "too_large"})
        try:
            out = eng(c).upload(research_id, body.filename, data, actor=ACTOR)
        except ResearchError as exc:
            raise fail(c, "research.upload", exc, research_id=research_id) from exc
        c.guardian.audit.append(
            ACTOR, "research.upload", "ok", {"research_id": research_id, "source_id": out["id"]}
        )
        return out

    @router.post("/{research_id}/approvals")
    async def approvals(c: Ctx, research_id: str, body: ApprovalsBody) -> dict[str, Any]:
        """Approve or deny this research's pending retrievals. Approval goes through Guardian
        as the user; an approved execution then runs through the tool service pipeline."""
        require_enabled(c)
        if not c.settings.admin_actions_enabled:
            c.guardian.audit.append(
                ACTOR, "research.approvals", "denied", {"reason": "admin actions disabled"}
            )
            raise HTTPException(status_code=403, detail="administrative actions are disabled")
        pending = eng(c).pending_executions(research_id)
        unknown = [e for e in [*body.approve, *body.deny] if e not in pending]
        if unknown:
            raise HTTPException(
                status_code=404,
                detail={
                    "code": "not_pending",
                    "message": "not a pending execution of this research",
                    "execution_ids": unknown[:10],
                },
            )
        results: list[dict[str, Any]] = []
        for eid, approve in [*((e, True) for e in body.approve), *((e, False) for e in body.deny)]:
            approval_id = pending[eid]
            try:
                if approval_id:
                    try:
                        c.guardian.resolve(approval_id, approve, by=USER)
                    except PermissionDenied:
                        # a stale (expired) approval cannot be decided any more: the execution
                        # is recorded as expired below and never runs; anything else is refused
                        found = c.guardian.get_approval(approval_id)
                        if found is None or found.status is not ApprovalStatus.EXPIRED:
                            raise
                        c.guardian.audit.append(
                            ACTOR,
                            "approval.resolve",
                            "refused",
                            {"approval_id": approval_id, "reason": "expired", "approve": approve},
                        )
                # Both outcomes go through the tool service: an approved execution runs, a
                # denied (or expired) one is recorded as refused (or expired) without running,
                # so it leaves the pending list and nothing is fetched.
                rec = await c.tools.execute_approved(eid, by=ACTOR)
                status = "denied" if rec.status == "refused" else rec.status
                results.append({"execution_id": eid, "status": status})
            except ToolError as exc:
                results.append({"execution_id": eid, "status": "failed", "error": exc.code})
            except KeyError:
                results.append(
                    {"execution_id": eid, "status": "failed", "error": "approval_not_found"}
                )
        return {"results": results, "next": "continue the research to use the retrieved sources"}

    return router
