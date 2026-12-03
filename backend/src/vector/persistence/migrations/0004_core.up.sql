-- 0004 core intelligence: one row per user request handled by the Core, its full state
-- history, and a link from every usage record to the routing decision that caused it.
CREATE TABLE core_task (
    id                   TEXT PRIMARY KEY,
    conversation_id      TEXT NOT NULL REFERENCES conversation (id) ON DELETE CASCADE,
    request_id           TEXT NOT NULL UNIQUE,
    state                TEXT NOT NULL,
    user_message_id      TEXT,
    result_message_id    TEXT,
    routing_decision_id  TEXT,
    provider             TEXT,
    model                TEXT,
    understanding        TEXT NOT NULL DEFAULT '{}',
    context_manifest     TEXT NOT NULL DEFAULT '{}',
    verification         TEXT NOT NULL DEFAULT '{}',
    error                TEXT NOT NULL DEFAULT '{}',
    created_at           TEXT NOT NULL,
    updated_at           TEXT NOT NULL
);
CREATE INDEX ix_core_task_state ON core_task (state);

CREATE TABLE core_task_event (
    task_id    TEXT NOT NULL REFERENCES core_task (id) ON DELETE CASCADE,
    seq        INTEGER NOT NULL CHECK (seq >= 1),
    state      TEXT NOT NULL,
    detail     TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    PRIMARY KEY (task_id, seq)
);

ALTER TABLE usage_record ADD COLUMN routing_decision_id TEXT;
CREATE INDEX ix_usage_decision ON usage_record (routing_decision_id);
