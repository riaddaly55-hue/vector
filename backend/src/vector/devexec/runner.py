"""Start one bounded process: fixed argv, confined cwd, scrubbed env, timeout, output cap,
rlimits and (best-effort) no network.

The child is started through a small launcher (``python -I -S -c _LAUNCHER``) that applies the
limits to itself and then ``execv``s the real program, so nothing runs in the parent between
``fork`` and ``exec`` (no ``preexec_fn``, which is unsafe in a threaded server). The launcher
reports which limits it could apply on a private status pipe that closes at ``exec``.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import shutil
import signal
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# Variables a child may receive. Everything else (tokens, keys, proxies, VECTOR_*, cloud
# credentials, SSH agent sockets) is dropped.
SAFE_ENV: dict[str, str] = {
    "LANG": "C.UTF-8",
    "LC_ALL": "C.UTF-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONHASHSEED": "0",
    "PYTHONNOUSERSITE": "1",
    "PYTHONUNBUFFERED": "1",
    "CI": "1",
    "NO_COLOR": "1",
    "TERM": "dumb",
    "GIT_TERMINAL_PROMPT": "0",
}

_LAUNCHER = r"""
import json, os, sys
spec = json.loads(sys.argv[1]); fd = int(sys.argv[2]); argv = sys.argv[3:]
report = {"limits": {}, "network": "not_requested"}
try:
    import resource
    for name, value in spec["rlimits"].items():
        which = getattr(resource, name, None)
        if which is None:
            report["limits"][name] = "unavailable"; continue
        try:
            soft, hard = resource.getrlimit(which)
            new_hard = value if hard == resource.RLIM_INFINITY or hard > value else hard
            new_soft = min(value, new_hard) if new_hard != resource.RLIM_INFINITY else value
            if name == "RLIMIT_CPU" and new_hard != resource.RLIM_INFINITY:
                new_hard = max(new_hard, new_soft + 1)
            resource.setrlimit(which, (new_soft, new_hard))
            report["limits"][name] = new_soft
        except (OSError, ValueError) as exc:
            report["limits"][name] = "failed: " + str(exc)
except ImportError:
    report["limits"] = {"all": "unavailable (no resource module)"}
if spec.get("isolate_network"):
    report["network"] = "not_isolated"
    unshare = getattr(os, "unshare", None)
    if unshare is not None and sys.platform.startswith("linux"):
        uid, gid = os.getuid(), os.getgid()
        try:
            unshare(os.CLONE_NEWUSER | os.CLONE_NEWNET)
        except OSError as exc:
            report["network"] = "not_isolated: " + (exc.strerror or str(exc))
        else:
            report["network"] = "isolated"
            try:
                try:
                    with open("/proc/self/setgroups", "w") as f:
                        f.write("deny")
                except OSError:
                    pass
                with open("/proc/self/uid_map", "w") as f:
                    f.write("%d %d 1" % (uid, uid))
                with open("/proc/self/gid_map", "w") as f:
                    f.write("%d %d 1" % (gid, gid))
            except OSError as exc:
                report["id_map"] = "failed: " + (exc.strerror or str(exc))
    else:
        report["network"] = "not_isolated: no network namespaces on this platform"
os.write(fd, (json.dumps(report) + "\n").encode())
os.set_inheritable(fd, False)
try:
    os.execv(argv[0], argv)
except OSError as exc:
    os.write(fd, (json.dumps({"exec_error": exc.strerror or str(exc)}) + "\n").encode())
    os._exit(127)
