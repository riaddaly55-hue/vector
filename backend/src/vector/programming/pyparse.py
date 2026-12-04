"""Python: full parse with the standard ``ast`` module, symbols, imports, routes and a small
set of static rules. Rules describe what the source shows; they do not run it.

| rule | finding |
|---|---|
| PY000 | syntax error (from the parser) |
| PY100 | bare ``except:`` |
| PY101 | exception swallowed (``except Exception: pass``) |
| PY102 | mutable default argument |
| PY103 | import never used in the module |
| PY104 | ``eval`` / ``exec`` |
| PY105 | comparison to ``None`` with ``==`` / ``!=`` |
| PY106 | shell execution (``os.system``, ``shell=True``) |
| PY107 | unreachable statement after ``return`` / ``raise`` / ``break`` / ``continue`` |
| PY108 | function or class redefined in the same scope |
| PY110 | ``is`` comparison with a literal |
| PY111 | f-string without placeholders |
| PY112 | name loaded but never bound anywhere in the module (NameError if reached) |
"""

from __future__ import annotations

import ast
import builtins
from dataclasses import dataclass, field

from vector.programming.model import Import, Issue, Loc, Route, Symbol
from vector.programming.secrets import clean

ROUTE_METHODS = frozenset(
    {"get", "post", "put", "patch", "delete", "head", "options", "websocket", "api_route", "route"}
)
_BUILTINS = frozenset(dir(builtins)) | {
    "__file__",
    "__name__",
    "__doc__",
    "__package__",
    "__spec__",
    "__loader__",
    "__path__",
    "__builtins__",
    "__debug__",
    "__class__",
    "__annotations__",
    "__dict__",
    "__module__",
    "__qualname__",
    "reveal_type",
    "__all__",
}
_BRANCH_TYPES = frozenset(
    {
        ast.If,
        ast.For,
        ast.AsyncFor,
        ast.While,
        ast.ExceptHandler,
        ast.IfExp,
        ast.With,
        ast.AsyncWith,
        ast.Assert,
        ast.comprehension,
        ast.match_case,
    }
)
MAX_CALLS = 60
_JUMPS = frozenset({ast.Return, ast.Raise, ast.Continue, ast.Break})
_DEFS = frozenset({ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef})
_NAMED_MATCH = frozenset({ast.MatchAs, ast.MatchStar})
_TYPE_PARAMS = frozenset({ast.TypeVar, ast.ParamSpec, ast.TypeVarTuple})


@dataclass
class PyResult:
    ok: bool
    symbols: list[Symbol] = field(default_factory=list)
    imports: list[Import] = field(default_factory=list)
    routes: list[Route] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    entry_point: bool = False
    tests: list[str] = field(default_factory=list)
    all_names: list[str] | None = None
    tree: ast.Module | None = None


def _line(lines: list[str], n: int | None) -> str:
    if not n or n > len(lines):
        return ""
    return clean(lines[n - 1].strip())[:200]


def _name(node: ast.AST) -> str:
    try:
        return ast.unparse(node)[:120]
    except Exception:  # pragma: no cover - unparse is total for parsed trees
        return type(node).__name__


def _stats(fn: ast.AST) -> tuple[int, list[str]]:
    """Cyclomatic complexity and the names called inside ``fn`` (one walk)."""
    n = 1
    calls: list[str] = []
    seen: set[str] = set()
    for node in ast.walk(fn):
        t = type(node)
        if t in _BRANCH_TYPES:
            n += 1
        elif t is ast.BoolOp:
            n += len(node.values) - 1  # type: ignore[attr-defined]
        elif t is ast.Call and len(calls) < MAX_CALLS:
            f = node.func  # type: ignore[attr-defined]
            name = f.id if type(f) is ast.Name else f.attr if type(f) is ast.Attribute else None
            if name and name not in seen:
                seen.add(name)
                calls.append(name)
    return n, calls


def complexity(fn: ast.AST) -> int:
    return _stats(fn)[0]


def _function(node: ast.FunctionDef | ast.AsyncFunctionDef, qual: str, method: bool) -> Symbol:
    a = node.args
    positional = [*a.posonlyargs, *a.args]
    names = [x.arg for x in (*positional, *a.kwonlyargs)]
    required = len(positional) - len(a.defaults)
    params = [x for x in (*positional, *a.kwonlyargs)]
    if method and positional and positional[0].arg in ("self", "cls"):
        params = params[1:]
    annotated = all(p.annotation is not None for p in params) and node.returns is not None
    deco = [_name(d) for d in node.decorator_list]
    cx, calls = _stats(node)
    return Symbol(
        name=node.name,
        kind="method"
        if method
        else "async_function"
        if isinstance(node, ast.AsyncFunctionDef)
        else "function",
        qualname=qual,
        line=node.lineno,
        end_line=node.end_lineno or node.lineno,
        exported=not node.name.startswith("_"),
        params=names,
        required_params=required
        + sum(1 for k, d in zip(a.kwonlyargs, a.kw_defaults, strict=True) if d is None),
        accepts_varargs=a.vararg is not None or a.kwarg is not None,
        decorators=deco,
        calls=calls,
        complexity=cx,
        annotated=annotated,
    )


