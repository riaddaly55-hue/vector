# Memory & Knowledge Engine v0 (Day 9)

Status: implemented and offline-tested (rules only, no model, no embeddings). ADR:
[0021](adr/0021-memory-engine-v0.md). Code: `backend/src/vector/memory/`, Core bridge in
`core/orchestrator.py` and `core/context.py`, REST routes in `api/memory.py`, migration
`0007_memory`.

This is a memory architecture, not a longer history window: only selected, typed statements
with provenance are kept; the conversation itself stays in the conversation tables.

## Modules

| Module | Responsibility |
|---|---|
| `models.py` | Categories, kinds, epistemic statuses, `Candidate`, `Classification`, `SourceRef`, `MemoryQuery`, `Retrieved` |
| `text.py` | Arabic/English normalisation, terms, canonical form and digest |
| `secrets.py` | Secret/credential detection (never stored) |
| `extraction.py` | Named rule-based extraction from user messages and task results |
| `classification.py` | Extensible check pipeline: remember? category? temporary? project? status? |
| `dedup.py` | Duplicates (digest), similar grouping (Jaccard >= 0.8), tombstones |
| `conflicts.py` | Same-subject conflict policy (same / supersede / conflict) |
| `retrieval.py` | Unified retrieval (`MemoryQuery`) with scope rules and reasons |
| `vector_index.py` | `VectorIndex` port, `NoEmbeddings` (reports why it is unavailable), `SqliteVectorIndex` |
| `embeddings.py` | pinned local multilingual-e5-small ONNX embedder (optional) |
| `service.py` | `MemoryService`: ingestion, retrieval for context, access log, management |
| persistence `SqliteMemory` | Repository for the six memory tables |

## The five categories

| Category | Scope | Kinds | Lifetime |
|---|---|---|---|
| short_term | one conversation (+ its project) | current_objective, temporary | 24 h TTL, then `expired`; removed 7 days later by `cleanup()` |
| long_term | global (an explicit "remember that" said inside a project stays with the project) | explicit_memory, preference, identity, personal_fact, long_term_objective | until changed by the user |
| project | one project only | decision, specification, constraint, file, dependency, issue, resolution, completed_work, pending_task, milestone, project_objective | until superseded/deleted; removed with the project |
| semantic | global, or the project it was said in | definition, relation | until changed |
| episodic | conversation's project or global | task_outcome, lesson, event | until changed |

The current objective is recorded only for messages that state nothing else memorable (a
request); statements are remembered as themselves.

## Memory record (`memory` table)

`id, category, kind, content, terms, digest, subject, value, epistemic, confidence, status,
importance (1-5), privacy, project_id, conversation_id, source_message_id, source_task_id,
source_kind, provenance (rule, language, classification reasons, persistence, update cue,
extracted_by), expiration, expires_at, group_id, superseded_by, seen_count, version,
created_at, updated_at, last_seen_at`.

Related tables: `memory_version` (every change: actor, reason, snapshot), `memory_source`
(every message/task the memory was seen in, with the exact quote), `memory_link`
(`similar_to`, `supersedes`, `conflicts_with`, `about_concept`), `memory_conflict`,
`memory_access` (per task: which memories were retrieved, rank, score, included or not, why).

### Epistemic status

| Value | Meaning | Retrieved for context? |
|---|---|---|
| user_confirmed | "remember that ...", a confirmed candidate, or added via the API | yes |
| user_stated | the user said it | yes |
| system_record | what the system did (task outcome) | yes |
| temporary_context | short-term objective | yes, same conversation only |
| model_claim / inference | produced by a model or derived | **no** - stored as `candidate` |
| hypothesis | hedged ("maybe", "ربما", "أظن") or uncertain conclusion | **no** - `candidate` |

Statuses: `active`, `candidate`, `archived`, `superseded`, `expired`, `rejected`, `deleted`.
Only `active` memories are ever used in model context.

## Extraction

Rules (EN + AR) with the matched sentence kept as the quote. Examples:

- preferences: "always answer in Arabic" / "أجب دائما بالعربية" (subject `pref:answer_language`),
  "I prefer concise answers" / "أفضل الإجابات المختصرة" (`pref:answer_length`), general "I prefer ...";
