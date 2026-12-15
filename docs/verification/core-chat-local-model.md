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

## Fixed bilingual evaluation, hidden reasoning off vs. on (2026-12-15)

Same machine, model and server as above (`llama-server ... -c 16384 -np 1 --jinja -t 4`). Eight
fixed questions (4 English, 4 Arabic) in `scripts/e2e/core_chat_live.py --set eval`, each with
automatic checks: the expected fact appears, Arabic questions are answered mainly in Arabic
script (≥ 80 % of letters) and English ones in Latin script, and "one sentence / two sentences"
questions get at least three words. These are keyword checks; every answer was also read.

- **Off:** gateway started with `--thinking-switch`, so the catalog entry declares
  `thinking_switch: true` and Core chat sends `chat_template_kwargs.enable_thinking=false`. The
  routing records show `"thinking": false` on each attempt.
- **On:** the same entry without the switch; the model's default (hidden reasoning) applies.
  No `thinking` field is sent or recorded.

| | Passed every check | Median time | Max | Total (8) | Output tokens |
|---|---|---|---|---|---|
| Hidden reasoning off | 7/8 | 3.7 s | 11.3 s | 33.4 s | 3–102 |
| Hidden reasoning on (default) | 7/8 | 25.0 s | 40.9 s | 215.1 s | 138–373 |

Failed checks:
- Off: "ما هي عاصمة فرنسا؟ أجب بجملة واحدة." answered "باريس." (one word, not the requested
  sentence).
- On: "كم يساوي 12 ضرب 12؟" answered "12 × 12 = 144" (correct, but no Arabic words).

Factual problems found by reading the answers (the keyword checks passed them):
- Off, Arabic ocean question: correct conclusion (المحيط الهادئ), but it opens with an invented
  lake ("بحيرة تيتيكسي (Titticut) في جنوب فنزويلا") and claims the ocean "contains more than 160
  countries".
- On, Arabic DNA question: says DNA "تُورث الأحماض الدهنية" (inherits fatty acids), which is wrong;
  the ocean answer opens with the meaningless "الأقمار العظمى".
- The English answers in both runs were correct on these questions (Tokyo, 51, Mercury, DNS →
  IP addresses). The earlier DNS registration error did not recur here.

Conclusion: turning hidden reasoning off for ordinary chat cut the median answer time about
6.7× on this CPU with the same pass count, so it is now the Core chat default for models that
declare the switch. **Arabic factual quality of the 4B model remains unreliable either way**
(1 fabrication with reasoning off, 2 errors with it on, out of 4 Arabic answers each), and the
model does not reliably follow "answer in one sentence" in Arabic. This is a model limit, not
fixed by this change; it is still an open gap. A larger local model, or an authorized hosted
model, is the next lever; neither is available here without the owner's decision.
