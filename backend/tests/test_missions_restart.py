"""Missions across a gateway restart.

Each test builds the real application context, runs a mission to a point, closes the context and
builds a new one on the same data directory, which is what a gateway restart does; one test kills a
real gateway process with SIGKILL. A restart never approves anything and never runs a step on its
own: a mission that waited for the owner still waits for the owner, and a mission that was cut off
mid-run is reported as interrupted (never left "running" forever) and waits for the owner to
resume or cancel it.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import textwrap
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.test_missions import GEARS, FakeScholarly
from vector.api.app import AppContext, build_context, create_app
from vector.kernel.config import Settings, load_settings


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    """These tests exercise the research step's approval pause, so the owner's standing grant
    for the Research agent's scholarly search (on by default) is turned off here."""
    return load_settings(
        profile="test",
        data_dir=str(tmp_path / "data"),
        frontend_dist=str(tmp_path / "nodist"),
        research_agent_search_grant=False,
    )


@contextmanager
def gateway(settings: Settings) -> Iterator[tuple[AppContext, TestClient, dict[str, str]]]:
    ctx = build_context(settings)
    try:
        with TestClient(create_app(settings, ctx), base_url="http://127.0.0.1:8765") as client:
            yield ctx, client, {"Authorization": f"Bearer {ctx.token}"}
    finally:
        ctx.close()


def _wait(client: TestClient, auth: dict[str, str], mid: str, until: set[str]) -> dict[str, Any]:
    m: dict[str, Any] = {}
    for _ in range(400):
        m = client.get(f"/api/v1/missions/{mid}", headers=auth).json()
        if m["status"] in until and not m["running"]:
            return m
        time.sleep(0.05)
    raise AssertionError(f"mission stuck in {m.get('status')}")


def test_a_mission_waiting_for_the_owner_still_waits_after_a_restart(settings: Settings) -> None:
    with gateway(settings) as (ctx, client, auth):
        ctx.tools.base.scholarly = {"openalex": FakeScholarly()}
        mid = client.post("/api/v1/missions", headers=auth, json={"objective": GEARS}).json()["id"]
        assert client.post(f"/api/v1/missions/{mid}/start", headers=auth).status_code == 202
        m = _wait(client, auth, mid, {"awaiting_approval"})
        approval = {s["id"]: s for s in m["steps"]}["S4"]["approval_id"]

    with gateway(settings) as (ctx, client, auth):
        fake = FakeScholarly()
        ctx.tools.base.scholarly = {"openalex": fake}
        m = client.get(f"/api/v1/missions/{mid}", headers=auth).json()
        # nothing ran or was approved by the restart
        assert m["status"] == "awaiting_approval" and not m["running"]
        assert {s["id"]: s for s in m["steps"]}["S4"]["status"] == "awaiting_approval"
        assert not fake.queries
        pending = client.get("/api/v1/guardian/approvals", headers=auth).json()["items"]
        assert [a["id"] for a in pending] == [approval]
        # the owner decides after the restart and the mission continues from where it stopped
        r = client.post(f"/api/v1/missions/{mid}/approvals", headers=auth, json={"approve": ["S4"]})
        assert r.status_code == 202, r.text
        m = _wait(client, auth, mid, {"completed", "completed_with_issues", "failed"})
        steps = {s["id"]: s for s in m["steps"]}
        assert steps["S4"]["status"] == "completed", steps["S4"]
        assert fake.queries
        assert m["status"] in ("completed", "completed_with_issues"), m["verification"]


def _cut_off(settings: Settings, running: list[str]) -> tuple[str, str]:
    """Store what a process leaves behind when it dies while ``running`` steps run, plus a
    finished mission whose Coordinator call was waiting for the owner at shutdown."""
    from vector.api.missions import service

    with gateway(settings) as (ctx, client, auth):
        mid = client.post("/api/v1/missions", headers=auth, json={"objective": GEARS}).json()["id"]
        svc = service(ctx)
        m = svc.load(mid)
        m.status = "running"
        for s in m.steps:
            if s.id in running:
                s.status = "running"
        svc._save(m, "started", {})
        done = client.post("/api/v1/missions", headers=auth, json={"objective": GEARS}).json()["id"]
        d = svc.load(done)
        d.status = "completed_with_issues"
        d.outcome = {
            "by": "agent:coordinator",
            "pending_approval": {"approval_id": "gone", "actor": "agent:coordinator"},
        }
        svc._save(d, "outcome_approval", {"approval_id": "gone"})
    return mid, done


