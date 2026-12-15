"""Test commands and test results (``programming.test_run.v1``), as pure functions.

* ``detect`` chooses the project's test runner from its files (pytest, unittest, npm test,
  go test) and says why;
* ``from_command`` accepts an explicit command only when it matches an allowlisted form;
* ``parse`` reads a runner's output into counts, per-test outcomes and failures with
  file:line;
* ``compare`` sets a run after a change against the run before it (fixed, broken, still
  failing).

Nothing here starts a process: ``vector.tools.programming_workflow`` runs the command through
Guardian and ``vector.devexec``.
"""

from __future__ import annotations

import configparser
import json
import re
import tomllib
from pathlib import PurePosixPath
from typing import Any, Literal

from vector.programming.model import Snapshot
from vector.programming.secrets import clean

TEST_RUN_SCHEMA = "programming.test_run.v1"
Runner = Literal["pytest", "unittest", "npm", "go"]
RUNNERS: tuple[str, ...] = ("pytest", "unittest", "npm", "go")
_ARG = re.compile(
    r"^[A-Za-z0-9_.][A-Za-z0-9_.,:=@+\-/\[\]]{0,199}$|^-{1,2}[A-Za-z][A-Za-z0-9_.,:=@+\-/]{0,99}$"
)
# options that would load code or write outside the project, refused even though the tests
# themselves run project code (keeps the approved command what it looks like)
_REFUSED_OPTS = ("--basetemp", "--rootdir", "--confcutdir", "-c", "--config-file", "--pyargs")


class CommandError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _has(snap: Snapshot, name: str) -> bool:
    return name in snap.files


def pytest_configured(snap: Snapshot) -> bool:
    """True when the project's own root has a pytest configuration file."""
    if _has(snap, "pytest.ini"):
        return True
    text = snap.text("pyproject.toml")
    if text:
        try:
            if "pytest" in (tomllib.loads(text).get("tool") or {}):
                return True
        except tomllib.TOMLDecodeError:
            pass
    for name, section in (("setup.cfg", "tool:pytest"), ("tox.ini", "pytest")):
        t = snap.text(name)
        if t:
            cp = configparser.ConfigParser(interpolation=None)
            try:
                cp.read_string(t)
            except configparser.Error:
                continue
            if cp.has_section(section):
                return True
    return False


def detect(snap: Snapshot) -> list[dict[str, Any]]:
    """Candidate test commands, best first, each with the evidence that selected it."""
    out: list[dict[str, Any]] = []
    py_tests = [
        p
        for p in snap.files
        if p.endswith(".py")
        and (
            PurePosixPath(p).name.startswith("test_") or PurePosixPath(p).name.endswith("_test.py")
        )
    ]
    uses_pytest = (
        pytest_configured(snap)
        or _has(snap, "conftest.py")
        or any(
            re.search(r"^\s*(import pytest|from pytest\b)", snap.text(p) or "", re.M)
            for p in py_tests[:200]
        )
    )
    if py_tests or pytest_configured(snap):
        if uses_pytest or not py_tests:
            out.append(
                {
                    "runner": "pytest",
                    "args": [],
                    "reason": "pytest configuration or pytest imports found"
                    if uses_pytest
                    else "Python test files found",
                }
            )
        else:
            out.append(
                {
                    "runner": "pytest",
                    "args": [],
                    "reason": f"{len(py_tests)} Python test file(s) (pytest also runs unittest "
                    "tests)",
                }
            )
            out.append(
                {"runner": "unittest", "args": [], "reason": "Python test files without pytest"}
            )
    pkg = snap.text("package.json")
    if pkg:
        try:
            scripts = json.loads(pkg).get("scripts") or {}
        except (json.JSONDecodeError, AttributeError):
            scripts = {}
        if isinstance(scripts, dict) and "test" in scripts:
            out.append({"runner": "npm", "args": [], "reason": "package.json defines scripts.test"})
    if _has(snap, "go.mod"):
        out.append({"runner": "go", "args": ["./..."], "reason": "go.mod found"})
    return out


def check_args(args: list[str]) -> list[str]:
    for a in args:
        if not _ARG.match(a) or ".." in a.split("/") or "\x00" in a:
            raise CommandError("argument_not_allowed", f"argument {a!r} is not allowed")
        opt = a.split("=", 1)[0]
        if opt in _REFUSED_OPTS:
            raise CommandError("argument_not_allowed", f"option {opt} is not allowed")
    return list(args)


