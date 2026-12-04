"""Structured debugging (``programming.diagnosis.v0``).

Given an error message, traceback, compiler/linter output or a reported defect, and the
project model, the diagnosis:

1. understands the report (error type, message, frames, tool output format);
2. locates the source files: each frame is mapped to a file of the snapshot by path suffix;
   frames that match nothing (standard library, site-packages, node_modules) are *external*
   and ambiguous matches are listed, never guessed;
3. identifies the related functions (the enclosing symbol, what it calls, its callers) and
   imports;
4. generates candidate root causes from rules per error kind;
5. inspects the supporting code (the failing line, definitions, signatures, imports, manifests);
6. ranks the explanations by evidence;
7. proposes a correction (mechanical edits only where the fix is unambiguous);
8. explains why the correction addresses the cause;
9. defines the tests that should verify it.

Statuses: ``confirmed_static`` - the current source demonstrates the defect (for example a
name that is bound nowhere in the module, or a call whose argument count contradicts the
signature); ``suspected`` - consistent with the evidence but not demonstrated;
``not_supported`` - the evidence contradicts it. Nothing is ever ``reproduced``: no code runs.
"""

from __future__ import annotations

import ast
import builtins
import difflib
import re
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

from vector.programming import NOT_REPRODUCED, pyparse
from vector.programming.analysis import tests_for
from vector.programming.model import DIAGNOSIS_SCHEMA, Loc, Snapshot
from vector.programming.project import STDLIB, ProjectModel, norm_dist, symbol_at
from vector.programming.secrets import clean

_PY_FRAME = re.compile(r'File "(?P<file>[^"]+)", line (?P<line>\d+)(?:, in (?P<func>[^\s]+))?')
_JS_FRAME = re.compile(
    r"at (?:(?P<func>[^\s(]+) "
    r")?\(?(?P<file>[^\s()]+?\.(?:[cm]?[jt]sx?)):(?P<line>\d+):(?P<col>\d+)\)?"
)
_TS_ERR = re.compile(
    r"(?P<file>[\w./@-]+\.tsx?)(?:\((?P<line>\d+),(?P<col>\d+)\)|:(?P<line2>\d+):(?P<col2>\d+))"
    r"\s*[-:]\s*error\s+(?P<code>TS\d+):\s*(?P<msg>.+)"
)
_MYPY = re.compile(
    r"(?P<file>[\w./-]+\.pyi?):(?P<line>\d+):(?:\d+:)? error: "
    r"(?P<msg>.+?)(?:\s+\[(?P<code>[\w-]+)\])?$"
)
_RUFF = re.compile(
    r"(?P<file>[\w./-]+\.pyi?):(?P<line>\d+):(?P<col>\d+): (?P<code>[A-Z]+\d+) (?P<msg>.+)"
)
_PYTEST = re.compile(r"^(?P<file>[\w./-]+\.py):(?P<line>\d+): (?P<type>\w+(?:Error|Exception)\w*)")
# pytest's short summary: the test that failed, not the line that raised
_PYTEST_SUMMARY = re.compile(
    r"^FAILED (?P<file>[\w./-]+\.py)::(?P<test>[\w.\[\]:-]+)"
    r"(?: - (?P<type>[A-Za-z_]\w*)(?::\s*(?P<msg>.*))?)?$",
    re.M,
)
_VITEST = re.compile(r"❯\s+(?P<file>[\w./@-]+\.[cm]?[jt]sx?):(?P<line>\d+):(?P<col>\d+)")
_EXC = re.compile(
    r"^(?:E\s+)?(?P<type>[A-Za-z_][\w.]*(?:Error|Exception|Exit|Interrupt|Warning|Iteration)|TypeError|ReferenceError|SyntaxError)(?::\s*(?P<msg>.*))?$"
)
_EXTERNAL = (
    "site-packages",
    "dist-packages",
    "node_modules",
    "<frozen",
    "<string>",
    "<stdin>",
    "/lib/python3",
    "internal/",
    "node:",
)
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_STATUS_ORDER = {"confirmed_static": 0, "suspected": 1, "not_supported": 2}


@dataclass
class Frame:
    raw_file: str
    line: int | None
    func: str | None = None
    col: int | None = None
    path: str | None = None  # snapshot path when mapped
    status: str = "unmapped"  # mapped | external | ambiguous | unmapped
    candidates: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "file": clean(self.raw_file)[:300],
            "line": self.line,
            "function": self.func,
            "path": self.path,
            "status": self.status,
            "candidates": self.candidates[:5],
        }


@dataclass
class Report:
    # python_traceback | javascript_stack | typescript_compiler | mypy | ruff | pytest | vitest |
    # message | description
    kind: str
    error_type: str | None
    message: str
    frames: list[Frame]
    code: str | None = None


def map_path(raw: str, paths: set[str]) -> tuple[str | None, str, list[str]]:
    raw = raw.replace("\\", "/")
    if raw.startswith("file://"):
        raw = raw[7:]
    raw = raw.split("?")[0]
    if any(x in raw for x in _EXTERNAL):
        return None, "external", []
    norm = raw.lstrip("./")
    if norm in paths:
        return norm, "mapped", []
    parts = PurePosixPath(norm).parts
    best: list[str] = []
    best_len = 0
    for p in paths:
        pp = PurePosixPath(p).parts
        if not pp or pp[-1] != parts[-1]:
            continue
        n = 0
        while n < min(len(pp), len(parts)) and pp[-1 - n] == parts[-1 - n]:
            n += 1
        if n > best_len:
            best, best_len = [p], n
        elif n == best_len:
            best.append(p)
    if len(best) == 1 and (best_len >= 2 or len(parts) == 1 or raw.startswith("/")):
        return best[0], "mapped", []
    if best:
        return None, "ambiguous", sorted(best)
    return None, "unmapped", []


