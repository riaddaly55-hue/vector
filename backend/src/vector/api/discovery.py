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
    ANALYZE_DATASET,
    CAUSAL_ANALYSIS,
    CAUSAL_CHECK,
    COMPARE,
    CRITIQUE,
    DATA_TOOL_IDS,
    GENERATE_HYPOTHESES,
    INVESTIGATE,
    LOCAL_NOVELTY,
    NOT_A_DISCOVERY,
    PLAN_INVESTIGATION,
    RANKING_NOTE,
    REASONING_TOOL_IDS,
    REFINE,
    START,
    TOOL_IDS,
    UNDERSTAND,
)
from vector.discovery.spec import SCHEMA, DiscoverySpec, KnowledgeItem
from vector.discovery.understand import draft_spec, is_discovery_request, language
from vector.tools import DiscoveryService, ToolError
from vector.tools.discovery import UPDATE_STATUS, overview
from vector.tools.discovery_data import AnalyzeDatasetArgs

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


Mode = Literal["rules", "model", "auto"]
_V = r"^[A-Za-z_][A-Za-z0-9_]{0,63}$"


class GenerateBody(_Body):
    mode: Mode = "rules"


class UnderstandBody(_Body):
    text: str = Field(min_length=1, max_length=20_000)
    domain: str = Field(default="other", max_length=40)
    mode: Mode = "rules"


class CausalCheckBody(_Body):
    factor: str = Field(pattern=_V)
    outcome: str = Field(pattern=_V)
    third: str = Field(pattern=_V)


class CompareBody(_Body):
    group: str | None = Field(default=None, pattern=r"^HG[0-9]{1,3}$")
    hypotheses: list[str] | None = Field(default=None, min_length=2, max_length=12)
    scan_models: bool = False


class RefineBody(_Body):
    reason: str = Field(min_length=3, max_length=2000)
    statement: str | None = Field(default=None, min_length=8, max_length=1000)
    conditions: str | None = Field(default=None, max_length=300)
    assumptions: list[str] | None = Field(default=None, max_length=12)
    evidence: list[str] = Field(default_factory=list, max_length=20)


class CritiqueBody(_Body):
    hypotheses: list[str] | None = Field(default=None, max_length=30)
    claim: str | None = Field(default=None, min_length=1, max_length=20_000)
    mode: Mode = "rules"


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

    async def run(
        c: Any, tool_id: str, args: dict[str, Any], *, engine: bool = True
    ) -> dict[str, Any]:
        enabled(c)
        if engine:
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
            "tools": [*TOOL_IDS, UPDATE_STATUS, *REASONING_TOOL_IDS],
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
            "data_tools": list(DATA_TOOL_IDS),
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

    @router.post("/datasets/analyze", response_model=None)
    async def analyze_dataset(
        c: Ctx,
        body: AnalyzeDatasetArgs,
        format: Annotated[Literal["json", "markdown"], Query()] = "json",
    ) -> Any:
        """Pattern discovery on an inline table or a workspace file (read-only; Guardian checks
        discovery.analysis, and fs.read on the file when a path is given). Nothing is stored."""
        out = await run(
            c, ANALYZE_DATASET, body.model_dump(mode="json", exclude_none=True), engine=False
        )
        if format == "markdown" and out["output"]:
            return PlainTextResponse(out["output"]["markdown"], media_type="text/markdown")
        return out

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
    async def generate(
        c: Ctx, discovery_id: str, body: GenerateBody | None = None
    ) -> dict[str, Any]:
        """Rule-based hypotheses; ``mode`` "model"/"auto" also asks the configured reasoning
        model for labelled, unverified proposals (rules results stand if it is unavailable)."""
        row(c, discovery_id)
        args: dict[str, Any] = {"discovery_id": discovery_id}
        if body is not None and body.mode != "rules":
            args["mode"] = body.mode
        return await run(c, GENERATE_HYPOTHESES, args)

    @router.post("/understand")
    async def understand_(c: Ctx, body: UnderstandBody) -> dict[str, Any]:
        """Semantic frame (variables, relationships, constraints, ambiguity, missing
        information) and a draft specification. Nothing is stored."""
        return await run(c, UNDERSTAND, body.model_dump(mode="json"))

    @router.get("/projects/{discovery_id}/causal")
    async def causal_(
        c: Ctx,
        discovery_id: str,
        pair: Annotated[list[str] | None, Query(max_length=2)] = None,
    ) -> dict[str, Any]:
        row(c, discovery_id)
        args: dict[str, Any] = {"discovery_id": discovery_id}
        if pair:
            if len(pair) != 2:
                raise HTTPException(
                    status_code=422,
                    detail={"code": "invalid_pair", "message": "give two variables"},
                )
            args["pair"] = pair
        return await run(c, CAUSAL_ANALYSIS, args)

    @router.post("/projects/{discovery_id}/causal-checks", status_code=201)
    async def causal_check_(c: Ctx, discovery_id: str, body: CausalCheckBody) -> dict[str, Any]:
        row(c, discovery_id)
        return await run(c, CAUSAL_CHECK, {"discovery_id": discovery_id, **body.model_dump()})

    @router.post("/projects/{discovery_id}/compare")
    async def compare_(c: Ctx, discovery_id: str, body: CompareBody) -> dict[str, Any]:
        row(c, discovery_id)
        return await run(
            c, COMPARE, {"discovery_id": discovery_id, **body.model_dump(exclude_none=True)}
        )

    @router.post("/projects/{discovery_id}/hypotheses/{hypothesis}/refine", status_code=201)
    async def refine_(
        c: Ctx, discovery_id: str, hypothesis: str, body: RefineBody
    ) -> dict[str, Any]:
        row(c, discovery_id)
        return await run(
            c,
            REFINE,
            {
                "discovery_id": discovery_id,
                "hypothesis": hypothesis,
                **body.model_dump(exclude_none=True),
            },
        )

    @router.get("/projects/{discovery_id}/hypotheses/{hypothesis}/lineage")
    def lineage_(c: Ctx, discovery_id: str, hypothesis: str) -> dict[str, Any]:
        row(c, discovery_id)
        try:
            chain = discovery(c).lineage(discovery_id, hypothesis)
        except ToolError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.to_dict()) from exc
        if not chain:
            raise HTTPException(
                status_code=404, detail={"code": "not_found", "message": "no such hypothesis"}
            )
        return {"discovery_id": discovery_id, "hypothesis": hypothesis, "lineage": chain}

    @router.post("/critique")
    async def critique_text_(c: Ctx, body: CritiqueBody) -> dict[str, Any]:
        if not body.claim:
            raise HTTPException(
                status_code=422,
                detail={"code": "claim_required", "message": "give the claim to critique"},
            )
        return await run(c, CRITIQUE, body.model_dump(mode="json", exclude_none=True))

    @router.post("/projects/{discovery_id}/critique")
    async def critique_(c: Ctx, discovery_id: str, body: CritiqueBody) -> dict[str, Any]:
        row(c, discovery_id)
        return await run(
            c,
            CRITIQUE,
            {"discovery_id": discovery_id, **body.model_dump(mode="json", exclude_none=True)},
        )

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
