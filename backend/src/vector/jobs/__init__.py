"""Durable background jobs (local SQLite adapter of the JobQueue port, ADR-0003, ADR-0031).

A job is a row in the ``job`` table. Work is handed to exactly one worker through a lease taken
inside an IMMEDIATE transaction; a worker renews the lease while it runs. When the process that
held a lease is gone (a restart) or the lease expired, ``JobQueue.recover`` decides per job kind:
a kind registered as safe to re-run is queued again (up to ``max_attempts``); any other kind is
marked ``interrupted`` and its owner (for example the Mission Engine) reconciles it.

Nothing here decides *what* may run: handlers call the tool service and Guardian as before.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import socket
import uuid
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from vector.persistence.models import JobRow
from vector.persistence.ports import Store

log = logging.getLogger(__name__)

TERMINAL = frozenset({"succeeded", "failed", "cancelled", "interrupted"})
Handler = Callable[[JobRow], Awaitable[dict[str, Any] | None]]


class JobError(Exception):
    def __init__(self, code: str, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable


def process_owner() -> str:
    return f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"


class JobQueue:
    def __init__(
        self,
        store: Store,
        *,
        clock: Callable[[], datetime] | None = None,
        owner: str | None = None,
        lease_s: float = 60.0,
    ) -> None:
        self.store = store
        self._clock = clock or (lambda: datetime.now(UTC))
        self.owner = owner or process_owner()
        self.lease = timedelta(seconds=lease_s)
        self.wakeup = asyncio.Event()

    # ---- producers ---------------------------------------------------------------------------
    def enqueue(
        self,
        kind: str,
        payload: Mapping[str, Any] | None = None,
        *,
        dedup_key: str | None = None,
        max_attempts: int = 1,
        priority: int = 0,
        delay_s: float = 0.0,
    ) -> tuple[JobRow, bool]:
        """The new job and True, or the active job with the same ``dedup_key`` and False."""
        now = self._clock()
        row = JobRow(
            id=f"job_{uuid.uuid4().hex}",
            kind=kind,
            payload=dict(payload or {}),
            status="queued",
            priority=priority,
            max_attempts=max(1, max_attempts),
            dedup_key=dedup_key,
            run_after=now + timedelta(seconds=delay_s),
            created_at=now,
            updated_at=now,
        )
        with self.store.transaction() as uow:
            if uow.jobs.insert_job(row):
                created = True
            else:
                existing = uow.jobs.active_job(dedup_key or "")
                assert existing is not None
                row, created = existing, False
        if created:
            self.wakeup.set()
        return row, created

    # ---- workers -----------------------------------------------------------------------------
    def claim(self, kinds: Sequence[str]) -> JobRow | None:
        now = self._clock()
        with self.store.transaction() as uow:
            return uow.jobs.claim_job(
                kinds=kinds, owner=self.owner, now=now, lease_until=now + self.lease
            )

    def claim_id(self, job_id: str) -> JobRow:
        """Claim one specific queued job for this process (run it now, in process)."""
        now = self._clock()
        with self.store.transaction() as uow:
            job = uow.jobs.get_job(job_id)
            if job is None or job.status != "queued":
                raise JobError("not_queued", f"job {job_id} is not queued")
            claimed = job.model_copy(
                update={
                    "status": "running",
                    "attempts": job.attempts + 1,
                    "lease_owner": self.owner,
                    "lease_until": now + self.lease,
                    "started_at": now,
                    "updated_at": now,
                }
            )
            uow.jobs.update_job(claimed)
        return claimed

    def heartbeat(self, job_id: str) -> bool:
        now = self._clock()
        with self.store.transaction() as uow:
            job = uow.jobs.get_job(job_id)
            if job is None or job.status != "running" or job.lease_owner != self.owner:
                return False
            uow.jobs.update_job(
                job.model_copy(update={"lease_until": now + self.lease, "updated_at": now})
            )
        return True

    def _finish(self, job_id: str, **update: Any) -> JobRow | None:
        now = self._clock()
        with self.store.transaction() as uow:
            job = uow.jobs.get_job(job_id)
            if job is None or job.status in TERMINAL:
                return job
            new = job.model_copy(
                update={"lease_owner": None, "lease_until": None, "updated_at": now, **update}
            )
            uow.jobs.update_job(new)
        return new

    def complete(self, job_id: str, result: Mapping[str, Any] | None = None) -> JobRow | None:
        return self._finish(
            job_id, status="succeeded", result=dict(result or {}), finished_at=self._clock()
        )

    def fail(self, job_id: str, error: Mapping[str, Any], *, retryable: bool) -> JobRow | None:
        """Retry with exponential backoff while attempts remain and the error is retryable."""
        job = self.get(job_id)
        if job is None:
            return None
        if retryable and job.attempts < job.max_attempts:
            delay = min(300.0, 2.0**job.attempts)
            row = self._finish(
                job_id,
                status="queued",
                error=dict(error),
                run_after=self._clock() + timedelta(seconds=delay),
            )
            self.wakeup.set()
            return row
        return self._finish(job_id, status="failed", error=dict(error), finished_at=self._clock())

    def cancel(self, job_id: str) -> JobRow | None:
        return self._finish(job_id, status="cancelled", finished_at=self._clock())

    # ---- reading -----------------------------------------------------------------------------
    def get(self, job_id: str) -> JobRow | None:
        with self.store.read() as uow:
            return uow.jobs.get_job(job_id)

    def jobs(
        self,
        *,
        statuses: Sequence[str] | None = None,
        kinds: Sequence[str] | None = None,
        limit: int = 100,
    ) -> list[JobRow]:
        with self.store.read() as uow:
            return list(uow.jobs.jobs(statuses=statuses, kinds=kinds, limit=limit))

    # ---- after a restart ---------------------------------------------------------------------
    def recover(self, rerunnable: Iterable[str] = ()) -> list[tuple[JobRow, str]]:
        """Settle jobs left ``running`` by a process that is gone. A kind in ``rerunnable`` with
        attempts left is queued again; every other one becomes ``interrupted``. Jobs leased by
        this process are left alone. Returns (job, new status) pairs."""
        safe = set(rerunnable)
        now = self._clock()
        out: list[tuple[JobRow, str]] = []
        with self.store.transaction() as uow:
            for job in uow.jobs.jobs(statuses=["running"], limit=10_000):
                if job.lease_owner == self.owner:
                    continue
                if job.kind in safe and job.attempts < job.max_attempts:
                    status, extra = "queued", {"run_after": now}
                else:
                    status, extra = "interrupted", {"finished_at": now}
                new = job.model_copy(
                    update={
                        "status": status,
                        "lease_owner": None,
                        "lease_until": None,
                        "updated_at": now,
                        "error": {
                            "code": "interrupted",
                            "message": f"the process running this job ({job.lease_owner}) "
                            "stopped before it finished",
                        },
                        **extra,
                    }
                )
                uow.jobs.update_job(new)
                out.append((new, status))
        if out:
            self.wakeup.set()
        return out


async def hold(queue: JobQueue, job: JobRow, work: Awaitable[Any]) -> Any:
    """Await ``work`` for a job this process claimed: renew its lease meanwhile, then record the
    outcome on the job (a ``dict`` result is stored). Exceptions are recorded and re-raised."""

    async def beat() -> None:
        period = max(0.05, queue.lease.total_seconds() / 3)
        while True:
            await asyncio.sleep(period)
            if not queue.heartbeat(job.id):
                return

    renew = asyncio.get_running_loop().create_task(beat())
    try:
        result = await work
    except JobError as exc:
        queue.fail(
            job.id, {"code": exc.code, "message": exc.message[:300]}, retryable=exc.retryable
        )
        raise
    except asyncio.CancelledError:
        queue.fail(job.id, {"code": "cancelled", "message": "worker stopped"}, retryable=False)
        raise
    except Exception as exc:
        queue.fail(job.id, {"code": "error", "message": str(exc)[:300]}, retryable=False)
        raise
    else:
        queue.complete(job.id, result if isinstance(result, dict) else {})
        return result
    finally:
        renew.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await renew


@dataclass
class Worker:
    """Runs claimed jobs in this process: one asyncio task per job, renewing its lease."""

    queue: JobQueue
    concurrency: int = 2
    poll_s: float = 1.0
    handlers: dict[str, Handler] = field(default_factory=dict)
    running: dict[str, asyncio.Task[Any]] = field(default_factory=dict)
    alone: dict[str, str] = field(default_factory=dict)  # kind that runs one at a time: job
    _stop: bool = False

    def register(self, kind: str, handler: Handler, *, alone: bool = False) -> None:
        """``alone``: never two of this kind at once, so other kinds keep a free place."""
        self.handlers[kind] = handler
        if alone:
            self.alone[kind] = ""

    def start_now(self, job: JobRow) -> asyncio.Task[Any]:
        """Run a job this process has just claimed (see ``JobQueue.claim_id``)."""
        task = asyncio.get_running_loop().create_task(self._execute(job))
        self.running[job.id] = task
        if job.kind in self.alone:
            self.alone[job.kind] = job.id

        def done(_t: Any) -> None:
            self.running.pop(job.id, None)
            if self.alone.get(job.kind) == job.id:
                self.alone[job.kind] = ""
                self.queue.wakeup.set()

        task.add_done_callback(done)
        return task

    async def _execute(self, job: JobRow) -> None:
        handler = self.handlers.get(job.kind)
        if handler is None:
            self.queue.fail(job.id, {"code": "no_handler", "message": job.kind}, retryable=False)
            return
        try:
            await hold(self.queue, job, handler(job))
        except Exception:  # already recorded on the job by ``hold``
            log.warning("job %s (%s) did not succeed", job.id, job.kind, exc_info=True)

    async def run(self) -> None:
        """Poll for queued jobs of the registered kinds until ``stop``."""
        while not self._stop:
            if len(self.running) < self.concurrency:
                job = self.queue.claim(sorted(k for k in self.handlers if not self.alone.get(k)))
                if job is not None:
                    self.start_now(job)
                    continue
            self.queue.wakeup.clear()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.queue.wakeup.wait(), timeout=self.poll_s)

    def stop(self) -> None:
        self._stop = True
        self.queue.wakeup.set()
