"""The computation worker: a separate, short-lived, resource-limited process.

    python -I -m vector.scientific.worker   < request.json   > response.json

The parent (``vector.scientific.executor``) starts one worker per computation with an empty
environment and an empty temporary working directory, sends one JSON request on stdin and
reads one JSON response from stdout. Before reading anything else the worker:

1. tries to enter new user and network namespaces (no network interface at all) and reports
   whether that worked: on systems that forbid it, network isolation is reported as *not
   enforced by the operating system*;
2. sets resource limits: address space (RLIMIT_AS), CPU seconds (RLIMIT_CPU), no file writes
   (RLIMIT_FSIZE=0), no core dumps, a small number of open files, no new processes
   (RLIMIT_NPROC=0, not effective for root);
3. installs an audit hook that refuses sockets, process creation, file writes and removals.
   Audit hooks are a tripwire, not a security boundary: the boundary is that the worker only
   runs the fixed operations of ``vector.scientific.catalog`` on validated data.

It never executes code from the request. Optional libraries are imported only after the
limits are in place, and only those the requested operation needs.
"""

from __future__ import annotations

import json
import os
import resource
import signal
import sys
import time
from typing import Any

MAX_REQUEST = 2_000_000
_BLOCKED_PREFIXES = (
    "socket.",
    "subprocess.",
    "os.exec",
    "os.spawn",
    "os.posix_spawn",
    "os.fork",
    "os.forkpty",
    "os.system",
    "os.kill",
    "os.killpg",
    "os.remove",
    "os.rename",
    "os.rmdir",
    "os.mkdir",
    "os.symlink",
    "os.link",
    "os.chmod",
    "os.chown",
    "os.truncate",
    "os.putenv",
    "os.unsetenv",
    "shutil.",
    "pty.",
    "webbrowser.",
    "urllib.",
    "http.client.",
    "ftplib.",
    "smtplib.",
    "sqlite3.",
    "ctypes.dlopen",
    "ctypes.call_function",
)


class IsolationViolation(PermissionError):
    """Raised by the audit hook. A PermissionError, so library code that tolerates a denied
    operation (for example bytecode caching) carries on without it."""


def _audit(event: str, args: tuple[Any, ...]) -> None:
    if event.startswith(_BLOCKED_PREFIXES):
        raise IsolationViolation(f"blocked by the compute worker policy: {event}")
    if event == "open" and len(args) >= 2:
        mode, flags = args[1], args[2] if len(args) > 2 else 0
        writing = (isinstance(mode, str) and any(c in mode for c in "wax+")) or (
            isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT)
        )
        if writing:
            raise IsolationViolation("blocked by the compute worker policy: file write")


