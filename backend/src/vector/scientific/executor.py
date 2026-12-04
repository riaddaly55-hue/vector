"""Runs computations in the worker process, under a wall-clock timeout, with cancellation.

This is the only module of ``vector.scientific`` that starts a process. Each computation gets
a fresh ``python -I -m vector.scientific.worker`` with an empty environment (only thread caps
and a fixed hash seed), an empty temporary working directory and its own process group; on
timeout or cancellation the whole group is killed. Output is read with a size cap. The parent
never imports the scientific libraries.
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
from typing import Any

from vector.scientific.errors import ComputeError
from vector.scientific.limits import ComputeLimits

ENV = {
    "PATH": os.defpath,
    "LANG": "C.UTF-8",
    "PYTHONHASHSEED": "0",  # deterministic set/dict ordering inside SymPy
    "PYTHONDONTWRITEBYTECODE": "1",
    "OPENBLAS_NUM_THREADS": "1",  # one thread: bounded memory, deterministic reductions
    "OMP_NUM_THREADS": "1",
    "MKL_NUM_THREADS": "1",
    "NUMEXPR_NUM_THREADS": "1",
}


class WorkerExecutor:
    def __init__(self, python: str | None = None, *, max_parallel: int = 1) -> None:
        self.python = python or sys.executable
        self._sem = asyncio.Semaphore(max(1, max_parallel))

    async def run(
        self,
        request: dict[str, Any],
        limits: ComputeLimits,
        cancel: asyncio.Event | None = None,
    ) -> dict[str, Any]:
        """Run one request. Returns the worker's response; raises ``ComputeError`` for
        timeouts, cancellation, CPU or memory kills and malformed worker output."""
        async with self._sem:
            return await self._run(request, limits, cancel)

    async def _run(
        self,
        request: dict[str, Any],
        limits: ComputeLimits,
        cancel: asyncio.Event | None,
    ) -> dict[str, Any]:
        body = json.dumps(request, ensure_ascii=False).encode()
        workdir = tempfile.mkdtemp(prefix="vector-compute-")
        t0 = time.monotonic()
        proc = await asyncio.create_subprocess_exec(
            self.python,
            "-I",
            "-m",
            "vector.scientific.worker",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=workdir,
            env={**ENV, "HOME": workdir, "TMPDIR": workdir},
            start_new_session=True,
        )
        cap = limits.max_output_bytes * 2 + 65_536
        assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
        stdout, stderr = proc.stdout, proc.stderr

        async def talk() -> tuple[bytes, bytes]:
            assert proc.stdin is not None
            proc.stdin.write(body)
            with contextlib.suppress(BrokenPipeError, ConnectionResetError):
                await proc.stdin.drain()
            proc.stdin.close()
            out, err = await asyncio.gather(stdout.read(cap + 1), stderr.read(8192))
            await proc.wait()
            return out, err

        job = asyncio.ensure_future(talk())
        stop = asyncio.ensure_future(cancel.wait()) if cancel is not None else None
        reason = ""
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
            if reason or not job.done():
                self._kill(proc)
                job.cancel()
                with contextlib.suppress(asyncio.CancelledError, ProcessLookupError, OSError):
                    await job
                with contextlib.suppress(ProcessLookupError, OSError):
                    await proc.wait()
            shutil.rmtree(workdir, ignore_errors=True)
        elapsed = int((time.monotonic() - t0) * 1000)
        if reason == "timeout":
            raise ComputeError(
                "timeout",
                f"no result within {limits.timeout_s:g}s; the worker was stopped",
                wall_ms=elapsed,
            )
        if reason == "cancelled":
            raise ComputeError("cancelled", "cancelled; the worker was stopped", wall_ms=elapsed)
        out, err = job.result()
        code = proc.returncode
        if code is not None and code < 0:
            sig = -code
            if sig == signal.SIGXCPU:
                raise ComputeError(
                    "cpu_limit",
                    f"the computation used more than {limits.cpu_s} CPU seconds",
                    wall_ms=elapsed,
                )
            raise ComputeError(
                "worker_failed",
                f"the worker was killed by signal {sig}"
                + (" (possibly out of memory)" if sig == signal.SIGKILL else ""),
                wall_ms=elapsed,
            )
        if len(out) > cap:
            raise ComputeError("output_too_large", "the worker output exceeded the size cap")
        try:
            response = json.loads(out)
            if not isinstance(response, dict):
                raise ValueError("not an object")
        except ValueError as exc:
            tail = err.decode("utf-8", "replace").strip().splitlines()[-1:] or [""]
            raise ComputeError(
                "worker_failed",
                f"the worker exited with code {code} without a valid response",
                stderr=tail[0][:300],
            ) from exc
        response["wall_ms"] = elapsed
        return response

    @staticmethod
    def _kill(proc: asyncio.subprocess.Process) -> None:
        with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
            os.killpg(proc.pid, signal.SIGKILL)
        with contextlib.suppress(ProcessLookupError, OSError):
            proc.kill()

    async def probe(self, limits: ComputeLimits) -> dict[str, Any]:
        """Start a worker that only reports which isolation properties it could enforce."""
        return await self.run({"operation": "_probe", "limits": limits.model_dump()}, limits)
