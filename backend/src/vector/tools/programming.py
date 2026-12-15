"""Programming tools (Day 16): ``programming.inspect_project``, ``programming.analyze_code``,
``programming.diagnose``, ``programming.propose_patch``, ``programming.validate_patch``,
``programming.verify`` and the user-only ``programming.apply_patch``.

Every tool reads the analysed directory through the confined ``Workspace`` (relative paths
only, no symlinks followed, sensitive names such as ``.env``, keys and ``.git`` never read,
the data directory excluded), so Guardian checks ``fs.read`` on that directory plus the R0
capability ``programming.analysis``. The engine (``vector.programming``) receives an
in-memory snapshot; it executes, imports and writes nothing. Results are stored in
``programming_record``.

``programming.apply_patch`` is the only writer: it needs ``fs.write`` on every target, is
refused for any actor that is not the user, and requires ``confirm: true``. It re-validates
the patch first and writes each file with the sha256 recorded in the patch as the expected
current content, so a concurrent change is never overwritten.
"""

from __future__ import annotations

import asyncio
import builtins
import fnmatch
import os
import posixpath
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import Field

from vector.memory.models import SourceRef, strictest
from vector.persistence.models import ProgrammingRecordRow
from vector.persistence.ports import Store
from vector.programming import (
    ANALYZE_CODE,
    APPLY_PATCH,
    DIAGNOSE,
    INSPECT_PROJECT,
    NOT_EXECUTED,
    NOT_REPRODUCED,
    PROPOSE_PATCH,
    VALIDATE_PATCH,
    VERIFY,
)
from vector.programming import analysis as prog_analysis
from vector.programming import diagnose as prog_diagnose
from vector.programming import patch as prog_patch
from vector.programming import project as prog_project
from vector.programming import report as prog_report
from vector.programming import verify as prog_verify
from vector.programming.model import Snapshot, SourceFile
from vector.tools.base import Args, Handler, Out, Tool, ToolContext, define
from vector.tools.models import Limits, ToolError
from vector.tools.workspace import SENSITIVE, Workspace, sha256_bytes

CAPABILITY = "programming.analysis"
SKIP_DIRS = frozenset(
    {
        "node_modules",
        ".venv",
        "venv",
        "env",
        "__pycache__",
        "dist",
        "build",
        ".mypy_cache",
        ".ruff_cache",
        ".pytest_cache",
        "coverage",
        "htmlcov",
        ".next",
        ".nuxt",
        ".tox",
        ".import_linter_cache",
        ".cache",
        ".turbo",
        ".parcel-cache",
        "site-packages",
        ".live-validation",
        ".idea",
        ".vscode-test",
    }
)
MAX_FILES = 3000
MAX_FILE = 512_000
MAX_TOTAL = 24_000_000
MAX_RECORD = 6_000_000  # bytes of JSON per stored record; larger project models are trimmed


def _sensitive(name: str) -> bool:
    low = name.lower()
    return any(fnmatch.fnmatch(low, pat) for pat in SENSITIVE)


def read_snapshot(ws: Workspace, path: str, *, max_files: int = MAX_FILES) -> Snapshot:
    """Read the text files under ``path`` (a workspace-relative directory) through the
    workspace confinement. Skipped entries are listed with a reason, never read."""
    real = ws.resolve(path)
    if not real.is_dir():
        raise ToolError(
            "not_a_directory", "the path must be a directory in the workspace", status=422
        )
    root = ws.relative(real)
    snap = Snapshot(root=root)
    total = 0
    for dirpath, dirnames, filenames in os.walk(real, followlinks=False):
        here = Path(dirpath)
        keep = []
        for d in sorted(dirnames):
            rel = (here / d).relative_to(real).as_posix()
            if d in SKIP_DIRS:
                snap.skipped.append({"path": rel, "reason": "excluded_directory"})
            elif _sensitive(d):
                snap.skipped.append({"path": rel, "reason": "sensitive"})
            elif (here / d).is_symlink():
                snap.skipped.append({"path": rel, "reason": "symlink"})
            else:
                try:
                    ws.resolve(ws.relative(here / d))
                except ToolError as exc:
                    snap.skipped.append({"path": rel, "reason": exc.code})
                    continue
                keep.append(d)
        dirnames[:] = keep
        for name in sorted(filenames):
            full = here / name
            rel = full.relative_to(real).as_posix()
            if _sensitive(name):
                snap.skipped.append({"path": rel, "reason": "sensitive"})
                continue
            if full.is_symlink():
                snap.skipped.append({"path": rel, "reason": "symlink"})
                continue
            if len(snap.files) >= max_files:
                snap.truncated = True
                snap.skipped.append({"path": rel, "reason": "file_limit"})
                continue
            try:
                data, _st, _ = ws.read_bytes(ws.relative(full), MAX_FILE)
            except ToolError as exc:
                snap.skipped.append({"path": rel, "reason": exc.code})
                continue
            total += len(data)
            if total > MAX_TOTAL:
                snap.truncated = True
                snap.skipped.append({"path": rel, "reason": "size_limit"})
                continue
            text: str | None = None
            if b"\x00" not in data[:8192]:
                try:
                    text = data.decode("utf-8")
                except UnicodeDecodeError:
                    text = None
            snap.files[rel] = SourceFile(rel, sha256_bytes(data), len(data), text)
    if len(snap.skipped) > 2000:
        snap.skipped = snap.skipped[:2000]
    return snap


