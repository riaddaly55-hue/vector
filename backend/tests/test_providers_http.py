"""Integration tests against a real loopback HTTP server (no external network, no keys).

They exercise what MockTransport cannot: chunked streaming over a socket, idle timeouts,
a connection dropped mid-stream, refused connections, and that cancelling a stream really
closes the TCP connection on the server side.
"""

from __future__ import annotations

import asyncio
import json
import socket
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from pydantic import SecretStr

from tests import provider_fixtures as fx
from vector.providers import (
    ChatMessage,
    ErrorKind,
    GenerationRequest,
    ModelCatalog,
    ModelClient,
    ProviderError,
    ProviderRegistry,
    StreamEnd,
    TextDelta,
)
from vector.providers.adapters.anthropic import AnthropicProvider
from vector.providers.adapters.ollama import OllamaProvider
from vector.providers.adapters.openai_compat import OpenAICompatibleProvider


class State:
    def __init__(self) -> None:
        self.disconnected = threading.Event()
        self.headers: list[dict[str, str]] = []


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    state: State

    def log_message(self, *_args: Any) -> None:
        pass

    def _chunk(self, data: bytes) -> None:
        self.wfile.write(f"{len(data):x}\r\n".encode() + data + b"\r\n")
        self.wfile.flush()

    def _start(self, ctype: str) -> None:
        self.send_response(200)
        self.send_header("content-type", ctype)
        self.send_header("transfer-encoding", "chunked")
        self.end_headers()

    def do_GET(self) -> None:
        if self.path == "/api/version":
            body = b'{"version": "0.0.0-test"}'
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    def do_POST(self) -> None:
        length = int(self.headers.get("content-length", "0"))
        body = json.loads(self.rfile.read(length) or b"{}")
        self.state.headers.append({k.lower(): v for k, v in self.headers.items()})
        model = body.get("model", "")
        if self.path == "/v1/messages" and model == "slow-stream":
            self._start("text/event-stream")
            events = fx.ANTHROPIC_STREAM.split(b"\n\n")
            for part in events:
                if part.strip():
                    self._chunk(part + b"\n\n")
                    time.sleep(0.05)
            self._chunk(b"")
        elif self.path == "/v1/messages" and model == "stall":
            self._start("text/event-stream")
            self._chunk(fx.ANTHROPIC_STREAM.split(b"\n\n")[0] + b"\n\n")
            time.sleep(3)  # longer than the client's idle timeout
        elif self.path == "/v1/messages" and model == "drop":
            self._start("text/event-stream")
            first_delta = b"\n\n".join(fx.ANTHROPIC_STREAM.split(b"\n\n")[:4]) + b"\n\n"
            self._chunk(first_delta)
            self.connection.shutdown(socket.SHUT_RDWR)  # abrupt close mid-stream
            self.close_connection = True
        elif self.path == "/v1/messages" and model == "endless":
            self._start("text/event-stream")
            self._chunk(b"\n\n".join(fx.ANTHROPIC_STREAM.split(b"\n\n")[:3]) + b"\n\n")
            delta = fx.sse(
                (
                    "content_block_delta",
                    {
                        "type": "content_block_delta",
                        "index": 0,
                        "delta": {"type": "text_delta", "text": "."},
                    },
                )
            )
            try:
                for _ in range(400):
                    self._chunk(delta)
                    time.sleep(0.025)
            except (BrokenPipeError, ConnectionResetError):
                self.state.disconnected.set()
                self.close_connection = True
        elif self.path == "/v1/chat/completions":
            self._start("text/event-stream")
            for part in fx.OPENAI_STREAM.split(b"\n\n"):
                if part.strip():
                    self._chunk(part + b"\n\n")
            self._chunk(b"")
        elif self.path == "/api/chat":
            self._start("application/x-ndjson")
            for line in fx.OLLAMA_STREAM.splitlines(keepends=True):
                self._chunk(line)
            self._chunk(b"")
        else:
            self.send_response(404)
            self.send_header("content-length", "0")
            self.end_headers()


@pytest.fixture
def server() -> Iterator[tuple[str, State]]:
    state = State()
    handler = type("H", (Handler,), {"state": state})
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    httpd.daemon_threads = True
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}", state
    httpd.shutdown()
    httpd.server_close()


def req(model: str, **kw: Any) -> GenerationRequest:
    return GenerationRequest(model=model, messages=(ChatMessage(role="user", content="hi"),), **kw)


def anthropic(url: str) -> AnthropicProvider:
    return AnthropicProvider(base_url=url, secret=SecretStr(fx.FAKE_ANTHROPIC_KEY), max_retries=0)


async def drain(stream: Any) -> list[Any]:
    return [e async for e in stream]


def test_real_socket_streaming_all_providers(server: tuple[str, State]) -> None:
    url, state = server

    async def scenario() -> None:
        for provider, model in (
            (anthropic(url), "slow-stream"),
            (OpenAICompatibleProvider(base_url=f"{url}/v1"), "m"),
            (OllamaProvider(base_url=url), "qwen2.5:1.5b"),
        ):
            events = await drain(provider.stream(req(model)))
            deltas = [e for e in events if isinstance(e, TextDelta)]
            assert len(deltas) >= 2 and isinstance(events[-1], StreamEnd)
            assert events[-1].result.usage.reported
            await provider.aclose()

    asyncio.run(scenario())
    assert state.headers[0]["x-api-key"] == fx.FAKE_ANTHROPIC_KEY


def test_stream_idle_timeout(server: tuple[str, State]) -> None:
    url, _ = server
    with pytest.raises(ProviderError) as exc:
        asyncio.run(drain(anthropic(url).stream(req("stall", timeout_s=1))))
    assert exc.value.kind is ErrorKind.TIMEOUT


def test_connection_dropped_mid_stream(server: tuple[str, State]) -> None:
    url, _ = server
    with pytest.raises(ProviderError) as exc:
        asyncio.run(drain(anthropic(url).stream(req("drop"))))
    assert exc.value.kind in {ErrorKind.NETWORK, ErrorKind.PROTOCOL}
    assert exc.value.partial_text == "مرحبا"


def test_refused_connection_is_unavailable() -> None:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]  # closed again before the request: nothing listens
    provider = OllamaProvider(base_url=f"http://127.0.0.1:{port}", max_retries=0)
    status = asyncio.run(provider.health())
    assert status.state == "unavailable"


def test_cancelling_a_stream_closes_the_connection(server: tuple[str, State]) -> None:
    url, state = server
    records: list[Any] = []
    registry = ProviderRegistry()
    registry.register(anthropic(url))
    client = ModelClient(
        registry, ModelCatalog.load(), authorize=lambda *_: None, usage_sink=records.append
    )

    async def scenario() -> int:
        received = 0
        three = asyncio.Event()

        async def consume() -> None:
            nonlocal received
            async for event in client.stream("anthropic", req("endless")):
                if isinstance(event, TextDelta):
                    received += 1
                    if received == 3:
                        three.set()

        task = asyncio.create_task(consume())
        await asyncio.wait_for(three.wait(), 10)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await registry.aclose()
        return received

    received = asyncio.run(scenario())
    assert received >= 3
    assert state.disconnected.wait(5), "server never saw the client go away"
    assert records[0].status == "cancelled" and records[0].operation == "stream"
