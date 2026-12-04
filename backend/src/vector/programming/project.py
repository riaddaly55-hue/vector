"""Build the structured representation of a project (``programming.project.v0``) from a
snapshot: files with their language, parse level and role; Python modules and packages;
internal dependency edges between files; external packages; architecture components (one per
directory) with the edges between them; import cycles; declared versus imported
dependencies; entry points; API routes; tests; documentation; and execution flows followed
statically from the entry points and routes. Every element keeps its source path and line.
"""

from __future__ import annotations

import posixpath
import re
import sys
from collections import Counter, defaultdict
from pathlib import PurePosixPath
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from vector.programming import dataparse, languages, pyparse, scriptparse
from vector.programming.model import (
    PROJECT_SCHEMA,
    FileInfo,
    Import,
    Issue,
    Loc,
    Route,
    Snapshot,
    Symbol,
)
from vector.programming.secrets import clean, scan

STDLIB = frozenset(sys.stdlib_module_names) | {"__future__"}
NODE_BUILTINS = frozenset(
    [
        "assert",
        "async_hooks",
        "buffer",
        "child_process",
        "cluster",
        "console",
        "constants",
        "crypto",
        "dgram",
        "dns",
        "domain",
        "events",
        "fs",
        "http",
        "http2",
        "https",
        "inspector",
        "module",
        "net",
        "os",
        "path",
        "perf_hooks",
        "process",
        "punycode",
        "querystring",
        "readline",
        "repl",
        "stream",
        "string_decoder",
        "timers",
        "tls",
        "trace_events",
        "tty",
        "url",
        "util",
        "v8",
        "vm",
        "wasi",
        "worker_threads",
        "zlib",
        "test",
    ]
)
_SUPPRESS = re.compile(
    r"#\s*noqa\b|#\s*type:\s*ignore|eslint-disable|@ts-expect-error|//\s*prettier-ignore"
)
# import name -> distribution name, where they differ (small, well-known set)
DIST_NAMES = {
    "yaml": "pyyaml",
    "PIL": "pillow",
    "sklearn": "scikit-learn",
    "bs4": "beautifulsoup4",
    "dateutil": "python-dateutil",
    "dotenv": "python-dotenv",
    "jwt": "pyjwt",
    "pydantic_settings": "pydantic-settings",
    "importlinter": "import-linter",
    "magic": "python-magic",
    "cv2": "opencv-python",
    "OpenSSL": "pyopenssl",
}
_REQ_NAME = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")
_JS_EXT = (
    "",
    ".ts",
    ".tsx",
    ".js",
    ".jsx",
    ".mjs",
    ".cjs",
    ".json",
    ".d.ts",
    "/index.ts",
    "/index.tsx",
    "/index.js",
    "/index.jsx",
)
MAX_FLOWS = 12
MAX_FLOW_STEPS = 25