def resolve_relative(module: str | None, level: int, current: str, is_package: bool) -> str:
    if level == 0:
        return module or ""
    parts = current.split(".") if current else []
    base = parts if is_package else parts[:-1]
    if level > 1:
        base = base[: len(base) - (level - 1)] if level - 1 <= len(base) else []
    return ".".join([*base, *([module] if module else [])])


def _rules(path: str, lines: list[str], nodes: list[ast.AST]) -> list[Issue]:
    """All per-node rules in one pass over the already-walked tree."""
    issues: list[Issue] = []

    def add(rule: str, sev: str, cat: str, msg: str, node: ast.AST) -> None:
        line = getattr(node, "lineno", None)
        col = getattr(node, "col_offset", None)
        issues.append(
            Issue(
                rule=rule,
                severity=sev,
                category=cat,
                message=msg,
                loc=Loc(path=path, line=line, col=None if col is None else col + 1),
                snippet=_line(lines, line),
            )
        )

    def body(stmts: list[ast.stmt]) -> None:
        for i, st in enumerate(stmts[:-1]):
            if type(st) in _JUMPS:
                add(
                    "PY107",
                    "warning",
                    "bug_risk",
                    f"unreachable code after '{type(st).__name__.lower()}'",
                    stmts[i + 1],
                )
                break
        seen: dict[str, int] = {}
        for st in stmts:
            if type(st) in _DEFS:
                decos = {_name(d) for d in st.decorator_list}  # type: ignore[attr-defined]
                if any(d.endswith((".setter", ".deleter", "overload", ".register")) for d in decos):
                    continue
                name = st.name  # type: ignore[attr-defined]
                if name in seen:
                    add(
                        "PY108",
                        "warning",
                        "bug_risk",
                        f"'{name}' redefines the definition on line {seen[name]}",
                        st,
                    )
                seen[name] = st.lineno

    specs: set[int] = set()  # format specs are JoinedStr nodes too
    for node in nodes:
        t = type(node)
        if t is ast.FormattedValue and node.format_spec is not None:  # type: ignore[attr-defined]
            specs.add(id(node.format_spec))  # type: ignore[attr-defined]
        for attr in ("body", "orelse", "finalbody"):
            stmts = getattr(node, attr, None)
            if type(stmts) is list and stmts and isinstance(stmts[0], ast.stmt):
                body(stmts)
        if t is ast.ExceptHandler:
            h: ast.ExceptHandler = node  # type: ignore[assignment]
            if h.type is None:
                add(
                    "PY100",
                    "warning",
                    "bug_risk",
                    "bare 'except:' also catches KeyboardInterrupt and SystemExit",
                    h,
                )
            broad = h.type is None or (
                type(h.type) is ast.Name and h.type.id in ("Exception", "BaseException")
            )
            if broad and all(
                type(x) is ast.Pass or (type(x) is ast.Expr and type(x.value) is ast.Constant)
                for x in h.body
            ):
                add("PY101", "warning", "bug_risk", "exception silently swallowed", h)
        elif t in (ast.FunctionDef, ast.AsyncFunctionDef):
            fn: ast.FunctionDef = node  # type: ignore[assignment]
            for d in [*fn.args.defaults, *[x for x in fn.args.kw_defaults if x is not None]]:
                mutable = type(d) in (ast.List, ast.Dict, ast.Set) or (
                    type(d) is ast.Call
                    and type(d.func) is ast.Name
                    and d.func.id in ("list", "dict", "set")
                    and not d.args
                )
                if mutable:
                    add(
                        "PY102",
                        "warning",
                        "bug_risk",
                        f"mutable default argument in {fn.name}(); it is shared between calls",
                        d,
                    )
        elif t is ast.Call:
            c: ast.Call = node  # type: ignore[assignment]
            f = c.func
            if type(f) is ast.Name and f.id in ("eval", "exec"):
                add("PY104", "warning", "security", f"{f.id}() executes dynamic code", c)
            if type(f) is ast.Attribute and f.attr == "system" and _name(f.value) == "os":
                add("PY106", "warning", "security", "os.system runs a shell command", c)
            for kw in c.keywords:
                if kw.arg == "shell" and type(kw.value) is ast.Constant and kw.value.value is True:
                    add(
                        "PY106",
                        "warning",
                        "security",
                        "shell=True runs the command through a shell (injection risk)",
                        c,
                    )
        elif t is ast.Compare:
            cmp: ast.Compare = node  # type: ignore[assignment]
            for op, right in zip(cmp.ops, cmp.comparators, strict=True):
                if type(right) is not ast.Constant:
                    continue
                v = right.value
                if type(op) in (ast.Eq, ast.NotEq) and v is None:
                    add(
                        "PY105",
                        "info",
                        "style",
                        "comparison to None should use 'is' / 'is not'",
                        cmp,
                    )
                if type(op) in (ast.Is, ast.IsNot) and type(v) in (str, bytes, int, float):
                    add(
                        "PY110",
                        "warning",
                        "bug_risk",
                        "'is' compares identity, not value, with a literal",
                        cmp,
                    )
        elif (
            t is ast.JoinedStr
            and id(node) not in specs
            and not any(type(v) is ast.FormattedValue for v in node.values)  # type: ignore[attr-defined]
        ):
            add("PY111", "info", "style", "f-string without placeholders", node)
    return issues


