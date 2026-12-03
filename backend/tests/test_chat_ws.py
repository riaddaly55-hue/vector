"""End-to-end acceptance test of the Day 5 vertical workflow over real sockets, offline.

* the gateway runs in a real uvicorn server on a loopback port;
* the model is a mock Ollama-compatible HTTP server on another loopback port, reached
  through the real Ollama adapter (chunked NDJSON streaming over TCP);
* the client speaks raw WebSocket (wsproto) with the token as a subprotocol.

The mock model's text is canned test data. These tests prove the plumbing (understanding,
context, routing, Guardian, streaming, verification, persistence, restart), not model
intelligence.
"""

from __future__ import annotations

import contextlib
import json
import socket
import threading
import time
import uuid
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar

import httpx
import pytest
import uvicorn
from wsproto import ConnectionType, WSConnection
from wsproto.events import (
    AcceptConnection,
    CloseConnection,
    Ping,
    RejectConnection,
    Request,
    TextMessage,
)

from vector.api.app import API, create_app
from vector.kernel.config import Settings, load_settings

MODEL = "mock-tiny"
EN = ["This", " is", " a", " mock", " answer", "."]
AR = ["هذه", " إجابة", " تجريبية", "."]


# ---- mock Ollama-compatible model server ----------------------------------------------


class MockOllama(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    seen: ClassVar[list[dict[str, Any]]] = []

    def log_message(self, *_a: Any) -> None:
        pass

    def _chunk(self, obj: dict[str, Any]) -> None:
        data = (json.dumps(obj) + "\n").encode()
        self.wfile.write(f"{len(data):x}\r\n".encode() + data + b"\r\n")
        self.wfile.flush()

    def do_GET(self) -> None:
        body = json.dumps({"version": "0.0.0-mock"}).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        req = json.loads(self.rfile.read(int(self.headers["content-length"])))
        type(self).seen.append(req)
        last = req["messages"][-1]["content"]
        arabic = any("؀" <= ch <= "ۿ" for ch in last)
        parts = AR if arabic else EN
        self.send_response(200)
        self.send_header("content-type", "application/x-ndjson")
        self.send_header("transfer-encoding", "chunked")
        self.end_headers()
        for i, p in enumerate(parts):
            if "SLOW" in last:
                time.sleep(0.3)
            if "DROP" in last and i == 2:
                self.wfile.flush()
                self.connection.shutdown(socket.SHUT_RDWR)  # die mid-stream
                return
            self._chunk(
                {"model": MODEL, "message": {"role": "assistant", "content": p}, "done": False}
            )
        self._chunk(
            {
                "model": MODEL,
                "message": {"role": "assistant", "content": ""},
                "done": True,
                "done_reason": "stop",
                "prompt_eval_count": 21,
                "eval_count": len(parts),
            }
        )
        self.wfile.write(b"0\r\n\r\n")


@pytest.fixture
def ollama() -> Iterator[int]:
    MockOllama.seen = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), MockOllama)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_address[1]
    server.shutdown()
    server.server_close()


# ---- gateway server -----------------------------------------------------------------


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class Gateway:
    def __init__(self, settings: Settings) -> None:
        self.app = create_app(settings)
        self.port = settings.port
        self.server = uvicorn.Server(
            uvicorn.Config(
                self.app, host="127.0.0.1", port=self.port, ws="wsproto", log_level="warning"
            )
        )
        self.thread = threading.Thread(target=self.server.run, daemon=True)

    def __enter__(self) -> Gateway:
        self.thread.start()
        deadline = time.monotonic() + 10
        while not self.server.started:
            assert time.monotonic() < deadline, "server did not start"
            time.sleep(0.02)
        return self

    def __exit__(self, *_exc: object) -> None:
        self.server.should_exit = True
        self.thread.join(10)
        self.app.state.ctx.close()

    @property
    def token(self) -> str:
        return str(self.app.state.ctx.token)

    def get(self, path: str) -> Any:
        r = httpx.get(
            f"http://127.0.0.1:{self.port}{API}{path}",
            headers={"Authorization": f"Bearer {self.token}"},
            timeout=10,
        )
        r.raise_for_status()
        return r.json()


def make_settings(tmp: Path, ollama_port: int, port: int, **extra: Any) -> Settings:
    data = tmp / "data"
    data.mkdir(parents=True, exist_ok=True)
    (data / "models.local.yaml").write_text(
        f"""
models:
- provider: ollama
  id: {MODEL}
  context_window: 8192
  max_output_tokens: 2048
  details: {{parameter_size: 0.5B}}
  capabilities:
  - role: general
    level: 2
    evidence: {{kind: user_declared, source: test fixture (mock server), verified_on: 2026-12-03}}
  - role: programming
    level: 2
    evidence: {{kind: user_declared, source: test fixture (mock server), verified_on: 2026-12-03}}
""",
        encoding="utf-8",
    )
    return load_settings(
        profile="test",
        data_dir=str(data),
        frontend_dist=str(tmp / "nodist"),
        port=port,
        ollama_enabled=True,
        ollama_base_url=f"http://127.0.0.1:{ollama_port}",
        local_model_max_params_b=1.0,
        core_stream_idle_timeout_s=5,
        **extra,
    )