"""


class ExecError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class ExecLimits:
    timeout_s: float = 120.0
    max_output_bytes: int = 1_000_000  # kept (head + tail)
    kill_after_output_bytes: int = 16_000_000  # total output after which the process is killed
    cpu_s: int = 300
    memory_mb: int | None = 2048  # RLIMIT_AS (address space); None: not limited
    data_mb: int | None = None  # RLIMIT_DATA, for runtimes that reserve address space
    file_size_mb: int = 256
    open_files: int = 1024
    isolate_network: bool = True


@dataclass
class ExecResult:
    argv: list[str]
    cwd: str
    status: str  # completed | timeout | output_limit | cpu_limit | killed | cancelled
    exit_code: int | None
    signal: int | None
    duration_ms: int
    output: str
    output_bytes: int
    truncated: bool
    enforced: dict[str, Any] = field(default_factory=dict)
    env_keys: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "argv": self.argv,
            "cwd": self.cwd,
            "status": self.status,
            "exit_code": self.exit_code,
            "signal": self.signal,
            "duration_ms": self.duration_ms,
            "output_bytes": self.output_bytes,
            "truncated": self.truncated,
            "enforced": self.enforced,
            "env_keys": self.env_keys,
        }


def scrubbed_env(
    home: str, *, path_dirs: list[str], extra: dict[str, str] | None = None
) -> dict[str, str]:
    """A fresh environment from the allowlist; nothing is inherited from the server."""
    dirs: list[str] = []
    for d in [*path_dirs, *os.defpath.split(os.pathsep)]:
        if d and d not in dirs:
            dirs.append(d)
    env = {**SAFE_ENV, "PATH": os.pathsep.join(dirs), "HOME": home, "TMPDIR": home}
    for k, v in (extra or {}).items():
        if "\x00" in k or "\x00" in v or "=" in k:
            raise ExecError("invalid_env", "environment names and values must be plain text")
        env[k] = v
    return env


def resolve_program(name: str) -> str:
    """Absolute path of an executable found on the server's PATH (never a relative name)."""
    if os.path.isabs(name):
        if os.access(name, os.X_OK):
            return name
        raise ExecError("program_not_found", f"{name} is not executable")
    found = shutil.which(name)
    if found is None:
        raise ExecError("program_not_found", f"{name!r} is not installed on this machine")
    return found


