"""Code verification (``programming.verification.v0``).

| check | V0 behaviour |
|---|---|
| syntax | every fully or partially parsed file in scope parsed without a syntax error |
| static_analysis | the rule findings in scope (error-severity findings fail the check) |
| type_check | Python annotation coverage measured; the project's type checker is **not run** |
| lint | the project's linter is **not run**; its configuration is detected and the command listed |
| test_discovery | test files and test names found by parsing |
| test_planning | tests selected for the changed files (or all), with the commands to run them |
| dependency_consistency | imports against manifests and lock files |
| patch_consistency | when a patch is given: its validation against the current files |

Checks that would need the project's tools to run are ``not_run``: V0 has no isolated,
authorized worker for project tooling, so the overall status is never better than
``incomplete`` unless every check could be completed. A passing check never proves that the
program is correct.
"""

from __future__ import annotations

import json
import tomllib
from pathlib import PurePosixPath
from typing import Any

from vector.programming import NOT_EXECUTED
from vector.programming.analysis import in_scope, tests_for
from vector.programming.model import VERIFICATION_SCHEMA, Snapshot
from vector.programming.project import ProjectModel


def tooling(model: ProjectModel, snap: Snapshot) -> dict[str, list[dict[str, str]]]:
    """The project's own commands, detected from its configuration (never executed)."""
    out: dict[str, list[dict[str, str]]] = {"tests": [], "lint": [], "types": []}
    for f in model.files:
        name = PurePosixPath(f.path).name
        base = str(PurePosixPath(f.path).parent)
        where = "" if base == "." else f"cd {base} && "
        text = snap.text(f.path) or ""
        if name == "pyproject.toml" and f.meta.get("parse_ok", True):
            try:
                data = tomllib.loads(text)
            except tomllib.TOMLDecodeError:
                continue
            tool = data.get("tool") or {}
            runner = (
                "uv run "
                if any(
                    PurePosixPath(p).name == "uv.lock" and str(PurePosixPath(p).parent) == base
                    for p in snap.files
                )
                else ""
            )
            if "pytest" in tool or "pytest" in text:
                out["tests"].append({"command": f"{where}{runner}pytest", "source": f.path})
            if "ruff" in tool:
                out["lint"].append({"command": f"{where}{runner}ruff check .", "source": f.path})
            if "mypy" in tool:
                out["types"].append({"command": f"{where}{runner}mypy", "source": f.path})
            if "importlinter" in tool:
                out["lint"].append({"command": f"{where}{runner}lint-imports", "source": f.path})
        if name == "package.json":
            try:
                data = json.loads(text)
            except json.JSONDecodeError:
                continue
            pm = (
                "pnpm"
                if any(PurePosixPath(p).name == "pnpm-lock.yaml" for p in snap.files)
                else "npm"
            )
            for script in data.get("scripts") or {}:
                key = (
                    "tests"
                    if script.startswith("test")
                    else "lint"
                    if "lint" in script
                    else "types"
                    if script in ("typecheck", "type-check", "tsc")
                    else None
                )
                if key:
                    out[key].append({"command": f"{where}{pm} run {script}", "source": f.path})
    return out


