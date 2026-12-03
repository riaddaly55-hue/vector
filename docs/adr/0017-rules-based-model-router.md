# ADR-0017: Rules-based Model Router with atomic budget reservations

**Status:** Accepted (2026-12-03). Implements architecture §4.2 (router) for Day 4.
The secrets vault stays deferred (Phase 14); this ADR does not change how keys are stored.

## Context
V.E.C.T.O.R. must pick a model per task under privacy, cost, hardware and availability
constraints, and must be able to explain every choice. No model has been evaluated by the
project, no real provider has been called, and no price has been verified, so the router
cannot rely on benchmarks or prices it does not have.

## Decision
- **Deterministic rules, no LLM router.** `vector.router.engine.evaluate` is a pure function
  of (request, candidates, policy, budget view). Every rule is applied to every candidate
  and all failures are reported; eligible candidates are ranked by a fixed key.
- **Declared, evidenced capabilities only.** A model has a role only if the catalog (or the
  owner's `models.local.yaml`) declares it with evidence (kind, source, date, quote).
  Nothing is inferred from model names; discovered models have no roles until declared.
- **Unknown is never favourable.** Unknown context window, output limit, parameter size or
  price makes a candidate ineligible (prices: blocked unless an explicit policy allows a
  daily quota of unknown-price requests). Paid spending is off by default.
- **Locality is verified.** Local = loopback endpoint (and, for a generic OpenAI-compatible
  server, `openai_compat_is_local=true`), and not a hosted model proxied by Ollama.
- **Privacy defaults to `personal`.** Personal data leaves the machine only for providers in
  `router_personal_providers`; confidential data never does. On fallback, non-public data
  never moves to a different provider unless the request allows it.
- **Budget enforcement is a ledger of reservations** (`budget_reservation`, integer micro-USD)
  checked and written inside one `BEGIN IMMEDIATE` transaction, so concurrent requests
  (threads or processes) cannot jointly exceed the per-request, daily or monthly limit.
  Holds are settled against provider-reported usage × sourced price, charged in full when
  that is unknown, and released only when the provider provably did no billable work.
- **Guardian stays authoritative.** The router calls models only through `ModelClient`, which
  authorizes each attempt; a refusal (`forbidden`) ends the request with no fallback.
  import-linter forbids `vector.router` from importing Guardian or the web layer.
- **Separate components:** catalog (providers), policy, engine, budget manager, executor
  (`ModelRouter`) and decision log (`routing_decision`). The router does not plan or reason.

## Consequences
- With the shipped configuration nothing is routable (no sourced prices, paid spending off,
  personal-data default): this is intended. Routing works once the owner configures a local
  model with declared roles, or sourced prices plus an explicit spending policy.
- Levels in the shipped catalog are maintainer judgements from vendor wording, labelled as
  such; an evaluation harness (`EvidenceKind.evaluated`) can replace them later.
- Byte-based input bounds over-estimate tokens; cost holds are conservative and the unused
  part is returned on reconciliation.
- Streaming is not routed yet (Core, Day 5).
