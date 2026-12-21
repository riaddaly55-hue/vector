# Model Router v0 and budget policy

Code: `backend/src/vector/router/` · Decision: [ADR-0017](adr/0017-rules-based-model-router.md)

## Components

```
RouteRequest ──► ModelRouter.generate ─┬─► build_candidates (catalog + registry + locality + health)
                                       ├─► evaluate (pure rules + ranking)  ──► routing_decision
                                       ├─► BudgetManager.reserve (atomic)   ──► budget_reservation
                                       ├─► ModelClient.generate ──► Guardian.authorize ──► adapter
                                       └─► settle / release, fallback on failure
```

| Component | Module | Responsibility |
|---|---|---|
| Capability schema | `providers/capabilities.py` | Roles, levels, evidence |
| Model catalog | `providers/catalog.py`, `config/models.yaml`, `<data_dir>/models.local.yaml` | What models exist and what they declare |
| Policy | `router/policy.py` | Spending limits, preferences, local-model size limit |
| Candidates | `router/candidates.py` | Verified locality, health, parameter size |
| Engine | `router/engine.py` | Deterministic rules and ranking (`evaluate`) |
| Budget | `router/budget.py` | Atomic reservations, reconciliation |
| Executor + log | `router/service.py` | Reserve → call → settle; fallback; decision log |

## Roles and capability declarations

Roles: `reasoning_advanced`, `general`, `programming`, `math_science`, `fast`,
`local_light`, `vision`, `embeddings`, `speech`. Levels: 1 basic, 2 standard, 3 advanced.

```yaml
capabilities:
- role: programming
  level: 3
  evidence:
    kind: vendor_documented        # | user_declared | evaluated
    source: https://platform.claude.com/docs/en/about-claude/models/overview
    verified_on: 2026-12-03
    quote: "For long-running agentic coding and knowledge work"
    note: level set by maintainers from the quoted vendor wording; not benchmarked
```

A model has a role only if it declares it. `vendor_documented` needs an https source.
Shipped declarations (Anthropic overview page, read 2026-12-03): Fable — reasoning_advanced 3,
general 3; Opus — programming 3, general 3; Sonnet — general 2, fast 2; Haiku — fast 3,
general 1; all — vision 2. Nobody declares math_science, embeddings or speech, so those tasks
have no eligible model. To use a local model, declare it in `<data_dir>/models.local.yaml`
(same format; include `context_window`, `max_output_tokens` and `details.parameter_size`).
Set `thinking_switch: true` for a model whose hidden reasoning can be switched per request
(Qwen3 through llama.cpp/vLLM `chat_template_kwargs.enable_thinking`, or Ollama `think`).
`RouteRequest.thinking` is then sent to that model only, and recorded in the attempt as
`thinking`; other models never receive the option. Core chat asks for `thinking=False` on
low/medium-complexity requests and leaves the model default for high/critical complexity or
`accuracy: high`.

Task → role: general→general, reasoning→reasoning_advanced, programming→programming,
math_science→math_science, quick→fast, vision→vision, embeddings→embeddings, speech→speech.
Complexity → minimum level: low 1, medium 2, high/critical 3; `accuracy: high` → 3.

## Rules (all applied, all failures reported)

`not_configured`, `provider_unavailable` (failed health check or request failure within
`router_failure_ttl_s`), `failed_this_request`, `excluded`, `missing_capability`,
`capability_level`, `context_unknown`, `context_exceeded`, `output_unknown`,
`output_exceeded`, `output_cap` (never silently clamped), `privacy`,
`cross_provider_fallback`, `local_size_unknown`, `local_hardware`, `latency`
(`require_fast` needs a declared `fast` role), `paid_spending_disabled`,
`unknown_price_blocked`, `unknown_price_quota`, `per_request_limit`, `max_cost`,
`daily_budget`, `monthly_budget`.

Ranking: preferred providers (request, then policy) → local first if `prefer_local` → higher
`fast` level if `latency=prefer_fast` → smallest level above the requirement → lowest
worst-case cost (unknown last) → provider id, model id.

## Fallback

1. Classify the failure. `forbidden` (Guardian), `invalid_request`, `cancelled`: stop.
2. Provider-level failures (auth, rate limit, overload, 5xx, network, timeout) mark the
   provider unavailable for `router_failure_ttl_s`; the failed model is excluded.
