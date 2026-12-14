-- Master acceleration Wave 1: Mission Engine v0.
--
-- mission: one row per mission. "document" holds the current mission.v0 document (steps with
-- their status, Guardian decisions, execution ids, check results, verification and report).
-- Tool outputs are not copied here: each step cites its tool execution record. "digest" is the
-- SHA-256 of the mission's definition (objective and step bindings) that the user started.
-- "version" is the row version (lost-update guard).
--
-- mission_event: append-only log of what happened (started, step status changes, approvals,
-- finished), in order.

CREATE TABLE mission (
    id                   TEXT PRIMARY KEY,
    title                TEXT NOT NULL,
    template             TEXT NOT NULL,
    status               TEXT NOT NULL,
    digest               TEXT NOT NULL,
    actor                TEXT NOT NULL,
    version              INTEGER NOT NULL DEFAULT 1,
    document             TEXT NOT NULL DEFAULT '{}',
    created_at           TEXT NOT NULL,
    updated_at           TEXT NOT NULL
);
CREATE INDEX mission_updated ON mission (updated_at);
CREATE INDEX mission_status ON mission (status);

CREATE TABLE mission_event (
    id                   TEXT PRIMARY KEY,
    mission_id           TEXT NOT NULL REFERENCES mission (id) ON DELETE CASCADE,
    seq                  INTEGER NOT NULL,
    kind                 TEXT NOT NULL,
    detail               TEXT NOT NULL DEFAULT '{}',
    created_at           TEXT NOT NULL,
    UNIQUE (mission_id, seq)
);
CREATE INDEX mission_event_mission ON mission_event (mission_id, seq);
