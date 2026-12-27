"""Source acquisition: every retrieval is a tool call by ``agent:research`` (Guardian decides,
approvals bind to the exact URL), and every acquired document keeps its provenance: source
id, original URL or filename, retrieval time, content hash, extraction status, sections,
page offsets (only when the extractor recorded them), warnings and the untrusted label.

Uploaded documents are extracted locally (no network) and are untrusted too: the upload
taints the research scope, so tool actions proposed later in it need approval.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

from vector.persistence.models import ResearchDocumentRow, ResearchSourceRow
from vector.persistence.ports import Store
from vector.research import relevance
from vector.research.sources import ACTOR, DiscoveryContext, SourceCandidate, _key
from vector.research.synthesis import work_key
from vector.tools import documents as docs

MOST_CHARS = 1_000_000  # of a paper; a review of 200 pages has 600,000
DOC_SUFFIX = re.compile(r"\.(pdf|docx|csv|txt|md|markdown)$", re.I)


@dataclass
class Acquired:
    acquired: list[str] = field(default_factory=list)
    pending: list[dict[str, Any]] = field(default_factory=list)
    failed: list[dict[str, Any]] = field(default_factory=list)
    reused: list[str] = field(default_factory=list)
    # candidates outside the web client's strict host allowlist: never proposed or fetched
    skipped: list[dict[str, Any]] = field(default_factory=list)
    # candidates not selected because they are weakly related or irrelevant (Day 12.6)
    excluded: list[dict[str, Any]] = field(default_factory=list)
    relevance: dict[str, dict[str, Any]] = field(default_factory=dict)  # ref -> assessment


_APP_PREFIX = re.compile(r"^(?:microsoft\s+(?:word|powerpoint|excel)|word|untitled)\s*-\s*", re.I)
_FILE_EXT = re.compile(r"\.(?:docx?|pdf|tex|dvi|ps|rtf|txt|odt|pages|indd)$", re.I)
_PLACEHOLDER = {"untitled", "manuscript", "main", "paper", "draft", "article", "title", "document"}


def filename_like(title: str) -> str | None:
    """Why a document-internal title looks like a file name or placeholder (or None)."""
    t = title.strip()
    if not t:
        return "empty"
    if _APP_PREFIX.match(t):
        return "word-processor file name prefix"
    if _FILE_EXT.search(t):
        return "file extension"
    if t.lower() in _PLACEHOLDER or len(t) < 4:
        return "placeholder"
    if " " not in t and (("_" in t) or re.search(r"\d", t)):
        return "single token with underscores or digits"
    return None


def choose_title(
    provider_title: str | None, provider: str, document_title: str | None, fallback: str
) -> tuple[str, str, str | None]:
    """(title, basis, rejected-document-title reason). Provider metadata wins; a document's
    internal title is used only when nothing better exists and it does not look like a file
    name."""
    rejected = filename_like(document_title) if document_title else None
    if provider_title:
        return provider_title, f"provider metadata ({provider})", rejected
    if document_title and rejected is None:
        return document_title, "retrieved page or document title", None
    if fallback:
        return fallback, "search result title", rejected
    return "", "no title available", rejected


def normalised_body(text: str) -> dict[str, Any]:
    from vector.research.normalize import normalise

    n = normalise(text)
    return {"text": n.text, **n.summary()}


def is_document_url(url: str) -> bool:
    path = urlsplit(url).path
    return bool(DOC_SUFFIX.search(path)) or "/pdf/" in path or path.endswith("/pdf")


def register(
    store: Store, research_id: str, c: SourceCandidate, now: datetime
) -> ResearchSourceRow:
    """Store a discovered candidate as a source (idempotent per research, kind and ref)."""
    kind = c.kind  # web | scholarly (kept apart since Day 12.6) | upload | project
    with store.transaction() as uow:
        found = uow.research.find_source(research_id, kind, c.ref)
        if found is not None:
            return found
        row = ResearchSourceRow(
            id=uuid.uuid4().hex,
            research_id=research_id,
            kind=kind,
            ref=c.ref[:2048],
            title=(c.metadata.get("title") or c.title)[:300],
            provider=c.provider,
            status="discovered",
            trust="untrusted",
            body={
                "snippet": c.snippet[:1500],
                "provider_metadata": c.metadata,
                "metadata_basis": "provider_reported" if c.metadata else None,
                "rank": c.rank,
                "discovered_kind": c.kind,
                "title_basis": f"provider metadata ({c.provider})"
                if c.metadata.get("title")
                else "search result title",
                **(
                    {"relevance": {"discovery": c.relevance, "current": c.relevance}}
                    if c.relevance
                    else {}
                ),
            },
            created_at=now,
            updated_at=now,
        )
        uow.research.insert_source(row)
        return row


def _document_from(rec: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    """(source update, document) from a completed web.read / web.read_document record."""
    out = rec.result.get("output") or {}
    src = out.get("source") or {}
    if rec.tool_id == "web.read_document":
        status = out.get("status", "partial")
        doc = {
            "format": out.get("format", "unknown"),
            "status": status,
            "text": out.get("text", ""),
            "sections": out.get("sections", []),
            "page_offsets": (out.get("metadata") or {}).get("page_offsets", []),
            "warnings": out.get("warnings", []),
            "metadata": {
                k: v for k, v in (out.get("metadata") or {}).items() if k != "page_offsets"
            },
        }
        title = str((out.get("metadata") or {}).get("title") or "")
    else:
        partial = bool(src.get("truncated") or out.get("text_truncated"))
        doc = {
            "format": "html" if "html" in str(src.get("content_type", "")) else "text",
            "status": "partial" if partial else "complete",
            "text": out.get("text", ""),
            "sections": [],
            "page_offsets": [],
            "warnings": ["page text truncated"] if partial else [],
            "metadata": {"content_type": src.get("content_type")},
        }
        title = str(out.get("title") or "")
    update = {
        "final_url": src.get("final_url"),
        "redirects": src.get("redirects", []),
        "sha256": src.get("sha256"),
        "retrieved_at": src.get("retrieved_at"),
        "title": title,
        "suspicious_instructions": rec.result.get("suspicious_instructions", []),
    }
    return update, doc


def ingest(store: Store, source: ResearchSourceRow, rec: Any, now: datetime) -> ResearchSourceRow:
    """Apply a finished tool execution to its source (acquired, failed or still pending)."""
    if rec.status in ("awaiting_approval", "proposed", "running"):
        new = source.model_copy(
            update={
                "status": "awaiting_approval" if rec.status == "awaiting_approval" else "pending",
                "execution_id": rec.id,
                "body": {**source.body, "approval_id": rec.approval_id},
                "updated_at": now,
            }
        )
    elif rec.status == "completed":
        update, doc = _document_from(rec)
        retrieved = update["retrieved_at"]
        meta = source.body.get("provider_metadata") or {}
        title, title_basis, rejected = choose_title(
            meta.get("title"), source.provider, update["title"] or None, source.title
        )
        new = source.model_copy(
            update={
                "status": "acquired",
                "execution_id": rec.id,
                "content_sha256": update["sha256"],
                "retrieved_at": datetime.fromisoformat(retrieved) if retrieved else now,
                "title": title[:300],
                "body": {
                    **source.body,
                    "title_basis": title_basis,
                    "document_title": update["title"] or None,
                    **({"document_title_rejected": rejected} if rejected else {}),
                    "final_url": update["final_url"],
                    "redirects": update["redirects"],
                    "suspicious_instructions": update["suspicious_instructions"],
                    "document_metadata": doc["metadata"],
                },
                "updated_at": now,
            }
        )
        with store.transaction() as uow:
            uow.research.put_document(
                ResearchDocumentRow(
                    source_id=source.id,
                    format=doc["format"],
                    status=doc["status"],
                    text=doc["text"],
                    body={
                        **{k: doc[k] for k in ("sections", "page_offsets", "warnings")},
                        "normalized": normalised_body(doc["text"]),
                    },
                    created_at=now,
                )
            )
    else:
        new = source.model_copy(
            update={
                "status": "failed" if rec.status != "refused" else "refused",
                "execution_id": rec.id,
                "body": {**source.body, "error": rec.error},
                "updated_at": now,
            }
        )
    with store.transaction() as uow:
        uow.research.update_source(new)
    return new


async def acquire(
    ctx: DiscoveryContext,
    candidates: list[SourceCandidate],
    *,
    limit: int,
    clock: Callable[[], datetime],
) -> Acquired:
    result = Acquired()
    tools = ctx.tools
    # 1. sources already known for this research (continuation): pick up finished approvals
    with ctx.store.read() as uow:
        known = list(uow.research.sources([ctx.research.id]))
    for s in known:
        if s.status in ("awaiting_approval", "pending") and s.execution_id and tools is not None:
            rec = tools.get_record(s.execution_id)
            meta = s.body.get("provider_metadata") or {}
            for n, url in enumerate(_copies(meta, tools.base.web)):
                denied = (rec.error or {}).get("code") == "approval_denied"
                if denied or rec.status not in ("failed", "refused"):
                    break  # no to a paper is a no to its copies
                rec = await _fetch(ctx, url, f"{s.id}:{n}")
            s = await asyncio.to_thread(ingest, ctx.store, s, rec, clock())
            if s.status in ("awaiting_approval", "pending"):
                result.pending.append(_pending(s))
            elif s.status != "acquired":
                result.failed.append(
                    {
                        "source_id": s.id,
                        "ref": s.ref,
                        "status": s.status,
                        "error": s.body.get("error"),
                    }
                )
        elif s.status in ("failed", "refused"):  # in an earlier run: still said
            result.failed.append(
                {"source_id": s.id, "ref": s.ref, "status": s.status, "error": s.body.get("error")}
            )
    # 2. stored sources (uploads, project sources) are reused, not fetched again
    for c in candidates:
        if c.stored_source_id:
            result.reused.append(c.stored_source_id)
    # 3. network candidates, best first, up to the limit
    net = [c for c in candidates if c.kind in ("web", "scholarly")]
    # relevance from title and abstract (Day 12.6): only directly relevant, then related
    # background candidates are retrieved; the rest never fill the source limit
    for c in net:
        c.relevance = relevance.score(
            ctx.spec, c.metadata.get("title") or c.title, c.metadata.get("abstract") or c.snippet
        )
        result.relevance[c.ref] = c.relevance
    net.sort(
        key=lambda c: (
            relevance.rank_key(c.relevance or {"class": "irrelevant", "score": 0}),
            0 if c.kind == "scholarly" else 1,
            c.rank,
        )
    )
    selectable = []
    works: set[str] = set()
    for c in net:
        # a preprint and its journal version found by two providers are one work: read once
        title = str(c.metadata.get("title") or c.title or "")
        key = work_key(title, c.metadata, c.ref)
        if key in works:
            continue
        works.add(key)
        if (c.relevance or {}).get("class") in relevance.SELECTABLE:
            selectable.append(c)
        else:
            result.excluded.append(
                {
                    "ref": c.ref,
                    "title": c.metadata.get("title") or c.title,
                    "provider": c.provider,
                    "relevance": c.relevance,
                }
            )
    net = selectable
    with ctx.store.read() as uow:
        # only network sources count against the retrieval budget (uploads are not fetched)
        acquired_refs = {
            s.ref
            for s in uow.research.sources([ctx.research.id])
            if s.status == "acquired" and s.kind in ("web", "scholarly")
        }
    budget = max(0, limit - len(acquired_refs))
    tries = 2 * limit + 4  # an address that cannot be read does not use up the budget
    web = tools.base.web if tools is not None else None
    for c in net:
        if budget <= 0 or tries <= 0:
            break
        if web is not None and not web.permits(c.ref):
            # kept as a source (with the provider's metadata) so the discovery is not lost;
            # it is retrieved on a later run if the host becomes allowed
            skipped = register(ctx.store, ctx.research.id, c, clock())
            if skipped.status in ("discovered", "skipped"):
                with ctx.store.transaction() as uow:
                    uow.research.update_source(
                        skipped.model_copy(
                            update={
                                "status": "skipped",
                                "body": {
                                    **skipped.body,
                                    "error": {
                                        "code": "host_not_allowed",
                                        "message": "the host is not in the web allowlist; "
                                        "not retrieved",
                                    },
                                },
                                "updated_at": clock(),
                            }
                        )
                    )
            result.skipped.append(
                {
                    "source_id": skipped.id,
                    "ref": c.ref,
                    "status": "skipped",
                    "error": {"code": "host_not_allowed"},
                }
            )
            continue
        src = register(ctx.store, ctx.research.id, c, clock())
        if src.status == "acquired":
            continue
        if src.status in ("awaiting_approval", "pending", "failed", "refused") and src.execution_id:
            continue  # handled above, or already failed: not retried silently
        if tools is None:
            result.failed.append(
                {
                    "source_id": src.id,
                    "ref": src.ref,
                    "status": "unavailable",
                    "error": {"code": "no_tool_service"},
                }
            )
            continue
        try:
            rec = await _fetch(ctx, c.ref, src.id)
            # another open copy, when this one cannot be read
            for n, url in enumerate(_copies(c.metadata, web)):
                if rec.status not in ("failed", "refused"):
                    break
                rec = await _fetch(ctx, url, f"{src.id}:{n}")
        except Exception as exc:
            code = getattr(exc, "code", type(exc).__name__)
            result.failed.append(
                {"source_id": src.id, "ref": src.ref, "status": "failed", "error": {"code": code}}
            )
            continue
        tries -= 1
        budget -= rec.status in ("completed", "awaiting_approval", "proposed", "running")
        src = await asyncio.to_thread(ingest, ctx.store, src, rec, clock())
        if src.status == "acquired":
            result.acquired.append(src.id)
        elif src.status in ("awaiting_approval", "pending"):
            result.pending.append(_pending(src))
        else:
            result.failed.append(
                {
                    "source_id": src.id,
                    "ref": src.ref,
                    "status": src.status,
                    "error": src.body.get("error"),
                }
            )
    with ctx.store.read() as uow:
        result.acquired = [
            s.id
            for s in uow.research.sources([ctx.research.id])
            if s.status == "acquired" and s.kind != "upload"
        ]
    return result


def _copies(metadata: dict[str, Any], web: Any) -> list[str]:
    urls = [u for u in metadata.get("open_copies") or [] if isinstance(u, str)]
    return [u for u in urls if web is None or web.permits(u)][:2]


async def _fetch(ctx: DiscoveryContext, url: str, key: str) -> Any:
    """Read one address through its tool; Guardian decides each one."""
    document = is_document_url(url)
    return await ctx.tools.submit(
        "web.read_document" if document else "web.read",
        {"url": url, "max_chars": MOST_CHARS if document else 100_000},
        actor=ACTOR,
        origin=ctx.origin,
        idempotency_key=_key(ctx.research.id, "acquire", key),
    )


def _pending(s: ResearchSourceRow) -> dict[str, Any]:
    return {
        "source_id": s.id,
        "ref": s.ref,
        "execution_id": s.execution_id,
        "approval_id": s.body.get("approval_id"),
        "status": s.status,
    }


def upload(
    store: Store, research_id: str, filename: str, data: bytes, now: datetime
) -> ResearchSourceRow:
    """Extract an uploaded document locally and store it as an untrusted, acquired source."""
    name = filename.strip().replace("\\", "/").rsplit("/", 1)[-1][:200]
    suffix = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
    fmt = docs.FORMATS.get(suffix)
    if fmt is None:
        raise ValueError(f"unsupported document type {suffix or '(none)'}")
    if len(data) > docs.MAX_DOC:
        raise ValueError(f"document larger than {docs.MAX_DOC} bytes")
    r = docs.extract_bytes(fmt, data)
    sha = hashlib.sha256(data).hexdigest()
    ref = f"upload:{sha[:16]}:{name}"
    with store.transaction() as uow:
        existing = uow.research.find_source(research_id, "upload", ref)
        if existing is not None:
            return existing
        row = ResearchSourceRow(
            id=uuid.uuid4().hex,
            research_id=research_id,
            kind="upload",
            ref=ref,
            title=choose_title(None, "user_documents", r["metadata"].get("title"), name)[0][:300],
            provider="user_documents",
            status="acquired",
            trust="untrusted",
            content_sha256=sha,
            retrieved_at=now,
            body={
                "filename": name,
                "bytes": len(data),
                "document_metadata": {
                    k: v for k, v in r["metadata"].items() if k != "page_offsets"
                },
                "metadata_basis": "document_metadata",
                "title_basis": choose_title(
                    None, "user_documents", r["metadata"].get("title"), name
                )[1].replace("search result title", "file name"),
            },
            created_at=now,
            updated_at=now,
        )
        uow.research.insert_source(row)
        uow.research.put_document(
            ResearchDocumentRow(
                source_id=row.id,
                format=fmt,
                status=r["status"],
                text=r["text"],
                body={
                    "sections": r["sections"],
                    "page_offsets": r["metadata"].get("page_offsets", []),
                    "warnings": r["warnings"],
                    "normalized": normalised_body(r["text"]),
                },
                created_at=now,
            )
        )
    return row