def _trim(record: dict[str, Any]) -> dict[str, Any]:
    """Keep stored project records bounded: drop per-symbol call lists, then symbols."""
    import json

    if len(json.dumps(record, default=str)) <= MAX_RECORD:
        return record
    for f in record.get("files", []):
        for s in f.get("symbols", []):
            s["calls"] = []
    if len(json.dumps(record, default=str)) <= MAX_RECORD:
        record["trimmed"] = "symbol call lists dropped to bound the stored size"
        return record
    for f in record.get("files", []):
        f["symbols"] = []
    record["trimmed"] = "symbols dropped to bound the stored size"
    return record


class ProgrammingService:
    """Runs analyses one at a time (CPU and memory bound on small devices) and stores them."""

    def __init__(
        self,
        store: Store,
        *,
        memory: Any = None,
        clock: Callable[[], datetime] | None = None,
        max_files: int = MAX_FILES,
    ) -> None:
        self.store = store
        self.memory = memory
        self._clock = clock or (lambda: datetime.now(UTC))
        self.max_files = max_files
        self._lock = asyncio.Lock()

    # ---- helpers ---------------------------------------------------------------------------

    async def _run(self, fn: Callable[[], Any]) -> Any:
        async with self._lock:
            return await asyncio.to_thread(fn)

    def _check_research(self, research_id: str | None) -> None:
        if research_id is None:
            return
        with self.store.read() as uow:
            if uow.research.get_research(research_id) is None:
                raise ToolError("not_found", "research not found", status=404)

    def _model(self, ws: Workspace, path: str) -> tuple[Snapshot, prog_project.ProjectModel]:
        snap = read_snapshot(ws, path, max_files=self.max_files)
        if not snap.files:
            raise ToolError("empty", "no readable files in that directory", status=422)
        return snap, prog_project.build(snap)

    def _save(
        self,
        *,
        kind: str,
        name: str,
        status: str,
        root: str,
        digest: str,
        record: dict[str, Any],
        actor: str,
        execution_id: str | None,
        research_id: str | None = None,
        parent_id: str | None = None,
        record_id: str | None = None,
    ) -> ProgrammingRecordRow:
        now = self._clock()
        record["origin"] = {
            "actor": actor,
            "tool_execution": execution_id,
            "research_id": research_id,
        }
        row = ProgrammingRecordRow(
            id=record_id or str(uuid.uuid4()),
            kind=kind,
            name=name[:200],
            status=status,
            root=root,
            snapshot_digest=digest,
            execution_id=execution_id,
            actor=actor,
            research_id=research_id,
            parent_id=parent_id,
            record=record,
            created_at=now,
            updated_at=now,
        )
        with self.store.transaction() as uow:
            uow.programming.insert_record(row)
        return row

    def get(self, record_id: str) -> ProgrammingRecordRow | None:
        with self.store.read() as uow:
            return uow.programming.get_record(record_id)

    def require(self, record_id: str, kind: str | None = None) -> ProgrammingRecordRow:
        row = self.get(record_id)
        if row is None or (kind is not None and row.kind != kind):
            raise ToolError("not_found", f"no such programming {kind or 'record'}", status=404)
        return row

    def list(
        self,
        *,
        kind: str | None = None,
        research_id: str | None = None,
        status: str | None = None,
        parent_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> builtins.list[ProgrammingRecordRow]:
        with self.store.read() as uow:
            return list(
                uow.programming.records(
                    kind=kind,
                    research_id=research_id,
                    status=status,
                    parent_id=parent_id,
                    limit=limit,
                    offset=offset,
                )
            )

    # ---- operations ------------------------------------------------------------------------

    async def inspect_project(
        self,
        ws: Workspace,
        path: str,
        *,
        actor: str,
        execution_id: str | None,
        research_id: str | None,
    ) -> ProgrammingRecordRow:
        self._check_research(research_id)

        def run() -> ProgrammingRecordRow:
            snap, model = self._model(ws, path)
            rec = _trim(model.model_dump(mode="json"))
            rec["summary"] = prog_project.summary(model)
            rec["statement"] = NOT_EXECUTED
            return self._save(
                kind="project",
                name=f"project structure of {snap.root}",
                status="completed",
                root=snap.root,
                digest=model.snapshot_digest,
                record=rec,
                actor=actor,
                execution_id=execution_id,
                research_id=research_id,
            )

        row: ProgrammingRecordRow = await self._run(run)
        return row

    async def analyze(
        self,
        ws: Workspace,
        path: str,
        *,
        scope: builtins.list[str],
        objective: str | None,
        targets: builtins.list[str],
        actor: str,
        execution_id: str | None,
        research_id: str | None,
    ) -> ProgrammingRecordRow:
        self._check_research(research_id)

        def run() -> ProgrammingRecordRow:
            snap, model = self._model(ws, path)
            rec = prog_analysis.analyze(model, snap, scope or None)
            if objective or targets:
                rec["change_plan"] = prog_analysis.plan_change(
                    model, snap, objective or "", targets
                )
            errors = rec["issue_counts"]["severity"].get("error", 0)
            return self._save(
                kind="analysis",
                name=f"code analysis of {snap.root}" + (f" ({', '.join(scope)})" if scope else ""),
                status="issues_found" if errors else "completed",
                root=snap.root,
                digest=model.snapshot_digest,
                record=rec,
                actor=actor,
                execution_id=execution_id,
                research_id=research_id,
            )

        row: ProgrammingRecordRow = await self._run(run)
        return row

    async def diagnose(
        self,
        ws: Workspace,
        path: str,
        *,
        error_text: str,
        description: str,
        actor: str,
        execution_id: str | None,
        research_id: str | None,
    ) -> ProgrammingRecordRow:
        if not error_text.strip() and not description.strip():
            raise ToolError("invalid_arguments", "give error_text or description", status=422)
        self._check_research(research_id)

        def run() -> ProgrammingRecordRow:
            snap, model = self._model(ws, path)
            did = str(uuid.uuid4())
            rec = prog_diagnose.diagnose(
                model, snap, error_text=error_text, description=description, diagnosis_id=did
            )
            status = (
                "confirmed_static"
                if rec["confirmed"]
                else "suspected"
                if rec["hypotheses"]
                else "inconclusive"
            )
            name = rec["report"]["error_type"] or "reported defect"
            return self._save(
                kind="diagnosis",
                name=f"diagnosis: {name}",
                status=status,
                root=snap.root,
                digest=model.snapshot_digest,
                record=rec,
                actor=actor,
                execution_id=execution_id,
                research_id=research_id,
                record_id=did,
            )

        row: ProgrammingRecordRow = await self._run(run)
        return row

    async def propose_patch(
        self,
        ws: Workspace,
        path: str,
        req: prog_patch.PatchRequest | None,
        *,
        diagnosis_id: str | None,
        hypothesis_id: str | None,
        actor: str,
        execution_id: str | None,
    ) -> ProgrammingRecordRow:
        if req is None:
            if not diagnosis_id:
                raise ToolError("invalid_arguments", "give edits or a diagnosis_id", status=422)
            diag = self.require(diagnosis_id, "diagnosis")
            hyps = diag.record["hypotheses"]
            h = next((x for x in hyps if x["id"] == (hypothesis_id or "H1")), None)
            fix = (h or {}).get("proposed_fix") or {}
            if not h or not fix.get("edits"):
                raise ToolError(
                    "no_mechanical_fix",
                    "that hypothesis has no mechanical correction; give explicit edits",
                    status=422,
                )
            path = diag.root
            req = prog_patch.PatchRequest(
                issue=f"{diag.name}: {h['statement']}"[:2000],
                diagnosis_id=diagnosis_id,
                hypothesis_id=h["id"],
                edits=[prog_patch.Edit.model_validate(e) for e in fix["edits"]],
                expected_behavior=(h.get("explanation") or fix["description"])[:2000],
            )

        def run() -> ProgrammingRecordRow:
            snap, model = self._model(ws, path)
            pid = str(uuid.uuid4())
            try:
                rec = prog_patch.build(req, model, snap.files, root=snap.root, patch_id=pid)
            except prog_patch.PatchError as exc:
                raise ToolError(
                    exc.code, str(exc), status=409 if exc.code.startswith("anchor") else 422
                ) from exc
            return self._save(
                kind="patch",
                name=f"patch: {req.issue[:120]}",
                status=rec["status"],
                root=snap.root,
                digest=model.snapshot_digest,
                record=rec,
                actor=actor,
                execution_id=execution_id,
                parent_id=req.diagnosis_id,
                record_id=pid,
            )

        row: ProgrammingRecordRow = await self._run(run)
        return row

    def _current(
        self, ws: Workspace, root: str, paths: builtins.list[str]
    ) -> dict[str, SourceFile | None]:
        out: dict[str, SourceFile | None] = {}
        for p in paths:
            rel = posixpath.normpath(posixpath.join(root, p)) if root != "." else p
            try:
                data, _st, _ = ws.read_bytes(rel, MAX_FILE)
            except ToolError as exc:
                if exc.code != "not_found":
                    raise
                out[p] = None
                continue
            try:
                text: str | None = data.decode("utf-8")
            except UnicodeDecodeError:
                text = None
            out[p] = SourceFile(p, sha256_bytes(data), len(data), text)
        return out

    async def validate_patch(self, ws: Workspace, patch_id: str, *, actor: str) -> dict[str, Any]:
        row = self.require(patch_id, "patch")

        def run() -> dict[str, Any]:
            _snap, model = self._model(ws, row.root)
            current = self._current(ws, row.root, [t["path"] for t in row.record["target_files"]])
            if row.status == "applied":
                v = prog_patch.check_applied(row.record, current)
            else:
                v = prog_patch.validate(row.record, model, current)
                v.pop("texts", None)
            return self._record_validation(row, v, actor)

        out: dict[str, Any] = await self._run(run)
        return out

    def _record_validation(
        self, row: ProgrammingRecordRow, v: dict[str, Any], actor: str
    ) -> dict[str, Any]:
        v["validated_at"] = self._clock().isoformat()
        v["validated_by"] = actor
        rec = dict(row.record)
        rec["validations"] = [
            *rec.get("validations", [])[-9:],
            {
                k: v[k]
                for k in (
                    "status",
                    "conflicts",
                    "consistent",
                    "syntax_ok",
                    "validated_at",
                    "validated_by",
                )
            },
        ]
        rec["last_validation"] = v
        status = row.status if row.status == "applied" else v["status"]
        updated = row.model_copy(
            update={"record": rec, "status": status, "updated_at": self._clock()}
        )
        with self.store.transaction() as uow:
            uow.programming.update_record(updated)
        return {"patch_id": row.id, **v}

    async def verify(
        self,
        ws: Workspace,
        path: str,
        *,
        scope: builtins.list[str],
        changed: builtins.list[str],
        patch_id: str | None,
        actor: str,
        execution_id: str | None,
        research_id: str | None,
    ) -> ProgrammingRecordRow:
        self._check_research(research_id)
        prow = self.require(patch_id, "patch") if patch_id else None

        def run() -> ProgrammingRecordRow:
            root = prow.root if prow else path
            snap, model = self._model(ws, root)
            validation = None
            ch = list(changed)
            if prow is not None:
                current = self._current(
                    ws, prow.root, [t["path"] for t in prow.record["target_files"]]
                )
                if prow.status == "applied":
                    validation = prog_patch.check_applied(prow.record, current)
                else:
                    validation = prog_patch.validate(prow.record, model, current)
                    validation.pop("texts", None)
                    self._record_validation(prow, dict(validation), actor)
                ch = sorted({*ch, *(t["path"] for t in prow.record["target_files"])})
            rec = prog_verify.verify(
                model, snap, scope=scope or None, changed=ch or None, patch_validation=validation
            )
            return self._save(
                kind="verification",
                name=f"verification of {snap.root}" + (f" for patch {prow.id[:8]}" if prow else ""),
                status=rec["status"],
                root=snap.root,
                digest=model.snapshot_digest,
                record=rec,
                actor=actor,
                execution_id=execution_id,
                research_id=research_id,
                parent_id=prow.id if prow else None,
            )

        row: ProgrammingRecordRow = await self._run(run)
        return row

    async def apply_patch(self, ws: Workspace, patch_id: str, *, actor: str) -> dict[str, Any]:
        """Write a validated patch (explicit user action). Each target is written atomically
        with the recorded original sha256 as the expected current content."""
        if not actor.startswith("user:"):
            raise ToolError("forbidden", "only the user can apply a patch", status=403)
        row = self.require(patch_id, "patch")
        if row.status == "applied":
            raise ToolError("already_applied", "this patch was already applied", status=409)

        def run() -> dict[str, Any]:
            _snap, model = self._model(ws, row.root)
            current = self._current(ws, row.root, [t["path"] for t in row.record["target_files"]])
            v = prog_patch.validate(row.record, model, current)
            texts = v.pop("texts", None)
            if v["status"] != "valid" or texts is None:
                self._record_validation(row, dict(v), actor)
                raise ToolError(
                    "patch_" + v["status"],
                    f"the patch is {v['status']}; nothing was written",
                    status=409,
                    conflicts=v.get("conflicts", []),
                )
            written: list[dict[str, Any]] = []
            for t in row.record["target_files"]:
                rel = (
                    posixpath.normpath(posixpath.join(row.root, t["path"]))
                    if row.root != "."
                    else t["path"]
                )
                try:
                    _, previous = ws.write_atomic(
                        rel,
                        texts[t["path"]].encode("utf-8"),
                        mode="create" if t["created"] else "overwrite",
                        expected_sha256=None if t["created"] else t["original_sha256"],
                    )
                except ToolError as exc:
                    rec = dict(row.record)
                    rec["apply_error"] = {
                        "path": t["path"],
                        "code": exc.code,
                        "written_before": written,
                    }
                    with self.store.transaction() as uow:
                        uow.programming.update_record(
                            row.model_copy(
                                update={
                                    "record": rec,
                                    "status": "stale" if not written else "partially_applied",
                                    "updated_at": self._clock(),
                                }
                            )
                        )
                    raise
                written.append(
                    {"path": t["path"], "previous_sha256": previous, "new_sha256": t["new_sha256"]}
                )
            rec = dict(row.record)
            rec.update(
                applied=True,
                applied_at=self._clock().isoformat(),
                applied_by=actor,
                written=written,
                verification_status="unverified",
                statement="Applied by the user. Not verified: run the affected tests "
                f"({', '.join(rec.get('affected_tests', [])[:5]) or 'none found'}) in the "
                "project's environment.",
            )
            with self.store.transaction() as uow:
                uow.programming.update_record(
                    row.model_copy(
                        update={"record": rec, "status": "applied", "updated_at": self._clock()}
                    )
                )
            return {
                "patch_id": row.id,
                "status": "applied",
                "written": written,
                "verification_status": "unverified",
                "statement": rec["statement"],
            }

        out: dict[str, Any] = await self._run(run)
        return out

    # ---- memory ----------------------------------------------------------------------------

    def _memory(self) -> Any:
        if self.memory is None:
            raise ToolError("unavailable", "the memory engine is not configured", status=503)
        return self.memory

    def remember(
        self,
        record_id: str,
        *,
        project_id: str,
        actor: str,
        notes: builtins.list[dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        """Reference a programming record from a project's memory (user action only).
        Findings become candidates; ``notes`` (architecture decisions, design preferences)
        are the user's own statements and are stored as user-confirmed memories."""
        if not actor.startswith("user:"):
            raise ToolError("forbidden", "only the user can add programming memories", status=403)
        row = self.require(record_id)
        levels = ["personal"]
        with self.store.read() as uow:
            project = uow.projects.get(project_id)
            if project is None:
                raise ToolError("not_found", "project not found", status=404)
            levels.append(str(project.metadata.get("privacy", "personal")))
            if row.research_id:
                research = uow.research.get_research(row.research_id)
                if research is not None:
                    levels.append(research.privacy)
        rec = row.record
        items: list[tuple[str, str]] = []
        if row.kind == "project":
            s = rec["summary"]
            summary = (
                f"{s['files']} files, {s['components']} components, {s['entry_points']} entry "
                "points, "
                f"{s['routes']} routes, {s['tests']} tests; issues {s['issues']}"
            )
            items = [
                ("file", f"important module {m['path']} (imported by {m['imported_by']} files)")
                for m in rec.get("important_modules", [])[:3]
            ]
        elif row.kind == "analysis":
            summary = (
                f"{rec['files']} files; issues {rec['issue_counts']['severity']}; "
                f"{len(rec['refactoring'])} refactoring recommendation(s)"
            )
            items = [
                ("issue", f"refactoring need {r['rule']} at {r['loc'].get('path')}: {r['finding']}")
                for r in rec["refactoring"][:3]
            ]
        elif row.kind == "diagnosis":
            label = rec["report"]["error_type"] or rec["report"]["kind"]
            summary = (
                f"{label}: {len(rec['hypotheses'])} hypothesis(es), "
                f"confirmed_static {rec['confirmed']}; not reproduced"
            )
            items = [
                (
                    "issue",
                    (
                        "statically confirmed (not reproduced)"
                        if h["status"] == "confirmed_static"
                        else "suspected"
                    )
                    + f" defect: {h['statement']}",
                )
                for h in rec["hypotheses"][:3]
                if h["status"] != "not_supported"
            ]
        elif row.kind == "patch":
            targets = ", ".join(t["path"] for t in rec["target_files"][:5])
            summary = (
                f"patch {row.status}: {rec['issue'][:150]}; "
                f"{len(rec['changes'])} change(s) to {targets}"
            )
            if row.status == "applied":
                items = [
                    (
                        "resolution",
                        f"patch {row.id} applied for '{rec['issue'][:150]}'; the fix is not "
                        "verified by tests",
                    )
                ]
        elif row.kind == "verification":
            summary = f"verification {row.status}: " + "; ".join(
                f"{c['check']} {c['status']}" for c in rec["checks"]
            )
        elif row.kind == "test_run":
            c = rec["result"]["counts"]
            summary = (
                f"tests executed ({rec['command_text']}): {rec['result']['outcome']}; "
                f"{c['passed']} passed, {c['failed']} failed, {c['errors']} errors"
            )
        elif row.kind == "workflow":
            cmp_ = rec.get("comparison") or {}
            summary = (
                f"workflow {row.status} for '{rec['issue'][:150]}'; tests "
                f"{cmp_.get('status', 'not run')}; commit {rec['git'].get('commit') or 'none'} "
                f"on {rec['git'].get('branch')}"
            )
            if row.status == "verified":
                items = [
                    (
                        "resolution",
                        f"patch {rec['patch_id']} for '{rec['issue'][:150]}' made the project's "
                        "tests pass when executed (tests show the tested behaviour only)",
                    )
                ]
        else:
            summary = f"{row.kind} {row.status}: {row.name}"
        refs = {
            "programming_record": row.id,
            "kind": row.kind,
            "snapshot_digest": row.snapshot_digest,
            **({"execution_id": row.execution_id} if row.execution_id else {}),
            **({"research_id": row.research_id} if row.research_id else {}),
            **({"parent_id": row.parent_id} if row.parent_id else {}),
        }
        privacy = strictest(*levels)
        report = self._memory().observe_programming(
            SourceRef(source_kind="programming", project_id=project_id, privacy=privacy),
            kind=row.kind,
            name=row.name,
            refs=refs,
            summary=summary,
            items=items,
        )
        noted = []
        for n in notes or []:
            r = self._memory().remember(
                f"{n['text']} (re programming record {row.id})",
                actor=actor,
                kind="decision" if n["kind"] == "architecture_decision" else "preference",
                project_id=project_id,
                privacy=privacy,
                # its own subject: a note must not supersede the record's system reference
                subject=f"programming_note:{row.id}:{sha256_bytes(n['text'].encode())[:12]}",
            )
            noted.append(r.as_dict())
        return {"record_id": row.id, "project_id": project_id, **report.as_dict(), "notes": noted}

    def memory_references(
        self, record_id: str, *, project_id: str | None = None
    ) -> builtins.list[dict[str, Any]]:
        self.require(record_id)
        return [
            {
                "memory_id": m.id,
                "kind": m.kind,
                "status": m.status,
                "epistemic": m.epistemic,
                "privacy": m.privacy,
                "project_id": m.project_id,
                "content": m.content,
                "references": m.provenance.get("references", {}),
                "created_at": m.created_at.isoformat(),
            }
            for m in self._memory().referencing(
                "programming_record", record_id, project_id=project_id
            )
        ]


# ---- tool schemas ---------------------------------------------------------------------------

_PATH = Field(
    default=".", min_length=1, max_length=1024, description="workspace-relative directory"
)


class InspectArgs(Args):
    path: str = _PATH
    research_id: str | None = Field(default=None, max_length=64)


class InspectOut(Out):
    record_id: str
    root: str
    summary: dict[str, Any]
    entry_points: list[dict[str, Any]]
    routes: list[dict[str, Any]]
    components: list[dict[str, Any]]
    important_modules: list[dict[str, Any]]
    dependencies: list[dict[str, Any]]
    issues: list[dict[str, Any]]
    limitations: list[str]
    statement: str
    text: str


class AnalyzeArgs(Args):
    path: str = _PATH
    scope: list[str] = Field(default_factory=list, max_length=20)
    objective: str | None = Field(default=None, max_length=2000)
    targets: list[str] = Field(default_factory=list, max_length=20)
    research_id: str | None = Field(default=None, max_length=64)


class AnalyzeOut(Out):
    record_id: str
    root: str
    scope: list[str]
    issue_counts: dict[str, Any]
    issues: list[dict[str, Any]]
    refactoring: list[dict[str, Any]]
    change_plan: dict[str, Any] | None = None
    statement: str
    text: str


class DiagnoseArgs(Args):
    path: str = _PATH
    error_text: str = Field(default="", max_length=20_000)
    description: str = Field(default="", max_length=4000)
    research_id: str | None = Field(default=None, max_length=64)


class DiagnoseOut(Out):
    record_id: str
    root: str
    status: str
    error_type: str | None
    frames: list[dict[str, Any]]
    hypotheses: list[dict[str, Any]]
    confirmed: list[str]
    verification_tests: list[str]
    reproduced: Literal[False] = False
    statement: str
    text: str


class ProposeArgs(Args):
    path: str = _PATH
    issue: str | None = Field(default=None, max_length=2000)
    edits: list[prog_patch.Edit] = Field(default_factory=list, max_length=20)
    expected_behavior: str | None = Field(default=None, max_length=2000)
    potential_regressions: list[str] = Field(default_factory=list, max_length=20)
    verification_plan: list[str] = Field(default_factory=list, max_length=20)
    diagnosis_id: str | None = Field(default=None, max_length=64)
    hypothesis_id: str | None = Field(default=None, max_length=8)


class PatchOut(Out):
    patch_id: str
    root: str
    status: str
    target_files: list[dict[str, Any]]
    changes: list[dict[str, Any]]
    potential_regressions: list[str]
    verification_plan: list[str]
    affected_tests: list[str]
    diff: str
    syntax_ok: bool
    applied: bool
    statement: str
    text: str


class ValidateArgs(Args):
    patch_id: str = Field(max_length=64)


class ValidateOut(Out):
    patch_id: str
    status: str
    conflicts: list[dict[str, Any]]
    consistent: bool | None
    syntax_ok: bool | None
    statement: str
    text: str


class VerifyArgs(Args):
    path: str = _PATH
    scope: list[str] = Field(default_factory=list, max_length=20)
    changed: list[str] = Field(default_factory=list, max_length=50)
    patch_id: str | None = Field(default=None, max_length=64)
    research_id: str | None = Field(default=None, max_length=64)


class VerifyOut(Out):
    record_id: str
    root: str
    status: str
    checks: list[dict[str, Any]]
    tooling: dict[str, Any]
    statement: str
    text: str


class ApplyArgs(Args):
    patch_id: str = Field(max_length=64)
    confirm: Literal[True]


class ApplyOut(Out):
    patch_id: str
    status: str
    written: list[dict[str, Any]]
    verification_status: Literal["unverified"]
    statement: str
    text: str


def _svc(ctx: ToolContext) -> ProgrammingService:
    svc: ProgrammingService | None = ctx.programming
    if svc is None or ctx.workspace is None:
        raise ToolError("unavailable", "the programming engine is not configured", status=503)
    return svc


def _health(ctx: ToolContext) -> tuple[str, list[str]]:
    if ctx.programming is None or ctx.workspace is None:
        return "unavailable", ["the programming engine or the workspace is not configured"]
    return "available", []


def _read_scope(tool_id: str) -> Callable[[Any, ToolContext], list[tuple[str, str | None]]]:
    def scopes(a: Any, ctx: ToolContext) -> list[tuple[str, str | None]]:
        ws: Workspace = ctx.workspace
        if ws is None:
            raise ToolError("unavailable", "no workspace configured", status=503)
        path = getattr(a, "path", None)
        if path is None:  # patch-based calls read the patch's directory
            svc = _svc(ctx)
            path = svc.require(a.patch_id, "patch").root
        return [("fs.read", str(ws.resolve(path))), (CAPABILITY, tool_id)]

    return scopes


def _apply_scope(a: ApplyArgs, ctx: ToolContext) -> list[tuple[str, str | None]]:
    ws: Workspace = ctx.workspace
    row = _svc(ctx).require(a.patch_id, "patch")
    out: list[tuple[str, str | None]] = [
        ("fs.read", str(ws.resolve(row.root))),
        (CAPABILITY, APPLY_PATCH),
    ]
    for t in row.record["target_files"]:
        rel = (
            posixpath.normpath(posixpath.join(row.root, t["path"]))
            if row.root != "."
            else t["path"]
        )
        parent = posixpath.dirname(rel)
        base = ws.resolve(parent) if parent else ws.root
        ws.resolve(rel)  # validates the name (traversal, sensitive, symlink escape)
        out.append(("fs.write", str(base / posixpath.basename(rel))))
    return out


def _sources(prefix: str) -> Callable[[Any, Any], tuple[str, str, str | None, list[str]]]:
    def sources(args: Any, out: Any) -> tuple[str, str, str | None, list[str]]:
        rid = getattr(out, "record_id", None) or getattr(out, "patch_id", "")
        return ("tool", f"programming:{rid}{prefix}", None, [getattr(out, "text", "")])

    return sources


def _brief_issue(i: dict[str, Any]) -> dict[str, Any]:
    return {
        k: i[k]
        for k in (
            "rule",
            "severity",
            "category",
            "message",
            "loc",
            "snippet",
            "basis",
            "suppressed",
        )
    }


async def _inspect(a: InspectArgs, ctx: ToolContext) -> InspectOut:
    row = await _svc(ctx).inspect_project(
        ctx.workspace,
        a.path,
        actor=ctx.actor,
        execution_id=ctx.execution_id or None,
        research_id=a.research_id,
    )
    r = row.record
    issues = [i for i in r["issues"] if not i.get("suppressed")]
    issues.sort(key=lambda i: {"error": 0, "warning": 1, "info": 2}[i["severity"]])
    return InspectOut(
        record_id=row.id,
        root=row.root,
        summary=r["summary"],
        entry_points=r["entry_points"][:20],
        routes=r["routes"][:30],
        components=[
            {"id": c["id"], "files": c["files"], "depends_on": sorted(c["depends_on"])[:8]}
            for c in r["components"][:40]
        ],
        important_modules=r["important_modules"],
        dependencies=[
            {"name": d["name"], "ecosystem": d["ecosystem"], "status": d["status"]}
            for d in r["dependencies"][:60]
        ],
        issues=[_brief_issue(i) for i in issues[:30]],
        limitations=r["limitations"],
        statement=NOT_EXECUTED,
        text=prog_report.text("project", r),
    )


async def _analyze(a: AnalyzeArgs, ctx: ToolContext) -> AnalyzeOut:
    row = await _svc(ctx).analyze(
        ctx.workspace,
        a.path,
        scope=list(a.scope),
        objective=a.objective,
        targets=list(a.targets),
        actor=ctx.actor,
        execution_id=ctx.execution_id or None,
        research_id=a.research_id,
    )
    r = row.record
    active = [i for i in r["issues"] if not i.get("suppressed")]
    active.sort(key=lambda i: {"error": 0, "warning": 1, "info": 2}[i["severity"]])
    return AnalyzeOut(
        record_id=row.id,
        root=row.root,
        scope=r["scope"],
        issue_counts=r["issue_counts"],
        issues=[_brief_issue(i) for i in active[:40]],
        refactoring=r["refactoring"][:30],
        change_plan=r.get("change_plan"),
        statement=NOT_EXECUTED,
        text=prog_report.text("analysis", r),
    )


async def _diagnose(a: DiagnoseArgs, ctx: ToolContext) -> DiagnoseOut:
    row = await _svc(ctx).diagnose(
        ctx.workspace,
        a.path,
        error_text=a.error_text,
        description=a.description,
        actor=ctx.actor,
        execution_id=ctx.execution_id or None,
        research_id=a.research_id,
    )
    r = row.record
    return DiagnoseOut(
        record_id=row.id,
        root=row.root,
        status=row.status,
        error_type=r["report"]["error_type"],
        frames=r["report"]["frames"][:20],
        hypotheses=[
            {
                "id": h["id"],
                "status": h["status"],
                "score": h["score"],
                "statement": h["statement"],
                "category": h["category"],
                "locations": h["locations"][:3],
                "proposed_fix": (
                    {
                        "description": h["proposed_fix"]["description"],
                        "mechanical": bool(h["proposed_fix"].get("mechanical")),
                    }
                    if h.get("proposed_fix")
                    else None
                ),
                "evidence": [
                    {k: e[k] for k in ("kind", "detail", "supports")} for e in h["evidence"][:5]
                ],
            }
            for h in r["hypotheses"][:8]
        ],
        confirmed=r["confirmed"],
        verification_tests=r["verification_tests"][:10],
        statement=NOT_REPRODUCED,
        text=prog_report.text("diagnosis", r),
    )


def _patch_out(row: ProgrammingRecordRow) -> PatchOut:
    r = row.record
    return PatchOut(
        patch_id=row.id,
        root=row.root,
        status=row.status,
        target_files=r["target_files"],
        changes=[
            {k: c[k] for k in ("change_id", "path", "kind", "line", "reason", "symbol")}
            for c in r["changes"]
        ],
        potential_regressions=r["potential_regressions"],
        verification_plan=r["verification_plan"],
        affected_tests=r["affected_tests"][:30],
        diff=r["diff"][:20_000],
        syntax_ok=r["validation"]["syntax_ok"],
        applied=bool(r.get("applied")),
        statement=r["statement"],
        text=prog_report.text("patch", r),
    )


async def _propose(a: ProposeArgs, ctx: ToolContext) -> PatchOut:
    req = None
    if a.edits:
        if not a.issue or not a.expected_behavior:
            raise ToolError(
                "invalid_arguments",
                "issue and expected_behavior are required with edits",
                status=422,
            )
        req = prog_patch.PatchRequest(
            issue=a.issue,
            diagnosis_id=a.diagnosis_id,
            hypothesis_id=a.hypothesis_id,
            edits=list(a.edits),
            expected_behavior=a.expected_behavior,
            potential_regressions=list(a.potential_regressions),
            verification_plan=list(a.verification_plan),
        )
    row = await _svc(ctx).propose_patch(
        ctx.workspace,
        a.path,
        req,
        diagnosis_id=a.diagnosis_id,
        hypothesis_id=a.hypothesis_id,
        actor=ctx.actor,
        execution_id=ctx.execution_id or None,
    )
    return _patch_out(row)


async def _validate(a: ValidateArgs, ctx: ToolContext) -> ValidateOut:
    v = await _svc(ctx).validate_patch(ctx.workspace, a.patch_id, actor=ctx.actor)
    return ValidateOut(
        patch_id=a.patch_id,
        status=v["status"],
        conflicts=v.get("conflicts", []),
        consistent=v.get("consistent"),
        syntax_ok=v.get("syntax_ok"),
        statement=v["statement"],
        text=f"Patch {a.patch_id}: {v['status']}"
        + (f"; conflicts: {v['conflicts']}" if v.get("conflicts") else "")
        + f". {v['statement']}"[:3000],
    )


async def _verify(a: VerifyArgs, ctx: ToolContext) -> VerifyOut:
    row = await _svc(ctx).verify(
        ctx.workspace,
        a.path,
        scope=list(a.scope),
        changed=list(a.changed),
        patch_id=a.patch_id,
        actor=ctx.actor,
        execution_id=ctx.execution_id or None,
        research_id=a.research_id,
    )
    r = row.record
    return VerifyOut(
        record_id=row.id,
        root=row.root,
        status=r["status"],
        checks=[
            {k: c.get(k) for k in ("check", "status", "detail", "limitation")} for c in r["checks"]
        ],
        tooling=r["tooling"],
        statement=NOT_EXECUTED,
        text=prog_report.text("verification", r),
    )


async def _apply(a: ApplyArgs, ctx: ToolContext) -> ApplyOut:
    out = await _svc(ctx).apply_patch(ctx.workspace, a.patch_id, actor=ctx.actor)
    return ApplyOut(
        patch_id=a.patch_id,
        status=out["status"],
        written=out["written"],
        verification_status="unverified",
        statement=out["statement"],
        text=f"Patch {a.patch_id} applied to {', '.join(w['path'] for w in out['written'])}. "
        f"{out['statement']}"[:3000],
    )


_DOC = (
    " Reads the directory through the workspace confinement (fs.read) and needs "
    "programming.analysis "
    "(R0). Static only: no code is executed, imported or written."
)


def programming_tools() -> list[Tool]:
    common: dict[str, Any] = {
        "category": "programming",
        "capabilities": ("fs.read", CAPABILITY),
        "risk": 0,
        "timeout_s": 120.0,
        "idempotent": False,
    }
    defs: list[tuple[str, str, str, type[Args], type[Out], Handler, str, str, str]] = [
        (
            INSPECT_PROJECT,
            "Inspect Project",
            "Build a structured representation of a project: files with parse "
            "levels, modules, internal and external dependencies, components, cycles, entry "
            "points, API routes, tests, "
            "docs and static execution flows.",
            InspectArgs,
            InspectOut,
            _inspect,
            "partial",
            "compute",
            "Python, JSON, YAML, TOML fully parsed; TypeScript/JavaScript and Markdown "
            "partially parsed.",
        ),
        (
            ANALYZE_CODE,
            "Analyze Code",
            "Static findings, metrics and refactoring recommendations for a scope; "
            "optionally an implementation plan for an objective and targets (never executed).",
            AnalyzeArgs,
            AnalyzeOut,
            _analyze,
            "partial",
            "compute",
            "Rule-based findings; not a substitute for the project's linters.",
        ),
        (
            DIAGNOSE,
            "Diagnose",
            "Diagnose a traceback, compiler/linter output or reported defect: locate the code, "
            "rank root causes by evidence (confirmed_static or suspected; never reproduced), "
            "propose a correction and "
            "the tests that should verify it.",
            DiagnoseArgs,
            DiagnoseOut,
            _diagnose,
            "partial",
            "compute",
            "Rule-based root causes for common Python/JS/TS error kinds.",
        ),
        (
            PROPOSE_PATCH,
            "Propose Patch",
            "Build a patch proposal bound to the sha256 of every target: changes with "
            "reasons, diff, syntax and static delta, regressions and a verification plan. "
            "Nothing is written.",
            ProposeArgs,
            PatchOut,
            _propose,
            "implemented",
            "compute",
            "",
        ),
        (
            VALIDATE_PATCH,
            "Validate Patch",
            "Re-check a patch against the current files: stale if any target "
            "changed, otherwise re-apply in memory and re-check syntax and static findings.",
            ValidateArgs,
            ValidateOut,
            _validate,
            "implemented",
            "none",
            "",
        ),
        (
            VERIFY,
            "Verify Code",
            "Verification report: syntax, static analysis, type-check and lint (not run; "
            "commands listed), test discovery and planning, dependency and patch consistency.",
            VerifyArgs,
            VerifyOut,
            _verify,
            "partial",
            "compute",
            "Project tooling and tests are not executed in V0.",
        ),
    ]
    tools = []
    for tid, name, desc, a_model, o_model, handler, status, side, note in defs:
        d = define(
            id=tid,
            name=name,
            description=desc,
            input_model=a_model,
            output_model=o_model,
            status=status,
            side_effect=side,
            note=note,
            documentation=desc + _DOC,
            limits=Limits(max_input_bytes=200_000, max_output_bytes=400_000),
            **common,
        )
        tools.append(Tool(d, a_model, o_model, handler, _read_scope(tid), _sources(""), _health))
    apply_def = define(
        id=APPLY_PATCH,
        name="Apply Patch",
        description="Write a validated patch to the workspace. User only, "
        "requires confirm=true; refused if any target changed since the proposal.",
        category="programming",
        input_model=ApplyArgs,
        output_model=ApplyOut,
        capabilities=("fs.read", CAPABILITY, "fs.write"),
        risk=1,
        side_effect="local_write",
        status="implemented",
        timeout_s=60.0,
        idempotent=False,
        documentation="Input: patch_id and confirm=true. Each target is written atomically with "
        "the recorded "
        "original sha256 as the expected content (no lost updates). The result is never "
        "'verified': tests must "
        "be run in the project's environment. Agents cannot use this tool.",
    )
    tools.append(
        Tool(apply_def, ApplyArgs, ApplyOut, _apply, _apply_scope, _sources("#apply"), _health)
    )
    return tools