def _bound_names(nodes: list[ast.AST]) -> set[str]:
    bound: set[str] = set()
    add = bound.add
    for node in nodes:
        t = type(node)
        if t is ast.Name:
            if type(node.ctx) is not ast.Load:  # type: ignore[attr-defined]
                add(node.id)  # type: ignore[attr-defined]
        elif t is ast.arg:
            add(node.arg)  # type: ignore[attr-defined]
        elif t in _DEFS:
            add(node.name)  # type: ignore[attr-defined]
        elif t is ast.Import or t is ast.ImportFrom:
            for a in node.names:  # type: ignore[attr-defined]
                add((a.asname or a.name).split(".")[0])
        elif t is ast.ExceptHandler or t in _NAMED_MATCH:
            if node.name:  # type: ignore[attr-defined]
                add(node.name)  # type: ignore[attr-defined]
        elif t is ast.Global or t is ast.Nonlocal:
            bound.update(node.names)  # type: ignore[attr-defined]
        elif t is ast.MatchMapping and node.rest:  # type: ignore[attr-defined]
            add(node.rest)  # type: ignore[attr-defined]
        elif t in _TYPE_PARAMS:
            add(node.name)  # type: ignore[attr-defined]
    return bound


def _strings(nodes: list[ast.AST]) -> str:
    return "\n".join(
        n.value for n in nodes if isinstance(n, ast.Constant) and isinstance(n.value, str)
    )


def parse(path: str, text: str, *, module: str, is_package: bool, test: bool) -> PyResult:
    lines = text.splitlines()
    try:
        tree = ast.parse(text, filename=path)
    except (SyntaxError, ValueError) as exc:
        line = getattr(exc, "lineno", None)
        return PyResult(
            ok=False,
            issues=[
                Issue(
                    rule="PY000",
                    severity="error",
                    category="syntax",
                    message=f"syntax error: {getattr(exc, 'msg', str(exc))}",
                    loc=Loc(path=path, line=line, col=getattr(exc, "offset", None)),
                    snippet=_line(lines, line),
                    basis="parser",
                )
            ],
        )
    res = PyResult(ok=True, tree=tree)

    def walk_defs(stmts: list[ast.stmt], prefix: str, in_class: bool) -> None:
        for s in stmts:
            if isinstance(s, ast.FunctionDef | ast.AsyncFunctionDef):
                q = f"{prefix}{s.name}"
                res.symbols.append(_function(s, q, in_class))
                if s.name.startswith("test") and (not in_class or prefix.startswith("Test")):
                    res.tests.append(q)
                for d in s.decorator_list:
                    call = d if isinstance(d, ast.Call) else None
                    f = call.func if call else None
                    if (
                        isinstance(f, ast.Attribute)
                        and f.attr in ROUTE_METHODS
                        and call
                        and call.args
                        and isinstance(call.args[0], ast.Constant)
                        and isinstance(call.args[0].value, str)
                    ):
                        res.routes.append(
                            Route(
                                method=f.attr.upper(),
                                path=call.args[0].value[:200],
                                handler=q,
                                loc=Loc(path=path, line=s.lineno),
                                framework="fastapi/flask-style decorator",
                            )
                        )
            elif isinstance(s, ast.ClassDef):
                q = f"{prefix}{s.name}"
                res.symbols.append(
                    Symbol(
                        name=s.name,
                        kind="class",
                        qualname=q,
                        line=s.lineno,
                        end_line=s.end_lineno or s.lineno,
                        exported=not s.name.startswith("_"),
                        decorators=[_name(d) for d in s.decorator_list],
                        params=[_name(b) for b in s.bases][:10],
                    )
                )
                walk_defs(s.body, f"{q}.", True)
            elif isinstance(s, ast.If | ast.Try) and not in_class:
                walk_defs(list(getattr(s, "body", [])), prefix, in_class)

    walk_defs(tree.body, "", False)
    nodes = list(ast.walk(tree))
    for node in nodes:
        if isinstance(node, ast.Import):
            for a in node.names:
                res.imports.append(
                    Import(module=a.name, names=[a.asname or a.name], line=node.lineno)
                )
        elif isinstance(node, ast.ImportFrom):
            mod = resolve_relative(node.module, node.level, module, is_package)
            if node.level and not mod:
                mod = "." * node.level + (node.module or "")
            res.imports.append(
                Import(
                    module=mod,
                    names=[a.asname or a.name for a in node.names][:40],
                    line=node.lineno,
                )
            )
    for s in tree.body:
        if (
            isinstance(s, ast.If)
            and isinstance(s.test, ast.Compare)
            and isinstance(s.test.left, ast.Name)
            and s.test.left.id == "__name__"
        ):
            res.entry_point = True
        if (
            isinstance(s, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == "__all__" for t in s.targets)
            and isinstance(s.value, ast.List | ast.Tuple)
        ):
            res.all_names = [
                e.value
                for e in s.value.elts
                if isinstance(e, ast.Constant) and isinstance(e.value, str)
            ]
    res.issues.extend(_rules(path, lines, nodes))
    res.issues.extend(_unused_imports(path, tree, nodes, lines, res.all_names))
    res.issues.extend(_undefined(path, tree, nodes, lines))
    res.issues.sort(key=lambda i: (i.loc.line or 0, i.rule))
    return res


