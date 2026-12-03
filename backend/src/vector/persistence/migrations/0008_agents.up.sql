-- 0008 multi-agent network: versioned agent definitions, per-agent settings, coordination runs,
-- assignments with dependencies, the protocol messages exchanged, immutable results, an event
-- log and the memories each assignment was given. Nothing here executes anything.
CREATE TABLE agent_definition (
    agent_id    TEXT NOT NULL,
    version     TEXT NOT NULL,
    digest      TEXT NOT NULL,
    definition  TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    PRIMARY KEY (agent_id, version)
);

CREATE TABLE agent_setting (
    agent_id    TEXT PRIMARY KEY,
    enabled     INTEGER NOT NULL DEFAULT 1,
    config      TEXT NOT NULL DEFAULT '{}',
    updated_at  TEXT NOT NULL,
    updated_by  TEXT NOT NULL
);

CREATE TABLE agent_run (
    id               TEXT PRIMARY KEY,
    objective        TEXT NOT NULL,
    language         TEXT NOT NULL,
    status           TEXT NOT NULL,
    strategy         TEXT NOT NULL,
    categories       TEXT NOT NULL DEFAULT '[]',
    selection        TEXT NOT NULL DEFAULT '{}',
    project_id       TEXT REFERENCES project (id) ON DELETE SET NULL,
    conversation_id  TEXT REFERENCES conversation (id) ON DELETE SET NULL,
    parent_task_id   TEXT REFERENCES core_task (id) ON DELETE SET NULL,
    actor            TEXT NOT NULL,
    privacy          TEXT NOT NULL,
    execution        TEXT NOT NULL,
    max_parallel     INTEGER NOT NULL,
    report           TEXT NOT NULL DEFAULT '{}',
    error            TEXT NOT NULL DEFAULT '{}',
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL,
    finished_at      TEXT
);
CREATE INDEX ix_agent_run_status ON agent_run (status);

CREATE TABLE agent_assignment (
    id            TEXT PRIMARY KEY,
    run_id        TEXT NOT NULL REFERENCES agent_run (id) ON DELETE CASCADE,
    seq           INTEGER NOT NULL,
    agent_id      TEXT NOT NULL,
    agent_version TEXT NOT NULL,
    status        TEXT NOT NULL,
    attempt       INTEGER NOT NULL DEFAULT 0,
    body          TEXT NOT NULL,
    error         TEXT NOT NULL DEFAULT '{}',
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    started_at    TEXT,
    finished_at   TEXT
);
CREATE INDEX ix_agent_assignment_run ON agent_assignment (run_id, seq);

CREATE TABLE agent_dependency (
    run_id         TEXT NOT NULL REFERENCES agent_run (id) ON DELETE CASCADE,
    assignment_id  TEXT NOT NULL REFERENCES agent_assignment (id) ON DELETE CASCADE,
    depends_on     TEXT NOT NULL REFERENCES agent_assignment (id) ON DELETE CASCADE,
    PRIMARY KEY (assignment_id, depends_on)
);

CREATE TABLE agent_message (
    run_id         TEXT NOT NULL REFERENCES agent_run (id) ON DELETE CASCADE,
    seq            INTEGER NOT NULL,
    assignment_id  TEXT,
    direction      TEXT NOT NULL,
    kind           TEXT NOT NULL,
    protocol       TEXT NOT NULL,
    body           TEXT NOT NULL,
    created_at     TEXT NOT NULL,
    PRIMARY KEY (run_id, seq)
);

CREATE TABLE agent_result (
    assignment_id  TEXT PRIMARY KEY REFERENCES agent_assignment (id) ON DELETE CASCADE,
    run_id         TEXT NOT NULL REFERENCES agent_run (id) ON DELETE CASCADE,
    agent_id       TEXT NOT NULL,
    status         TEXT NOT NULL,
    digest         TEXT NOT NULL,
    body           TEXT NOT NULL,
    created_at     TEXT NOT NULL
);
CREATE INDEX ix_agent_result_run ON agent_result (run_id);

CREATE TABLE agent_event (
    run_id         TEXT NOT NULL REFERENCES agent_run (id) ON DELETE CASCADE,
    seq            INTEGER NOT NULL,
    assignment_id  TEXT,
    kind           TEXT NOT NULL,
    detail         TEXT NOT NULL DEFAULT '{}',
    created_at     TEXT NOT NULL,
    PRIMARY KEY (run_id, seq)
);

CREATE TABLE agent_memory_access (
    run_id         TEXT NOT NULL REFERENCES agent_run (id) ON DELETE CASCADE,
    assignment_id  TEXT NOT NULL REFERENCES agent_assignment (id) ON DELETE CASCADE,
    memory_id      TEXT NOT NULL REFERENCES memory (id) ON DELETE CASCADE,
    rank           INTEGER NOT NULL,
    included       INTEGER NOT NULL,
    reasons        TEXT NOT NULL DEFAULT '[]',
    created_at     TEXT NOT NULL,
    PRIMARY KEY (assignment_id, memory_id)
);
