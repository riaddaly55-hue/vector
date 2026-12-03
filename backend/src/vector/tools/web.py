"""Web tools: search (owner-configured backend), read, extract, summarize.

Retrieved content is untrusted data; summaries are labelled as generated and are returned
next to the source reference, never instead of it.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import UTC, datetime
from typing import Any, Literal
from urllib.parse import urlencode, urlsplit

from pydantic import Field

from vector.tools.base import Args, Out, Tool, ToolContext, define
from vector.tools.html import parse_html
from vector.tools.models import Limits, ToolError
from vector.tools.net import WebClient
from vector.tools.summarize import extractive
from vector.tools.trust import wrap

MAX_CHARS = 100_000


def _client(ctx: ToolContext) -> WebClient:
    if ctx.web is None:
        raise ToolError("unavailable", "web access is not configured", status=503)
    c: WebClient = ctx.web
    return c


def _health(ctx: ToolContext) -> tuple[str, list[str]]:
    if ctx.web is None:
        return "unavailable", ["web access is not configured"]
    return "available", ["network reachability is not probed (no background requests)"]


def _url_scope(a: Any, ctx: ToolContext) -> list[tuple[str, str | None]]:
    t = _client(ctx).validate(a.url)  # SSRF checks already at proposal time
    caps: list[tuple[str, str | None]] = [("net.fetch", t.host)]
    if getattr(a, "mode", None) == "model":
        caps.append(("model.invoke", "summary"))
    return caps


async def _get(ctx: ToolContext, url: str, *, max_bytes: int | None = None) -> Any:
    return await asyncio.to_thread(_client(ctx).fetch, url, max_bytes=max_bytes)


def _page(f: Any) -> dict[str, Any]:
    if f.content_type in ("text/html", "application/xhtml+xml"):
        return parse_html(f.text(), f.final_url)
    return {"title": "", "description": "", "headings": [], "links": [], "text": f.text()}


class SourceRef(Out):
    url: str
    final_url: str
    retrieved_at: datetime
    status: int
    content_type: str
    bytes: int
    sha256: str
    truncated: bool
    redirects: list[str]


def _ref(f: Any) -> SourceRef:
    return SourceRef(
        url=f.url,
        final_url=f.final_url,
        retrieved_at=f.retrieved_at,
        status=f.status,
        content_type=f.content_type,
        bytes=len(f.body),
        sha256=hashlib.sha256(f.body).hexdigest(),
        truncated=f.truncated,
        redirects=f.redirects,
    )


def _sources(a: Any, out: Any) -> tuple[str, str, str | None, list[str]]:
    d = out.model_dump()
    src = d.get("source") or {}
    texts = [
        str(d.get("text", "")),
        str(d.get("title", "")),
        str((d.get("summary") or {}).get("text", "")),
        str(src.get("excerpt", "")),
    ]
    texts += [
        str(r.get("snippet", "")) + " " + str(r.get("title", "")) for r in d.get("results", [])
    ]
    return (
        "web",
        str(src.get("final_url") or getattr(a, "url", "") or d.get("backend", "")),
        src.get("sha256"),
        texts,
    )


# ---- web.read ----------------------------------------------------------------------------


class ReadArgs(Args):
    url: str = Field(min_length=8, max_length=2048)
    max_chars: int = Field(default=20_000, ge=100, le=MAX_CHARS)


class ReadOut(Out):
    source: SourceRef
    title: str
    text: str
    text_truncated: bool


async def _read(a: ReadArgs, ctx: ToolContext) -> ReadOut:
    f = await _get(ctx, a.url)
    page = _page(f)
    text = str(page["text"])
    return ReadOut(
        source=_ref(f),
        title=str(page["title"]),
        text=text[: a.max_chars],
        text_truncated=len(text) > a.max_chars or f.truncated,
    )


# ---- web.extract -------------------------------------------------------------------------

Field_ = Literal["title", "description", "headings", "links", "text"]


class ExtractArgs(Args):
    url: str = Field(min_length=8, max_length=2048)
    fields: list[Field_] = Field(
        default=["title", "description", "headings", "links"], min_length=1, max_length=5
    )
    max_links: int = Field(default=50, ge=1, le=200)
    max_chars: int = Field(default=5000, ge=100, le=MAX_CHARS)


class ExtractOut(Out):
    source: SourceRef
    title: str | None = None
    description: str | None = None
    headings: list[dict[str, str]] | None = None
    links: list[dict[str, str]] | None = None
    text: str | None = None


async def _extract(a: ExtractArgs, ctx: ToolContext) -> ExtractOut:
    f = await _get(ctx, a.url)
    page = _page(f)
    out: dict[str, Any] = {"source": _ref(f)}
    for k in a.fields:
        v = page[k]
        if k == "links":
            v = list(v)[: a.max_links]
        if k == "text":
            v = str(v)[: a.max_chars]
        out[k] = v
    return ExtractOut(**out)


# ---- web.summarize -----------------------------------------------------------------------


class SummarizeArgs(Args):
    url: str = Field(min_length=8, max_length=2048)
    mode: Literal["extractive", "model"] = "extractive"
    sentences: int = Field(default=5, ge=1, le=15)


class SourceExcerpt(SourceRef):
    title: str
    excerpt: str


class Summary(Out):
    kind: Literal["extractive", "model"]
    generated: Literal[True] = True
    label: str
    text: str
    provider: str | None = None
    model: str | None = None
    decision_ids: list[str] = Field(default_factory=list)


class SummarizeOut(Out):
    source: SourceExcerpt
    summary: Summary


async def _summarize(a: SummarizeArgs, ctx: ToolContext) -> SummarizeOut:
    f = await _get(ctx, a.url)
    page = _page(f)
    text = str(page["text"])
    ref = _ref(f)
    source = SourceExcerpt(**ref.model_dump(), title=str(page["title"]), excerpt=text[:1500])
    heads = [h["text"] for h in page["headings"]]
    if a.mode == "extractive":
        summary = Summary(
            kind="extractive",
            label="Extract copied from the source by rules; not a model summary",
            text=extractive(text, sentences=a.sentences, headings=heads),
        )
    else:
        if ctx.summarizer is None:
            raise ToolError("no_model", "no model is configured for summaries", status=503)
        from vector.tools.models import Provenance

        prov = Provenance(
            source_kind="web",
            ref=f.final_url,
            retrieved_at=f.retrieved_at,
            tool_id="web.summarize",
            execution_id=ctx.execution_id,
        )
        res = await ctx.summarizer.model(wrap(text, prov, limit=12_000), actor=ctx.actor)
        summary = Summary(
            kind="model",
            label="Generated by a model from untrusted source content; unverified",
            text=res["text"],
            provider=res.get("provider"),
            model=res.get("model"),
            decision_ids=res.get("decision_ids", []),
        )
    return SummarizeOut(source=source, summary=summary)


# ---- web.search --------------------------------------------------------------------------


class SearchBackend:
    """A SearXNG-compatible JSON search endpoint run or chosen by the owner (free, no key).
    Its host is explicitly allowed in the network policy; nothing is searched otherwise."""

    def __init__(self, base_url: str, client: WebClient) -> None:
        self.base_url = base_url.rstrip("/")
        self.client = client
        self.name = f"searxng:{urlsplit(base_url).hostname}"

    @property
    def host(self) -> str:
        return urlsplit(self.base_url).hostname or ""

    def search(self, query: str, limit: int) -> list[dict[str, str]]:
        f = self.client.fetch(
            f"{self.base_url}/search?{urlencode({'q': query, 'format': 'json'})}",
            accept=frozenset({"application/json"}),
            max_bytes=1_000_000,
        )
        try:
            data = json.loads(f.text())
            items = data["results"]
            if not isinstance(items, list):
                raise TypeError
        except (ValueError, KeyError, TypeError) as exc:
            raise ToolError(
                "malformed_response", "the search backend returned invalid JSON"
            ) from exc
        out = []
        for r in items:
            if not isinstance(r, dict) or not isinstance(r.get("url"), str):
                continue
            if urlsplit(r["url"]).scheme not in ("http", "https"):
                continue
            out.append(
                {
                    "url": r["url"][:2048],
                    "title": str(r.get("title", ""))[:300],
                    "snippet": str(r.get("content", ""))[:500],
                }
            )
            if len(out) >= limit:
                break
        return out


class SearchArgs(Args):
    query: str = Field(min_length=1, max_length=300)
    max_results: int = Field(default=5, ge=1, le=10)


class Result(Out):
    url: str
    title: str
    snippet: str


class SearchOut(Out):
    query: str
    backend: str
    retrieved_at: datetime
    results: list[Result]


def _search_backend(ctx: ToolContext) -> SearchBackend:
    if ctx.search is None:
        raise ToolError(
            "unavailable", "no search backend is configured (set a SearXNG URL)", status=503
        )
    b: SearchBackend = ctx.search
    return b


def _search_scope(a: SearchArgs, ctx: ToolContext) -> list[tuple[str, str | None]]:
    return [("net.fetch", _search_backend(ctx).host)]


async def _search(a: SearchArgs, ctx: ToolContext) -> SearchOut:
    b = _search_backend(ctx)
    rows = await asyncio.to_thread(b.search, a.query, a.max_results)
    return SearchOut(
        query=a.query,
        backend=b.name,
        retrieved_at=datetime.now(UTC),
        results=[Result(**r) for r in rows],
    )


def _search_health(ctx: ToolContext) -> tuple[str, list[str]]:
    if ctx.search is None:
        return "unavailable", ["no search backend configured; nothing is searched"]
    return _health(ctx)


_DOC = (
    "HTTPS only by default; loopback, private, link-local and reserved addresses are "
    "blocked, also after DNS resolution and on every redirect; the connection is pinned to "
    "the validated address. 2 MB / 15 s limits; HTML, text, JSON, CSV only. Output is "
    "untrusted data."
)


def web_tools() -> list[Tool]:
    lim = Limits(max_output_bytes=400_000)
    return [
        Tool(
            define(
                id="web.search",
                name="Web search",
                category="web",
                description="Search through the owner-configured SearXNG-compatible backend.",
                input_model=SearchArgs,
                output_model=SearchOut,
                capabilities=("net.fetch",),
                risk=2,
                side_effect="network_read",
                status="partial",
                note="needs a search backend URL; none is bundled",
                documentation=_DOC + " No paid search API is used.",
                limits=lim,
            ),
            SearchArgs,
            SearchOut,
            _search,
            _search_scope,
            _sources,
            _search_health,
        ),
        Tool(
            define(
                id="web.read",
                name="Read web page",
                category="web",
                description="Fetch a page and return its readable text with the source reference.",
                input_model=ReadArgs,
                output_model=ReadOut,
                capabilities=("net.fetch",),
                risk=2,
                side_effect="network_read",
                status="implemented",
                documentation=_DOC,
                limits=lim,
            ),
            ReadArgs,
            ReadOut,
            _read,
            _url_scope,
            _sources,
            _health,
        ),
        Tool(
            define(
                id="web.extract",
                name="Extract from web page",
                category="web",
                description="Fetch a page and extract title, description, headings, links or text.",
                input_model=ExtractArgs,
                output_model=ExtractOut,
                capabilities=("net.fetch",),
                risk=2,
                side_effect="network_read",
                status="implemented",
                documentation=_DOC,
                limits=lim,
            ),
            ExtractArgs,
            ExtractOut,
            _extract,
            _url_scope,
            _sources,
            _health,
        ),
        Tool(
            define(
                id="web.summarize",
                name="Summarize web page",
                category="web",
                description="Fetch a page and return an extractive (rules) or model summary "
                "next to the source excerpt.",
                input_model=SummarizeArgs,
                output_model=SummarizeOut,
                capabilities=("net.fetch",),
                risk=2,
                side_effect="network_read",
                status="partial",
                note="extractive mode works offline; model mode needs a configured model "
                "and Guardian approval of the model call",
                documentation=_DOC + " The summary is labelled generated.",
                limits=lim,
                timeout_s=90,
            ),
            SummarizeArgs,
            SummarizeOut,
            _summarize,
            _url_scope,
            _sources,
            _health,
        ),
    ]
