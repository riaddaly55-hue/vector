"""Programming workflow: tests and git executed for real, through Guardian.

A temporary git repository holds a small Python project with a failing test. The tests run
the real project with ``sys.executable -m pytest`` in a subprocess, real ``git`` commands, the
real ToolService/Guardian approval path and SQLite. Expected results are known in advance
(which test fails, where, and that the fix makes it pass) and checked independently with git
and the file system.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from tests.test_tools import make_env
from vector.devexec import ExecLimits
from vector.devexec import run as exec_run
from vector.devexec.git import GitError, valid_branch, valid_path
from vector.guardian.models import USER as OWNER
from vector.programming import WORKFLOW_EXEC_TOOL_IDS, WORKFLOW_READ_TOOL_IDS, testing
from vector.tools import ProgrammingService, ToolContext
from vector.tools.programming_workflow import programming_workflow_tools

CALC = "def total(items):\n    return sum(itemz)\n\n\ndef double(x):\n    return x * 2\n"
TEST_CALC = (
    "from calc import double, total\n\n\n"
    "def test_total():\n    assert total([1, 2]) == 3\n\n\n"
    "def test_double():\n    assert double(2) == 4\n"
)
SECRET = "vx-secret-0123456789abcdef"


def git(repo: Path, *args: str) -> str:
    out = subprocess.run(  # noqa: S603
        [  # noqa: S607
            "git",
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.invalid",
            "-c",
            "init.defaultBranch=main",
            *args,
        ],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
        env={"PATH": os.environ["PATH"], "HOME": str(repo), "GIT_CONFIG_NOSYSTEM": "1"},
    )
    return out.stdout


def make_project(root: Path, files: dict[str, str] | None = None) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    for p, t in (files or {"calc.py": CALC, "test_calc.py": TEST_CALC}).items():
        (root / p).parent.mkdir(parents=True, exist_ok=True)
        (root / p).write_text(t)
    git(root, "init", "-q")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "initial")
    return root


def wf_env(tmp: Path) -> tuple[Any, ProgrammingService]:
    e = make_env(tmp, extra=programming_workflow_tools())
    svc = ProgrammingService(e.db)
    e.svc.base = ToolContext(workspace=e.svc.base.workspace, programming=svc)
    return e, svc


def out(rec: Any) -> dict[str, Any]:
    assert rec.status == "completed", (rec.status, rec.error)
    o: dict[str, Any] = rec.result["output"]
    return o


USER = "user:owner"


# ---- Guardian ----------------------------------------------------------------------------


def test_tool_definitions_and_capabilities(tmp_path: Path) -> None:
    e, _ = wf_env(tmp_path)
    defs = {t.definition.id: t.definition for t in e.registry.list()}
    for tid in WORKFLOW_READ_TOOL_IDS:
        assert defs[tid].risk == 0 and "proc.exec" not in defs[tid].required_capabilities
    for tid in WORKFLOW_EXEC_TOOL_IDS:
        d = defs[tid]
        assert d.risk == 3 and "proc.exec" in d.required_capabilities
        assert d.input_schema["additionalProperties"] is False
    e.db.close()


def test_running_tests_always_needs_approval(tmp_path: Path) -> None:
    e, svc = wf_env(tmp_path)
    marker = tmp_path / "ran"
    make_project(
        e.ws / "proj",
        {
            "calc.py": CALC,
            "test_calc.py": TEST_CALC
            + f"\n\ndef test_marker():\n    open({str(marker)!r}, 'w').write('x')\n",
        },
    )
    # the user and an agent both get an approval request; nothing runs before it is granted
    for actor in (USER, "agent:programming"):
        rec = e.run("programming.run_tests", {"path": "proj"}, actor=actor)
        assert rec.status == "awaiting_approval", rec.error
        assert rec.decision["rule"] in ("execution_requires_approval", "tainted_execution")
        assert not marker.exists()
    denied = e.run("programming.run_tests", {"path": "proj"}, actor=USER)
    e.guardian.resolve(denied.approval_id, False, by=OWNER)
    r = asyncio.run(e.svc.execute_approved(denied.id, by=USER))
    assert r.status == "refused" and not marker.exists()
    # a command outside the allowlist is refused at validation, before any approval
    bad = e.run(
        "programming.run_tests", {"path": "proj", "command": ["bash", "-c", "id"]}, actor=USER
    )
    assert bad.status == "refused" and bad.error["code"] == "command_not_allowed"
    outside = e.run("programming.run_tests", {"path": "../"}, actor=USER)
    assert outside.status == "refused"
    # approved: the real tests run
    rec = e.run("programming.run_tests", {"path": "proj"}, actor=USER)
    o = out(e.approve(rec))
    assert marker.exists()
    assert o["outcome"] == "failed" and o["parsed"] is True
    assert o["counts"]["passed"] == 2 and o["counts"]["failed"] == 1
    assert o["tests"] == {
        "test_calc.py::test_total": "failed",
        "test_calc.py::test_double": "passed",
        "test_calc.py::test_marker": "passed",
    }
    [f] = o["failures"]
    assert (f["path"], f["line"], f["error_type"]) == ("calc.py", 2, "NameError")
    assert "Traceback (most recent call last)" in o["error_text"]
    assert o["network"] in ("isolated",) or o["network"].startswith("not_isolated")
    row = svc.require(o["record_id"], "test_run")
    assert row.record["execution"]["enforced"]["limits"]["RLIMIT_CPU"] > 0
    actions = [x.action for x in e.guardian.audit.recent(100)]
    assert "execute:programming.run_tests" in actions
    e.db.close()


# ---- the end-to-end workflow ----------------------------------------------------------------


def test_diagnose_fix_verify_commit_and_roll_back(tmp_path: Path) -> None:
    e, svc = wf_env(tmp_path)
    repo = make_project(e.ws / "proj")
    base_sha = git(repo, "rev-parse", "HEAD").strip()
    # read-only git tools run without approval
    st = out(e.run("programming.git_status", {"path": "proj"}))
    assert st["branch"] == "main" and st["sha"] == base_sha and st["clean"]
    log0 = out(e.run("programming.git_log", {"path": "proj"}))
    assert [c["subject"] for c in log0["commits"]] == ["initial"]
    # 1. run the tests (approved) and diagnose the failure from their real traceback
    run = out(e.approve(e.run("programming.run_tests", {"path": "proj"}, actor=USER)))
    assert run["outcome"] == "failed"
    diag = out(e.run("programming.diagnose", {"path": "proj", "error_text": run["error_text"]}))
    assert diag["status"] == "confirmed_static"
    assert diag["hypotheses"][0]["proposed_fix"]["mechanical"] is True
    # 2. plan from the diagnosis (proposes the patch; nothing written or run)
    plan = out(e.run("programming.workflow_plan", {"diagnosis_id": diag["record_id"]}))
    assert plan["status"] == "planned", plan["plan"]["blockers"]
    assert plan["plan"]["targets"] == ["calc.py"]
    assert plan["plan"]["test_command"]["runner"] == "pytest"
    assert [s["step"] for s in plan["plan"]["steps"]] == list(range(1, 10))
    assert (repo / "calc.py").read_text() == CALC
    wid = plan["workflow_id"]
    # 3. execution needs approval and the user; an agent cannot execute it
    agent = e.run("programming.workflow_execute", {"workflow_id": wid, "confirm": True})
    assert agent.status == "awaiting_approval"
    failed = e.approve(agent)
    assert failed.status == "failed" and failed.error["code"] == "forbidden"
    assert (repo / "calc.py").read_text() == CALC
    rec = e.run("programming.workflow_execute", {"workflow_id": wid, "confirm": True}, actor=USER)
    assert rec.status == "awaiting_approval" and (repo / "calc.py").read_text() == CALC
    res = out(e.approve(rec))
    # 4. verified: the failing test now passes and nothing broke
    assert res["status"] == "verified", res
    cmp_ = res["comparison"]
    assert cmp_["fixed"] == ["test_calc.py::test_total"] and cmp_["broken"] == []
    assert res["tests"]["before"]["counts"]["failed"] == 1
    assert res["tests"]["after"]["counts"] == {**res["tests"]["after"]["counts"], "failed": 0}
    assert res["tests"]["after"]["outcome"] == "passed"
    # 5. git: committed on the work branch by the VECTOR identity; base branch untouched
    branch = res["git"]["branch"]
    assert branch.startswith("vector/")
    assert git(repo, "rev-parse", "--abbrev-ref", "HEAD").strip() == branch
    assert "return sum(items)" in (repo / "calc.py").read_text()
    assert "itemz" in git(repo, "show", "main:calc.py")
    assert git(repo, "rev-parse", "main").strip() == base_sha
    author = git(repo, "log", "-1", "--format=%an <%ae>|%s|%P").strip()
    assert author.startswith("VECTOR <vector@localhost>|") and author.endswith(base_sha)
    assert git(repo, "diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD").split() == [
        "calc.py"
    ]
    assert git(repo, "status", "--porcelain", "--untracked-files=no") == ""
    log1 = out(e.run("programming.git_log", {"path": "proj", "limit": 5}))
    assert log1["commits"][0]["sha"] == res["git"]["commit"]
    diff = out(e.run("programming.git_diff", {"path": "proj", "base": base_sha}))
    assert diff["files"] == [{"path": "calc.py", "added": 1, "removed": 1}]
    assert "+    return sum(items)" in diff["diff"]
    patch_row = svc.require(res["patch_id"], "patch")
    assert patch_row.status == "applied" and patch_row.record["workflow"]["verdict"] == "verified"
    stored = svc.require(wid, "workflow")
    assert stored.status == "verified" and [x["event"] for x in stored.record["events"]] == [
        "planned",
        "started",
        "baseline_tests",
        "branch_created",
        "patch_applied",
        "tests",
        "committed",
    ]
    runs = svc.list(kind="test_run", parent_id=wid)
    assert {r.status for r in runs} == {"failed", "passed"}
    # executing twice is refused
    again = e.run("programming.workflow_execute", {"workflow_id": wid, "confirm": True}, actor=USER)
    assert e.approve(again).error["code"] == "invalid_state"
    # 6. roll back on request (approval again): back to main, the fix stays on its branch
    rb = out(
        e.approve(
            e.run(
                "programming.workflow_rollback", {"workflow_id": wid, "confirm": True}, actor=USER
            )
        )
    )
    assert rb["status"] == "rolled_back"
    assert git(repo, "rev-parse", "--abbrev-ref", "HEAD").strip() == "main"
    assert (repo / "calc.py").read_text() == CALC
    assert git(repo, "rev-parse", branch).strip() == res["git"]["commit"]
    assert svc.require(res["patch_id"]).status == "rolled_back"
    # the patch validates again against the restored files
    v = out(e.run("programming.validate_patch", {"patch_id": res["patch_id"]}))
    assert v["status"] == "valid"
    actions = [x.action for x in e.guardian.audit.recent(300)]
    for tid in ("workflow_execute", "workflow_rollback", "git_status"):
        assert f"execute:programming.{tid}" in actions
    assert e.guardian.audit.verify().ok
    e.db.close()


def test_plan_blockers_and_commit_tool(tmp_path: Path) -> None:
    e, svc = wf_env(tmp_path)
    repo = make_project(e.ws / "proj")
    (repo / "test_calc.py").write_text(TEST_CALC + "# local edit\n")
    patch = out(
        e.run(
            "programming.propose_patch",
            {
                "path": "proj",
                "issue": "total uses an undefined name",
                "expected_behavior": "total sums its argument",
                "edits": [
                    {
                        "path": "calc.py",
                        "old_text": "sum(itemz)",
                        "new_text": "sum(items)",
                        "reason": "itemz is undefined",
                    }
                ],
            },
        )
    )
    plan = out(e.run("programming.workflow_plan", {"patch_id": patch["patch_id"]}))
    assert plan["status"] == "blocked"
    assert any("uncommitted" in b for b in plan["plan"]["blockers"])
    ex = e.run(
        "programming.workflow_execute",
        {"workflow_id": plan["workflow_id"], "confirm": True},
        actor=USER,
    )
    assert e.approve(ex).error["code"] == "invalid_state"
    (repo / "test_calc.py").write_text(TEST_CALC)
    # apply by hand (user), then commit with the commit tool on a new branch, custom author
    out(
        e.run(
            "programming.apply_patch", {"patch_id": patch["patch_id"], "confirm": True}, actor=USER
        )
    )
    c = e.run(
        "programming.git_commit",
        {
            "patch_id": patch["patch_id"],
            "branch": "fix/total",
            "author_name": "Ada",
            "author_email": "ada@example.invalid",
            "confirm": True,
        },
        actor=USER,
    )
    assert c.status == "awaiting_approval"
    co = out(e.approve(c))
    assert co["branch"] == "fix/total" and co["files"] == ["calc.py"] and co["pushed"] is False
    assert git(repo, "log", "-1", "--format=%an <%ae>").strip() == "Ada <ada@example.invalid>"
    assert git(repo, "rev-parse", "HEAD").strip() == co["commit"]
    assert svc.require(co["record_id"], "git_commit").parent_id == patch["patch_id"]
    # branch tool: invalid names never reach git
    bad = e.run(
        "programming.git_branch", {"path": "proj", "name": "../x", "confirm": True}, actor=USER
    )
    assert e.approve(bad).error["code"] == "invalid_branch"
    e.db.close()


# ---- bounds: timeout, output cap, environment, network, git hardening -------------------


def test_timeout_and_output_cap(tmp_path: Path) -> None:
    e, svc = wf_env(tmp_path)
    make_project(
        e.ws / "slow",
        {"test_slow.py": "import time\n\n\ndef test_slow():\n    time.sleep(60)\n"},
    )
    rec = e.run("programming.run_tests", {"path": "slow", "timeout_s": 2}, actor=USER)
    o = out(e.approve(rec))
    assert o["run_status"] == "timeout" and o["outcome"] == "incomplete"
    assert o["duration_ms"] < 20_000
    make_project(
        e.ws / "loud",
        {
            "test_loud.py": "import sys\n\n\ndef test_loud():\n"
            "    for _ in range(40000):\n        sys.stdout.write('y' * 99 + '\\n')\n"
        },
    )
    rec = e.run(
        "programming.run_tests",
        {"path": "loud", "command": ["pytest", "-s"], "max_output_kb": 16},
        actor=USER,
    )
    o = out(e.approve(rec))
    assert o["truncated"] is True and o["run_status"] in ("completed", "output_limit")
    row = svc.require(o["record_id"])
    assert row.record["execution"]["output_bytes"] > 1_000_000
    assert len(row.record["output"]) <= 16 * 1024 + 200
    e.db.close()


def test_environment_is_scrubbed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VECTOR_TEST_SECRET", SECRET)
    monkeypatch.setenv("HTTPS_PROXY", f"http://user:{SECRET}@proxy.invalid:3128")
    monkeypatch.setenv("ANTHROPIC_API_KEY", SECRET)
    e, _ = wf_env(tmp_path)
    make_project(
        e.ws / "envp",
        {
            "test_env.py": "import os\n\n\ndef test_env():\n"
            "    print('ENV', sorted(os.environ))\n"
            f"    assert {SECRET!r} not in repr(dict(os.environ))\n"
            "    assert 'HTTPS_PROXY' not in os.environ and 'https_proxy' not in os.environ\n"
            "    assert os.environ['HOME'] != os.path.expanduser('~root')\n"
        },
    )
    o = out(e.approve(e.run("programming.run_tests", {"path": "envp"}, actor=USER)))
    assert o["outcome"] == "passed", o
    assert o["tests"] == {"test_env.py::test_env": "passed"}
    assert SECRET not in json.dumps(o)
    e.db.close()


def test_runner_limits_directly(tmp_path: Path) -> None:
    async def go(code: str, **kw: Any) -> Any:
        return await exec_run([sys.executable, "-c", code], cwd=tmp_path, limits=ExecLimits(**kw))

    r = asyncio.run(
        go(
            "import socket\ntry:\n socket.create_connection(('192.0.2.1', 80), timeout=2)\n"
            " print('CONNECTED')\nexcept OSError as e:\n print('NONET', e.errno)"
        )
    )
    net = r.enforced["network"]
    if net == "isolated":  # the kernel allowed a network namespace: no route at all
        assert "NONET" in r.output
    else:
        assert net.startswith("not_isolated")
    cpu = asyncio.run(go("while True: pass", cpu_s=1, timeout_s=20))
    assert cpu.status == "cpu_limit"
    mem = asyncio.run(go("x = bytearray(900 * 1024 * 1024)", memory_mb=256))
    assert mem.exit_code == 1 and "MemoryError" in mem.output
    # background children die with the process group at the end
    pidfile = tmp_path / "child.pid"
    code = (
        "import subprocess, sys\n"
        "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        f"open({str(pidfile)!r}, 'w').write(str(p.pid))\n"
    )
    asyncio.run(go(code))
    pid = int(pidfile.read_text())
    import time

    for _ in range(50):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            break
        time.sleep(0.05)
    else:
        try:
            with open(f"/proc/{pid}/stat") as fh:
                assert fh.read().split()[2] == "Z"  # reaped by init later: not running
        except FileNotFoundError:
            pass


def test_unsafe_repository_configuration_is_refused(tmp_path: Path) -> None:
    e, _ = wf_env(tmp_path)
    repo = make_project(e.ws / "proj")
    marker = tmp_path / "fsmonitor-ran"
    git(repo, "config", "core.fsmonitor", f"touch {marker}; false")
    r = e.run("programming.git_status", {"path": "proj"})
    assert r.status == "failed" and r.error["code"] == "unsafe_repository_config"
    assert not marker.exists()
    git(repo, "config", "--unset", "core.fsmonitor")
    git(repo, "config", "filter.x.clean", f"touch {marker}")
    assert e.run("programming.git_status", {"path": "proj"}).error["code"] == (
        "unsafe_repository_config"
    )
    git(repo, "config", "--remove-section", "filter.x")
    assert out(e.run("programming.git_status", {"path": "proj"}))["clean"] is True
    # a directory without a repository of its own inside the workspace is not a repository
    (e.ws / "plain").mkdir()
    nr = e.run("programming.git_status", {"path": "plain"})
    assert nr.status == "failed" and nr.error["code"] == "not_a_repository"
    for name in ("../x", "-x", "a..b", "x.lock", "a//b"):
        with pytest.raises(GitError):
            valid_branch(name)
    for p in ("/etc/passwd", "../x", ".git/config", "-rf"):
        with pytest.raises(GitError):
            valid_path(p)
    e.db.close()


# ---- parsing and comparison (pure) -----------------------------------------------------------


UNITTEST_OUT = """test_a (test_m.T.test_a) ... ok
test_b (test_m.T.test_b) ... FAIL
test_c (test_m.T.test_c) ... ERROR

