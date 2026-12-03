# ADR-0021: Memory & Knowledge Engine v0

**Status:** Accepted (2026-12-03). Implements Phase 05 (Memory & Knowledge System) at V0 level
on Day 9. Details: [docs/memory.md](../memory.md).

## Context
The Core (ADR-0018) only sees recent conversation history. Knowledge the user states (their
preferences, project decisions, definitions) is lost between conversations. A memory system
must remember selectively, keep provenance, never turn model output into fact, keep projects
isolated, respect privacy routing, and stay under the user's control. No embedding model is
configured and the target hardware is a Chromebook.

## Decision
- **Separate package** `vector.memory`, layered between `vector.planning` and
  `vector.reasoning`. It stores through persistence ports only; an import contract forbids
  Guardian, the Router, providers, reasoning, the Core and the web layer. The Core owns the
  model-facing decisions (privacy) and the API owns authorisation and audit.
- **Five categories** in one `memory` table, separated by `category` and enforced scoping:
  short-term (per conversation, 24 h TTL), long-term (global), project (per project),
  semantic (definitions/relations, global or per project), episodic (task outcomes, lessons).
- **Rules extract, a classifier decides.** Named EN/AR extraction rules propose candidates with
  an exact quote; a pipeline of named checks decides whether, where and how long to keep them.
  Epistemic status is explicit (user_confirmed, user_stated, model_claim, inference,
  hypothesis, temporary_context, system_record). Model claims, inferences and hedged
  statements are stored only as **candidates**, excluded from context until the user confirms.
- **Secrets are never stored** (kernel redaction patterns plus password/PIN/card/IBAN rules).
- **Never silently overwrite.** Same content -> reinforcement (new source row). Same subject,
  different value -> unresolved conflict, both kept and flagged, unless the user explicitly
  signals an update, which supersedes the old memory with history preserved. The user resolves.
- **Deletion is a tombstone.** Content, value, terms, version snapshots and source quotes are
  wiped; id, digest and audit history remain; the source message is untouched and the same
  text is not re-learned automatically.
- **Retrieval is lexical + metadata** (BM25-style, EN/AR normalisation) behind one query model.
  A `VectorIndex` protocol exists; its only implementation reports "unavailable".
- **Context integration:** relevant memories (lexical match, plus at most three standing
  preferences) are injected as a labelled data block; each retrieval is logged per task.
  A memory more private than the route is used only if a model is eligible at that stricter
  privacy (the route is then raised so the Router enforces it); otherwise it is withheld.
- **SQLite migration 0007**, portable SQL, transactional writes (BEGIN IMMEDIATE).

## Consequences
- Memory works without any model, which makes it deterministic and testable, but recall is
  limited to what the rules recognise; paraphrases are missed and there is no semantic match.
- Retrieval scans the scoped rows in Python (fine for a personal store of thousands of items;
  FTS5 or a vector index is the next step when that stops being true).
- Raising route privacy for a confidential memory can leave a request with no eligible model
  when only cloud models are configured; in that case the memory is withheld instead.

## Alternatives considered
- *Store every message as memory.* Rejected: unbounded, noisy, and confuses history with
  knowledge.
- *Let a model extract memories.* Rejected for V0: no model is available offline, and model
  output must never become fact without confirmation.
- *Newest statement wins.* Rejected: older information may still be valid.
- *Fake semantic search with keyword scores.* Rejected: capabilities must be reported honestly.
