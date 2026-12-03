# ADR-0016: Provider layer on raw HTTPS (httpx), no vendor SDKs

**Status:** Accepted (2026-12-03). Refines ADR-0012 and architecture §4.2 ("official SDKs
behind a ProviderAdapter port").

## Context
Day 3 needs Anthropic, OpenAI-compatible and Ollama adapters behind one interface, with
streaming, usage capture, error normalisation, timeouts, bounded retries and cancellation,
all testable offline. The reference machine has 4 GB RAM, and the project rule is "no
unnecessary dependencies". Each vendor SDK brings its own HTTP stack, retry policy, error
classes and types; the OpenAI-compatible and Ollama protocols have no single official SDK
that covers every server.

## Decision
- One HTTP client (`httpx`, promoted from dev to runtime dependency) shared by all adapters.
  No `anthropic` / `openai` / `ollama` packages.
- `vector.providers` owns the provider-neutral types and `ModelClient`. Vendor code lives only
  in `vector.providers.adapters`; import-linter forbids every other package from importing
  the adapters or `httpx`.
- One retry policy for every provider: only connection failures, 429, 5xx and 529, at most
  `provider_max_retries` times, `retry-after` honoured up to 20 s. Never after a request may
  have been processed.
- Authorization is injected (`Authorizer` callback) so providers do not import Guardian; the
  gateway wires it to `Guardian.authorize(model.invoke)`, which is checked before any
  network call.
- Anthropic requests pin `anthropic-version: 2026-10-21` and send no sampling parameters
  (rejected on that version).

## Consequences
- Lower memory and install size; identical behaviour across providers; full control of
  secret scrubbing and logging.
- We maintain the wire mappings ourselves. New vendor features (thinking display, tool use,
  caching controls) must be added explicitly. If that becomes costly for Anthropic, swapping
  that one adapter to the official SDK is local to `vector.providers.adapters.anthropic`.
- The offline fixtures are hand-written from documented formats, not recordings. The first
  real call with a key should be compared against them (see `docs/providers.md`).
