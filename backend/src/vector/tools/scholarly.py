"""Scholarly search and web documents (Day 12). Free, key-less public APIs only, opt-in.

* ``web.search_scholarly``: OpenAlex (``/works?search=``, JSON) and arXiv
  (``/api/query?search_query=``, Atom XML). A provider is usable only when the owner lists it
  in ``scholarly_providers``; the default is none, so nothing is contacted. Each request goes
  through the same SSRF-hardened client and Guardian (``net.fetch``, R2).
* ``web.read_document``: fetch a PDF, DOCX, TXT, Markdown or CSV document by URL (≤ 10 MB)
  and extract it with the document extractor, reporting extraction completeness.

Provider metadata (titles, authors, dates, DOIs) is copied only when present in the
response; nothing is filled in. All output is untrusted.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from datetime import UTC, datetime
from typing import Any, Literal
from urllib.parse import urlencode, urlsplit
from xml.etree import ElementTree

from pydantic import Field

from vector.memory.text import STOP
from vector.tools import documents
from vector.tools.base import Args, Out, Tool, ToolContext, define
from vector.tools.models import Limits, ToolError
from vector.tools.net import DOC_TYPES, WebClient
from vector.tools.workspace import sha256_bytes

PROVIDERS = {
    "openalex": "https://api.openalex.org",
    "arxiv": "https://export.arxiv.org",
}
ATOM = "{http://www.w3.org/2005/Atom}"
ARXIV = "{http://arxiv.org/schemas/atom}"
_ARXIV_ID = re.compile(
    r"arxiv\.org/(?:abs|pdf)/((?:\d{4}\.\d{4,5})|(?:[a-z-]+(?:\.[a-z]{2})?/\d{7}))(v\d+)?",
    re.I,
)

# Canonical publication types. A type is only claimed with evidence; otherwise "unknown".
PUBLICATION_TYPES = ("preprint", "journal_article", "conference_paper", "other", "unknown")


def _arxiv_id(ident: str) -> tuple[str | None, str | None]:
    m = _ARXIV_ID.search(ident or "")
    if not m:
        return None, None
    return m.group(1), m.group(2)


def _openalex_type(r: dict[str, Any], loc: dict[str, Any]) -> dict[str, str]:
    """Map OpenAlex's work type and its primary location's source type to a canonical
    publication type, with the evidence used."""
    wtype = str(r.get("type") or "").lower()
    stype = str((loc.get("source") or {}).get("type") or "").lower()
    basis = f"OpenAlex type '{wtype or 'none'}', primary source type '{stype or 'none'}'"
    if wtype == "preprint" or stype == "repository":
        ptype = "preprint"
    elif stype == "conference" or wtype == "proceedings-article":
        ptype = "conference_paper"
    elif wtype in ("article", "review") and stype == "journal":
        ptype = "journal_article"
    elif wtype in ("book-chapter", "book", "dissertation", "dataset", "report", "paratext"):
        ptype = "other"
    else:
        ptype = "unknown"
    return {"publication_type": ptype, "publication_type_basis": basis + " (provider-reported)"}


class ScholarlyBackend:
    def __init__(self, name: str, base_url: str, client: WebClient) -> None:
        if name not in PROVIDERS:
            raise ValueError(f"unknown scholarly provider {name}")
        self.name = name
        self.base_url = base_url.rstrip("/")
        self.client = client

    @property
    def host(self) -> str:
        return urlsplit(self.base_url).hostname or ""

    def search(self, query: str, limit: int) -> list[dict[str, Any]]:
        if self.name == "openalex":
            return self._openalex(query, limit)
        return self._arxiv(query, limit)

    def _openalex(self, query: str, limit: int) -> list[dict[str, Any]]:
        f = self.client.fetch(
            f"{self.base_url}/works?"
            + urlencode({"search": query, "per-page": limit, "filter": "is_oa:true"}),
            accept=frozenset({"application/json"}),
            max_bytes=2_000_000,
        )
        try:
            items = json.loads(f.text())["results"]
            if not isinstance(items, list):
                raise TypeError
        except (ValueError, KeyError, TypeError) as exc:
            raise ToolError("malformed_response", "OpenAlex returned invalid JSON") from exc
        out: list[dict[str, Any]] = []
        for r in items[:limit]:
            if not isinstance(r, dict):
                continue
            loc = r.get("primary_location") or {}
            copies = open_copies(r)
            url = (
                (copies[0] if copies else None)
                or (r.get("open_access") or {}).get("oa_url")
                or loc.get("landing_page_url")
                or r.get("doi")
                or r.get("id")
            )
            if isinstance(url, str):
                url = re.sub(r"^http://(dx\.)?(doi\.org/)", r"https://\2", url)
            if not isinstance(url, str) or urlsplit(url).scheme not in ("http", "https"):
                continue
            out.append(
                {
                    "url": url[:2048],
                    "title": str(r.get("display_name") or r.get("title") or "")[:300],
                    "snippet": _abstract(r.get("abstract_inverted_index"))[:1500],
                    "authors": [
                        str(a.get("author", {}).get("display_name", ""))[:120]
                        for a in (r.get("authorships") or [])[:10]
                        if isinstance(a, dict) and a.get("author", {}).get("display_name")
                    ],
                    "published": str(r.get("publication_date") or "")[:10] or None,
                    "doi": str(r["doi"])[:200] if r.get("doi") else None,
                    "venue": str((loc.get("source") or {}).get("display_name") or "")[:200] or None,
                    "work_type": str(r.get("type") or "")[:60] or None,
                    "provider_id": str(r.get("id") or "")[:200] or None,
                    "abstract": _abstract(r.get("abstract_inverted_index"))[:6000] or None,
                    "open_copies": copies[1:5],
                    **_openalex_type(r, loc),
                }
            )
        return out

    def _arxiv(self, query: str, limit: int) -> list[dict[str, Any]]:
        words = arxiv_words(query)
        out = self._arxiv_page(" AND ".join(words), limit)
        if len(out) < limit and len(words) > 3:  # all of them at once was too much to ask
            time.sleep(3)  # arXiv asks for three seconds between requests
            more = self._arxiv_page(" AND ".join([*words[:2], words[-1]]), limit)
            have = {r["url"] for r in out}
            out += [r for r in more if r["url"] not in have]
        return out[:limit]

    def _arxiv_page(self, search: str, limit: int) -> list[dict[str, Any]]:
        f = self.client.fetch(
            f"{self.base_url}/api/query?"
            + urlencode({"search_query": search, "max_results": limit, "sortBy": "relevance"}),
            accept=frozenset({"application/atom+xml", "application/xml", "text/xml"}),
            max_bytes=2_000_000,
        )
        try:
            root = documents._xml(f.body)  # refuses DTDs and entities
        except (ToolError, ElementTree.ParseError) as exc:
            raise ToolError("malformed_response", "arXiv returned invalid XML") from exc
        out: list[dict[str, Any]] = []
        for e in root.iter(f"{ATOM}entry"):
            ident = (e.findtext(f"{ATOM}id") or "").strip()
            if "/api/errors" in ident:
                # arXiv reports query errors as an ordinary entry with HTTP 200 (observed in
                # the Day 12 live smoke test); it must not become a search result.
                detail = " ".join((e.findtext(f"{ATOM}summary") or "").split())[:200]
                raise ToolError("provider_error", f"arXiv reported an error: {detail}")
            pdf = next(
                (
                    link.get("href")
                    for link in e.findall(f"{ATOM}link")
                    if link.get("type") == "application/pdf"
                ),
                None,
            )
            url = pdf or ident
            if not url or urlsplit(url).scheme not in ("http", "https"):
                continue
            arxiv_id, version = _arxiv_id(ident)
            doi = (e.findtext(f"{ARXIV}doi") or "").strip()[:200] or None
            journal_ref = " ".join((e.findtext(f"{ARXIV}journal_ref") or "").split())[:300]
            cat = e.find(f"{ARXIV}primary_category")
            out.append(
                {
                    "url": url[:2048],
                    "title": " ".join((e.findtext(f"{ATOM}title") or "").split())[:300],
                    "snippet": " ".join((e.findtext(f"{ATOM}summary") or "").split())[:1500],
                    "authors": [
                        (a.findtext(f"{ATOM}name") or "")[:120]
                        for a in e.findall(f"{ATOM}author")[:10]
                    ],
                    "published": (e.findtext(f"{ATOM}published") or "")[:10] or None,
                    "doi": doi,
                    "venue": "arXiv (preprint)",
                    "work_type": "preprint",
                    "provider_id": ident[:200] or None,
                    "abstract": " ".join((e.findtext(f"{ATOM}summary") or "").split())[:6000]
                    or None,
                    "arxiv_id": arxiv_id,
                    "version": version,
                    "updated": (e.findtext(f"{ATOM}updated") or "")[:10] or None,
                    "journal_ref": journal_ref or None,
                    "primary_category": (cat.get("term") if cat is not None else None),
                    "publication_type": "preprint",
                    "publication_type_basis": "arXiv e-print"
                    + (
                        "; the authors report a journal reference (not verified)"
                        if journal_ref
                        else "; no journal publication reported"
                    ),
                }
            )
            if len(out) >= limit:
                break
        return out


#: archives whose copies can be read without a visit to the publisher, best first
ARCHIVES = ("arxiv.org", "europepmc.org", "ncbi.nlm.nih.gov", "hal.science", "zenodo.org",
            "osti.gov", "nasa.gov", "biorxiv.org", "chemrxiv.org", "mdpi.com", "frontiersin.org",
            "plos.org", "springeropen.com", "nature.com")  # fmt: skip


def open_copies(work: dict[str, Any]) -> list[str]:
    """Addresses of open copies as PDF, archives first."""
    places = [work.get("best_oa_location"), work.get("primary_location")]
    places += work.get("locations") or []
    urls: list[str] = []
    for p in places:
        u = p.get("pdf_url") if isinstance(p, dict) and p.get("is_oa", True) else None
        if isinstance(u, str) and u not in urls and len(u) <= 2048:
            u = re.sub(r"^http://(arxiv\.org)/", r"https://\1/", u)
            if urlsplit(u).scheme == "https" and u not in urls:
                urls.append(u)

    def rank(u: str) -> int:
        host = urlsplit(u).hostname or ""
        return next((i for i, a in enumerate(ARCHIVES) if host == a or host.endswith("." + a)), 99)

    return sorted(urls, key=rank)


def arxiv_words(query: str) -> list[str]:
    """The words of a search as arXiv wants them, the telling ones first; names such as
    Ti-6Al-4V stay together."""
    words = [w for w in re.findall(r"[^\W_]+(?:[-.][^\W_]+)*", query) if w.casefold() not in STOP]
    words = list(dict.fromkeys(words))[:7] or [query[:100]]
    return [f'all:"{w}"' if "-" in w or "." in w else f"all:{w}" for w in words]


def _abstract(index: Any) -> str:
    """OpenAlex ships abstracts as an inverted index {word: [positions]}."""
    if not isinstance(index, dict):
        return ""
    words: dict[int, str] = {}
    for word, positions in index.items():
        if isinstance(positions, list):
            for p in positions[:1000]:
                if isinstance(p, int) and 0 <= p < 5000:
                    words[p] = str(word)
    return " ".join(words[k] for k in sorted(words))


class ScholarArgs(Args):
    query: str = Field(min_length=1, max_length=300)
    provider: Literal["openalex", "arxiv"]
    max_results: int = Field(default=5, ge=1, le=10)


class Work(Out):
    url: str
    title: str
    snippet: str
    authors: list[str]
    published: str | None
    doi: str | None
    venue: str | None
    work_type: str | None
    provider_id: str | None
    abstract: str | None = None
    arxiv_id: str | None = None
    version: str | None = None
    updated: str | None = None
    journal_ref: str | None = None
    primary_category: str | None = None
    open_copies: list[str] = Field(default_factory=list)
    publication_type: str = "unknown"
    publication_type_basis: str = "not reported"


class ScholarOut(Out):
    query: str
    provider: str
    retrieved_at: datetime
    results: list[Work]


def _backend(a: ScholarArgs, ctx: ToolContext) -> ScholarlyBackend:
    backends = ctx.scholarly or {}
    b = backends.get(a.provider)
    if b is None:
        raise ToolError(
            "unavailable",
            f"scholarly provider {a.provider} is not enabled (scholarly_providers)",
            status=503,
        )
    found: ScholarlyBackend = b
    return found


def _scholar_scope(a: ScholarArgs, ctx: ToolContext) -> list[tuple[str, str | None]]:
    return [("net.fetch", _backend(a, ctx).host)]


async def _scholar(a: ScholarArgs, ctx: ToolContext) -> ScholarOut:
    b = _backend(a, ctx)
    rows = await asyncio.to_thread(b.search, a.query, a.max_results)
    return ScholarOut(
        query=a.query,
        provider=b.name,
        retrieved_at=datetime.now(UTC),
        results=[Work(**r) for r in rows],
    )


def _scholar_health(ctx: ToolContext) -> tuple[str, list[str]]:
    if not ctx.scholarly:
        return "unavailable", ["no scholarly provider enabled; nothing is searched"]
    if ctx.web is None:
        return "unavailable", ["web access is not configured"]
    return "available", [f"enabled: {', '.join(sorted(ctx.scholarly))}"]


def _scholar_sources(a: Any, out: Any) -> tuple[str, str, str | None, list[str]]:
    d = out.model_dump()
    texts = [f"{r['title']} {r['snippet']}" for r in d["results"]]
    return "web", f"{d['provider']}:{d['query']}", None, texts


# ---- web documents -------------------------------------------------------------------------

DOC_ACCEPT = DOC_TYPES | frozenset({"text/plain", "text/markdown", "text/csv"})
FORMAT_BY_TYPE = {
    "application/pdf": "pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "text/plain": "txt",
    "text/markdown": "markdown",
    "text/csv": "csv",
}


class DocArgs(Args):
    url: str = Field(min_length=8, max_length=2048)
    max_chars: int = Field(default=100_000, ge=100, le=1_500_000)


class DocSection(Out):
    title: str
    level: int
    offset: int | None
    page: int | None = None


class DocSource(Out):
    url: str
    final_url: str
    retrieved_at: datetime
    content_type: str
    bytes: int
    sha256: str
    truncated: bool
    redirects: list[str]


class DocOut(Out):
    source: DocSource
    format: Literal["txt", "markdown", "csv", "docx", "pdf"]
    status: Literal["complete", "partial", "failed"]
    warnings: list[str]
    metadata: dict[str, Any]
    sections: list[DocSection]
    text: str
    text_truncated: bool


def _client(ctx: ToolContext) -> WebClient:
    if ctx.web is None:
        raise ToolError("unavailable", "web access is not configured", status=503)
    c: WebClient = ctx.web
    return c


def _doc_scope(a: DocArgs, ctx: ToolContext) -> list[tuple[str, str | None]]:
    return [("net.fetch", _client(ctx).validate(a.url).host)]


async def _read_document(a: DocArgs, ctx: ToolContext) -> DocOut:
    client = _client(ctx)
    f = await asyncio.to_thread(
        client.fetch, a.url, accept=DOC_ACCEPT, max_bytes=documents.MAX_WEB_DOC
    )
    fmt = FORMAT_BY_TYPE.get(f.content_type)
    if fmt is None:
        raise ToolError("unsupported_content_type", f"{f.content_type} is not a document type")

    def run() -> dict[str, Any]:
        if f.truncated:
            return {
                "text": "",
                "sections": [],
                "metadata": {},
                "status": "failed",
                "warnings": [f"document larger than {documents.MAX_WEB_DOC} bytes; not extracted"],
            }
        return documents.extract_bytes(fmt, f.body)

    r = await asyncio.to_thread(run)
    text, status, warnings = r["text"], r["status"], list(r["warnings"])
    if len(text) > a.max_chars:
        warnings.append(f"text truncated to {a.max_chars} characters")
        status = "partial" if status == "complete" else status
    return DocOut(
        source=DocSource(
            url=a.url,
            final_url=f.final_url,
            retrieved_at=f.retrieved_at,
            content_type=f.content_type,
            bytes=len(f.body),
            sha256=sha256_bytes(f.body),
            truncated=f.truncated,
            redirects=f.redirects,
        ),
        format=fmt,
        status=status,
        warnings=warnings,
        metadata=r["metadata"],
        sections=[DocSection(**s) for s in r["sections"]],
        text=text[: a.max_chars],
        text_truncated=len(text) > a.max_chars,
    )


def _doc_health(ctx: ToolContext) -> tuple[str, list[str]]:
    if ctx.web is None:
        return "unavailable", ["web access is not configured"]
    return "available", []


def _doc_sources(a: Any, out: Any) -> tuple[str, str, str | None, list[str]]:
    d = out.model_dump()
    return "document", d["source"]["final_url"], d["source"]["sha256"], [d["text"]]


def scholarly_tools() -> list[Tool]:
    return [
        Tool(
            define(
                id="web.search_scholarly",
                version="0.2.0",
                name="Scholarly search",
                category="web",
                description="Search OpenAlex or arXiv (free public APIs, no key) for works.",
                input_model=ScholarArgs,
                output_model=ScholarOut,
                capabilities=("net.fetch",),
                risk=2,
                side_effect="network_read",
                status="partial",
                note="opt-in: only providers listed in scholarly_providers are contacted",
                documentation="Same network protections as web.read. Metadata is copied from "
                "the provider response only; missing fields stay empty. Output is untrusted.",
                limits=Limits(max_output_bytes=400_000),
            ),
            ScholarArgs,
            ScholarOut,
            _scholar,
            _scholar_scope,
            _scholar_sources,
            _scholar_health,
        ),
        Tool(
            define(
                id="web.read_document",
                version="0.2.0",
                name="Read web document",
                category="document",
                description="Fetch a PDF, DOCX, TXT, Markdown or CSV document by URL and extract "
                "its text, sections, pages and metadata with an honest completeness status.",
                input_model=DocArgs,
                output_model=DocOut,
                capabilities=("net.fetch",),
                risk=2,
                side_effect="network_read",
                status="partial",
                note="PDF extraction has no OCR; see document.extract",
                documentation="Same network protections as web.read; 48 MB limit; output is "
                "untrusted.",
                timeout_s=150,
                limits=Limits(max_output_bytes=7_000_000),
            ),
            DocArgs,
            DocOut,
            _read_document,
            _doc_scope,
            _doc_sources,
            _doc_health,
        ),
    ]