def isolate(memory_mb: int, cpu_s: int) -> dict[str, str]:
    report: dict[str, str] = {}
    # 1. network: new user + network namespace (no interfaces); must happen while
    #    single-threaded, i.e. before NumPy/OpenBLAS start threads
    flags = os.CLONE_NEWNET if os.geteuid() == 0 else os.CLONE_NEWUSER | os.CLONE_NEWNET
    try:
        os.unshare(flags)
        report["network"] = "enforced: the worker runs in an empty network namespace"
    except (OSError, AttributeError) as exc:
        report["network"] = (
            f"not enforced by the operating system ({type(exc).__name__}: namespaces "
            "unavailable); audit-hook tripwire only"
        )
    # 2. resource limits
    signal.signal(signal.SIGXFSZ, signal.SIG_IGN)  # a write fails with an error, no kill
    limits = {
        "memory": (
            resource.RLIMIT_AS,
            memory_mb * 1024 * 1024,
            f"address space limited to {memory_mb} MB (RLIMIT_AS)",
        ),
        "cpu": (resource.RLIMIT_CPU, cpu_s, f"{cpu_s} CPU seconds (RLIMIT_CPU)"),
        "file_writes": (
            resource.RLIMIT_FSIZE,
            0,
            "blocked: maximum file size 0 (RLIMIT_FSIZE); audit hook refuses "
            "opening files for writing, removal and renames",
        ),
        "core_dumps": (resource.RLIMIT_CORE, 0, "disabled"),
        "open_files": (resource.RLIMIT_NOFILE, 64, "at most 64 (RLIMIT_NOFILE)"),
    }
    for key, (which, value, text) in limits.items():
        try:
            hard = value + 1 if which == resource.RLIMIT_CPU else value
            resource.setrlimit(which, (value, hard))
            report[key] = text
        except (OSError, ValueError) as exc:
            report[key] = f"not enforced ({type(exc).__name__})"
    try:
        resource.setrlimit(resource.RLIMIT_NPROC, (0, 0))
        report["processes"] = (
            "blocked: RLIMIT_NPROC=0 and the audit hook refuses process creation"
            if os.geteuid() != 0
            else "audit hook refuses process creation (RLIMIT_NPROC does not apply to root)"
        )
    except (OSError, ValueError):
        report["processes"] = "audit hook refuses process creation"
    report["filesystem_reads"] = (
        "not restricted by the operating system; the worker accepts no file paths"
    )
    report["environment"] = "empty environment, empty temporary working directory"
    report["arbitrary_code"] = "disabled: only the fixed catalogue of operations runs"
    return report


PRELOAD = {
    "symbolic": ("sympy",),
    "numerical": ("numpy", "scipy.optimize", "scipy.integrate"),
    "statistics": (),
    "units": ("pint",),
}


def arm(module: str, report: dict[str, str]) -> None:
    """Import what the operation needs (with the resource limits already in force), then
    install the audit hook for the computation itself."""
    import importlib
    import importlib.util

    for name in PRELOAD.get(module, ()):
        try:
            if importlib.util.find_spec(name.split(".")[0]) is not None:
                importlib.import_module(name)
        except ImportError:
            pass  # reported by the operation as dependency_unavailable
    if module == "statistics":
        for name in ("numpy", "scipy.stats"):
            try:
                if importlib.util.find_spec(name.split(".")[0]) is not None:
                    importlib.import_module(name)
            except ImportError:
                pass
    sys.addaudithook(_audit)
    report["audit_hook"] = (
        "installed before the computation: sockets, processes, file writes and removals "
        "are refused (a tripwire, not a security boundary)"
    )


def probe(report: dict[str, str]) -> dict[str, str]:
    """Actually try what the isolation should prevent, and report what happened."""
    import socket

    tests: dict[str, str] = {}
    try:
        with socket.create_connection(("192.0.2.1", 9), timeout=1):
            tests["network_connect"] = "SUCCEEDED (not isolated)"
    except OSError as exc:
        tests["network_connect"] = f"refused before the audit hook: {exc.strerror or exc}"
    arm("probe", report)
    try:
        with open("probe.txt", "w") as fh:
            fh.write("x")
        tests["file_write"] = "SUCCEEDED (not isolated)"
    except OSError as exc:
        tests["file_write"] = f"refused: {exc}"
    try:
        socket.socket()
        tests["socket_after_hook"] = "SUCCEEDED (not isolated)"
    except OSError as exc:
        tests["socket_after_hook"] = f"refused: {exc}"
    try:
        pid = os.fork()
        if pid == 0:  # pragma: no cover - only if the hook failed
            os._exit(0)
        os.waitpid(pid, 0)
        tests["process"] = "SUCCEEDED (not isolated)"
    except OSError as exc:
        tests["process"] = f"refused: {exc}"
    return tests


def _error(code: str, message: str, **detail: Any) -> dict[str, Any]:
    return {"ok": False, "error": {"code": code, "message": message[:1000], **detail}}


