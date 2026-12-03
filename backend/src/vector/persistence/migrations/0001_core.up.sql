-- 0001 core: projects, conversations, messages, sync foundation.
-- Portable subset (SQLite 3.35+ and PostgreSQL 16+): TEXT ids (UUID strings), ISO-8601 UTC
-- timestamps in TEXT, JSON documents in TEXT, explicit CHECK constraints, no AUTOINCREMENT,
-- no dialect-specific functions. tests/test_persistence.py enforces this.

CREATE TABLE meta (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL
);

CREATE TABLE project (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 200),
    description TEXT NOT NULL DEFAULT '',
    status      TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
    metadata    TEXT NOT NULL DEFAULT '{}',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    version     INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1)
);
CREATE INDEX ix_project_status_updated ON project (status, updated_at);

CREATE TABLE conversation (
    id          TEXT PRIMARY KEY,
    project_id  TEXT REFERENCES project (id) ON DELETE SET NULL,
    title       TEXT NOT NULL CHECK (length(title) BETWEEN 1 AND 200),
    status      TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
    metadata    TEXT NOT NULL DEFAULT '{}',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    version     INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1)
);
CREATE INDEX ix_conversation_project ON conversation (project_id);
CREATE INDEX ix_conversation_status_updated ON conversation (status, updated_at);

CREATE TABLE message (
    id              TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES conversation (id) ON DELETE CASCADE,
    seq             INTEGER NOT NULL CHECK (seq >= 1),
    role            TEXT NOT NULL CHECK (role IN ('user', 'assistant', 'system', 'tool')),
    content         TEXT NOT NULL,
    metadata        TEXT NOT NULL DEFAULT '{}',
    created_at      TEXT NOT NULL,
    UNIQUE (conversation_id, seq)
);

-- Operation log (architecture §7.5): one row per mutation, ordered by a hybrid logical clock.
CREATE TABLE change_log (
    id         TEXT PRIMARY KEY,
    hlc        TEXT NOT NULL UNIQUE,
    device_id  TEXT NOT NULL,
    entity     TEXT NOT NULL,
    entity_id  TEXT NOT NULL,
    op         TEXT NOT NULL CHECK (op IN ('insert', 'update', 'delete')),
    payload    TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX ix_change_log_entity ON change_log (entity, entity_id);

-- Per-peer sync checkpoint. Unused until the sync engine (Phase 16) exists.
CREATE TABLE sync_state (
    peer       TEXT PRIMARY KEY,
    last_hlc   TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
