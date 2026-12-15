"""Live Core chat check: send questions over the real chat WebSocket and record the route, the
answer, timing and Core's own verification checks.

Run from backend/ against a gateway started by scripts/e2e/chat_stack.py (any mode):
  uv run python ../scripts/e2e/core_chat_live.py <url-file> <result.json> [--port 8791] [--set eval]

``--set eval`` runs a fixed bilingual question set with simple automatic checks: each expected
fact must appear in the answer, Arabic questions must be answered mainly in Arabic script, and
"one sentence" questions must get more than a bare word. The checks are keyword checks: they
catch a missing fact or the wrong language, not every factual error, so answers are also kept
verbatim for reading.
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

# (question, any-of expected facts, language, needs a sentence rather than a bare word)
EVAL: list[tuple[str, list[str], str, bool]] = [
    ("What is the capital of Japan? Answer in one sentence.", ["Tokyo"], "en", True),
    ("What is 17 multiplied by 3?", ["51"], "en", False),
    ("Which planet is closest to the Sun?", ["Mercury"], "en", False),
    ("In two sentences, what does DNS do?", ["IP address", "IP addresses"], "en", True),
    ("ما هي عاصمة فرنسا؟ أجب بجملة واحدة.", ["باريس"], "ar", True),
    ("كم يساوي 12 ضرب 12؟", ["144", "١٤٤"], "ar", False),
    ("ما هو أكبر محيط في العالم؟", ["الهادئ", "الباسيفيكي"], "ar", False),
    ("اشرح في جملتين ما هو الحمض النووي.", ["الوراث", "جين", "الجينات"], "ar", True),
]


def arabic_share(text: str) -> float:
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return 0.0
    return sum(1 for c in letters if "\u0600" <= c <= "\u06ff") / len(letters)


def check(answer: str, facts: list[str], lang: str, sentence: bool) -> dict[str, bool]:
    low = answer.lower()
    out = {"fact": any(f.lower() in low for f in facts)}
    share = arabic_share(answer)
    out["language"] = share >= 0.8 if lang == "ar" else share <= 0.05
    if sentence:
        out["sentence"] = len(answer.split()) >= 3
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("url_file")
    ap.add_argument("result")
    ap.add_argument("--port", type=int, default=8791)
    ap.add_argument("--set", choices=["smoke", "eval"], default="smoke")
    args = ap.parse_args()
    items = [(q, [], "", False) for q in QUESTIONS] if args.set == "smoke" else EVAL
    token = Path(args.url_file).read_text(encoding="utf-8").split("token=")[1]
    ws = WS(args.port, ["vector.chat.v1", f"token.{token}"])
    ws.sock.settimeout(900)  # CPU inference is slow
    assert ws.recv()["type"] == "ready"
    out = []
    for text, facts, lang, sentence in items:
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
        if lang:
            out[-1]["checks"] = check(out[-1]["answer"], facts, lang, sentence)
        print(json.dumps(out[-1], ensure_ascii=False, indent=1)[:2500], flush=True)
    ws.close()
    if args.set == "eval":
        passed = sum(all(o["checks"].values()) for o in out)
        print(f"eval: {passed}/{len(out)} questions passed every check", flush=True)
    Path(args.result).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