def verify(
    model: ProjectModel,
    snap: Snapshot,
    *,
    scope: list[str] | None = None,
    changed: list[str] | None = None,
    patch_validation: dict[str, Any] | None = None,
) -> dict[str, Any]:
    scope = [s.strip("/") or "." for s in (scope or ["."])]
    files = [f for f in model.files if in_scope(f.path, scope)]
    issues = [i for i in model.issues if in_scope(i.loc.path, scope) and not i.suppressed]
    tools = tooling(model, snap)
    checks: list[dict[str, Any]] = []

    parsed = [
        f
        for f in files
        if f.parse_level in ("fully_parsed", "partially_parsed") or f.meta.get("parse_ok") is False
    ]
    syntax = [i for i in issues if i.category == "syntax"]
    checks.append(
        {
            "check": "syntax",
            "status": "failed" if syntax else "passed" if parsed else "not_applicable",
            "detail": f"{len(parsed)} file(s) parsed; {len(syntax)} syntax error(s)",
            "findings": [i.model_dump() for i in syntax[:30]],
            "limitation": "TypeScript/JavaScript syntax is checked by a lexer and bracket "
            "balance, not a full grammar",
        }
    )
    errors = [i for i in issues if i.severity == "error" and i.category != "syntax"]
    warnings = [i for i in issues if i.severity == "warning"]
    checks.append(
        {
            "check": "static_analysis",
            "status": "failed" if errors else "warning" if warnings else "passed",
            "detail": f"{len(errors)} error(s), {len(warnings)} warning(s), "
            f"{sum(1 for i in issues if i.severity == 'info')} note(s) from "
            f"{len({i.rule for i in issues})} rule(s)",
            "findings": [i.model_dump() for i in (errors + warnings)[:50]],
            "limitation": "rule-based; absence of findings is not absence of defects",
        }
    )
    py = [
        s
        for f in files
        if f.language == "python" and f.role == "source"
        for s in f.symbols
        if s.annotated is not None
    ]
    cov = round(sum(1 for s in py if s.annotated) / len(py), 3) if py else None
    checks.append(
        {
            "check": "type_check",
            "status": "not_run",
            "detail": "annotation coverage of Python functions: "
            f"{cov if cov is not None else 'n/a'}; "
            "type checker commands: "
            f"{', '.join(t['command'] for t in tools['types']) or 'none configured'}",
            "commands": tools["types"],
            "limitation": "running mypy/tsc executes project tooling; V0 has no isolated worker "
            "for it",
        }
    )
    checks.append(
        {
            "check": "lint",
            "status": "not_run",
            "detail": "project linters: "
            f"{', '.join(t['command'] for t in tools['lint']) or 'none configured'} "
            "(V0's own rules are reported under static_analysis)",
            "commands": tools["lint"],
            "limitation": "the project's linters were not executed",
        }
    )
    test_files = {t: n for t, n in model.tests.items() if in_scope(t, scope) or scope == ["."]}
    checks.append(
        {
            "check": "test_discovery",
            "status": "passed" if test_files else "warning",
            "detail": f"{len(test_files)} test file(s), "
            f"{sum(len(n) for n in test_files.values())} test(s) found by parsing",
            "limitation": "parametrised and dynamically generated tests are counted once",
        }
    )
    selected = tests_for(model, set(changed)) if changed else sorted(test_files)
    checks.append(
        {
            "check": "test_planning",
            "status": "not_run" if selected else "warning",
            "detail": (
                f"{len(selected)} test file(s) selected for {len(changed)} changed file(s)"
                if changed
                else f"all {len(selected)} test file(s)"
            )
            + "; tests were not executed",
            "tests": selected[:100],
            "commands": tools["tests"],
            "limitation": "selection follows static imports; tests reached dynamically are missed",
        }
    )
    dep_issues = [i for i in issues if i.category == "dependency"]
    unused = [d.name for d in model.dependencies if d.status == "declared_not_imported"]
    checks.append(
        {
            "check": "dependency_consistency",
            "status": "warning" if dep_issues else "passed",
            "detail": f"{len(dep_issues)} problem(s); {len(unused)} declared package(s) not "
            "imported by parsed code "
            "(may be tools, plugins or runtime-only)",
            "findings": [i.model_dump() for i in dep_issues[:30]],
            "declared_not_imported": unused[:50],
            "limitation": "the installed environment is not inspected",
        }
    )
    if patch_validation is not None:
        st = patch_validation.get("status")
        checks.append(
            {
                "check": "patch_consistency",
                "status": "passed" if st in ("valid", "applied_intact") else "failed",
                "detail": f"patch {st}"
                + (
                    f"; conflicts: {patch_validation.get('conflicts')}"
                    if patch_validation.get("conflicts")
                    else ""
                ),
                "limitation": "a consistent patch can still be wrong",
            }
        )
    failed = [c["check"] for c in checks if c["status"] == "failed"]
    not_run = [c["check"] for c in checks if c["status"] == "not_run"]
    overall = "issues_found" if failed else "incomplete" if not_run else "static_checks_passed"
    return {
        "schema_version": VERIFICATION_SCHEMA,
        "root": model.root,
        "scope": scope,
        "changed": changed or [],
        "snapshot_digest": model.snapshot_digest,
        "status": overall,
        "failed": failed,
        "not_run": not_run,
        "checks": checks,
        "tooling": tools,
        "statement": NOT_EXECUTED,
    }
