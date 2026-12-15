"""Knowledge graph REST API (ADR-0032).

Reads a derived projection of stored research records. The only write is a rebuild, which
re-projects records that already exist; nothing here creates knowledge.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query

from vector.api.data import Ctx
from vector.knowledge import KnowledgeError, KnowledgeGraph

ACTOR = "user:owner"
KINDS = (
    "research",
    "source",
    "work",
    "concept",
    "evidence",
    "claim",
    "contradiction",
    "hypothesis",
)


def kg(c: Any) -> KnowledgeGraph:
    g: KnowledgeGraph = c.knowledge
    return g


def _http(exc: KnowledgeError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail={"code": exc.code, "message": exc.message})


def build_router(api_prefix: str, deps: list[Any]) -> APIRouter:
    router = APIRouter(prefix=f"{api_prefix}/knowledge", dependencies=deps)

    @router.get("/research/{research_id}")
    def research_graph(c: Ctx, research_id: str, connected: bool = True) -> dict[str, Any]:
        """The research's subgraph; with ``connected``, other researches of the same project
        that share a work or concept with it."""
        try:
            return kg(c).research_graph(research_id, connected=connected)
        except KnowledgeError as exc:
            raise _http(exc) from exc

    @router.get("/nodes/{node_id}")
    def node(c: Ctx, node_id: str) -> dict[str, Any]:
        try:
            return kg(c).neighbours(node_id)
        except KnowledgeError as exc:
            raise _http(exc) from exc

    @router.get("/search")
    def search(
        c: Ctx,
        q: Annotated[str, Query(min_length=1, max_length=200)],
        kind: Annotated[list[str] | None, Query()] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
    ) -> dict[str, Any]:
        bad = [k for k in kind or [] if k not in KINDS]
        if bad:
            raise HTTPException(status_code=422, detail={"code": "invalid_kind", "kinds": bad})
        return {"items": kg(c).search(q, kinds=kind, limit=limit)}

    @router.get("/stats")
    def stats(c: Ctx) -> dict[str, Any]:
        return {"counts": kg(c).stats()}

    @router.post("/rebuild")
    def rebuild(c: Ctx) -> dict[str, Any]:
        """Re-project every research's records (e.g. after an upgrade). Audited."""
        out = kg(c).rebuild()
        c.guardian.audit.append(ACTOR, "knowledge.rebuild", "ok", out)
        return out

    return router
