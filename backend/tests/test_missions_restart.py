"""Missions across a gateway restart.

Each test builds the real application context, runs a mission to a point, closes the context and
builds a new one on the same data directory, which is what a gateway restart does. A restart never
approves anything and never runs a step on its own: a mission that waited for the owner still waits
for the owner, and a mission that was cut off mid-run is reported as interrupted, not left
"running" forever.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from fastapi.testclient import TestClient

from tests.test_missions import GEARS, FakeScholarly
from vector.api.app import AppContext, build_context, create_app
from vector.kernel.config import Settings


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


def test_a_mission_cut_off_mid_run_is_reported_interrupted_not_left_running(
    settings: Settings,
) -> None:
    from vector.api.missions import service

    with gateway(settings) as (ctx, client, auth):
        mid = client.post("/api/v1/missions", headers=auth, json={"objective": GEARS}).json()["id"]
        svc = service(ctx)
        m = svc.load(mid)
        # what the store holds when the process dies while S1 runs: nothing else started
        m.status = "running"
        m.steps[0].status = "running"
        svc._save(m, "started", {})
        done = client.post("/api/v1/missions", headers=auth, json={"objective": GEARS}).json()["id"]
        d = svc.load(done)
        # a finished mission whose Coordinator call was waiting for the owner at shutdown
        d.status = "completed_with_issues"
        d.outcome = {
            "by": "agent:coordinator",
            "pending_approval": {"approval_id": "gone", "actor": "agent:coordinator"},
        }
        svc._save(d, "outcome_approval", {"approval_id": "gone"})

    with gateway(settings) as (ctx, client, auth):
        m = client.get(f"/api/v1/missions/{mid}", headers=auth).json()
        assert m["status"] == "failed" and not m["running"], m["status"]
        assert m["verification"]["objective_achieved"] is False
        steps = {s["id"]: s for s in m["steps"]}
        first = m["steps"][0]["id"]
        assert steps[first]["status"] == "failed"
        assert steps[first]["error"]["code"] == "interrupted"
        # nothing was re-run after the restart: the rest never started
        assert all(s["status"] == "cancelled" for k, s in steps.items() if k != first), steps
        assert all(s["execution_id"] is None for s in m["steps"])
        assert m["outcome"]["error"]["code"] == "interrupted" and m["outcome"]["agents"]
        listed = {x["id"]: x for x in client.get("/api/v1/missions", headers=auth).json()["items"]}
        assert listed[mid]["status"] == "failed"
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
        # the user can still start a fresh run of the same objective
        r = client.post("/api/v1/missions", headers=auth, json={"objective": GEARS})
        assert r.status_code == 201