def parse_report(error_text: str, description: str) -> Report:
    text = error_text.strip()
    frames: list[Frame] = []
    if not text:
        return Report("description", None, description, [])
    m = _TS_ERR.search(text)
    if m:
        line = int(m.group("line") or m.group("line2"))
        col = int(m.group("col") or m.group("col2"))
        return Report(
            "typescript_compiler",
            m.group("code"),
            m.group("msg").strip(),
            [Frame(m.group("file"), line, col=col)],
            code=m.group("code"),
        )
    if _PY_FRAME.search(text):
        lines = text.splitlines()
        for _i, ln in enumerate(lines):
            fm = _PY_FRAME.search(ln)
            if fm:
                frames.append(Frame(fm.group("file"), int(fm.group("line")), fm.group("func")))
        etype, msg = None, ""
        for ln in reversed(lines):
            em = _EXC.match(ln.strip())
            if em:
                etype, msg = em.group("type"), (em.group("msg") or "").strip()
                break
        return Report("python_traceback", etype, msg, frames)
    if _JS_FRAME.search(text):
        for fm in _JS_FRAME.finditer(text):
            frames.append(
                Frame(
                    fm.group("file"), int(fm.group("line")), fm.group("func"), int(fm.group("col"))
                )
            )
        frames.reverse()  # innermost last, like Python
        etype, msg = None, ""
        for ln in text.splitlines():
            em = _EXC.match(ln.strip())
            if em:
                etype, msg = em.group("type"), (em.group("msg") or "").strip()
                break
        return Report("javascript_stack", etype, msg, frames)
    for pat, kind in ((_MYPY, "mypy"), (_RUFF, "ruff")):
        m2 = pat.search(text)
        if m2:
            return Report(
                kind,
                m2.group("code"),
                m2.group("msg").strip(),
                [Frame(m2.group("file"), int(m2.group("line")))],
                code=m2.group("code"),
            )
    ms = _PYTEST_SUMMARY.search(text)
    if ms and not _PYTEST.search(text):
        # no frame: the test file is where the failure surfaced, not where it happened
        return Report(
            "pytest",
            ms.group("type"),
            (ms.group("msg") or "").strip()[:500],
            [],
            code=f"{ms.group('file')}::{ms.group('test')}",
        )
    m3 = _PYTEST.search(text) or _VITEST.search(text)
    etype, msg = None, ""
    for ln in text.splitlines():
        em = _EXC.match(ln.strip())
        if em:
            etype, msg = em.group("type"), (em.group("msg") or "").strip()
    if m3:
        frames.append(Frame(m3.group("file"), int(m3.group("line"))))
        etype = etype or m3.groupdict().get("type")
        return Report("pytest" if m3.re is _PYTEST else "vitest", etype, msg, frames)
    return Report("message", etype, msg or text.splitlines()[-1][:500], frames)


class _Ctx:
    def __init__(self, model: ProjectModel, snap: Snapshot, report: Report) -> None:
        self.model, self.snap, self.report = model, snap, report
        self.trees: dict[str, ast.Module | None] = {}
        self.symbols: dict[str, list[tuple[str, Any]]] = defaultdict(list)
        for f in model.files:
            for s in f.symbols:
                self.symbols[s.name].append((f.path, s))

    def tree(self, path: str) -> ast.Module | None:
        if path not in self.trees:
            try:
                self.trees[path] = ast.parse(self.snap.text(path) or "")
            except (SyntaxError, ValueError):
                self.trees[path] = None
        return self.trees[path]

    def line(self, path: str, n: int | None) -> str:
        text = self.snap.text(path) or ""
        lines = text.splitlines()
        return lines[n - 1] if n and 0 < n <= len(lines) else ""

    @property
    def frame(self) -> Frame | None:
        mapped = [f for f in self.report.frames if f.path]
        return mapped[-1] if mapped else None


def _ev(
    kind: str,
    detail: str,
    *,
    path: str | None = None,
    line: int | None = None,
    supports: bool = True,
    weight: int = 1,
    ctx: _Ctx | None = None,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "kind": kind,
        "detail": clean(detail)[:400],
        "supports": supports,
        "weight": weight,
    }
    if path:
        out["loc"] = {"path": path, "line": line}
        if ctx is not None and line:
            out["snippet"] = clean(ctx.line(path, line).strip())[:200]
    return out


def _hyp(
    statement: str,
    category: str,
    evidence: list[dict[str, Any]],
    *,
    demonstrated: bool = False,
    fix: dict[str, Any] | None = None,
    explanation: str = "",
    locations: list[Loc] | None = None,
) -> dict[str, Any]:
    score = sum(e["weight"] if e["supports"] else -2 * e["weight"] for e in evidence)
    contradicted = any(not e["supports"] and e["weight"] >= 2 for e in evidence)
    status = (
        "not_supported" if contradicted else "confirmed_static" if demonstrated else "suspected"
    )
    return {
        "statement": clean(statement)[:600],
        "category": category,
        "status": status,
        "score": score,
        "evidence": evidence[:10],
        "locations": [x.model_dump() for x in (locations or [])],
        "proposed_fix": fix,
        "explanation": clean(explanation)[:800],
        "reproduced": False,
    }


def _replace_on_line(
    ctx: _Ctx, path: str, line: int, old: str, new: str, reason: str
) -> list[dict[str, Any]] | None:
    """A mechanical edit replacing whole-word ``old`` with ``new`` on one line, anchored by the
    full original line (so the patch system can check it is still there)."""
    src = ctx.line(path, line)
    if not src or not re.search(rf"\b{re.escape(old)}\b", src):
        return None
    changed = re.sub(rf"\b{re.escape(old)}\b", new, src)
    return [
        {
            "path": path,
            "kind": "replace",
            "old_text": src,
            "new_text": changed,
            "line_hint": line,
            "reason": reason,
        }
    ]


def _enclosing_names(tree: ast.Module | None, line: int | None) -> set[str]:
    """Parameters and local names of the innermost function containing ``line``."""
    if tree is None or not line:
        return set()
    best: ast.FunctionDef | ast.AsyncFunctionDef | None = None
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
            and node.lineno <= line <= (node.end_lineno or node.lineno)
            and (best is None or node.lineno >= best.lineno)
        ):
            best = node
    return (
        pyparse.defined_names(ast.Module(body=[best], type_ignores=[])) - {best.name}
        if best
        else set()
    )


