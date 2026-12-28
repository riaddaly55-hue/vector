"""Programming workflow tools: run a project's tests, use git in a workspace repository and
take a patch through plan -> approved execution -> verification -> rollback.

Guardian (every call goes through the ToolService):

* ``programming.git_status`` / ``git_diff`` / ``git_log`` and ``programming.workflow_plan``:
  ``fs.read`` on the directory and ``programming.analysis`` (R0, no approval);
* ``programming.run_tests``: ``fs.read``, ``fs.write`` and ``proc.exec`` on the project
  directory plus ``programming.analysis`` (R3, approval every time);
* ``programming.git_branch`` / ``git_commit`` / ``workflow_execute`` / ``workflow_rollback``:
  the same plus ``git.commit`` (R3, approval every time, user only).

``proc.exec`` is R3 and the ToolService never marks a request sandboxed, so Guardian's rule
``execution_requires_approval`` asks the owner every time, whoever proposes the call. The
writers (branch, commit, workflow execute and rollback) are refused for any proposer that is
not the user, like ``programming.apply_patch``.

The git *reads* run the system ``git`` binary (not project code) under the hardening in
``vector.devexec.git``; a repository whose configuration names programs git would run is
refused. Nothing is ever pushed or fetched (``protocol.allow=never``).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import posixpath
import sys
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from pydantic import Field

from vector.devexec import ExecError, ExecLimits, ExecResult
from vector.devexec import run as exec_run
from vector.devexec.git import GitRepo, Identity, valid_branch, valid_path
from vector.devexec.runner import resolve_program
from vector.persistence.models import ProgrammingRecordRow
from vector.programming import (
    GIT_BRANCH,
    GIT_COMMIT,
    GIT_DIFF,
    GIT_LOG,
    GIT_STATUS,
    RUN_TESTS,
    WORKFLOW_EXECUTE,
    WORKFLOW_PLAN,
    WORKFLOW_ROLLBACK,
    testing,
)
from vector.programming import analysis as prog_analysis
from vector.programming import workflow as wf
from vector.programming.model import Snapshot, SourceFile
from vector.programming.secrets import clean
from vector.tools.base import Args, Out, Tool, ToolContext, define
from vector.tools.models import Limits, ToolError
from vector.tools.programming import CAPABILITY, MAX_FILE, ProgrammingService, read_snapshot
from vector.tools.workspace import Workspace, sha256_bytes

MAX_TEST_TIMEOUT_S = 280  # a tool definition allows at most 300 s
MAX_WORKFLOW_TEST_TIMEOUT_S = 120  # two runs plus git inside one 300 s tool call
MAX_STORED_OUTPUT = 200_000
_RUNNING = [0]  # at most one project process at a time in this server
CONFIG_FILES = ("pytest.ini", "pyproject.toml", "setup.cfg", "tox.ini", "conftest.py")
Interpreter = Literal["auto", "vector", "project_venv"]


# ---- helpers ------------------------------------------------------------------------------


def _svc(ctx: ToolContext) -> ProgrammingService:
    svc: ProgrammingService | None = ctx.programming
    if svc is None or ctx.workspace is None:
        raise ToolError("unavailable", "the programming engine is not configured", status=503)
    return svc


def _health(ctx: ToolContext) -> tuple[str, list[str]]:
    if ctx.programming is None or ctx.workspace is None:
        return "unavailable", ["the programming engine or the workspace is not configured"]
    try:
        resolve_program("git")
    except ExecError:
        return "degraded", ["git is not installed: git tools and workflows will fail"]
    return "available", []


def _project(ws: Workspace, path: str) -> tuple[Path, str]:
    real = ws.resolve(path)
    if not real.is_dir():
        raise ToolError(
            "not_a_directory", "the path must be a directory in the workspace", status=422
        )
    return real, ws.relative(real)


def _x(exc: ExecError) -> ToolError:
    status = 422 if exc.code.startswith(("invalid", "argument", "command")) else 409
    if exc.code in ("program_not_found", "not_a_repository"):
        status = 422
    return ToolError(exc.code, str(exc), status=status)


def _require_user(actor: str, what: str) -> None:
    if not actor.startswith("user:"):
        raise ToolError("forbidden", f"only the user can {what}", status=403)


def _config_snapshot(ws: Workspace, rel: str) -> Snapshot:
    snap = Snapshot(root=rel)
    for name in CONFIG_FILES:
        p = name if rel == "." else posixpath.join(rel, name)
        try:
            data, _st, _ = ws.read_bytes(p, MAX_FILE)
        except ToolError:
            continue
        try:
            text: str | None = data.decode("utf-8")
        except UnicodeDecodeError:
            text = None
        snap.files[name] = SourceFile(name, sha256_bytes(data), len(data), text)
    return snap


def _interpreter(real: Path, choice: str) -> str:
    if choice in ("auto", "project_venv"):
        cand = real / ".venv" / "bin" / "python"
        if cand.exists() and os.access(cand, os.X_OK):
            return str(cand)  # not resolved: a venv interpreter finds its venv by its path
        if choice == "project_venv":
            raise ToolError("no_project_venv", "the project has no .venv/bin/python", status=422)
    return sys.executable


def build_command(
    spec: dict[str, Any], real: Path, config: Snapshot, interpreter: str
) -> tuple[list[str], ExecLimits, dict[str, str]]:
    """The fixed argv for an allowlisted runner, its limits and extra environment."""
    runner, args = spec["runner"], testing.check_args(list(spec.get("args", [])))
    extra: dict[str, str] = {}
    if runner in ("pytest", "unittest"):
        py = _interpreter(real, interpreter)
        if runner == "pytest":
            argv = [
                py, "-m", "pytest", "-q", "-rA", "--tb=native", "-p", "no:cacheprovider",
                "--color=no", f"--rootdir={real}", f"--confcutdir={real}",
            ]  # fmt: skip
            if not testing.pytest_configured(config):
                argv += ["-c", os.devnull]  # never pick up a configuration above the project
            argv += args
        else:
            argv = [py, "-m", "unittest"]
            argv += (
                ["discover", "-v", *args[1:]]
                if not args or args[0] == "discover"
                else ["-v", *args]
            )
        return argv, ExecLimits(memory_mb=2048), extra
    if runner == "npm":
        argv = [resolve_program("npm"), "test", *args]
        extra = {
            "npm_config_update_notifier": "false",
            "npm_config_fund": "false",
            "npm_config_audit": "false",
            "npm_config_offline": "true",
        }
        # V8 reserves large address ranges: limit the data segment instead of the address space
        return argv, ExecLimits(memory_mb=None, data_mb=4096), extra
    if runner == "go":
        argv = [resolve_program("go"), "test", "-v", *(args or ["./..."])]
        extra = {
            "GOPROXY": "off",
            "GOTOOLCHAIN": "local",
            "GOTELEMETRY": "off",
            "GOFLAGS": "-mod=readonly",
        }
        return argv, ExecLimits(memory_mb=None, data_mb=4096), extra
    raise ToolError("command_not_allowed", f"unknown runner {runner!r}", status=422)


async def run_project_tests(
    svc: ProgrammingService,
    ws: Workspace,
    path: str,
    *,
    command: list[str] | None,
    interpreter: str,
    timeout_s: float,
    max_output_bytes: int,
    actor: str,
    execution_id: str | None,
    cancel: asyncio.Event | None,
    parent_id: str | None = None,
    spec: dict[str, Any] | None = None,
) -> ProgrammingRecordRow:
    """Run the project's tests once (the caller holds the Guardian approval) and store a
    ``test_run`` record."""
    real, rel = _project(ws, path)
    if spec is None:
        if command:
            try:
                spec = testing.from_command(command)
            except testing.CommandError as exc:
                raise ToolError(exc.code, str(exc), status=422) from exc
        else:
            snap = await asyncio.to_thread(read_snapshot, ws, rel, max_files=svc.max_files)
            found = testing.detect(snap)
            if not found:
                raise ToolError(
                    "no_test_command",
                    "no test runner was detected; give an explicit command",
                    status=422,
                )
            spec = found[0]
    try:
        argv, base, extra = build_command(spec, real, _config_snapshot(ws, rel), interpreter)
    except testing.CommandError as exc:
        raise ToolError(exc.code, str(exc), status=422) from exc
    except ExecError as exc:
        raise _x(exc) from exc
    limits = ExecLimits(
        timeout_s=timeout_s,
        max_output_bytes=max_output_bytes,
        kill_after_output_bytes=max(max_output_bytes * 16, 1_000_000),
        cpu_s=int(timeout_s) + 5,
        memory_mb=base.memory_mb,
        data_mb=base.data_mb,
        isolate_network=True,
    )
    if _RUNNING[0] >= 1:
        raise ToolError("busy", "another project process is running; try again", status=429)
    _RUNNING[0] += 1
    try:
        from vector.devexec.runner import scrubbed_env

        env = scrubbed_env("/nonexistent", path_dirs=[os.path.dirname(argv[0])], extra=extra)
        res: ExecResult = await exec_run(argv, cwd=real, limits=limits, env=env, cancel=cancel)
    except ExecError as exc:
        raise _x(exc) from exc
    finally:
        _RUNNING[0] -= 1
    parsed = testing.parse(
        spec["runner"], res.output, res.exit_code if res.status == "completed" else None, str(real)
    )
    output = clean(res.output)
    record = {
        "schema_version": testing.TEST_RUN_SCHEMA,
        "root": rel,
        "command": spec,
        "command_text": wf.command_text(spec),
        "argv": [a.replace(str(real), "<project>") for a in argv],
        "execution": {**res.as_dict(), "cwd": rel, "argv": None},
        "result": parsed,
        "output": output[-MAX_STORED_OUTPUT:],
        "output_stored_truncated": len(output) > MAX_STORED_OUTPUT or res.truncated,
        "network": res.enforced.get("network", "unknown"),
        "statement": wf.STATEMENT
        + (
            " The network was NOT isolated for this run."
            if res.enforced.get("network") != "isolated"
            else ""
        ),
    }
    digest = hashlib.sha256(json.dumps([rel, argv], sort_keys=True).encode()).hexdigest()
    status = parsed["outcome"] if res.status == "completed" else res.status
    return svc._save(
        kind="test_run",
        name=f"tests of {rel}: {wf.command_text(spec)}"[:200],
        status=status,
        root=rel,
        digest=digest,
        record=record,
        actor=actor,
        execution_id=execution_id,
        parent_id=parent_id,
    )


async def open_repo(ws: Workspace, real: Path) -> GitRepo:
    try:
        repo = GitRepo(real, confine=ws.root)
        await repo.open()
    except ExecError as exc:
        raise _x(exc) from exc
    return repo


def _repo_path(repo: GitRepo, real_root: Path, rel_in_root: str) -> str:
    assert repo.toplevel is not None
    full = Path(os.path.normpath(real_root / rel_in_root))
    if not full.is_relative_to(repo.toplevel):
        raise ToolError(
            "outside_repository", f"{rel_in_root} is outside the repository", status=422
        )
    return valid_path(full.relative_to(repo.toplevel).as_posix())


def _update(
    svc: ProgrammingService, row: ProgrammingRecordRow, record: dict[str, Any], status: str
) -> ProgrammingRecordRow:
    if row.kind == "workflow":
        record = {**record, "status": status}
    new = row.model_copy(update={"record": record, "status": status, "updated_at": svc._clock()})
    with svc.store.transaction() as uow:
        uow.programming.update_record(new)
    return new


def _run_brief(row: ProgrammingRecordRow) -> dict[str, Any]:
    r = row.record
    return {
        "record_id": row.id,
        "status": row.status,
        "command": r["command_text"],
        "outcome": r["result"]["outcome"],
        "parsed": r["result"]["parsed"],
        "counts": r["result"]["counts"],
        "tests": r["result"]["tests"],
        "failures": [
            {k: f.get(k) for k in ("id", "outcome", "path", "line", "error_type", "message")}
            for f in r["result"]["failures"][:30]
        ],
        "exit_code": r["execution"]["exit_code"],
        "run_status": r["execution"]["status"],
        "duration_ms": r["execution"]["duration_ms"],
        "network": r["network"],
    }


# ---- schemas --------------------------------------------------------------------------------

_PATH = Field(
    default=".", min_length=1, max_length=1024, description="workspace-relative directory"
)
_ARGV = Field(default=None, max_length=30, description="explicit allowlisted test command argv")


class RunTestsArgs(Args):
    path: str = _PATH
    command: list[str] | None = _ARGV
    interpreter: Interpreter = "auto"
    timeout_s: float = Field(default=120.0, gt=0, le=MAX_TEST_TIMEOUT_S)
    max_output_kb: int = Field(default=1024, ge=4, le=4096)


class RunTestsOut(Out):
    record_id: str
    root: str
    status: str
    command: str
    outcome: str
    parsed: bool
    counts: dict[str, int]
    tests: dict[str, str]
    failures: list[dict[str, Any]]
    exit_code: int | None
    run_status: str
    duration_ms: int
    network: str
    truncated: bool
    error_text: str
    statement: str
    text: str


class GitPathArgs(Args):
    path: str = _PATH


class GitStatusOut(Out):
    root: str
    branch: str | None
    sha: str | None
    clean: bool
    changed_tracked: int
    untracked: int
    entries: list[dict[str, Any]]
    text: str


class GitDiffArgs(Args):
    path: str = _PATH
    base: str | None = Field(default=None, max_length=100)
    staged: bool = False
    paths: list[str] = Field(default_factory=list, max_length=50)


class GitDiffOut(Out):
    root: str
    files: list[dict[str, Any]]
    diff: str
    truncated: bool
    text: str


class GitLogArgs(Args):
    path: str = _PATH
    limit: int = Field(default=20, ge=1, le=200)
    ref: str | None = Field(default=None, max_length=100)


class GitLogOut(Out):
    root: str
    commits: list[dict[str, str]]
    text: str


class GitBranchArgs(Args):
    path: str = _PATH
    name: str = Field(min_length=1, max_length=100)
    confirm: Literal[True]


class GitBranchOut(Out):
    root: str
    branch: str | None
    sha: str | None
    text: str


class GitCommitArgs(Args):
    patch_id: str = Field(max_length=64)
    message: str | None = Field(default=None, max_length=5000)
    branch: str | None = Field(default=None, max_length=100)
    author_name: str = Field(default="VECTOR", min_length=1, max_length=100)
    author_email: str = Field(default="vector@localhost", min_length=3, max_length=200)
    confirm: Literal[True]


class GitCommitOut(Out):
    record_id: str
    patch_id: str
    branch: str | None
    commit: str | None
    files: list[str]
    pushed: Literal[False] = False
    text: str


class PlanArgs(Args):
    path: str | None = Field(default=None, max_length=1024)
    patch_id: str | None = Field(default=None, max_length=64)
    diagnosis_id: str | None = Field(default=None, max_length=64)
    hypothesis_id: str | None = Field(default=None, max_length=8)
    command: list[str] | None = _ARGV
    interpreter: Interpreter = "auto"
    branch: str | None = Field(default=None, max_length=100)
    commit_message: str | None = Field(default=None, max_length=5000)
    author_name: str = Field(default="VECTOR", min_length=1, max_length=100)
    author_email: str = Field(default="vector@localhost", min_length=3, max_length=200)
    timeout_s: float = Field(default=90.0, gt=0, le=MAX_WORKFLOW_TEST_TIMEOUT_S)


class WorkflowArgs(Args):
    workflow_id: str = Field(max_length=64)
    confirm: Literal[True]


class WorkflowOut(Out):
    workflow_id: str
    status: str
    patch_id: str
    root: str
    plan: dict[str, Any]
    git: dict[str, Any]
    tests: dict[str, Any]
    comparison: dict[str, Any] | None
    statement: str
    text: str


# ---- handlers -----------------------------------------------------------------------------


async def _run_tests(a: RunTestsArgs, ctx: ToolContext) -> RunTestsOut:
    svc = _svc(ctx)
    row = await run_project_tests(
        svc,
        ctx.workspace,
        a.path,
        command=list(a.command) if a.command else None,
        interpreter=a.interpreter,
        timeout_s=a.timeout_s,
        max_output_bytes=a.max_output_kb * 1024,
        actor=ctx.actor,
        execution_id=ctx.execution_id or None,
        cancel=ctx.cancel,
    )
    b = _run_brief(row)
    c = b["counts"]
    return RunTestsOut(
        **b,
        root=row.root,
        truncated=bool(row.record["output_stored_truncated"]),
        error_text=testing.error_text(row.record["result"]),
        statement=row.record["statement"],
        text=(
            f"Tests ({b['command']}) in {row.root}: {b['outcome']} - {c['passed']} passed, "
            f"{c['failed']} failed, {c['errors']} errors, {c['skipped']} skipped "
            f"[run {b['run_status']}, exit {b['exit_code']}, network {b['network']}]. "
            + "; ".join(
                f"{f['id']} at {f['path']}:{f['line']}: {f['error_type']}"
                for f in b["failures"][:5]
            )
        )[:3000],
    )


async def _git_status(a: GitPathArgs, ctx: ToolContext) -> GitStatusOut:
    real, rel = _project(ctx.workspace, a.path)
    repo = await open_repo(ctx.workspace, real)
    try:
        st = await repo.status()
    except ExecError as exc:
        raise _x(exc) from exc
    return GitStatusOut(
        root=rel,
        branch=st["branch"],
        sha=st["sha"],
        clean=st["clean"],
        changed_tracked=st["changed_tracked"],
        untracked=st["untracked"],
        entries=st["entries"][:200],
        text=f"{rel}: branch {st['branch']} @ {(st['sha'] or '')[:12]}; "
        f"{st['changed_tracked']} changed tracked file(s), {st['untracked']} untracked",
    )


async def _git_diff(a: GitDiffArgs, ctx: ToolContext) -> GitDiffOut:
    real, rel = _project(ctx.workspace, a.path)
    repo = await open_repo(ctx.workspace, real)
    try:
        d = await repo.diff(base=a.base, staged=a.staged, paths=list(a.paths))
    except ExecError as exc:
        raise _x(exc) from exc
    diff = clean(d["diff"])
    return GitDiffOut(
        root=rel,
        files=d["files"],
        diff=diff[:200_000],
        truncated=d["truncated"] or len(diff) > 200_000,
        text=f"diff in {rel}: {len(d['files'])} file(s): "
        + ", ".join(f"{f['path']} +{f['added']}/-{f['removed']}" for f in d["files"][:20]),
    )


async def _git_log(a: GitLogArgs, ctx: ToolContext) -> GitLogOut:
    real, rel = _project(ctx.workspace, a.path)
    repo = await open_repo(ctx.workspace, real)
    try:
        commits = await repo.log(limit=a.limit, ref=a.ref)
    except ExecError as exc:
        raise _x(exc) from exc
    return GitLogOut(
        root=rel,
        commits=commits,
        text="\n".join(f"{c['sha'][:12]} {c['subject']}" for c in commits[:50]),
    )


async def _git_branch(a: GitBranchArgs, ctx: ToolContext) -> GitBranchOut:
    _require_user(ctx.actor, "create branches")
    real, rel = _project(ctx.workspace, a.path)
    repo = await open_repo(ctx.workspace, real)
    try:
        head = await repo.head()
        if not head["sha"]:
            raise ToolError("no_commit", "the repository has no commit to branch from", status=409)
        h = await repo.create_branch(a.name, head["sha"])
    except ExecError as exc:
        raise _x(exc) from exc
    return GitBranchOut(
        root=rel, branch=h["branch"], sha=h["sha"], text=f"created and switched to {h['branch']}"
    )


async def _git_commit(a: GitCommitArgs, ctx: ToolContext) -> GitCommitOut:
    _require_user(ctx.actor, "commit")
    svc = _svc(ctx)
    ws: Workspace = ctx.workspace
    prow = svc.require(a.patch_id, "patch")
    if prow.status != "applied":
        raise ToolError("not_applied", "only an applied patch can be committed", status=409)
    v = await svc.validate_patch(ws, a.patch_id, actor=ctx.actor)
    if v["status"] != "applied_intact":
        raise ToolError(
            "changed_since_apply",
            "the patched files changed after the patch was applied; nothing was committed",
            status=409,
        )
    real, rel = _project(ws, prow.root)
    repo = await open_repo(ws, real)
    files = [_repo_path(repo, real, t["path"]) for t in prow.record["target_files"]]
    message = a.message or f"{prow.record['issue'][:200]}\n\nPatch {prow.id} applied by VECTOR."
    try:
        if a.branch:
            head = await repo.head()
            if head["branch"] != a.branch:
                await repo.create_branch(a.branch, head["sha"] or "")
        h = await repo.commit(files, message, Identity(a.author_name, a.author_email))
    except ExecError as exc:
        raise _x(exc) from exc
    row = svc._save(
        kind="git_commit",
        name=f"commit {str(h['sha'])[:12]} on {h['branch']}",
        status="committed",
        root=rel,
        digest=str(h["sha"]),
        record={
            "schema_version": "programming.git_commit.v1",
            "patch_id": prow.id,
            "branch": h["branch"],
            "commit": h["sha"],
            "files": files,
            "author": {"name": a.author_name, "email": a.author_email},
            "pushed": False,
        },
        actor=ctx.actor,
        execution_id=ctx.execution_id or None,
        parent_id=prow.id,
    )
    return GitCommitOut(
        record_id=row.id,
        patch_id=prow.id,
        branch=h["branch"],
        commit=h["sha"],
        files=files,
        text=f"committed {', '.join(files)} as {str(h['sha'])[:12]} on {h['branch']} (not pushed)",
    )


def _workflow_out(row: ProgrammingRecordRow) -> WorkflowOut:
    r = row.record
    return WorkflowOut(
        workflow_id=row.id,
        status=row.status,
        patch_id=r["patch_id"],
        root=row.root,
        plan=r["plan"],
        git=r["git"],
        tests=r["tests"],
        comparison=r.get("comparison"),
        statement=r["statement"],
        text=wf.summary({**r, "status": row.status})[:3000],
    )


async def _plan(a: PlanArgs, ctx: ToolContext) -> WorkflowOut:
    svc = _svc(ctx)
    ws: Workspace = ctx.workspace
    if a.patch_id:
        prow = svc.require(a.patch_id, "patch")
    elif a.diagnosis_id:
        diag = svc.require(a.diagnosis_id, "diagnosis")
        prow = await svc.propose_patch(
            ws,
            diag.root,
            None,
            diagnosis_id=a.diagnosis_id,
            hypothesis_id=a.hypothesis_id,
            actor=ctx.actor,
            execution_id=ctx.execution_id or None,
        )
    else:
        raise ToolError("invalid_arguments", "give patch_id or diagnosis_id", status=422)
    if a.path is not None and ws.resolve(a.path) != ws.resolve(prow.root):
        raise ToolError("path_mismatch", "the patch belongs to another directory", status=422)
    real, rel = _project(ws, prow.root)
    validation = (
        {"status": "applied"}
        if prow.status == "applied"
        else await svc.validate_patch(ws, prow.id, actor=ctx.actor)
    )
    snap, model = await asyncio.to_thread(svc._model, ws, rel)
    candidates = testing.detect(snap)
    spec: dict[str, Any] | None = None
    if a.command:
        try:
            spec = testing.from_command(list(a.command))
        except testing.CommandError as exc:
            raise ToolError(exc.code, str(exc), status=422) from exc
    elif candidates:
        spec = candidates[0]
    targets = [t["path"] for t in prow.record["target_files"]]
    change_plan = prog_analysis.plan_change(model, snap, prow.record["issue"], targets)
    wid = str(uuid.uuid4())
    branch = valid_branch(a.branch) if a.branch else wf.branch_name(prow.record["issue"], wid)
    git: dict[str, Any] | None = None
    git_error: dict[str, str] | None = None
    try:
        repo = await open_repo(ws, real)
        st = await repo.status()
        git = {k: st[k] for k in ("branch", "sha", "clean", "changed_tracked", "untracked")}
        if await repo.branch_exists(branch):
            git_error = {"code": "branch_exists", "message": f"branch {branch} already exists"}
    except ToolError as exc:
        git_error = {"code": exc.code, "message": exc.message}
    plan = wf.build_plan(
        patch=prow.record,
        patch_status=prow.status,
        validation=validation,
        test_spec=spec,
        candidates=candidates,
        git=git,
        git_error=git_error,
        branch=branch,
        change_plan=change_plan,
    )
    record = {
        "schema_version": wf.WORKFLOW_SCHEMA,
        "workflow_id": wid,
        "issue": prow.record["issue"],
        "patch_id": prow.id,
        "diagnosis_id": prow.record.get("diagnosis_id"),
        "plan": plan,
        "git": {
            "base_branch": (git or {}).get("branch"),
            "base_sha": (git or {}).get("sha"),
            "branch": branch,
            "created": False,
            "commit": None,
        },
        "tests": {},
        "comparison": None,
        "settings": {
            "interpreter": a.interpreter,
            "timeout_s": a.timeout_s,
            "commit_message": a.commit_message,
            "author": {"name": a.author_name, "email": a.author_email},
        },
        "status": "planned" if plan["ready"] else "blocked",
        "events": [{"at": svc._clock().isoformat(), "event": "planned", "by": ctx.actor}],
        "statement": "A plan: nothing has been run or written. Executing it needs the user's "
        "approval (it runs the project's tests and git).",
    }
    row = svc._save(
        kind="workflow",
        name=f"workflow: {prow.record['issue'][:150]}",
        status="planned" if plan["ready"] else "blocked",
        root=rel,
        digest=prow.snapshot_digest,
        record=record,
        actor=ctx.actor,
        execution_id=ctx.execution_id or None,
        parent_id=prow.id,
        record_id=wid,
    )
    return _workflow_out(row)


def _event(svc: ProgrammingService, rec: dict[str, Any], event: str, **detail: Any) -> None:
    rec["events"] = [
        *rec.get("events", [])[-40:],
        {"at": svc._clock().isoformat(), "event": event, **detail},
    ]


async def _execute(a: WorkflowArgs, ctx: ToolContext) -> WorkflowOut:
    _require_user(ctx.actor, "execute a workflow")
    svc = _svc(ctx)
    ws: Workspace = ctx.workspace
    row = svc.require(a.workflow_id, "workflow")
    if row.status != "planned":
        raise ToolError("invalid_state", f"the workflow is {row.status}", status=409)
    rec = dict(row.record)
    plan, git, settings = rec["plan"], dict(rec["git"]), rec["settings"]
    _event(svc, rec, "started", by=ctx.actor, execution_id=ctx.execution_id)
    row = _update(svc, row, rec, "running")
    real, rel = _project(ws, row.root)
    applied = False
    stage = "preflight"
    try:
        repo = await open_repo(ws, real)
        st = await repo.status()
        if st["sha"] != git["base_sha"] or st["branch"] != git["base_branch"]:
            raise ToolError(
                "stale_plan",
                "the repository moved since the plan (different branch or commit); plan again",
                status=409,
            )
        if not st["clean"]:
            raise ToolError(
                "dirty_repository", "tracked files have uncommitted changes", status=409
            )
        stage = "baseline_tests"
        run_kw: dict[str, Any] = {
            "command": None,
            "interpreter": settings["interpreter"],
            "timeout_s": float(settings["timeout_s"]),
            "max_output_bytes": 1_000_000,
            "actor": ctx.actor,
            "execution_id": ctx.execution_id or None,
            "cancel": ctx.cancel,
            "parent_id": row.id,
            "spec": plan["test_command"],
        }
        before = await run_project_tests(svc, ws, rel, **run_kw)
        rec["tests"] = {"before": _run_brief(before)}
        _event(svc, rec, "baseline_tests", record_id=before.id, outcome=before.status)
        stage = "branch"
        await repo.create_branch(git["branch"], git["base_sha"])
        git["created"] = True
        rec["git"] = git
        _event(svc, rec, "branch_created", branch=git["branch"])
        stage = "apply"
        try:
            await svc.apply_patch(ws, rec["patch_id"], actor=ctx.actor)
        except ToolError:
            await repo.switch(git["base_branch"])
            await repo.delete_merged_branch(git["branch"])
            git["created"] = False
            rec["git"] = git
            raise
        applied = True
        _event(svc, rec, "patch_applied", patch_id=rec["patch_id"])
        stage = "tests"
        after = await run_project_tests(svc, ws, rel, **run_kw)
        rec["tests"]["after"] = _run_brief(after)
        _event(svc, rec, "tests", record_id=after.id, outcome=after.status)
        cmp_ = testing.compare(before.record["result"], after.record["result"])
        rec["comparison"] = cmp_
        verdict = wf.VERDICTS[cmp_["status"]]
        stage = "commit"
        files = [_repo_path(repo, real, t) for t in plan["targets"]]
        message = settings.get("commit_message") or (
            f"{rec['issue'][:200]}\n\nApplied by VECTOR workflow {row.id} (patch "
            f"{rec['patch_id']}).\nTests ({plan['test_command_text']}): {cmp_['status']}; "
            f"fixed {len(cmp_['fixed'])}, broken {len(cmp_['broken'])}, still failing "
            f"{len(cmp_['still_failing'])}."
        )
        h = await repo.commit(
            files, message, Identity(settings["author"]["name"], settings["author"]["email"])
        )
        git["commit"] = h["sha"]
        rec["git"] = git
        _event(svc, rec, "committed", commit=h["sha"], branch=h["branch"])
        rec["statement"] = wf.STATEMENT
        nets = {before.record["network"], after.record["network"]}
        if nets != {"isolated"}:
            rec["statement"] += " The network was NOT isolated for at least one run."
        prow = svc.require(rec["patch_id"], "patch")
        prec = dict(prow.record)
        prec["workflow"] = {"workflow_id": row.id, "verdict": verdict, "commit": h["sha"]}
        prec["verification_status"] = f"tests_{verdict}"
        _update(svc, prow, prec, prow.status)
        row = _update(svc, row, rec, verdict)
    except asyncio.CancelledError:
        # stopped from outside: say where, so that the record does not stay "running"
        rec["error"] = {"code": "cancelled", "message": "the workflow was stopped", "stage": stage}
        if (applied or stage == "apply") and not git.get("commit"):
            rec["error"]["uncommitted"] = "the patch may be on the work branch, not committed"
        rec["git"] = git
        _event(svc, rec, "failed", stage=stage, code="cancelled")
        _update(svc, row, rec, "failed")
        raise
    except (ToolError, ExecError) as exc:
        err = exc if isinstance(exc, ToolError) else _x(exc)
        rec["error"] = {"code": err.code, "message": err.message, "stage": stage}
        if applied and not git.get("commit"):
            # keep the base branch clean: record the partial state on the work branch
            try:
                files = [_repo_path(repo, real, t) for t in plan["targets"]]
                h = await repo.commit(
                    files,
                    f"WIP (failed workflow {row.id}): {rec['issue'][:150]}",
                    Identity(settings["author"]["name"], settings["author"]["email"]),
                )
                git["commit"] = h["sha"]
            except (ToolError, ExecError):
                rec["error"]["uncommitted"] = "the applied patch is not committed on the branch"
        rec["git"] = git
        _event(svc, rec, "failed", stage=stage, code=err.code)
        row = _update(svc, row, rec, "failed")
    return _workflow_out(row)


async def _rollback(a: WorkflowArgs, ctx: ToolContext) -> WorkflowOut:
    _require_user(ctx.actor, "roll back a workflow")
    svc = _svc(ctx)
    ws: Workspace = ctx.workspace
    row = svc.require(a.workflow_id, "workflow")
    rec = dict(row.record)
    git = rec["git"]
    if row.status == "rolled_back":
        raise ToolError("invalid_state", "the workflow was already rolled back", status=409)
    if not git.get("created"):
        raise ToolError("nothing_to_roll_back", "no work branch was created", status=409)
    real, _rel = _project(ws, row.root)
    try:
        repo = await open_repo(ws, real)
        st = await repo.status()
        if not st["clean"]:
            raise ToolError(
                "dirty_repository",
                "tracked files have uncommitted changes; commit or discard them first",
                status=409,
            )
        if st["branch"] != git["base_branch"]:
            await repo.switch(git["base_branch"])
        head = await repo.head()
    except ExecError as exc:
        raise _x(exc) from exc
    rec["rollback"] = {
        "branch": head["branch"],
        "sha": head["sha"],
        "base_unchanged": head["sha"] == git["base_sha"],
        "work_branch_kept": git["branch"],
        "by": ctx.actor,
        "at": svc._clock().isoformat(),
    }
    _event(svc, rec, "rolled_back", branch=head["branch"])
    prow = svc.get(rec["patch_id"])
    if prow is not None and prow.status == "applied":
        prec = dict(prow.record)
        prec.update(
            applied=False,
            rolled_back_by_workflow=row.id,
            statement="Rolled back: the files are back at the workflow's base commit; the "
            "change remains on branch " + git["branch"] + ".",
        )
        _update(svc, prow, prec, "rolled_back")
    row = _update(svc, row, rec, "rolled_back")
    return _workflow_out(row)


# ---- Guardian scopes ------------------------------------------------------------------------


def _read_scope(tool_id: str) -> Callable[[Any, ToolContext], list[tuple[str, str | None]]]:
    def scopes(a: Any, ctx: ToolContext) -> list[tuple[str, str | None]]:
        ws: Workspace | None = ctx.workspace
        if ws is None:
            raise ToolError("unavailable", "no workspace configured", status=503)
        if isinstance(a, PlanArgs):
            svc = _svc(ctx)
            if a.patch_id:
                path = svc.require(a.patch_id, "patch").root
            elif a.diagnosis_id:
                path = svc.require(a.diagnosis_id, "diagnosis").root
            else:
                raise ToolError("invalid_arguments", "give patch_id or diagnosis_id", status=422)
        else:
            path = a.path
        return [("fs.read", str(ws.resolve(path))), (CAPABILITY, tool_id)]

    return scopes


def _exec_caps(real: Path, tool_id: str, *, git: bool) -> list[tuple[str, str | None]]:
    out: list[tuple[str, str | None]] = [
        ("fs.read", str(real)),
        (CAPABILITY, tool_id),
        ("fs.write", str(real)),
    ]
    if git:
        out.append(("git.commit", str(real)))
    out.append(("proc.exec", str(real)))
    return out


def _run_scope(a: RunTestsArgs, ctx: ToolContext) -> list[tuple[str, str | None]]:
    ws: Workspace = ctx.workspace
    if a.command:  # an explicit command outside the allowlist is refused before approval
        try:
            testing.from_command(list(a.command))
        except testing.CommandError as exc:
            raise ToolError(exc.code, str(exc), status=422) from exc
    return _exec_caps(ws.resolve(a.path), RUN_TESTS, git=False)


def _branch_scope(a: GitBranchArgs, ctx: ToolContext) -> list[tuple[str, str | None]]:
    return _exec_caps(ctx.workspace.resolve(a.path), GIT_BRANCH, git=True)


def _commit_scope(a: GitCommitArgs, ctx: ToolContext) -> list[tuple[str, str | None]]:
    row = _svc(ctx).require(a.patch_id, "patch")
    return _exec_caps(ctx.workspace.resolve(row.root), GIT_COMMIT, git=True)


def _workflow_scope(tool_id: str) -> Callable[[Any, ToolContext], list[tuple[str, str | None]]]:
    def scopes(a: WorkflowArgs, ctx: ToolContext) -> list[tuple[str, str | None]]:
        ws: Workspace = ctx.workspace
        row = _svc(ctx).require(a.workflow_id, "workflow")
        # fs.write on the project directory covers every patch target inside it (each
        # target is re-validated against the workspace confinement when it is written)
        return _exec_caps(ws.resolve(row.root), tool_id, git=True)

    return scopes


def _sources(a: Any, out: Any) -> tuple[str, str, str | None, list[str]]:
    rid = (
        getattr(out, "record_id", None)
        or getattr(out, "workflow_id", None)
        or getattr(out, "root", "")
    )
    return ("tool", f"programming:{rid}", None, [getattr(out, "text", "")])


# ---- definitions ----------------------------------------------------------------------------

_EXEC_DOC = (
    " Runs a process: needs proc.exec (R3), so Guardian asks the owner every time. Fixed argv "
    "(no shell), working directory confined to the workspace, scrubbed environment (no "
    "secrets or proxy credentials), wall-clock timeout, output cap, CPU/memory/file-size "
    "rlimits; no network where the kernel allows a network namespace (best-effort: the "
    "result says whether it was isolated). Not a file-system sandbox."
)


def programming_workflow_tools() -> list[Tool]:
    lim = Limits(max_input_bytes=50_000, max_output_bytes=600_000)
    reads: list[tuple[str, str, str, type[Args], type[Out], Any]] = [
        (
            GIT_STATUS,
            "Git Status",
            "Branch, HEAD and changed files of the repository containing a workspace directory.",
            GitPathArgs,
            GitStatusOut,
            _git_status,
        ),
        (
            GIT_DIFF,
            "Git Diff",
            "Unified diff of the working tree (or index, or against a base) with per-file "
            "line counts; external diff drivers and textconv are disabled.",
            GitDiffArgs,
            GitDiffOut,
            _git_diff,
        ),
        (
            GIT_LOG,
            "Git Log",
            "Recent commits (sha, author, date, subject) of a branch or HEAD.",
            GitLogArgs,
            GitLogOut,
            _git_log,
        ),
        (
            WORKFLOW_PLAN,
            "Plan Development Workflow",
            "Plan taking a patch (or a diagnosis's mechanical fix) through baseline tests, a "
            "new branch, apply, tests, comparison, commit and optional rollback. Runs nothing "
            "but git status; reports blockers.",
            PlanArgs,
            WorkflowOut,
            _plan,
        ),
    ]
    tools: list[Tool] = []
    for tid, name, desc, am, om, handler in reads:
        d = define(
            id=tid,
            name=name,
            description=desc,
            category="programming",
            input_model=am,
            output_model=om,
            capabilities=("fs.read", CAPABILITY),
            risk=0,
            side_effect="none",
            status="implemented",
            timeout_s=120.0,
            limits=lim,
            idempotent=tid != WORKFLOW_PLAN,
            documentation=desc
            + " Read-only: runs the system git binary with repository configuration checked "
            "and hooks, fsmonitor, pagers, external drivers and all transports disabled.",
        )
        tools.append(Tool(d, am, om, handler, _read_scope(tid), _sources, _health))
    execs: list[tuple[str, str, str, type[Args], type[Out], Any, Any, bool]] = [
        (
            RUN_TESTS,
            "Run Tests",
            "Run the project's tests (detected pytest / unittest / npm test / go test, or an "
            "allowlisted explicit command) and parse counts, per-test outcomes and failures "
            "with file:line.",
            RunTestsArgs,
            RunTestsOut,
            _run_tests,
            _run_scope,
            False,
        ),
        (
            GIT_BRANCH,
            "Git Branch",
            "Create a branch at HEAD and switch to it. User only.",
            GitBranchArgs,
            GitBranchOut,
            _git_branch,
            _branch_scope,
            True,
        ),
        (
            GIT_COMMIT,
            "Git Commit Patch",
            "Commit exactly the files of an applied, intact patch (optionally on a new "
            "branch) with a configurable author (default VECTOR). Never pushes. User only.",
            GitCommitArgs,
            GitCommitOut,
            _git_commit,
            _commit_scope,
            True,
        ),
        (
            WORKFLOW_EXECUTE,
            "Execute Development Workflow",
            "Execute a planned workflow: baseline tests, work branch, apply the patch, tests, "
            "comparison (fixed/broken), commit on the branch, verification report. User only.",
            WorkflowArgs,
            WorkflowOut,
            _execute,
            _workflow_scope(WORKFLOW_EXECUTE),
            True,
        ),
        (
            WORKFLOW_ROLLBACK,
            "Roll Back Development Workflow",
            "Switch the repository back to the workflow's base branch (the work branch is "
            "kept). User only.",
            WorkflowArgs,
            WorkflowOut,
            _rollback,
            _workflow_scope(WORKFLOW_ROLLBACK),
            True,
        ),
    ]
    for tid, name, desc, am, om, handler, scope, uses_git in execs:
        caps = (
            "fs.read",
            CAPABILITY,
            "fs.write",
            *(("git.commit",) if uses_git else ()),
            "proc.exec",
        )
        d = define(
            id=tid,
            name=name,
            description=desc,
            category="programming",
            input_model=am,
            output_model=om,
            capabilities=caps,
            risk=3,
            side_effect="local_write",
            status="implemented",
            timeout_s=300.0,
            limits=lim,
            idempotent=False,
            documentation=(desc + _EXEC_DOC)[:4000],
        )
        tools.append(Tool(d, am, om, handler, scope, _sources, _health))
    return tools
