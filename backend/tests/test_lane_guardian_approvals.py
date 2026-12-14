"""Guardian approvals across a gateway restart (wave 1, Platform & Guardian lane).

Each test builds the real application context, creates approvals, closes it, and builds a new
context on the same data directory: that is what a gateway restart does to Guardian. The
assertions pin the security contract: a reloaded approval is listed again and the owner can
still decide it; it is never approved by the reload; a passed deadline means expired; every
state change is in the audit chain.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from vector.api.app import AppContext, build_context, create_app
from vector.guardian import (
    USER,
    ActionRequest,
    Actor,
    ActorKind,
    ApprovalStatus,
    CapabilityRequest,
    PermissionDenied,
    Verdict,
)
from vector.kernel.config import Settings

AGENT = Actor(ActorKind.AGENT, "research")
REQUEST = ActionRequest(
    tool="web_read",
    capabilities=(CapabilityRequest(name="net.fetch"),),
    summary="read one page",
)


@contextmanager
def gateway(settings: Settings) -> Iterator[tuple[AppContext, TestClient, dict[str, str]]]:
    ctx = build_context(settings)
    try:
        with TestClient(create_app(settings, ctx), base_url="http://127.0.0.1:8765") as client:
            yield ctx, client, {"Authorization": f"Bearer {ctx.token}"}
    finally:
        ctx.close()


def ask(ctx: AppContext, request: ActionRequest = REQUEST) -> str:
    decision = ctx.guardian.authorize(AGENT, request)
    assert decision.verdict is Verdict.ASK and decision.approval_id
    return decision.approval_id


def listed(client: TestClient, auth: dict[str, str]) -> list[dict[str, Any]]:
    response = client.get("/api/v1/guardian/approvals", headers=auth)
    assert response.status_code == 200
    items: list[dict[str, Any]] = response.json()["items"]
    return items


def audit_actions(ctx: AppContext) -> list[tuple[str, str, dict[str, Any]]]:
    return [(r.action, r.outcome, r.payload) for r in ctx.guardian.audit.recent(500)]


def approval_db(settings: Settings) -> sqlite3.Connection:
    return sqlite3.connect(Path(settings.data_dir) / "audit.db")


def test_pending_approval_survives_restart_and_owner_can_approve(settings: Settings) -> None:
    with gateway(settings) as (ctx, client, auth):
        approval_id = ask(ctx)
        before = listed(client, auth)
        assert [a["id"] for a in before] == [approval_id]

    with gateway(settings) as (ctx, client, auth):
        after = listed(client, auth)
        assert [a["id"] for a in after] == [approval_id]
        assert after[0] == before[0]  # same request, same risk, same original deadline
        assert after[0]["status"] == "pending" and after[0]["decided_by"] is None

        reload = [p for a, o, p in audit_actions(ctx) if a == "approvals.reload"]
        assert reload and reload[0]["pending"] == [approval_id] and reload[0]["approved"] == []

        r = client.post(
            f"/api/v1/guardian/approvals/{approval_id}", json={"approve": True}, headers=auth
        )
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "approved" and body["decided_by"] == "user:owner"
        assert isinstance(body["decided_at"], float)
        assert listed(client, auth) == []

        ctx.guardian.permit(AGENT, REQUEST, approval_id=approval_id)  # usable once
        with pytest.raises(PermissionDenied):
            ctx.guardian.permit(AGENT, REQUEST, approval_id=approval_id)

        actions = [(a, o) for a, o, _ in audit_actions(ctx)]
        assert ("approval.resolve", "approved") in actions
        assert ("approval.consume:web_read", "ok") in actions
        assert ("approval.consume:web_read", "denied") in actions
        assert ctx.guardian.audit.verify().ok


def test_owner_can_deny_after_restart(settings: Settings) -> None:
    with gateway(settings) as (ctx, _client, _auth):
        approval_id = ask(ctx)

    with gateway(settings) as (ctx, client, auth):
        r = client.post(
            f"/api/v1/guardian/approvals/{approval_id}", json={"approve": False}, headers=auth
        )
        assert r.status_code == 200 and r.json()["status"] == "denied"
        with pytest.raises(PermissionDenied):
            ctx.guardian.permit(AGENT, REQUEST, approval_id=approval_id)

    with gateway(settings) as (ctx, client, auth):  # the denial and its time are durable
        assert listed(client, auth) == []
        found = ctx.guardian.get_approval(approval_id)
        assert found is not None and found.status is ApprovalStatus.DENIED
        assert found.decided_by == "user:owner" and found.decided_at is not None


def test_reloaded_approval_is_never_auto_approved(settings: Settings) -> None:
    with gateway(settings) as (ctx, _client, _auth):
        approval_id = ask(ctx)

    for _ in range(2):  # restarting repeatedly changes nothing
        with gateway(settings) as (ctx, _client, _auth):
            found = ctx.guardian.get_approval(approval_id)
            assert found is not None and found.status is ApprovalStatus.PENDING
            assert found.decided_by is None and found.decided_at is None
            # The agent cannot use a pending approval, and the same request still needs one.
            with pytest.raises(PermissionDenied):
                ctx.guardian.permit(AGENT, REQUEST, approval_id=approval_id)
            assert ctx.guardian.authorize(AGENT, REQUEST).verdict is Verdict.ASK
            # Only the user can decide it, after a restart as before.
            with pytest.raises(PermissionDenied):
                ctx.guardian.resolve(approval_id, True, by=AGENT)
            assert not any(
                a == "approval.resolve" and o == "approved" for a, o, _ in audit_actions(ctx)
            )


def test_approval_whose_deadline_passed_while_down_is_expired(settings: Settings) -> None:
    with gateway(settings) as (ctx, _client, _auth):
        stale = ask(ctx)
        fresh = ask(ctx, REQUEST.model_copy(update={"summary": "another page"}))
    with approval_db(settings) as db:  # simulate a long outage for one approval
        db.execute("UPDATE guardian_approval SET expires_at = 1 WHERE id = ?", (stale,))

    with gateway(settings) as (ctx, client, auth):
        assert [a["id"] for a in listed(client, auth)] == [fresh]
        found = ctx.guardian.get_approval(stale)
        assert found is not None and found.status is ApprovalStatus.EXPIRED
        assert found.decided_by is None
        r = client.post(f"/api/v1/guardian/approvals/{stale}", json={"approve": True}, headers=auth)
        assert r.status_code != 200
        assert ctx.guardian.get_approval(stale).status is ApprovalStatus.EXPIRED  # type: ignore[union-attr]
        expiries = [p for a, _o, p in audit_actions(ctx) if a == "approval.expire"]
        assert [(p["approval_id"], p["previous"], p["reason"]) for p in expiries] == [
            (stale, "pending", "deadline_passed")
        ]

    with approval_db(settings) as db:  # the expiry is written through, not only in memory
        row = db.execute("SELECT status FROM guardian_approval WHERE id = ?", (stale,)).fetchone()
    assert row == ("expired",)


def test_altered_stored_request_cannot_be_approved(settings: Settings) -> None:
    with gateway(settings) as (ctx, _client, _auth):
        approval_id = ask(ctx)
    with approval_db(settings) as db:  # someone widens the stored request on disk
        (raw,) = db.execute(
            "SELECT request FROM guardian_approval WHERE id = ?", (approval_id,)
        ).fetchone()
        widened = {**json.loads(raw), "capabilities": [{"name": "proc.exec", "scope": None}]}
        db.execute(
            "UPDATE guardian_approval SET request = ? WHERE id = ?",
            (json.dumps(widened), approval_id),
        )

    with gateway(settings) as (ctx, client, auth):
        assert listed(client, auth) == []
        with pytest.raises(KeyError):  # retired at load: not open, so not decidable
            ctx.guardian.resolve(approval_id, True, by=USER)
        found = ctx.guardian.get_approval(approval_id)
        assert found is not None and found.status is ApprovalStatus.EXPIRED
        expiries = [p for a, _o, p in audit_actions(ctx) if a == "approval.expire"]
        assert [(p["approval_id"], p["reason"]) for p in expiries] == [
            (approval_id, "fingerprint_mismatch")
        ]
    with approval_db(settings) as db:
        row = db.execute(
            "SELECT status FROM guardian_approval WHERE id = ?", (approval_id,)
        ).fetchone()
    assert row == ("expired",)
