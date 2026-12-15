# Core chat answered by a real local model (2026-12-15)

**What was checked:** a chat message sent over the real chat WebSocket (`vector.chat.v1`) goes
through the whole Core path — understanding, context, Router, provider, streaming, verification,
persistence — and is answered by a real model, not a mock.

## Setup (development container, CPU only, no paid service)
- Model: Qwen3-4B, Q4_K_M GGUF (Apache-2.0).
- Server: llama.cpp `llama-server -m Qwen3-4B-Q4_K_M.gguf --host 127.0.0.1 --port 8088 -c 16384
  -np 1 --jinja -t 4`.
- Gateway: `scripts/e2e/chat_stack.py --mode local --model-context 16384`. This sets
  `openai_compat_base_url=http://127.0.0.1:8088/v1` and `openai_compat_is_local=true`, and declares
  the model in `models.local.yaml`; its capabilities are the owner's declaration, not an evaluation.
- Driver: `scripts/e2e/core_chat_live.py` (run from `backend/`).

## Results

| Question | Route | End | Time | Tokens in/out | Generation | Core checks |
|---|---|---|---|---|---|---|
| "In two sentences, what does DNS do?" | `openai_compat` / `qwen3-4b` | `chat.complete` | 42.6 s | 217 / 247 | 5.8 tok/s | 8/8 passed |
| "ما هي عاصمة فرنسا؟ أجب بجملة واحدة." | `openai_compat` / `qwen3-4b` | `chat.complete` | 18.3 s | 225 / 143 | 8.1 tok/s | 8/8 passed |

Each answer ran through all eight of Core's integrity checks:
`response_received`, `stream_completed`, `valid_utf8`, `answer_language`,
`proposed_actions_not_executed`, `persistence` (message read back, sha256), `usage_recorded`
(one usage record per Router decision) and `final_state`. Every Router decision has an id.

Answers, verbatim:
- EN: "DNS translates human-readable domain names (like example.com) into IP addresses (like
  93.184.216.34) that computers use to communicate over the internet. It acts as a decentralized
  directory service, mapping domains to their corresponding IP addresses and managing domain
  registration, renewal, and expiration processes."
- AR: "باريس"

## Honest assessment
- The path works end to end with a real model. This is the first live answer through Core chat;
  earlier provider evidence used recorded HTTP fixtures.
- **Content quality is not verified by Core.** Its checks cover delivery, encoding, constraints and
  records only, and say so. The English answer is partly wrong: DNS does not manage domain
  registration, renewal or expiry; registrars and registries do. The Arabic answer is correct but
  is one word, not the requested sentence.
- About 70% of the English output tokens (247 counted, about 60 words shown) are the model's hidden
  reasoning. This costs time on CPU.
- **Guardian:** chat calls to a local, loopback model are allowed by policy without a per-call
  prompt. The per-call model approvals apply to agent and planning model calls (ADR-0028).
- **Not measured:** target hardware (Chromebook), Ollama with a live model, any hosted provider
  (not authorized; none is paid for).
