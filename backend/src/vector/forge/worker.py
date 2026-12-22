"""The forge worker: a separate, short-lived, resource-limited process for engineering solvers.

    python -I -m vector.forge.worker   < request.json   > response.json

The parent (``vector.forge.runner`` through the scientific ``WorkerExecutor``) starts one worker
per job with an empty environment, its own process group and an empty temporary job directory
as the working directory. Before reading anything else the worker:

1. tries to enter a new network namespace (no network interface at all) and reports whether
   that worked;
2. sets resource limits: address space, CPU seconds, a per-file size cap, no core dumps and a
   bounded number of open files;
3. after importing what the operation needs, installs an audit hook that refuses sockets and
   network modules, refuses opening files for writing outside the job directory, and refuses
   starting any process except the allowlisted solver binaries (``SOLVERS``), each run through
   ``run_solver`` with its own timeout. Audit hooks are a tripwire, not a security boundary:
   the boundary is that only the fixed operations of ``vector.forge.catalog`` run, on
   validated data, never code from the request.

Every response says what isolation was in force (``isolation``) and which engine versions
produced the result (``engines``).
"""

from __future__ import annotations

import json
import os
import resource
import shutil
import signal
import subprocess
import sys
import time
from typing import Any

MAX_REQUEST = 4_000_000

# solver binaries a job may start (by basename), resolved on the OS PATH
SOLVERS = ("ccx", "ngspice", "prusa-slicer", "CuraEngine", "ffmpeg")
# Blender runs from its own Python 3.13 virtual environment (bpy is a cp313-only wheel), installed
# by scripts/setup.sh with VECTOR_BLENDER=1. Only the venv interpreter at these fixed places runs,
# and only with the copied cycles_scene.py script (see ops/design.py).
BLENDER_VENVS = ("/opt/vector/blender", "~/.local/share/vector/blender")

_BLOCKED_PREFIXES = (
    "socket.",
    "os.exec",
    "os.spawn",
    "os.posix_spawn",
    "os.fork",
    "os.forkpty",
    "os.system",
    "os.kill",
    "os.killpg",
    "os.symlink",
    "os.link",
    "os.chown",
    "os.putenv",
    "os.unsetenv",
    "pty.",
    "webbrowser.",
    "urllib.",
    "http.client.",
    "ftplib.",
    "smtplib.",
)
_JOB_DIR = [""]
_SOLVER_PATHS: dict[str, str] = {}
_SOLVER_REAL: set[str] = set()


class IsolationViolation(PermissionError):
    """Raised by the audit hook."""


def _inside_job(path: Any) -> bool:
    if isinstance(path, int):  # an already-open descriptor
        return True
    if isinstance(path, bytes):
        path = path.decode("utf-8", "replace")
    if not isinstance(path, str):
        return False
    if path in ("/dev/null",):
        return True
    real = os.path.realpath(path)
    return real == _JOB_DIR[0] or real.startswith(_JOB_DIR[0] + os.sep)


def _audit(event: str, args: tuple[Any, ...]) -> None:
    if event.startswith(_BLOCKED_PREFIXES):
        raise IsolationViolation(f"blocked by the forge worker policy: {event}")
    if event == "open" and len(args) >= 2:
        mode, flags = args[1], args[2] if len(args) > 2 else 0
        writing = (isinstance(mode, str) and any(c in mode for c in "wax+")) or (
            isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT)
        )
        if writing and not _inside_job(args[0]):
            raise IsolationViolation("blocked by the forge worker policy: write outside the job")
    elif event in ("os.remove", "os.rename", "os.rmdir", "os.mkdir", "os.truncate", "os.chmod"):
        for p in args[:2]:
            if isinstance(p, str | bytes) and not _inside_job(p):
                raise IsolationViolation(f"blocked by the forge worker policy: {event} outside job")
    elif event == "subprocess.Popen":
        exe = args[0] if args else None
        if exe is None or os.path.realpath(str(exe)) not in _SOLVER_REAL:
            raise IsolationViolation("blocked by the forge worker policy: only solver binaries run")