# ---- minimal WebSocket client (wsproto over a plain socket) ---------------------------


class Closed(Exception):
    pass


class WS:
    def __init__(self, port: int, subprotocols: list[str], *, origin: str | None = None) -> None:
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=10)
        self.conn = WSConnection(ConnectionType.CLIENT)
        headers = [(b"origin", origin.encode())] if origin else []
        self.sock.sendall(
            self.conn.send(
                Request(
                    host=f"127.0.0.1:{port}",
                    target=f"{API}/chat",
                    subprotocols=subprotocols,
                    extra_headers=headers,
                )
            )
        )
        self.accepted: AcceptConnection | None = None
        self.buffer: list[dict[str, Any]] = []
        self._text = ""
        while self.accepted is None:
            events = self._read()
            for i, ev in enumerate(events):
                if isinstance(ev, AcceptConnection):
                    self.accepted = ev
                    # frames sent right after the handshake can arrive in the same TCP read
                    self._take(events[i + 1 :])
                    break
                if isinstance(ev, (RejectConnection, CloseConnection)):
                    raise Closed(type(ev).__name__)

    def _take(self, events: list[Any]) -> None:
        for ev in events:
            if isinstance(ev, TextMessage):
                self._text += ev.data
                if ev.message_finished:
                    self.buffer.append(json.loads(self._text))
                    self._text = ""
            elif isinstance(ev, Ping):
                self.sock.sendall(self.conn.send(ev.response()))
            elif isinstance(ev, CloseConnection):
                raise Closed(str(ev.code))

    def _read(self) -> list[Any]:
        data = self.sock.recv(65536)
        if not data:
            raise Closed("eof")
        self.conn.receive_data(data)
        return list(self.conn.events())

    def send(self, obj: dict[str, Any]) -> None:
        self.sock.sendall(self.conn.send(TextMessage(data=json.dumps(obj, ensure_ascii=False))))

    def recv(self) -> dict[str, Any]:
        while not self.buffer:
            self._take(self._read())
        return self.buffer.pop(0)

    def until(self, *types: str) -> list[dict[str, Any]]:
        seen = []
        while True:
            ev = self.recv()
            seen.append(ev)
            if ev["type"] in types:
                return seen

    def close(self) -> None:
        with contextlib.suppress(Exception):
            self.sock.sendall(self.conn.send(CloseConnection(code=1000)))
        self.sock.close()


def rid() -> str:
    return "req-" + uuid.uuid4().hex[:16]


# ---- acceptance -------------------------------------------------------------------------


