"""HTTP routes for projects, conversations and messages (token-protected).

Destructive operations (deletes, backups) additionally require ``admin_actions_enabled``
(off in the ``preview`` profile) and are written to the Guardian audit log. Database
restore is deliberately CLI-only.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Annotated, Any, Literal

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from vector.persistence import (
    ConflictError,
    DatabaseCorruptError,
    MigrationError,
    NotFoundError,
    PersistenceError,
    SchemaVersionError,
)
from vector.persistence.models import (
    ConversationCreate,
    ConversationUpdate,
    MessageCreate,
    ProjectCreate,
    ProjectUpdate,
)

if TYPE_CHECKING:
    from vector.api.app import AppContext

Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0, le=1_000_000)]
StatusFilter = Literal["active", "archived"] | None


def _ctx(request: Request) -> Any:
    return request.app.state.ctx


# Module level so FastAPI can resolve the (postponed) annotation. Typed as Any to avoid an
# import cycle with vector.api.app; the object is always an AppContext.
Ctx = Annotated[Any, Depends(_ctx)]


def install_error_handlers(app: FastAPI) -> None:
    statuses: list[tuple[type[PersistenceError], int]] = [
        (NotFoundError, 404),
        (ConflictError, 409),
        (DatabaseCorruptError, 503),
        (SchemaVersionError, 503),
        (MigrationError, 503),
        (PersistenceError, 500),
    ]
    for exc_type, code in statuses:
        app.add_exception_handler(exc_type, _handler(code))


def _handler(code: int) -> Callable[[Request, Exception], Any]:
    async def handle(_: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(status_code=code, content={"detail": str(exc)})

    return handle


def build_router(api_prefix: str, deps: list[Any]) -> APIRouter:
    router = APIRouter(prefix=api_prefix, dependencies=deps)

    def require_admin(c: AppContext, action: str) -> None:
        if not c.settings.admin_actions_enabled:
            c.guardian.audit.append(
                "user:owner", action, "denied", {"reason": "admin actions disabled"}
            )
            raise HTTPException(status_code=403, detail="administrative actions are disabled")

    # ---- database ---------------------------------------------------------------------

    @router.get("/database/status")
    def db_status(c: Ctx) -> dict[str, Any]:
        report = c.db.check(full=False)
        return {
            **report.to_dict(),
            "path_name": c.db.path.name,
            "backups": len(c.db.list_backups()),
        }

    @router.post("/database/backup")
    def db_backup(c: Ctx) -> dict[str, Any]:
        require_admin(c, "database.backup")
        path = c.db.backup(reason="manual")
        c.guardian.audit.append("user:owner", "database.backup", "ok", {"file": path.name})
        return {"file": path.name}

    # ---- projects ---------------------------------------------------------------------

    @router.get("/projects")
    def list_projects(
        c: Ctx, status: StatusFilter = None, limit: Limit = 50, offset: Offset = 0
    ) -> dict[str, Any]:
        items = c.conversations.list_projects(status=status, limit=limit, offset=offset)
        return {"items": [p.model_dump(mode="json") for p in items]}

    @router.post("/projects", status_code=201)
    def create_project(body: ProjectCreate, c: Ctx) -> dict[str, Any]:
        project = c.conversations.create_project(body)
        c.guardian.audit.append("user:owner", "project.create", "ok", {"id": project.id})
        return dict(project.model_dump(mode="json"))

    @router.get("/projects/{project_id}")
    def get_project(project_id: str, c: Ctx) -> dict[str, Any]:
        return dict(c.conversations.get_project(project_id).model_dump(mode="json"))

    @router.patch("/projects/{project_id}")
    def update_project(project_id: str, body: ProjectUpdate, c: Ctx) -> dict[str, Any]:
        before = str(c.conversations.get_project(project_id).metadata.get("privacy", "personal"))
        if body.metadata is not None and "privacy" not in body.metadata:
            # a metadata write that does not name the privacy keeps it: a local-only mark is
            # removed only explicitly ("privacy": "personal"), never by omission
            body = body.model_copy(update={"metadata": {**body.metadata, "privacy": before}})
        project = c.conversations.update_project(project_id, body)
        after = str(project.metadata.get("privacy", "personal"))
        if after != before:
            c.guardian.audit.append(
                "user:owner",
                "project.privacy",
                "ok",
                {"id": project_id, "from": before, "to": after},
            )
        return dict(project.model_dump(mode="json"))

    @router.delete("/projects/{project_id}", status_code=204)
    def delete_project(project_id: str, c: Ctx) -> None:
        require_admin(c, "project.delete")
        c.conversations.delete_project(project_id)
        c.guardian.audit.append("user:owner", "project.delete", "ok", {"id": project_id})

    # ---- conversations ----------------------------------------------------------------

    @router.get("/conversations")
    def list_conversations(
        c: Ctx,
        project_id: Annotated[str | None, Query(max_length=64)] = None,
        status: StatusFilter = None,
        limit: Limit = 50,
        offset: Offset = 0,
    ) -> dict[str, Any]:
        items = c.conversations.list_conversations(
            project_id=project_id, status=status, limit=limit, offset=offset
        )
        return {"items": [x.model_dump(mode="json") for x in items]}

    @router.post("/conversations", status_code=201)
    def create_conversation(body: ConversationCreate, c: Ctx) -> dict[str, Any]:
        conversation = c.conversations.create_conversation(body)
        c.guardian.audit.append("user:owner", "conversation.create", "ok", {"id": conversation.id})
        return dict(conversation.model_dump(mode="json"))

    @router.get("/conversations/{conversation_id}")
    def get_conversation(conversation_id: str, c: Ctx) -> dict[str, Any]:
        return dict(c.conversations.get_conversation(conversation_id).model_dump(mode="json"))

    @router.patch("/conversations/{conversation_id}")
    def update_conversation(
        conversation_id: str, body: ConversationUpdate, c: Ctx
    ) -> dict[str, Any]:
        updated = c.conversations.update_conversation(conversation_id, body)
        return dict(updated.model_dump(mode="json"))

    @router.delete("/conversations/{conversation_id}", status_code=204)
    def delete_conversation(conversation_id: str, c: Ctx) -> None:
        require_admin(c, "conversation.delete")
        c.conversations.delete_conversation(conversation_id)
        c.guardian.audit.append("user:owner", "conversation.delete", "ok", {"id": conversation_id})

    # ---- messages ---------------------------------------------------------------------

    @router.get("/conversations/{conversation_id}/messages")
    def list_messages(
        conversation_id: str,
        c: Ctx,
        after_seq: Annotated[int, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=1, le=200)] = 100,
    ) -> dict[str, Any]:
        items = c.conversations.list_messages(conversation_id, after_seq=after_seq, limit=limit)
        return {"items": [m.model_dump(mode="json") for m in items]}

    @router.post("/conversations/{conversation_id}/messages", status_code=201)
    def append_message(conversation_id: str, body: MessageCreate, c: Ctx) -> dict[str, Any]:
        # Over HTTP only the human user speaks; assistant/tool messages are written by the
        # core (Phase 03) in-process, never forged by a client.
        if body.role != "user":
            raise HTTPException(status_code=422, detail="only role 'user' may be posted")
        return dict(c.conversations.append_message(conversation_id, body).model_dump(mode="json"))

    return router