def from_command(argv: list[str]) -> dict[str, Any]:
    """Map an explicit command to an allowlisted runner, or refuse it."""
    if not argv:
        raise CommandError("command_not_allowed", "the command is empty")
    a = list(argv)
    if a[0] == "pytest":
        return {"runner": "pytest", "args": check_args(a[1:]), "reason": "explicit command"}
    if a[0] in ("python", "python3") and len(a) >= 3 and a[1] == "-m" and a[2] in RUNNERS[:2]:
        return {"runner": a[2], "args": check_args(a[3:]), "reason": "explicit command"}
    if a[0] == "npm" and len(a) >= 2 and a[1] == "test":
        return {"runner": "npm", "args": check_args(a[2:]), "reason": "explicit command"}
    if a[0] == "go" and len(a) >= 2 and a[1] == "test":
        return {"runner": "go", "args": check_args(a[2:]), "reason": "explicit command"}
    raise CommandError(
        "command_not_allowed",
        "allowed commands: pytest ..., python -m pytest ..., python -m unittest ..., "
        "npm test ..., go test ...",
    )


# ---- parsing --------------------------------------------------------------------------------

_PYTEST_LINE = re.compile(r"^(PASSED|FAILED|ERROR|XFAIL|XPASS) (\S+)(?: - (.*))?$")
_PYTEST_SUMMARY = re.compile(r"(\d+) (passed|failed|errors?|skipped|xfailed|xpassed|deselected)")
_PYTEST_FINAL = re.compile(r"^=*\s*((?:\d+ \w+(?:, )?)+)(?: in [\d.]+s.*)?\s*=*$")
_SECTION = re.compile(r"^_{3,} (.+?) _{3,}$")
_FRAME = re.compile(r'^\s*File "([^"]+)", line (\d+), in (\S+)')
_EXC = re.compile(
    r"^([A-Za-z_][\w.]*(?:Error|Exception|Exit|Warning|Interrupt|Failure)\w*|AssertionError)(?::\s?(.*))?$"
)
_UNIT_HEAD = re.compile(r"^(FAIL|ERROR): (\w+) \(([\w.]+)\)")
_GO_LINE = re.compile(r"^\s*--- (PASS|FAIL|SKIP): (\S+)")
_GO_LOC = re.compile(r"^\s+([\w./-]+_test\.go):(\d+): (.*)$")
_JS_TESTS = re.compile(r"Tests:?\s+(.*)")


def _rel(path: str, root: str) -> str | None:
    p = path.replace("\\", "/")
    r = root.rstrip("/") + "/"
    if p.startswith(r):
        return p[len(r) :]
    if not p.startswith("/"):
        return p
    return None


def _traceback_failure(lines: list[str], root: str) -> dict[str, Any]:
    frames = []
    for ln in lines:
        m = _FRAME.match(ln)
        if m:
            frames.append((m.group(1), int(m.group(2)), m.group(3)))
    exc_type, message = None, ""
    for ln in reversed(lines):
        m = _EXC.match(ln.strip())
        if m:
            exc_type, message = m.group(1), (m.group(2) or "").strip()
            break
    inside = [(p, n, f) for p, n, f in frames if _rel(p, root) is not None]
    loc = inside[-1] if inside else (frames[-1] if frames else None)
    # a condensed traceback: the project's own frames (runner internals dropped) and the
    # exception, in the standard format that programming.diagnose reads
    kept: list[str] = []
    keep = False
    for ln in lines:
        m = _FRAME.match(ln)
        if m:
            keep = _rel(m.group(1), root) is not None or not inside
            if keep:
                kept.append(ln)
        elif keep and ln.startswith("    ") and ln.strip(" ^~") != "":
            kept.append(ln)
        elif not ln.startswith(" "):
            keep = False
    tb = ""
    if frames:
        tail = f"{exc_type}: {message}" if exc_type and message else exc_type or ""
        tb = "\n".join(["Traceback (most recent call last):", *kept[-40:], tail]).strip()
    return {
        "traceback": clean(tb)[-6000:],
        "path": _rel(loc[0], root) if loc else None,
        "line": loc[1] if loc else None,
        "function": loc[2] if loc else None,
        "error_type": exc_type,
        "message": clean(message)[:500],
        "frames": [
            {"path": _rel(p, root) or p, "line": n, "function": f} for p, n, f in frames[-10:]
        ],
    }


