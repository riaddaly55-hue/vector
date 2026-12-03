# ADR-0015: Persistence on stdlib `sqlite3` with portable-SQL migrations

**Status:** Accepted (2026-12-03). Amends architecture §4.1 ("SQLAlchemy 2.0 + Alembic") for
the Alpha; revisit when the PostgreSQL adapter is built.

## Context
Day 2 needs a local relational store (conversations, messages, project metadata), a migration
system with up/down tests, integrity checking and recovery, and a schema that will also run on
PostgreSQL 16+ (cloud profile, sync target). The architecture named SQLAlchemy 2.0 + Alembic.
The reference machine is a 4 GB Celeron Chromebook, and the project rule is "no unnecessary
dependencies". SQLAlchemy + Alembic + Mako would add three packages and their import-time memory (not
measured here); the guardian audit log already uses stdlib `sqlite3` successfully.

## Decision
- **Driver:** stdlib `sqlite3` behind storage **ports** (`vector.persistence.ports`:
  `ProjectRepository`, `ConversationRepository`, `MessageRepository`, `ChangeLogRepository`,
  `UnitOfWork`, `Store`). Services depend only on the ports. No new runtime dependency.
- **Migrations:** `vector/persistence/migrations/NNNN_<name>.up.sql` + `.down.sql`, applied by
  an in-house runner (~150 lines) that records version, name and SHA-256 checksum in
  `schema_migrations`, runs each step in one transaction, checks foreign keys before commit,
  refuses edited migrations, and refuses databases from a newer build.
- **Portability rules** (enforced by `test_migrations_use_portable_sql`): `TEXT` UUID ids,
  ISO-8601 UTC timestamps as `TEXT`, JSON documents as `TEXT`, `INTEGER` counters, explicit
  `CHECK` constraints, no `AUTOINCREMENT`, `WITHOUT ROWID`, `INSERT OR`, SQLite date/JSON
  functions, `REAL`, `BLOB`, `BOOLEAN` or `DATETIME`. The same files are meant to run on
  PostgreSQL; this is **not yet verified** against a PostgreSQL server.
- **Sync-ready:** every mutation writes a `change_log` row (hybrid logical clock + device id)
  in the same transaction as the change; `sync_state` exists for future peer checkpoints.
- **Recovery:** online backups via SQLite's backup API (automatic before any migration of a
  non-empty DB, last 5 automatic kept, manual never pruned); `restore` verifies the backup
  first and moves the live file aside instead of deleting it.

## Consequences
- Lower RAM and install size on the Chromebook; one less abstraction to learn.
- The PostgreSQL adapter will be hand-written (psycopg 3) against the same ports, with
  parameter-style translation (`?` → `%s`). If query volume or dialect divergence grows enough
  that this becomes costly, switching the adapter to SQLAlchemy Core is local to
  `vector.persistence` and does not affect services or the API.
- Vector search (sqlite-vec / pgvector) and FTS5 are separate ports added in Phase 05.
