"""Document tools: bounded text, metadata and section extraction from workspace files.

| Format | Method | Status |
|---|---|---|
| TXT, Markdown | UTF-8 decode; Markdown headings as sections | complete |
| CSV | ``csv`` module; columns as sections, row count, sample | complete (bounded) |
| DOCX | ZIP + XML (stdlib); heading styles as sections | complete for text |
| PDF | ``vector.tools.pdf``: page tree, object streams, ToUnicode | see below |

PDF status is complete only when every page yields decodable text; otherwise partial.

PDF limits: no OCR, no images, no encrypted files, Flate only, no ``/Differences``
glyph-name encodings, approximate layout. DOCX:
tables are flattened, images are not analysed. XML with a DTD is refused (no entity
expansion of any kind).

Every result states ``status`` (complete / partial / failed) and ``warnings``; a document is
never reported as fully extracted when it was not.
"""

from __future__ import annotations

import asyncio
import csv
import io
import re
import zipfile
from typing import Any, Literal
from xml.etree import ElementTree

from pydantic import Field

from vector.papers import reader
from vector.tools import pdf
from vector.tools.base import Args, Out, Tool, ToolContext, define
from vector.tools.files import _health
from vector.tools.models import Limits, ToolError
from vector.tools.summarize import extractive
from vector.tools.workspace import Workspace, sha256_bytes

MAX_DOC = 10 * 1_048_576
MAX_WEB_DOC = 48 * 1_048_576  # papers with photographs reach 40 MB
MAX_INFLATE = 40 * 1_048_576
MAX_STREAMS = 2000
FORMATS = {
    ".txt": "txt",
    ".md": "markdown",
    ".markdown": "markdown",
    ".csv": "csv",
    ".docx": "docx",
    ".pdf": "pdf",
}
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _sections_md(text: str) -> list[dict[str, Any]]:
    out = []
    for m in re.finditer(r"(?m)^(#{1,6})\s+(.+?)\s*#*\s*$", text):
        out.append({"title": m.group(2)[:200], "level": len(m.group(1)), "offset": m.start()})
    return out[:500]


