-- 0005 reasoning engine: one structured analysis per Core task, and its stage records.
CREATE TABLE reasoning_task (
    id                 TEXT PRIMARY KEY,
    task_id            TEXT NOT NULL UNIQUE REFERENCES core_task (id) ON DELETE CASCADE,
    conversation_id    TEXT NOT NULL REFERENCES conversation (id) ON DELETE CASCADE,
    status             TEXT NOT NULL,
    problem_class      TEXT NOT NULL,
    strategy           TEXT NOT NULL,
    selected_approach  TEXT,
    confidence         TEXT,
    provider           TEXT,
    model              TEXT,
    routing_decision_id TEXT,
    problem            TEXT NOT NULL DEFAULT '{}',
    result             TEXT NOT NULL DEFAULT '{}',
    verification       TEXT NOT NULL DEFAULT '{}',
    error              TEXT NOT NULL DEFAULT '{}',
    created_at         TEXT NOT NULL,
    updated_at         TEXT NOT NULL
);
CREATE INDEX ix_reasoning_conversation ON reasoning_task (conversation_id);
CREATE INDEX ix_reasoning_status ON reasoning_task (status);

CREATE TABLE reasoning_stage (
    reasoning_id TEXT NOT NULL REFERENCES reasoning_task (id) ON DELETE CASCADE,
    idx          INTEGER NOT NULL CHECK (idx >= 1),
    name         TEXT NOT NULL,
    status       TEXT NOT NULL,
    method       TEXT NOT NULL,
    summary      TEXT NOT NULL DEFAULT '',
    output       TEXT NOT NULL DEFAULT '{}',
    created_at   TEXT NOT NULL,
    PRIMARY KEY (reasoning_id, idx)
);