3. Re-evaluate the same request — same role, level, privacy, context and cost rules.
   Non-public data stays with the provider it was sent to unless
   `allow_cross_provider_fallback` is set.
4. Use the next eligible model or fail with `fallback_exhausted` and the full explanation.
   At most 3 attempts. Every attempt and fallback evaluation is in the decision record.

## Budget

- Settings: `paid_spending_enabled` (false), `budget_per_request_usd` (0.25),
  `budget_daily_usd` (2), `budget_monthly_usd` (30), `max_output_tokens_cap` (8192),
  `unknown_pricing_policy` (block) and `unknown_pricing_daily_requests` (0).
  Periods are UTC days and months.
- Worst case = input-token bound × input price + `max_output_tokens` × output price. The input
  bound is UTF-8 bytes + 8 tokens per message (a token never covers less than a byte).
- `reserve` checks and writes in one `BEGIN IMMEDIATE` transaction: held amounts count in
  full; settled ones at their reconciled cost; released ones not at all.
- Settlement: provider-reported tokens × sourced price; overage above the hold is recorded.
  Unknown usage or price → the full hold is charged. Released (zero) only for errors that
  prove no billable work: not_configured, forbidden, authentication, permission,
  rate_limited, overloaded, invalid_request, not_found. Timeouts, dropped connections and
  5xx are charged in full.
- Prices: `pricing` in the catalog needs `source` (official URL), `as_of`, input/output per
  million tokens, currency and optional `conditions`. The shipped catalog has none.

### Owner-authorized free tier (Gemini)

A remote model with no sourced price is "unknown price" and blocked by default. The owner can
authorize a provider's **free tier** with `router_free_tier_providers` (e.g. `["gemini"]`)
together with the exact models it covers in `router_free_tier_models` (e.g.
`["gemini/gemini-3.5-flash-lite", "gemini/gemini-3-flash-preview"]`; env
`VECTOR_ROUTER_FREE_TIER_MODELS` as a JSON list). Both are required (owner decision
2026-12-21): an unlisted model of the same provider stays "unknown price" and blocked
(`paid_spending_disabled`), so a fallback can never reach a model that could be billed if
billing were ever turned on for the provider's project. Listed models have cost eligibility
`owner_free_tier`, need no budget hold, are
recorded with `cost_status: owner_free_tier` and `cost_usd: 0`, and every decision says
"owner-authorized free tier (no API cost; provider quota applies)". No price is ever written
into the catalog for it. Quota is per model: a daily-quota 429 cools that model down until the
quota resets (midnight Pacific) and the router falls back under the same requirements to the
next listed model, then the local model. Free-tier prompts may be used by the provider; this is the owner's decision
(Supervisor Directive #1, 2026-12-20), and `personal` data reaches Gemini only if the owner
also lists it in `router_personal_providers`. See [providers.md](providers.md#gemini).

## Privacy and local models

`privacy`: `public` (any eligible provider), `personal` (default; local or
`router_personal_providers`), `confidential` (local only). Local models are never installed,
started or downloaded by V.E.C.T.O.R.; only already-available models with a known parameter
size ≤ the local limit are eligible. The limit is `local_model_max_params_b` if set, else from
detected memory: 0 when local inference is not feasible, 1.5 B under 3 GB available, 3 B under
6 GB, otherwise 8 B.

## API (token required; no secrets in any response)

| Method | Path | |
|---|---|---|
| POST | `/api/v1/router/route` | Dry run: evaluate and record a decision; calls nothing |
| GET | `/api/v1/router/decisions?limit&offset` | Recent decisions (summary) |
| GET | `/api/v1/router/decisions/{id}` | Full record: request, evaluation, rejected candidates, budget view, policy, attempts, fallbacks, usage |
| GET | `/api/v1/router/budget` | Policy, spent/remaining today and this month, recent reservations |
| GET | `/api/v1/router/roles` | Roles, task mapping, which models declare them with what evidence |

There is no generation endpoint; the Core (Day 5) calls `ModelRouter.generate` in-process.

## Secrets

Unchanged from Day 3: keys only from environment variables or the private `.env`
(`chmod 600`), held as `SecretStr`, never logged or returned. The encrypted vault is Phase 14.