======================================================================
ERROR: test_c (test_m.T.test_c)
----------------------------------------------------------------------
Traceback (most recent call last):
  File "/w/p/test_m.py", line 9, in test_c
    raise KeyError('k')
KeyError: 'k'

======================================================================
FAIL: test_b (test_m.T.test_b)
----------------------------------------------------------------------
Traceback (most recent call last):
  File "/w/p/test_m.py", line 6, in test_b
    self.assertEqual(1, 2)
AssertionError: 1 != 2

----------------------------------------------------------------------
Ran 3 tests in 0.001s

FAILED (failures=1, errors=1)
"""

GO_OUT = """=== RUN   TestAdd
--- PASS: TestAdd (0.00s)
=== RUN   TestSub
    calc_test.go:14: got 1, want 2
--- FAIL: TestSub (0.00s)
FAIL
FAIL\texample.com/calc\t0.002s
"""


def test_parsers_and_comparison() -> None:
    u = testing.parse("unittest", UNITTEST_OUT, 1, "/w/p")
    assert u["counts"]["total"] == 3 and u["counts"]["passed"] == 1
    assert u["counts"]["failed"] == 1 and u["counts"]["errors"] == 1
    assert u["tests"] == {
        "test_m.T.test_a": "passed",
        "test_m.T.test_b": "failed",
        "test_m.T.test_c": "error",
    }
    locs = {f["id"]: (f["path"], f["line"], f["error_type"]) for f in u["failures"]}
    assert locs == {
        "test_m.T.test_b": ("test_m.py", 6, "AssertionError"),
        "test_m.T.test_c": ("test_m.py", 9, "KeyError"),
    }
    g = testing.parse("go", GO_OUT, 1, "/w/p")
    assert g["tests"] == {"TestAdd": "passed", "TestSub": "failed"}
    assert (g["failures"][0]["path"], g["failures"][0]["line"]) == ("calc_test.go", 14)
    n = testing.parse("npm", "Tests:       1 failed, 4 passed, 5 total\n", 1, "/w")
    assert n["counts"]["failed"] == 1 and n["counts"]["total"] == 5 and n["outcome"] == "failed"
    nothing = testing.parse("pytest", "no tests ran in 0.01s\n", 5, "/w")
    assert nothing["outcome"] == "no_tests"
    before = {"outcome": "failed", "tests": {"a": "failed", "b": "passed", "c": "failed"}}
    after = {
        "outcome": "failed",
        "tests": {"a": "passed", "b": "failed", "c": "failed", "d": "error"},
    }
    c = testing.compare(before, after)
    assert (c["fixed"], c["broken"], c["still_failing"], c["new_failing"]) == (
        ["a"],
        ["b"],
        ["c"],
        ["d"],
    )
    assert c["status"] == "regressed"
    ok = testing.compare(before, {"outcome": "passed", "tests": dict.fromkeys("abc", "passed")})
    assert ok["status"] == "fixed" and ok["fixed"] == ["a", "c"]
    assert testing.compare(before, {**before, "outcome": "incomplete"})["status"] == "inconclusive"


def test_command_allowlist() -> None:
    assert testing.from_command(["pytest", "-x", "tests/test_a.py::test_b"])["runner"] == "pytest"
    assert testing.from_command(["python", "-m", "unittest", "discover"])["runner"] == "unittest"
    assert testing.from_command(["npm", "test"])["runner"] == "npm"
    assert testing.from_command(["go", "test", "./..."])["args"] == ["./..."]
    for bad in (
        ["bash", "-c", "x"],
        ["python", "-c", "print(1)"],
        ["pytest", "--rootdir=/"],
        ["pytest", "../outside"],
        ["pytest", "/etc"],
        ["pytest", "-c", "x.ini"],
        ["pytest", "a;rm"],
        ["npm", "run", "build"],
        [],
    ):
        with pytest.raises(testing.CommandError):
            testing.from_command(bad)


# ---- API -------------------------------------------------------------------------------------


def test_workflow_api(client: Any, auth: dict[str, str], ctx: Any) -> None:
    import shutil

    for t in programming_workflow_tools():  # the integrator adds these to builtin_tools()
        if ctx.tools.registry.get(t.definition.id) is None:
            ctx.tools.registry.register(t)
    root = ctx.settings.resolved_workspace_roots[0]
    repo = make_project(root / "wf_api")
    try:
        caps = client.get("/api/v1/programming/capabilities", headers=auth).json()
        assert caps["execution_requires_approval"] is True
        assert "programming.run_tests" in caps["workflow_tools"]
        st = client.get(
            "/api/v1/programming/git/status", params={"path": "wf_api"}, headers=auth
        ).json()
        assert st["execution"]["status"] == "completed" and st["output"]["branch"] == "main"
        run = client.post(
            "/api/v1/programming/test-runs", json={"path": "wf_api"}, headers=auth
        ).json()
        assert run["execution"]["status"] == "awaiting_approval"
        assert run["execution"]["approval_id"] and run["output"] is None
        assert (
            client.post("/api/v1/programming/test-runs", json={"path": "wf_api"}).status_code == 401
        )
        diag = client.post(
            "/api/v1/programming/diagnoses",
            json={
                "path": "wf_api",
                "error_text": "Traceback (most recent call last):\n"
                f'  File "{repo}/calc.py", line 2, in total\n'
                "    return sum(itemz)\n"
                "NameError: name 'itemz' is not defined\n",
            },
            headers=auth,
        ).json()
        plan = client.post(
            "/api/v1/programming/workflows",
            json={"diagnosis_id": diag["output"]["record_id"]},
            headers=auth,
        ).json()
        assert plan["output"]["status"] == "planned", plan
        wid = plan["output"]["workflow_id"]
        ex = client.post(
            f"/api/v1/programming/workflows/{wid}/execute", json={"confirm": True}, headers=auth
        ).json()
        assert ex["execution"]["status"] == "awaiting_approval"
        assert (repo / "calc.py").read_text() == CALC
        assert (
            client.post(
                f"/api/v1/programming/workflows/{wid}/execute", json={}, headers=auth
            ).status_code
            == 422
        )
        listed = client.get(
            "/api/v1/programming/records", params={"kind": "workflow"}, headers=auth
        ).json()
        assert [i["record_id"] for i in listed["items"]] == [wid]
        md = client.get(f"/api/v1/programming/records/{wid}/report", headers=auth)
        assert md.status_code == 200 and "Development workflow" in md.text
    finally:
        shutil.rmtree(root / "wf_api", ignore_errors=True)
