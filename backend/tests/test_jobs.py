"""Durable job queue (vector.jobs): leases, dedup, retries and recovery after a restart.

A "restart" here is what the gateway does: the database file stays, the queue object (and the
process owner id it carries) is new.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from vector.jobs import JobError, JobQueue, Worker
from vector.persistence import Database
from vector.persistence.models import JobRow


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 1, 1, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


@pytest.fixture
def db(tmp_path: Path) -> Iterator[Database]:
    database = Database.open(tmp_path / "vector.db")
    yield database
    database.close()


def test_a_job_is_stored_and_claimed_once(db: Database) -> None:
    q = JobQueue(db, owner="a")
    job, created = q.enqueue("demo", {"n": 1})
    assert created and job.status == "queued" and job.payload == {"n": 1}
    first = q.claim(["demo"])
    assert first is not None and first.id == job.id
    assert first.status == "running" and first.attempts == 1 and first.lease_owner == "a"
    assert q.claim(["demo"]) is None  # nothing else is queued
    assert JobQueue(db, owner="b").claim(["demo"]) is None  # leased: not handed out again
    done = q.complete(job.id, {"ok": True})
    assert done is not None and done.status == "succeeded" and done.result == {"ok": True}
    assert done.lease_owner is None and done.finished_at is not None
    # terminal jobs do not change again
    assert q.fail(job.id, {"code": "x"}, retryable=True) is not None
    assert q.get(job.id).status == "succeeded"  # type: ignore[union-attr]


def test_concurrent_claims_hand_each_job_to_exactly_one_worker(tmp_path: Path) -> None:
    path = tmp_path / "vector.db"
    Database.open(path).close()
    seed = Database.open(path)
    q0 = JobQueue(seed, owner="seed")
    ids = {q0.enqueue("demo", {"i": i})[0].id for i in range(40)}
    got: dict[str, list[str]] = {}
    lock = threading.Lock()

    def worker(name: str) -> None:
        conn = Database.open(path)
        q = JobQueue(conn, owner=name)
        mine: list[str] = []
        while (job := q.claim(["demo"])) is not None:
            mine.append(job.id)
        conn.close()
        with lock:
            got[name] = mine

    threads = [threading.Thread(target=worker, args=(f"w{i}",)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    seed.close()
    claimed = [j for v in got.values() for j in v]
    assert sorted(claimed) == sorted(ids)  # every job once, none twice


def test_dedup_keeps_one_active_job_per_key(db: Database) -> None:
    q = JobQueue(db, owner="a")
    a, created = q.enqueue("demo", dedup_key="k")
    b, again = q.enqueue("demo", dedup_key="k")
    assert created and not again and b.id == a.id
    q.claim(["demo"])
    q.complete(a.id)
    c, created = q.enqueue("demo", dedup_key="k")  # the key is free once the job finished
    assert created and c.id != a.id


def test_priority_and_delay_order_the_queue(db: Database) -> None:
    clock = Clock()
    q = JobQueue(db, owner="a", clock=clock)
    low, _ = q.enqueue("demo", priority=0)
    high, _ = q.enqueue("demo", priority=5)
    later, _ = q.enqueue("demo", priority=9, delay_s=30)
    assert q.claim(["demo"]).id == high.id  # type: ignore[union-attr]
    assert q.claim(["demo"]).id == low.id  # type: ignore[union-attr]
    assert q.claim(["demo"]) is None  # the delayed one is not due yet
    clock.advance(31)
    assert q.claim(["demo"]).id == later.id  # type: ignore[union-attr]
    assert q.claim(["other"]) is None and q.claim([]) is None


def test_a_retryable_failure_is_requeued_with_backoff_until_attempts_run_out(
    db: Database,
) -> None:
    clock = Clock()
    q = JobQueue(db, owner="a", clock=clock)
    job, _ = q.enqueue("demo", max_attempts=2)
    q.claim(["demo"])
    again = q.fail(job.id, {"code": "timeout"}, retryable=True)
    assert again is not None and again.status == "queued" and again.error["code"] == "timeout"
    assert q.claim(["demo"]) is None  # backoff: 2 s after the first attempt
    clock.advance(2.5)
    second = q.claim(["demo"])
    assert second is not None and second.attempts == 2
    final = q.fail(job.id, {"code": "timeout"}, retryable=True)
    assert final is not None and final.status == "failed"  # no attempts left
    other, _ = q.enqueue("demo", max_attempts=3)
    q.claim(["demo"])
    assert q.fail(other.id, {"code": "bad"}, retryable=False).status == "failed"  # type: ignore[union-attr]


def test_heartbeat_renews_only_the_owners_lease(db: Database) -> None:
    clock = Clock()
    q = JobQueue(db, owner="a", clock=clock, lease_s=10)
    job, _ = q.enqueue("demo")
    claimed = q.claim(["demo"])
    assert claimed is not None and claimed.lease_until == clock.now + timedelta(seconds=10)
    clock.advance(5)
    assert q.heartbeat(job.id)
    assert q.get(job.id).lease_until == clock.now + timedelta(seconds=10)  # type: ignore[union-attr]
    assert not JobQueue(db, owner="b", clock=clock).heartbeat(job.id)
    q.complete(job.id)
    assert not q.heartbeat(job.id)


def test_after_a_restart_safe_jobs_run_again_and_others_are_interrupted(
    tmp_path: Path,
) -> None:
    path = tmp_path / "vector.db"
    before = Database.open(path)
    q = JobQueue(before, owner="old")
    safe, _ = q.enqueue("index", max_attempts=3)
    unsafe, _ = q.enqueue("send", max_attempts=3)
    spent, _ = q.enqueue("index", max_attempts=1, dedup_key="once")
    waiting, _ = q.enqueue("index")  # never claimed: unaffected
    for _ in range(3):
        q.claim(["index", "send"])
    before.close()  # the process stops; the rows stay "running"

    after = Database.open(path)
    q2 = JobQueue(after, owner="new")
    settled = {job.id: status for job, status in q2.recover(rerunnable=["index"])}
    assert settled == {safe.id: "queued", unsafe.id: "interrupted", spent.id: "interrupted"}
    assert q2.get(unsafe.id).error["code"] == "interrupted"  # type: ignore[union-attr]
    assert q2.get(waiting.id).status == "queued"  # type: ignore[union-attr]
    assert q2.recover(rerunnable=["index"]) == []  # idempotent
    # the dedup key of an interrupted job is free again
    assert q2.enqueue("index", dedup_key="once")[1]
    rerun = [j.id for j in iter(lambda: q2.claim(["index"]), None)]
    assert safe.id in rerun and q2.get(safe.id).attempts == 2  # type: ignore[union-attr]
    after.close()


def test_recover_leaves_this_process_s_own_jobs_alone(db: Database) -> None:
    q = JobQueue(db, owner="me")
    job, _ = q.enqueue("demo")
    q.claim(["demo"])
    assert q.recover() == []
    assert q.get(job.id).status == "running"  # type: ignore[union-attr]


def test_the_worker_runs_handlers_and_records_every_outcome(db: Database) -> None:
    q = JobQueue(db, owner="w", lease_s=0.3)
    seen: list[dict[str, Any]] = []

    async def ok(job: JobRow) -> dict[str, Any]:
        seen.append(job.payload)
        await asyncio.sleep(0.25)  # longer than a heartbeat period: the lease is renewed
        return {"doubled": job.payload["n"] * 2}

    async def boom(job: JobRow) -> None:
        raise RuntimeError("broken")

    async def flaky(job: JobRow) -> None:
        raise JobError("busy", "try later", retryable=True)

    a, _ = q.enqueue("ok", {"n": 21})
    b, _ = q.enqueue("boom")
    c, _ = q.enqueue("flaky", max_attempts=1)
    d, _ = q.enqueue("unknown")

    async def main() -> None:
        w = Worker(q, concurrency=2, poll_s=0.05)
        w.register("ok", ok)
        w.register("boom", boom)
        w.register("flaky", flaky)
        runner = asyncio.create_task(w.run())
        for _ in range(100):
            await asyncio.sleep(0.05)
            if all(q.get(j.id).status != "queued" and not w.running for j in (a, b, c)):  # type: ignore[union-attr]
                break
        w.stop()
        await runner

    asyncio.run(main())
    assert seen == [{"n": 21}]
    assert q.get(a.id).status == "succeeded" and q.get(a.id).result == {"doubled": 42}  # type: ignore[union-attr]
    assert q.get(b.id).status == "failed" and q.get(b.id).error["message"] == "broken"  # type: ignore[union-attr]
    assert q.get(c.id).status == "failed" and q.get(c.id).error["code"] == "busy"  # type: ignore[union-attr]
    assert q.get(d.id).status == "queued"  # no handler registered for it: never claimed


def test_cancel_is_recorded(db: Database) -> None:
    q = JobQueue(db, owner="a")
    job, _ = q.enqueue("demo", dedup_key="k")
    assert q.cancel(job.id).status == "cancelled"  # type: ignore[union-attr]
    assert [j.id for j in q.jobs(statuses=["cancelled"])] == [job.id]
    assert q.enqueue("demo", dedup_key="k")[1]
