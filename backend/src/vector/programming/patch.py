"""Patch proposals (``programming.patch.v0``) and their validation.

A patch is a *proposal*. Each edit names a file, the exact text it replaces (or follows, or a
new file), the new text and the reason. Building the patch records the sha256 of every target
as read, applies the edits in memory, re-parses the result and compares the static findings
before and after. Nothing is written here.

Validation re-reads the targets: if any file's sha256 differs from the recorded one, or a file
to be created now exists, the patch is ``stale`` (concurrent modification) and must be rebuilt;
otherwise the edits are re-applied and must reproduce the recorded result exactly.
"""

from __future__ import annotations

import difflib
import posixpath
import uuid
from collections import Counter
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from vector.programming import NOT_EXECUTED
from vector.programming.analysis import tests_for
from vector.programming.model import PATCH_SCHEMA, SourceFile, sha256_text
from vector.programming.project import ProjectModel, dependents, parse_file, symbol_at
from vector.programming.secrets import clean

MAX_DIFF = 200_000


class PatchError(ValueError):
    def __init__(self, code: str, message: str, **detail: Any) -> None:
        super().__init__(message)
        self.code, self.detail = code, detail


class Edit(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    path: str = Field(min_length=1, max_length=1024)
    kind: Literal["replace", "insert_after", "create"] = "replace"
    old_text: str = Field(default="", max_length=20_000)
    new_text: str = Field(default="", max_length=100_000)
    line_hint: int | None = Field(default=None, ge=1)
    reason: str = Field(min_length=1, max_length=1000)

    @field_validator("path")
    @classmethod
    def _rel(cls, v: str) -> str:
        v = v.replace("\\", "/").strip()
        if v.startswith(("/", "~")) or ".." in v.split("/") or "\x00" in v:
            raise ValueError("edit paths must be relative to the analysed directory, without '..'")
        return v


class PatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal["programming.patch_request.v0"] = "programming.patch_request.v0"
    issue: str = Field(min_length=1, max_length=2000)
    diagnosis_id: str | None = Field(default=None, max_length=64)
    hypothesis_id: str | None = Field(default=None, max_length=8)
    edits: list[Edit] = Field(min_length=1, max_length=20)
    expected_behavior: str = Field(min_length=1, max_length=2000)
    potential_regressions: list[str] = Field(default_factory=list, max_length=20)
    verification_plan: list[str] = Field(default_factory=list, max_length=20)


def _locate(text: str, edit: Edit) -> int:
    """Start offset of the edit's anchor (exactly one match, or the one at ``line_hint``)."""
    if not edit.old_text:
        raise PatchError("anchor_required", f"{edit.path}: old_text is required for '{edit.kind}'")
    starts: list[int] = []
    i = text.find(edit.old_text)
    while i >= 0 and len(starts) < 50:
        starts.append(i)
        i = text.find(edit.old_text, i + 1)
    if not starts:
        raise PatchError(
            "anchor_not_found",
            f"{edit.path}: the text to {edit.kind} is not in the file "
            "(it may have changed since the analysis)",
        )
    if len(starts) == 1:
        return starts[0]
    if edit.line_hint:
        for st in starts:
            if text.count("\n", 0, st) + 1 == edit.line_hint:
                return st
    raise PatchError(
        "anchor_ambiguous",
        f"{edit.path}: the text occurs {len(starts)} times; give line_hint or a longer old_text",
    )


def apply_edits(
    originals: dict[str, str | None], edits: list[Edit]
) -> tuple[dict[str, str], list[dict[str, Any]]]:
    """Apply in order; returns the new texts and per-change records (line in the text the
    change was applied to)."""
    texts: dict[str, str] = {}
    changes: list[dict[str, Any]] = []
    for n, e in enumerate(edits, 1):
        if e.kind == "create":
            if e.path in texts or originals.get(e.path) is not None:
                raise PatchError("already_exists", f"{e.path} already exists; use 'replace'")
            texts[e.path] = e.new_text
            line = 1
        else:
            cur = texts.get(e.path, originals.get(e.path))
            if cur is None:
                raise PatchError(
                    "target_not_found",
                    f"{e.path} is not a readable text file in the analysed directory",
                )
            at = _locate(cur, e)
            line = cur.count("\n", 0, at) + 1
            end = at + len(e.old_text)
            if e.kind == "replace":
                texts[e.path] = cur[:at] + e.new_text + cur[end:]
            else:
                texts[e.path] = cur[:end] + e.new_text + cur[end:]
        changes.append(
            {
                "change_id": f"C{n}",
                "path": e.path,
                "kind": e.kind,
                "line": line,
                "old_text": clean(e.old_text)[:4000],
                "new_text": clean(e.new_text)[:8000],
                "reason": clean(e.reason),
            }
        )
    return texts, changes


def _issues(path: str, text: str | None, paths: set[str]) -> list[Any]:
    if text is None:
        return []
    info, _ = parse_file(path, text, len(text.encode()), sha256_text(text), paths)
    return [i for i in info.issues if not i.suppressed]


def _key(i: Any) -> tuple[str, str]:
    return (i.rule, i.message)


def check(
    model: ProjectModel, originals: dict[str, str | None], texts: dict[str, str]
) -> dict[str, Any]:
    """Syntax and static delta of the post-image against the pre-image (no execution)."""
    paths = {f.path for f in model.files} | set(texts)
    files = []
    syntax_ok = True
    for p, new in sorted(texts.items()):
        before = _issues(p, originals.get(p), paths)
        after = _issues(p, new, paths)
        b, a = Counter(map(_key, before)), Counter(map(_key, after))
        introduced = [i for i in after if a[_key(i)] > b.get(_key(i), 0)]
        resolved = [i for i in before if b[_key(i)] > a.get(_key(i), 0)]
        new_syntax = [i for i in introduced if i.category == "syntax"]
        syntax_ok = syntax_ok and not new_syntax
        files.append(
            {
                "path": p,
                "syntax": "failed" if any(i.category == "syntax" for i in after) else "passed",
                "introduced": [i.model_dump() for i in introduced[:20]],
                "resolved": [i.model_dump() for i in resolved[:20]],
            }
        )
    return {"syntax_ok": syntax_ok, "files": files, "statement": NOT_EXECUTED}


def _signatures(model: ProjectModel, path: str, text: str) -> dict[str, list[str]]:
    info, _ = parse_file(
        path, text, len(text.encode()), sha256_text(text), {f.path for f in model.files}
    )
    return {
        s.qualname: s.params
        for s in info.symbols
        if s.kind in ("function", "async_function", "method")
    }


def build(
    req: PatchRequest,
    model: ProjectModel,
    files: dict[str, SourceFile],
    *,
    root: str,
    patch_id: str | None = None,
) -> dict[str, Any]:
    for e in req.edits:
        if clean(e.new_text) != e.new_text:
            raise PatchError(
                "secret_in_content",
                f"{e.path}: the new text contains what looks like a credential; "
                "it is not accepted in a patch",
            )
    originals: dict[str, str | None] = {}
    for e in req.edits:
        f = files.get(e.path)
        if e.kind == "create":
            if f is not None:
                raise PatchError("already_exists", f"{e.path} already exists; use 'replace'")
            originals.setdefault(e.path, None)
        else:
            if f is None or f.text is None:
                raise PatchError(
                    "target_not_found",
                    f"{e.path} is not a readable text file in the analysed directory",
                )
            originals.setdefault(e.path, f.text)
    texts, changes = apply_edits(originals, list(req.edits))
    for c in changes:
        info = model.file(c["path"])
        sym = symbol_at(info, c["line"]) if info else None
        c["symbol"] = sym.qualname if sym else None
    validation = check(model, originals, texts)
    targets = []
    for p in sorted(texts):
        f = files.get(p)
        targets.append(
            {
                "path": p,
                "original_sha256": f.sha256 if f else None,
                "new_sha256": sha256_text(texts[p]),
                "created": f is None,
            }
        )
    diff = "".join(
        "".join(
            difflib.unified_diff(
                (originals.get(p) or "").splitlines(keepends=True),
                texts[p].splitlines(keepends=True),
                f"a/{p}",
                f"b/{p}",
            )
        )
        for p in sorted(texts)
    )
    changed = set(texts)
    deps = sorted(dependents(model, changed, depth=2))
    tests = tests_for(model, changed)
    regressions = [clean(r) for r in req.potential_regressions]
    for p in sorted(changed):
        if originals.get(p) is None:
            continue
        before, after = _signatures(model, p, originals[p] or ""), _signatures(model, p, texts[p])
        for q, params in before.items():
            if q in after and after[q] != params:
                regressions.append(
                    f"signature of {q} changes from ({', '.join(params)}) to "
                    f"({', '.join(after[q])}): callers must be updated"
                )
            elif q not in after:
                regressions.append(f"{q} is removed or renamed: references to it break")
    if deps:
        regressions.append(
            f"{len(deps)} file(s) import the changed code and may change behaviour: "
            f"{', '.join(deps[:8])}"
        )
    if not tests:
        regressions.append("no test imports the changed files: a regression would not be caught")
    plan = [clean(v) for v in req.verification_plan]
    plan += [
        "syntax check of every changed file (done in the proposal: "
        + ("passed" if validation["syntax_ok"] else "FAILED")
        + ")",
        "static analysis before/after (done in the proposal)",
        "re-validate immediately before applying: the original sha256 of every target must "
        "still match",
    ]
    plan += [f"run {t} in the project's environment (not run by V0)" for t in tests[:10]]
    plan.append("run the project's type checker and linter in its environment (not run by V0)")
    status = "proposed" if validation["syntax_ok"] else "invalid"
    return {
        "schema_version": PATCH_SCHEMA,
        "patch_id": patch_id or str(uuid.uuid4()),
        "root": root,
        "status": status,
        "issue": clean(req.issue),
        "diagnosis_id": req.diagnosis_id,
        "hypothesis_id": req.hypothesis_id,
        "target_files": targets,
        "changes": changes,
        "edits": [e.model_dump() for e in req.edits],
        "expected_behavior": clean(req.expected_behavior),
        "potential_regressions": regressions[:30],
        "verification_plan": plan[:30],
        "affected_tests": tests,
        "dependents": deps[:100],
        "diff": clean(diff)[:MAX_DIFF],
        "diff_truncated": len(diff) > MAX_DIFF,
        "lines": {
            "added": sum(
                1 for ln in diff.splitlines() if ln.startswith("+") and not ln.startswith("+++")
            ),
            "removed": sum(
                1 for ln in diff.splitlines() if ln.startswith("-") and not ln.startswith("---")
            ),
        },
        "validation": validation,
        "applied": False,
        "statement": "A proposal: no file has been changed. " + NOT_EXECUTED,
    }


def check_applied(patch: dict[str, Any], current: dict[str, SourceFile | None]) -> dict[str, Any]:
    """For an applied patch: are the targets still exactly what the patch wrote?"""
    conflicts = []
    for t in patch["target_files"]:
        cur = current.get(t["path"])
        if cur is None or cur.sha256 != t["new_sha256"]:
            conflicts.append(
                {
                    "path": t["path"],
                    "reason": "the file changed after the patch was applied"
                    if cur is not None
                    else "the file no longer exists or is unreadable",
                    "expected_sha256": t["new_sha256"],
                    "current_sha256": cur.sha256 if cur is not None else None,
                }
            )
    status = "changed_since_apply" if conflicts else "applied_intact"
    return {
        "status": status,
        "conflicts": conflicts,
        "consistent": not conflicts,
        "syntax_ok": None,
        "statement": "The applied content is still in place. It is not verified: run the tests."
        if not conflicts
        else "Files changed after the patch was applied; the patch no longer describes them.",
    }


def validate(
    patch: dict[str, Any], model: ProjectModel, current: dict[str, SourceFile | None]
) -> dict[str, Any]:
    """Re-check a stored patch against the files as they are now."""
    conflicts = []
    for t in patch["target_files"]:
        cur = current.get(t["path"])
        if t["created"]:
            if cur is not None:
                conflicts.append({"path": t["path"], "reason": "the file to be created now exists"})
        elif cur is None:
            conflicts.append(
                {"path": t["path"], "reason": "the file no longer exists or is unreadable"}
            )
        elif cur.sha256 != t["original_sha256"]:
            conflicts.append(
                {
                    "path": t["path"],
                    "reason": "the file changed after the patch was proposed",
                    "expected_sha256": t["original_sha256"],
                    "current_sha256": cur.sha256,
                }
            )
    if conflicts:
        return {
            "status": "stale",
            "conflicts": conflicts,
            "consistent": None,
            "syntax_ok": None,
            "statement": "The patch is stale: rebuild it from the current files. It cannot be "
            "applied.",
        }
    originals: dict[str, str | None] = {}
    for t in patch["target_files"]:
        cur = current.get(t["path"])
        originals[t["path"]] = None if t["created"] or cur is None else cur.text
    try:
        texts, _ = apply_edits(originals, [Edit.model_validate(e) for e in patch["edits"]])
    except PatchError as exc:
        return {
            "status": "invalid",
            "conflicts": [{"path": "", "reason": str(exc)}],
            "consistent": False,
            "syntax_ok": None,
            "statement": "The edits no longer apply.",
        }
    mismatched = [
        t["path"] for t in patch["target_files"] if sha256_text(texts[t["path"]]) != t["new_sha256"]
    ]
    checked = check(model, originals, texts)
    status = "valid" if not mismatched and checked["syntax_ok"] else "invalid"
    return {
        "status": status,
        "conflicts": [],
        "consistent": not mismatched,
        "mismatched": mismatched,
        "syntax_ok": checked["syntax_ok"],
        "static": checked["files"],
        "texts": texts,  # removed by the caller before storing
        "statement": (
            "The patch still applies to the current files and reproduces the proposed result; "
            if status == "valid"
            else "The patch does not validate; "
        )
        + NOT_EXECUTED,
    }


def touched_dirs(patch: dict[str, Any]) -> list[str]:
    return sorted({posixpath.dirname(t["path"]) or "." for t in patch["target_files"]})
