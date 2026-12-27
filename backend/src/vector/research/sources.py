"""Provider-independent source discovery.

A provider says whether it is available *now* (and why not) and returns candidate sources.
Providers that need the network do it only through the tool service, as ``agent:research``:
Guardian decides each search, and a search waiting for the user's approval is reported as
pending, never treated as "no results". An adapter existing does not make a provider
available; unavailable providers are listed in the report.

Built-in providers: ``WebSearch`` (owner-configured SearXNG via ``web.search``),
``ScholarlySearch`` (OpenAlex / arXiv via ``web.search_scholarly``, opt-in), ``UserDocuments``
(uploads to this research project) and ``ProjectSources`` (sources collected earlier for the
same project only; other projects are never visible). Tests add deterministic providers.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from vector.persistence.models import ResearchProjectRow
from vector.persistence.ports import Store
from vector.research.models import ResearchSpec
from vector.research.question import search_words

ACTOR = "agent:research"


@dataclass
class SourceCandidate:
    kind: str  # web | scholarly | upload | project
    ref: str  # URL, or the id of an already stored source
    title: str
    provider: str
    snippet: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)  # provider-reported, untrusted
    rank: int = 0
    stored_source_id: str | None = None  # uploads and project sources are already acquired
    relevance: dict[str, Any] | None = None  # set during acquisition (research.relevance)


@dataclass
class Discovery:
    provider: str
    status: str  # completed | awaiting_approval | unavailable | refused | failed
    candidates: list[SourceCandidate] = field(default_factory=list)
    execution_id: str | None = None
    approval_id: str | None = None
    detail: str = ""


@dataclass
class DiscoveryContext:
    store: Store
    tools: Any  # vector.tools.ToolService | None
    research: ResearchProjectRow
    run_id: str
    spec: ResearchSpec

    @property
    def origin(self) -> dict[str, Any]:
        return {"request_id": self.research.id, "run_id": self.run_id}


class SourceProvider(Protocol):
    name: str
    category: str

    def availability(self, ctx: DiscoveryContext) -> tuple[bool, str]: ...

    async def discover(self, ctx: DiscoveryContext) -> Discovery: ...


def _key(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()[:32]


def tool_health(tools: Any, tool_id: str) -> tuple[bool, str]:
    if tools is None:
        return False, "the tool service is not configured"
    for h in tools.health():
        if h["tool_id"] == tool_id:
            if h["operational"]:
                return True, "available (each request needs Guardian approval)"
            return False, "; ".join(h.get("reasons") or [h.get("state", "unavailable")])
    return False, f"{tool_id} is not registered"


async def _search(
    ctx: DiscoveryContext, provider: str, tool_id: str, args: dict[str, Any], kind: str
) -> Discovery:
    rec = await ctx.tools.submit(
        tool_id,
        args,
        actor=ACTOR,
        origin=ctx.origin,
        idempotency_key=_key(ctx.research.id, "discover", provider, args["query"]),
    )
    if rec.status == "awaiting_approval":
        return Discovery(
            provider,
            "awaiting_approval",
            execution_id=rec.id,
            approval_id=rec.approval_id,
            detail="waiting for the user's approval",
        )
    if rec.status != "completed":
        status = "refused" if rec.status == "refused" else "failed"
        return Discovery(
            provider,
            status,
            execution_id=rec.id,
            detail=str((rec.error or {}).get("code", rec.status)),
        )
    rows = (rec.result.get("output") or {}).get("results") or []
    cands = []
    for n, r in enumerate(rows, start=1):
        meta = {
            k: r.get(k)
            for k in (
                "authors",
                "published",
                "doi",
                "venue",
                "work_type",
                "provider_id",
                "abstract",
                "arxiv_id",
                "version",
                "updated",
                "journal_ref",
                "primary_category",
                "publication_type",
                "publication_type_basis",
                "open_copies",
            )
            if r.get(k)
        }
        cands.append(
            SourceCandidate(
                kind=kind,
                ref=str(r["url"]),
                title=str(r.get("title") or ""),
                provider=provider,
                snippet=str(r.get("snippet") or ""),
                metadata={
                    **meta,
                    # the provider's own title (scholarly records only; search-engine titles
                    # are not metadata)
                    **(
                        {"title": str(r["title"])[:300]}
                        if kind == "scholarly" and r.get("title")
                        else {}
                    ),
                    "discovery_execution_id": rec.id,
                },
                rank=n,
            )
        )
    return Discovery(
        provider, "completed", cands, execution_id=rec.id, detail=f"{len(cands)} result(s)"
    )


class WebSearch:
    name = "searxng"
    category = "web"

    def availability(self, ctx: DiscoveryContext) -> tuple[bool, str]:
        return tool_health(ctx.tools, "web.search")

    async def discover(self, ctx: DiscoveryContext) -> Discovery:
        return await _search(
            ctx,
            self.name,
            "web.search",
            {"query": ctx.spec.question[:300], "max_results": 5},
            "web",
        )


class ScholarlySearch:
    category = "scholarly_literature"

    def __init__(self, provider: str) -> None:
        self.name = provider

    def availability(self, ctx: DiscoveryContext) -> tuple[bool, str]:
        ok, why = tool_health(ctx.tools, "web.search_scholarly")
        if not ok:
            return ok, why
        enabled = getattr(getattr(ctx.tools, "base", None), "scholarly", None) or {}
        if self.name not in enabled:
            return False, f"{self.name} is not enabled (scholarly_providers)"
        return True, why

    async def discover(self, ctx: DiscoveryContext) -> Discovery:
        return await _search(
            ctx,
            self.name,
            "web.search_scholarly",
            {"query": search_words(ctx.spec), "provider": self.name, "max_results": 10},
            "scholarly",
        )


class UserDocuments:
    name = "user_documents"
    category = "user_documents"

    def availability(self, ctx: DiscoveryContext) -> tuple[bool, str]:
        return True, "documents uploaded to this research project"

    async def discover(self, ctx: DiscoveryContext) -> Discovery:
        with ctx.store.read() as uow:
            rows = [
                s
                for s in uow.research.sources([ctx.research.id])
                if s.kind == "upload" and s.status == "acquired"
            ]
        cands = [
            SourceCandidate(
                kind="upload",
                ref=s.ref,
                title=s.title,
                provider=self.name,
                stored_source_id=s.id,
                rank=n,
            )
            for n, s in enumerate(rows, start=1)
        ]
        return Discovery(self.name, "completed", cands, detail=f"{len(cands)} document(s)")


class ProjectSources:
    name = "project_sources"
    category = "project_sources"

    def availability(self, ctx: DiscoveryContext) -> tuple[bool, str]:
        if ctx.research.project_id is None:
            return False, "the research is not attached to a project"
        return True, "sources collected earlier for the same project"

    async def discover(self, ctx: DiscoveryContext) -> Discovery:
        pid = ctx.research.project_id
        if pid is None:
            return Discovery(self.name, "unavailable", detail="no project")
        with ctx.store.read() as uow:
            others = [
                r.id
                for r in uow.research.list_research(project_id=pid, limit=200)
                if r.id != ctx.research.id
            ]
            rows = [s for s in uow.research.sources(others) if s.status == "acquired"]
        cands = [
            SourceCandidate(
                kind="project",
                ref=s.ref,
                title=s.title,
                provider=self.name,
                stored_source_id=s.id,
                rank=n,
                metadata={"from_research": s.research_id},
            )
            for n, s in enumerate(rows[:20], start=1)
        ]
        return Discovery(self.name, "completed", cands, detail=f"{len(cands)} source(s)")


def default_providers(scholarly: Sequence[str] | None = None) -> list[Any]:
    return [
        UserDocuments(),
        ProjectSources(),
        *(ScholarlySearch(p) for p in (scholarly or ["openalex", "arxiv"])),
        WebSearch(),
    ]