def _module_names(tree: ast.Module | None) -> set[str]:
    """Names bound at module level (definitions, assignments, imports)."""
    if tree is None:
        return set()
    out: set[str] = set()
    for st in tree.body:
        if isinstance(st, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            out.add(st.name)
        elif isinstance(st, ast.Import | ast.ImportFrom):
            out.update((a.asname or a.name).split(".")[0] for a in st.names)
        else:
            out.update(
                n.id
                for n in ast.walk(st)
                if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)
            )
    return out


def _name_error(ctx: _Ctx, name: str, frame: Frame | None) -> list[dict[str, Any]]:
    out = []
    if frame is None or frame.path is None:
        # the source can still demonstrate it: a static finding for exactly this name
        found = [
            i
            for i in ctx.model.issues
            if i.rule == "PY112" and f"name '{name}' " in i.message and not i.suppressed
        ]
        if found:
            return [
                _hyp(
                    f"'{name}' is used at {i.loc.path}:{i.loc.line} but never defined, "
                    "imported or assigned in that module",
                    "undefined_name",
                    [
                        _ev(
                            "static_rule",
                            f"PY112: {i.message}",
                            path=i.loc.path,
                            line=i.loc.line,
                            weight=3,
                            ctx=ctx,
                        ),
                        _ev("report", "the report has no frame inside the project", weight=0),
                    ],
                    demonstrated=True,
                    locations=[i.loc],
                    explanation="located from the static finding, not from a traceback",
                )
                for i in found[:3]
            ]
        defs = ctx.symbols.get(name, [])
        ev = [
            _ev("symbol_index", f"'{name}' is defined in {p}:{s.line}", path=p, line=s.line)
            for p, s in defs[:3]
        ]
        return [
            _hyp(
                f"'{name}' is used where it is not defined or imported",
                "undefined_name",
                ev
                or [
                    _ev("report", "no frame inside the project; the location is unknown", weight=0)
                ],
            )
        ]
    path, line = frame.path, frame.line
    tree = ctx.tree(path) if path.endswith(".py") else None
    bound = pyparse.defined_names(tree) if tree is not None else set()
    src = ctx.line(path, line)
    ev = [
        _ev(
            "traceback_frame", f"the error occurred at {path}:{line}", path=path, line=line, ctx=ctx
        )
    ]
    on_line = bool(re.search(rf"\b{re.escape(name)}\b", src))
    ev.append(
        _ev(
            "source_line",
            f"'{name}' {'appears' if on_line else 'does not appear'} on the failing line",
            supports=on_line,
            weight=1 if on_line else 2,
        )
    )
    demonstrated = False
    if tree is not None:
        if name in bound:
            ev.append(
                _ev(
                    "module_names",
                    f"'{name}' is bound somewhere in {path} (perhaps in another scope or "
                    "after use)",
                    path=path,
                    supports=True,
                )
            )
        else:
            ev.append(
                _ev(
                    "module_names",
                    f"'{name}' is never defined, imported or assigned in {path}",
                    path=path,
                    weight=3,
                )
            )
            demonstrated = on_line
    # nearest scope first: the enclosing function, then the module, then builtins
    close: list[str] = []
    for pool in (_enclosing_names(tree, line), _module_names(tree), set(dir(builtins))):
        close += [
            c
            for c in difflib.get_close_matches(name, sorted(pool), n=3, cutoff=0.75)
            if c not in close
        ]
    elsewhere = [(p, s) for p, s in ctx.symbols.get(name, []) if p != path][:3]
    fix = None
    if close:
        edits = (
            _replace_on_line(
                ctx,
                path,
                line,
                name,
                close[0],
                f"'{name}' is not defined; '{close[0]}' is the closest defined name",
            )
            if line
            else None
        )
        fix = {
            "description": f"replace '{name}' with '{close[0]}' on line {line}",
            "edits": edits,
            "mechanical": edits is not None,
            "alternatives": close[1:],
        }
        ev.append(_ev("similar_name", f"close defined names: {', '.join(close)}", weight=1))
    elif elsewhere:
        p, s = elsewhere[0]
        mod = ctx.model.file(p).module if ctx.model.file(p) else None  # type: ignore[union-attr]
        fix = {
            "description": f"import '{name}' from {mod or p} (defined at {p}:{s.line})",
            "edits": None,
            "mechanical": False,
        }
        ev.append(
            _ev(
                "symbol_index",
                f"'{name}' is defined in {p}:{s.line}",
                path=p,
                line=s.line,
                weight=2,
            )
        )
    out.append(
        _hyp(
            f"'{name}' is not defined in the scope of {path}:{line}",
            "undefined_name",
            ev,
            demonstrated=demonstrated,
            fix=fix,
            locations=[Loc(path=path, line=line)],
            explanation="the name is looked up at run time and nothing binds it; binding or "
            "renaming it removes the NameError",
        )
    )
    return out