def _pytest(text: str, root: str) -> dict[str, Any]:
    tests: dict[str, str] = {}
    counts: dict[str, int] = {}
    lines = text.splitlines()
    for ln in lines:
        m = _PYTEST_LINE.match(ln)
        if m:
            tests[m.group(2)] = {
                "PASSED": "passed",
                "FAILED": "failed",
                "ERROR": "error",
                "XFAIL": "xfailed",
                "XPASS": "xpassed",
            }[m.group(1)]
    for ln in reversed(lines):
        s = ln.strip()
        if _PYTEST_FINAL.match(s) and _PYTEST_SUMMARY.search(s):
            for n, word in _PYTEST_SUMMARY.findall(s):
                key = "errors" if word.startswith("error") else word
                counts[key] = int(n)
            break
    # failure sections (native tracebacks)
    sections: dict[str, list[str]] = {}
    current: str | None = None
    in_block = False
    for ln in lines:
        if re.match(r"^=+ (FAILURES|ERRORS) =+$", ln):
            in_block, current = True, None
            continue
        if in_block and re.match(r"^=+ .* =+$", ln):
            in_block, current = False, None
            continue
        if in_block:
            m = _SECTION.match(ln)
            if m:
                current = m.group(1)
                sections[current] = []
            elif current is not None:
                sections[current].append(ln)
    failures = []
    for tid, outcome in tests.items():
        if outcome not in ("failed", "error"):
            continue
        name = tid.split("::", 1)[-1].replace("::", ".")
        body = sections.get(name) or sections.get(f"ERROR at setup of {name}") or []
        f = _traceback_failure(body, root)
        if f["path"] is None:
            f["path"], f["line"] = tid.split("::", 1)[0], None
        failures.append(
            {"id": tid, "outcome": outcome, **f, "output": clean("\n".join(body))[-4000:]}
        )
    return {"tests": tests, "counts": counts, "failures": failures}


def _unittest(text: str, root: str) -> dict[str, Any]:
    tests: dict[str, str] = {}
    counts: dict[str, int] = {}
    for m in re.finditer(
        r"^(\w+) \(([\w.]+)\)\s*(?:\n[^\n]*?)? \.\.\. "
        r"(ok|FAIL|ERROR|skipped[^\n]*|expected failure|unexpected success)$",
        text,
        re.M,
    ):
        cls = m.group(2)
        tid = cls if cls.endswith("." + m.group(1)) else f"{cls}.{m.group(1)}"
        word = m.group(3)
        tests[tid] = (
            "passed"
            if word == "ok"
            else "failed"
            if word == "FAIL"
            else "error"
            if word == "ERROR"
            else "skipped"
            if word.startswith("skipped")
            else "xfailed"
            if word == "expected failure"
            else "xpassed"
        )
    ran = re.search(r"^Ran (\d+) tests? in", text, re.M)
    if ran:
        counts["total"] = int(ran.group(1))
    fm = re.search(r"^FAILED \(([^)]*)\)", text, re.M)
    if fm:
        for k, v in re.findall(r"(\w+)=(\d+)", fm.group(1)):
            counts[{"failures": "failed", "errors": "errors"}.get(k, k)] = int(v)
    if ran:
        counts["passed"] = max(
            0,
            counts["total"]
            - counts.get("failed", 0)
            - counts.get("errors", 0)
            - counts.get("skipped", 0)
            - counts.get("expected_failures", 0)
            - counts.get("unexpected_successes", 0),
        )
    failures = []
    blocks = re.split(r"^={50,}$", text, flags=re.M)
    for b in blocks[1:]:
        lines = b.strip("\n").splitlines()
        if not lines:
            continue
        head = _UNIT_HEAD.match(lines[0])
        if not head:
            continue
        cls = head.group(3)
        tid = cls if cls.endswith("." + head.group(2)) else f"{cls}.{head.group(2)}"
        body = [ln for ln in lines[2:] if not ln.startswith("-" * 50)]
        cut = next((i for i, ln in enumerate(body) if ln.startswith("Ran ")), len(body))
        body = body[:cut]
        failures.append(
            {
                "id": tid,
                "outcome": "failed" if head.group(1) == "FAIL" else "error",
                **_traceback_failure(body, root),
                "output": clean("\n".join(body))[-4000:],
            }
        )
    return {"tests": tests, "counts": counts, "failures": failures}


