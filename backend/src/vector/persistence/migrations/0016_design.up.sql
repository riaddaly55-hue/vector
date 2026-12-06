-- Day 20: Parametric Engineering Design and Optimization v0.
--
-- design_project: one row per parametric design. "state" holds the full JSON
-- (design.project.v0: the current design.spec.v0 specification, recent versions, checks,
-- configurations, calculation/simulation references with tool execution ids, sensitivity,
-- comparison and verification). "version" is the row version (lost-update guard);
-- "spec_version" is the design specification's version. concept_id and architecture_id link
-- the design to its parent concept investigation (no foreign key: deleting a concept keeps
-- its designs, which record the concept version they came from).
--
-- design_version: append-only log of every specification version (actor, reason, spec).
-- Rows are never updated: an improved design is a new version, never an overwrite.

CREATE TABLE design_project (
    id                   TEXT PRIMARY KEY,
    name                 TEXT NOT NULL,
    status               TEXT NOT NULL,
    concept_id           TEXT,
    architecture_id      TEXT,
    spec_version         INTEGER NOT NULL DEFAULT 1,
    spec_digest          TEXT NOT NULL,
    execution_id         TEXT,
    actor                TEXT NOT NULL,
    version              INTEGER NOT NULL DEFAULT 1,
    state                TEXT NOT NULL DEFAULT '{}',
    created_at           TEXT NOT NULL,
    updated_at           TEXT NOT NULL
);
CREATE INDEX design_project_updated ON design_project (updated_at);
CREATE INDEX design_project_concept ON design_project (concept_id);

CREATE TABLE design_version (
    id                   TEXT PRIMARY KEY,
    design_id            TEXT NOT NULL REFERENCES design_project (id) ON DELETE CASCADE,
    spec_version         INTEGER NOT NULL,
    spec_digest          TEXT NOT NULL,
    actor                TEXT NOT NULL,
    reason               TEXT NOT NULL,
    spec                 TEXT NOT NULL DEFAULT '{}',
    created_at           TEXT NOT NULL,
    UNIQUE (design_id, spec_version)
);
CREATE INDEX design_version_design ON design_version (design_id, spec_version);
