"""Source acquisition: every retrieval is a tool call by ``agent:research`` (Guardian decides,
approvals bind to the exact URL), and every acquired document keeps its provenance: source
id, original URL or filename, retrieval time, content hash, extraction status, sections,
page offsets (only when the extractor recorded them), warnings and the untrusted label.

Uploaded documents are extracted locally (no network) and are untrusted too: the upload
taints the research scope, so tool actions proposed later in it need approval.
"""

from __future__ import annotations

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
from vector.research.sources import ACTOR, DiscoveryContext, SourceCandidate, _key
from vector.tools import documents as docs

DOC_SUFFIX = re.compile(r"\.(pdf|docx|csv|txt|md|markdown)$", re.I)


@dataclass
class Acquired:
    acquired: list[str] = field(default_factory=list)
    pending: list[dict[str, Any]] = field(default_factory=list)
    failed: list[dict[str, Any]] = field(default_factory=list)
    reused: list[str] = field(default_factory=list)
    # candidates outside the web client's strict host allowlist: never proposed or fetched
    skipped: list[dict[str, Any]] = field(default_factory=list)


def is_document_url(url: str) -> bool:
    path = urlsplit(url).path
    return bool(DOC_SUFFIX.search(path)) or "/pdf/" in path


def register(
    store: Store, research_id: str, c: SourceCandidate, now: datetime
) -> ResearchSourceRow:
    """Store a discovered candidate as a source (idempotent per research, kind and ref)."""
    kind = "web" if c.kind in ("web", "scholarly") else c.kind
    with store.transaction() as uow:
        found = uow.research.find_source(research_id, kind, c.ref)
        if found is not None:
            return found
        row = ResearchSourceRow(
            id=uuid.uuid4().hex,
            research_id=research_id,
            kind=kind,
            ref=c.ref[:2048],
            title=c.title[:300],
            provider=c.provider,
            status="discovered",
            trust="untrusted",
            body={
                "snippet": c.snippet[:1500],
                "provider_metadata": c.metadata,
                "metadata_basis": "provider_reported" if c.metadata else None,
                "rank": c.rank,
                "discovered_kind": c.kind,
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
        new = source.model_copy(
            update={
                "status": "acquired",
                "execution_id": rec.id,
                "content_sha256": update["sha256"],
                "retrieved_at": datetime.fromisoformat(retrieved) if retrieved else now,
                "title": (update["title"] or source.title)[:300],
                "body": {
                    **source.body,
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
                    body={k: doc[k] for k in ("sections", "page_offsets", "warnings")},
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
            s = ingest(ctx.store, s, rec, clock())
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
    # 2. stored sources (uploads, project sources) are reused, not fetched again
    for c in candidates:
        if c.stored_source_id:
            result.reused.append(c.stored_source_id)
    # 3. network candidates, best first, up to the limit
    net = [c for c in candidates if c.kind in ("web", "scholarly")]
    net.sort(key=lambda c: (0 if c.kind == "scholarly" else 1, c.rank))
    with ctx.store.read() as uow:
        # only network sources count against the retrieval budget (uploads are not fetched)
        acquired_refs = {
            s.ref
            for s in uow.research.sources([ctx.research.id])
            if s.status == "acquired" and s.kind in ("web", "scholarly")
        }
    budget = max(0, limit - len(acquired_refs))
    web = tools.base.web if tools is not None else None
    for c in net:
        if budget <= 0:
            break
        if web is not None and not web.permits(c.ref):
            result.skipped.append(
                {"ref": c.ref, "status": "skipped", "error": {"code": "host_not_allowed"}}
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
        tool_id = "web.read_document" if is_document_url(c.ref) else "web.read"
        args: dict[str, Any] = {"url": c.ref, "max_chars": 100_000}
        try:
            rec = await tools.submit(
                tool_id,
                args,
                actor=ACTOR,
                origin=ctx.origin,
                idempotency_key=_key(ctx.research.id, "acquire", src.id),
            )
        except Exception as exc:
            code = getattr(exc, "code", type(exc).__name__)
            result.failed.append(
                {"source_id": src.id, "ref": src.ref, "status": "failed", "error": {"code": code}}
            )
            continue
        budget -= 1
        src = ingest(ctx.store, src, rec, clock())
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
            title=str(r["metadata"].get("title") or name)[:300],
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
                },
                created_at=now,
            )
        )
    return row
