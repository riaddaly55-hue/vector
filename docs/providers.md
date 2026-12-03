# AI providers

V.E.C.T.O.R. starts and runs with **no AI provider configured**. The HUD, persistence,
Guardian and every non-AI feature work without one. Nothing contacts a provider at startup:
providers are contacted only when (a) a model request is made through `ModelClient`, or
(b) you explicitly ask for a health check or a model refresh.

## Architecture

```
Core (Phase 03)  ──▶  ModelClient  ──▶  ProviderRegistry  ──▶  adapters (anthropic / openai_compat / ollama)
                         │  │                                         │
                         │  └─ Guardian authorizer (model.invoke, R2) └─ httpx, wire formats
                         └─ usage sink ──▶ usage_record table (+ op-log)
ModelCatalog (config/models.yaml + discovered models)  — describes models, never chooses them
Model Router (Phase 04, not built)                     — will choose provider/model and enforce budgets
```

| Component | Module | Responsibility |
|---|---|---|
| Provider port | `vector.providers.base.Provider` | `generate`, `stream`, `list_models`, `health`, `describe` |
| Adapters | `vector.providers.adapters.*` | Translate wire formats; nothing else imports them (import-linter) |
| Shared HTTP | `vector.providers.base.HTTPProvider` | Timeouts, bounded retries, error normalisation, secret scrubbing |
| Catalog | `vector.providers.catalog.ModelCatalog` | Model metadata (context, output limit, vision, tools, pricing) |
| Registry | `vector.providers.registry.ProviderRegistry` | Configured providers + last known health |
| Client | `vector.providers.client.ModelClient` | Guardian check, deadline, cancellation, usage accounting |

The Core will depend only on `vector.providers` public types (`ModelClient`,
`GenerationRequest`, `GenerationResult`, `TextDelta`, `StreamEnd`, `ProviderError`, …).
Vendor SDKs are not used at all (ADR-0016).

## Configuration

Keys are read **only** from environment variables or the private `.env` file in the
directory you start `vector` from (git-ignored). Profile YAML files can never supply a key.
Until the Guardian secrets vault exists (Phase 14), keep `.env` readable only by you
(`chmod 600 .env`).

| Provider | Settings | Notes |
|---|---|---|
| Anthropic | `VECTOR_ANTHROPIC_API_KEY` (optional `VECTOR_ANTHROPIC_BASE_URL`) | Pay-per-token API key from the Claude Console. **A Claude Pro/Max subscription does not include API access.** |
| OpenAI-compatible | `VECTOR_OPENAI_COMPAT_BASE_URL` (e.g. `https://api.openai.com/v1`, `https://openrouter.ai/api/v1`), optional `VECTOR_OPENAI_COMPAT_API_KEY` | Any server implementing `/chat/completions` and `/models`. **ChatGPT Plus/Go subscriptions do not include API access.** |
| Ollama (local, free) | `VECTOR_OLLAMA_ENABLED=true`, optional `VECTOR_OLLAMA_BASE_URL` (default `http://127.0.0.1:11434`) | You install and start Ollama yourself. V.E.C.T.O.R. never starts it and never pulls models. On the 4 GB Chromebook only ~1.5–3 B parameter models are realistic. |
| All | `VECTOR_PROVIDER_TIMEOUT_S` (default 120), `VECTOR_PROVIDER_MAX_RETRIES` (default 2) | |

Rules enforced at startup: provider URLs must be `https://`, except loopback addresses;
URLs may not contain credentials, a query or a fragment. Loopback providers bypass any
HTTP(S) proxy.

Check what is configured (no network): `vector doctor` → `ai_providers`.

## API (all require the API token)

| Method & path | Network? | Purpose |
|---|---|---|
| `GET /api/v1/providers` | no | Every provider slot: configured?, kind, host, credential `set`/`missing`/`not_required`, last health |
| `POST /api/v1/providers/{id}/health` | yes (non-billed) | Anthropic: `GET /v1/models`; OpenAI-compatible: `GET /models`; Ollama: `GET /api/version`. Audited; disabled in `preview` |
| `POST /api/v1/providers/{id}/models/refresh` | yes (non-billed) | Discover models into the catalog. Audited; disabled in `preview` |
| `GET /api/v1/models[?provider=]` | no | Catalog + discovered models, with `provider_configured` |
| `GET /api/v1/usage` | no | Usage ledger, newest first |
| `GET /api/v1/usage/summary[?since=ISO8601]` | no | Per provider/model totals |

There is no generation endpoint yet; generation arrives with the Core (Phase 03).

Errors: `409` not configured, `403` refused by Guardian or preview, `504` timeout, `502`
any other upstream failure. The body carries `error.kind` (`authentication`, `permission`,
`rate_limited`, `overloaded`, `invalid_request`, `not_found`, `timeout`, `network`,
`unavailable`, `server`, `protocol`, `cancelled`, `not_configured`, `forbidden`).

## Retries, timeouts, cancellation

- Retried (at most `provider_max_retries`, exponential backoff with jitter, `retry-after`
  honoured up to 20 s): connection failures, 429, 5xx, 529. Never retried: 4xx, read
  timeouts, connections dropped after the request was sent (it may already have been
  processed and billed), Anthropic's `enforced_spend_limit_reached`.
- `GenerationRequest.timeout_s` is the overall deadline for `generate` and the idle
  (between-chunk) timeout for `stream`.
- Cancelling the task, or closing the stream early, closes the HTTP connection and records
  the request as `cancelled`.

## Usage and cost

Every request through `ModelClient` writes one `usage_record`: provider, model, operation,
status (`ok`/`error`/`cancelled`), error kind, input/output tokens **as reported by the
provider** (`NULL` = not reported, never 0), `usage_source`, duration, timestamp, provider
request id, optional conversation id.

Cost is separate: `cost_status` is `unknown` unless `config/models.yaml` has a `pricing`
entry for that model **with the official source URL and the date it was read**. The Model
Router enforces budgets from these prices before every request (see [router.md](router.md)). The shipped
catalog has no prices, so every cost is currently `unknown`. Prices are never guessed.

## Tool calls

Adapters send no tool definitions. If a model returns tool-call blocks anyway, they are
reported in `GenerationResult.ignored_blocks` and never executed. Tools will run only
through the tool registry under Guardian (Phase 07).
