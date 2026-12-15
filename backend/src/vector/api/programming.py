"""Programming Intelligence REST routes (token required; the token holder is the owner).

Every action goes through the tool service, so Guardian decides it like any other tool call
(``fs.read`` on the analysed directory plus ``programming.analysis``; ``fs.write`` on every
target for ``POST /programming/patches/{id}/apply``). Nothing here executes project code.
``POST /programming/interpret`` only reads a request into proposed tool calls; it runs nothing.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field

from vector.api.data import Ctx
from vector.programming import (
    ANALYZE_CODE,
    APPLY_PATCH,
    DIAGNOSE,
    GIT_BRANCH,
    GIT_COMMIT,
    GIT_DIFF,
    GIT_LOG,
    GIT_STATUS,
    INSPECT_PROJECT,
    NOT_EXECUTED,
    PROPOSE_PATCH,
    RUN_TESTS,
    TOOL_IDS,
    VALIDATE_PATCH,
    VERIFY,
    WORKFLOW_EXECUTE,
    WORKFLOW_PLAN,
    WORKFLOW_ROLLBACK,
    WORKFLOW_TOOL_IDS,
)
from vector.programming import report as prog_report
from vector.programming.understand import interpret
from vector.tools import ProgrammingService, ToolError

ACTOR = "user:owner"
KINDS = (
    "project",
    "analysis",
    "diagnosis",
    "patch",
    "verification",
    "test_run",
    "workflow",
    "git_commit",
)
Kind = Literal[
    "project",
    "analysis",
    "diagnosis",
    "patch",
    "verification",
    "test_run",
    "workflow",
    "git_commit",
]


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class InspectBody(_Body):
    path: str = Field(default=".", min_length=1, max_length=1024)
    research_id: str | None = Field(default=None, max_length=64)


class AnalyzeBody(InspectBody):
    scope: list[str] = Field(default_factory=list, max_length=20)
    objective: str | None = Field(default=None, max_length=2000)
    targets: list[str] = Field(default_factory=list, max_length=20)


class DiagnoseBody(InspectBody):
    error_text: str = Field(default="", max_length=20_000)
    description: str = Field(default="", max_length=4000)


class PatchBody(_Body):
    path: str = Field(default=".", min_length=1, max_length=1024)
    issue: str | None = Field(default=None, max_length=2000)
    edits: list[dict[str, Any]] = Field(default_factory=list, max_length=20)
    expected_behavior: str | None = Field(default=None, max_length=2000)
    potential_regressions: list[str] = Field(default_factory=list, max_length=20)
    verification_plan: list[str] = Field(default_factory=list, max_length=20)
    diagnosis_id: str | None = Field(default=None, max_length=64)
    hypothesis_id: str | None = Field(default=None, max_length=8)


class VerifyBody(InspectBody):
    scope: list[str] = Field(default_factory=list, max_length=20)
    changed: list[str] = Field(default_factory=list, max_length=50)
    patch_id: str | None = Field(default=None, max_length=64)


class ApplyBody(_Body):
    confirm: Literal[True]


class Note(_Body):
    kind: Literal["architecture_decision", "design_preference"]
    text: str = Field(min_length=1, max_length=2000)


class MemoryBody(_Body):
    project_id: str = Field(min_length=1, max_length=64)
    notes: list[Note] = Field(default_factory=list, max_length=10)


class TestRunBody(_Body):
    path: str = Field(default=".", min_length=1, max_length=1024)
    command: list[str] | None = Field(default=None, max_length=30)
    interpreter: Literal["auto", "vector", "project_venv"] = "auto"
    timeout_s: float = Field(default=120.0, gt=0, le=280)
    max_output_kb: int = Field(default=1024, ge=4, le=4096)


class BranchBody(_Body):
    path: str = Field(default=".", min_length=1, max_length=1024)
    name: str = Field(min_length=1, max_length=100)
    confirm: Literal[True]


class CommitBody(_Body):
    message: str | None = Field(default=None, max_length=5000)
    branch: str | None = Field(default=None, max_length=100)
    author_name: str = Field(default="VECTOR", min_length=1, max_length=100)
    author_email: str = Field(default="vector@localhost", min_length=3, max_length=200)
    confirm: Literal[True]


class WorkflowBody(_Body):
    path: str | None = Field(default=None, max_length=1024)
    patch_id: str | None = Field(default=None, max_length=64)
    diagnosis_id: str | None = Field(default=None, max_length=64)
    hypothesis_id: str | None = Field(default=None, max_length=8)
    command: list[str] | None = Field(default=None, max_length=30)
    interpreter: Literal["auto", "vector", "project_venv"] = "auto"
    branch: str | None = Field(default=None, max_length=100)
    commit_message: str | None = Field(default=None, max_length=5000)
    author_name: str = Field(default="VECTOR", min_length=1, max_length=100)
    author_email: str = Field(default="vector@localhost", min_length=3, max_length=200)
    timeout_s: float = Field(default=90.0, gt=0, le=120)


class ConfirmBody(_Body):
    confirm: Literal[True]


class InterpretBody(_Body):
    text: str = Field(min_length=1, max_length=20_000)


def programming(c: Any) -> ProgrammingService:
    svc: ProgrammingService | None = c.tools.base.programming
    if svc is None:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "programming_unavailable",
                "message": "the programming engine is not configured",
            },
        )
    return svc


def _brief(r: Any) -> dict[str, Any]:
    return {
        "record_id": r.id,
        "kind": r.kind,
        "name": r.name,
        "status": r.status,
        "root": r.root,
        "snapshot_digest": r.snapshot_digest,
        "research_id": r.research_id,
        "parent_id": r.parent_id,
        "execution_id": r.execution_id,
        "actor": r.actor,
        "created_at": r.created_at.isoformat(),
        "updated_at": r.updated_at.isoformat(),
    }


def build_router(api_prefix: str, deps: list[Any]) -> APIRouter:
    router = APIRouter(prefix=f"{api_prefix}/programming", dependencies=deps)

    def enabled(c: Any) -> None:
        if not c.settings.tools_enabled:
            raise HTTPException(
                status_code=403,
                detail={"code": "tools_disabled", "message": "tools are disabled in this profile"},
            )

    async def run(c: Any, tool_id: str, args: dict[str, Any]) -> dict[str, Any]:
        enabled(c)
        programming(c)
        try:
            rec = await c.tools.submit(tool_id, args, actor=ACTOR, origin={"api": "programming"})
        except ToolError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.to_dict()) from exc
        c.guardian.audit.append(ACTOR, f"{tool_id}.request", rec.status, {"execution_id": rec.id})
        return {
            "execution": {
                "id": rec.id,
                "status": rec.status,
                "approval_id": rec.approval_id,
                "error": rec.error or None,
            },
            "output": (rec.result or {}).get("output"),
        }

    def row(c: Any, record_id: str, kind: str | None = None) -> Any:
        r = programming(c).get(record_id)
        if r is None or (kind is not None and r.kind != kind):
            raise HTTPException(
                status_code=404,
                detail={"code": "not_found", "message": f"no such programming {kind or 'record'}"},
            )
        return r

    @router.get("/capabilities")
    def capabilities() -> dict[str, Any]:
        return {
            "tools": list(TOOL_IDS),
            "workflow_tools": list(WORKFLOW_TOOL_IDS),
            "languages": {
                "fully_parsed": ["python", "json", "yaml", "toml"],
                "partially_parsed": ["typescript", "javascript", "markdown"],
                "textually_inspected": ["other text files"],
            },
            "static_tools_execute_code": False,
            "executes_code": True,
            "execution_requires_approval": True,
            "execution_tools": [
                RUN_TESTS,
                GIT_BRANCH,
                GIT_COMMIT,
                WORKFLOW_EXECUTE,
                WORKFLOW_ROLLBACK,
            ],
            "network_isolation": "best-effort (Linux network namespace when the kernel "
            "allows it; reported per run)",
            "statement": NOT_EXECUTED
            + " The workflow tools run the project's tests and git only after the owner "
            "approves each call.",
        }

    @router.post("/interpret")
    def interpret_(body: InterpretBody) -> dict[str, Any]:
        found = interpret(body.text)
        return {
            "proposals": [
                {
                    "tool_id": p.tool_id,
                    "arguments": p.arguments,
                    "rule": p.rule,
                    "language": p.language,
                    "notes": list(p.notes),
                }
                for p in found
            ],
            "note": "proposals only: nothing was run",
        }

    @router.post("/projects", status_code=201)
    async def inspect(c: Ctx, body: InspectBody) -> dict[str, Any]:
        return await run(c, INSPECT_PROJECT, body.model_dump(mode="json", exclude_none=True))

    @router.post("/analyses", status_code=201)
    async def analyze(c: Ctx, body: AnalyzeBody) -> dict[str, Any]:
        return await run(c, ANALYZE_CODE, body.model_dump(mode="json", exclude_none=True))

    @router.post("/diagnoses", status_code=201)
    async def diagnose(c: Ctx, body: DiagnoseBody) -> dict[str, Any]:
        return await run(c, DIAGNOSE, body.model_dump(mode="json", exclude_none=True))

    @router.post("/patches", status_code=201)
    async def propose(c: Ctx, body: PatchBody) -> dict[str, Any]:
        return await run(c, PROPOSE_PATCH, body.model_dump(mode="json", exclude_none=True))

    @router.post("/patches/{patch_id}/validate")
    async def validate(c: Ctx, patch_id: str) -> dict[str, Any]:
        row(c, patch_id, "patch")
        return await run(c, VALIDATE_PATCH, {"patch_id": patch_id})

    @router.post("/patches/{patch_id}/apply")
    async def apply(c: Ctx, patch_id: str, body: ApplyBody) -> dict[str, Any]:
        """Write the patch (explicit owner action; Guardian checks fs.write per target).
        Refused when any target changed since the proposal."""
        row(c, patch_id, "patch")
        return await run(c, APPLY_PATCH, {"patch_id": patch_id, "confirm": body.confirm})

    @router.post("/verifications", status_code=201)
    async def verify(c: Ctx, body: VerifyBody) -> dict[str, Any]:
        return await run(c, VERIFY, body.model_dump(mode="json", exclude_none=True))

    # ---- development workflow (tests and git) ---------------------------------------------
    # Every call returns the tool execution; the ones that run a process come back
    # "awaiting_approval" with an approval id: the owner grants it through
    # POST /guardian/approvals/{id} and runs it with POST /tools/executions/{id}/execute.

    @router.post("/test-runs", status_code=201)
    async def run_tests(c: Ctx, body: TestRunBody) -> dict[str, Any]:
        return await run(c, RUN_TESTS, body.model_dump(mode="json", exclude_none=True))

    @router.get("/git/status")
    async def git_status(
        c: Ctx, path: Annotated[str, Query(min_length=1, max_length=1024)] = "."
    ) -> dict[str, Any]:
        return await run(c, GIT_STATUS, {"path": path})

    @router.get("/git/diff")
    async def git_diff(
        c: Ctx,
        path: Annotated[str, Query(min_length=1, max_length=1024)] = ".",
        base: Annotated[str | None, Query(max_length=100)] = None,
        staged: bool = False,
    ) -> dict[str, Any]:
        args: dict[str, Any] = {"path": path, "staged": staged}
        if base:
            args["base"] = base
        return await run(c, GIT_DIFF, args)

    @router.get("/git/log")
    async def git_log(
        c: Ctx,
        path: Annotated[str, Query(min_length=1, max_length=1024)] = ".",
        limit: Annotated[int, Query(ge=1, le=200)] = 20,
    ) -> dict[str, Any]:
        return await run(c, GIT_LOG, {"path": path, "limit": limit})

    @router.post("/git/branches", status_code=201)
    async def git_branch(c: Ctx, body: BranchBody) -> dict[str, Any]:
        return await run(c, GIT_BRANCH, body.model_dump(mode="json"))

    @router.post("/patches/{patch_id}/commit", status_code=201)
    async def git_commit(c: Ctx, patch_id: str, body: CommitBody) -> dict[str, Any]:
        row(c, patch_id, "patch")
        args = {"patch_id": patch_id, **body.model_dump(mode="json", exclude_none=True)}
        return await run(c, GIT_COMMIT, args)

    @router.post("/workflows", status_code=201)
    async def plan_workflow(c: Ctx, body: WorkflowBody) -> dict[str, Any]:
        return await run(c, WORKFLOW_PLAN, body.model_dump(mode="json", exclude_none=True))

    @router.post("/workflows/{workflow_id}/execute")
    async def execute_workflow(c: Ctx, workflow_id: str, body: ConfirmBody) -> dict[str, Any]:
        row(c, workflow_id, "workflow")
        return await run(c, WORKFLOW_EXECUTE, {"workflow_id": workflow_id, "confirm": True})

    @router.post("/workflows/{workflow_id}/rollback")
    async def rollback_workflow(c: Ctx, workflow_id: str, body: ConfirmBody) -> dict[str, Any]:
        row(c, workflow_id, "workflow")
        return await run(c, WORKFLOW_ROLLBACK, {"workflow_id": workflow_id, "confirm": True})

    @router.get("/records")
    def list_(
        c: Ctx,
        kind: Annotated[Kind | None, Query()] = None,
        research_id: Annotated[str | None, Query(max_length=64)] = None,
        status: Annotated[str | None, Query(max_length=30)] = None,
        parent_id: Annotated[str | None, Query(max_length=64)] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict[str, Any]:
        rows = programming(c).list(
            kind=kind,
            research_id=research_id,
            status=status,
            parent_id=parent_id,
            limit=limit,
            offset=offset,
        )
        return {"items": [_brief(r) for r in rows]}

    @router.get("/records/{record_id}")
    def get(c: Ctx, record_id: str) -> dict[str, Any]:
        r = row(c, record_id)
        return {**_brief(r), "record": r.record}

    @router.get("/records/{record_id}/report", response_model=None)
    def report(
        c: Ctx,
        record_id: str,
        format: Annotated[Literal["markdown", "text"], Query()] = "markdown",
    ) -> PlainTextResponse:
        r = row(c, record_id)
        if format == "markdown":
            return PlainTextResponse(
                prog_report.markdown(r.kind, r.record), media_type="text/markdown"
            )
        return PlainTextResponse(prog_report.text(r.kind, r.record))

    @router.post("/records/{record_id}/memory", status_code=201)
    def remember(c: Ctx, record_id: str, body: MemoryBody) -> dict[str, Any]:
        """Reference the record from a project's memory (the user's action). Findings become
        memory candidates; the notes are the user's own decisions and preferences."""
        row(c, record_id)
        try:
            out = programming(c).remember(
                record_id,
                project_id=body.project_id,
                actor=ACTOR,
                notes=[n.model_dump() for n in body.notes],
            )
        except ToolError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.to_dict()) from exc
        c.guardian.audit.append(
            ACTOR,
            "programming.memory_reference",
            "ok",
            {"record_id": record_id, "project_id": body.project_id, "notes": len(body.notes)},
        )
        return out

    @router.get("/records/{record_id}/memory")
    def memory_references(
        c: Ctx,
        record_id: str,
        project_id: Annotated[str | None, Query(max_length=64)] = None,
    ) -> dict[str, Any]:
        row(c, record_id)
        try:
            items = programming(c).memory_references(record_id, project_id=project_id)
        except ToolError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.to_dict()) from exc
        return {"record_id": record_id, "items": items}

    return router
