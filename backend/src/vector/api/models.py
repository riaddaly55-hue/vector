"""HTTP routes for providers, the model catalog and the usage ledger (token-protected).

Listing providers never contacts them. Health checks and model discovery make outbound
(non-billed) requests, so they are explicit, audited, and disabled in the preview profile.
There is deliberately no generation endpoint yet: generation arrives with the Core (Phase 03)
through ``ModelClient``, which authorizes every call with Guardian.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from vector.api.data import Ctx
from vector.providers import ErrorKind, ProviderError

_STATUS = {
    ErrorKind.NOT_CONFIGURED: 409,
    ErrorKind.FORBIDDEN: 403,
    ErrorKind.TIMEOUT: 504,
}


def install_error_handlers(app: FastAPI) -> None:
    async def handle(_: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, ProviderError)
        return JSONResponse(
            status_code=_STATUS.get(exc.kind, 502),
            content={"detail": str(exc), "error": exc.to_dict()},
        )

    app.add_exception_handler(ProviderError, handle)


def build_router(api_prefix: str, deps: list[Any]) -> APIRouter:
    router = APIRouter(prefix=api_prefix, dependencies=deps)

    def outbound_allowed(c: Any, action: str, provider_id: str) -> None:
        if not c.settings.admin_actions_enabled:
            c.guardian.audit.append(
                "user:owner",
                action,
                "denied",
                {"provider": provider_id, "reason": "admin actions disabled"},
            )
            raise HTTPException(status_code=403, detail="administrative actions are disabled")

    @router.get("/providers")
    def providers(c: Ctx) -> dict[str, Any]:
        return {"items": c.models.registry.describe()}

    @router.post("/providers/{provider_id}/health")
    async def provider_health(provider_id: str, c: Ctx) -> dict[str, Any]:
        outbound_allowed(c, "provider.health", provider_id)
        status = await c.models.registry.check(provider_id)
        c.guardian.audit.append(
            "user:owner", "provider.health", status.state, {"provider": provider_id}
        )
        return dict(status.model_dump(mode="json"))

    @router.post("/providers/{provider_id}/models/refresh")
    async def refresh_models(provider_id: str, c: Ctx) -> dict[str, Any]:
        outbound_allowed(c, "provider.models.refresh", provider_id)
        count = await c.models.refresh_models(provider_id)
        c.guardian.audit.append(
            "user:owner",
            "provider.models.refresh",
            "ok",
            {"provider": provider_id, "models": count},
        )
        return {"provider": provider_id, "models": count}

    @router.get("/models")
    def models(
        c: Ctx, provider: Annotated[str | None, Query(max_length=64)] = None
    ) -> dict[str, Any]:
        configured = set(c.models.registry.ids())
        return {
            "items": [
                {**m.model_dump(mode="json"), "provider_configured": m.provider in configured}
                for m in c.models.catalog.list(provider)
            ]
        }

    @router.get("/usage")
    def usage(
        c: Ctx,
        provider: Annotated[str | None, Query(max_length=64)] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict[str, Any]:
        with c.db.read() as uow:
            items = uow.usage.list(provider=provider, limit=limit, offset=offset)
        return {"items": [r.model_dump(mode="json") for r in items]}

    @router.get("/usage/summary")
    def usage_summary(
        c: Ctx, since: Annotated[str | None, Query(max_length=40)] = None
    ) -> dict[str, Any]:
        with c.db.read() as uow:
            rows = uow.usage.summary(since=since)
        return {
            "since": since,
            "items": list(rows),
            "note": "token totals are provider-reported; cost is 'unknown' unless a sourced "
            "price is configured in models.yaml",
        }

    return router


__all__ = ["Depends", "build_router", "install_error_handlers"]
