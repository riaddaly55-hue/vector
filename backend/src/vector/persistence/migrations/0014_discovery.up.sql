-- Day 17: Discovery & Innovation Engine v0.
--
-- discovery_project: one row per discovery project. "state" holds the full JSON
-- (discovery.project.v0: specification, knowledge map, contradictions, gaps, hypotheses,
-- investigation plans, evidence records with tool execution and computation ids, evaluations,
-- uncertainties and status history). "version" increases with every update and guards against
-- lost updates.
--
-- discovery_transition: append-only log of hypothesis status changes, with the checks that
-- were evaluated, the evidence ids, the actor, the reason and (for confirmed_in_scope) the
-- scope and limitations. Rows are never updated.

CREATE TABLE discovery_project (
    id                   TEXT PRIMARY KEY,
    name                 TEXT NOT NULL,
    domain               TEXT NOT NULL,
    language             TEXT NOT NULL,
    status               TEXT NOT NULL,
    spec_digest          TEXT NOT NULL,
    execution_id         TEXT,
    actor                TEXT NOT NULL,
    research_id          TEXT REFERENCES research_project (id) ON DELETE SET NULL,
    version              INTEGER NOT NULL DEFAULT 1,
    state                TEXT NOT NULL DEFAULT '{}',
    created_at           TEXT NOT NULL,
    updated_at           TEXT NOT NULL
);
CREATE INDEX discovery_project_updated ON discovery_project (updated_at);
CREATE INDEX discovery_project_research ON discovery_project (research_id);

CREATE TABLE discovery_transition (
    id                   TEXT PRIMARY KEY,
    discovery_id         TEXT NOT NULL REFERENCES discovery_project (id) ON DELETE CASCADE,
    hypothesis_id        TEXT NOT NULL,
    from_status          TEXT NOT NULL,
    to_status            TEXT NOT NULL,
    actor                TEXT NOT NULL,
    record               TEXT NOT NULL DEFAULT '{}',
    created_at           TEXT NOT NULL
);
CREATE INDEX discovery_transition_project ON discovery_transition (discovery_id, created_at);