def _unused_imports(
    path: str, tree: ast.Module, nodes: list[ast.AST], lines: list[str], all_names: list[str] | None
) -> list[Issue]:
    if path.endswith("__init__.py"):
        return []
    used = {n.id for n in nodes if isinstance(n, ast.Name)}
    strings = _strings(nodes)
    out: list[Issue] = []
    for s in tree.body:
        if not isinstance(s, ast.Import | ast.ImportFrom):
            continue
        if isinstance(s, ast.ImportFrom) and s.module == "__future__":
            continue
        for a in s.names:
            if a.name == "*":
                continue
            bound = (a.asname or a.name).split(".")[0]
            if a.asname and a.asname == a.name:  # explicit re-export idiom
                continue
            if bound in used or bound in (all_names or []) or bound in strings:
                continue
            out.append(
                Issue(
                    rule="PY103",
                    severity="info",
                    category="quality",
                    message=f"'{a.asname or a.name}' is imported but never used",
                    loc=Loc(path=path, line=s.lineno),
                    snippet=_line(lines, s.lineno),
                )
            )
    return out


def _undefined(path: str, tree: ast.Module, nodes: list[ast.AST], lines: list[str]) -> list[Issue]:
    for node in nodes:
        if isinstance(node, ast.ImportFrom) and any(a.name == "*" for a in node.names):
            return []  # star imports make the set of names unknowable statically
        if isinstance(node, ast.FunctionDef) and node.name == "__getattr__" and node in tree.body:
            return []
    bound = _bound_names(nodes) | _BUILTINS
    out: list[Issue] = []
    seen: set[str] = set()
    for node in nodes:
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id not in bound:
            if node.id in seen:
                continue
            seen.add(node.id)
            out.append(
                Issue(
                    rule="PY112",
                    severity="error",
                    category="bug_risk",
                    message=f"name '{node.id}' is used but never defined, imported or assigned in "
                    "this module (NameError when this line runs)",
                    loc=Loc(path=path, line=node.lineno, col=node.col_offset + 1),
                    snippet=_line(lines, node.lineno),
                )
            )
    return out


def defined_names(tree: ast.Module) -> set[str]:
    return _bound_names(list(ast.walk(tree)))


def returns_none_paths(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> list[int]:
    """Lines where ``fn`` explicitly returns None (``return`` / ``return None``), plus its last
    line when the body can fall off the end."""
    out = [
        n.lineno
        for n in ast.walk(fn)
        if isinstance(n, ast.Return)
        and (n.value is None or (isinstance(n.value, ast.Constant) and n.value.value is None))
    ]
    last = fn.body[-1] if fn.body else None
    falls_off = last is not None and not isinstance(last, ast.Return | ast.Raise)
    if falls_off and any(isinstance(n, ast.Return) and n.value is not None for n in ast.walk(fn)):
        out.append(fn.end_lineno or fn.lineno)
    return sorted(set(out))
