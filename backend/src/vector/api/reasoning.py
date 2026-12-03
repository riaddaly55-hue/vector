"""Reasoning Engine REST routes (token required). Read-only, plus a deterministic structuring
endpoint that calls no model and stores nothing. Analyses are run through the chat socket
(``chat.send`` with ``mode``), where the full Core lifecycle and Guardian apply."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from vector.api.data import Ctx
from vector.reasoning import catalogue


class StructureBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content: str = Field(min_length=1, max_length=200_000)
    context: str | None = Field(default=None, max_length=100_000)


def build_router(api_prefix: str, deps: list[Any]) -> APIRouter:
    router = APIRouter(prefix=f"{api_prefix}/reasoning", dependencies=deps)

    @router.get("/strategies")
    def strategies() -> dict[str, Any]:
        """Every strategy with its real status: implemented, partial or planned."""
        return {"items": catalogue()}

    @router.post("/structure")
    def structure(body: StructureBody, c: Ctx) -> dict[str, Any]:
        """Stages 1-5 only (rules): no model call, nothing stored."""
        p = c.core.structure(body.content, context=body.context)
        return {
            "problem": p.rep.model_dump(mode="json"),
            "stages": [s.model_dump(mode="json") for s in p.stages],
            "strategy": p.strategy.info(),
            "applied": [s.id for s in p.applied],
            "route": {"task": p.task.value, "complexity": p.complexity},
            "model_called": False,
        }

    @router.get("")
    def records(
        c: Ctx,
        conversation_id: Annotated[str | None, Query(max_length=64)] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict[str, Any]:
        items = c.core.reasoning_records(
            conversation_id=conversation_id, limit=limit, offset=offset
        )
        return {"items": [r.model_dump(mode="json", exclude={"problem", "result"}) for r in items]}

    @router.get("/{reasoning_id}")
    def record(reasoning_id: str, c: Ctx) -> dict[str, Any]:
        found = c.core.reasoning_record(reasoning_id)
        if found is None:
            raise HTTPException(status_code=404, detail="reasoning record not found")
        rec, stages = found
        return {
            **rec.model_dump(mode="json"),
            "stages": [s.model_dump(mode="json") for s in stages],
        }

    return router