def norm_dist(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


class Edge(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str
    target: str
    line: int
    kind: str = "import"


class Component(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str  # directory path
    files: int
    languages: dict[str, int]
    roles: dict[str, int]
    depends_on: dict[str, int] = Field(default_factory=dict)  # component -> import count
    used_by: dict[str, int] = Field(default_factory=dict)


class EntryPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    # declared_script | main_module | main_guard | package_main | package_script | conventional
    kind: str
    loc: Loc | None = None
    target: str = ""


class Flow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start: str
    kind: str  # entry_point | route
    steps: list[dict[str, Any]]
    basis: str = "static import/call graph; not executed"


class Dependency(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    ecosystem: str  # python | npm
    declared_in: list[str] = Field(default_factory=list)
    imported_by: list[str] = Field(default_factory=list)
    status: str  # declared_and_imported | imported_not_declared | declared_not_imported
    locked: bool | None = None


class ProjectModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = PROJECT_SCHEMA
    root: str
    snapshot_digest: str
    files: list[FileInfo]
    skipped: list[dict[str, str]] = Field(default_factory=list)
    truncated: bool = False
    parse_levels: dict[str, int]
    languages: dict[str, dict[str, int]]
    packages: list[str]
    edges: list[Edge]
    components: list[Component]
    cycles: list[list[str]]
    dependencies: list[Dependency]
    entry_points: list[EntryPoint]
    routes: list[Route]
    tests: dict[str, list[str]]
    test_targets: dict[str, list[str]]  # test file -> internal files it imports
    docs: list[dict[str, Any]]
    config_files: list[dict[str, Any]]
    flows: list[Flow]
    important_modules: list[dict[str, Any]]
    issues: list[Issue]
    limitations: list[str]

    def file(self, path: str) -> FileInfo | None:
        for f in self.files:
            if f.path == path:
                return f
        return None


def python_module(path: str, paths: set[str]) -> tuple[str, bool]:
    """Dotted module name for a .py path: package directories are those with __init__.py."""
    p = PurePosixPath(path)
    parts = list(p.parts[:-1])
    stem = p.stem
    is_pkg = stem == "__init__"
    names = [] if is_pkg else [stem]
    while parts and "/".join([*parts, "__init__.py"]) in paths:
        names.insert(0, parts.pop())
    if not names:  # an __init__.py whose directory is not itself in a package
        names = [p.parts[-2]] if len(p.parts) > 1 else [stem]
    return ".".join(names), is_pkg


def parse_file(
    path: str, text: str | None, size: int, sha: str, paths: set[str]
) -> tuple[FileInfo, Any]:
    lang = languages.language(path)
    role = languages.role(path, lang)
    if text is None or lang is None:
        return FileInfo(
            path=path,
            language=lang or "unknown",
            parse_level="unsupported",
            parser="none",
            role=role,
            sha256=sha,
            size=size,
            lines=0,
        ), None
    level = languages.level(lang)
    info = FileInfo(
        path=path,
        language=lang,
        parse_level=level,
        parser=languages.PARSER.get(lang, "lines"),
        role=role,
        sha256=sha,
        size=size,
        lines=text.count("\n") + (0 if text.endswith("\n") or not text else 1),
    )
    data: Any = None
    test = role == "test"
    if lang == "python":
        mod, is_pkg = python_module(path, paths)
        info.module = mod
        r = pyparse.parse(path, text, module=mod, is_package=is_pkg, test=test)
        info.symbols, info.imports, info.routes, info.issues = (
            r.symbols,
            r.imports,
            r.routes,
            r.issues,
        )
        info.entry_point = r.entry_point or PurePosixPath(path).name == "__main__.py"
        info.tests = r.tests if test else []
        if not r.ok:
            info.parse_level = "textually_inspected"
            info.meta["parse_ok"] = False
    elif lang in ("typescript", "javascript"):
        r2 = scriptparse.parse(path, text, typescript=lang == "typescript", test=test)
        info.symbols, info.imports, info.routes, info.issues = (
            r2.symbols,
            r2.imports,
            r2.routes,
            r2.issues,
        )
        info.tests = r2.tests if test else []
        if not r2.ok:
            info.meta["parse_ok"] = False
    elif lang in ("json", "yaml", "toml"):
        fn = {
            "json": dataparse.parse_json,
            "yaml": dataparse.parse_yaml,
            "toml": dataparse.parse_toml,
        }[lang]
        r3 = fn(path, text)
        info.issues, info.parser, data = r3.issues, r3.parser, r3.data
        if not r3.ok:
            info.parse_level = "textually_inspected"
            info.meta["parse_ok"] = False
    elif lang == "markdown":
        r4 = dataparse.parse_markdown(path, text)
        info.issues = r4.issues
        info.meta["headings"] = r4.meta["headings"][:40]
        info.meta["links"] = r4.meta["links"]
    if role in ("config", "source", "test", "data", "build", "other") or lang == "text":
        info.issues.extend(scan(path, text, test=test))
    lines = text.splitlines()
    for i in info.issues:
        ln = i.loc.line
        if (
            ln
            and 0 < ln <= len(lines)
            and (
                _SUPPRESS.search(lines[ln - 1])
                or (ln > 1 and "eslint-disable-next-line" in lines[ln - 2])
            )
        ):
            i.suppressed = True
    return info, data


def _resolve_js(src: str, spec: str, paths: set[str], aliases: list[tuple[str, str]]) -> str | None:
    base: str | None = None
    if spec.startswith("."):
        base = posixpath.normpath(posixpath.join(posixpath.dirname(src), spec))
    else:
        for prefix, target in aliases:
            if spec == prefix or spec.startswith(prefix + "/"):
                base = posixpath.normpath(target + spec[len(prefix) :])
                break
    if base is None:
        return None
    cands = [base + e for e in _JS_EXT]
    if base.endswith(".js"):
        cands += [base[:-3] + ".ts", base[:-3] + ".tsx"]
    for c in cands:
        if c in paths:
            return c
    if base + "/package.json" in paths:  # a directory that is a package
        return base + "/package.json"
    return ""  # internal-looking but missing


def _external_js(spec: str) -> str | None:
    if spec.startswith((".", "/")) or spec.startswith("node:"):
        return None
    parts = spec.split("/")
    name = "/".join(parts[:2]) if spec.startswith("@") and len(parts) > 1 else parts[0]
    return None if name in NODE_BUILTINS else name


def _sccs(nodes: list[str], adj: dict[str, set[str]]) -> list[list[str]]:
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    stack: list[str] = []
    on: set[str] = set()
    out: list[list[str]] = []
    counter = [0]
    for start in nodes:
        if start in index:
            continue
        work: list[tuple[str, list[str]]] = [(start, sorted(adj.get(start, ())))]
        index[start] = low[start] = counter[0]
        counter[0] += 1
        stack.append(start)
        on.add(start)
        while work:
            v, rest = work[-1]
            if rest:
                w = rest.pop(0)
                if w not in index:
                    index[w] = low[w] = counter[0]
                    counter[0] += 1
                    stack.append(w)
                    on.add(w)
                    work.append((w, sorted(adj.get(w, ()))))
                elif w in on:
                    low[v] = min(low[v], index[w])
            else:
                work.pop()
                if work:
                    low[work[-1][0]] = min(low[work[-1][0]], low[v])
                if low[v] == index[v]:
                    comp = []
                    while True:
                        w = stack.pop()
                        on.discard(w)
                        comp.append(w)
                        if w == v:
                            break
                    if len(comp) > 1:
                        out.append(sorted(comp))
    return out


def _declared(path: str, data: Any) -> tuple[str, list[str]] | None:
    name = PurePosixPath(path).name
    if not isinstance(data, dict) and name != "requirements.txt":
        return None
    names: list[str] = []
    if name == "pyproject.toml":
        proj = data.get("project", {}) if isinstance(data.get("project"), dict) else {}
        reqs = list(proj.get("dependencies", []))
        for group in (proj.get("optional-dependencies") or {}).values():
            reqs += list(group)
        for group in (data.get("dependency-groups") or {}).values():
            reqs += [g for g in group if isinstance(g, str)]
        poetry = ((data.get("tool") or {}).get("poetry") or {}).get("dependencies") or {}
        names += [k for k in poetry if k.lower() != "python"]
        for r in reqs:
            m = _REQ_NAME.match(str(r))
            if m and m.group(1) != PurePosixPath(path).parent.name:
                names.append(m.group(1))
        own = proj.get("name")
        names = [n for n in names if norm_dist(n) != norm_dist(str(own or ""))]
        return "python", names
    if name == "package.json":
        for key in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
            names += list((data.get(key) or {}).keys())
        return "npm", names
    return None


def _skipped_module(imp: Import, modules: dict[str, str], skipped: set[str]) -> str | None:
    """The path of a project module that exists but was skipped (never read), if any."""
    for cand in [*(f"{imp.module}.{n}" for n in imp.names), imp.module]:
        parent, _, leaf = cand.rpartition(".")
        pkg = modules.get(parent)
        if not pkg or not leaf:
            continue
        base = posixpath.dirname(pkg)
        for path in (f"{base}/{leaf}.py", f"{base}/{leaf}/__init__.py"):
            path = path.lstrip("/")
            if path in skipped:
                return path
    return None


def build(snap: Snapshot) -> ProjectModel:
    paths = set(snap.files)
    known = paths | {str(x.get("path")) for x in snap.skipped if x.get("path")}
    files: list[FileInfo] = []
    parsed: dict[str, Any] = {}
    for path in sorted(snap.files):
        sf = snap.files[path]
        info, data = parse_file(path, sf.text, sf.size, sf.sha256, paths)
        files.append(info)
        if data is not None:
            parsed[path] = data
    by_path = {f.path: f for f in files}
    modules = {f.module: f.path for f in files if f.module}
    issues: list[Issue] = []

    # tsconfig path aliases ("@/*": ["src/*"]) per tsconfig directory
    aliases: list[tuple[str, str]] = []
    for path, data in parsed.items():
        if PurePosixPath(path).name.startswith("tsconfig") and isinstance(data, dict):
            opts = data.get("compilerOptions") or {}
            base = posixpath.normpath(
                posixpath.join(posixpath.dirname(path), opts.get("baseUrl", "."))
            )
            for k, v in (opts.get("paths") or {}).items():
                if k.endswith("/*") and v and str(v[0]).endswith("/*"):
                    aliases.append(
                        (k[:-2], posixpath.normpath(posixpath.join(base, str(v[0])[:-2])))
                    )

    # resolve imports
    edges: list[Edge] = []
    imported_ext: dict[tuple[str, str], set[str]] = defaultdict(set)  # (eco, name) -> files
    internal_tops = {m.split(".")[0] for m in modules}
    for f in files:
        for imp in f.imports:
            if f.language == "python":
                target = None
                for cand in [*(f"{imp.module}.{n}" for n in imp.names), imp.module]:
                    if cand in modules:
                        target = modules[cand]
                        break
                top = imp.module.split(".")[0]
                unread = None if target else _skipped_module(imp, modules, known - paths)
                if target:
                    imp.resolved = target
                    edges.append(Edge(source=f.path, target=target, line=imp.line))
                elif unread:
                    # the module exists but was not read (e.g. sensitive name): not an error
                    imp.resolved = unread
                elif imp.module.startswith(".") or top in internal_tops:
                    issues.append(
                        Issue(
                            rule="IMP001",
                            severity="error",
                            category="bug_risk",
                            message=f"import '{imp.module}' does not resolve to a module in the "
                            "project",
                            loc=Loc(path=f.path, line=imp.line),
                            basis="cross_file",
                        )
                    )
                elif top and top not in STDLIB:
                    imp.external = top
                    imported_ext[("python", top)].add(f.path)
            elif f.language in ("typescript", "javascript"):
                target_js = _resolve_js(f.path, imp.module, known, aliases)
                if target_js and target_js not in paths:  # exists but was not read (large, binary)
                    imp.resolved = target_js
                    continue
                if target_js:
                    imp.resolved = target_js
                    edges.append(Edge(source=f.path, target=target_js, line=imp.line))
                elif target_js == "":
                    if not imp.module.endswith(
                        (".css", ".svg", ".png", ".scss", ".jpg", ".webp", ".woff2")
                    ):
                        issues.append(
                            Issue(
                                rule="IMP001",
                                severity="error",
                                category="bug_risk",
                                message=f"import '{clean(imp.module)}' does not resolve to a "
                                "file in the project",
                                loc=Loc(path=f.path, line=imp.line),
                                basis="cross_file",
                            )
                        )
                else:
                    ext = _external_js(imp.module)
                    if ext:
                        imp.external = ext
                        imported_ext[("npm", ext)].add(f.path)

    # architecture components
    comp_files: dict[str, list[FileInfo]] = defaultdict(list)
    for f in files:
        comp_files[posixpath.dirname(f.path) or "."].append(f)
    deps: dict[str, Counter[str]] = defaultdict(Counter)
    for e in edges:
        a, b = posixpath.dirname(e.source) or ".", posixpath.dirname(e.target) or "."
        if a != b:
            deps[a][b] += 1
    used: dict[str, Counter[str]] = defaultdict(Counter)
    for a, cnt in deps.items():
        for b, n in cnt.items():
            used[b][a] += n
    components = [
        Component(
            id=c,
            files=len(fs),
            languages=dict(Counter(f.language for f in fs)),
            roles=dict(Counter(f.role for f in fs)),
            depends_on=dict(deps.get(c, {})),
            used_by=dict(used.get(c, {})),
        )
        for c, fs in sorted(comp_files.items())
    ]

    # cycles
    adj: dict[str, set[str]] = defaultdict(set)
    for e in edges:
        if e.source != e.target:
            adj[e.source].add(e.target)
    cycles = _sccs(sorted(adj), adj)[:20]
    for cyc in cycles:
        issues.append(
            Issue(
                rule="IMP002",
                severity="info",
                category="quality",
                message=f"import cycle between {len(cyc)} files: {', '.join(cyc[:6])}",
                loc=Loc(path=cyc[0]),
                basis="cross_file",
            )
        )

    # declared vs imported dependencies (a manifest covers files below its directory)
    manifests: list[tuple[str, str, str, list[str]]] = []
    for path, data in parsed.items():
        decl = _declared(path, data)
        if decl:
            manifests.append((posixpath.dirname(path), path, decl[0], decl[1]))
    for path in paths:
        if PurePosixPath(path).name == "requirements.txt" and snap.text(path):
            names = [
                m.group(1)
                for line in (snap.text(path) or "").splitlines()
                if not line.strip().startswith(("#", "-")) and (m := _REQ_NAME.match(line))
            ]
            manifests.append((posixpath.dirname(path), path, "python", names))
    locks = {
        posixpath.dirname(p): (snap.text(p) or "")
        for p in paths
        if PurePosixPath(p).name
        in ("uv.lock", "poetry.lock", "pnpm-lock.yaml", "package-lock.json", "yarn.lock")
    }
    deps_out: dict[tuple[str, str], Dependency] = {}
    for d_dir, mpath, eco, names in manifests:
        lock = locks.get(d_dir)
        for dname in names:
            key = (eco, norm_dist(dname) if eco == "python" else dname)
            dep = deps_out.setdefault(
                key, Dependency(name=dname, ecosystem=eco, status="declared_not_imported")
            )
            dep.declared_in.append(mpath)
            if lock is not None:
                dep.locked = (
                    f'"{dname}"' in lock
                    or f"'{dname}'" in lock
                    or f"/{dname}@" in lock
                    or f"{dname}:" in lock
                    or f'name = "{norm_dist(dname)}"' in lock
                    or f"\n  {dname}@" in lock
                    or f"'{dname}@" in lock
                )
    for (eco, name), users in imported_ext.items():
        dist = norm_dist(DIST_NAMES.get(name, name)) if eco == "python" else name
        cover = [
            m
            for m in manifests
            if m[2] == eco and any(u.startswith(m[0] + "/") or m[0] == "" for u in users)
        ]
        key = (eco, dist)
        if key in deps_out:
            deps_out[key].imported_by = sorted(users)[:20]
            deps_out[key].status = "declared_and_imported"
        else:
            deps_out[key] = Dependency(
                name=name,
                ecosystem=eco,
                imported_by=sorted(users)[:20],
                status="imported_not_declared" if cover else "imported_no_manifest",
            )
    dependencies = sorted(deps_out.values(), key=lambda d: (d.ecosystem, d.name.lower()))
    for d in dependencies:
        if d.status == "imported_not_declared":
            issues.append(
                Issue(
                    rule="DEP001",
                    severity="warning",
                    category="dependency",
                    message=f"{d.ecosystem} package '{d.name}' is imported but not declared in "
                    "a manifest",
                    loc=Loc(path=d.imported_by[0]),
                    basis="cross_file",
                )
            )
        if d.locked is False:
            issues.append(
                Issue(
                    rule="DEP003",
                    severity="warning",
                    category="dependency",
                    message=f"'{d.name}' is declared but not found in the lock file",
                    loc=Loc(path=d.declared_in[0]),
                    basis="cross_file",
                )
            )

    # entry points
    entries: list[EntryPoint] = []
    for path, data in parsed.items():
        name = PurePosixPath(path).name
        if name == "pyproject.toml" and isinstance(data, dict):
            for script, target in ((data.get("project") or {}).get("scripts") or {}).items():
                mod = str(target).split(":")[0]
                entries.append(
                    EntryPoint(
                        name=script,
                        kind="declared_script",
                        target=str(target)[:200],
                        loc=Loc(path=modules[mod]) if mod in modules else Loc(path=path),
                    )
                )
        if name == "package.json" and isinstance(data, dict):
            for field_ in ("main", "module"):
                if isinstance(data.get(field_), str):
                    entries.append(
                        EntryPoint(
                            name=field_,
                            kind="package_main",
                            target=data[field_][:200],
                            loc=Loc(path=path),
                        )
                    )
            for script, cmd in (data.get("scripts") or {}).items():
                entries.append(
                    EntryPoint(
                        name=f"npm run {script}",
                        kind="package_script",
                        target=clean(str(cmd))[:200],
                        loc=Loc(path=path),
                    )
                )
    for f in files:
        if f.entry_point:
            entries.append(
                EntryPoint(
                    name=f.module or f.path,
                    kind="main_module" if f.path.endswith("__main__.py") else "main_guard",
                    loc=Loc(path=f.path),
                )
            )
        elif (
            f.role == "source"
            and PurePosixPath(f.path).stem in ("main", "index", "app", "server", "cli")
            and f.language in ("typescript", "javascript", "python")
        ):
            entries.append(EntryPoint(name=f.path, kind="conventional", loc=Loc(path=f.path)))

    routes = [r for f in files for r in f.routes]
    tests = {f.path: f.tests for f in files if f.role == "test"}
    out_edges: dict[str, list[Edge]] = defaultdict(list)
    for e in edges:
        out_edges[e.source].append(e)
    test_targets = {t: sorted({e.target for e in out_edges.get(t, [])})[:50] for t in tests}

    # docs and broken relative links
    docs = []
    for f in files:
        if f.language != "markdown":
            continue
        broken = 0
        for lk in f.meta.get("links", []):
            target = str(lk["target"]).split("#")[0]
            if not target or re.match(r"^[a-z][a-z0-9+.-]*:", target):
                continue
            resolved = posixpath.normpath(posixpath.join(posixpath.dirname(f.path), target))
            if resolved not in known and not any(
                p.startswith(resolved.rstrip("/") + "/") for p in known
            ):
                if snap.truncated or resolved.startswith(".."):
                    continue
                broken += 1
                f.issues.append(
                    Issue(
                        rule="MD002",
                        severity="warning",
                        category="docs",
                        message=f"relative link to '{clean(target)[:120]}' does not match a "
                        "file in the project",
                        loc=Loc(path=f.path, line=lk["line"]),
                        basis="cross_file",
                    )
                )
        f.meta["links"] = len(f.meta.get("links", []))
        docs.append(
            {
                "path": f.path,
                "headings": len(f.meta.get("headings", [])),
                "title": (f.meta.get("headings") or [{"text": ""}])[0]["text"],
                "broken_links": broken,
            }
        )

    config_files = [
        {
            "path": f.path,
            "language": f.language,
            "parse_level": f.parse_level,
            "ok": f.meta.get("parse_ok", True)
            and not any(i.category == "syntax" for i in f.issues),
        }
        for f in files
        if f.role in ("config", "build")
    ]

    # execution flows (static)
    symbols_by_file = {f.path: {s.name: s for s in f.symbols} for f in files}
    flows: list[Flow] = []

    def import_flow(start: str) -> list[dict[str, Any]]:
        seen, order, frontier = {start}, [start], [start]
        for _ in range(4):
            nxt = []
            for p in frontier:
                for e in sorted(out_edges.get(p, []), key=lambda e: e.target):
                    if e.target not in seen and len(order) < MAX_FLOW_STEPS:
                        seen.add(e.target)
                        order.append(e.target)
                        nxt.append(e.target)
            frontier = nxt
        return [{"path": p, "via": "import"} for p in order]

    for ep in entries:
        if (
            ep.loc
            and ep.loc.path in by_path
            and by_path[ep.loc.path].language in ("python", "typescript", "javascript")
        ):
            flows.append(Flow(start=ep.name, kind="entry_point", steps=import_flow(ep.loc.path)))
        if len(flows) >= MAX_FLOWS // 2:
            break
    for r in routes[: MAX_FLOWS - len(flows)]:
        f = by_path[r.loc.path]
        handler = symbols_by_file[f.path].get(r.handler.split(".")[-1])
        steps: list[dict[str, Any]] = [
            {"path": f.path, "symbol": r.handler, "line": r.loc.line, "via": "route"}
        ]
        if handler:
            imported = {e.target for e in out_edges.get(f.path, [])}
            for call in handler.calls[:15]:
                for p in [f.path, *sorted(imported)]:
                    s = symbols_by_file.get(p, {}).get(call)
                    if s and s.kind in ("function", "async_function", "class"):
                        steps.append(
                            {"path": p, "symbol": s.qualname, "line": s.line, "via": "call"}
                        )
                        break
        flows.append(Flow(start=f"{r.method} {r.path}", kind="route", steps=steps))

    fan_in = Counter(e.target for e in edges)
    important = [
        {
            "path": p,
            "imported_by": n,
            "module": by_path[p].module,
            "symbols": len(by_path[p].symbols),
        }
        for p, n in fan_in.most_common(10)
    ]
    for f in files:
        issues.extend(f.issues)
    levels = Counter(f.parse_level for f in files)
    langs: dict[str, dict[str, int]] = defaultdict(dict)
    for f in files:
        langs[f.language][f.parse_level] = langs[f.language].get(f.parse_level, 0) + 1
    packages = sorted(
        {
            f.module.rsplit(".", 1)[0] if not f.path.endswith("__init__.py") else f.module
            for f in files
            if f.module and "." in (f.module or "")
        }
        | {f.module for f in files if f.path.endswith("__init__.py") and f.module}
    )
    limitations = [
        "static analysis only: no code was executed, imported or type-checked",
        "TypeScript/JavaScript are partially parsed (lexer + declarations), not type-checked",
        "dynamic imports, plugins, reflection and runtime configuration are not followed",
    ]
    if snap.truncated:
        limitations.append(
            f"the snapshot was truncated at {len(snap.files)} files; results are partial"
        )
    return ProjectModel(
        root=snap.root,
        snapshot_digest=snap.digest(),
        files=files,
        skipped=snap.skipped[:200],
        truncated=snap.truncated,
        parse_levels={
            k: levels.get(k, 0)
            for k in ("fully_parsed", "partially_parsed", "textually_inspected", "unsupported")
        },
        languages=dict(langs),
        packages=packages[:300],
        edges=edges,
        components=components,
        cycles=cycles,
        dependencies=dependencies,
        entry_points=entries[:50],
        routes=routes[:300],
        tests=tests,
        test_targets=test_targets,
        docs=docs[:300],
        config_files=config_files[:200],
        flows=flows,
        important_modules=important,
        issues=issues,
        limitations=limitations,
    )


def symbol_at(info: FileInfo, line: int) -> Symbol | None:
    """Innermost symbol whose range contains ``line``."""
    best: Symbol | None = None
    for s in info.symbols:
        if s.line <= line <= s.end_line and (best is None or s.line >= best.line):
            best = s
    return best


def dependents(model: ProjectModel, paths: set[str], depth: int = 2) -> set[str]:
    """Files that import any of ``paths`` (transitively, up to ``depth``)."""
    rev: dict[str, set[str]] = defaultdict(set)
    for e in model.edges:
        rev[e.target].add(e.source)
    out, frontier = set(), set(paths)
    for _ in range(depth):
        nxt = set()
        for p in frontier:
            for q in rev.get(p, ()):
                if q not in out and q not in paths:
                    out.add(q)
                    nxt.add(q)
        frontier = nxt
    return out


def summary(model: ProjectModel) -> dict[str, Any]:
    sev = Counter(i.severity for i in model.issues if not i.suppressed)
    return {
        "root": model.root,
        "files": len(model.files),
        "parse_levels": model.parse_levels,
        "languages": {k: sum(v.values()) for k, v in model.languages.items()},
        "components": len(model.components),
        "internal_edges": len(model.edges),
        "external_dependencies": sum(
            1 for d in model.dependencies if d.status != "declared_not_imported"
        ),
        "cycles": len(model.cycles),
        "entry_points": len(model.entry_points),
        "routes": len(model.routes),
        "test_files": len(model.tests),
        "tests": sum(len(v) for v in model.tests.values()),
        "docs": len(model.docs),
        "issues": dict(sev),
        "suppressed_issues": sum(1 for i in model.issues if i.suppressed),
        "truncated": model.truncated,
        "snapshot_digest": model.snapshot_digest,
    }


__all__ = ["Import", "ProjectModel", "Symbol", "build", "dependents", "summary", "symbol_at"]
