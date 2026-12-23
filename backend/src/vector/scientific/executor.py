"""Runs computations in the worker process, under a wall-clock timeout, with cancellation.

This is the only module of ``vector.scientific`` that starts a process. Each computation gets
a fresh ``python -I -m vector.scientific.worker`` with an empty environment (only thread caps
and a fixed hash seed), an empty temporary working directory and its own process group; on
timeout or cancellation the whole group is killed. Output is read with a size cap. The parent
never imports the scientific libraries.

Governance (per-process rlimits do not protect the application on their own):

* an executor runs at most ``max_parallel`` workers at once and keeps the sum of their
  address-space limits under ``aggregate_memory_mb``;
* at most ``max_queue`` further requests may wait for a slot, each for at most
  ``queue_timeout_s``; beyond that a request fails at once with ``capacity_exhausted``
  (nothing is started, nothing waits without bound);
* across every executor of the process at most ``HARD_CAP`` workers are alive;
* every live worker's process group is tracked, so ``kill_all`` (called when the application
  closes) leaves no worker behind.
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
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from vector.scientific.errors import ComputeError
from vector.scientific.limits import ComputeLimits


class ProcessLimits(Protocol):
    """What the executor reads from a limits object (``ComputeLimits`` or the forge limits)."""

    @property
    def timeout_s(self) -> float: ...
    @property
    def cpu_s(self) -> int: ...
    @property
    def memory_mb(self) -> int: ...
    @property
    def max_output_bytes(self) -> int: ...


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


async def _read_capped(stream: asyncio.StreamReader, limit: int) -> bytes:
    """Read until EOF or ``limit`` bytes. (``StreamReader.read(n)`` returns as soon as any data
    is available, so a single call truncates outputs larger than one pipe chunk.)"""
    chunks: list[bytes] = []
    size = 0
    while size < limit:
        chunk = await stream.read(min(65_536, limit - size))
        if not chunk:
            break
        chunks.append(chunk)
        size += len(chunk)
    return b"".join(chunks)


HARD_CAP = 4  # live workers in the whole process, whatever the executors' settings
_LOCK = threading.Lock()
_LIVE: dict[int, int] = {}  # pid -> process group of every live worker in this process
_STARTING = [0]  # slots granted whose process is not yet in _LIVE


@dataclass(frozen=True)
class Spare:
    proc: asyncio.subprocess.Process
    workdir: str
    timer: asyncio.TimerHandle


class WorkerExecutor:
    def __init__(
        self,
        python: str | None = None,
        *,
        max_parallel: int = 1,
        max_queue: int = 2,
        queue_timeout_s: float = 30.0,
        aggregate_memory_mb: int | None = None,
        module: str = "vector.scientific.worker",
        collect: Callable[[str, dict[str, Any]], None] | None = None,
        warm_args: tuple[str, ...] | None = None,
        warm_idle_s: float = 600.0,
    ) -> None:
        """``module`` is the worker to run (``python -I -m <module>``). ``collect`` is called
        with the job directory and the parsed response after a successful job, before the
        directory is removed, so declared output files can be kept (the forge artifacts).

        ``warm_args`` (opt-in) keeps spare workers (one, or two with four or more CPUs, so that
        edits in quick succession each find one) started ahead of time with these extra
        arguments: it imports its engines and then waits for its request on stdin, so the next
        job skips the start-up. Isolation is unchanged: the worker applies its limits and
        namespaces only after it has read the request, exactly as a cold worker does. A spare
        never takes the last free process slot, counts as a live worker (``kill_all`` ends it)
        and is stopped after ``warm_idle_s`` without a job."""
        self.module = module
        self.collect = collect
        self.python = python or sys.executable
        self.max_parallel = max(1, min(max_parallel, HARD_CAP))
        self.max_queue = max(0, max_queue)
        self.queue_timeout_s = queue_timeout_s
        self.aggregate_memory_mb = aggregate_memory_mb
        self.warm_args = warm_args
        self.warm_idle_s = warm_idle_s
        self.cpus = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else 1
        self.spare_count = 2 if self.cpus >= 4 else 1
        self._spares: list[Spare] = []  # oldest first
        self._warming = 0  # spares being spawned
        self._generation = 0  # raised by ``close``: a spare spawned before it is stopped
        self._tasks: set[asyncio.Task[None]] = set()
        self.spares_used = 0
        self._active = 0
        self._memory = 0
        self._waiting = 0
        self.completed = 0
        self.rejected = 0

    @classmethod
    def for_limits(cls, limits: ComputeLimits, python: str | None = None) -> WorkerExecutor:
        return cls(
            python,
            max_parallel=limits.max_workers,
            max_queue=limits.max_queued,
            queue_timeout_s=limits.queue_timeout_s,
            aggregate_memory_mb=limits.aggregate_memory_mb,
        )

    # ---- capacity -----------------------------------------------------------------------

    def stats(self) -> dict[str, Any]:
        with _LOCK:
            return {
                "max_parallel": self.max_parallel,
                "max_queue": self.max_queue,
                "queue_timeout_s": self.queue_timeout_s,
                "aggregate_memory_mb": self.aggregate_memory_mb,
                "active": self._active,
                "waiting": self._waiting,
                "memory_reserved_mb": self._memory,
                "process_live_workers": len(_LIVE),
                "process_hard_cap": HARD_CAP,
                "completed": self.completed,
                "rejected": self.rejected,
            }

    @staticmethod
    def live_workers() -> list[int]:
        with _LOCK:
            return sorted(_LIVE)

    @staticmethod
    def kill_all() -> int:
        """Kill every live worker of this process (application shutdown)."""
        with _LOCK:
            groups = dict(_LIVE)
        for pid, pgid in groups.items():
            with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
                os.killpg(pgid, signal.SIGKILL)
            with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
                os.kill(pid, signal.SIGKILL)
        return len(groups)

    def _try_acquire(self, memory_mb: int) -> bool:
        with _LOCK:
            budget = self.aggregate_memory_mb
            if (
                self._active < self.max_parallel
                and (budget is None or self._memory + memory_mb <= budget)
                and len(_LIVE) + self._starting() < HARD_CAP
            ):
                self._active += 1
                self._memory += memory_mb
                _STARTING[0] += 1
                return True
            return False

    @staticmethod
    def _starting() -> int:
        return _STARTING[0]

    def _release(self, memory_mb: int) -> None:
        with _LOCK:
            self._active -= 1
            self._memory -= memory_mb

    def _reject(self, message: str) -> ComputeError:
        self.rejected += 1
        return ComputeError("capacity_exhausted", message, **self._snapshot())

    def _snapshot(self) -> dict[str, int]:
        return {"active": self._active, "waiting": self._waiting, "limit": self.max_parallel}

    async def _acquire(self, memory_mb: int, cancel: asyncio.Event | None) -> None:
        budget = self.aggregate_memory_mb
        if budget is not None and memory_mb > budget:
            raise self._reject(
                f"a worker needs {memory_mb} MB but the aggregate budget is {budget} MB"
            )
        if self._try_acquire(memory_mb):
            return
        if self._waiting >= self.max_queue:
            raise self._reject(
                "the computation workers are busy and the queue is full; try again later"
            )
        self._waiting += 1
        try:
            deadline = time.monotonic() + self.queue_timeout_s
            while not self._try_acquire(memory_mb):
                if cancel is not None and cancel.is_set():
                    raise ComputeError("cancelled", "cancelled while waiting for a worker")
                if time.monotonic() >= deadline:
                    raise self._reject(f"no worker became free within {self.queue_timeout_s:g}s")
                await asyncio.sleep(0.02)
        finally:
            self._waiting -= 1

    async def run(
        self,
        request: dict[str, Any],
        limits: ProcessLimits,
        cancel: asyncio.Event | None = None,
    ) -> dict[str, Any]:
        """Run one request. Returns the worker's response; raises ``ComputeError`` for
        exhausted capacity, timeouts, cancellation, CPU or memory kills and malformed worker
        output."""
        # a worker that starts a solver child (ccx inherits the worker's RLIMIT_AS) can use
        # its limit twice over; such limits say so with ``reserve_memory_mb``
        reserve = int(getattr(limits, "reserve_memory_mb", None) or limits.memory_mb)
        await self._acquire(reserve, cancel)
        try:
            return await self._run(request, limits, cancel)
        finally:
            self._release(reserve)
            self.completed += 1
            self._refill()

    async def _run(
        self,
        request: dict[str, Any],
        limits: ProcessLimits,
        cancel: asyncio.Event | None,
    ) -> dict[str, Any]:
        body = json.dumps(request, ensure_ascii=False).encode()
        t0 = time.monotonic()
        spare = self._take_spare()
        if self.cpus >= 4:
            self._refill()  # with fewer CPUs only after the job, so warming never slows it
        if spare is not None:
            proc, workdir = spare
            with _LOCK:
                _STARTING[0] -= 1  # the slot granted for this job is the spare, already live
        else:
            proc, workdir = await self._spawn((), granted=True)
        cap = limits.max_output_bytes * 2 + 65_536
        assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
        stdout, stderr = proc.stdout, proc.stderr

        async def talk() -> tuple[bytes, bytes]:
            assert proc.stdin is not None
            proc.stdin.write(body)
            with contextlib.suppress(BrokenPipeError, ConnectionResetError):
                await proc.stdin.drain()
            proc.stdin.close()
            out, err = await asyncio.gather(_read_capped(stdout, cap + 1), stderr.read(8192))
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
            if proc.returncode is None:  # e.g. the awaiting task itself was cancelled
                self._kill(proc)
                with contextlib.suppress(ProcessLookupError, OSError, asyncio.CancelledError):
                    await asyncio.shield(proc.wait())
            with _LOCK:
                _LIVE.pop(proc.pid, None)
            if self.collect is not None and not reason and job.done() and not job.cancelled():
                with contextlib.suppress(Exception):
                    if job.exception() is None and proc.returncode == 0:
                        parsed = json.loads(job.result()[0])
                        if isinstance(parsed, dict) and parsed.get("ok"):
                            self.collect(workdir, parsed)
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

    async def _spawn(
        self, extra: tuple[str, ...], *, granted: bool
    ) -> tuple[asyncio.subprocess.Process, str]:
        """Start a worker in a fresh job directory. ``granted``: a slot was counted in
        ``_STARTING`` for it (released here once the process is live)."""
        workdir = tempfile.mkdtemp(prefix="vector-compute-")
        try:
            proc = await asyncio.create_subprocess_exec(
                self.python,
                "-I",
                "-m",
                self.module,
                *extra,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=workdir,
                env={**ENV, "HOME": workdir, "TMPDIR": workdir},
                start_new_session=True,
            )
        except BaseException:
            if granted:
                with _LOCK:
                    _STARTING[0] -= 1
            shutil.rmtree(workdir, ignore_errors=True)
            raise
        with _LOCK:
            if granted:
                _STARTING[0] -= 1
            _LIVE[proc.pid] = proc.pid  # start_new_session: the pid is the group id
        return proc, workdir

    def _take_spare(self) -> tuple[asyncio.subprocess.Process, str] | None:
        while self._spares:
            spare = self._spares.pop(0)
            spare.timer.cancel()
            if spare.proc.returncode is None:
                self.spares_used += 1
                return spare.proc, spare.workdir
            self._discard(spare.proc, spare.workdir)
        return None

    def _discard(self, proc: asyncio.subprocess.Process, workdir: str) -> None:
        self._kill(proc)
        with _LOCK:
            _LIVE.pop(proc.pid, None)
        shutil.rmtree(workdir, ignore_errors=True)

    def _refill(self) -> None:
        """Start spares in the background while warm workers are on and slots are free."""
        if self.warm_args is None:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:  # no running loop: no spare
            return

        def expire(proc: asyncio.subprocess.Process) -> None:
            for spare in [x for x in self._spares if x.proc is proc]:
                self._spares.remove(spare)
                self._discard(spare.proc, spare.workdir)

        async def start(args: tuple[str, ...], generation: int) -> None:
            try:
                proc, workdir = await self._spawn(args, granted=True)
            finally:
                self._warming -= 1
            if generation != self._generation:  # closed meanwhile
                self._discard(proc, workdir)
                return
            timer = loop.call_later(self.warm_idle_s, expire, proc)
            self._spares.append(Spare(proc, workdir, timer))

        while len(self._spares) + self._warming < self.spare_count:
            with _LOCK:
                if len(_LIVE) + _STARTING[0] >= HARD_CAP - 1:
                    return  # a spare never takes the last free slot
                _STARTING[0] += 1
            self._warming += 1
            task = loop.create_task(start(self.warm_args, self._generation))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    def warm(self) -> None:
        """Start the spares now (e.g. when the studio opens), if warm workers are on."""
        self._refill()

    def close(self) -> list[asyncio.subprocess.Process]:
        """Stop the spare workers (returns their processes so a caller can await them)."""
        self._generation += 1
        spares, self._spares = self._spares, []
        for spare in spares:
            spare.timer.cancel()
            self._discard(spare.proc, spare.workdir)
        return [spare.proc for spare in spares]

    async def aclose(self) -> None:
        """Stop the spare workers and wait for them to exit."""
        starting = list(self._tasks)
        procs = self.close()
        await asyncio.gather(*starting, return_exceptions=True)
        for proc in procs:
            with contextlib.suppress(ProcessLookupError, OSError):
                await proc.wait()

    @staticmethod
    def _kill(proc: asyncio.subprocess.Process) -> None:
        with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
            os.killpg(proc.pid, signal.SIGKILL)
        with contextlib.suppress(ProcessLookupError, OSError):
            proc.kill()

    async def probe(self, limits: ComputeLimits) -> dict[str, Any]:
        """Start a worker that only reports which isolation properties it could enforce."""
        return await self.run({"operation": "_probe", "limits": limits.model_dump()}, limits)