def test_a_mission_cut_off_mid_run_is_interrupted_and_waits_for_the_owner(
    settings: Settings,
) -> None:
    mid, done = _cut_off(settings, ["S1"])  # S1 (reality.create) writes a scene: not re-run

    with gateway(settings) as (ctx, client, auth):
        m = client.get(f"/api/v1/missions/{mid}", headers=auth).json()
        assert m["status"] == "interrupted" and not m["running"], m["status"]
        steps = {s["id"]: s for s in m["steps"]}
        assert steps["S1"]["status"] == "failed"
        assert steps["S1"]["error"]["code"] == "interrupted"
        # nothing was run by the restart: the rest still waits, untouched
        assert all(steps[k]["status"] == "pending" for k in ("S2", "S3", "S4")), steps
        assert all(s["execution_id"] is None for s in m["steps"])
        assert m["outcome"]["error"]["code"] == "interrupted" and m["outcome"]["agents"]
        listed = {x["id"]: x for x in client.get("/api/v1/missions", headers=auth).json()["items"]}
        assert listed[mid]["status"] == "interrupted"
        ev = client.get(f"/api/v1/missions/{mid}/events", headers=auth).json()["items"]
        assert ev[-1]["kind"] == "interrupted"

        d = client.get(f"/api/v1/missions/{done}", headers=auth).json()
        assert d["status"] == "completed_with_issues"  # the engines' verdict is kept
        assert "pending_approval" not in d["outcome"]
        assert d["outcome"]["error"]["code"] == "interrupted" and d["outcome"]["text"] == ""
        assert ctx.missions.model_approvals == {}
        acts = [(e.action, e.payload) for e in ctx.guardian.audit.recent(200)]
        cut = [p for a, p in acts if a == "mission.interrupted"]
        assert {p["mission_id"] for p in cut} == {mid, done}
        # only an interrupted mission can be resumed
        assert client.post(f"/api/v1/missions/{done}/resume", headers=auth).status_code == 409
        # the owner can cancel it instead
        r = client.post(f"/api/v1/missions/{mid}/cancel", headers=auth)
        assert r.status_code == 200 and r.json()["status"] == "cancelled", r.text
        steps = {s["id"]: s for s in r.json()["steps"]}
        assert all(steps[k]["status"] == "cancelled" for k in ("S2", "S3", "S4")), steps
        # the user can still start a fresh run of the same objective
        r = client.post("/api/v1/missions", headers=auth, json={"objective": GEARS})
        assert r.status_code == 201


def test_the_owner_resumes_an_interrupted_mission_and_only_safe_steps_run_again(
    settings: Settings,
) -> None:
    # S1 writes a scene (not re-run); S3 is an idempotent computation (re-run on resume)
    mid, _ = _cut_off(settings, ["S1", "S3"])

    with gateway(settings) as (ctx, client, auth):
        fake = FakeScholarly()
        ctx.tools.base.scholarly = {"openalex": fake}
        m = client.get(f"/api/v1/missions/{mid}", headers=auth).json()
        steps = {s["id"]: s for s in m["steps"]}
        assert m["status"] == "interrupted"
        assert steps["S1"]["status"] == "failed" and steps["S3"]["status"] == "pending"
        assert steps["S3"]["error"]["code"] == "interrupted"
        r = client.post(f"/api/v1/missions/{mid}/resume", headers=auth)
        assert r.status_code == 202, r.text
        # a second resume while it runs is refused
        assert client.post(f"/api/v1/missions/{mid}/resume", headers=auth).status_code == 409
        m = _wait(client, auth, mid, {"awaiting_approval"})
        steps = {s["id"]: s for s in m["steps"]}
        # S3 ran again (its check needs the scientific extra to pass; plain CI has none)
        assert (
            steps["S3"]["status"] in ("completed", "check_failed") and steps["S3"]["execution_id"]
        )
        assert steps["S2"]["status"] == "skipped"  # its dependency S1 did not complete
        assert steps["S1"]["execution_id"] is None  # never re-run
        # Guardian still decides each call: the network step waits for the owner
        assert steps["S4"]["status"] == "awaiting_approval" and not fake.queries
        r = client.post(f"/api/v1/missions/{mid}/approvals", headers=auth, json={"approve": ["S4"]})
        assert r.status_code == 202, r.text
        m = _wait(client, auth, mid, {"completed", "completed_with_issues", "failed"})
        assert m["status"] == "failed"  # a required step (S1) did not complete
        assert {s["id"]: s for s in m["steps"]}["S4"]["status"] == "completed"
        assert m["outcome"].get("agents")
        kinds = [e["kind"] for e in client.get(f"/api/v1/missions/{mid}/events",
                                               headers=auth).json()["items"]]  # fmt: skip
        assert "interrupted" in kinds and "resumed" in kinds and kinds[-1] == "outcome"
        jobs = ctx.jobs.jobs(kinds=["mission.run"])
        assert [j.status for j in jobs] == ["succeeded", "succeeded"]  # resume, then decide
        assert [j.payload["action"] for j in jobs] == ["decide", "resume"]
        acts = [e.action for e in ctx.guardian.audit.recent(300)]
        assert "mission.resume" in acts


