"""Workspace-scoped file tools: read, write, search, list, create_directory, metadata."""

from __future__ import annotations

import asyncio
import fnmatch
import os
import stat
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import Field

from vector.kernel.redaction import redact_text
from vector.tools.base import Args, Out, Tool, ToolContext, define
from vector.tools.models import Limits, ToolError
from vector.tools.workspace import SENSITIVE, TEXT_SUFFIXES, Workspace, sha256_bytes

MAX_FILE = 1_048_576
MAX_SCAN_FILES = 2000


def _ws(ctx: ToolContext) -> Workspace:
    if ctx.workspace is None:
        raise ToolError("unavailable", "no workspace is configured", status=503)
    ws: Workspace = ctx.workspace
    return ws


def _when(ts: float) -> datetime:
    return datetime.fromtimestamp(ts, UTC)


def _text_type(path: Path) -> bool:
    return path.suffix.lower() in TEXT_SUFFIXES


def _decode(data: bytes) -> tuple[str, bool]:
    if b"\x00" in data[:8192]:
        raise ToolError("binary_file", "the file looks binary; use document.extract for PDF/DOCX")
    try:
        return data.decode("utf-8"), False
    except UnicodeDecodeError:
        return data.decode("utf-8", errors="replace"), True


def _health(ctx: ToolContext) -> tuple[str, list[str]]:
    if ctx.workspace is None:
        return "unavailable", ["no workspace configured"]
    root = ctx.workspace.root
    if not root.is_dir():
        return "unavailable", [f"workspace {root} does not exist"]
    return "available", []


def _sources(kind: str = "file"):  # type: ignore[no-untyped-def]
    def f(args: Args, out: Out) -> tuple[str, str, str | None, list[str]]:
        data = out.model_dump()
        texts = (
            [str(data.get("text", ""))]
            + [str(m.get("text", "")) for m in data.get("matches", [])]
            + [str(e.get("path", "")) for e in data.get("entries", [])]
        )
        return kind, str(data.get("path", getattr(args, "path", ""))), data.get("sha256"), texts

    return f


# ---- file.read --------------------------------------------------------------------------


class ReadArgs(Args):
    path: str = Field(min_length=1, max_length=1024)
    offset_line: int = Field(default=0, ge=0)
    max_lines: int = Field(default=2000, ge=1, le=20_000)


class ReadOut(Out):
    path: str
    size: int
    sha256: str
    modified_at: datetime
    text: str
    first_line: int
    lines_returned: int
    total_lines: int
    truncated: bool
    decoding_errors: bool


def _read_scope(a: ReadArgs, ctx: ToolContext) -> list[tuple[str, str | None]]:
    return [("fs.read", str(_ws(ctx).resolve(a.path)))]


async def _read(a: ReadArgs, ctx: ToolContext) -> ReadOut:
    def run() -> ReadOut:
        ws = _ws(ctx)
        real = ws.resolve(a.path)
        if not _text_type(real):
            raise ToolError(
                "unsupported_file_type",
                f"{real.suffix} is not a supported text type; use document.extract for documents",
            )
        data, st, real = ws.read_bytes(a.path, MAX_FILE)
        text, errors = _decode(data)
        lines = text.splitlines(keepends=True)
        part = lines[a.offset_line : a.offset_line + a.max_lines]
        return ReadOut(
            path=ws.relative(real),
            size=st.st_size,
            sha256=sha256_bytes(data),
            modified_at=_when(st.st_mtime),
            text="".join(part),
            first_line=a.offset_line,
            lines_returned=len(part),
            total_lines=len(lines),
            truncated=a.offset_line + len(part) < len(lines),
            decoding_errors=errors,
        )

    return await asyncio.to_thread(run)


# ---- file.write -------------------------------------------------------------------------


class WriteArgs(Args):
    path: str = Field(min_length=1, max_length=1024)
    content: str = Field(max_length=MAX_FILE)
    mode: Literal["create", "overwrite"] = "create"
    expected_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class WriteOut(Out):
    path: str
    sha256: str
    bytes: int
    created: bool
    previous_sha256: str | None


