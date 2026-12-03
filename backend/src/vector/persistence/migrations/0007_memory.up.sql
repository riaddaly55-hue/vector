-- 0007 memory & knowledge engine: five categories of memory with provenance, version history,
-- sources, concept links, conflicts and a retrieval log. Content of a deleted memory is wiped;
-- its record, digest and history remain for audit.
CREATE TABLE memory (
    id               TEXT PRIMARY KEY,
    category         TEXT NOT NULL,
    kind             TEXT NOT NULL,
    content          TEXT NOT NULL,
    terms            TEXT NOT NULL DEFAULT '',
    digest           TEXT NOT NULL,
    subject          TEXT,
    value            TEXT,
    epistemic        TEXT NOT NULL,
    confidence       TEXT NOT NULL,
    status           TEXT NOT NULL,
    importance       INTEGER NOT NULL CHECK (importance BETWEEN 1 AND 5),
    privacy          TEXT NOT NULL,
    project_id       TEXT REFERENCES project (id) ON DELETE CASCADE,
    conversation_id  TEXT REFERENCES conversation (id) ON DELETE SET NULL,
    source_message_id TEXT REFERENCES message (id) ON DELETE SET NULL,
    source_task_id   TEXT REFERENCES core_task (id) ON DELETE SET NULL,
    source_kind      TEXT NOT NULL,
    provenance       TEXT NOT NULL DEFAULT '{}',
    expiration       TEXT NOT NULL DEFAULT 'none',
    expires_at       TEXT,
    group_id         TEXT,
    superseded_by    TEXT,
    seen_count       INTEGER NOT NULL DEFAULT 1,
    version          INTEGER NOT NULL DEFAULT 1,
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL,
    last_seen_at     TEXT NOT NULL
);
CREATE INDEX ix_memory_scope ON memory (status, category, project_id);
CREATE INDEX ix_memory_conversation ON memory (conversation_id);
CREATE INDEX ix_memory_subject ON memory (subject);
CREATE INDEX ix_memory_digest ON memory (digest);

CREATE TABLE memory_version (
    memory_id   TEXT NOT NULL REFERENCES memory (id) ON DELETE CASCADE,
    version     INTEGER NOT NULL CHECK (version >= 1),
    change      TEXT NOT NULL,
    actor       TEXT NOT NULL,
    reason      TEXT NOT NULL DEFAULT '',
    snapshot    TEXT NOT NULL DEFAULT '{}',
    created_at  TEXT NOT NULL,
    PRIMARY KEY (memory_id, version)
);

CREATE TABLE memory_source (
    memory_id        TEXT NOT NULL REFERENCES memory (id) ON DELETE CASCADE,
    seq              INTEGER NOT NULL CHECK (seq >= 1),
    source_kind      TEXT NOT NULL,
    conversation_id  TEXT REFERENCES conversation (id) ON DELETE SET NULL,
    message_id       TEXT REFERENCES message (id) ON DELETE SET NULL,
    task_id          TEXT REFERENCES core_task (id) ON DELETE SET NULL,
    quote            TEXT NOT NULL DEFAULT '',
    created_at       TEXT NOT NULL,
    PRIMARY KEY (memory_id, seq)
);

CREATE TABLE memory_link (
    from_id     TEXT NOT NULL REFERENCES memory (id) ON DELETE CASCADE,
    to_id       TEXT NOT NULL REFERENCES memory (id) ON DELETE CASCADE,
    relation    TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    PRIMARY KEY (from_id, to_id, relation)
);

CREATE TABLE memory_conflict (
    id           TEXT PRIMARY KEY,
    memory_a     TEXT NOT NULL REFERENCES memory (id) ON DELETE CASCADE,
    memory_b     TEXT NOT NULL REFERENCES memory (id) ON DELETE CASCADE,
    subject      TEXT NOT NULL,
    status       TEXT NOT NULL,
    resolution   TEXT,
    note         TEXT NOT NULL DEFAULT '',
    created_at   TEXT NOT NULL,
    resolved_at  TEXT,
    resolved_by  TEXT
);
CREATE INDEX ix_memory_conflict_status ON memory_conflict (status);

CREATE TABLE memory_access (
    task_id     TEXT NOT NULL REFERENCES core_task (id) ON DELETE CASCADE,
    memory_id   TEXT NOT NULL REFERENCES memory (id) ON DELETE CASCADE,
    rank        INTEGER NOT NULL,
    score       TEXT NOT NULL,
    included    INTEGER NOT NULL,
    reasons     TEXT NOT NULL DEFAULT '[]',
    created_at  TEXT NOT NULL,
    PRIMARY KEY (task_id, memory_id)
);