def isolate(memory_mb: int, cpu_s: int, max_file_mb: int) -> dict[str, str]:
    report: dict[str, str] = {}
    flags = os.CLONE_NEWNET if os.geteuid() == 0 else os.CLONE_NEWUSER | os.CLONE_NEWNET
    try:
        os.unshare(flags)
        report["network"] = "enforced: the worker runs in an empty network namespace"
    except (OSError, AttributeError) as exc:
        report["network"] = (
            f"not enforced by the operating system ({type(exc).__name__}); audit-hook tripwire only"
        )
    signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    limits = {
        "memory": (resource.RLIMIT_AS, memory_mb * 1024 * 1024, f"address space {memory_mb} MB"),
        "cpu": (resource.RLIMIT_CPU, cpu_s, f"{cpu_s} CPU seconds (worker and its solvers)"),
        "file_size": (
            resource.RLIMIT_FSIZE,
            max_file_mb * 1024 * 1024,
            f"files up to {max_file_mb} MB, only inside the job directory",
        ),
        "core_dumps": (resource.RLIMIT_CORE, 0, "disabled"),
        "open_files": (resource.RLIMIT_NOFILE, 256, "at most 256"),
    }
    for key, (which, value, text) in limits.items():
        try:
            hard = value + 1 if which == resource.RLIMIT_CPU else value
            resource.setrlimit(which, (value, hard))
            report[key] = text
        except (OSError, ValueError) as exc:
            report[key] = f"not enforced ({type(exc).__name__})"
    report["processes"] = "only allowlisted solver binaries, each with its own timeout"
    report["environment"] = "empty environment, empty temporary job directory"
    report["arbitrary_code"] = "disabled: only the fixed catalogue of operations runs"
    return report


def arm(preload: tuple[str, ...], report: dict[str, str]) -> None:
    import importlib
    import importlib.util

    for name in preload:
        try:
            if importlib.util.find_spec(name.split(".")[0]) is not None:
                importlib.import_module(name)
        except ImportError:
            pass
    for name in SOLVERS:
        found = shutil.which(name, path=os.defpath + ":/usr/local/bin")
        if found:
            _SOLVER_PATHS[name] = os.path.realpath(found)
            _SOLVER_REAL.add(_SOLVER_PATHS[name])
    blender = blender_python()
    if blender:
        _SOLVER_PATHS["blender-python"] = blender  # the venv path: realpath would lose bpy
        _SOLVER_REAL.add(os.path.realpath(blender))
    sys.addaudithook(_audit)
    report["audit_hook"] = (
        "installed: sockets refused, writes only inside the job directory, processes only "
        "for allowlisted solvers (a tripwire, not a security boundary)"
    )


def blender_python() -> str | None:
    """The Blender venv interpreter, if installed (a venv with bpy and a pyvenv.cfg)."""
    import pwd

    home = pwd.getpwuid(os.getuid()).pw_dir
    for root in BLENDER_VENVS:
        base = root.replace("~", home, 1) if root.startswith("~") else root
        exe = os.path.join(base, "bin", "python")
        if os.path.isfile(os.path.join(base, "pyvenv.cfg")) and os.access(exe, os.X_OK):
            return exe
    return None