def _call_arity(ctx: _Ctx, fname: str, frame: Frame | None, msg: str) -> list[dict[str, Any]]:
    defs = [
        (p, s)
        for p, s in ctx.symbols.get(fname, [])
        if s.kind in ("function", "async_function", "method")
    ]
    if not defs:
        return [
            _hyp(
                f"the call to {fname}() does not match its signature",
                "signature_mismatch",
                [
                    _ev(
                        "symbol_index",
                        f"no definition of {fname} in the project (external code?)",
                        weight=0,
                    )
                ],
            )
        ]
    out = []
    callers = [f for f in ctx.report.frames if f.path]
    call_frame = (
        callers[-2]
        if len(callers) >= 2 and callers[-1].func == fname
        else (callers[-1] if callers else None)
    )
    for p, s in defs[:3]:
        ev = [
            _ev(
                "definition",
                f"{s.qualname}{tuple(s.params)} defined at {p}:{s.line}; "
                f"{s.required_params} required argument(s)",
                path=p,
                line=s.line,
                ctx=ctx,
            )
        ]
        demonstrated = False
        fix = None
        if call_frame and call_frame.path and call_frame.path.endswith(".py"):
            tree = ctx.tree(call_frame.path)
            for node in ast.walk(tree) if tree else []:
                if isinstance(node, ast.Call) and getattr(node, "lineno", None) == call_frame.line:
                    f = node.func
                    called = (
                        f.id
                        if isinstance(f, ast.Name)
                        else f.attr
                        if isinstance(f, ast.Attribute)
                        else None
                    )
                    if called != fname:
                        continue
                    given = len(node.args) + len(node.keywords)
                    method = s.kind == "method" and isinstance(f, ast.Attribute)
                    required = (s.required_params or 0) - (
                        1 if method and s.params[:1] in (["self"], ["cls"]) else 0
                    )
                    has_star = any(isinstance(a, ast.Starred) for a in node.args) or any(
                        k.arg is None for k in node.keywords
                    )
                    if not has_star and given < required and not s.accepts_varargs:
                        demonstrated = True
                        names = [x for x in s.params if x not in ("self", "cls")]
                        missing = [n for n in names[given:required]]
                        ev.append(
                            _ev(
                                "call_site",
                                f"the call passes {given} argument(s); the definition "
                                f"requires {required}",
                                path=call_frame.path,
                                line=call_frame.line,
                                weight=3,
                                ctx=ctx,
                            )
                        )
                        fix = {
                            "description": "pass "
                            + (", ".join(missing) or "the missing argument(s)")
                            + " at "
                            f"{call_frame.path}:{call_frame.line}, or give the parameter a "
                            f"default in {p}:{s.line}",
                            "edits": None,
                            "mechanical": False,
                        }
                    elif (
                        not has_star
                        and given > len(s.params) - (1 if method else 0)
                        and not s.accepts_varargs
                    ):
                        demonstrated = True
                        ev.append(
                            _ev(
                                "call_site",
                                f"the call passes {given} argument(s); the definition "
                                f"accepts {len(s.params) - (1 if method else 0)}",
                                path=call_frame.path,
                                line=call_frame.line,
                                weight=3,
                                ctx=ctx,
                            )
                        )
                    else:
                        ev.append(
                            _ev(
                                "call_site",
                                f"the call passes {given} argument(s), consistent with this "
                                "definition",
                                path=call_frame.path,
                                line=call_frame.line,
                                supports=False,
                                weight=1,
                            )
                        )
        out.append(
            _hyp(
                f"the call to {fname}() does not match the signature at {p}:{s.line}",
                "signature_mismatch",
                ev,
                demonstrated=demonstrated,
                fix=fix,
                locations=[Loc(path=p, line=s.line)],
                explanation=f"Python checks the argument count at the call; {msg[:200]}",
            )
        )
    return out


def _none_attribute(ctx: _Ctx, attr: str, frame: Frame | None, js: bool) -> list[dict[str, Any]]:
    if frame is None or frame.path is None:
        return [
            _hyp(
                f"a value is {'undefined/null' if js else 'None'} where '.{attr}' is read",
                "null_value",
                [_ev("report", "no frame inside the project", weight=0)],
            )
        ]
    path, line = frame.path, frame.line
    src = ctx.line(path, line)
    ev = [
        _ev(
            "traceback_frame", f"the error occurred at {path}:{line}", path=path, line=line, ctx=ctx
        )
    ]
    recv_m = re.search(rf"([A-Za-z_][\w.]*(?:\([^()]*\))?)\s*(?:\?)?\.{re.escape(attr)}\b", src)
    if recv_m:
        ev.append(
            _ev(
                "source_line",
                f"'.{attr}' is read from '{recv_m.group(1)}' on the failing line",
                weight=1,
            )
        )
    out = []
    receiver = recv_m.group(1) if recv_m else ""
    callee = re.match(r"(?:[\w.]*\.)?(\w+)\(", receiver)
    var = receiver if re.fullmatch(r"\w+", receiver or "") else None
    if var and not js:
        # find `var = f(...)` earlier in the enclosing function
        info = ctx.model.file(path)
        sym = symbol_at(info, line or 0) if info and line else None
        start = sym.line if sym else 1
        for n in range((line or 1) - 1, start - 1, -1):
            am = re.match(
                rf"\s*{re.escape(var)}\s*=\s*(?:await\s+)?(?:[\w.]*\.)?(\w+)\(", ctx.line(path, n)
            )
            if am:
                callee = am
                ev.append(
                    _ev(
                        "assignment",
                        f"'{var}' is assigned from {am.group(1)}() at line {n}",
                        path=path,
                        line=n,
                        ctx=ctx,
                    )
                )
                break
    fix = {
        "description": f"handle the {'undefined/null' if js else 'None'} case before reading "
        f"'.{attr}' "
        f"(guard, default value, or make the producer never return {'it' if js else 'None'})",
        "edits": None,
        "mechanical": False,
    }
    if callee and not js:
        fname = callee.group(1)
        for p, s in ctx.symbols.get(fname, [])[:2]:
            tree = ctx.tree(p)
            node = (
                next(
                    (
                        n
                        for n in ast.walk(tree)
                        if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)
                        and n.name == fname
                        and n.lineno == s.line
                    ),
                    None,
                )
                if tree
                else None
            )
            if node is None:
                continue
            lines = pyparse.returns_none_paths(node)
            if lines:
                ev2 = [
                    *ev,
                    _ev(
                        "definition",
                        f"{s.qualname} can return None (lines {', '.join(map(str, lines[:5]))})",
                        path=p,
                        line=lines[0],
                        weight=2,
                        ctx=ctx,
                    ),
                ]
                out.append(
                    _hyp(
                        f"{s.qualname}() returned None and the caller reads '.{attr}' without a "
                        "check",
                        "null_value",
                        ev2,
                        fix=fix,
                        locations=[Loc(path=path, line=line), Loc(path=p, line=s.line)],
                        explanation=f"{s.qualname} has a path that returns None; the caller "
                        "assumes a value",
                    )
                )
            else:
                ev2 = [
                    *ev,
                    _ev(
                        "definition",
                        f"{s.qualname} has no path that returns None",
                        path=p,
                        line=s.line,
                        supports=False,
                        weight=1,
                    ),
                ]
                out.append(
                    _hyp(
                        f"{s.qualname}() returned None",
                        "null_value",
                        ev2,
                        fix=fix,
                        locations=[Loc(path=p, line=s.line)],
                    )
                )
    out.append(
        _hyp(
            f"the value read at {path}:{line} is {'undefined/null' if js else 'None'} (unset, "
            "missing key, failed lookup or uninitialised state)",
            "null_value",
            ev,
            fix=fix,
            locations=[Loc(path=path, line=line)],
            explanation="reading an attribute of None/undefined fails; the producer of the "
            "value or a "
            "missing check is the cause",
        )
    )
    return out