def _libraries() -> dict[str, str]:
    import importlib.metadata
    import platform

    out = {"python": platform.python_version()}
    for name in ("sympy", "mpmath", "numpy", "scipy", "pint"):
        if name in sys.modules:
            try:
                out[name] = importlib.metadata.version(name)
            except importlib.metadata.PackageNotFoundError:  # pragma: no cover
                out[name] = "unknown"
    return out


def handle(request: dict[str, Any], isolation: dict[str, str]) -> dict[str, Any]:
    # imports after isolation: nothing heavy has been loaded before this point
    import importlib

    from pydantic import ValidationError

    from vector.scientific.catalog import OPERATIONS
    from vector.scientific.errors import ComputeError
    from vector.scientific.limits import ComputeLimits
    from vector.scientific.verify import summarise

    t0 = time.perf_counter()
    name = request.get("operation")
    if name == "_probe":
        return {
            "ok": True,
            "isolation": isolation,
            "tests": probe(isolation),
            "libraries": _libraries(),
        }
    op = OPERATIONS.get(str(name))
    if op is None:
        return _error("unsupported_operation", f"unknown operation {name!r}")
    try:
        limits = ComputeLimits.model_validate(request.get("limits") or {})
        spec = op.spec.model_validate(request.get("params") or {})
        module = importlib.import_module(f"vector.scientific.ops.{op.module}")
        arm(op.module, isolation)
        result = getattr(module, op.function)(spec, limits)
        verification = summarise(result.checks)
        response: dict[str, Any] = {
            "ok": True,
            "output": result.output,
            "method": result.method,
            "verification": verification.model_dump(mode="json"),
            "normalized": result.normalized,
            "assumptions": result.assumptions,
            "warnings": result.warnings,
            "limitations": result.limitations,
            "precision": result.precision,
            "convergence": result.convergence,
            "input_units": result.input_units,
            "output_units": result.output_units,
        }
    except ComputeError as exc:
        response = _error(exc.code, exc.message, **exc.detail)
    except ValidationError as exc:
        response = _error(
            "invalid_request",
            "the request does not match the operation's schema",
            errors=[f"{'.'.join(str(x) for x in e['loc'])}: {e['msg']}" for e in exc.errors()][:10],
        )
    except MemoryError:
        response = _error("memory_limit", "the computation exceeded the memory limit")
    except RecursionError:
        response = _error("limit_exceeded", "the computation recursed too deeply")
    except IsolationViolation as exc:
        response = _error("isolation_violation", str(exc))
    except (ArithmeticError, ValueError, TypeError) as exc:
        response = _error("numerical_error", f"{type(exc).__name__}: {exc}"[:300])
    except Exception as exc:  # a library bug must not leak a traceback to the caller
        response = _error("internal_error", f"unexpected {type(exc).__name__}")
    response["duration_ms"] = int((time.perf_counter() - t0) * 1000)
    response["isolation"] = isolation
    response["libraries"] = _libraries()
    return response


def main() -> int:
    raw = sys.stdin.buffer.read(MAX_REQUEST + 1)
    if len(raw) > MAX_REQUEST:
        out = _error("limit_exceeded", "the request is too large")
    else:
        try:
            request = json.loads(raw)
            if not isinstance(request, dict):
                raise ValueError("not an object")
        except ValueError:
            request = None
        if request is None:
            out = _error("invalid_request", "the request is not a JSON object")
        else:
            lim = request.get("limits") or {}
            isolation = isolate(int(lim.get("memory_mb", 768)), int(lim.get("cpu_s", 12)))
            sys.setrecursionlimit(4000)
            out = handle(request, isolation)
            cap = int(lim.get("max_output_bytes", 200_000))
            body = json.dumps(out, ensure_ascii=False, default=str)
            if len(body.encode()) > cap:
                out = _error("output_too_large", f"the result is larger than {cap} bytes")
                out["isolation"] = isolation
    sys.stdout.write(json.dumps(out, ensure_ascii=False, default=str))
    sys.stdout.flush()
    return 0


if __name__ == "__main__":  # pragma: no cover - run as a separate process
    raise SystemExit(main())
