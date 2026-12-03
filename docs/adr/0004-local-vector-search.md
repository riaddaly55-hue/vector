# ADR-0004: Vector search

**Status:** Accepted (2026-12-03)

## Decision
`VectorStore` port: sqlite-vec + FTS5 locally, pgvector in cloud Postgres; Qdrant adapter only if scale demands it (Spec §3.6).