def _write_scope(a: WriteArgs, ctx: ToolContext) -> list[tuple[str, str | None]]:
    ws = _ws(ctx)
    parent = str(Path(a.path).parent)
    base = ws.resolve(parent) if parent not in ("", ".") else ws.root
    ws.resolve(a.path)  # validates the name itself (traversal, sensitive, symlink escape)
    if Path(a.path).suffix.lower() not in TEXT_SUFFIXES:
        raise ToolError("unsupported_file_type", "only text files can be written")
    if redact_text(a.content) != a.content:
        raise ToolError(
            "secret_in_content",
            "the content contains what looks like a credential; it is not written",
        )
    return [("fs.write", str(base / Path(a.path).name))]


async def _write(a: WriteArgs, ctx: ToolContext) -> WriteOut:
    def run() -> WriteOut:
        ws = _ws(ctx)
        data = a.content.encode("utf-8")
        real, previous = ws.write_atomic(
            a.path, data, mode=a.mode, expected_sha256=a.expected_sha256
        )
        return WriteOut(
            path=ws.relative(real),
            sha256=sha256_bytes(data),
            bytes=len(data),
            created=previous is None,
            previous_sha256=previous,
        )

    return await asyncio.to_thread(run)


# ---- file.list --------------------------------------------------------------------------


class ListArgs(Args):
    path: str = Field(default=".", max_length=1024)
    recursive: bool = False
    include_hidden: bool = False
    max_entries: int = Field(default=200, ge=1, le=500)


class Entry(Out):
    path: str
    type: Literal["file", "directory", "symlink", "other"]
    size: int | None = None
    target_inside: bool | None = None


class ListOut(Out):
    path: str
    entries: list[Entry]
    excluded: int
    truncated: bool


def _dir_scope(a: ListArgs, ctx: ToolContext) -> list[tuple[str, str | None]]:
    return [("fs.read", str(_ws(ctx).resolve(a.path)))]


def _excluded(name: str, hidden_ok: bool) -> bool:
    low = name.lower()
    if any(fnmatch.fnmatch(low, p) for p in SENSITIVE):
        return True
    return name.startswith(".") and not hidden_ok


def _walk(ws: Workspace, start: Path, recursive: bool, hidden: bool):  # type: ignore[no-untyped-def]
    stack = [start]
    while stack:
        d = stack.pop()
        try:
            items = sorted(os.scandir(d), key=lambda e: e.name)
        except OSError:
            continue
        for e in items:
            yield e
            if recursive and e.is_dir(follow_symlinks=False) and not _excluded(e.name, hidden):
                stack.append(Path(e.path))


async def _list(a: ListArgs, ctx: ToolContext) -> ListOut:
    def run() -> ListOut:
        ws = _ws(ctx)
        start = ws.resolve(a.path)
        if not start.is_dir():
            raise ToolError("not_a_directory", "the path is not a directory")
        entries: list[Entry] = []
        excluded, truncated = 0, False
        for e in _walk(ws, start, a.recursive, a.include_hidden):
            if _excluded(e.name, a.include_hidden):
                excluded += 1
                continue
            if len(entries) >= a.max_entries:
                truncated = True
                break
            rel = Path(e.path).relative_to(ws.root).as_posix()
            if e.is_symlink():
                inside = ws._inside(Path(os.path.realpath(e.path)))
                entries.append(Entry(path=rel, type="symlink", target_inside=inside))
            elif e.is_dir(follow_symlinks=False):
                entries.append(Entry(path=rel, type="directory"))
            elif e.is_file(follow_symlinks=False):
                entries.append(
                    Entry(path=rel, type="file", size=e.stat(follow_symlinks=False).st_size)
                )
            else:
                entries.append(Entry(path=rel, type="other"))
        return ListOut(
            path=ws.relative(start), entries=entries, excluded=excluded, truncated=truncated
        )

    return await asyncio.to_thread(run)


# ---- file.search ------------------------------------------------------------------------


