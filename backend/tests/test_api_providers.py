from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
from fastapi.testclient import TestClient
from pydantic import SecretStr

from tests import provider_fixtures as fx
from vector.api.app import AppContext, build_context, create_app, guardian_authorizer
from vector.kernel.config import load_settings
from vector.providers import (
    ChatMessage,
    ErrorKind,
    GenerationRequest,
    ModelClient,
    ProviderError,
)
from vector.providers.adapters.ollama import OllamaProvider

API = "/api/v1"


def test_starts_and_serves_with_no_provider(
    client: TestClient, auth: dict[str, str], ctx: AppContext
) -> None:
    assert ctx.models.registry.ids() == []
    status = client.get(f"{API}/system/status", headers=auth).json()
    assert status["providers"] == {"configured": [], "count": 0}
    items = {p["id"]: p for p in client.get(f"{API}/providers", headers=auth).json()["items"]}
    assert set(items) == {"anthropic", "openai_compat", "ollama", "gemini"}
    assert all(p["health"]["state"] == "unconfigured" for p in items.values())
    models = client.get(f"{API}/models", headers=auth).json()["items"]
    assert models and all(m["provider_configured"] is False for m in models)
    assert all(m["pricing"] is None for m in models)
    r = client.post(f"{API}/providers/anthropic/health", headers=auth)
    assert r.status_code == 409 and r.json()["error"]["kind"] == "not_configured"
    assert client.get(f"{API}/usage", headers=auth).json()["items"] == []
    assert client.get(f"{API}/usage/summary", headers=auth).json()["items"] == []


def test_provider_routes_require_token(client: TestClient) -> None:
    for method, path in [
        ("get", "/providers"),
        ("get", "/models"),
        ("get", "/usage"),
        ("post", "/providers/ollama/health"),
    ]:
        assert getattr(client, method)(API + path).status_code == 401


def _with_mock_ollama(ctx: AppContext, handler: httpx.MockTransport) -> None:
    ctx.models.registry.register(
        OllamaProvider(base_url="http://127.0.0.1:11434", transport=handler, max_retries=0)
    )


def test_health_and_discovery_over_http(
    client: TestClient, auth: dict[str, str], ctx: AppContext
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/version":
            return httpx.Response(200, json={"version": "0.9.0"})
        return httpx.Response(200, json=fx.OLLAMA_TAGS)

    _with_mock_ollama(ctx, httpx.MockTransport(handler))
    health = client.post(f"{API}/providers/ollama/health", headers=auth).json()
    assert health["state"] == "available"
    listed = {p["id"]: p for p in client.get(f"{API}/providers", headers=auth).json()["items"]}
    assert listed["ollama"]["configured"] and listed["ollama"]["health"]["state"] == "available"
    assert client.post(f"{API}/providers/ollama/models/refresh", headers=auth).json() == {
        "provider": "ollama",
        "models": 1,
    }
    local = client.get(f"{API}/models?provider=ollama", headers=auth).json()["items"]
    assert local[0]["id"] == "qwen2.5:1.5b" and local[0]["provider_configured"]
    actions = {r.action for r in ctx.guardian.audit.recent(20)}
    assert {"provider.health", "provider.models.refresh"} <= actions


def test_upstream_errors_map_to_gateway_statuses(
    client: TestClient, auth: dict[str, str], ctx: AppContext
) -> None:
    _with_mock_ollama(
        ctx, httpx.MockTransport(lambda _r: httpx.Response(500, json={"error": "boom"}))
    )
    r = client.post(f"{API}/providers/ollama/models/refresh", headers=auth)
    assert r.status_code == 502 and r.json()["error"]["kind"] == "server"


def test_preview_blocks_outbound_provider_calls(tmp_path: Path) -> None:
    s = load_settings(
        profile="preview",
        data_dir=str(tmp_path / "d"),
        frontend_dist=str(tmp_path / "x"),
        ollama_enabled=True,
    )
    pctx = build_context(s)
    headers = {"Authorization": f"Bearer {pctx.token}"}
    try:
        with TestClient(create_app(s, pctx), base_url="http://127.0.0.1:8765") as c:
            assert c.post(f"{API}/providers/ollama/health", headers=headers).status_code == 403
            assert (
                c.post(f"{API}/providers/ollama/models/refresh", headers=headers).status_code == 403
            )
            assert c.get(f"{API}/providers", headers=headers).status_code == 200
    finally:
        pctx.close()


def test_api_never_exposes_keys(tmp_path: Path) -> None:
    s = load_settings(
        profile="test",
        data_dir=str(tmp_path / "d"),
        frontend_dist=str(tmp_path / "x"),
        anthropic_api_key=fx.FAKE_ANTHROPIC_KEY,
    )
    kctx = build_context(s)
    headers = {"Authorization": f"Bearer {kctx.token}"}
    try:
        with TestClient(create_app(s, kctx), base_url="http://127.0.0.1:8765") as c:
            bodies = [
                c.get(f"{API}{p}", headers=headers).text
                for p in ("/providers", "/models", "/system/status")
            ]
        assert all(fx.FAKE_ANTHROPIC_KEY not in b for b in bodies)
        assert '"credential":"set"' in bodies[0]
    finally:
        kctx.close()


def test_guardian_gates_model_calls(ctx: AppContext) -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json=fx.OLLAMA_CHAT)

    _with_mock_ollama(ctx, httpx.MockTransport(handler))
    client = ModelClient(
        ctx.models.registry,
        ctx.models.catalog,
        authorize=guardian_authorizer(ctx.guardian),
        usage_sink=None,
    )
    request = GenerationRequest(
        model="qwen2.5:1.5b", messages=(ChatMessage(role="user", content="hi"),)
    )
    result = asyncio.run(client.generate("ollama", request))  # the user may invoke models
    assert result.text == "Local."
    decisions = [r for r in ctx.guardian.audit.recent(10) if r.action == "authorize:model:ollama"]
    assert decisions and decisions[0].outcome == "allow"
    assert decisions[0].payload["capabilities"][0]["scope"] == "ollama/qwen2.5:1.5b"

    # Agents start at a lower autonomy: R2 egress needs the user's approval first.
    try:
        asyncio.run(client.generate("ollama", request, actor="agent:research"))
        raise AssertionError("agent call should have been refused")
    except ProviderError as exc:
        assert exc.kind is ErrorKind.FORBIDDEN and "approval" in exc.message
    assert len(calls) == 1  # the refused call never reached the provider
    assert ctx.guardian.pending()  # an approval request is waiting for the user


def test_usage_endpoint_reflects_recorded_calls(
    client: TestClient, auth: dict[str, str], ctx: AppContext
) -> None:
    from vector.providers.adapters.anthropic import AnthropicProvider

    ctx.models.registry.register(
        AnthropicProvider(
            base_url="https://api.anthropic.test",
            secret=SecretStr(fx.FAKE_ANTHROPIC_KEY),
            transport=httpx.MockTransport(
                lambda _r: httpx.Response(200, json=fx.ANTHROPIC_MESSAGE)
            ),
        )
    )
    request = GenerationRequest(
        model="claude-opus-5-5", messages=(ChatMessage(role="user", content="hi"),)
    )
    asyncio.run(ctx.models.generate("anthropic", request))
    usage = client.get(f"{API}/usage", headers=auth).json()["items"]
    assert usage[0]["input_tokens"] == 12 and usage[0]["cost_status"] == "unknown"
    summary = client.get(f"{API}/usage/summary", headers=auth).json()
    assert summary["items"][0]["output_tokens"] == 7