_CRASH = textwrap.dedent(
    """
    import asyncio, sys
    from pathlib import Path
    from vector.api.app import build_context
    from vector.api.missions import service
    from vector.kernel.config import Settings
    from tests.test_missions import GEARS

    ctx = build_context(Settings(data_dir=Path(sys.argv[1])))
    svc = service(ctx)
    m = svc.create(GEARS, template=None, research=True)
    real = ctx.tools.submit

    async def hang(tool_id, arguments, **kw):
        if tool_id == "reality.create":
            print(m.id, flush=True)  # the step is stored as running; the call never returns
            await asyncio.Event().wait()
        return await real(tool_id, arguments, **kw)

    ctx.tools.submit = hang

    async def main():
        svc.start(m.id)
        await asyncio.Event().wait()

    asyncio.run(main())
    """
)


def test_a_gateway_killed_mid_step_leaves_a_recoverable_record(settings: Settings) -> None:
    """A real process is killed with SIGKILL while a mission step runs: no shutdown code runs.
    The next gateway finds the job and the mission it held and settles both."""
    proc = subprocess.Popen(  # noqa: S603
        [sys.executable, "-c", _CRASH, str(settings.data_dir)],
        stdout=subprocess.PIPE,
        text=True,
        cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        env={**os.environ, "PYTHONPATH": os.path.dirname(os.path.dirname(__file__)) or "."},
    )
    try:
        assert proc.stdout is not None
        mid = proc.stdout.readline().strip()
        assert mid, "the gateway process did not reach the running step"
        os.kill(proc.pid, signal.SIGKILL)
        proc.wait(timeout=30)
    finally:
        if proc.poll() is None:
            proc.kill()

    with gateway(settings) as (ctx, client, auth):
        jobs = ctx.jobs.jobs(kinds=["mission.run"])
        assert len(jobs) == 1 and jobs[0].status == "interrupted"
        assert jobs[0].payload == {"mission_id": mid, "action": "start"}
        assert jobs[0].error["code"] == "interrupted" and jobs[0].lease_owner is None
        m = client.get(f"/api/v1/missions/{mid}", headers=auth).json()
        assert m["status"] == "interrupted" and not m["running"]
        steps = {s["id"]: s for s in m["steps"]}
        assert steps["S1"]["status"] == "failed" and steps["S1"]["error"]["code"] == "interrupted"
        acts = [e.action for e in ctx.guardian.audit.recent(300)]
        assert "job.recovered" in acts and "mission.interrupted" in acts
        # the owner resumes: the run is a new job (the old key is free again)
        assert client.post(f"/api/v1/missions/{mid}/resume", headers=auth).status_code == 202
        _wait(client, auth, mid, {"awaiting_approval", "failed", "completed_with_issues"})
        assert len(ctx.jobs.jobs(kinds=["mission.run"])) == 2


def test_with_the_owners_standing_grant_the_research_step_runs_without_asking(
    tmp_path: Path,
) -> None:
    # end to end through the real tool service and Guardian (security audit, D2: the grant
    # was keyed wrongly and never applied); the call is still audited under its own rule
    granted = load_settings(
        profile="test",
        data_dir=str(tmp_path / "granted"),
        frontend_dist=str(tmp_path / "nodist"),
    )
    assert granted.research_agent_search_grant  # on by default (owner decision)
    with gateway(granted) as (ctx, client, auth):
        fake = FakeScholarly()
        ctx.tools.base.scholarly = {"openalex": fake}
        mid = client.post("/api/v1/missions", headers=auth, json={"objective": GEARS}).json()["id"]
        assert client.post(f"/api/v1/missions/{mid}/start", headers=auth).status_code == 202
        m = _wait(client, auth, mid, {"completed", "completed_with_issues", "failed"})
        s4 = {s["id"]: s for s in m["steps"]}["S4"]
        assert s4["status"] == "completed" and not s4.get("approval_id"), s4
        assert fake.queries
        assert client.get("/api/v1/guardian/approvals", headers=auth).json()["items"] == []
        uses = [
            e
            for e in ctx.guardian.audit.recent(200)
            if e.action.startswith("authorize:tool:web.search_scholarly")
        ]
        assert uses and uses[0].payload["rule"] == "standing_grant"