class SearchArgs(Args):
    query: str = Field(min_length=1, max_length=200)
    path: str = Field(default=".", max_length=1024)
    glob: str = Field(default="*", max_length=100)
    case_sensitive: bool = False
    max_results: int = Field(default=100, ge=1, le=500)


class Match(Out):
    path: str
    line: int
    text: str


class SearchOut(Out):
    path: str
    query: str
    matches: list[Match]
    files_scanned: int
    files_skipped: int
    truncated: bool


async def _search(a: SearchArgs, ctx: ToolContext) -> SearchOut:
    def run() -> SearchOut:
        ws = _ws(ctx)
        start = ws.resolve(a.path)
        if not start.is_dir():
            raise ToolError("not_a_directory", "the path is not a directory")
        needle = a.query if a.case_sensitive else a.query.lower()
        matches: list[Match] = []
        scanned = skipped = 0
        truncated = False
        for e in _walk(ws, start, True, False):
            if ctx.cancel.is_set():
                raise ToolError("cancelled", "cancelled")
            if _excluded(e.name, False) or not e.is_file(follow_symlinks=False):
                continue
            if not fnmatch.fnmatch(e.name, a.glob) or not _text_type(Path(e.name)):
                continue
            if scanned >= MAX_SCAN_FILES:
                truncated = True
                break
            rel = Path(e.path).relative_to(ws.root).as_posix()
            try:
                data, _, _ = ws.read_bytes(rel, MAX_FILE)
                text, _ = _decode(data)
            except ToolError:
                skipped += 1
                continue
            scanned += 1
            for no, line in enumerate(text.splitlines(), start=1):
                hay = line if a.case_sensitive else line.lower()
                if needle in hay:
                    matches.append(Match(path=rel, line=no, text=line[:300]))
                    if len(matches) >= a.max_results:
                        return SearchOut(
                            path=ws.relative(start),
                            query=a.query,
                            matches=matches,
                            files_scanned=scanned,
                            files_skipped=skipped,
                            truncated=True,
                        )
        return SearchOut(
            path=ws.relative(start),
            query=a.query,
            matches=matches,
            files_scanned=scanned,
            files_skipped=skipped,
            truncated=truncated,
        )

    return await asyncio.to_thread(run)


def _search_scope(a: SearchArgs, ctx: ToolContext) -> list[tuple[str, str | None]]:
    return [("fs.read", str(_ws(ctx).resolve(a.path)))]


# ---- file.create_directory --------------------------------------------------------------


class MkdirArgs(Args):
    path: str = Field(min_length=1, max_length=1024)
    parents: bool = False


class MkdirOut(Out):
    path: str
    created: bool


def _mkdir_scope(a: MkdirArgs, ctx: ToolContext) -> list[tuple[str, str | None]]:
    ws = _ws(ctx)
    ws._clean(a.path)
    return [("fs.write", str(ws.root / a.path))]


async def _mkdir(a: MkdirArgs, ctx: ToolContext) -> MkdirOut:
    def run() -> MkdirOut:
        ws = _ws(ctx)
        real, created = ws.mkdir(a.path, parents=a.parents)
        return MkdirOut(path=ws.relative(real), created=created)

    return await asyncio.to_thread(run)


# ---- file.metadata ----------------------------------------------------------------------


class MetaArgs(Args):
    path: str = Field(min_length=1, max_length=1024)


class MetaOut(Out):
    path: str
    type: Literal["file", "directory", "other"]
    size: int
    modified_at: datetime
    suffix: str
    text_type: bool
    sha256: str | None


def _meta_scope(a: MetaArgs, ctx: ToolContext) -> list[tuple[str, str | None]]:
    return [("fs.read", str(_ws(ctx).resolve(a.path)))]


