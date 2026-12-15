"""Structural and thermal simulation REST routes (token required; the token holder is the owner).

``POST /simulation-domains/structural`` and ``POST /simulation-domains/thermal`` submit a
``simulation.structural.v0`` / ``simulation.thermal.v0`` specification as the tool
``science.simulate_structural`` / ``science.simulate_thermal`` through the tool service, so
Guardian decides it like any other tool call (there is no path around the pipeline). With
``research_id`` the run is linked to that research through the Research Engine.

Reads: list, overview, specification, the full stored result (displacements, member forces,
temperature field), verification; and the owner's memory reference.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from vector.api.data import Ctx
from vector.api.science import MemoryBody, compute, remember
from vector.persistence.models import ComputationRow
from vector.research import ResearchError
from vector.simulation import DOMAIN_OPERATIONS, STRUCTURAL, THERMAL
from vector.simulation import domain_summary as dom
from vector.tools import ToolError

ACTOR = "user:owner"
OPERATIONS = {"structural": STRUCTURAL, "thermal": THERMAL}


class CreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    specification: dict[str, Any]
    research_id: str | None = Field(default=None, max_length=64)
    purpose: str = Field(default="", max_length=300)
    inputs_from: list[str] = Field(default_factory=list, max_length=50)


def build_router(api_prefix: str, deps: list[Any]) -> APIRouter:
    router = APIRouter(prefix=f"{api_prefix}/simulation-domains", dependencies=deps)

    def row(c: Any, simulation_id: str) -> ComputationRow:
        r = compute(c).get(simulation_id)
        if r is None or r.operation not in DOMAIN_OPERATIONS:
            raise HTTPException(
                status_code=404, detail={"code": "not_found", "message": "no such simulation"}
            )
        return r

    def view(r: ComputationRow) -> dict[str, Any]:
        return {
            **dom.overview(r.record),
            "execution_id": r.execution_id,
            "research_id": r.research_id,
            "context": r.context,
            "note": dom.REALITY,
        }

    async def create(c: Any, operation: str, body: CreateBody) -> dict[str, Any]:
        if not c.settings.tools_enabled:
            raise HTTPException(
                status_code=403,
                detail={"code": "tools_disabled", "message": "tools are disabled in this profile"},
            )
        compute(c)
        if body.research_id is not None:
            try:
                out = await c.research.compute(
                    body.research_id,
                    operation,
                    body.specification,
                    actor=ACTOR,
                    purpose=body.purpose or "simulation",
                    inputs_from=body.inputs_from,
                )
            except ResearchError as exc:
                raise HTTPException(
                    status_code=exc.status, detail={"code": exc.code, "message": exc.message}
                ) from exc
            execution, sid = out["execution"], out["computation_id"]
        else:
            try:
                rec = await c.tools.submit(
                    operation,
                    body.specification,
                    actor=ACTOR,
                    origin={"api": "simulation-domains"},
                )
            except ToolError as exc:
                raise HTTPException(status_code=exc.status, detail=exc.to_dict()) from exc
            out_ = (rec.result or {}).get("output") or {}
            sid = out_.get("computation_id") or (rec.error or {}).get("computation_id")
            execution = {
                "id": rec.id,
                "status": rec.status,
                "approval_id": rec.approval_id,
                "error": rec.error or None,
            }
        c.guardian.audit.append(
            ACTOR,
            "simulation.create",
            execution["status"],
            {"simulation_id": sid, "operation": operation},
        )
        return {"execution": execution, "simulation": view(row(c, sid)) if sid else None}

    @router.post("/structural", status_code=201)
    async def create_structural(c: Ctx, body: CreateBody) -> dict[str, Any]:
        return await create(c, STRUCTURAL, body)

    @router.post("/thermal", status_code=201)
    async def create_thermal(c: Ctx, body: CreateBody) -> dict[str, Any]:
        return await create(c, THERMAL, body)

    @router.get("")
    def list_(
        c: Ctx,
        domain: Literal["structural", "thermal"] | None = None,
        research_id: Annotated[str | None, Query(max_length=64)] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict[str, Any]:
        ops = [OPERATIONS[domain]] if domain else list(DOMAIN_OPERATIONS)
        rows: list[ComputationRow] = []
        for op in ops:
            rows.extend(
                compute(c).list(
                    operation=op, research_id=research_id, limit=limit + offset, offset=0
                )
            )
        rows.sort(key=lambda r: r.created_at, reverse=True)
        return {
            "items": [
                {
                    "simulation_id": r.id,
                    "domain": dom.domain(r.record),
                    "name": (r.record.get("parameters") or {}).get("name"),
                    "status": r.status,
                    "verification_status": r.verification_status,
                    "research_id": r.research_id,
                    "execution_id": r.execution_id,
                    "created_at": r.created_at.isoformat(),
                }
                for r in rows[offset : offset + limit]
            ]
        }

    @router.get("/{simulation_id}")
    def get(c: Ctx, simulation_id: str) -> dict[str, Any]:
        return view(row(c, simulation_id))

    @router.get("/{simulation_id}/specification")
    def specification(c: Ctx, simulation_id: str) -> dict[str, Any]:
        r = row(c, simulation_id)
        rec = r.record
        return {
            "simulation_id": r.id,
            "specification": rec.get("parameters"),
            "original_input": rec.get("original_input"),
            "request_digest": (rec.get("reproducibility") or {}).get("request_digest"),
            "reproducibility": rec.get("reproducibility"),
            "limits": rec.get("limits"),
        }

    @router.get("/{simulation_id}/result")
    def result(c: Ctx, simulation_id: str) -> dict[str, Any]:
        """The full stored result (bounded by the worker's output limit)."""
        r = row(c, simulation_id)
        if r.status != "completed":
            raise HTTPException(
                status_code=409,
                detail={"code": "no_data", "message": f"the simulation {r.status}; no result"},
            )
        return {"simulation_id": r.id, "result": r.record.get("output"), "note": dom.REALITY}

    @router.get("/{simulation_id}/verification")
    def verification(c: Ctx, simulation_id: str) -> dict[str, Any]:
        r = row(c, simulation_id)
        rec = r.record
        out = rec.get("output") or {}
        return {
            "simulation_id": r.id,
            "status": r.status,
            "verification": rec.get("verification"),
            "analytic": out.get("analytic"),
            "diagnostics": out.get("diagnostics"),
            "precision": rec.get("precision"),
            "warnings": rec.get("warnings"),
            "limitations": rec.get("limitations"),
            "assumptions": rec.get("assumptions"),
            "errors": rec.get("errors"),
            "isolation": rec.get("isolation"),
            "note": dom.REALITY,
        }

    @router.post("/{simulation_id}/memory", status_code=201)
    def remember_(c: Ctx, simulation_id: str, body: MemoryBody) -> dict[str, Any]:
        """Reference the simulation from a project's memory (the owner's action)."""
        row(c, simulation_id)
        return remember(c, simulation_id, body.project_id)

    return router