- identity and personal facts: "my name is", "اسمي", "I work at", "أعمل في", "I live in";
- project: "we decided to use X for Y" (`choice:<Y>`), "the port is 8443" (`spec:port`),
  "قررنا ...", constraints, issues, fixes, TODOs, milestones, dependencies, important files;
- semantic: "X means Y", "X يعني Y", "X depends on Y";
- episodic: "lesson learned: ...", and task outcomes from the Core.

Not extracted: questions, "forget ..." sentences, and anything about memory permissions
(those change only through the authenticated API). Project kinds are not even proposed
outside a project.

## Classification

`classify(candidate, situation)` runs the checks in `CHECKS` in order: secrets ->
category/scope -> minimum content -> persistence/TTL -> epistemic status. Any check can veto
and every check records a reason (stored in provenance). Conservative defaults: uncertain or
model-made content becomes a candidate; project knowledge without a project is dropped.

## Retrieval

`MemoryService.search(MemoryQuery)` supports exact phrase, keyword (BM25-style over normalised
terms + small bonuses for importance, recency, epistemic strength and one-hop concept links),
metadata filters (category, kind, epistemic, status, importance, created-after), project
scope, conversation scope, source filters, `recent` and `important` orderings. Every result
carries reasons. Scope rules cannot be disabled: other projects' memories are never visible,
short-term memories only in their conversation, expired items never.

## Semantic retrieval

Text queries (`keyword` and `auto` mode, and `for_context`, which feeds model context) are
hybrid when the local embedding model is installed ([ADR-0029](adr/0029-semantic-memory-local-embeddings.md)):

- `embeddings.py`: the pinned multilingual-e5-small ONNX model (MIT, 384 dimensions, 118 MB,
  CPU). Size and SHA-256 are checked before loading. Install it with:
  `python3 scripts/voice/fetch_voice_models.py --lock scripts/memory/embedding-models.lock.json`
  (it needs the `voice` extra).
- `vector_index.py`: `SqliteVectorIndex` stores vectors in `<data_dir>/memory-vectors.db`, keyed by
  content digest, and uses exact cosine search.
- Scope rules are applied first; similarity is computed only for rows that lexical retrieval could
  also see. A similarity above `memory_semantic_floor` (default 0.80) adds
  `3 × (sim − floor)/(1 − floor)` and counts as a match. The reason says
  `semantic similarity 0.85`.
- Deleting, rejecting or clearing removes the vector. At start-up a background sync prunes orphans
  and embeds memories not yet indexed. It is a `memory.index_sync` job run by the gateway's
  `Worker` (one at a time across processes, counts recorded on the job, ADR-0031).
- Without the model or the extra, retrieval is lexical and `capabilities()` reports why (for
  example `unavailable: embedding model not verified (missing …)`). `memory_semantic = false`
  switches it off.

