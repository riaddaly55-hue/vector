"""JSON, YAML and TOML (fully parsed) and Markdown (outline: partially parsed).

| rule | finding |
|---|---|
| DA000 | parse error (syntax) |
| DA001 | duplicate key (the later value silently wins) |
| MD001 | unclosed code fence |
| MD002 | relative link to a file that is not in the project (checked across files) |
"""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

import yaml

from vector.programming.model import Issue, Loc
from vector.programming.secrets import clean

_TOML_POS = re.compile(r"at line (\d+), column (\d+)")
_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_LINK = re.compile(r"(?<!!)\[([^\]]*)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
_FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")


@dataclass
class DataResult:
    ok: bool
    data: Any = None
    issues: list[Issue] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)
    parser: str = ""


def _err(
    path: str,
    lines: list[str],
    msg: str,
    line: int | None,
    col: int | None = None,
    rule: str = "DA000",
    sev: str = "error",
    cat: str = "syntax",
    basis: str = "parser",
) -> Issue:
    snippet = clean(lines[line - 1].strip())[:200] if line and 0 < line <= len(lines) else ""
    return Issue(
        rule=rule,
        severity=sev,
        category=cat,
        message=msg,
        loc=Loc(path=path, line=line, col=col),
        snippet=snippet,
        basis=basis,
    )


def _line_of(lines: list[str], needle: str, nth: int) -> int | None:
    seen = 0
    for i, line in enumerate(lines, 1):
        if needle in line:
            seen += 1
            if seen == nth:
                return i
    return None


def _jsonc(text: str) -> str:
    """Strip // and /* */ comments and trailing commas, outside strings (tsconfig style)."""
    out, i, n, in_str = [], 0, len(text), False
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if c == '"':
                in_str = False
        elif c == '"':
            in_str = True
            out.append(c)
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            seg = text[i : (n if j < 0 else j + 2)]
            out.append("\n" * seg.count("\n"))
            i = n if j < 0 else j + 2
            continue
        else:
            out.append(c)
        i += 1
    return re.sub(r",(\s*[}\]])", r"\1", "".join(out))


def parse_json(path: str, text: str) -> DataResult:
    lines = text.splitlines()
    name = PurePosixPath(path).name
    jsonc = (
        name.startswith(("tsconfig", "jsconfig"))
        or name == "devcontainer.json"
        or ".vscode/" in path
        or ".devcontainer/" in path
        or name.endswith(".jsonc")
    )
    dups: list[str] = []

    def hook(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k, v in pairs:
            if k in out:
                dups.append(k)
            out[k] = v
        return out

    try:
        data = json.loads(_jsonc(text) if jsonc else text, object_pairs_hook=hook)
    except json.JSONDecodeError as exc:
        return DataResult(
            False,
            issues=[_err(path, lines, f"invalid JSON: {exc.msg}", exc.lineno, exc.colno)],
            parser="jsonc" if jsonc else "json",
        )
    res = DataResult(True, data=data, parser="jsonc" if jsonc else "json")
    for k in dict.fromkeys(dups):
        res.issues.append(
            _err(
                path,
                lines,
                f"duplicate key '{clean(k)[:60]}' (the later value wins)",
                _line_of(lines, f'"{k}"', 2),
                rule="DA001",
                sev="warning",
                cat="bug_risk",
                basis="static_rule",
            )
        )
    return res


class _DupLoader(yaml.SafeLoader):
    dups: list[tuple[str, int]]


def _construct_mapping(
    loader: _DupLoader, node: yaml.MappingNode, deep: bool = False
) -> dict[Any, Any]:
    seen: set[Any] = set()
    for key_node, _ in node.value:
        try:
            key = loader.construct_object(key_node, deep=True)
        except Exception:  # noqa: S112 - unhashable/complex keys: leave to the base constructor
            continue
        try:
            if key in seen:
                loader.dups.append((str(key), key_node.start_mark.line + 1))
            seen.add(key)
        except TypeError:
            continue
    return loader.construct_mapping(node, deep=deep)


_DupLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping)


def parse_yaml(path: str, text: str) -> DataResult:
    lines = text.splitlines()
    loader = _DupLoader(text)
    loader.dups = []
    try:
        docs = []
        while loader.check_data():  # type: ignore[no-untyped-call]
            docs.append(loader.get_data())
            if len(docs) > 50:
                break
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        line = mark.line + 1 if mark is not None else None
        problem = getattr(exc, "problem", None) or str(exc).splitlines()[0]
        return DataResult(
            False,
            issues=[_err(path, lines, f"invalid YAML: {problem}", line)],
            parser="pyyaml-safe",
        )
    finally:
        loader.dispose()
    res = DataResult(True, data=docs[0] if len(docs) == 1 else docs, parser="pyyaml-safe")
    for k, line in loader.dups[:10]:
        res.issues.append(
            _err(
                path,
                lines,
                f"duplicate key '{clean(k)[:60]}' (the later value wins)",
                line,
                rule="DA001",
                sev="warning",
                cat="bug_risk",
                basis="static_rule",
            )
        )
    return res


def parse_toml(path: str, text: str) -> DataResult:
    lines = text.splitlines()
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        m = _TOML_POS.search(str(exc))
        return DataResult(
            False,
            issues=[
                _err(
                    path,
                    lines,
                    f"invalid TOML: {str(exc).split(' (at')[0]}",
                    int(m.group(1)) if m else None,
                    int(m.group(2)) if m else None,
                )
            ],
            parser="tomllib",
        )
    return DataResult(True, data=data, parser="tomllib")


def parse_markdown(path: str, text: str) -> DataResult:
    lines = text.splitlines()
    headings: list[dict[str, Any]] = []
    links: list[dict[str, Any]] = []
    fence: tuple[str, int] | None = None
    issues: list[Issue] = []
    for no, line in enumerate(lines, 1):
        m = _FENCE.match(line)
        if m:
            mark = m.group(1)
            if fence is None:
                fence = (mark[0] * 3, no)
            elif line.strip().startswith(fence[0]):
                fence = None
            continue
        if fence is not None:
            continue
        h = _HEADING.match(line)
        if h and len(headings) < 200:
            headings.append({"level": len(h.group(1)), "text": clean(h.group(2))[:120], "line": no})
        for lk in _LINK.finditer(line):
            target = lk.group(2)
            if len(links) < 300:
                links.append({"target": target[:300], "line": no})
    if fence is not None:
        issues.append(
            _err(
                path,
                lines,
                "code fence opened here is never closed",
                fence[1],
                rule="MD001",
                sev="warning",
                cat="docs",
                basis="parser",
            )
        )
    return DataResult(
        True,
        issues=issues,
        meta={"headings": headings, "links": links},
        parser="vector-markdown-outline",
    )
