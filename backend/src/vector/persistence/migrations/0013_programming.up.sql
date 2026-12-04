-- Day 16: Programming Intelligence Engine v0.
--
-- programming_record: one row per stored programming result. kind is one of project
-- (structure), analysis (code analysis and change plan), diagnosis, patch (a proposal bound to
-- the sha256 of its targets) or verification. "record" holds the full JSON
-- (programming.<kind>.v0); the columns hold what is queried. A patch row is updated when it is
-- validated (stale / valid / invalid) or applied by the user; nothing else is ever updated.

CREATE TABLE programming_record (
    id                   TEXT PRIMARY KEY,
    kind                 TEXT NOT NULL,
    name                 TEXT NOT NULL,
    status               TEXT NOT NULL,
    root                 TEXT NOT NULL,
    snapshot_digest      TEXT NOT NULL,
    execution_id         TEXT,
    actor                TEXT NOT NULL,
    research_id          TEXT REFERENCES research_project (id) ON DELETE SET NULL,
    parent_id            TEXT,
    record               TEXT NOT NULL DEFAULT '{}',
    created_at           TEXT NOT NULL,
    updated_at           TEXT NOT NULL
);
CREATE INDEX programming_record_kind ON programming_record (kind, created_at);
CREATE INDEX programming_record_research ON programming_record (research_id);
CREATE INDEX programming_record_parent ON programming_record (parent_id);
