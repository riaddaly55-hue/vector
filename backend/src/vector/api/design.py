"""Parametric design REST routes (token required; the token holder is the owner).

Every action that changes a design goes through the tool service, so Guardian decides it
(``design.analysis``) and each calculation and simulation is a separate Guardian-checked tool
call. Reading a stored design, its versions and its report reads the store. Deleting a design
and adding a memory reference are explicit, audited owner actions.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from vector.api.data import Ctx
from vector.api.safety_gate import guard
from vector.design import TOOL_IDS
from vector.design import configs as d_configs
from vector.design import project as d_project
from vector.design.report import TITLES
from vector.design.spec import SCHEMA
from vector.tools import DesignService, ToolError
from vector.tools.design import (
    CREATE,
    EVALUATE,
    GENERATE,
    MAX_CALLS,
    NOT_MANUFACTURING,
    OPTIMIZE,
    SENSITIVITY,
    UPDATE,
    VERIFY,
    CreateArgs,
    EvaluateArgs,
    GenerateArgs,
    OptimizeArgs,
    SensitivityArgs,
    UpdateArgs,
    overview,
)

ACTOR = "user:owner"


class UpdateBody(UpdateArgs):
    design_id: str | None = None  # type: ignore[assignment]  # taken from the path


class GenerateBody(GenerateArgs):
    design_id: str | None = None  # type: ignore[assignment]


class EvaluateBody(EvaluateArgs):
    design_id: str | None = None  # type: ignore[assignment]


class SensitivityBody(SensitivityArgs):
    design_id: str | None = None  # type: ignore[assignment]


class OptimizeBody(OptimizeArgs):
    design_id: str | None = None  # type: ignore[assignment]


class MemoryBody(BaseModel):
    project_id: str = Field(min_length=1, max_length=64)


def design(c: Any) -> DesignService:
    svc: DesignService | None = c.tools.base.design
    if svc is None:
        raise HTTPException(
            status_code=503,
            detail={"code": "design_unavailable", "message": "the design engine is not configured"},
        )
    return svc


def _brief(r: Any) -> dict[str, Any]:
    return {
        "design_id": r.id,
        "name": r.name,
        "status": r.status,
        "concept_id": r.concept_id,
        "architecture_id": r.architecture_id,
        "spec_version": r.spec_version,
        "spec_digest": r.spec_digest,
        "actor": r.actor,
        "created_at": r.created_at.isoformat(),
        "updated_at": r.updated_at.isoformat(),
    }


def build_router(api_prefix: str, deps: list[Any]) -> APIRouter:
    router = APIRouter(prefix=f"{api_prefix}/design", dependencies=deps)

    def enabled(c: Any) -> None:
        if not c.settings.tools_enabled:
            raise HTTPException(
                status_code=403,
                detail={"code": "tools_disabled", "message": "tools are disabled in this profile"},
            )

    async def run(c: Any, tool_id: str, args: dict[str, Any]) -> dict[str, Any]:
        enabled(c)
        design(c)
        try:
            rec = await c.tools.submit(tool_id, args, actor=ACTOR, origin={"api": "design"})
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

    def row(c: Any, design_id: str) -> Any:
        r = design(c).get(design_id)
        if r is None:
            raise HTTPException(
                status_code=404, detail={"code": "not_found", "message": "no such design"}
            )
        return r

    def body(b: Any, design_id: str) -> dict[str, Any]:
        data: dict[str, Any] = b.model_dump(mode="json", exclude_none=True)
        data["design_id"] = design_id
        return data

    @router.get("/capabilities")
    def capabilities(c: Ctx) -> dict[str, Any]:
        return {
            "tools": list(TOOL_IDS),
            "schema": SCHEMA,
            "lifecycle": list(d_project.STATES),
            "parameter_origins": [
                "user_supplied",
                "measured",
                "manufacturer_specified",
                "source_derived",
                "calculated",
                "estimated",
                "assumed",
                "unknown",
            ],
            "verification_levels": [
                "structurally_valid",
                "mathematically_evaluated",
                "numerically_verified",
                "engineering_constraints_satisfied",
                "experimentally_demonstrated",
            ],
            "limits": {
                "configurations_per_generation": d_configs.MAX_CONFIGS,
                "configurations_per_version": d_configs.MAX_TOTAL,
                "nested_calls_per_tool_call": MAX_CALLS,
            },
            "report_sections": len(TITLES),
            "available_engines": sorted(design(c).available()),
            "note": NOT_MANUFACTURING,
        }

    @router.post("/projects", status_code=201)
    async def create(c: Ctx, b: CreateArgs) -> dict[str, Any]:
        guard(c, b.model_dump(mode="json"), "design.create")
        return await run(c, CREATE, b.model_dump(mode="json", exclude_none=True, by_alias=True))

    @router.get("/projects")
    def list_(
        c: Ctx,
        concept_id: str | None = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict[str, Any]:
        items = design(c).list(concept_id=concept_id, limit=limit, offset=offset)
        return {"items": [_brief(r) for r in items]}

    @router.get("/projects/{design_id}")
    def get(c: Ctx, design_id: str) -> dict[str, Any]:
        r = row(c, design_id)
        return {**_brief(r), "overview": overview(r), "state": r.state}

    @router.delete("/projects/{design_id}", status_code=204, response_model=None)
    def delete(c: Ctx, design_id: str) -> None:
        enabled(c)
        try:
            design(c).delete(design_id, actor=ACTOR)
        except ToolError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.to_dict()) from exc
        c.guardian.audit.append(ACTOR, "design.delete", "ok", {"design_id": design_id})

    @router.get("/projects/{design_id}/versions")
    def versions(c: Ctx, design_id: str) -> dict[str, Any]:
        row(c, design_id)
        return {
            "items": [
                {
                    "spec_version": v.spec_version,
                    "spec_digest": v.spec_digest,
                    "actor": v.actor,
                    "reason": v.reason,
                    "spec": v.spec,
                    "created_at": v.created_at.isoformat(),
                }
                for v in design(c).versions(design_id)
            ]
        }

    @router.post("/projects/{design_id}/update")
    async def update(c: Ctx, design_id: str, b: UpdateBody) -> dict[str, Any]:
        row(c, design_id)
        return await run(c, UPDATE, body(b, design_id))

    @router.post("/projects/{design_id}/generate")
    async def generate(c: Ctx, design_id: str, b: GenerateBody) -> dict[str, Any]:
        row(c, design_id)
        return await run(c, GENERATE, body(b, design_id))

    @router.post("/projects/{design_id}/evaluate")
    async def evaluate(c: Ctx, design_id: str, b: EvaluateBody) -> dict[str, Any]:
        row(c, design_id)
        return await run(c, EVALUATE, body(b, design_id))

    @router.post("/projects/{design_id}/sensitivity")
    async def sensitivity(c: Ctx, design_id: str, b: SensitivityBody) -> dict[str, Any]:
        row(c, design_id)
        return await run(c, SENSITIVITY, body(b, design_id))

    @router.post("/projects/{design_id}/optimize")
    async def optimize(c: Ctx, design_id: str, b: OptimizeBody) -> dict[str, Any]:
        row(c, design_id)
        return await run(c, OPTIMIZE, body(b, design_id))

    @router.post("/projects/{design_id}/verify")
    async def verify(c: Ctx, design_id: str) -> dict[str, Any]:
        row(c, design_id)
        return await run(c, VERIFY, {"design_id": design_id})

    @router.post("/projects/{design_id}/memory")
    def remember(c: Ctx, design_id: str, b: MemoryBody) -> dict[str, Any]:
        enabled(c)
        row(c, design_id)
        try:
            out = design(c).remember(design_id, project_id=b.project_id, actor=ACTOR)
        except ToolError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.to_dict()) from exc
        c.guardian.audit.append(ACTOR, "design.memory", "ok", {"design_id": design_id})
        return out

    @router.get("/projects/{design_id}/report", response_model=None)
    def report(c: Ctx, design_id: str, format: Literal["json", "markdown"] = "markdown") -> Any:
        row(c, design_id)
        rep = design(c).report(design_id)
        if format == "markdown":
            return PlainTextResponse(rep["markdown"], media_type="text/markdown; charset=utf-8")
        return rep

    return router