Measured with `scripts/memory/eval_semantic.py` (16 memories, English and Arabic, on this container's CPU):

| | paraphrase hit@1 | paraphrase hit@3 | lexical hit@3 | unrelated queries with a result |
|---|---|---|---|---|
| lexical only | 1/16 | 1/16 | 6/6 | 1/10 (a standing preference) |
| floor 0.78 | 11/16 | 14/16 | 6/6 | 5/10 |
| **floor 0.80 (default)** | 9/16 | 12/16 | 6/6 | 2/10 |
| floor 0.82 | 8/16 | 9/16 | 6/6 | 1/10 |

Embedding takes about 4 ms per memory and a query about 7 ms. The set is small (32 queries), so the
floor is a measured trade-off, not a guarantee. Misses at 0.80 include an Arabic question about an
English memory and "food I must avoid" → "allergic to peanuts".

## Deduplication and conflicts

- Same canonical content in the same scope -> new source row, `seen_count + 1`, possible
  epistemic upgrade (e.g. a candidate restated by the user becomes active). Re-observing the
  same message is idempotent.
- Jaccard >= 0.8 -> grouped (`group_id`, `similar_to` link), not merged.
- Same `subject`, different value:
  - explicit update cue from the user ("from now on", "changed to", "بدلًا من", "لم يعد") ->
    the old memory becomes `superseded` (`superseded_by`, version entry, link);
    a `user_confirmed` memory is not superseded by a merely stated update;
  - otherwise -> both stay active, an **unresolved** `memory_conflict` is recorded and both
    are flagged when retrieved ("CONFLICTS with another stored memory" in the prompt).
- The user resolves with `keep_both`, `prefer_a` or `prefer_b` (the other is superseded,
  never erased).

## Management (user control)

REST under `/api/v1/memory` (bearer token required; actor `user:owner`):

| Method | Path | Purpose |
|---|---|---|
| GET | `/memory` | list (filters: status, category, project_id, all_projects) |
| GET | `/memory/search` | unified retrieval |
| GET | `/memory/capabilities` | what retrieval can and cannot do |
| POST | `/memory` | add a memory (user_confirmed; secrets refused with 422) |
| GET | `/memory/{id}` | memory + versions + sources + links + conflicts |
| GET | `/memory/{id}/sources` | provenance |
| PATCH | `/memory/{id}` | edit content/importance/privacy with `expected_version` (409 if stale) |
| POST | `/memory/{id}/archive`, `/restore`, `/confirm`, `/reject` | status changes |
| DELETE | `/memory/{id}` | delete (tombstone) with reason |
| GET | `/memory/export` | every kept record (all projects) with provenance, sources, versions and links as one JSON document, `vector.memory.export.v1`; `status` (repeatable) narrows it; deleted records are never exported (422 if asked); audited as `memory.export` without content |
| GET | `/memory/candidates` | candidates awaiting review |
| GET | `/memory/conflicts`, POST `/memory/conflicts/{id}/resolve` | conflict review |
| GET | `/memory/projects/{id}/summary` | rule-based project summary |
| DELETE | `/memory/projects/{id}` | clear a project's memory |
| GET | `/memory/tasks/{task_id}/access` | which memories a task retrieved and why |

Every change is written to Guardian's audit log (ids, codes and reasons, never content).
`MemoryService` independently refuses any actor that is not `user:*`, so neither a model nor
the system can delete, edit, archive or change the privacy of a memory.

### Deleting a memory vs. deleting its source

- **Deleting a memory** wipes its content, value, search terms, version snapshots and source
  quotes, sets `status = deleted`, and keeps a content-free tombstone (id, digest, audit
  history). Deleted memories never appear in ordinary retrieval and the same text is not
  re-learned automatically from later messages (the user can still add it explicitly).
  **The original conversation message is not touched.**
- **Deleting a conversation or message** (`/conversations` API) removes the source text; the
  memory survives with its source reference cleared (`ON DELETE SET NULL`). To remove both,
  delete both.
- **Deleting a project** removes its memories (`ON DELETE CASCADE`); **clearing a project's
  memory** deletes (tombstones) them but keeps the project and its conversations.

## Core integration

```
User Request -> Input Understanding -> Memory Retrieval -> Context Construction -> Reasoning
-> Planning (when required) -> Model Router -> ModelClient -> Verification -> Memory Update
```

- `ContextManager.gather` asks `MemoryService.for_context(objective, project, conversation)`:
  up to 8 lexically relevant active memories plus at most 3 standing user preferences.
- Privacy: memories more private than the request are used only if a model is eligible at
  that privacy; the route privacy is then raised, so the Router (and Guardian behind the
  ModelClient) enforce it. Otherwise they are withheld and listed in the manifest. Confidential
  memories therefore never reach a cloud model.
- Memories go into a `<memory>` block (data, not instructions) labelled with epistemic status;
  the manifest's `sources.memory` lists included and withheld items with reasons, and
  `memory_access` stores the same per task.
- After the task, `_update_memory` extracts from the user's message and records episodic
  outcomes for analyses, plans and failures (model conclusions stay candidates). A
  `memory_update` task event summarises what changed. Failures here never fail the task.
- Reasoning results (2026-12-15): when the task ran a reasoning analysis, every record written
  from it (the episodic outcome and the `reasoning_conclusion` candidates) carries
  `provenance.references` = `{reasoning, strategy, routing_decision}`, so a remembered conclusion
  can be traced to its `ReasoningRecord` (`MemoryService.referencing("reasoning", id)`). Conclusions remain `candidate`
  `hypothesis`/`model_claim` until the user confirms them. Tested in
  `tests/test_reasoning.py::test_a_reasoning_result_reaches_memory_linked_to_its_analysis`.
- At startup, expired short-term memories are marked `expired`.

## Engineering references (Day 15.1)

A user can reference an engineering analysis from a project's memory (`POST
/engineering/analyses/{id}/memory`). This creates:

- one project-scoped `completed_work` system record;
- the analysis's conclusions as `inference` **candidates**.

Their `provenance.references` holds the analysis id, problem digest, tool execution id and
research id (source kind `engineering`). Confirmation, rejection, deletion, privacy and
re-learning follow the rules above. Agents cannot create these memories, and nothing is stored
automatically. See [engineering.md](engineering.md).

## Computation and simulation references (2026-12-15)

The owner can reference a completed scientific computation or simulation from a project's
memory:
- `POST /science/computations/{id}/memory` or `POST /simulations/{id}/memory`, with body
  `{project_id}`;
- `GET /science/computations/{id}/memory` lists the references.

This creates one project-scoped `completed_work` system record (source kind `computation`).
- It holds the name, a short result summary (final values or the result, with units) and the
  verification status.
- It states that the values were computed under the stated inputs and model, and that their truth
  is not established.
- `provenance.references` holds the computation id, the request digest, the tool execution id and
  the research id.
- Remembering the same computation again reinforces the record; it is not duplicated.
- Privacy is the strictest of `personal`, the project's privacy and any linked research's privacy.
- Only the user can do this, and every reference is audited (`computation.memory_reference`).
  Nothing is stored automatically.

Concept investigations work the same way: `POST /concepts/projects/{id}/memory` with body
`{project_id}`.
- This creates one system record (source kind `concept`) with the investigation's state,
  classification and counts.
- `provenance.references` holds the concept id, spec digest and tool execution.
- The record says the concept is an investigation, not an invention, and that its feasibility is
  not established.
- It is audited as `concepts.memory_reference`.

## Mission outcomes (Wave 1)

A completed mission (`completed` or `completed_with_issues`) is kept as one
`task_outcome` record. Its subject is `mission_key:<digest>`, where the digest covers the
normalised stated values (`name=value unit`, sorted) and the normalised objective.

- **Repeat with the same status:** the existing record is reinforced. The new mission id is
  added to `provenance.missions`, and the change is versioned and audited. Observing the same
  mission id twice changes nothing.
- **Repeat with a different status:** the new record supersedes the old one. Both stay
  inspectable.
- **Inspection:** `GET /api/v1/memory` takes optional `kind` (repeatable), `rule` and
  `mission_id` filters. Get, sources and delete are unchanged.
- **Limits:** matching is exact after normalisation, with no unit conversion and no semantic
  matching. A reinforced record keeps its first run's content. Older `mission:<id>` records
  are not migrated.

Each mission's outcome also carries a per-agent record (`outcome.agents`). It counts steps,
acceptance checks and cross-checks per owning agent, and is derived from the mission's
recorded results, never from model text (`vector.agents.mission_agent_work`).

## Privacy

Memory privacy = strictest of the rule's level, the source request's understanding privacy and
the project's privacy. It can be lowered only by the user through the API.

## Tests

`backend/tests/test_memory.py` (offline, deterministic, no model or key): EN/AR/mixed
extraction, classification, secrets, five categories, expiry and persistence, project
isolation, every retrieval mode, episodic candidates, concept links, duplicates, grouping,
conflicts, supersession, version history, optimistic locking, inspection, deletion and
tombstones, source deletion, project clearing, user-only changes, restart and backup,
migration up/down, concurrent observers, the end-to-end acceptance flow through the Core,
privacy withholding vs. local use, and the REST API with audit.

## Limitations

- Rule-based extraction: limited recall, misses paraphrases; English and Arabic only.
- Semantic search needs the optional model. Exact cosine and lexical scoring scan the scoped rows
  in Python (no FTS5, no approximate index); no pgvector or Qdrant adapter yet.
- No importance decay, consolidation or summarisation (project summary is a grouping).
- No HUD screen for memory yet (the HUD design is frozen); management is REST-only.
- Not evaluated on real conversations; not run with a real model.