def _missing_attribute(ctx: _Ctx, cls: str, attr: str, frame: Frame | None) -> list[dict[str, Any]]:
    defs = [(p, s) for p, s in ctx.symbols.get(cls, []) if s.kind == "class"]
    out = []
    for p, s in defs[:2]:
        body = "\n".join(ctx.line(p, n) for n in range(s.line, s.end_line + 1))
        info = ctx.model.file(p)
        members = {
            x.name
            for x in (info.symbols if info else [])
            if x.qualname.startswith(s.qualname + ".")
        }
        members |= set(re.findall(r"self\.(\w+)\s*(?::[^=]+)?=", body)) | set(
            re.findall(r"^\s+(\w+)\s*[:=]", body, re.M)
        )
        bases = [b for b in s.params if b not in ("object",)]
        has = attr in members
        ev = [
            _ev(
                "definition",
                f"class {cls} at {p}:{s.line} defines {len(members)} member(s)"
                + (f" and inherits from {', '.join(bases)}" if bases else ""),
                path=p,
                line=s.line,
                ctx=ctx,
            )
        ]
        ev.append(
            _ev(
                "members",
                f"'{attr}' is {'defined' if has else 'not defined'} in {cls}'s own body",
                supports=not has,
                weight=3 if not has and not bases else 1,
            )
        )
        close = difflib.get_close_matches(attr, sorted(members), n=2, cutoff=0.75)
        fix = None
        if close and frame and frame.path and frame.line:
            edits = _replace_on_line(
                ctx,
                frame.path,
                frame.line,
                attr,
                close[0],
                f"{cls} has no '{attr}'; '{close[0]}' is the closest member",
            )
            fix = {
                "description": f"use '{close[0]}' instead of '{attr}'",
                "edits": edits,
                "mechanical": edits is not None,
            }
        out.append(
            _hyp(
                f"{cls} has no attribute '{attr}'",
                "missing_attribute",
                ev,
                demonstrated=not has and not bases,
                fix=fix,
                locations=[Loc(path=p, line=s.line)],
                explanation=f"the attribute is read on a {cls} instance but the class does not "
                "define it",
            )
        )
    if not out:
        out.append(
            _hyp(
                f"{cls} has no attribute '{attr}'",
                "missing_attribute",
                [
                    _ev(
                        "symbol_index",
                        f"class {cls} is not defined in the project (external type)",
                        weight=0,
                    )
                ],
            )
        )
    return out


def _import_error(ctx: _Ctx, module: str, name: str | None, ecosystem: str) -> list[dict[str, Any]]:
    model = ctx.model
    mods = {f.module: f.path for f in model.files if f.module}
    top = module.split(".")[0] if ecosystem == "python" else module
    internal_tops = {m.split(".")[0] for m in mods}
    out = []
    if ecosystem == "python" and (module in mods or top in internal_tops):
        if module in mods and name:
            tree = ctx.tree(mods[module])
            names = pyparse.defined_names(tree) if tree else set()
            has = name in names
            close = difflib.get_close_matches(name, sorted(names), n=2, cutoff=0.75)
            ev = [
                _ev("module", f"{module} is {mods[module]}", path=mods[module]),
                _ev(
                    "module_names",
                    f"'{name}' is {'defined' if has else 'not defined'} in {module}",
                    supports=not has,
                    weight=3,
                ),
            ]
            out.append(
                _hyp(
                    f"'{name}' is not defined in {module}",
                    "import_error",
                    ev,
                    demonstrated=not has,
                    fix={
                        "description": f"import '{close[0]}' instead, or define '{name}' in "
                        f"{module}"
                        if close
                        else f"define '{name}' in {module} or import it from where it is defined",
                        "edits": None,
                        "mechanical": False,
                    },
                    locations=[Loc(path=mods[module])],
                )
            )
        elif module not in mods:
            close = difflib.get_close_matches(module, sorted(mods), n=2, cutoff=0.8)
            ev = [
                _ev(
                    "module_index",
                    f"'{top}' is a project package but '{module}' is not a module in it",
                    weight=3,
                )
            ]
            out.append(
                _hyp(
                    f"the module '{module}' does not exist in the project",
                    "import_error",
                    ev,
                    demonstrated=True,
                    fix={
                        "description": f"import '{close[0]}'"
                        if close
                        else f"create {module} or correct the import",
                        "edits": None,
                        "mechanical": False,
                    },
                )
            )
        return out
    if ecosystem == "python" and top in STDLIB:
        return [
            _hyp(
                f"'{module}' is a standard-library module; the failure is in the interpreter or "
                "its "
                "version",
                "environment",
                [_ev("stdlib", f"{top} is in the standard library", weight=1)],
            )
        ]
    dist = norm_dist(top)
    declared = [
        d
        for d in model.dependencies
        if (norm_dist(d.name) == dist if ecosystem == "python" else d.name == top) and d.declared_in
    ]
    if declared:
        ev = [
            _ev(
                "manifest",
                f"'{top}' is declared in {', '.join(declared[0].declared_in)}",
                path=declared[0].declared_in[0],
                weight=2,
            ),
            _ev(
                "environment",
                "the installed environment cannot be inspected without execution",
                weight=0,
            ),
        ]
        out.append(
            _hyp(
                f"'{top}' is declared but not installed in the environment that ran the code "
                "(or an optional extra was not installed)",
                "environment",
                ev,
                fix={
                    "description": "install the project's dependencies (including the extra that "
                    f"provides '{top}') in that environment",
                    "edits": None,
                    "mechanical": False,
                },
            )
        )
    else:
        manifests = sorted({p for d in model.dependencies for p in d.declared_in})
        ev = [
            _ev(
                "manifest",
                f"'{top}' is not declared in any manifest "
                f"({', '.join(manifests[:3]) or 'none found'})",
                weight=3,
            )
        ]
        out.append(
            _hyp(
                f"'{top}' is imported but not declared as a dependency",
                "undeclared_dependency",
                ev,
                demonstrated=bool(manifests),
                fix={
                    "description": f"declare '{top}' in "
                    f"{manifests[0] if manifests else 'a manifest'} "
                    "(or remove the import)",
                    "edits": None,
                    "mechanical": False,
                },
            )
        )
    return out


