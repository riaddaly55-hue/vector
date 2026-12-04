"""Code analysis (``programming.analysis.v0``): metrics, static findings and refactoring
recommendations for a scope (files or directories) of a project model, plus change planning.

Refactoring rules (recommendations only, never applied):

| rule | when |
|---|---|
| RF001 | function longer than 80 lines |
| RF002 | cyclomatic complexity above 15 |
| RF003 | more than 7 parameters |
| RF004 | file longer than 1000 lines |
| RF005 | the same 8-line block appears in two places |
| RF006 | the file is part of an import cycle |
"""

from __future__ import annotations

import hashlib
import posixpath
import re
from collections import Counter, defaultdict
from typing import Any

from vector.programming import NOT_EXECUTED
from vector.programming.model import ANALYSIS_SCHEMA, FileInfo, Snapshot
from vector.programming.project import ProjectModel, dependents
from vector.programming.secrets import clean

LONG_FUNCTION = 80
HIGH_COMPLEXITY = 15
MANY_PARAMS = 7
LARGE_FILE = 1000
WINDOW = 8
_TRIVIAL = re.compile(r"^[\s{}()\[\];,]*$|^\s*(?:import|from|#|//|\*|/\*|\"\"\"|''')")


def in_scope(path: str, scope: list[str]) -> bool:
    if not scope or "." in scope:
        return True
    return any(path == s or path.startswith(s.rstrip("/") + "/") for s in scope)


def tests_for(model: ProjectModel, paths: set[str]) -> list[str]:
    """Test files that import any of ``paths`` directly or through one intermediate file."""
    near = paths | dependents(model, paths, depth=1)
    return sorted(
        t for t, targets in model.test_targets.items() if near & set(targets) or t in paths
    )


def _duplicates(snap: Snapshot, files: list[FileInfo]) -> list[dict[str, Any]]:
    seen: dict[str, tuple[str, int]] = {}
    out: list[dict[str, Any]] = []
    reported: set[tuple[str, str]] = set()
    for f in files:
        if f.role not in ("source", "test") or f.parse_level == "unsupported":
            continue
        text = snap.text(f.path) or ""
        lines = [(i + 1, ln.strip()) for i, ln in enumerate(text.splitlines())]
        sig = [(n, ln) for n, ln in lines if ln and not _TRIVIAL.match(ln)]
        for k in range(0, max(0, len(sig) - WINDOW + 1)):
            block = "\n".join(ln for _, ln in sig[k : k + WINDOW])
            if len(block) < 240:
                continue
            h = hashlib.sha1(block.encode(), usedforsecurity=False).hexdigest()
            where = (f.path, sig[k][0])
            first = seen.get(h)
            if first is None:
                seen[h] = where
                continue
            if first[0] == f.path and abs(first[1] - where[1]) <= WINDOW:
                continue  # overlapping windows of the same block
            key = (first[0], f.path)
            if key in reported:
                continue
            reported.add(key)
            out.append(
                {
                    "first": {"path": first[0], "line": first[1]},
                    "second": {"path": f.path, "line": where[1]},
                    "lines": WINDOW,
                }
            )
            if len(out) >= 20:
                return out
    return out