class _Capture:
    """Keeps the first part and the last part of the output, counting everything."""

    def __init__(self, limit: int) -> None:
        self.head_limit = max(0, limit - min(limit // 2, 65_536))
        self.tail_limit = limit - self.head_limit
        self.head = bytearray()
        self.tail = bytearray()
        self.total = 0

    def add(self, chunk: bytes) -> None:
        self.total += len(chunk)
        room = self.head_limit - len(self.head)
        if room > 0:
            self.head += chunk[:room]
            chunk = chunk[room:]
        if chunk and self.tail_limit:
            self.tail += chunk
            if len(self.tail) > self.tail_limit:
                del self.tail[: len(self.tail) - self.tail_limit]

    @property
    def truncated(self) -> bool:
        return self.total > len(self.head) + len(self.tail)

    def text(self) -> str:
        body = bytes(self.head)
        if self.truncated:
            omitted = self.total - len(self.head) - len(self.tail)
            body += f"\n[... {omitted} bytes omitted ...]\n".encode()
        body += bytes(self.tail)
        return body.decode("utf-8", "replace")


def _kill(pid: int) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
        os.killpg(pid, signal.SIGKILL)
    with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
        os.kill(pid, signal.SIGKILL)


def _read_status(fd: int) -> list[dict[str, Any]]:
    data = b""
    try:
        while len(data) < 65_536:
            chunk = os.read(fd, 4096)
            if not chunk:
                break
            data += chunk
    finally:
        os.close(fd)
    out = []
    for line in data.decode("utf-8", "replace").splitlines():
        with contextlib.suppress(ValueError):
            item = json.loads(line)
            if isinstance(item, dict):
                out.append(item)
    return out


async def run(
    argv: list[str],
    *,
    cwd: Path,
    limits: ExecLimits,
    env: dict[str, str] | None = None,
    path_dirs: list[str] | None = None,
    cancel: asyncio.Event | None = None,
) -> ExecResult:
    """Run ``argv`` (``argv[0]`` absolute) in ``cwd``. Raises ``ExecError`` only when nothing
    could be started; every started process yields an ``ExecResult``."""
    if not argv or not os.path.isabs(argv[0]):
        raise ExecError("invalid_argv", "argv[0] must be an absolute executable path")
    if any("\x00" in a for a in argv):
        raise ExecError("invalid_argv", "arguments must not contain NUL bytes")
    if not os.path.isdir(cwd):  # noqa: ASYNC240 - one stat before starting the process
        raise ExecError("invalid_cwd", "the working directory does not exist")
    home = tempfile.mkdtemp(prefix="vector-exec-")
    child_env = env if env is not None else scrubbed_env(home, path_dirs=path_dirs or [])
    child_env = {**child_env, "HOME": home, "TMPDIR": home}
    rl: dict[str, int] = {
        "RLIMIT_CPU": int(limits.cpu_s),
        "RLIMIT_FSIZE": int(limits.file_size_mb) * 1024 * 1024,
        "RLIMIT_CORE": 0,
        "RLIMIT_NOFILE": int(limits.open_files),
    }
    if limits.memory_mb:
        rl["RLIMIT_AS"] = int(limits.memory_mb) * 1024 * 1024
    if limits.data_mb:
        rl["RLIMIT_DATA"] = int(limits.data_mb) * 1024 * 1024
    spec = json.dumps({"rlimits": rl, "isolate_network": limits.isolate_network})
    r, w = os.pipe()
    t0 = time.monotonic()
    try:
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-I",
            "-S",
            "-c",
            _LAUNCHER,
            spec,
            str(w),
            *argv,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            cwd=str(cwd),
            env=child_env,
            start_new_session=True,
            pass_fds=(w,),
        )
    except BaseException:
        os.close(r)
        os.close(w)
        shutil.rmtree(home, ignore_errors=True)
        raise
    os.close(w)
    status_task = asyncio.ensure_future(asyncio.to_thread(_read_status, r))
    cap = _Capture(limits.max_output_bytes)
    reason = ""
    assert proc.stdout is not None
    stdout = proc.stdout

    async def read() -> None:
        nonlocal reason
        while True:
            chunk = await stdout.read(65_536)
            if not chunk:
                break
            cap.add(chunk)
            if cap.total > limits.kill_after_output_bytes:
                reason = "output_limit"
                _kill(proc.pid)
                break

    async def pump() -> None:
        reader = asyncio.ensure_future(read())
        # Process.wait() also waits for the pipes to close, so watch the exit status itself
        while proc.returncode is None and not reader.done():
            await asyncio.wait({reader}, timeout=0.05)
        if not reader.done():
            # the program has exited but something it started still holds the output pipe:
            # stop the rest of its process group, then drain what is left
            _kill(proc.pid)
            try:
                await asyncio.wait_for(reader, 5.0)
            except TimeoutError:
                reader.cancel()
        await proc.wait()

    job = asyncio.ensure_future(pump())
    stop = asyncio.ensure_future(cancel.wait()) if cancel is not None else None
    try:
        waiters: set[asyncio.Future[Any]] = {job} | ({stop} if stop else set())
        done, _ = await asyncio.wait(
            waiters, timeout=limits.timeout_s, return_when=asyncio.FIRST_COMPLETED
        )
        if job not in done:
            reason = "cancelled" if stop is not None and stop in done else "timeout"
    finally:
        if stop is not None:
            stop.cancel()
        if reason in ("timeout", "cancelled") or not job.done():
            _kill(proc.pid)
            job.cancel()
            with contextlib.suppress(asyncio.CancelledError, ProcessLookupError, OSError):
                await job
        if proc.returncode is None:
            _kill(proc.pid)
            with contextlib.suppress(ProcessLookupError, OSError, asyncio.CancelledError):
                await asyncio.shield(proc.wait())
        # whatever the child left in its group (background processes) goes too
        _kill(proc.pid)
        shutil.rmtree(home, ignore_errors=True)
    reports = await status_task
    duration = int((time.monotonic() - t0) * 1000)
    enforced: dict[str, Any] = {}
    for item in reports:
        if "exec_error" in item:
            raise ExecError("exec_failed", f"could not start {argv[0]}: {item['exec_error']}")
        enforced.update(item)
    code = proc.returncode
    sig = -code if code is not None and code < 0 else None
    status = reason or "completed"
    if not reason and sig == signal.SIGXCPU:
        status = "cpu_limit"
    elif not reason and sig is not None:
        status = "killed"
    return ExecResult(
        argv=list(argv),
        cwd=str(cwd),
        status=status,
        exit_code=code if code is not None and code >= 0 else None,
        signal=sig,
        duration_ms=duration,
        output=cap.text(),
        output_bytes=cap.total,
        truncated=cap.truncated,
        enforced=enforced,
        env_keys=sorted(child_env),
    )