def _static_in_frame(ctx: _Ctx, frame: Frame | None) -> list[dict[str, Any]]:
    if frame is None or frame.path is None or frame.line is None:
        return []
    info = ctx.model.file(frame.path)
    if info is None:
        return []
    sym = symbol_at(info, frame.line)
    lo, hi = (sym.line, sym.end_line) if sym else (frame.line, frame.line)
    out = []
    for i in info.issues:
        if (
            i.loc.line
            and lo <= i.loc.line <= hi
            and i.category in ("bug_risk", "syntax")
            and not i.suppressed
        ):
            out.append(
                _hyp(
                    f"static finding {i.rule} in the failing "
                    f"{'function ' + sym.qualname if sym else 'line'}: "
                    f"{i.message}",
                    "static_finding",
                    [
                        _ev(
                            "static_rule",
                            f"{i.rule}: {i.message}",
                            path=i.loc.path,
                            line=i.loc.line,
                            ctx=ctx,
                        ),
                        _ev("proximity", "inside the function that raised", weight=1),
                    ],
                    demonstrated=i.rule in ("PY112", "PY000", "SC001", "SC002", "IMP001")
                    and i.loc.line == frame.line,
                    locations=[i.loc],
                )
            )
    return out


def _module_attribute(
    ctx: _Ctx, module: str, attr: str, frame: Frame | None
) -> list[dict[str, Any]]:
    """``module 'x' has no attribute 'y'`` for a module of this project."""
    info = next((f for f in ctx.model.files if f.module == module), None)
    if info is None:
        return []
    tree = ctx.tree(info.path)
    if tree is None:
        return []
    names = _module_names(tree)
    if attr in names or "__getattr__" in names:
        return []  # defined (or dynamic): the source does not demonstrate it
    close = difflib.get_close_matches(attr, sorted(names), n=2, cutoff=0.75)
    ev = [
        _ev(
            "module_names",
            f"{info.path} binds {len(names)} module-level name(s); '{attr}' is not one of them",
            path=info.path,
            weight=3,
        )
    ]
    fix = None
    if close:
        ev.append(_ev("similar_name", f"close names in {module}: {', '.join(close)}", weight=1))
        if frame and frame.path and frame.line:
            edits = _replace_on_line(
                ctx,
                frame.path,
                frame.line,
                attr,
                close[0],
                f"{module} has no '{attr}'; '{close[0]}' is the closest name it defines",
            )
            fix = {
                "description": f"use '{close[0]}' instead of '{attr}'",
                "edits": edits,
                "mechanical": edits is not None,
            }
    return [
        _hyp(
            f"module {module} ({info.path}) does not define '{attr}'",
            "missing_attribute",
            ev,
            demonstrated=True,
            fix=fix,
            locations=[Loc(path=info.path)],
            explanation="the attribute is read on the module, which never binds that name",
        )
    ]


def _generic(ctx: _Ctx, frame: Frame | None, etype: str, msg: str) -> list[dict[str, Any]]:
    out = []
    if frame and frame.path:
        src = ctx.line(frame.path, frame.line)
        ev = [
            _ev(
                "traceback_frame",
                f"innermost project frame {frame.path}:{frame.line}",
                path=frame.path,
                line=frame.line,
                ctx=ctx,
            )
        ]
        stmt, cat = (
            f"{etype} raised in {frame.func or 'the code'} at {frame.path}:{frame.line}",
            "runtime_error",
        )
        hint = ""
        if etype == "ZeroDivisionError" and re.search(r"[/%]", src):
            stmt, cat, hint = (
                f"a divisor on {frame.path}:{frame.line} can be zero",
                "zero_division",
                "guard the divisor or validate the input",
            )
            ev.append(_ev("source_line", "the line divides", weight=1))
        elif etype == "KeyError":
            key = msg.strip("'\"")
            if key and re.search(rf"\[\s*['\"]{re.escape(key)}['\"]\s*\]", src):
                ev.append(_ev("source_line", f"the line indexes ['{key}']", weight=2))
            stmt, cat, hint = (
                f"the mapping read at {frame.path}:{frame.line} has no key {msg}",
                "missing_key",
                "check the producer of the mapping; use .get() with a default only if a missing "
                "key is valid",
            )
        elif etype == "IndexError" and "[" in src:
            stmt, cat, hint = (
                f"a sequence indexed at {frame.path}:{frame.line} is shorter than assumed",
                "index_range",
                "check the length or handle the empty case",
            )
            ev.append(_ev("source_line", "the line indexes a sequence", weight=1))
        elif etype in ("RecursionError",):
            funcs = [f.func for f in ctx.report.frames if f.func]
            rep = max(set(funcs), key=funcs.count) if funcs else None
            stmt, cat, hint = (
                f"{rep or 'a function'} recurses without reaching a base case",
                "recursion",
                "add or fix the base case",
            )
            ev.append(
                _ev(
                    "traceback",
                    f"{rep} appears {funcs.count(rep) if rep else 0} times in the trace",
                    weight=2,
                )
            )
        elif etype == "FileNotFoundError":
            stmt, cat, hint = (
                f"a path opened at {frame.path}:{frame.line} does not exist where the code ran",
                "missing_file",
                "resolve paths relative to a known base, not the working directory",
            )
        elif (
            etype == "AssertionError" and getattr(ctx.model.file(frame.path), "role", "") == "test"
        ):
            stmt, cat, hint = (
                f"the expectation in {frame.path}:{frame.line} does not hold: either the code "
                "under test or the test is wrong",
                "test_failure",
                "compare the asserted value with the specification before changing either",
            )
        elif etype and "TypeError" in etype:
            stmt, cat, hint = (
                f"a value of an unexpected type reaches {frame.path}:{frame.line}",
                "type_error",
                "convert or validate the value where it is produced",
            )
        out.append(
            _hyp(
                stmt,
                cat,
                ev,
                fix={"description": hint, "edits": None, "mechanical": False} if hint else None,
                locations=[Loc(path=frame.path, line=frame.line)],
            )
        )
    return out