def analyze(model: ProjectModel, snap: Snapshot, scope: list[str] | None = None) -> dict[str, Any]:
    scope = [s.strip("/") or "." for s in (scope or ["."])]
    files = [f for f in model.files if in_scope(f.path, scope)]
    paths = {f.path for f in files}
    issues = [i for i in model.issues if in_scope(i.loc.path, scope)]
    active = [i for i in issues if not i.suppressed]
    metrics: list[dict[str, Any]] = []
    recs: list[dict[str, Any]] = []
    total_lines = 0
    for f in files:
        total_lines += f.lines
        fns = [s for s in f.symbols if s.kind in ("function", "async_function", "method")]
        cx = [s.complexity for s in fns if s.complexity is not None]
        ann = [s.annotated for s in fns if s.annotated is not None]
        metrics.append(
            {
                "path": f.path,
                "language": f.language,
                "parse_level": f.parse_level,
                "role": f.role,
                "lines": f.lines,
                "functions": len(fns),
                "classes": sum(1 for s in f.symbols if s.kind == "class"),
                "max_complexity": max(cx, default=None),
                "mean_complexity": round(sum(cx) / len(cx), 2) if cx else None,
                "annotated_functions": (round(sum(ann) / len(ann), 3) if ann else None),
                "issues": dict(Counter(i.severity for i in f.issues if not i.suppressed)),
            }
        )
        if f.role not in ("source", "test"):
            continue
        tests = tests_for(model, {f.path})
        cover = (
            f"tests that import it: {', '.join(tests[:4])}"
            if tests
            else "no test imports this file: add tests before refactoring"
        )
        if f.lines > LARGE_FILE:
            recs.append(
                {
                    "rule": "RF004",
                    "loc": {"path": f.path},
                    "symbol": None,
                    "finding": f"{f.lines} lines in one file",
                    "suggestion": "split by responsibility into smaller modules",
                    "risk": "imports of moved names must be updated; " + cover,
                }
            )
        for s in fns:
            length = s.end_line - s.line + 1
            where = {"path": f.path, "line": s.line, "end_line": s.end_line}
            if length > LONG_FUNCTION:
                recs.append(
                    {
                        "rule": "RF001",
                        "loc": where,
                        "symbol": s.qualname,
                        "finding": f"{length} lines",
                        "suggestion": "extract cohesive steps into named helper functions",
                        "risk": "behaviour-preserving only if covered; " + cover,
                    }
                )
            if s.complexity is not None and s.complexity > HIGH_COMPLEXITY:
                recs.append(
                    {
                        "rule": "RF002",
                        "loc": where,
                        "symbol": s.qualname,
                        "finding": f"cyclomatic complexity {s.complexity}",
                        "suggestion": "reduce branching: early returns, lookup tables, smaller "
                        "functions",
                        "risk": "each branch needs a test; " + cover,
                    }
                )
            if len(s.params) > MANY_PARAMS:
                recs.append(
                    {
                        "rule": "RF003",
                        "loc": where,
                        "symbol": s.qualname,
                        "finding": f"{len(s.params)} parameters",
                        "suggestion": "group related parameters into a small data object",
                        "risk": "every caller changes; " + cover,
                    }
                )
    for cyc in model.cycles:
        if paths & set(cyc):
            recs.append(
                {
                    "rule": "RF006",
                    "loc": {"path": sorted(paths & set(cyc))[0]},
                    "symbol": None,
                    "finding": f"import cycle: {', '.join(cyc[:6])}",
                    "suggestion": "move the shared definitions to a lower module or import lazily",
                    "risk": "import order and initialisation may change",
                }
            )
    for d in _duplicates(snap, files):
        recs.append(
            {
                "rule": "RF005",
                "loc": d["first"],
                "symbol": None,
                "finding": f"{d['lines']} identical lines also at "
                f"{d['second']['path']}:{d['second']['line']}",
                "suggestion": "extract the shared block into one function",
                "risk": "the copies may have diverged intentionally; compare before merging",
            }
        )
    sev = Counter(i.severity for i in active)
    cat = Counter(i.category for i in active)
    return {
        "schema_version": ANALYSIS_SCHEMA,
        "root": model.root,
        "scope": scope,
        "snapshot_digest": model.snapshot_digest,
        "files": len(files),
        "lines": total_lines,
        "parse_levels": dict(Counter(f.parse_level for f in files)),
        "issues": [i.model_dump() for i in issues[:500]],
        "issue_counts": {
            "severity": dict(sev),
            "category": dict(cat),
            "suppressed": len(issues) - len(active),
            "per_kloc": round(len(active) * 1000 / total_lines, 2) if total_lines else None,
        },
        "metrics": metrics[:1000],
        "refactoring": recs[:200],
        "quality": {
            "functions": sum(m["functions"] for m in metrics),
            "high_complexity": sum(1 for r in recs if r["rule"] == "RF002"),
            "long_functions": sum(1 for r in recs if r["rule"] == "RF001"),
            "duplicates": sum(1 for r in recs if r["rule"] == "RF005"),
        },
        "statement": NOT_EXECUTED,
        "limitations": model.limitations,
    }


