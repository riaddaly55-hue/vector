# ADR-0029: Semantic memory retrieval with a local embedding model

**Status:** Accepted (2026-12-14). Details: [docs/memory.md](../memory.md#semantic-retrieval).

## Context
Memory retrieval was lexical only (`NoEmbeddings` behind the `VectorIndex` port). A paraphrase
("which measurement system do I like?") could not find "The owner prefers metric units", and an
English question could not find an Arabic memory. The final vision asks for semantic memory over a
vector storage abstraction (pgvector, Qdrant). It forbids paid services, and memory must stay
private and deletable.

## Decision
- **Model:** a pinned ONNX export of multilingual-e5-small (MIT, 384 dimensions, int8, 118 MB),
  run on the CPU through ONNX Runtime. Weights are not in Git. The fetch script downloads the pinned
  revision and checks size and SHA-256. The runtime checks both again before loading and refuses a
  file that differs. There is no fallback model.
- **No new dependency:** NumPy, ONNX Runtime and `tokenizers` already come with the `voice` extra.
  Without them, or without the files, retrieval stays lexical and `capabilities()` says why.
- **Storage:** `SqliteVectorIndex` keeps float32 vectors in `<data_dir>/memory-vectors.db` and uses
  exact cosine search. Vectors are keyed by the memory's content digest, so an edited memory is
  re-embedded on its next query. A pgvector or Qdrant adapter can implement the same port later.
- **Hybrid scoring:** scope rules (project, conversation, privacy, expiry, status) are applied in SQL
  and Python *before* any similarity is computed, so semantics never widens what can be seen.
  Similarity above a floor (0.80, configurable) adds a bonus and counts as a match. The result's
  reasons say "semantic similarity 0.85".
- **Privacy:** a vector can reveal content, so it goes with its memory. Delete, reject and
  clear-project remove it, and a background sync at start-up prunes any vector whose memory is no
  longer retrievable.

## Consequences
- On 16 paraphrase queries in `scripts/memory/eval_semantic.py`, hit@3 rose from 1 to 12, and
  lexical queries still hit 6/6. Unrelated queries with any result went from 1/10 to 2/10.
- The floor is a precision/recall trade-off measured on a small set (32 queries), not a general
  guarantee. Arabic to English across scripts is weaker than English to Arabic.
- Exact search scans the scoped rows: fine for a personal store of thousands of memories, not for
  millions.