class SolverError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def run_solver(name: str, args: list[str], timeout_s: float, stdin: str | None = None) -> str:
    """Run an allowlisted solver binary in the job directory; return its stdout (capped)."""
    path = _SOLVER_PATHS.get(name)
    if path is None:
        raise SolverError("dependency_unavailable", f"the solver {name!r} is not installed")
    try:
        done = subprocess.run(  # noqa: S603 - fixed allowlisted binary, no shell
            [path, *args],
            input=stdin,
            capture_output=True,
            text=True,
            timeout=timeout_s,
            cwd=_JOB_DIR[0],
            env={"PATH": os.defpath, "LANG": "C.UTF-8", "OMP_NUM_THREADS": "1"},
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise SolverError("solver_timeout", f"{name} did not finish within {timeout_s:g}s") from exc
    if done.returncode != 0:
        tail = (done.stderr or done.stdout or "").strip().splitlines()[-3:]
        joined = " | ".join(tail)
        raise SolverError("solver_failed", f"{name} exited with {done.returncode}: {joined}")
    return (done.stdout or "")[-200_000:]


def _error(code: str, message: str, **detail: Any) -> dict[str, Any]:
    return {"ok": False, "error": {"code": code, "message": message[:1000], **detail}}


def handle(request: dict[str, Any]) -> dict[str, Any]:
    from vector.forge import catalog

    op_name = request.get("operation")
    if not isinstance(op_name, str):
        return _error("invalid_request", "missing operation")
    limits = request.get("limits") or {}
    memory_mb = int(limits.get("memory_mb", 3072))
    cpu_s = int(limits.get("cpu_s", 110))
    max_file_mb = int(limits.get("max_file_mb", 256))
    _JOB_DIR[0] = os.path.realpath(os.getcwd())
    report = isolate(memory_mb, cpu_s, max_file_mb)
    if op_name == "_probe":
        arm((), report)
        return {"ok": True, "result": {"isolation": report, "probe": _probe()}, "isolation": report}
    op = catalog.OPERATIONS.get(op_name)
    if op is None:
        return _error("unknown_operation", f"no forge operation {op_name!r}")
    arm(op.preload, report)
    ctx = catalog.JobContext(
        job_dir=_JOB_DIR[0],
        solver_timeout_s=float(limits.get("solver_timeout_s", 100.0)),
        run_solver=run_solver,
    )
    t0 = time.monotonic()
    try:
        result = op.run(request.get("args") or {}, ctx)
    except SolverError as exc:
        return _error(exc.code, str(exc), isolation=report)
    except catalog.OperationError as exc:
        return _error(exc.code, str(exc), isolation=report, **exc.detail)
    except ImportError as exc:
        return _error("dependency_unavailable", f"{type(exc).__name__}: {exc}", isolation=report)
    except MemoryError:
        return _error("memory_limit", "the operation ran out of memory", isolation=report)
    except Exception as exc:  # report, never crash without a response
        return _error("operation_failed", f"{type(exc).__name__}: {exc}", isolation=report)
    outputs = [o for o in ctx.outputs if os.path.isfile(os.path.join(_JOB_DIR[0], o))]
    return {
        "ok": True,
        "result": result,
        "outputs": outputs,
        "engines": ctx.engines,
        "isolation": report,
        "compute_ms": int((time.monotonic() - t0) * 1000),
    }


def _probe() -> dict[str, str]:
    import socket

    tests: dict[str, str] = {}
    try:
        socket.socket()
        tests["socket"] = "SUCCEEDED (not isolated)"
    except OSError as exc:
        tests["socket"] = f"refused: {exc}"
    try:
        with open("/tmp/vector-forge-probe.txt", "w") as fh:  # noqa: S108 - probe
            fh.write("x")
        tests["write_outside_job"] = "SUCCEEDED (not isolated)"
    except OSError as exc:
        tests["write_outside_job"] = f"refused: {exc}"
    try:
        with open("inside.txt", "w") as fh:
            fh.write("x")
        tests["write_inside_job"] = "allowed"
    except OSError as exc:
        tests["write_inside_job"] = f"refused: {exc}"
    try:
        subprocess.run(["/bin/true"], check=False)
        tests["other_process"] = "SUCCEEDED (not isolated)"
    except OSError as exc:
        tests["other_process"] = f"refused: {exc}"
    return tests


def main() -> None:
    raw = sys.stdin.buffer.read(MAX_REQUEST + 1)
    if len(raw) > MAX_REQUEST:
        response = _error("invalid_request", "request too large")
    else:
        try:
            request = json.loads(raw)
            response = (
                handle(request)
                if isinstance(request, dict)
                else _error("invalid_request", "not an object")
            )
            if isinstance(request, dict) and isinstance(request.get("job"), str):
                response["_job_echo"] = request["job"][:40]
        except ValueError:
            response = _error("invalid_request", "request is not valid JSON")
    try:
        out = json.dumps(response, ensure_ascii=False, allow_nan=False, default=str)
    except ValueError:
        # a result with NaN or infinity is not a result: say so instead of crashing
        echo = response.get("_job_echo")
        response = _error("non_finite_result", "the result contains NaN or infinite values")
        if echo:
            response["_job_echo"] = echo
        out = json.dumps(response, ensure_ascii=False)
    sys.stdout.write(out)
    sys.stdout.flush()


if __name__ == "__main__":
    main()