def _go(text: str, root: str) -> dict[str, Any]:
    tests: dict[str, str] = {}
    failures: list[dict[str, Any]] = []
    lines = text.splitlines()
    for i, ln in enumerate(lines):
        m = _GO_LINE.match(ln)
        if not m:
            continue
        outcome = {"PASS": "passed", "FAIL": "failed", "SKIP": "skipped"}[m.group(1)]
        tests[m.group(2)] = outcome
        if outcome == "failed":
            loc = None  # the test's log lines come between "=== RUN" and "--- FAIL"
            for prev in reversed(lines[max(0, i - 50) : i]):
                if prev.startswith("=== RUN") or _GO_LINE.match(prev):
                    break
                lm = _GO_LOC.match(prev)
                if lm:
                    loc = lm
            failures.append(
                {
                    "id": m.group(2),
                    "outcome": "failed",
                    "path": loc.group(1) if loc else None,
                    "line": int(loc.group(2)) if loc else None,
                    "function": m.group(2),
                    "error_type": None,
                    "message": clean(loc.group(3))[:500] if loc else "",
                    "frames": [],
                    "traceback": "",
                    "output": "",
                }
            )
    counts = {k: sum(1 for v in tests.values() if v == k) for k in ("passed", "failed", "skipped")}
    return {"tests": tests, "counts": counts, "failures": failures}


def _npm(text: str) -> dict[str, Any]:
    counts: dict[str, int] = {}
    for m in _JS_TESTS.finditer(text):
        for n, word in re.findall(r"(\d+) (passed|failed|skipped|todo|total)", m.group(1)):
            counts[word] = int(n)
    return {"tests": {}, "counts": counts, "failures": []}


def parse(runner: str, output: str, exit_code: int | None, root: str) -> dict[str, Any]:
    """Structured results. ``parsed`` is False when the output had no recognisable summary
    (the exit code alone then decides the outcome, labelled as such)."""
    if runner == "pytest":
        r = _pytest(output, root)
    elif runner == "unittest":
        r = _unittest(output, root)
    elif runner == "go":
        r = _go(output, root)
    else:
        r = _npm(output)
    counts = {
        k: int(r["counts"].get(k, 0))
        for k in ("passed", "failed", "errors", "skipped", "xfailed", "xpassed")
    }
    total = r["counts"].get("total") or sum(counts.values())
    counts["total"] = int(total)
    parsed = bool(r["counts"]) or bool(r["tests"])
    if exit_code is None:
        outcome = "incomplete"
    elif runner == "pytest" and exit_code == 5:
        outcome = "no_tests"
    elif exit_code == 0:
        outcome = "passed"
    elif counts["failed"] or counts["errors"] or r["failures"]:
        outcome = "failed"
    else:
        outcome = "error"  # the runner failed without reporting test failures
    return {
        "framework": runner,
        "parsed": parsed,
        "outcome": outcome,
        "counts": counts,
        "tests": r["tests"],
        "failures": r["failures"][:100],
    }


_BAD = ("failed", "error")


def compare(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """Per-test comparison of two parsed runs of the same command."""
    b: dict[str, str] = before.get("tests") or {}
    a: dict[str, str] = after.get("tests") or {}
    fixed = sorted(t for t in a if a[t] == "passed" and b.get(t) in _BAD)
    broken = sorted(t for t in a if a[t] in _BAD and b.get(t) == "passed")
    still = sorted(t for t in a if a[t] in _BAD and b.get(t) in _BAD)
    new_failing = sorted(t for t in a if a[t] in _BAD and t not in b)
    new = sorted(t for t in a if t not in b)
    removed = sorted(t for t in b if t not in a)
    per_test = bool(a) and bool(b)
    if after.get("outcome") in ("incomplete",) or before.get("outcome") == "incomplete":
        status = "inconclusive"
    elif broken or new_failing:
        status = "regressed"
    elif after.get("outcome") == "passed" and (fixed or before.get("outcome") != "passed"):
        status = "fixed"
    elif after.get("outcome") == "passed":
        status = "unchanged_passing"
    elif fixed:
        status = "improved"
    elif not per_test and before.get("outcome") == after.get("outcome"):
        status = "unchanged"
    else:
        status = "not_fixed"
    return {
        "status": status,
        "fixed": fixed,
        "broken": broken,
        "still_failing": still,
        "new_failing": new_failing,
        "new": new[:200],
        "removed": removed[:200],
        "per_test": per_test,
        "counts_before": before.get("counts", {}),
        "counts_after": after.get("counts", {}),
        "basis": "per-test outcomes from the runner's report"
        if per_test
        else "overall outcome only (the runner's output listed no individual tests)",
    }


def error_text(result: dict[str, Any], limit: int = 12_000) -> str:
    """The failures of a parsed run as traceback text, for ``programming.diagnose``."""
    parts = []
    for f in result.get("failures", []):
        tb = f.get("traceback") or ""
        if "Traceback (most recent call last)" in tb:
            parts.append(tb[tb.index("Traceback (most recent call last)") :])
        elif f.get("error_type"):
            parts.append(f"{f['error_type']}: {f.get('message', '')}")
    return "\n\n".join(parts)[:limit]