def plan_change(
    model: ProjectModel, snap: Snapshot, objective: str, targets: list[str]
) -> dict[str, Any]:
    """An ordered, unexecuted plan for a change touching ``targets`` (paths or symbol names)."""
    by_name: dict[str, list[tuple[str, int, str]]] = defaultdict(list)
    for f in model.files:
        for s in f.symbols:
            by_name[s.name].append((f.path, s.line, s.qualname))
    files: set[str] = set()
    located: list[dict[str, Any]] = []
    unresolved: list[str] = []
    for t in targets:
        t = t.strip().strip("/")
        if model.file(t):
            files.add(t)
            located.append({"target": t, "path": t})
        elif any(f.path.startswith(t + "/") for f in model.files):
            sub = [f.path for f in model.files if f.path.startswith(t + "/") and f.role == "source"]
            files.update(sub[:50])
            located.append({"target": t, "path": t, "files": len(sub)})
        elif by_name.get(t.split(".")[-1]):
            for p, line, q in by_name[t.split(".")[-1]][:5]:
                files.add(p)
                located.append({"target": t, "path": p, "line": line, "symbol": q})
        else:
            unresolved.append(t)
    deps = dependents(model, files, depth=2)
    tests = tests_for(model, files)
    edges = {(e.source, e.target) for e in model.edges}
    order = sorted(
        files, key=lambda p: sum(1 for q in files if (p, q) in edges)
    )  # dependencies first
    fan_in = Counter(e.target for e in model.edges)
    names = {x["symbol"].split(".")[-1] for x in located if x.get("symbol")}
    docs = sorted(
        f.path
        for f in model.files
        if f.language == "markdown" and names and any(n in (snap.text(f.path) or "") for n in names)
    )[:10]
    risks = []
    for p in sorted(files):
        if fan_in.get(p, 0) >= 10:
            risks.append(f"{p} is imported by {fan_in[p]} files: interface changes ripple widely")
        if not tests_for(model, {p}):
            risks.append(f"no test imports {p}: add one before changing it")
    for cyc in model.cycles:
        if files & set(cyc):
            risks.append(f"{', '.join(sorted(files & set(cyc)))} is in an import cycle")
    steps = [
        {"step": 1, "action": "read and confirm the target code", "locations": located[:20]},
        {
            "step": 2,
            "action": "write or extend tests that express the expected behaviour first",
            "tests": tests[:20] or ["no existing test imports the targets: create one"],
        },
        {
            "step": 3,
            "action": "change the targets, dependencies before dependents",
            "files": order[:30],
        },
        {
            "step": 4,
            "action": "check and update dependents if a public interface changes",
            "files": sorted(deps)[:30],
        },
        {
            "step": 5,
            "action": "update documentation that mentions the changed names",
            "files": docs,
        },
        {
            "step": 6,
            "action": "propose the change with programming.propose_patch (a proposal; "
            "nothing is written without the user's explicit authorization)",
        },
        {
            "step": 7,
            "action": "validate with programming.validate_patch and programming.verify, "
            "then run the selected tests in the project's own environment",
        },
    ]
    return {
        "objective": clean(objective)[:1000],
        "targets": located,
        "unresolved_targets": unresolved,
        "affected_files": sorted(files),
        "dependents": sorted(deps)[:100],
        "tests": tests,
        "steps": steps,
        "risks": risks[:30],
        "executed": False,
        "statement": "A plan only: no file was changed and nothing was run.",
    }


def component_of(path: str) -> str:
    return posixpath.dirname(path) or "."
