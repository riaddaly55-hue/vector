"""Live Core chat check: send questions over the real chat WebSocket and record the route, the
answer, timing and Core's own verification checks.

Run from backend/ against a gateway started by scripts/e2e/chat_stack.py (any mode):
  uv run python ../scripts/e2e/core_chat_live.py <url-file> <result.json> [--port 8791]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, ".")
from tests.test_chat_ws import WS, rid

QUESTIONS = ["In two sentences, what does DNS do?", "ما هي عاصمة فرنسا؟ أجب بجملة واحدة."]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("url_file")
    ap.add_argument("result")
    ap.add_argument("--port", type=int, default=8791)
    args = ap.parse_args()
    token = Path(args.url_file).read_text(encoding="utf-8").split("token=")[1]
    ws = WS(args.port, ["vector.chat.v1", f"token.{token}"])
    ws.sock.settimeout(900)  # CPU inference is slow
    assert ws.recv()["type"] == "ready"
    out = []
    for text in QUESTIONS:
        t0 = time.time()
        ws.send({"type": "chat.send", "request_id": rid(), "content": text})
        ev = ws.until("chat.complete", "chat.failed", "chat.blocked")
        route = next((e for e in ev if e["type"] == "task.route"), {})
        out.append(
            {
                "q": text,
                "end": ev[-1]["type"],
                "secs": round(time.time() - t0, 1),
                "provider": route.get("provider"),
                "model": route.get("model"),
                "decision": route.get("decision_id"),
                "answer": "".join(e.get("text", "") for e in ev if e["type"] == "chat.delta"),
                "last": {k: v for k, v in ev[-1].items() if k != "type"},
            }
        )
        print(json.dumps(out[-1], ensure_ascii=False, indent=1)[:2500], flush=True)
    ws.close()
    Path(args.result).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
