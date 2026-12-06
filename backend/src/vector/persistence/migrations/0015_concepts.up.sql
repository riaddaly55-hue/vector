-- Day 19: Concept-to-Reality Engine v0.
--
-- concept_project: one row per concept investigation. "state" holds the full JSON
-- (concept.project.v0: the current concept.spec.v0 specification, its version history with
-- diffs, actors and reasons, and the derived assessment, architectures, investigation plan,
-- results with tool execution ids, evaluation and prototype plan). "version" increases with
-- every update and guards against lost updates.
--
-- concept_transition: append-only log of lifecycle transitions (actor, reason, evidence).
-- Rows are never updated.

CREATE TABLE concept_project (
    id                   TEXT PRIMARY KEY,
    name                 TEXT NOT NULL,
    language             TEXT NOT NULL,
    status               TEXT NOT NULL,
    spec_digest          TEXT NOT NULL,
    execution_id         TEXT,
    actor                TEXT NOT NULL,
    version              INTEGER NOT NULL DEFAULT 1,
    state                TEXT NOT NULL DEFAULT '{}',
    created_at           TEXT NOT NULL,
    updated_at           TEXT NOT NULL
);
CREATE INDEX concept_project_updated ON concept_project (updated_at);

CREATE TABLE concept_transition (
    id                   TEXT PRIMARY KEY,
    concept_id           TEXT NOT NULL REFERENCES concept_project (id) ON DELETE CASCADE,
    from_status          TEXT NOT NULL,
    to_status            TEXT NOT NULL,
    actor                TEXT NOT NULL,
    record               TEXT NOT NULL DEFAULT '{}',
    created_at           TEXT NOT NULL
);
CREATE INDEX concept_transition_project ON concept_transition (concept_id, created_at);
