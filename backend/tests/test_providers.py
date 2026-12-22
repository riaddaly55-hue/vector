"""Offline tests for the provider layer (httpx.MockTransport; no network, no keys)."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable, Coroutine
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from tests import provider_fixtures as fx
from vector.kernel.config import load_settings
from vector.persistence import Database
from vector.persistence.models import UsageRecord
from vector.providers import (
    ChatMessage,
    ErrorKind,
    GenerationRequest,
    ModelCatalog,
    ModelClient,
    ModelInfo,
    PersistentUsageSink,
    Pricing,
    ProviderError,
    ProviderRegistry,
    StreamEnd,
    TextDelta,
    TokenUsage,
)
from vector.providers.adapters.anthropic import AnthropicProvider
from vector.providers.adapters.ollama import OllamaProvider
from vector.providers.adapters.openai_compat import OpenAICompatibleProvider
from vector.providers.usage import estimate_cost


def run[R](coro: Coroutine[Any, Any, R]) -> R:
    return asyncio.run(coro)


Reply = httpx.Response | Exception | Callable[[httpx.Request], Any]


class Mock:
    """Scripted transport: each route returns its replies in order (last one repeats)."""

    def __init__(self, routes: dict[tuple[str, str], list[Reply]]) -> None:
        self.routes = routes
        self.requests: list[httpx.Request] = []
        self.sleeps: list[float] = []

    async def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        replies = self.routes.get((request.method, request.url.path))
        if not replies:
            return httpx.Response(404, json={"error": {"message": "no route"}})
        reply = replies.pop(0) if len(replies) > 1 else replies[0]
        if isinstance(reply, Exception):
            raise reply
        if callable(reply) and not isinstance(reply, httpx.Response):
            result = reply(request)
            if asyncio.iscoroutine(result):
                result = await result
            return result  # type: ignore[no-any-return]
        return reply

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)

    def kwargs(self, **extra: Any) -> dict[str, Any]:
        return {"transport": self.transport, "sleep": self.sleep, "max_retries": 2, **extra}


def req(**kw: Any) -> GenerationRequest:
    return GenerationRequest(
        model=kw.pop("model", "claude-opus-5-5"),
        messages=(ChatMessage(role="user", content="Hello"),),
        **kw,
    )


def anthropic(mock: Mock, **kw: Any) -> AnthropicProvider:
    return AnthropicProvider(
        base_url="https://api.anthropic.test",
        secret=SecretStr(fx.FAKE_ANTHROPIC_KEY),
        **mock.kwargs(**kw),
    )


def sse_response(body: bytes, **kw: Any) -> httpx.Response:
    return httpx.Response(200, content=body, headers={"content-type": "text/event-stream", **kw})


async def collect(stream: Any) -> list[Any]:
    return [e async for e in stream]


# ---- Anthropic ----------------------------------------------------------------------------


def test_anthropic_generate_normalizes_response() -> None:
    mock = Mock(
        {
            ("POST", "/v1/messages"): [
                httpx.Response(200, json=fx.ANTHROPIC_MESSAGE, headers={"request-id": "req_123"})
            ]
        }
    )
    result = run(anthropic(mock).generate(req(system="Be brief", stop_sequences=("END",))))
    assert result.text == "Hello from the fixture."
    assert result.stop_reason == "tool_use" and result.raw_stop_reason == "tool_use"
    assert result.usage == TokenUsage(
        input_tokens=12, output_tokens=7, details={"cache_read_input_tokens": 3}
    )
    assert result.request_id == "req_123"
    assert result.ignored_blocks == ("tool_use",)  # reported, never executed

    sent = mock.requests[0]
    assert sent.headers["x-api-key"] == fx.FAKE_ANTHROPIC_KEY
    assert sent.headers["anthropic-version"] == "2026-10-21"
    body = json.loads(sent.content)
    assert body == {
        "model": "claude-opus-5-5",
        "max_tokens": 1024,
        "system": "Be brief",
        "stop_sequences": ["END"],
        "messages": [{"role": "user", "content": "Hello"}],
    }
    assert "temperature" not in body and "tools" not in body


def test_anthropic_streaming() -> None:
    mock = Mock({("POST", "/v1/messages"): [sse_response(fx.ANTHROPIC_STREAM)]})
    events = run(collect(anthropic(mock).stream(req())))
    assert [e.text for e in events if isinstance(e, TextDelta)] == ["مرحبا", " world"]
    end = events[-1]
    assert isinstance(end, StreamEnd)
    assert end.result.text == "مرحبا world" and end.result.stop_reason == "end_turn"
    assert end.result.usage.input_tokens == 25 and end.result.usage.output_tokens == 9
    assert end.result.request_id == "msg_fixture_2"
    assert json.loads(mock.requests[0].content)["stream"] is True


def test_anthropic_stream_error_event_keeps_partial_text() -> None:
    mock = Mock({("POST", "/v1/messages"): [sse_response(fx.ANTHROPIC_STREAM_ERROR)]})
    with pytest.raises(ProviderError) as exc:
        run(collect(anthropic(mock).stream(req())))
    assert exc.value.kind is ErrorKind.OVERLOADED and exc.value.partial_text == "مرحبا"


def test_truncated_stream_is_a_protocol_error_with_partial_text() -> None:
    mock = Mock({("POST", "/v1/messages"): [sse_response(fx.ANTHROPIC_STREAM_TRUNCATED)]})
    with pytest.raises(ProviderError) as exc:
        run(collect(anthropic(mock).stream(req())))
    assert exc.value.kind is ErrorKind.PROTOCOL and exc.value.partial_text == "مرحبا world"


def test_malformed_stream_event() -> None:
    mock = Mock(
        {("POST", "/v1/messages"): [sse_response(b"event: message_start\ndata: {nope\n\n")]}
    )
    with pytest.raises(ProviderError) as exc:
        run(collect(anthropic(mock).stream(req())))
    assert exc.value.kind is ErrorKind.PROTOCOL


@pytest.mark.parametrize(
    ("status", "body", "kind"),
    [
        (
            401,
            fx.anthropic_error("authentication_error", "invalid x-api-key"),
            ErrorKind.AUTHENTICATION,
        ),
        (403, fx.anthropic_error("permission_error", "no access"), ErrorKind.PERMISSION),
        (
            400,
            fx.anthropic_error("invalid_request_error", "max_tokens: too large"),
            ErrorKind.INVALID_REQUEST,
        ),
        (404, fx.anthropic_error("not_found_error", "model: nope"), ErrorKind.NOT_FOUND),
        (402, fx.anthropic_error("billing_error", "credit balance too low"), ErrorKind.PERMISSION),
    ],
)
def test_non_transient_errors_are_not_retried(status: int, body: Any, kind: ErrorKind) -> None:
    mock = Mock({("POST", "/v1/messages"): [httpx.Response(status, json=body)]})
    with pytest.raises(ProviderError) as exc:
        run(anthropic(mock).generate(req()))
    assert exc.value.kind is kind and exc.value.status_code == status
    assert not exc.value.retryable and len(mock.requests) == 1


def test_rate_limit_retried_honouring_retry_after() -> None:
    limited = httpx.Response(
        429, json=fx.anthropic_error("rate_limit_error", "slow down"), headers={"retry-after": "3"}
    )
    mock = Mock(
        {("POST", "/v1/messages"): [limited, httpx.Response(200, json=fx.ANTHROPIC_MESSAGE)]}
    )
    result = run(anthropic(mock).generate(req()))
    assert result.text and len(mock.requests) == 2 and mock.sleeps == [3.0]


def test_overload_exhausts_bounded_retries() -> None:
    overloaded = httpx.Response(529, json=fx.anthropic_error("overloaded_error", "Overloaded"))
    mock = Mock({("POST", "/v1/messages"): [overloaded]})
    with pytest.raises(ProviderError) as exc:
        run(anthropic(mock).generate(req()))
    assert exc.value.kind is ErrorKind.OVERLOADED and exc.value.retryable
    assert len(mock.requests) == 3 and len(mock.sleeps) == 2  # 1 try + max_retries=2
    assert all(0 < s <= 8 for s in mock.sleeps)


def test_retry_after_is_capped_and_spend_cap_not_retried() -> None:
    huge = httpx.Response(
        429, json=fx.anthropic_error("rate_limit_error", "x"), headers={"retry-after": "3600"}
    )
    mock = Mock({("POST", "/v1/messages"): [huge, httpx.Response(200, json=fx.ANTHROPIC_MESSAGE)]})
    run(anthropic(mock).generate(req()))
    assert mock.sleeps == [20.0]

    cap = httpx.Response(
        429,
        json=fx.anthropic_error(
            "rate_limit_error", "spend limit", code="enforced_spend_limit_reached"
        ),
    )
    mock = Mock({("POST", "/v1/messages"): [cap]})
    with pytest.raises(ProviderError) as exc:
        run(anthropic(mock).generate(req()))
    assert exc.value.code == "enforced_spend_limit_reached" and not exc.value.retryable
    assert len(mock.requests) == 1


def test_network_failures() -> None:
    refused = httpx.ConnectError("connection refused")
    mock = Mock({("POST", "/v1/messages"): [refused]})
    with pytest.raises(ProviderError) as exc:
        run(anthropic(mock).generate(req()))
    assert exc.value.kind is ErrorKind.UNAVAILABLE and len(mock.requests) == 3

    # A drop after the request was sent may have been processed: never retried.
    mock = Mock({("POST", "/v1/messages"): [httpx.ReadError("connection reset")]})
    with pytest.raises(ProviderError) as exc:
        run(anthropic(mock).generate(req()))
    assert exc.value.kind is ErrorKind.NETWORK and len(mock.requests) == 1

    mock = Mock({("POST", "/v1/messages"): [httpx.ReadTimeout("slow")]})
    with pytest.raises(ProviderError) as exc:
        run(anthropic(mock).generate(req()))
    assert exc.value.kind is ErrorKind.TIMEOUT and len(mock.requests) == 1


def test_non_json_and_malformed_bodies() -> None:
    mock = Mock({("POST", "/v1/messages"): [httpx.Response(502, text="<html>bad gateway</html>")]})
    with pytest.raises(ProviderError) as exc:
        run(anthropic(mock, max_retries=0).generate(req()))
    assert exc.value.kind is ErrorKind.SERVER
    mock = Mock({("POST", "/v1/messages"): [httpx.Response(200, text="not json")]})
    with pytest.raises(ProviderError, match="not valid JSON"):
        run(anthropic(mock).generate(req()))
    mock = Mock({("POST", "/v1/messages"): [httpx.Response(200, json={"id": "x"})]})
    with pytest.raises(ProviderError, match="no content"):
        run(anthropic(mock).generate(req()))


def test_anthropic_models_and_health() -> None:
    page1 = {
        "data": [
            {
                "id": "claude-opus-5-5",
                "display_name": "Claude Opus 5.5",
                "max_input_tokens": 1_000_000,
                "max_tokens": 128_000,
            }
        ],
        "has_more": True,
        "last_id": "claude-opus-5-5",
    }
    page2 = {"data": [{"id": "claude-haiku-5-5", "max_input_tokens": 1_000_000}], "has_more": False}
    mock = Mock(
        {("GET", "/v1/models"): [httpx.Response(200, json=page1), httpx.Response(200, json=page2)]}
    )
    models = run(anthropic(mock).list_models())
    assert [m.id for m in models] == ["claude-opus-5-5", "claude-haiku-5-5"]
    assert models[0].max_output_tokens == 128_000 and models[1].max_output_tokens is None
    assert mock.requests[1].url.params["after_id"] == "claude-opus-5-5"

    ok = Mock({("GET", "/v1/models"): [httpx.Response(200, json={"data": []})]})
    status = run(anthropic(ok).health())
    assert status.state == "available" and status.latency_ms is not None
    bad = Mock(
        {
            ("GET", "/v1/models"): [
                httpx.Response(
                    401, json=fx.anthropic_error("authentication_error", "invalid x-api-key")
                )
            ]
        }
    )
    assert run(anthropic(bad).health()).state == "error"
    down = Mock({("GET", "/v1/models"): [httpx.ConnectError("refused")]})
    assert run(anthropic(down).health()).state == "unavailable"


# ---- OpenAI-compatible --------------------------------------------------------------------


def openai(mock: Mock, key: str | None = fx.FAKE_OPENAI_KEY) -> OpenAICompatibleProvider:
    return OpenAICompatibleProvider(
        base_url="https://llm.example.test/v1",
        secret=SecretStr(key) if key else None,
        **mock.kwargs(),
    )


def test_openai_compatible_generate_and_stream() -> None:
    mock = Mock(
        {
            ("POST", "/v1/chat/completions"): [
                httpx.Response(200, json=fx.OPENAI_COMPLETION),
                sse_response(fx.OPENAI_STREAM),
            ]
        }
    )
    provider = openai(mock)
    result = run(provider.generate(req(model="example-model", system="sys")))
    assert result.text == "Hi there." and result.stop_reason == "max_tokens"
    assert result.usage.input_tokens == 10 and result.usage.output_tokens == 4
    body = json.loads(mock.requests[0].content)
    assert body["messages"][0] == {"role": "system", "content": "sys"}
    assert mock.requests[0].headers["authorization"] == f"Bearer {fx.FAKE_OPENAI_KEY}"

    events = run(collect(provider.stream(req(model="example-model"))))
    assert "".join(e.text for e in events if isinstance(e, TextDelta)) == "Hello"
    end = events[-1].result
    assert end.stop_reason == "end_turn" and end.usage.output_tokens == 2
    assert json.loads(mock.requests[1].content)["stream_options"] == {"include_usage": True}


def test_openai_compatible_without_usage_or_key() -> None:
    mock = Mock({("POST", "/v1/chat/completions"): [sse_response(fx.OPENAI_STREAM_NO_USAGE)]})
    events = run(collect(openai(mock, key=None).stream(req(model="m"))))
    assert not events[-1].result.usage.reported  # recorded as unknown, never as zero
    assert "authorization" not in mock.requests[0].headers


def test_openai_compatible_stream_with_finish_reason_but_no_done_is_complete() -> None:
    """Gemini's OpenAI-compatible endpoint can close the stream after the finish_reason chunk
    without sending [DONE]: the answer is complete, not a protocol error."""
    no_done = sse((None, fx.openai_chunk("Hel")), (None, fx.openai_chunk("lo", finish="stop")))
    mock = Mock({("POST", "/v1/chat/completions"): [sse_response(no_done)]})
    events = run(collect(openai(mock).stream(req(model="m"))))
    assert "".join(e.text for e in events if isinstance(e, TextDelta)) == "Hello"
    assert events[-1].result.stop_reason == "end_turn"


def test_openai_compatible_errors() -> None:
    body = {
        "error": {
            "message": "Incorrect API key",
            "type": "invalid_request_error",
            "code": "invalid_api_key",
        }
    }
    mock = Mock({("POST", "/v1/chat/completions"): [httpx.Response(401, json=body)]})
    with pytest.raises(ProviderError) as exc:
        run(openai(mock).generate(req(model="m")))
    assert exc.value.kind is ErrorKind.AUTHENTICATION and exc.value.code == "invalid_api_key"
    truncated = sse((None, fx.openai_chunk("par")))
    mock = Mock({("POST", "/v1/chat/completions"): [sse_response(truncated)]})
    with pytest.raises(ProviderError) as exc:
        run(collect(openai(mock).stream(req(model="m"))))
    assert exc.value.kind is ErrorKind.PROTOCOL and exc.value.partial_text == "par"


def sse(*events: tuple[str | None, object]) -> bytes:
    return fx.sse(*events)


# ---- Ollama -------------------------------------------------------------------------------


def ollama(mock: Mock) -> OllamaProvider:
    return OllamaProvider(base_url="http://127.0.0.1:11434", **mock.kwargs())


def test_ollama_discovery_inference_and_streaming() -> None:
    mock = Mock(
        {
            ("GET", "/api/tags"): [httpx.Response(200, json=fx.OLLAMA_TAGS)],
            ("GET", "/api/version"): [httpx.Response(200, json={"version": "0.9.0"})],
            ("POST", "/api/chat"): [
                httpx.Response(200, json=fx.OLLAMA_CHAT),
                httpx.Response(200, content=fx.OLLAMA_STREAM),
            ],
        }
    )
    provider = ollama(mock)
    models = run(provider.list_models())
    assert models[0].id == "qwen2.5:1.5b" and models[0].local
    assert models[0].details["parameter_size"] == "1.5B"
    assert run(provider.health()).detail == "ollama 0.9.0"
    result = run(provider.generate(req(model="qwen2.5:1.5b", max_tokens=64)))
    assert result.text == "Local." and result.stop_reason == "max_tokens"
    assert json.loads(mock.requests[2].content)["options"] == {"num_predict": 64}
    events = run(collect(provider.stream(req(model="qwen2.5:1.5b"))))
    assert "".join(e.text for e in events if isinstance(e, TextDelta)) == "Local"
    assert events[-1].result.usage == TokenUsage(input_tokens=14, output_tokens=2)
    assert all("authorization" not in r.headers for r in mock.requests)
    # Never pulls models or starts anything.
    assert {r.url.path for r in mock.requests} <= {"/api/tags", "/api/version", "/api/chat"}


def test_ollama_unavailable_and_missing_model() -> None:
    down = Mock({("GET", "/api/version"): [httpx.ConnectError("refused")]})
    status = run(ollama(down).health())
    assert status.state == "unavailable" and "cannot connect" in status.detail
    missing = Mock(
        {
            ("POST", "/api/chat"): [
                httpx.Response(404, json={"error": "model 'nope' not found, try pulling it first"})
            ]
        }
    )
    with pytest.raises(ProviderError) as exc:
        run(ollama(missing).generate(req(model="nope")))
    assert exc.value.kind is ErrorKind.NOT_FOUND


def test_loopback_providers_bypass_proxies(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid:3128")
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.invalid:3128")
    assert OllamaProvider(base_url="http://127.0.0.1:11434")._client.trust_env is False
    assert (
        AnthropicProvider(
            base_url="https://api.anthropic.com", secret=SecretStr("x")
        )._client.trust_env
        is True
    )


# ---- secrets ------------------------------------------------------------------------------


def test_secrets_never_leak(caplog: pytest.LogCaptureFixture, tmp_path: Path) -> None:
    caplog.set_level(logging.DEBUG)
    echo = {
        "type": "error",
        "error": {"type": "authentication_error", "message": f"bad key {fx.FAKE_ANTHROPIC_KEY}"},
    }
    mock = Mock({("POST", "/v1/messages"): [httpx.Response(401, json=echo)]})
    provider = anthropic(mock)
    with pytest.raises(ProviderError) as exc:
        run(provider.generate(req()))
    for text in (
        str(exc.value),
        json.dumps(exc.value.to_dict()),
        json.dumps(provider.describe()),
        caplog.text,
    ):
        assert fx.FAKE_ANTHROPIC_KEY not in text
    assert "[REDACTED]" in exc.value.message

    # A custom-format key (no known prefix) is scrubbed by value.
    odd = "zz-custom-credential-123456"
    body = {"error": {"message": f"key {odd} rejected"}}
    mock = Mock({("POST", "/v1/chat/completions"): [httpx.Response(401, json=body)]})
    with pytest.raises(ProviderError) as exc:
        run(openai(mock, key=odd).generate(req(model="m")))
    assert odd not in str(exc.value)

    settings = load_settings(
        profile="test", data_dir=str(tmp_path), anthropic_api_key=fx.FAKE_ANTHROPIC_KEY
    )
    assert fx.FAKE_ANTHROPIC_KEY not in repr(settings) + str(settings.model_dump())


def test_profiles_cannot_supply_keys(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from vector.kernel import config

    monkeypatch.setattr(
        config,
        "load_profile_yaml",
        lambda _p: {"anthropic_api_key": "sk-ant-from-profile-xxxxxxxxxx"},
    )
    assert load_settings(profile="test", data_dir=str(tmp_path)).anthropic_api_key is None


@pytest.mark.parametrize(
    "url",
    ["http://api.example.com", "https://user:pw@h.test", "ftp://h.test", "https://h.test/v1?key=x"],
)
def test_unsafe_provider_urls_rejected(url: str, tmp_path: Path) -> None:
    from vector.kernel.errors import ConfigError

    with pytest.raises(ConfigError):
        load_settings(profile="test", data_dir=str(tmp_path), openai_compat_base_url=url)


# ---- catalog, registry, usage -------------------------------------------------------------


def test_catalog_metadata_and_discovery_merge() -> None:
    catalog = ModelCatalog.load()
    opus = catalog.get("anthropic", "claude-opus-5-5")
    assert opus and opus.context_window == 1_000_000 and opus.max_output_tokens == 128_000
    assert all(m.pricing is None for m in catalog.list())  # no invented prices
    catalog.merge_discovered(
        "anthropic",
        [
            ModelInfo(
                provider="anthropic",
                id="claude-opus-5-5",
                display_name="Opus (live)",
                source="discovered",
            )
        ],
    )
    catalog.merge_discovered(
        "ollama", [ModelInfo(provider="ollama", id="phi4-mini", local=True, source="discovered")]
    )
    merged = catalog.get("anthropic", "claude-opus-5-5")
    assert merged and merged.display_name == "Opus (live)" and merged.context_window == 1_000_000
    assert [m.id for m in catalog.list("ollama")] == ["phi4-mini"]
    assert catalog.get("ollama", "missing") is None


def test_catalog_rejects_bad_files(tmp_path: Path) -> None:
    from vector.kernel.errors import RegistryError

    bad = tmp_path / "m.yaml"
    bad.write_text("models:\n- provider: x\n  id: y\n  pricing: {input_per_mtok: 1}\n")
    with pytest.raises(RegistryError):
        ModelCatalog.load(bad)
    bad.write_text("models:\n- {provider: x, id: y}\n- {provider: x, id: y}\n")
    with pytest.raises(RegistryError, match="duplicate"):
        ModelCatalog.load(bad)


def test_registry_from_settings(tmp_path: Path) -> None:
    empty = ProviderRegistry.from_settings(load_settings(profile="test", data_dir=str(tmp_path)))
    assert empty.ids() == []
    described = {d["id"]: d for d in empty.describe()}
    assert set(described) == {"anthropic", "openai_compat", "ollama", "gemini"}
    assert all(not d["configured"] and d["configure"] for d in described.values())
    with pytest.raises(ProviderError) as exc:
        empty.get("anthropic")
    assert exc.value.kind is ErrorKind.NOT_CONFIGURED

    full = ProviderRegistry.from_settings(
        load_settings(
            profile="test",
            data_dir=str(tmp_path),
            anthropic_api_key=fx.FAKE_ANTHROPIC_KEY,
            openai_compat_base_url="https://openrouter.ai/api/v1",
            ollama_enabled=True,
        )
    )
    assert full.ids() == ["anthropic", "ollama", "openai_compat"]
    text = json.dumps(full.describe())
    assert fx.FAKE_ANTHROPIC_KEY not in text and '"credential": "set"' in text
    with pytest.raises(ValueError, match="already registered"):
        full.register(OllamaProvider(base_url="http://127.0.0.1:1"))
    run(full.aclose())


def test_cost_is_unknown_without_a_sourced_price() -> None:
    usage = TokenUsage(input_tokens=1_000_000, output_tokens=500_000)
    assert estimate_cost(usage, None) == ("unknown", None)
    price = Pricing(
        input_per_mtok=Decimal("1.5"),
        output_per_mtok=Decimal("6"),
        source="https://example.test/pricing (test fixture)",
        as_of=date(2026, 12, 1),
    )
    assert estimate_cost(usage, price) == ("estimated", Decimal("4.500000"))
    assert estimate_cost(TokenUsage(input_tokens=5), price) == ("unknown", None)
    with pytest.raises(ValidationError):
        Pricing(
            input_per_mtok=Decimal(1), output_per_mtok=Decimal(1), source="", as_of=date(2026, 1, 1)
        )


# ---- ModelClient --------------------------------------------------------------------------


class Recorder:
    def __init__(self) -> None:
        self.records: list[UsageRecord] = []
        self.auth_calls: list[tuple[str, str, str]] = []
        self.deny = False

    def sink(self, record: UsageRecord) -> None:
        self.records.append(record)

    def authorize(self, actor: str, provider: str, model: str) -> None:
        self.auth_calls.append((actor, provider, model))
        if self.deny:
            raise PermissionError("Guardian: R2 exceeds autonomy L0")


def client_with(provider: Any, rec: Recorder, catalog: ModelCatalog | None = None) -> ModelClient:
    registry = ProviderRegistry()
    registry.register(provider)
    return ModelClient(
        registry, catalog or ModelCatalog.load(), authorize=rec.authorize, usage_sink=rec.sink
    )


def test_client_records_usage_for_success_and_failure() -> None:
    mock = Mock(
        {
            ("POST", "/v1/messages"): [
                httpx.Response(200, json=fx.ANTHROPIC_MESSAGE),
                httpx.Response(400, json=fx.anthropic_error("invalid_request_error", "bad")),
            ]
        }
    )
    rec = Recorder()
    client = client_with(anthropic(mock), rec)
    run(client.generate("anthropic", req(), conversation_id="c1"))
    with pytest.raises(ProviderError):
        run(client.generate("anthropic", req()))
    ok, err = rec.records
    assert (ok.status, ok.input_tokens, ok.output_tokens, ok.usage_source) == (
        "ok",
        12,
        7,
        "provider",
    )
    assert ok.cost_status == "unknown" and ok.cost_estimate_usd is None
    assert ok.conversation_id == "c1" and ok.operation == "generate"
    assert (err.status, err.error_kind, err.input_tokens, err.usage_source) == (
        "error",
        "invalid_request",
        None,
        "none",
    )
    assert rec.auth_calls == [("user:owner", "anthropic", "claude-opus-5-5")] * 2


def test_client_estimates_cost_only_with_configured_price() -> None:
    price = Pricing(
        input_per_mtok=Decimal("2"),
        output_per_mtok=Decimal("10"),
        source="https://example.test/pricing (test fixture)",
        as_of=date(2026, 12, 1),
    )
    catalog = ModelCatalog([ModelInfo(provider="anthropic", id="claude-opus-5-5", pricing=price)])
    mock = Mock({("POST", "/v1/messages"): [httpx.Response(200, json=fx.ANTHROPIC_MESSAGE)]})
    rec = Recorder()
    run(client_with(anthropic(mock), rec, catalog).generate("anthropic", req()))
    assert rec.records[0].cost_status == "estimated"
    assert rec.records[0].cost_estimate_usd == "0.000094"  # 12*2/1e6 + 7*10/1e6


def test_guardian_refusal_happens_before_any_network_call() -> None:
    mock = Mock({("POST", "/v1/messages"): [httpx.Response(200, json=fx.ANTHROPIC_MESSAGE)]})
    rec = Recorder()
    rec.deny = True
    client = client_with(anthropic(mock), rec)
    with pytest.raises(ProviderError) as exc:
        run(client.generate("anthropic", req(), actor="agent:research"))
    assert exc.value.kind is ErrorKind.FORBIDDEN and mock.requests == []

    async def stream_denied() -> None:
        async for _ in client.stream("anthropic", req()):
            pass

    with pytest.raises(ProviderError):
        run(stream_denied())
    assert mock.requests == [] and rec.records == []
    with pytest.raises(ProviderError) as exc:
        run(client.generate("ollama", req()))
    assert exc.value.kind is ErrorKind.NOT_CONFIGURED


def test_client_deadline_times_out() -> None:
    async def slow(_request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(5)
        return httpx.Response(200, json=fx.ANTHROPIC_MESSAGE)

    mock = Mock({("POST", "/v1/messages"): [slow]})
    rec = Recorder()
    with pytest.raises(ProviderError) as exc:
        run(client_with(anthropic(mock), rec).generate("anthropic", req(timeout_s=1)))
    assert exc.value.kind is ErrorKind.TIMEOUT
    assert rec.records[0].status == "error" and rec.records[0].error_kind == "timeout"


def test_client_cancellation_of_generate() -> None:
    started = asyncio.Event()

    async def slow(_request: httpx.Request) -> httpx.Response:
        started.set()
        await asyncio.sleep(30)
        return httpx.Response(200, json=fx.ANTHROPIC_MESSAGE)

    rec = Recorder()

    async def scenario() -> None:
        client = client_with(anthropic(Mock({("POST", "/v1/messages"): [slow]})), rec)
        task = asyncio.create_task(client.generate("anthropic", req()))
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    run(scenario())
    assert rec.records[0].status == "cancelled"


def test_client_stream_success_and_early_stop() -> None:
    rec = Recorder()

    async def scenario() -> tuple[list[Any], str]:
        mock = Mock({("POST", "/v1/messages"): [sse_response(fx.ANTHROPIC_STREAM)]})
        client = client_with(anthropic(mock), rec)
        events = [e async for e in client.stream("anthropic", req())]
        stream = client.stream("anthropic", req())
        first = await anext(stream)  # consumer stops after the first delta
        await stream.aclose()
        return events, first.text

    events, first = run(scenario())
    assert isinstance(events[-1], StreamEnd) and first == "مرحبا"
    full, stopped = rec.records
    assert (full.status, full.operation, full.output_tokens) == ("ok", "stream", 9)
    assert stopped.status == "cancelled" and stopped.usage_source == "none"


def test_persistent_usage_sink(tmp_path: Path) -> None:
    db = Database.open(tmp_path / "v.db")
    try:
        mock = Mock({("POST", "/v1/messages"): [httpx.Response(200, json=fx.ANTHROPIC_MESSAGE)]})
        registry = ProviderRegistry()
        registry.register(anthropic(mock))
        rec = Recorder()
        client = ModelClient(
            registry,
            ModelCatalog.load(),
            authorize=rec.authorize,
            usage_sink=PersistentUsageSink(db),
        )
        run(client.generate("anthropic", req()))
        with db.read() as uow:
            rows = list(uow.usage.list(provider=None, limit=10, offset=0))
            summary = list(uow.usage.summary(since=None))
            log = [c.entity for c in uow.changes.since("", 10)]
        assert rows[0].input_tokens == 12 and rows[0].cost_status == "unknown"
        assert summary[0]["requests"] == 1 and summary[0]["cost_unknown"] == 1
        assert summary[0]["input_tokens"] == 12 and summary[0]["without_usage"] == 0
        assert log == ["usage_record"]
        db.close()
        PersistentUsageSink(db)(rows[0])  # closed DB: logged, never raised
    finally:
        db.close()


def test_deterministic_requests_fix_sampling_where_the_provider_accepts_it() -> None:
    req = GenerationRequest(
        model="m", messages=(ChatMessage(role="user", content="hi"),), deterministic=True
    )
    body = openai(Mock({}))._body(req, stream=False)
    assert body["temperature"] == 0 and body["seed"] == 0
    opts = ollama(Mock({}))._body(req, stream=False)["options"]
    assert opts["temperature"] == 0 and opts["seed"] == 0
    free = req.model_copy(update={"deterministic": False})
    assert "temperature" not in openai(Mock({}))._body(free, stream=False)


def test_hidden_reasoning_switch_is_sent_only_when_set() -> None:
    req = GenerationRequest(model="m", messages=(ChatMessage(role="user", content="hi"),))
    assert "chat_template_kwargs" not in openai(Mock({}))._body(req, stream=False)
    assert "think" not in ollama(Mock({}))._body(req, stream=False)
    off = req.model_copy(update={"thinking": False})
    assert openai(Mock({}))._body(off, stream=True)["chat_template_kwargs"] == {
        "enable_thinking": False
    }
    assert ollama(Mock({}))._body(off, stream=False)["think"] is False