async def _meta(a: MetaArgs, ctx: ToolContext) -> MetaOut:
    def run() -> MetaOut:
        ws = _ws(ctx)
        real = ws.resolve(a.path)
        try:
            st = os.stat(real)
        except FileNotFoundError as exc:
            raise ToolError("not_found", "no such path in the workspace", status=404) from exc
        kind: Literal["file", "directory", "other"] = (
            "file"
            if stat.S_ISREG(st.st_mode)
            else "directory"
            if stat.S_ISDIR(st.st_mode)
            else "other"
        )
        digest = None
        if kind == "file" and st.st_size <= MAX_FILE:
            data, _, _ = ws.read_bytes(a.path, MAX_FILE)
            digest = sha256_bytes(data)
        return MetaOut(
            path=ws.relative(real),
            type=kind,
            size=st.st_size,
            modified_at=_when(st.st_mtime),
            suffix=real.suffix,
            text_type=_text_type(real),
            sha256=digest,
        )

    return await asyncio.to_thread(run)


_DOC = (
    "Paths are relative to the configured workspace. Absolute paths, '..', symlink escapes "
    "and credential/key/environment files are refused."
)


def file_tools() -> list[Tool]:
    lim = Limits(max_file_bytes=MAX_FILE)
    return [
        Tool(
            define(
                id="file.read",
                name="Read file",
                category="file",
                description="Read a UTF-8 text file in the workspace (line window).",
                input_model=ReadArgs,
                output_model=ReadOut,
                capabilities=("fs.read",),
                risk=0,
                side_effect="none",
                status="implemented",
                limits=lim,
                documentation=_DOC + " Text types only; 1 MiB limit.",
            ),
            ReadArgs,
            ReadOut,
            _read,
            _read_scope,
            _sources(),
            _health,
        ),
        Tool(
            define(
                id="file.write",
                name="Write file",
                category="file",
                description="Create or overwrite a text file atomically.",
                input_model=WriteArgs,
                output_model=WriteOut,
                capabilities=("fs.write",),
                risk=1,
                side_effect="local_write",
                status="implemented",
                limits=lim,
                idempotent=False,
                permissions=("overwrite requires the sha256 of the version read",),
                documentation=_DOC + " Atomic replace; content with credentials is "
                "refused; overwriting requires expected_sha256 (no lost updates).",
            ),
            WriteArgs,
            WriteOut,
            _write,
            _write_scope,
            _sources(),
            _health,
        ),
        Tool(
            define(
                id="file.search",
                name="Search files",
                category="file",
                description="Literal text search in workspace text files.",
                input_model=SearchArgs,
                output_model=SearchOut,
                capabilities=("fs.read",),
                risk=0,
                side_effect="none",
                status="implemented",
                limits=lim,
                documentation=_DOC + f" Scans at most {MAX_SCAN_FILES} files.",
            ),
            SearchArgs,
            SearchOut,
            _search,
            _search_scope,
            _sources(),
            _health,
        ),
        Tool(
            define(
                id="file.list",
                name="List directory",
                category="file",
                description="List a workspace directory (symlinks are not followed).",
                input_model=ListArgs,
                output_model=ListOut,
                capabilities=("fs.read",),
                risk=0,
                side_effect="none",
                status="implemented",
                documentation=_DOC,
            ),
            ListArgs,
            ListOut,
            _list,
            _dir_scope,
            _sources(),
            _health,
        ),
        Tool(
            define(
                id="file.create_directory",
                name="Create directory",
                category="file",
                description="Create a directory inside the workspace.",
                input_model=MkdirArgs,
                output_model=MkdirOut,
                capabilities=("fs.write",),
                risk=1,
                side_effect="local_write",
                status="implemented",
                documentation=_DOC,
            ),
            MkdirArgs,
            MkdirOut,
            _mkdir,
            _mkdir_scope,
            _sources(),
            _health,
        ),
        Tool(
            define(
                id="file.metadata",
                name="File metadata",
                category="file",
                description="Size, type, modification time and sha256 of a path.",
                input_model=MetaArgs,
                output_model=MetaOut,
                capabilities=("fs.read",),
                risk=0,
                side_effect="none",
                status="implemented",
                documentation=_DOC,
            ),
            MetaArgs,
            MetaOut,
            _meta,
            _meta_scope,
            _sources(),
            _health,
        ),
    ]