def test_acceptance_workflow_over_real_sockets_and_restart(tmp_path: Path, ollama: int) -> None:
    port = free_port()
    settings = make_settings(tmp_path, ollama, port)
    with Gateway(settings) as gw:
        ws = WS(port, ["vector.chat.v1", f"token.{gw.token}"])
        assert ws.accepted is not None and ws.accepted.subprotocol == "vector.chat.v1"
        assert ws.recv()["type"] == "ready"

        # 1. an Arabic message
        r1 = rid()
        ws.send(
            {"type": "chat.send", "request_id": r1, "content": "مرحبا، ما هو نظام أسماء النطاقات؟"}
        )
        events = ws.until("chat.complete", "chat.failed", "chat.blocked")
        types = [e["type"] for e in events]
        assert types[-1] == "chat.complete", events[-1]
        # 2. intent and task identified
        und = next(e for e in events if e["type"] == "task.understanding")["understanding"]
        assert und["language"] == "ar" and und["intent"] in ("question", "greeting")
        # 4. router selected the eligible local model; decision recorded
        route = next(e for e in events if e["type"] == "task.route")
        assert (route["provider"], route["model"]) == ("ollama", MODEL) and route["decision_id"]
        # 6-7. streamed incrementally through the real adapter
        deltas = [e["text"] for e in events if e["type"] == "chat.delta"]
        assert deltas == AR and types.index("chat.delta") < types.index("chat.complete")
        states = [e["state"] for e in events if e["type"] == "task.state"]
        assert states == [
            "received",
            "understanding",
            "context_loading",
            "model_selection",
            "executing",
            "verifying",
            "completed",
        ]
        # 8. verified for execution integrity
        complete = events[-1]
        assert complete["verification"]["status"] == "passed", complete["verification"]
        conv = complete["conversation_id"]

        # 3. a follow-up in English gets the stored conversation as context
        r2 = rid()
        ws.send(
            {
                "type": "chat.send",
                "request_id": r2,
                "content": "Now explain it in English",
                "conversation_id": conv,
            }
        )
        events2 = ws.until("chat.complete", "chat.failed", "chat.blocked")
        assert events2[-1]["type"] == "chat.complete"
        sent = MockOllama.seen[-1]["messages"]
        assert [m["role"] for m in sent] == ["system", "user", "assistant", "user"]
        assert sent[1]["content"].startswith("مرحبا") and sent[2]["content"] == "".join(AR)
        ws.close()

        # 5. Guardian authorized each model call (audited)
        audit = gw.get("/guardian/audit?limit=200")["items"]
        assert (
            sum(
                1
                for a in audit
                if a["action"] == "authorize:model:ollama" and a["outcome"] == "allow"
            )
            >= 2
        )
        decision_id = complete["decision_id"]

    # 11. restart the application on the same data directory
    with Gateway(make_settings(tmp_path, ollama, port)) as gw2:
        msgs = gw2.get(f"/conversations/{conv}/messages")["items"]
        assert [m["role"] for m in msgs] == ["user", "assistant", "user", "assistant"]
        assert msgs[1]["content"] == "".join(AR) and msgs[3]["content"] == "".join(EN)
        assert msgs[1]["metadata"]["routing_decision_id"] == decision_id
        # 9-10. conversation, usage and routing records preserved
        usage = gw2.get("/usage?limit=10")["items"]
        assert any(
            u["routing_decision_id"] == decision_id and u["output_tokens"] == len(AR) for u in usage
        )
        decision = gw2.get(f"/router/decisions/{decision_id}")
        assert decision["outcome"] == "succeeded" and decision["selected_model"] == MODEL
        task = gw2.get(f"/core/tasks/{complete['task_id']}")
        assert task["state"] == "completed" and task["verification"]["status"] == "passed"
        assert [e["state"] for e in task["events"]][-1] == "completed"
        # a client retrying the same request after the restart gets the stored answer
        ws = WS(port, ["vector.chat.v1", f"token.{gw2.token}"])
        ws.recv()
        ws.send(
            {"type": "chat.send", "request_id": r1, "content": "مرحبا، ما هو نظام أسماء النطاقات؟"}
        )
        dup = ws.recv()
        assert (
            dup["type"] == "chat.duplicate"
            and dup["text"] == "".join(AR)
            and dup["state"] == "completed"
        )
        ws.close()
        assert len(gw2.get(f"/conversations/{conv}/messages")["items"]) == 4


def test_websocket_requires_token_and_valid_messages(tmp_path: Path, ollama: int) -> None:
    port = free_port()
    with Gateway(make_settings(tmp_path, ollama, port)) as gw:
        for protocols in (
            ["vector.chat.v1"],
            ["vector.chat.v1", "token.wrong"],
            [f"token.{gw.token}"],
        ):
            with pytest.raises(Closed):
                WS(port, protocols)
        with pytest.raises(Closed):
            WS(port, ["vector.chat.v1", f"token.{gw.token}"], origin="https://evil.example")
        ws = WS(port, ["vector.chat.v1", f"token.{gw.token}"])
        ws.recv()
        ws.send({"type": "chat.send", "request_id": "x", "content": "hi"})  # bad request id
        err = ws.recv()
        assert err["type"] == "error" and err["code"] == "invalid_message"
        ws.send({"type": "chat.send", "request_id": rid(), "content": "hi", "role": "assistant"})
        assert ws.recv()["code"] == "invalid_message"  # clients cannot forge assistant turns
        ws.send({"type": "nope"})
        assert ws.recv()["code"] == "invalid_message"
        ws.send({"type": "ping"})
        assert ws.recv()["type"] == "pong"
        ws.send({"type": "chat.cancel", "request_id": rid()})
        assert ws.recv()["code"] == "not_running"
        ws.close()
    log = (tmp_path / "data").glob("*.log")
    assert all(gw.token not in p.read_text() for p in log)


