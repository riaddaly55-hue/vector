"""Memory management REST routes (token required; the token holder is the owner).

User control: inspect, search, view sources and history, edit, archive/restore, confirm or
reject candidates, delete, clear a project's memory, review and resolve conflicts. Every
change is attributed to the user actor, checked again by ``MemoryService`` (model output can
never reach these operations) and written to Guardian's audit log. Audit entries carry ids,
codes and reasons, never memory content.

Deleting a memory does not delete the conversation message it came from; deleting messages
or conversations is a separate operation under ``/conversations`` (see docs/memory.md).
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from vector.api.data import Ctx
from vector.memory import CATEGORIES, MemoryQuery, MemoryService, MemoryServiceError
from vector.persistence.models import MemoryRecord

ACTOR = "user:owner"


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CreateBody(_Body):
    content: str = Field(min_length=1, max_length=500)
    kind: str = Field(default="explicit_memory", max_length=32)
    project_id: str | None = Field(default=None, max_length=64)
    privacy: Literal["public", "personal", "confidential"] = "personal"
    importance: int = Field(default=4, ge=1, le=5)


class UpdateBody(_Body):
    expected_version: int = Field(ge=1)
    content: str | None = Field(default=None, min_length=1, max_length=500)
    importance: int | None = Field(default=None, ge=1, le=5)
    privacy: Literal["public", "personal", "confidential"] | None = None
    reason: str = Field(default="", max_length=500)


class ReasonBody(_Body):
    reason: str = Field(default="", max_length=500)


class ResolveBody(_Body):
    resolution: Literal["keep_both", "prefer_a", "prefer_b"]
    note: str = Field(default="", max_length=1000)


def svc(c: Any) -> MemoryService:
    service: MemoryService = c.core.memory
    return service


def public(r: MemoryRecord) -> dict[str, Any]:
    return r.model_dump(mode="json", exclude={"terms", "digest"})


def build_router(api_prefix: str, deps: list[Any]) -> APIRouter:
    router = APIRouter(prefix=f"{api_prefix}/memory", dependencies=deps)

    def audit(c: Any, action: str, outcome: str, payload: dict[str, Any]) -> None:
        c.guardian.audit.append(ACTOR, action, outcome, payload)

    def refused(c: Any, action: str, exc: MemoryServiceError, **ids: Any) -> HTTPException:
        audit(c, action, "refused", {**ids, "code": exc.code})
        return HTTPException(
            status_code=exc.status, detail={"code": exc.code, "message": exc.message}
        )

    @router.get("/capabilities")
    def capabilities(c: Ctx) -> dict[str, Any]:
        return svc(c).capabilities()

    @router.get("")
    def list_memories(
        c: Ctx,
        status: Annotated[list[str] | None, Query()] = None,
        category: Annotated[list[str] | None, Query()] = None,
        project_id: Annotated[str | None, Query(max_length=64)] = None,
        all_projects: bool = False,
        limit: Annotated[int, Query(ge=1, le=500)] = 100,
        offset: Annotated[int, Query(ge=0)] = 0,
        kind: Annotated[list[str] | None, Query()] = None,
        rule: Annotated[str | None, Query(max_length=64)] = None,
        mission_id: Annotated[str | None, Query(max_length=64)] = None,
    ) -> dict[str, Any]:
        """Inspect stored memories. Deleted memories are listed only when asked for by status
        (and then without content). ``kind`` filters by memory kind (e.g. ``task_outcome``),
        ``rule`` by the extraction rule in provenance (e.g. ``mission_outcome``) and
        ``mission_id`` by any mission a record came from (repeated missions share a record).
        Superseded mission outcomes are listed with ``status=superseded``."""
        for cat in category or []:
            if cat not in CATEGORIES:
                raise HTTPException(status_code=422, detail=f"unknown category {cat!r}")
        items = svc(c).list(
            statuses=status or ["active", "candidate", "archived"],
            categories=category,
            project_id=project_id,
            all_projects=all_projects,
            limit=limit,
            offset=offset,
            kinds=kind,
            rule=rule,
            mission_id=mission_id,
        )
        return {"items": [public(r) for r in items]}

    @router.get("/search")
    def search(
        c: Ctx,
        q: Annotated[str | None, Query(max_length=500)] = None,
        mode: Literal["auto", "exact", "keyword", "recent", "important"] = "auto",
        category: Annotated[list[str] | None, Query()] = None,
        kind: Annotated[list[str] | None, Query()] = None,
        epistemic: Annotated[list[str] | None, Query()] = None,
        project_id: Annotated[str | None, Query(max_length=64)] = None,
        project_only: bool = False,
        conversation_id: Annotated[str | None, Query(max_length=64)] = None,
        source_kind: Annotated[str | None, Query(max_length=32)] = None,
        min_importance: Annotated[int, Query(ge=1, le=5)] = 1,
        include_candidates: bool = False,
        limit: Annotated[int, Query(ge=1, le=200)] = 20,
    ) -> dict[str, Any]:
        try:
            query = MemoryQuery(
                text=q,
                mode=mode,
                categories=category,
                kinds=kind,
                epistemic=epistemic,
                project_id=project_id,
                project_only=project_only,
                conversation_id=conversation_id,
                source_kind=source_kind,
                min_importance=min_importance,
                limit=limit,
                statuses=["active", "candidate"] if include_candidates else ["active"],
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        items = svc(c).search(query)
        return {
            "items": [i.model_dump(mode="json") for i in items],
            "semantic_vector_search": svc(c).retriever.capabilities()["semantic_vector"],
        }

    @router.get("/candidates")
    def candidates(
        c: Ctx, project_id: Annotated[str | None, Query(max_length=64)] = None
    ) -> dict[str, Any]:
        items = svc(c).list(
            statuses=["candidate"], project_id=project_id, all_projects=project_id is None
        )
        return {"items": [public(r) for r in items]}

    @router.get("/conflicts")
    def conflicts(
        c: Ctx, status: Literal["unresolved", "resolved", "all"] = "unresolved"
    ) -> dict[str, Any]:
        items = svc(c).conflicts(None if status == "all" else status)
        return {"items": [x.model_dump(mode="json") for x in items]}

    @router.post("/conflicts/{conflict_id}/resolve")
    def resolve(conflict_id: str, body: ResolveBody, c: Ctx) -> dict[str, Any]:
        try:
            out = svc(c).resolve(conflict_id, body.resolution, actor=ACTOR, note=body.note)
        except MemoryServiceError as exc:
            raise refused(c, "memory.conflict.resolve", exc, conflict_id=conflict_id) from exc
        audit(
            c,
            "memory.conflict.resolve",
            "ok",
            {"conflict_id": conflict_id, "resolution": body.resolution},
        )
        return out.model_dump(mode="json")

    @router.get("/projects/{project_id}/summary")
    def summary(project_id: str, c: Ctx) -> dict[str, Any]:
        try:
            return svc(c).project_summary(project_id)
        except MemoryServiceError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.message) from exc

    @router.delete("/projects/{project_id}")
    def clear_project(project_id: str, c: Ctx, body: ReasonBody | None = None) -> dict[str, Any]:
        reason = body.reason if body else ""
        try:
            n = svc(c).clear_project(project_id, actor=ACTOR, reason=reason)
        except MemoryServiceError as exc:
            raise refused(c, "memory.project.clear", exc, project_id=project_id) from exc
        audit(
            c,
            "memory.project.clear",
            "ok",
            {"project_id": project_id, "deleted": n, "reason": reason},
        )
        return {"project_id": project_id, "deleted": n, "conversations_kept": True}

    @router.get("/tasks/{task_id}/access")
    def access(task_id: str, c: Ctx) -> dict[str, Any]:
        """Which memories were retrieved for a task, whether each reached the model, and why."""
        return {"items": [a.model_dump(mode="json") for a in svc(c).accesses(task_id)]}

    @router.post("", status_code=201)
    def create(body: CreateBody, c: Ctx) -> dict[str, Any]:
        try:
            report = svc(c).remember(
                body.content,
                actor=ACTOR,
                kind=body.kind,
                project_id=body.project_id,
                privacy=body.privacy,
                importance=body.importance,
            )
        except MemoryServiceError as exc:
            raise refused(c, "memory.create", exc) from exc
        audit(c, "memory.create", "ok", {k: v for k, v in report.as_dict().items() if v})
        return report.as_dict()

    @router.get("/export")
    def export(c: Ctx, status: Annotated[list[str] | None, Query()] = None) -> JSONResponse:
        """Download every kept memory with its provenance, sources, versions and links, as
        one JSON document (``vector.memory.export.v1``). Deleted memories are never included.
        Owner-only (the API token), read-only, and audited."""
        try:
            doc = svc(c).export(status)
        except MemoryServiceError as exc:
            raise refused(c, "memory.export", exc) from exc
        audit(c, "memory.export", "ok", {"count": doc["count"], "statuses": doc["statuses"]})
        name = f"vector-memory-{doc['exported_at'][:10]}.json"
        return JSONResponse(doc, headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @router.get("/{memory_id}")
    def get(memory_id: str, c: Ctx) -> dict[str, Any]:
        try:
            d = svc(c).detail(memory_id)
        except MemoryServiceError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.message) from exc
        d["memory"].pop("terms", None)
        d["memory"].pop("digest", None)
        return d

    @router.get("/{memory_id}/sources")
    def sources(memory_id: str, c: Ctx) -> dict[str, Any]:
        try:
            d = svc(c).detail(memory_id)
        except MemoryServiceError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.message) from exc
        return {"items": d["sources"]}

    @router.patch("/{memory_id}")
    def update(memory_id: str, body: UpdateBody, c: Ctx) -> dict[str, Any]:
        try:
            r = svc(c).update(
                memory_id,
                actor=ACTOR,
                expected_version=body.expected_version,
                content=body.content,
                importance=body.importance,
                privacy=body.privacy,
                reason=body.reason,
            )
        except MemoryServiceError as exc:
            raise refused(c, "memory.update", exc, memory_id=memory_id) from exc
        audit(
            c,
            "memory.update",
            "ok",
            {
                "memory_id": memory_id,
                "version": r.version,
                "fields": sorted(
                    k for k in ("content", "importance", "privacy") if getattr(body, k) is not None
                ),
            },
        )
        return public(r)

    def _status(
        memory_id: str, status: str, action: str, body: ReasonBody | None, c: Any
    ) -> dict[str, Any]:
        reason = body.reason if body else ""
        try:
            r = svc(c).set_status(memory_id, status, actor=ACTOR, reason=reason)
        except MemoryServiceError as exc:
            raise refused(c, action, exc, memory_id=memory_id) from exc
        audit(c, action, "ok", {"memory_id": memory_id, "version": r.version, "reason": reason})
        return public(r)

    @router.post("/{memory_id}/archive")
    def archive(memory_id: str, c: Ctx, body: ReasonBody | None = None) -> dict[str, Any]:
        return _status(memory_id, "archived", "memory.archive", body, c)

    @router.post("/{memory_id}/restore")
    def restore(memory_id: str, c: Ctx, body: ReasonBody | None = None) -> dict[str, Any]:
        return _status(memory_id, "active", "memory.restore", body, c)

    @router.post("/{memory_id}/confirm")
    def confirm(memory_id: str, c: Ctx, body: ReasonBody | None = None) -> dict[str, Any]:
        return _status(memory_id, "active", "memory.confirm", body, c)

    @router.post("/{memory_id}/reject")
    def reject(memory_id: str, c: Ctx, body: ReasonBody | None = None) -> dict[str, Any]:
        return _status(memory_id, "rejected", "memory.reject", body, c)

    @router.delete("/{memory_id}")
    def delete(memory_id: str, c: Ctx, body: ReasonBody | None = None) -> dict[str, Any]:
        reason = body.reason if body else ""
        try:
            r = svc(c).delete(memory_id, actor=ACTOR, reason=reason)
        except MemoryServiceError as exc:
            raise refused(c, "memory.delete", exc, memory_id=memory_id) from exc
        audit(c, "memory.delete", "ok", {"memory_id": memory_id, "reason": reason})
        return {"id": r.id, "status": r.status, "version": r.version, "source_messages_kept": True}

    return router
