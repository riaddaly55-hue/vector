"""Concept-to-Reality REST routes (token required; the token holder is the owner).

Every action that changes a concept project goes through the tool service, so Guardian decides
it (``concepts.analysis``) and each evaluation's calculations, simulations and engineering
analyses are separate Guardian-checked tool calls. Reading a stored project, its report and its
transition log reads the store. Deleting a project is an explicit, audited owner action.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import PlainTextResponse

from vector.api.data import Ctx
from vector.api.safety_gate import guard
from vector.api.science import MemoryBody
from vector.concepts import evidence as c_evidence
from vector.concepts import lifecycle
from vector.concepts import research as c_research
from vector.concepts.spec import SCHEMA
from vector.tools import ConceptService, ToolError
from vector.tools.concepts import (
    ALL_TOOL_IDS,
    ARCHITECTURES,
    ASSESS,
    ASSIST,
    CREATE,
    DECOMPOSE,
    EVALUATE,
    NOT_AN_INVENTION,
    PROTOTYPE,
    RESEARCH,
    UPDATE_STATUS,
    AssessArgs,
    AssistArgs,
    CreateArgs,
    DecomposeArgs,
    EvaluateArgs,
    PrototypeArgs,
    ResearchArgs,
    StatusArgs,
    overview,
)

ACTOR = "user:owner"


class CreateBody(CreateArgs):
    pass


class DecomposeBody(DecomposeArgs):
    concept_id: str | None = None  # type: ignore[assignment]  # taken from the path


class AssessBody(AssessArgs):
    concept_id: str | None = None  # type: ignore[assignment]


class EvaluateBody(EvaluateArgs):
    concept_id: str | None = None  # type: ignore[assignment]


class PrototypeBody(PrototypeArgs):
    concept_id: str | None = None  # type: ignore[assignment]


class StatusBody(StatusArgs):
    concept_id: str | None = None  # type: ignore[assignment]


class AssistBody(AssistArgs):
    concept_id: str | None = None  # type: ignore[assignment]


class ResearchBody(ResearchArgs):
    concept_id: str | None = None  # type: ignore[assignment]


def concepts(c: Any) -> ConceptService:
    svc: ConceptService | None = c.tools.base.concepts
    if svc is None:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "concepts_unavailable",
                "message": "the concept engine is not configured",
            },
        )
    return svc


def _brief(r: Any) -> dict[str, Any]:
    return {
        "concept_id": r.id,
        "name": r.name,
        "language": r.language,
        "status": r.status,
        "spec_digest": r.spec_digest,
        "execution_id": r.execution_id,
        "actor": r.actor,
        "version": r.version,
        "created_at": r.created_at.isoformat(),
        "updated_at": r.updated_at.isoformat(),
    }


def build_router(api_prefix: str, deps: list[Any]) -> APIRouter:
    router = APIRouter(prefix=f"{api_prefix}/concepts", dependencies=deps)

    def enabled(c: Any) -> None:
        if not c.settings.tools_enabled:
            raise HTTPException(
                status_code=403,
                detail={"code": "tools_disabled", "message": "tools are disabled in this profile"},
            )

    async def run(c: Any, tool_id: str, args: dict[str, Any]) -> dict[str, Any]:
        enabled(c)
        concepts(c)
        try:
            rec = await c.tools.submit(tool_id, args, actor=ACTOR, origin={"api": "concepts"})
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

    def row(c: Any, concept_id: str) -> Any:
        r = concepts(c).get(concept_id)
        if r is None:
            raise HTTPException(
                status_code=404,
                detail={"code": "not_found", "message": "no such concept project"},
            )
        return r

    def body(b: Any, concept_id: str) -> dict[str, Any]:
        data: dict[str, Any] = b.model_dump(mode="json", exclude_none=True)
        data["concept_id"] = concept_id
        return data

    @router.get("/capabilities")
    def capabilities(c: Ctx) -> dict[str, Any]:
        return {
            "tools": list(ALL_TOOL_IDS),
            "schema": SCHEMA,
            "lifecycle": list(lifecycle.STATES),
            "user_only_states": sorted(lifecycle.USER_ONLY),
            "classifications": [
                "established_engineering_feasibility",
                "plausible_extension",
                "theoretically_conceivable_unresolved",
                "conflicts_with_established_principles",
                "insufficient_information",
            ],
            "feasibility_levels": [
                "conceptual",
                "mathematical",
                "numerical",
                "engineering",
                "experimental",
            ],
            "report_sections": 18,
            "model_assistance": {
                "schema": "concept.model.v1",
                "tasks": ["interpretation", "architectures"],
                "router_configured": concepts(c).router is not None,
                "fallback": "rule-based results",
            },
            "research": {
                "categories": list(c_research.CATEGORIES),
                "enabled": c.settings.research_enabled,
                "novelty": c_research.NOVELTY_NOTE,
            },
            "evidence_tiers": list(c_evidence.TIERS),
            "note": NOT_AN_INVENTION,
        }

    @router.post("/projects", status_code=201)
    async def create(c: Ctx, b: CreateBody) -> dict[str, Any]:
        guard(c, b.model_dump(mode="json"), "concepts.create")
        return await run(c, CREATE, b.model_dump(mode="json", exclude_none=True))

    @router.get("/projects")
    def list_(
        c: Ctx,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict[str, Any]:
        return {"items": [_brief(r) for r in concepts(c).list(limit=limit, offset=offset)]}

    @router.get("/projects/{concept_id}")
    def get(c: Ctx, concept_id: str) -> dict[str, Any]:
        r = row(c, concept_id)
        return {**_brief(r), "overview": overview(r), "state": r.state}

    @router.delete("/projects/{concept_id}", status_code=204, response_model=None)
    def delete(c: Ctx, concept_id: str) -> None:
        enabled(c)
        try:
            concepts(c).delete(concept_id, actor=ACTOR)
        except ToolError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.to_dict()) from exc
        c.guardian.audit.append(ACTOR, "concepts.delete", "ok", {"concept_id": concept_id})

    @router.post("/projects/{concept_id}/memory", status_code=201)
    def remember(c: Ctx, concept_id: str, body: MemoryBody) -> dict[str, Any]:
        """Reference the investigation from a project's memory (the owner's action)."""
        try:
            out = concepts(c).remember(
                concept_id, project_id=body.project_id, actor=ACTOR, memory=c.core.memory
            )
        except ToolError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.to_dict()) from exc
        c.guardian.audit.append(
            ACTOR,
            "concepts.memory_reference",
            "ok",
            {"concept_id": concept_id, "project_id": body.project_id},
        )
        return out

    @router.get("/projects/{concept_id}/transitions")
    def transitions(c: Ctx, concept_id: str) -> dict[str, Any]:
        return {
            "items": [
                {**t.record, "id": t.id, "created_at": t.created_at.isoformat()}
                for t in concepts(c).transitions(concept_id)
            ]
        }

    @router.post("/projects/{concept_id}/decompose")
    async def decompose(c: Ctx, concept_id: str, b: DecomposeBody) -> dict[str, Any]:
        row(c, concept_id)
        return await run(c, DECOMPOSE, body(b, concept_id))

    @router.post("/projects/{concept_id}/assess")
    async def assess(c: Ctx, concept_id: str, b: AssessBody) -> dict[str, Any]:
        row(c, concept_id)
        return await run(c, ASSESS, body(b, concept_id))

    @router.post("/projects/{concept_id}/architectures")
    async def architectures(c: Ctx, concept_id: str) -> dict[str, Any]:
        row(c, concept_id)
        return await run(c, ARCHITECTURES, {"concept_id": concept_id})

    @router.post("/projects/{concept_id}/evaluate")
    async def evaluate(c: Ctx, concept_id: str, b: EvaluateBody) -> dict[str, Any]:
        row(c, concept_id)
        return await run(c, EVALUATE, body(b, concept_id))

    @router.post("/projects/{concept_id}/prototype")
    async def prototype(c: Ctx, concept_id: str, b: PrototypeBody) -> dict[str, Any]:
        row(c, concept_id)
        return await run(c, PROTOTYPE, body(b, concept_id))

    @router.post("/projects/{concept_id}/status")
    async def status(c: Ctx, concept_id: str, b: StatusBody) -> dict[str, Any]:
        row(c, concept_id)
        return await run(c, UPDATE_STATUS, body(b, concept_id))

    @router.post("/projects/{concept_id}/assist")
    async def assist(c: Ctx, concept_id: str, b: AssistBody) -> dict[str, Any]:
        row(c, concept_id)
        return await run(c, ASSIST, body(b, concept_id))

    @router.post("/projects/{concept_id}/research")
    async def research(c: Ctx, concept_id: str, b: ResearchBody) -> dict[str, Any]:
        row(c, concept_id)
        if b.action == "start" and not c.settings.research_enabled:
            raise HTTPException(
                status_code=403,
                detail={"code": "research_disabled", "message": "research is disabled"},
            )
        return await run(c, RESEARCH, body(b, concept_id))

    @router.get("/projects/{concept_id}/report", response_model=None)
    def report(c: Ctx, concept_id: str, format: Literal["json", "markdown"] = "markdown") -> Any:
        row(c, concept_id)
        rep = concepts(c).report(concept_id)
        if format == "markdown":
            return PlainTextResponse(rep["markdown"], media_type="text/markdown; charset=utf-8")
        return rep

    return router