def _csv(data: bytes) -> dict[str, Any]:
    text = data.decode("utf-8", errors="replace")
    warnings = []
    try:
        dialect: Any = csv.Sniffer().sniff(text[:20_000], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
        warnings.append("delimiter not detected; comma assumed")
    rows = csv.reader(io.StringIO(text), dialect)
    header: list[str] = []
    sample: list[list[str]] = []
    count = 0
    for i, row in enumerate(rows):
        if i == 0:
            header = [c[:100] for c in row][:200]
            continue
        count += 1
        if len(sample) < 20:
            sample.append([c[:200] for c in row][:200])
        if count >= 1_000_000:
            warnings.append("stopped counting at 1,000,000 rows")
            break
    lines = [", ".join(header), *(", ".join(r) for r in sample)]
    return {
        "text": "\n".join(lines),
        "sections": [{"title": h, "level": 1, "offset": None} for h in header],
        "metadata": {"columns": header, "rows": count, "sample_rows": len(sample)},
        # the text holds a sample, so the extraction is complete only for small files
        "status": "complete" if count <= len(sample) else "partial",
        "warnings": [*warnings, "text is the header plus a 20-row sample, not every row"],
    }


def _xml(raw: bytes) -> ElementTree.Element:
    """Parse OOXML without DTDs: any DOCTYPE/ENTITY declaration is refused outright, so no
    entity expansion (XXE, billion laughs) can happen."""
    if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:
        raise ToolError("malformed_document", "XML with a DTD is refused")
    return ElementTree.fromstring(raw)  # noqa: S314 - DTDs rejected above


def _docx(data: bytes) -> dict[str, Any]:
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ToolError("malformed_document", "not a valid DOCX (zip) file") from exc
    infos = z.infolist()
    if len(infos) > 2000 or sum(i.file_size for i in infos) > MAX_INFLATE:
        raise ToolError("document_too_large", "the DOCX expands beyond the safety limit")
    try:
        root = _xml(z.read("word/document.xml"))
    except (KeyError, ElementTree.ParseError) as exc:
        raise ToolError("malformed_document", "word/document.xml is missing or invalid") from exc
    paras: list[str] = []
    sections: list[dict[str, Any]] = []
    offset = 0
    for p in root.iter(f"{W}p"):
        style = p.find(f"{W}pPr/{W}pStyle")
        text = "".join(t.text or "" for t in p.iter(f"{W}t"))
        if style is not None and text.strip():
            val = style.get(f"{W}val", "")
            m = re.match(r"(?i)heading\s*(\d)", val)
            if m or val.lower() == "title":
                level = int(m.group(1)) if m else 0
                sections.append({"title": text.strip()[:200], "level": level, "offset": offset})
        paras.append(text)
        offset += len(text) + 1
    meta: dict[str, Any] = {}
    try:
        core = _xml(z.read("docProps/core.xml"))
        for el in core:
            tag = el.tag.split("}")[-1]
            if tag in ("title", "creator", "created", "modified", "subject") and el.text:
                meta[tag] = el.text[:300]
    except (KeyError, ElementTree.ParseError):
        pass
    warnings = []
    if any(n.startswith("word/media/") for n in z.namelist()):
        warnings.append("images are not analysed")
    if root.find(f".//{W}tbl") is not None:
        warnings.append("tables are flattened to text")
    return {
        "text": "\n".join(paras),
        "sections": sections[:500],
        "metadata": meta,
        "status": "complete",
        "warnings": warnings,
    }


def _pdf(data: bytes) -> dict[str, Any]:
    """PDFium first, then our own reader; both in the confined process, never in this one."""
    if not data.startswith(b"%PDF-"):
        raise ToolError("malformed_document", "not a PDF file")
    if (got := reader.read(data)) is not None:
        return got
    got = reader.plain(data, pdf.__name__, MAX_INFLATE, MAX_STREAMS)
    if "refused" in got:
        raise ToolError(*got["refused"])
    return got


def extract_bytes(fmt: str, data: bytes) -> dict[str, Any]:
    if fmt in ("txt", "markdown"):
        if b"\x00" in data[:8192]:
            raise ToolError("malformed_document", "binary content in a text document")
        text = data.decode("utf-8", errors="replace")
        return {
            "text": text,
            "sections": _sections_md(text) if fmt == "markdown" else [],
            "metadata": {"lines": text.count("\n") + 1},
            "status": "complete",
            "warnings": ["invalid UTF-8 replaced"] if "�" in text else [],
        }
    if fmt == "csv":
        return _csv(data)
    if fmt == "docx":
        return _docx(data)
    if fmt == "pdf":
        return _pdf(data)
    raise ToolError("unsupported_file_type", f"unsupported document format {fmt}")


class ExtractArgs(Args):
    path: str = Field(min_length=1, max_length=1024)
    max_chars: int = Field(default=50_000, ge=100, le=200_000)


class Section(Out):
    title: str
    level: int
    offset: int | None
    page: int | None = None


class ExtractOut(Out):
    path: str
    format: Literal["txt", "markdown", "csv", "docx", "pdf"]
    sha256: str
    size: int
    status: Literal["complete", "partial", "failed"]
    warnings: list[str]
    metadata: dict[str, Any]
    sections: list[Section]
    text: str
    text_truncated: bool


def _load(a: Any, ctx: ToolContext) -> tuple[str, str, bytes]:
    ws: Workspace = ctx.workspace
    if ws is None:
        raise ToolError("unavailable", "no workspace is configured", status=503)
    real = ws.resolve(a.path)
    fmt = FORMATS.get(real.suffix.lower())
    if fmt is None:
        raise ToolError(
            "unsupported_file_type",
            f"{real.suffix or 'no extension'} is not a "
            f"supported document type ({', '.join(sorted(FORMATS))})",
        )
    data, _, real = ws.read_bytes(a.path, MAX_DOC)
    return ws.relative(real), fmt, data


async def _extract(a: ExtractArgs, ctx: ToolContext) -> ExtractOut:
    def run() -> ExtractOut:
        rel, fmt, data = _load(a, ctx)
        r = extract_bytes(fmt, data)
        text = r["text"]
        status = r["status"]
        warnings = list(r["warnings"])
        if len(text) > a.max_chars:
            warnings.append(f"text truncated to {a.max_chars} characters")
            if status == "complete":
                status = "partial"
        return ExtractOut(
            path=rel,
            format=fmt,
            sha256=sha256_bytes(data),
            size=len(data),
            status=status,
            warnings=warnings,
            metadata=r["metadata"],
            sections=[Section(**s) for s in r["sections"]],
            text=text[: a.max_chars],
            text_truncated=len(text) > a.max_chars,
        )

    return await asyncio.to_thread(run)


class SummarizeArgs(Args):
    path: str = Field(min_length=1, max_length=1024)
    sentences: int = Field(default=6, ge=1, le=15)


class DocSummaryOut(Out):
    path: str
    format: str
    sha256: str
    extraction_status: Literal["complete", "partial", "failed"]
    warnings: list[str]
    sections: list[str]
    summary: dict[str, Any]


async def _summarize(a: SummarizeArgs, ctx: ToolContext) -> DocSummaryOut:
    def run() -> DocSummaryOut:
        rel, fmt, data = _load(a, ctx)
        r = extract_bytes(fmt, data)
        heads = [s["title"] for s in r["sections"]]
        label = "Extract copied from the document by rules; not a model summary"
        if r["status"] != "complete":
            label += (
                f"; extraction was {r['status']}, so the summary covers only what was extracted"
            )
        return DocSummaryOut(
            path=rel,
            format=fmt,
            sha256=sha256_bytes(data),
            extraction_status=r["status"],
            warnings=r["warnings"],
            sections=heads[:50],
            summary={
                "kind": "extractive",
                "generated": True,
                "label": label,
                "text": extractive(r["text"], sentences=a.sentences, headings=heads),
            },
        )

    return await asyncio.to_thread(run)


def _scope(a: Any, ctx: ToolContext) -> list[tuple[str, str | None]]:
    if ctx.workspace is None:
        raise ToolError("unavailable", "no workspace is configured", status=503)
    return [("fs.read", str(ctx.workspace.resolve(a.path)))]


def _sources(a: Any, out: Any) -> tuple[str, str, str | None, list[str]]:
    d = out.model_dump()
    return (
        "document",
        f"{d['path']}",
        d.get("sha256"),
        [str(d.get("text", "")), str((d.get("summary") or {}).get("text", ""))],
    )


_DOC = (
    "Workspace documents only (TXT, Markdown, CSV, DOCX, PDF), 10 MiB limit, bounded "
    "decompression. Output says whether extraction was complete, partial or failed."
)


def document_tools() -> list[Tool]:
    lim = Limits(max_file_bytes=MAX_DOC, max_output_bytes=600_000)
    return [
        Tool(
            define(
                id="document.extract",
                name="Extract document",
                category="document",
                description="Text, metadata and sections from a workspace document.",
                input_model=ExtractArgs,
                output_model=ExtractOut,
                capabilities=("fs.read",),
                risk=0,
                side_effect="none",
                status="partial",
                note="PDF support is minimal (no font encodings, no OCR)",
                documentation=_DOC,
                limits=lim,
                timeout_s=30,
            ),
            ExtractArgs,
            ExtractOut,
            _extract,
            _scope,
            _sources,
            _health,
        ),
        Tool(
            define(
                id="document.summarize",
                name="Summarize document",
                category="document",
                description="Extractive (rules) summary of a workspace document, labelled "
                "with the extraction status.",
                input_model=SummarizeArgs,
                output_model=DocSummaryOut,
                capabilities=("fs.read",),
                risk=0,
                side_effect="none",
                status="partial",
                note="extractive only; model summaries of documents are planned",
                documentation=_DOC,
                limits=lim,
                timeout_s=30,
            ),
            SummarizeArgs,
            DocSummaryOut,
            _summarize,
            _scope,
            _sources,
            _health,
        ),
    ]
