"""Schemas shared by the programming engine (``programming.*.v0``)."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ParseLevel = Literal["fully_parsed", "partially_parsed", "textually_inspected", "unsupported"]
Role = Literal["source", "test", "config", "docs", "build", "data", "other"]
Severity = Literal["error", "warning", "info"]
Category = Literal["syntax", "bug_risk", "security", "quality", "style", "dependency", "docs"]

PROJECT_SCHEMA = "programming.project.v0"
ANALYSIS_SCHEMA = "programming.analysis.v0"
DIAGNOSIS_SCHEMA = "programming.diagnosis.v0"
PATCH_SCHEMA = "programming.patch.v0"
VERIFICATION_SCHEMA = "programming.verification.v0"


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class SourceFile:
    """One file of a snapshot: decoded text (None when binary/undecodable) and its sha256
    over the raw bytes, which is what patches are bound to."""

    path: str
    sha256: str
    size: int
    text: str | None


@dataclass
class Snapshot:
    """Files read from an authorized workspace directory, keyed by POSIX path relative to
    ``root`` (itself relative to the workspace root). ``skipped`` lists what was not read."""

    root: str
    files: dict[str, SourceFile] = field(default_factory=dict)
    skipped: list[dict[str, str]] = field(default_factory=list)
    truncated: bool = False

    def digest(self) -> str:
        h = hashlib.sha256()
        for p in sorted(self.files):
            h.update(f"{p}\0{self.files[p].sha256}\n".encode())
        return h.hexdigest()

    def text(self, path: str) -> str | None:
        f = self.files.get(path)
        return None if f is None else f.text


class Loc(BaseModel):
    """A source reference: always a real path in the snapshot; line/col are 1-based."""

    model_config = ConfigDict(extra="forbid")

    path: str
    line: int | None = None
    col: int | None = None
    end_line: int | None = None


class Symbol(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    kind: Literal[
        "function", "async_function", "class", "method", "interface", "type", "variable", "enum"
    ]
    qualname: str
    line: int
    end_line: int
    exported: bool = True
    params: list[str] = Field(default_factory=list)
    required_params: int | None = None  # positional parameters without default (Python)
    accepts_varargs: bool = False
    decorators: list[str] = Field(default_factory=list)
    calls: list[str] = Field(default_factory=list)  # names called inside (bounded)
    complexity: int | None = None
    annotated: bool | None = None


class Import(BaseModel):
    model_config = ConfigDict(extra="forbid")

    module: str  # as written (Python dotted, possibly relative; JS specifier)
    names: list[str] = Field(default_factory=list)
    line: int
    resolved: str | None = None  # path in the snapshot when internal
    external: str | None = None  # top-level external package name


class Issue(BaseModel):
    """A finding of a parser or a static rule. ``basis`` says how it was found."""

    model_config = ConfigDict(extra="forbid")

    rule: str
    severity: Severity
    category: Category
    message: str
    loc: Loc
    snippet: str = ""
    basis: Literal["parser", "static_rule", "text_rule", "cross_file"] = "static_rule"
    suppressed: bool = False  # the line carries a suppression comment (noqa, eslint-disable)


class Route(BaseModel):
    model_config = ConfigDict(extra="forbid")

    method: str
    path: str
    handler: str
    loc: Loc
    framework: str


class FileInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str
    language: str
    parse_level: ParseLevel
    parser: str
    role: Role
    sha256: str
    size: int
    lines: int
    module: str | None = None
    symbols: list[Symbol] = Field(default_factory=list)
    imports: list[Import] = Field(default_factory=list)
    routes: list[Route] = Field(default_factory=list)
    issues: list[Issue] = Field(default_factory=list)
    entry_point: bool = False
    tests: list[str] = Field(default_factory=list)  # discovered test names
    meta: dict[str, Any] = Field(default_factory=dict)