def test_cancel_and_partial_failure_over_websocket(tmp_path: Path, ollama: int) -> None:
    port = free_port()
    with Gateway(make_settings(tmp_path, ollama, port)) as gw:
        ws = WS(port, ["vector.chat.v1", f"token.{gw.token}"])
        ws.recv()
        r1 = rid()
        ws.send({"type": "chat.send", "request_id": r1, "content": "SLOW please explain DNS"})
        ws.until("chat.delta")
        ws.send({"type": "chat.cancel", "request_id": r1})
        cancelled = ws.until("chat.cancelled", "chat.complete")[-1]
        assert cancelled["type"] == "chat.cancelled" and cancelled["state"] == "cancelled"

        r2 = rid()
        ws.send({"type": "chat.send", "request_id": r2, "content": "DROP explain DNS"})
        events = ws.until("chat.incomplete", "chat.complete", "chat.failed")
        assert events[-1]["type"] == "chat.incomplete"
        assert [e["text"] for e in events if e["type"] == "chat.delta"] == EN[:2]
        assert sum(1 for e in events if e["type"] == "task.route") == 1  # no second model
        msgs = gw.get(f"/conversations/{events[-1]['conversation_id']}/messages")["items"]
        assert (
            msgs[-1]["content"] == "".join(EN[:2])
            and msgs[-1]["metadata"]["status"] == "incomplete"
        )
        task = gw.get(f"/core/tasks/{events[-1]['task_id']}")
        assert task["state"] == "failed" and task["error"]["code"] == "stream_incomplete"

        # closing the connection mid-stream cancels the request and records it
        r3 = rid()
        ws.send({"type": "chat.send", "request_id": r3, "content": "SLOW another one"})
        first = ws.until("chat.delta")[-1]
        ws.close()
        deadline = time.monotonic() + 10
        while gw.get(f"/core/tasks/{first['task_id']}")["state"] != "cancelled":
            assert time.monotonic() < deadline
            time.sleep(0.05)
        budget = gw.get("/router/budget")
        assert budget["spent"]["day_usd"] == "0.000000"  # local inference: no spending


def test_chat_disabled_in_preview_and_app_works_without_providers(tmp_path: Path) -> None:
    port = free_port()
    preview = load_settings(
        profile="preview",
        data_dir=str(tmp_path / "p"),
        frontend_dist=str(tmp_path / "nd"),
        port=port,
    )
    with Gateway(preview) as gw:
        assert gw.get("/system/status")["chat_enabled"] is False  # the HUD keeps its bar disabled
        with pytest.raises(Closed):
            WS(port, ["vector.chat.v1", f"token.{gw.token}"])
    port = free_port()
    plain = load_settings(
        profile="test", data_dir=str(tmp_path / "n"), frontend_dist=str(tmp_path / "nd"), port=port
    )
    with Gateway(plain) as gw:
        ws = WS(port, ["vector.chat.v1", f"token.{gw.token}"])
        ws.recv()
        ws.send({"type": "chat.send", "request_id": rid(), "content": "What is DNS?"})
        events = ws.until("chat.blocked", "chat.complete", "chat.failed")
        assert events[-1]["type"] == "chat.blocked"
        assert "No AI model is available" in events[-1]["text"]
        assert events[-1]["error"]["cause"] == "no_model_configured"
        assert gw.get("/system/status")["chat_enabled"] is True
        assert not any(e["type"] == "chat.delta" for e in events)
        # a reasoning request with no model: rule stages arrive, then an honest limitation
        ws.send(
            {
                "type": "chat.send",
                "request_id": rid(),
                "mode": "reason",
                "content": "Should we use SQLite or PostgreSQL? Memory at most 4 GB.",
            }
        )
        events = ws.until("chat.blocked", "chat.complete", "chat.failed")
        stages = [e["stage"] for e in events if e["type"] == "reasoning.stage"]
        assert [s["index"] for s in stages] == list(range(1, 12))
        assert [s["status"] for s in stages[5:]] == ["not_run"] * 6
        assert events[-1]["type"] == "chat.blocked"
        assert "Stages 6-11 were not performed" in events[-1]["text"]
        reasoning_id = next(e["reasoning_id"] for e in events if e["type"] == "reasoning.stage")
        rec = gw.get(f"/reasoning/{reasoning_id}")
        assert rec["status"] == "partial" and len(rec["stages"]) == 11
        assert rec["problem"]["original_request"].startswith("Should we use SQLite")
        # a plan request with no model: a rules-template plan is stored for review, not run
        ws.send(
            {
                "type": "chat.send",
                "request_id": rid(),
                "mode": "plan",
                "content": "Implement a CSV export endpoint in Python with unit tests.",
            }
        )
        events = ws.until("chat.blocked", "chat.complete", "chat.failed")
        assert events[-1]["type"] == "chat.complete"
        states = [e["state"] for e in events if e["type"] == "task.state"]
        assert "planning" in states and "executing" not in states
        created = next(e for e in events if e["type"] == "plan.created")
        plan = gw.get(f"/plans/{created['plan_id']}")
        assert plan["executed"] is False and plan["status"] == "reviewable"
        assert plan["version"]["digest"] == created["digest"]
        ws.close()
