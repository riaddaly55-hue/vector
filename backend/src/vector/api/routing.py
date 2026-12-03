"""HTTP routes for the Model Router (token-protected, read-mostly, never calls a model).

``POST /router/route`` is a dry run: it evaluates and records a decision but sends nothing
to any provider. Model execution is reserved for the Core, which calls the router in-process
so Guardian authorizes every attempt.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from vector.api.data import Ctx
from vector.router import RouteRequest, RoutingError


def install_error_handlers(app: FastAPI) -> None:
    async def handle(_: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, RoutingError)
        return JSONResponse(status_code=409, content={"detail": str(exc), "error": exc.to_dict()})

    app.add_exception_handler(RoutingError, handle)


def build_router(api_prefix: str, deps: list[Any]) -> APIRouter:
    router = APIRouter(prefix=f"{api_prefix}/router", dependencies=deps)

    @router.post("/route")
    def route(body: RouteRequest, c: Ctx) -> dict[str, Any]:
        record = c.router.route(body)
        return dict(record.model_dump(mode="json"))

    @router.get("/decisions")
    def decisions(
        c: Ctx,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict[str, Any]:
        items = c.router.decisions(limit=limit, offset=offset)
        return {
            "items": [
                r.model_dump(mode="json", exclude={"detail"})
                | {"rejected": len(r.detail.get("evaluation", {}).get("rejected", []))}
                for r in items
            ]
        }

    @router.get("/decisions/{decision_id}")
    def decision(decision_id: str, c: Ctx) -> dict[str, Any]:
        record = c.router.decision(decision_id)
        if record is None:
            raise HTTPException(status_code=404, detail="decision not found")
        return dict(record.model_dump(mode="json"))

    @router.get("/budget")
    def budget(c: Ctx) -> dict[str, Any]:
        return dict(c.router.budget.status())

    @router.get("/roles")
    def roles(c: Ctx) -> dict[str, Any]:
        return dict(c.router.roles())

    return router
