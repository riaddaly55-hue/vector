import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from vector.api.app import AppContext, create_app
from vector.api.auth import load_or_create_token, token_file_is_private, tokens_match
from vector.guardian import ActionRequest, Actor, ActorKind, CapabilityRequest
from vector.kernel.config import Settings

WS = "ws://127.0.0.1:8765/api/v1/events"


def test_health_is_public(client: TestClient) -> None:
    r = client.get("/api/v1/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"
    assert r.headers["x-frame-options"] == "DENY"
    assert "default-src 'self'" in r.headers["content-security-policy"]


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/system/status",
        "/api/v1/capabilities",
        "/api/v1/guardian/audit",
        "/api/v1/guardian/audit/verify",
        "/api/v1/guardian/approvals",
    ],
)
def test_private_endpoints_require_token(
    client: TestClient, auth: dict[str, str], path: str
) -> None:
    assert client.get(path).status_code == 401
    assert client.get(path, headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get(path, headers=auth).status_code == 200


def test_status_payload(client: TestClient, auth: dict[str, str]) -> None:
    body = client.get("/api/v1/system/status", headers=auth).json()
    assert body["profile"] == "test"
    assert body["guardian"]["audit_ok"] is True
    assert body["guardian"]["audit_records"] >= 1  # startup record
    assert "mem_total_mb" in body["hardware"]
    assert set(body["metrics"]) == {"cpu_percent", "mem_percent", "gpu_percent", "load_percent"}
    assert isinstance(body["cpu_history"], list)


def test_capabilities_payload(client: TestClient, auth: dict[str, str]) -> None:
    body = client.get("/api/v1/capabilities", headers=auth).json()
    ids = {c["id"] for c in body["items"]}
    assert "guardian.policy" in ids and body["labels"]["M3"] == "Implementation completed"


def test_dns_rebinding_host_rejected(settings: Settings, ctx: AppContext) -> None:
    with TestClient(create_app(settings, ctx), base_url="http://evil.example:8765") as c:
        assert c.get("/api/v1/health").status_code == 403


def test_cross_origin_rejected(client: TestClient, auth: dict[str, str]) -> None:
    r = client.get("/api/v1/system/status", headers={**auth, "Origin": "https://evil.example"})
    assert r.status_code == 403
    ok = client.get("/api/v1/health", headers={"Origin": "http://localhost:8765"})
    assert ok.status_code == 200


def test_approval_resolution_via_api(
    client: TestClient, auth: dict[str, str], ctx: AppContext
) -> None:
    agent = Actor(ActorKind.AGENT, "research")
    request = ActionRequest(tool="web_read", capabilities=(CapabilityRequest(name="net.fetch"),))
    decision = ctx.guardian.authorize(agent, request)
    items = client.get("/api/v1/guardian/approvals", headers=auth).json()["items"]
    assert [i["id"] for i in items] == [decision.approval_id]
    r = client.post(
        f"/api/v1/guardian/approvals/{decision.approval_id}", json={"approve": True}, headers=auth
    )
    assert r.status_code == 200 and r.json()["status"] == "approved"
    # approved-but-unused requests leave the pending list, but stay visible on request
    assert client.get("/api/v1/guardian/approvals", headers=auth).json()["items"] == []
    listed = client.get("/api/v1/guardian/approvals?include=approved", headers=auth).json()["items"]
    assert [(i["id"], i["status"]) for i in listed] == [(decision.approval_id, "approved")]
    assert client.get("/api/v1/guardian/approvals?include=all", headers=auth).status_code == 422
    again = client.post(
        f"/api/v1/guardian/approvals/{decision.approval_id}", json={"approve": True}, headers=auth
    )
    assert again.status_code == 403
    assert (
        client.post(
            "/api/v1/guardian/approvals/missing", json={"approve": True}, headers=auth
        ).status_code
        == 404
    )
    assert client.get("/api/v1/guardian/audit/verify", headers=auth).json()["ok"] is True


def test_websocket_requires_token_subprotocol(client: TestClient, ctx: AppContext) -> None:
    for protocols in ([], ["vector.v1", "token.wrong"], [f"token.{ctx.token}"]):
        with (
            pytest.raises(WebSocketDisconnect) as exc,
            client.websocket_connect(WS, subprotocols=protocols) as ws,
        ):
            ws.receive_text()
        assert exc.value.reason == "invalid token"
    with client.websocket_connect(WS, subprotocols=["vector.v1", f"token.{ctx.token}"]) as ws:
        first = json.loads(ws.receive_text())
        assert first["topic"] == "core.state"
        ctx.bus.emit("test.ping", {"n": 1})
        assert json.loads(ws.receive_text())["topic"] == "test.ping"


def test_event_socket_ends_when_the_client_leaves(ctx: AppContext) -> None:
    # The handler waits for bus events; it must also notice the client going away (a real server
    # delivers websocket.disconnect, it does not cancel the handler), or each closed HUD tab leaves
    # a subscription behind and the server cannot shut down. Driven at the ASGI level for that.
    app = create_app(ctx.settings, ctx)
    sent: list[dict[str, Any]] = []
    inbox: asyncio.Queue[dict[str, Any]] = asyncio.Queue()

    async def receive() -> dict[str, Any]:
        return await inbox.get()

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)
        if message["type"] == "websocket.accept":
            await inbox.put({"type": "websocket.disconnect", "code": 1001})  # tab closed

    scope = {
        "type": "websocket",
        "asgi": {"version": "3.0"},
        "scheme": "ws",
        "path": "/api/v1/events",
        "raw_path": b"/api/v1/events",
        "query_string": b"",
        "headers": [(b"host", b"127.0.0.1:8765")],
        "subprotocols": ["vector.v1", f"token.{ctx.token}"],
        "client": ("127.0.0.1", 50000),
        "server": ("127.0.0.1", 8765),
        "state": {},
    }

    async def go() -> None:
        before = ctx.bus.subscriber_count
        await inbox.put({"type": "websocket.connect"})
        task = asyncio.create_task(app(scope, receive, send))
        done, _ = await asyncio.wait({task}, timeout=3)
        assert task in done, "the handler is still waiting for events after the client left"
        assert any(m["type"] == "websocket.accept" for m in sent)
        assert ctx.bus.subscriber_count == before

    asyncio.run(go())


