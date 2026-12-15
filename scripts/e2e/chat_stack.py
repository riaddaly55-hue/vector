"""Start a real V.E.C.T.O.R. gateway (with the built HUD) for browser end-to-end tests.

    uv run --project backend python scripts/e2e/chat_stack.py --mode mock --url-file /tmp/x

--mode mock  also starts a MOCK Ollama-compatible server on loopback that streams canned
             text. It exists only for automated tests: its output is test data, not
             intelligence, and it is never used by the real application.
--mode none  no provider at all (the honest "no model configured" path).

Writes the HUD URL (with the one-time #token fragment) to --url-file, never to stdout or logs,
then serves until killed.
"""

from __future__ import annotations

import argparse
import json
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import uvicorn

from vector.api.app import create_app
from vector.kernel.config import load_settings

MODEL = "mock-tiny"
EN = [
    "This",
    " is",
    " a",
    " canned",
    " mock",
    " response",
    " from",
    " the",
    " test",
    " server",
    ".",
]
AR = ["هذه", " إجابة", " تجريبية", " ثابتة", " من", " خادم", " الاختبار", "."]


class MockOllama(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    # every request's messages are appended here (JSON lines) so a test can check what the
    # gateway actually sent to the model (e.g. the <visual_observation> block)
    request_log: Path | None = None

    def log_message(self, *_a: Any) -> None:
        pass

    def setup(self) -> None:
        super().setup()
        # Like real servers that stream tokens, disable Nagle so each chunk leaves at once.
        self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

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
        if MockOllama.request_log is not None:
            with MockOllama.request_log.open("a", encoding="utf-8") as f:
                line = json.dumps({"messages": req.get("messages", [])}, ensure_ascii=False)
                f.write(line + "\n")
        last = req["messages"][-1]["content"]
        parts = AR if any("؀" <= ch <= "ۿ" for ch in last) else EN
        delay = 1.5 if "SLOW" in last else 0.25
        self.send_response(200)
        self.send_header("content-type", "application/x-ndjson")
        self.send_header("transfer-encoding", "chunked")
        self.end_headers()
        try:
            for i, p in enumerate(parts):
                time.sleep(delay)
                if "DROP" in last and i == 3:
                    self.connection.shutdown(socket.SHUT_RDWR)
                    return
                msg = {"role": "assistant", "content": p}
                self._chunk({"model": MODEL, "message": msg, "done": False})
            self._chunk(
                {
                    "model": MODEL,
                    "message": {"role": "assistant", "content": ""},
                    "done": True,
                    "done_reason": "stop",
                    "prompt_eval_count": 20,
                    "eval_count": len(parts),
                }
            )
            self.wfile.write(b"0\r\n\r\n")
        except (BrokenPipeError, ConnectionResetError):
            pass  # the gateway cancelled the stream


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["mock", "none", "local"], default="mock")
    ap.add_argument(
        "--model-url",
        default="http://127.0.0.1:8088/v1",
        help="local OpenAI-compatible server for --mode local (loopback only)",
    )
    ap.add_argument("--model-id", default="qwen3-4b", help="the model id the server serves")
    ap.add_argument("--model-params-b", type=float, default=4.0)
    ap.add_argument("--model-context", type=int, default=8192)
    ap.add_argument(
        "--thinking-switch",
        action="store_true",
        help="declare that the model's hidden reasoning can be switched per request (Qwen3)",
    )
    ap.add_argument("--port", type=int, default=8791)
    ap.add_argument("--data-dir", required=True)
    ap.add_argument("--url-file", required=True)
    ap.add_argument(
        "--voice-models-dir", help="pinned voice models (fetch_voice_models.py) for voice tests"
    )
    ap.add_argument(
        "--scholarly",
        action="append",
        choices=["openalex", "arxiv"],
        help="allow a free, key-less scholarly provider (live network; off by default)",
    )
    args = ap.parse_args()
    data = Path(args.data_dir)
    data.mkdir(parents=True, exist_ok=True)
    extra: dict[str, Any] = {}
    if args.mode == "mock":
        MockOllama.request_log = data / "mock_requests.jsonl"
        server = ThreadingHTTPServer(("127.0.0.1", 0), MockOllama)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        (data / "models.local.yaml").write_text(
            f"""models:
- provider: ollama
  id: {MODEL}
  context_window: 8192
  max_output_tokens: 2048
  details: {{parameter_size: 0.5B}}
  capabilities:
  - role: general
    level: 2
    evidence: {{kind: user_declared, source: e2e mock server (test data), verified_on: 2026-12-03}}
""",
            encoding="utf-8",
        )
        extra = {
            "ollama_enabled": True,
            "ollama_base_url": f"http://127.0.0.1:{server.server_address[1]}",
            "local_model_max_params_b": 1.0,
        }
    if args.mode == "local":
        # A real model served on this machine (e.g. llama.cpp's llama-server). Its capabilities
        # are the owner's declaration, not an evaluation; the router records that basis.
        (data / "models.local.yaml").write_text(
            f"""models:
- provider: openai_compat
  id: {args.model_id}
  context_window: {args.model_context}
  max_output_tokens: 2048
  details: {{parameter_size: {args.model_params_b:g}B}}
  thinking_switch: {str(args.thinking_switch).lower()}
  capabilities:
  - role: general
    level: 2
    evidence: {{kind: user_declared, source: local model run by the owner, verified_on: 2026-12-14}}
""",
            encoding="utf-8",
        )
        extra = {
            "openai_compat_base_url": args.model_url,
            "openai_compat_is_local": True,
            "local_model_max_params_b": max(8.0, args.model_params_b),
            "provider_timeout_s": 600,
        }
    if args.scholarly:
        extra["scholarly_providers"] = args.scholarly
    if args.voice_models_dir:
        extra["voice_models_dir"] = args.voice_models_dir
    dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    settings = load_settings(
        profile="test", data_dir=str(data), frontend_dist=str(dist), port=args.port, **extra
    )
    app = create_app(settings)
    Path(args.url_file).write_text(
        f"http://127.0.0.1:{args.port}/#token={app.state.ctx.token}", encoding="utf-8"
    )
    print(f"gateway on 127.0.0.1:{args.port} (mode={args.mode})", file=sys.stderr)
    uvicorn.run(app, host="127.0.0.1", port=args.port, ws="wsproto", log_level="warning")


if __name__ == "__main__":
    main()
