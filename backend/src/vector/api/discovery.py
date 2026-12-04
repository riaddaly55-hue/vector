"""Discovery REST routes (token required; the token holder is the owner).

Every action that changes a discovery project goes through the tool service, so Guardian
decides it (``discovery.analysis``) and each investigation's calculations are separate
Guardian-checked tool calls. Reading a stored project, its report and its transition log reads
the store. Deleting a project and referencing it from memory are explicit owner actions and
are audited.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field

from vector.api.data import Ctx
from vector.discovery import (
    ADD_KNOWLEDGE,
    GENERATE_HYPOTHESES,
    INVESTIGATE,
    LOCAL_NOVELTY,
    NOT_A_DISCOVERY,
    PLAN_INVESTIGATION,
    RANKING_NOTE,
    START,
    TOOL_IDS,
)
from vector.discovery.spec import SCHEMA, DiscoverySpec, KnowledgeItem
from vector.discovery.understand import draft_spec, is_discovery_request, language
from vector.tools import DiscoveryService, ToolError
from vector.tools.discovery import UPDATE_STATUS, overview

ACTOR = "user:owner"


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StartBody(_Body):
    spec: DiscoverySpec
    research_id: str | None = Field(default=None, max_length=64)


class InvestigateBody(_Body):
    steps: list[str] | None = Field(default=None, max_length=8)


class StatusBody(_Body):
    status: Literal[
        "under_investigation",
        "supported",
        "contradicted",
        "inconclusive",
        "rejected",
        "confirmed_in_scope",
    ]
    reason: str = Field(default="", max_length=2000)
    scope: str = Field(default="", max_length=2000)
    limitations: list[str] = Field(default_factory=list, max_length=20)


class KnowledgeBody(_Body):
    item: KnowledgeItem
    evidence_for: str | None = Field(default=None, pattern=r"^H[0-9]{1,3}$")
    outcome: Literal["supports", "contradicts"] | None = None
    source: Literal["source", "measurement"] | None = None


class MemoryBody(_Body):
    project_id: str = Field(min_length=1, max_length=64)


class InterpretBody(_Body):
    text: str = Field(min_length=1, max_length=20_000)
    domain: str = Field(default="other", max_length=40)


def discovery(c: Any) -> DiscoveryService:
    svc: DiscoveryService | None = c.tools.base.discovery
    if svc is None:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "discovery_unavailable",
                "message": "the discovery engine is not configured",
            },
        )
    return svc


def _brief(r: Any) -> dict[str, Any]:
    return {
        "discovery_id": r.id,
        "name": r.name,
        "domain": r.domain,
        "language": r.language,
        "status": r.status,
        "spec_digest": r.spec_digest,
        "research_id": r.research_id,
        "execution_id": r.execution_id,
        "actor": r.actor,
        "version": r.version,
        "created_at": r.created_at.isoformat(),
        "updated_at": r.updated_at.isoformat(),
    }


def build_router(api_prefix: str, deps: list[Any]) -> APIRouter:
    router = APIRouter(prefix=f"{api_prefix}/discovery", dependencies=deps)

    def enabled(c: Any) -> None:
        if not c.settings.tools_enabled:
            raise HTTPException(
                status_code=403,
                detail={"code": "tools_disabled", "message": "tools are disabled in this profile"},
            )

    async def run(c: Any, tool_id: str, args: dict[str, Any]) -> dict[str, Any]:
        enabled(c)
        discovery(c)
        try:
            rec = await c.tools.submit(tool_id, args, actor=ACTOR, origin={"api": "discovery"})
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

    def row(c: Any, discovery_id: str) -> Any:
        r = discovery(c).get(discovery_id)
        if r is None:
            raise HTTPException(
                status_code=404,
                detail={"code": "not_found", "message": "no such discovery project"},
            )
        return r

    @router.get("/capabilities")
    def capabilities() -> dict[str, Any]:
        return {
            "tools": [*TOOL_IDS, UPDATE_STATUS],
            "schema": SCHEMA,
            "knowledge_kinds": [
                "established",
                "source_supported",
                "derived",
                "assumption",
                "hypothesis",
                "unknown",
            ],
            "statuses": [
                "proposed",
                "under_investigation",
                "supported",
                "contradicted",
                "inconclusive",
                "rejected",
                "confirmed_in_scope",
            ],
            "computational_tools": [
                "science.statistics",
                "science.evaluate_model",
                "math.equivalent",
                "science.simulate_ode",
                "engineering.analyze",
                "programming.inspect_project",
            ],
            "runs_experiments": False,
            "statements": [NOT_A_DISCOVERY, LOCAL_NOVELTY, RANKING_NOTE],
        }

    @router.post("/interpret")
    def interpret_(body: InterpretBody) -> dict[str, Any]:
        """Recognise a discovery request and draft a minimal specification (nothing runs; the
        draft holds no knowledge items: facts and evidence come from the user or research)."""
        return {
            "is_discovery_request": is_discovery_request(body.text),
            "language": language(body.text),
            "draft_spec": draft_spec(body.text, body.domain),
            "note": "a draft only: nothing was run",
        }

    @router.post("/projects", status_code=201)
    async def start(c: Ctx, body: StartBody) -> dict[str, Any]:
        return await run(c, START, body.model_dump(mode="json", exclude_none=True))

    @router.get("/projects")
    def list_(
        c: Ctx,
        research_id: Annotated[str | None, Query(max_length=64)] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict[str, Any]:
        rows = discovery(c).list(research_id=research_id, limit=limit, offset=offset)
        return {"items": [_brief(r) for r in rows]}

    @router.get("/projects/{discovery_id}")
    def get(c: Ctx, discovery_id: str) -> dict[str, Any]:
        r = row(c, discovery_id)
        return {**_brief(r), "overview": overview(r), "state": r.state}

    @router.delete("/projects/{discovery_id}", status_code=204, response_model=None)
    def delete(c: Ctx, discovery_id: str) -> None:
        row(c, discovery_id)
        try:
            discovery(c).delete(discovery_id, actor=ACTOR)
        except ToolError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.to_dict()) from exc
        c.guardian.audit.append(ACTOR, "discovery.delete", "ok", {"discovery_id": discovery_id})

    @router.get("/projects/{discovery_id}/transitions")
    def transitions(c: Ctx, discovery_id: str) -> dict[str, Any]:
        row(c, discovery_id)
        return {
            "items": [t.model_dump(mode="json") for t in discovery(c).transitions(discovery_id)]
        }

    @router.post("/projects/{discovery_id}/hypotheses")
    async def generate(c: Ctx, discovery_id: str) -> dict[str, Any]:
        row(c, discovery_id)
        return await run(c, GENERATE_HYPOTHESES, {"discovery_id": discovery_id})

    @router.post("/projects/{discovery_id}/hypotheses/{hypothesis}/plan")
    async def plan(c: Ctx, discovery_id: str, hypothesis: str) -> dict[str, Any]:
        row(c, discovery_id)
        return await run(
            c, PLAN_INVESTIGATION, {"discovery_id": discovery_id, "hypothesis": hypothesis}
        )

    @router.post("/projects/{discovery_id}/hypotheses/{hypothesis}/investigate")
    async def investigate(
        c: Ctx, discovery_id: str, hypothesis: str, body: InvestigateBody
    ) -> dict[str, Any]:
        row(c, discovery_id)
        return await run(
            c,
            INVESTIGATE,
            {
                "discovery_id": discovery_id,
                "hypothesis": hypothesis,
                **({"steps": body.steps} if body.steps else {}),
            },
        )

    @router.post("/projects/{discovery_id}/hypotheses/{hypothesis}/status")
    async def status(
        c: Ctx, discovery_id: str, hypothesis: str, body: StatusBody
    ) -> dict[str, Any]:
        row(c, discovery_id)
        return await run(
            c,
            UPDATE_STATUS,
            {
                "discovery_id": discovery_id,
                "hypothesis": hypothesis,
                **body.model_dump(mode="json"),
            },
        )

    @router.post("/projects/{discovery_id}/knowledge", status_code=201)
    async def add_knowledge(c: Ctx, discovery_id: str, body: KnowledgeBody) -> dict[str, Any]:
        row(c, discovery_id)
        return await run(
            c,
            ADD_KNOWLEDGE,
            {"discovery_id": discovery_id, **body.model_dump(mode="json", exclude_none=True)},
        )

    @router.get("/projects/{discovery_id}/report", response_model=None)
    def report(
        c: Ctx,
        discovery_id: str,
        format: Annotated[Literal["markdown", "json"], Query()] = "markdown",
    ) -> PlainTextResponse | JSONResponse:
        row(c, discovery_id)
        rep = discovery(c).report(discovery_id)
        if format == "markdown":
            return PlainTextResponse(rep["markdown"], media_type="text/markdown")
        rep.pop("markdown")
        return JSONResponse(rep)

    @router.post("/projects/{discovery_id}/memory", status_code=201)
    def remember(c: Ctx, discovery_id: str, body: MemoryBody) -> dict[str, Any]:
        """Reference the project from a project's memory (the user's action): a system
        record, open hypotheses as candidates, user-confirmed-in-scope results as the user's
        confirmed knowledge with scope and limitations."""
        row(c, discovery_id)
        try:
            out = discovery(c).remember(discovery_id, project_id=body.project_id, actor=ACTOR)
        except ToolError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.to_dict()) from exc
        c.guardian.audit.append(
            ACTOR,
            "discovery.memory_reference",
            "ok",
            {"discovery_id": discovery_id, "project_id": body.project_id},
        )
        return out

    @router.get("/projects/{discovery_id}/memory")
    def memory_references(
        c: Ctx,
        discovery_id: str,
        project_id: Annotated[str | None, Query(max_length=64)] = None,
    ) -> dict[str, Any]:
        row(c, discovery_id)
        try:
            items = discovery(c).memory_references(discovery_id, project_id=project_id)
        except ToolError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.to_dict()) from exc
        return {"discovery_id": discovery_id, "items": items}

    return router