def test_websocket_bad_host_rejected(client: TestClient, ctx: AppContext) -> None:
    with (
        pytest.raises(WebSocketDisconnect) as exc,
        client.websocket_connect(
            "ws://evil.example:8765/api/v1/events", subprotocols=["vector.v1", f"token.{ctx.token}"]
        ) as ws,
    ):
        ws.receive_text()
    assert exc.value.reason == "host not allowed"


def test_token_file_private_and_stable(tmp_path: Path) -> None:
    t1 = load_or_create_token(tmp_path)
    assert len(t1) >= 32 and token_file_is_private(tmp_path)
    assert load_or_create_token(tmp_path) == t1
    assert tokens_match(t1, t1) and not tokens_match(None, t1) and not tokens_match("x", t1)


def test_static_hud_served_when_built(tmp_path: Path, settings: Settings, ctx: AppContext) -> None:
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<!doctype html><title>HUD</title>")
    s = settings.model_copy(update={"frontend_dist": dist})
    with TestClient(create_app(s, ctx), base_url="http://127.0.0.1:8765") as c:
        r = c.get("/")
        assert r.status_code == 200 and "HUD" in r.text
        assert c.get("/api/v1/health").status_code == 200


def test_preview_profile_is_observe_only(tmp_path: Path) -> None:
    from vector.api.app import build_context
    from vector.kernel.config import load_settings

    s = load_settings(
        profile="preview", data_dir=str(tmp_path / "d"), frontend_dist=str(tmp_path / "x")
    )
    assert s.environment == "production" and s.admin_actions_enabled is False
    pctx = build_context(s)
    headers = {"Authorization": f"Bearer {pctx.token}"}
    agent = Actor(ActorKind.AGENT, "research")
    decision = pctx.guardian.authorize(
        agent, ActionRequest(tool="web_read", capabilities=(CapabilityRequest(name="net.fetch"),))
    )
    with TestClient(create_app(s, pctx), base_url="http://127.0.0.1:8765") as c:
        # Docs/OpenAPI are not exposed in production mode.
        assert c.get("/api/v1/docs").status_code == 404
        assert c.get("/api/v1/openapi.json").status_code == 404
        # Reading still works with the token; administrative writes are refused.
        assert (
            c.get("/api/v1/system/status", headers=headers).json()["admin_actions_enabled"] is False
        )
        r = c.post(
            f"/api/v1/guardian/approvals/{decision.approval_id}",
            json={"approve": True},
            headers=headers,
        )
        assert r.status_code == 403
        assert pctx.guardian.get_approval(decision.approval_id or "").status.value == "pending"  # type: ignore[union-attr]
        # Guardian still enforces token auth.
        assert c.get("/api/v1/system/status").status_code == 401
