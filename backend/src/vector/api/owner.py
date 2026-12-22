"""Owner personality and behaviour settings (SUPERVISOR DIRECTIVE #7, :mod:`vector.kernel.persona`).

``GET /owner/settings``  the current settings, the options for each field and when they changed
``PUT /owner/settings``  replace them (unknown fields or values are refused with 422)

The settings shape tone, detail, language, depth, initiative and interaction style in every
model prompt; they never touch the safety boundary. Each change is written to Guardian's audit
log with the field names that changed (values are short enum codes, no free text).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from vector.api.data import Ctx
from vector.kernel import persona

ACTOR = "user:owner"


def build_router(api_prefix: str, deps: list[Any]) -> APIRouter:
    router = APIRouter(prefix=f"{api_prefix}/owner", dependencies=deps)

    def store(c: Any) -> persona.OwnerSettingsStore:
        return persona.OwnerSettingsStore(c.db)

    @router.get("/settings")
    def get_settings(c: Ctx) -> dict[str, Any]:
        settings, updated = store(c).load()
        return {
            "settings": settings.model_dump(),
            "defaults": persona.DEFAULT.model_dump(),
            "options": persona.OPTIONS,
            "updated_at": updated,
        }

    @router.put("/settings")
    def put_settings(c: Ctx, body: persona.OwnerSettings) -> dict[str, Any]:
        before = persona.current().model_dump()
        updated = store(c).save(body)
        after = body.model_dump()
        changed = {k: after[k] for k in after if after[k] != before.get(k)}
        c.guardian.audit.append(ACTOR, "owner.settings.update", "ok", {"changed": changed})
        return {"settings": after, "updated_at": updated, "changed": sorted(changed)}

    return router
