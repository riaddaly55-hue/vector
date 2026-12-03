-- 0006 planning engine: versioned plans, their task graphs, approvals and history.
-- A plan is never executed from here; approval records are tied to an exact version + digest.
CREATE TABLE plan (
    id               TEXT PRIMARY KEY,
    project_id       TEXT REFERENCES project (id) ON DELETE SET NULL,
    conversation_id  TEXT REFERENCES conversation (id) ON DELETE SET NULL,
    task_id          TEXT REFERENCES core_task (id) ON DELETE SET NULL,
    reasoning_id     TEXT REFERENCES reasoning_task (id) ON DELETE SET NULL,
    status           TEXT NOT NULL,
    current_version  INTEGER NOT NULL CHECK (current_version >= 1),
    objective        TEXT NOT NULL,
    strategy         TEXT NOT NULL,
    revision         INTEGER NOT NULL DEFAULT 1,
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL
);
CREATE INDEX ix_plan_conversation ON plan (conversation_id);
CREATE INDEX ix_plan_project ON plan (project_id);
CREATE INDEX ix_plan_status ON plan (status);

CREATE TABLE plan_version (
    plan_id         TEXT NOT NULL REFERENCES plan (id) ON DELETE CASCADE,
    version         INTEGER NOT NULL CHECK (version >= 1),
    digest          TEXT NOT NULL,
    schema_version  TEXT NOT NULL,
    status          TEXT NOT NULL,
    origin          TEXT NOT NULL,
    summary         TEXT NOT NULL DEFAULT '',
    actor           TEXT NOT NULL,
    content         TEXT NOT NULL,
    validation      TEXT NOT NULL DEFAULT '{}',
    edits           TEXT NOT NULL DEFAULT '[]',
    created_at      TEXT NOT NULL,
    PRIMARY KEY (plan_id, version)
);

CREATE TABLE plan_task (
    plan_id          TEXT NOT NULL,
    version          INTEGER NOT NULL,
    task_id          TEXT NOT NULL,
    idx              INTEGER NOT NULL,
    title            TEXT NOT NULL,
    status           TEXT NOT NULL,
    permission_level TEXT NOT NULL,
    risk             TEXT NOT NULL,
    content          TEXT NOT NULL,
    PRIMARY KEY (plan_id, version, task_id),
    FOREIGN KEY (plan_id, version) REFERENCES plan_version (plan_id, version) ON DELETE CASCADE
);

CREATE TABLE plan_edge (
    plan_id     TEXT NOT NULL,
    version     INTEGER NOT NULL,
    from_task   TEXT NOT NULL,
    to_task     TEXT NOT NULL,
    PRIMARY KEY (plan_id, version, from_task, to_task),
    FOREIGN KEY (plan_id, version) REFERENCES plan_version (plan_id, version) ON DELETE CASCADE
);

CREATE TABLE plan_approval (
    id                      TEXT PRIMARY KEY,
    plan_id                 TEXT NOT NULL REFERENCES plan (id) ON DELETE CASCADE,
    version                 INTEGER NOT NULL,
    digest                  TEXT NOT NULL,
    decision                TEXT NOT NULL,
    actor                   TEXT NOT NULL,
    note                    TEXT NOT NULL DEFAULT '',
    created_at              TEXT NOT NULL,
    invalidated_at          TEXT,
    invalidated_by_version  INTEGER
);
CREATE INDEX ix_plan_approval_plan ON plan_approval (plan_id);

CREATE TABLE plan_event (
    plan_id     TEXT NOT NULL REFERENCES plan (id) ON DELETE CASCADE,
    seq         INTEGER NOT NULL CHECK (seq >= 1),
    kind        TEXT NOT NULL,
    version     INTEGER NOT NULL,
    actor       TEXT NOT NULL,
    detail      TEXT NOT NULL DEFAULT '{}',
    created_at  TEXT NOT NULL,
    PRIMARY KEY (plan_id, seq)
);