def _from_description(
    ctx: _Ctx, description: str
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """No trace: rank files and symbols by the identifiers and paths named in the description."""
    words = {w for w in _IDENT.findall(description) if len(w) > 2}
    words_low = {w.lower() for w in words}
    scored: list[tuple[int, str, str | None, int | None]] = []
    for f in ctx.model.files:
        stem = PurePosixPath(f.path).stem.lower()
        base = 3 if f.path in description else 2 if stem in words_low else 0
        for s in f.symbols:
            if s.name in words:
                scored.append((base + 3, f.path, s.qualname, s.line))
        if base:
            scored.append((base, f.path, None, None))
    scored.sort(key=lambda x: (-x[0], x[1]))
    located = [
        {"path": p, "symbol": q, "line": ln, "score": sc, "basis": "named in the description"}
        for sc, p, q, ln in scored[:10]
    ]
    hyps = []
    for loc in located[:3]:
        info = ctx.model.file(str(loc["path"]))
        if info is None:
            continue
        for i in info.issues:
            if i.category not in ("bug_risk", "syntax") or i.suppressed:
                continue
            if loc["symbol"]:
                sym = symbol_at(info, i.loc.line or 0)
                if sym is None or sym.qualname != loc["symbol"]:
                    continue
            hyps.append(
                _hyp(
                    f"{i.rule} in {loc['symbol'] or loc['path']}: {i.message}",
                    "static_finding",
                    [
                        _ev("static_rule", i.message, path=i.loc.path, line=i.loc.line, ctx=ctx),
                        _ev("description", "the location is named in the report", weight=1),
                    ],
                    locations=[i.loc],
                )
            )
    return located, hyps


def diagnose(
    model: ProjectModel,
    snap: Snapshot,
    *,
    error_text: str = "",
    description: str = "",
    diagnosis_id: str | None = None,
) -> dict[str, Any]:
    report = parse_report(error_text, description)
    paths = set(snap.files)
    for f in report.frames:
        f.path, f.status, f.candidates = map_path(f.raw_file, paths)
    ctx = _Ctx(model, snap, report)
    frame = ctx.frame
    etype, msg = report.error_type or "", report.message
    hyps: list[dict[str, Any]] = []
    located: list[dict[str, Any]] = []
    if report.kind == "description":
        located, hyps = _from_description(ctx, description)
    else:
        m = None
        if (
            etype.endswith("NameError")
            or etype == "ReferenceError"
            or report.code in ("TS2304", "F821")
        ):
            m = re.search(
                r"name '([^']+)' is not defined|^(\w+) is not defined|Cannot find name '([^']+)'|"
                r"Undefined name `([^`]+)`",
                msg,
            )
            if m:
                hyps += _name_error(ctx, next(g for g in m.groups() if g), frame)
        elif etype.endswith("AttributeError") and "'NoneType'" in msg:
            m = re.search(r"has no attribute '([^']+)'", msg)
            hyps += _none_attribute(ctx, m.group(1) if m else "?", frame, js=False)
        elif etype.endswith("AttributeError") and msg.startswith("module '"):
            m = re.search(r"module '([^']+)' has no attribute '([^']+)'", msg)
            if m:
                hyps += _module_attribute(ctx, m.group(1), m.group(2), frame)
        elif etype.endswith("AttributeError"):
            m = re.search(r"'([^']+)' object has no attribute '([^']+)'", msg)
            if m:
                hyps += _missing_attribute(ctx, m.group(1), m.group(2), frame)
        elif etype == "TypeError" and re.search(
            r"Cannot read propert(?:y|ies) of (?:undefined|null)", msg
        ):
            m = re.search(r"reading '([^']+)'", msg)
            hyps += _none_attribute(ctx, m.group(1) if m else "?", frame, js=True)
        elif etype.endswith("TypeError") and re.search(
            r"(\w+)\(\) (?:missing \d+ required|takes \d+|got an unexpected)", msg
        ):
            m = re.search(r"(\w+)\(\)", msg)
            hyps += _call_arity(ctx, m.group(1), frame, msg) if m else []
        elif (
            etype.endswith(("ModuleNotFoundError", "ImportError"))
            or report.code == "TS2307"
            or "Cannot find module" in msg
        ):
            mm = re.search(r"No module named '([^']+)'", msg)
            cm = re.search(r"cannot import name '([^']+)' from '([^']+)'", msg)
            jm = re.search(r"Cannot find module '([^']+)'", msg)
            if cm:
                hyps += _import_error(ctx, cm.group(2), cm.group(1), "python")
            elif mm:
                hyps += _import_error(ctx, mm.group(1), None, "python")
            elif jm and not jm.group(1).startswith("."):
                hyps += _import_error(ctx, jm.group(1).split("/")[0], None, "npm")
        elif (etype == "SyntaxError" or report.code in ("E999",)) and frame and frame.path:
            info = model.file(frame.path)
            parser_issue = [i for i in (info.issues if info else []) if i.category == "syntax"]
            if parser_issue:
                i = parser_issue[0]
                hyps.append(
                    _hyp(
                        f"syntax error at {i.loc.path}:{i.loc.line}: {i.message}",
                        "syntax",
                        [
                            _ev(
                                "parser",
                                i.message,
                                path=i.loc.path,
                                line=i.loc.line,
                                weight=3,
                                ctx=ctx,
                            )
                        ],
                        demonstrated=True,
                        locations=[i.loc],
                    )
                )
        if (
            report.kind in ("typescript_compiler", "mypy", "ruff")
            and not hyps
            and frame
            and frame.path
        ):
            hyps.append(
                _hyp(
                    f"{report.kind} reports {report.code or 'an error'} at "
                    f"{frame.path}:{frame.line}: {msg}",
                    "tool_reported",
                    [
                        _ev(
                            "tool_output",
                            f"{report.kind}: {msg}",
                            path=frame.path,
                            line=frame.line,
                            weight=2,
                            ctx=ctx,
                        )
                    ],
                    locations=[Loc(path=frame.path, line=frame.line)],
                    explanation="reported by the project's own tool; V0 did not run it and "
                    "cannot re-check it",
                )
            )
        hyps += _static_in_frame(ctx, frame)
        # a linter or compiler report is not a runtime error: no "raised in" hypothesis
        if report.kind not in ("typescript_compiler", "mypy", "ruff") and not any(
            h["status"] == "confirmed_static" for h in hyps
        ):
            hyps += _generic(ctx, frame, etype or "error", msg)
    hyps.sort(key=lambda h: (_STATUS_ORDER[h["status"]], -h["score"]))
    for n, h in enumerate(hyps, 1):
        h["id"] = f"H{n}"
    # related code
    related: dict[str, Any] = {}
    if frame and frame.path:
        info = model.file(frame.path)
        sym = symbol_at(info, frame.line or 0) if info else None
        callers = sorted(
            {
                f"{p}:{s.qualname}"
                for p, s in ((p, s) for name, lst in ctx.symbols.items() for p, s in lst)
                if sym and sym.name in s.calls
            }
        )[:10]
        callees = []
        for c in (sym.calls if sym else [])[:20]:
            for p, s in ctx.symbols.get(c, [])[:1]:
                callees.append(f"{p}:{s.qualname}")
        related = {
            "file": frame.path,
            "function": sym.qualname if sym else None,
            "function_range": [sym.line, sym.end_line] if sym else None,
            "calls": callees[:10],
            "callers": callers,
            "imports": [
                i.resolved or i.external or i.module for i in (info.imports if info else [])
            ][:20],
        }
    target_paths = {loc["path"] for h in hyps[:3] for loc in h["locations"]} | (
        {frame.path} if frame and frame.path else set()
    )
    tests = tests_for(model, target_paths)
    fn = related.get("function")
    named_tests = sorted(
        {t for t, names in model.tests.items() for n in names if fn and fn.split(".")[-1] in n}
    )[:10]
    top = hyps[0] if hyps else None
    verification_tests = []
    if top:
        verification_tests.append(
            "a regression test that exercises "
            f"{fn or (frame.path if frame and frame.path else 'the failing code')} "
            f"with the inputs that produced '{clean(etype or 'the failure')}: "
            f"{clean(msg)[:120]}' and asserts the "
            "expected behaviour; it must fail before the correction and pass after it"
        )
    verification_tests += [
        f"run the existing tests that import the affected code: {t}" for t in tests[:8]
    ]
    verification_tests += (
        [f"run tests whose names mention {fn.split('.')[-1]}: {t}" for t in named_tests[:4]]
        if fn
        else []
    )
    confirmed = [h["id"] for h in hyps if h["status"] == "confirmed_static"]
    return {
        "schema_version": DIAGNOSIS_SCHEMA,
        "diagnosis_id": diagnosis_id or str(uuid.uuid4()),
        "root": model.root,
        "snapshot_digest": model.snapshot_digest,
        "report": {
            "kind": report.kind,
            "error_type": etype or None,
            "message": clean(msg)[:1000],
            "code": report.code,
            "description": clean(description)[:2000],
            "frames": [f.as_dict() for f in report.frames[:40]],
        },
        "stages": [
            {
                "stage": 1,
                "name": "understand",
                "result": f"{report.kind}: {etype or 'no error type'}",
            },
            {
                "stage": 2,
                "name": "locate",
                "result": f"{sum(1 for f in report.frames if f.path)} of "
                f"{len(report.frames)} frame(s) mapped to project files"
                if report.frames
                else f"{len(located)} location(s) ranked from the description",
            },
            {
                "stage": 3,
                "name": "related_code",
                "result": related.get("function") or "no enclosing function",
            },
            {"stage": 4, "name": "root_causes", "result": f"{len(hyps)} hypothesis(es)"},
            {
                "stage": 5,
                "name": "inspect",
                "result": "failing lines, definitions, signatures, imports and manifests read",
            },
            {
                "stage": 6,
                "name": "rank",
                "result": f"confirmed_static: {len(confirmed)}; ranked by status then evidence "
                "score",
            },
            {
                "stage": 7,
                "name": "correction",
                "result": (
                    (top or {}).get("proposed_fix", {})
                    and (top or {})["proposed_fix"].get("description")
                )
                or "no correction proposed",
            },
            {"stage": 8, "name": "explanation", "result": (top or {}).get("explanation") or ""},
            {
                "stage": 9,
                "name": "verification_tests",
                "result": f"{len(verification_tests)} test(s) defined",
            },
        ],
        "locations": located,
        "related": related,
        "hypotheses": hyps[:12],
        "confirmed": confirmed,
        "verification_tests": verification_tests,
        "tests": tests,
        "reproduced": False,
        "statement": NOT_REPRODUCED,
        "limitations": [
            "no code was executed; runtime values in the trace were not observed",
            "frames are mapped by path suffix; external frames are not inspected",
            *model.limitations[1:2],
        ],
    }
