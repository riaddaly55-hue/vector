"""Secrets vault REST routes (token required; the token holder is the owner).

Store, list and delete provider keys and proxy credentials in the encrypted vault
(``vector.guardian.vault``). A stored value is never returned: listing shows names, where each
key currently comes from (environment or vault) and whether a restart is needed. Every change is
audited with the secret's name only.
"""

from __future__ import annotations

import contextlib
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from vector.api.data import Ctx
from vector.guardian.vault import SecretsVault, VaultError
from vector.kernel.config import SECRET_FIELDS

ACTOR = "user:owner"


class SetBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: SecretStr = Field(min_length=1, max_length=4096)


def _vault(c: Any) -> SecretsVault:
    vault: SecretsVault = c.vault
    return vault


def build_router(api_prefix: str, deps: list[Any]) -> APIRouter:
    router = APIRouter(prefix=f"{api_prefix}/vault", dependencies=deps)

    def refused(c: Any, action: str, name: str | None, exc: VaultError) -> HTTPException:
        c.guardian.audit.append(ACTOR, action, "refused", {"name": name, "code": exc.code})
        return HTTPException(exc.status, detail={"code": exc.code, "message": exc.message})

    def sources(c: Any) -> dict[str, str]:
        """Where each key the running gateway uses comes from (never the value)."""
        stored: set[str] = set()
        with contextlib.suppress(VaultError):
            stored = set(_vault(c).names())
        out = {}
        for name in sorted(SECRET_FIELDS):
            in_use = getattr(c.settings, name, None) is not None
            if not in_use:
                out[name] = "stored, restart to use" if name in stored else "not set"
            else:
                out[name] = "vault" if name in getattr(c, "vault_loaded", ()) else "environment"
        return out

    @router.get("")
    def status(c: Ctx) -> dict[str, Any]:
        try:
            st = _vault(c).status()
        except VaultError as exc:
            raise HTTPException(
                exc.status, detail={"code": exc.code, "message": exc.message}
            ) from None
        return {**st, "in_use": sources(c)}

    @router.put("/{name}")
    def put(name: str, body: SetBody, c: Ctx) -> dict[str, Any]:
        try:
            _vault(c).set(name, body.value.get_secret_value())
        except VaultError as exc:
            raise refused(c, "vault.set", name, exc) from None
        shadowed = getattr(c.settings, name, None) is not None and name not in getattr(
            c, "vault_loaded", ()
        )
        c.guardian.audit.append(ACTOR, "vault.set", "ok", {"name": name})
        return {
            "name": name,
            "stored": True,
            "restart_required": True,
            "shadowed_by_environment": shadowed,
        }

    @router.delete("/{name}")
    def delete(name: str, c: Ctx) -> dict[str, Any]:
        try:
            removed = _vault(c).delete(name)
        except VaultError as exc:
            raise refused(c, "vault.delete", name, exc) from None
        if not removed:
            c.guardian.audit.append(
                ACTOR, "vault.delete", "refused", {"name": name, "code": "not_found"}
            )
            raise HTTPException(
                404, detail={"code": "not_found", "message": f"{name} is not stored"}
            )
        c.guardian.audit.append(ACTOR, "vault.delete", "ok", {"name": name})
        return {"name": name, "deleted": True, "restart_required": True}

    return router
