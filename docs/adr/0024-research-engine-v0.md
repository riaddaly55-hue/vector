# ADR-0024: Research Engine v0

**Status:** Accepted (2026-12-04). Implements Phase 08 (Research) at V0 level on Day 12.
Details: [docs/research.md](../research.md).

## Context
Tools (ADR-0023) can search, read and extract, and agents (ADR-0022) can review, but nothing
turned a question into an evidence-oriented investigation. Research is where fabricated
citations, silently changed objectives, consensus manufactured from repetition and injected
instructions in sources do the most damage. Day 11 also left gaps: approvals were lost on
restart, uploads and quoted chat content were not untrusted, web search needed SearXNG and
PDF extraction was always partial. No API key or paid service is authorised.

## Decision
- **Separate package `vector.research`** (layer between Core and agents). Import contracts
  forbid it from importing Guardian, the API, Core, FastAPI, `subprocess`, `httpx` and
  provider adapters: network goes through the tool service, models through the Router, and
  both are decided by Guardian. Responsibilities are split into one module per stage family.
- **Traceable, persisted stages.** Every run stores a structured output per stage and the
  report lists which stages were incomplete and why. Runs are immutable; continuing reuses
  the first run's specification verbatim, so the objective never changes silently.
- **Provider-independent discovery** with explicit availability. Adapters for user documents,
  project sources, OpenAlex, arXiv and SearXNG; availability comes from configuration and tool
  health. Scholarly providers are free and key-less and **opt-in** (`scholarly_providers`).
- **Engine acts as `agent:research`** for every network call, so Guardian applies agent
  autonomy (network reads need the user's approval). Pending approvals do not block the
  report; they are listed and picked up by the next run.
- **Evidence is verbatim and located.** Excerpts are exact substrings at stored offsets;
  pages come from the extractor only. Types are rule-based with their basis;
  `established_fact` is user-only. Corroboration needs independent origins and never changes
  the evidence type. Source quality is criteria plus a qualitative tier from a written rule;
  no numeric score.
- **Disagreement is preserved**: contradictions keep both sides with explanations from
  recorded differences. Hypotheses only from contradictions with differences or
  under-explored relationships, labelled, at most five, never called discoveries.
- **Citations only for acquired, used sources**; references carry only retrieved metadata
  with its basis; a traceability stage checks every link and fails the run otherwise.
- **Model interpretation is optional and validated** (JSON, existing evidence ids, no fact or
  discovery wording), labelled unverified, with the research's privacy passed to the Router.
- **Memory**: project knowledge is read as context only; outcomes are stored per project and
  findings/hypotheses only as candidates.
- **Tooling gaps closed:** durable Guardian approvals (`guardian_approval` in the audit
  database); chat trust segmentation (`kernel/content.py`) that keeps the user's own words
  trusted and marks quoted, pasted and imported material untrusted; `content_taint` for
  uploads and quoted material; a bounded stdlib PDF parser with page tree, object streams and
  ToUnicode that reports `complete` only when measured; `web.read_document` and
  `web.search_scholarly`. No new dependency.

## Consequences
- Research works with no provider and no model: the report then states what could not be done.
- Every network read needs an approval at L1, so a full run takes two to three approval rounds
  (searches, then retrievals). This is deliberate until autonomy grants are persisted.
- Lexical rules miss paraphrase and complex negation; the recorded basis lets the user check.
- General web search still needs SearXNG; nothing has been tested against real services.
