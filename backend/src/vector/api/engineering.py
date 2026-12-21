"""Engineering REST routes (token required; the token holder is the owner).

Actions go through the tool service, so Guardian decides them like any other tool call:
``POST /engineering/analyses`` submits ``engineering.analyze`` (whose calculations and
simulations are themselves Guardian-checked tool calls), ``.../compare`` submits
``engineering.compare`` and ``.../verify`` submits ``engineering.verify``. Reads return the
stored analysis (bounded sections, the Markdown report). ``POST /engineering/interpret``
only reads an English/Arabic request into a specification preview; it runs nothing.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field

from vector.api.data import Ctx
from vector.api.safety_gate import guard
from vector.engineering import ANALYZE, COMPARE, FEASIBILITY, VERIFY
from vector.engineering import report as eng_report
from vector.engineering.templates import TEMPLATES
from vector.engineering.understand import interpret
from vector.tools import EngineeringService, ToolError
from vector.tools.engineering import SECTIONS, section

ACTOR = "user:owner"


class AnalyzeBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    problem: dict[str, Any]
    research_id: str | None = Field(default=None, max_length=64)


class CompareBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    weights: dict[str, float] = Field(default_factory=dict)
    exclude: list[str] = Field(default_factory=list, max_length=12)


class VerifyBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claims: list[dict[str, Any]] = Field(default_factory=list, max_length=20)


class MemoryBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str = Field(min_length=1, max_length=64)


class InterpretBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=4000)


def engineering(c: Any) -> EngineeringService:
    svc: EngineeringService | None = c.tools.base.engineering
    if svc is None:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "engineering_unavailable",
                "message": "the engineering engine is not configured",
            },
        )
    return svc


def build_router(api_prefix: str, deps: list[Any]) -> APIRouter:
    router = APIRouter(prefix=f"{api_prefix}/engineering", dependencies=deps)

    def enabled(c: Any) -> None:
        if not c.settings.tools_enabled:
            raise HTTPException(
                status_code=403,
                detail={"code": "tools_disabled", "message": "tools are disabled in this profile"},
            )

    async def run(c: Any, tool_id: str, args: dict[str, Any]) -> dict[str, Any]:
        enabled(c)
        engineering(c)
        try:
            rec = await c.tools.submit(tool_id, args, actor=ACTOR, origin={"api": "engineering"})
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

    def row(c: Any, analysis_id: str) -> Any:
        r = engineering(c).get(analysis_id)
        if r is None:
            raise HTTPException(
                status_code=404,
                detail={"code": "not_found", "message": "no such engineering analysis"},
            )
        return r

    @router.get("/templates")
    def templates() -> dict[str, Any]:
        return {
            "templates": [
                {
                    "name": t.name,
                    "domain": t.domain,
                    "description": t.description,
                    "inputs": [
                        {
                            "name": i.name,
                            "unit": i.unit,
                            "description": i.description,
                            "required": i.required,
                        }
                        for i in t.inputs
                    ],
                    "definitions": [d.model_dump(mode="json") for d in t.definitions],
                    "dynamics": t.dynamics.model_dump(mode="json") if t.dynamics else None,
                    "metrics": [m.model_dump(mode="json") for m in t.metrics],
                    "assumptions": [a.model_dump(mode="json") for a in t.assumptions],
                    "limitations": list(t.limitations),
                }
                for t in TEMPLATES.values()
            ],
            "note": "templates supply equations only; every input value must be supplied",
        }

    @router.post("/interpret")
    def interpret_(body: InterpretBody) -> dict[str, Any]:
        found = interpret(body.text)
        if found is None:
            return {
                "recognised": False,
                "problem": None,
                "message": "not recognised as an engineering request for a built-in template",
            }
        return {
            "recognised": True,
            "language": found.language,
            "rule": found.rule,
            "notes": list(found.notes),
            "problem": found.arguments["problem"],
            "note": "a preview: nothing was run; submit it to POST /engineering/analyses",
        }

    @router.post("/analyses", status_code=201)
    async def create(c: Ctx, body: AnalyzeBody) -> dict[str, Any]:
        guard(c, body.model_dump(mode="json"), "engineering.analyze")
        out = await run(c, ANALYZE, body.model_dump(mode="json", exclude_none=True))
        aid = (out["output"] or {}).get("analysis_id")
        out["analysis"] = eng_report.overview(row(c, aid).record) if aid else None
        return out

    @router.get("/analyses")
    def list_(
        c: Ctx,
        research_id: Annotated[str | None, Query(max_length=64)] = None,
        status: Annotated[str | None, Query(max_length=20)] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict[str, Any]:
        rows = engineering(c).list(
            research_id=research_id, status=status, limit=limit, offset=offset
        )
        return {
            "items": [
                {
                    "analysis_id": r.id,
                    "name": r.name,
                    "domain": r.domain,
                    "status": r.status,
                    "verification_status": r.verification_status,
                    "research_id": r.research_id,
                    "execution_id": r.execution_id,
                    "created_at": r.created_at.isoformat(),
                }
                for r in rows
            ]
        }

    @router.get("/analyses/{analysis_id}")
    def get(c: Ctx, analysis_id: str) -> dict[str, Any]:
        r = row(c, analysis_id)
        return {
            **eng_report.overview(r.record),
            "stages": r.record["stages"],
            "execution_id": r.execution_id,
            "research_id": r.research_id,
            "created_at": r.created_at.isoformat(),
            "sections": list(SECTIONS),
        }

    @router.get("/analyses/{analysis_id}/sections/{name}")
    def get_section(
        c: Ctx,
        analysis_id: str,
        name: Literal[
            "overview",
            "stages",
            "requirements",
            "information",
            "conditions",
            "model",
            "candidates",
            "results",
            "evaluation",
            "comparison",
            "verification",
            "assessment",
            "provenance",
        ],
        candidate: Annotated[str | None, Query(max_length=40)] = None,
    ) -> dict[str, Any]:
        r = row(c, analysis_id)
        try:
            data = section(r.record, name, candidate)
        except ToolError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.to_dict()) from exc
        return {"analysis_id": r.id, "section": name, "data": data, "feasibility": FEASIBILITY}

    @router.get("/analyses/{analysis_id}/report", response_model=None)
    def report(
        c: Ctx,
        analysis_id: str,
        format: Annotated[Literal["markdown", "json"], Query()] = "markdown",
    ) -> PlainTextResponse | dict[str, Any]:
        r = row(c, analysis_id)
        if format == "markdown":
            return PlainTextResponse(eng_report.markdown(r.record), media_type="text/markdown")
        return {"analysis_id": r.id, "record": r.record}

    @router.post("/analyses/{analysis_id}/compare")
    async def compare_(c: Ctx, analysis_id: str, body: CompareBody) -> dict[str, Any]:
        row(c, analysis_id)
        return await run(c, COMPARE, {"analysis_id": analysis_id, **body.model_dump(mode="json")})

    @router.post("/analyses/{analysis_id}/verify")
    async def verify_(c: Ctx, analysis_id: str, body: VerifyBody) -> dict[str, Any]:
        row(c, analysis_id)
        return await run(c, VERIFY, {"analysis_id": analysis_id, "claims": body.claims})

    @router.post("/analyses/{analysis_id}/memory", status_code=201)
    def remember(c: Ctx, analysis_id: str, body: MemoryBody) -> dict[str, Any]:
        """Reference the analysis from a project's memory (the user's action). Conclusions
        become memory candidates: confirm, reject or delete them through /memory."""
        row(c, analysis_id)
        try:
            out = engineering(c).remember(analysis_id, project_id=body.project_id, actor=ACTOR)
        except ToolError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.to_dict()) from exc
        c.guardian.audit.append(
            ACTOR,
            "engineering.memory_reference",
            "ok",
            {"analysis_id": analysis_id, "project_id": body.project_id},
        )
        return out

    @router.get("/analyses/{analysis_id}/memory")
    def memory_references(
        c: Ctx,
        analysis_id: str,
        project_id: Annotated[str | None, Query(max_length=64)] = None,
    ) -> dict[str, Any]:
        row(c, analysis_id)
        try:
            items = engineering(c).memory_references(analysis_id, project_id=project_id)
        except ToolError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.to_dict()) from exc
        return {"analysis_id": analysis_id, "items": items, "feasibility": FEASIBILITY}

    return router
