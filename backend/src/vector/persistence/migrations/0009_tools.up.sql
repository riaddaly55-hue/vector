-- Day 11: Tools Ecosystem v0. Definitions per version, owner settings, execution requests
-- with their Guardian decision, approval reference, untrusted-content provenance and result,
-- execution events, and taint scopes. Credentials are never written (content containing
-- credential patterns is refused before it reaches these tables).

CREATE TABLE tool_definition (
    tool_id     TEXT NOT NULL,
    version     TEXT NOT NULL,
    digest      TEXT NOT NULL,
    definition  TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    PRIMARY KEY (tool_id, version)
);

CREATE TABLE tool_setting (
    tool_id     TEXT PRIMARY KEY,
    enabled     INTEGER NOT NULL,
    updated_at  TEXT NOT NULL,
    updated_by  TEXT NOT NULL
);

CREATE TABLE tool_execution (
    id               TEXT PRIMARY KEY,
    tool_id          TEXT NOT NULL,
    tool_version     TEXT NOT NULL,
    actor            TEXT NOT NULL,
    status           TEXT NOT NULL,
    arguments        TEXT NOT NULL,
    args_digest      TEXT NOT NULL,
    fingerprint      TEXT NOT NULL,
    capabilities     TEXT NOT NULL DEFAULT '[]',
    risk             INTEGER NOT NULL,
    tainted          INTEGER NOT NULL,
    taint_sources    TEXT NOT NULL DEFAULT '[]',
    origin           TEXT NOT NULL DEFAULT '{}',
    idempotency_key  TEXT,
    decision         TEXT NOT NULL DEFAULT '{}',
    approval_id      TEXT,
    result           TEXT NOT NULL DEFAULT '{}',
    provenance       TEXT NOT NULL DEFAULT '{}',
    error            TEXT NOT NULL DEFAULT '{}',
    metrics          TEXT NOT NULL DEFAULT '{}',
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL,
    started_at       TEXT,
    finished_at      TEXT
);
CREATE INDEX ix_tool_execution_status ON tool_execution (status);
CREATE INDEX ix_tool_execution_created ON tool_execution (created_at);
CREATE UNIQUE INDEX ux_tool_execution_idem ON tool_execution (actor, tool_id, idempotency_key);

CREATE TABLE tool_event (
    execution_id  TEXT NOT NULL REFERENCES tool_execution (id) ON DELETE CASCADE,
    seq           INTEGER NOT NULL,
    kind          TEXT NOT NULL,
    detail        TEXT NOT NULL DEFAULT '{}',
    created_at    TEXT NOT NULL,
    PRIMARY KEY (execution_id, seq)
);

CREATE TABLE tool_taint (
    scope         TEXT NOT NULL,
    execution_id  TEXT NOT NULL REFERENCES tool_execution (id) ON DELETE CASCADE,
    created_at    TEXT NOT NULL,
    PRIMARY KEY (scope, execution_id)
);
