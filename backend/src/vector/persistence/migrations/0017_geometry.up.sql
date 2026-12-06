-- Day 21: Geometry & CAD Intelligence v0.
--
-- geometry_project: one row per geometry model. "state" holds the full JSON
-- (geometry.project.v0: the current geometry.spec.v0 specification, links to the source
-- design and concept, the design values it bound, recent versions, the latest checks and
-- export summary). The glTF document itself is not stored: it is regenerated
-- deterministically from the specification (its SHA-256 is recorded). "version" is the row
-- version (lost-update guard); "spec_version" is the geometry specification's version.
-- design_id links the model to its source design (no foreign key: deleting a design keeps
-- its geometry, which then reports design_missing).
--
-- geometry_version: append-only log of every specification version (actor, reason, spec).

CREATE TABLE geometry_project (
    id                   TEXT PRIMARY KEY,
    name                 TEXT NOT NULL,
    status               TEXT NOT NULL,
    design_id            TEXT,
    design_version       INTEGER,
    concept_id           TEXT,
    spec_version         INTEGER NOT NULL DEFAULT 1,
    spec_digest          TEXT NOT NULL,
    execution_id         TEXT,
    actor                TEXT NOT NULL,
    version              INTEGER NOT NULL DEFAULT 1,
    state                TEXT NOT NULL DEFAULT '{}',
    created_at           TEXT NOT NULL,
    updated_at           TEXT NOT NULL
);
CREATE INDEX geometry_project_updated ON geometry_project (updated_at);
CREATE INDEX geometry_project_design ON geometry_project (design_id);

CREATE TABLE geometry_version (
    id                   TEXT PRIMARY KEY,
    geometry_id          TEXT NOT NULL REFERENCES geometry_project (id) ON DELETE CASCADE,
    spec_version         INTEGER NOT NULL,
    spec_digest          TEXT NOT NULL,
    actor                TEXT NOT NULL,
    reason               TEXT NOT NULL,
    spec                 TEXT NOT NULL DEFAULT '{}',
    created_at           TEXT NOT NULL,
    UNIQUE (geometry_id, spec_version)
);
CREATE INDEX geometry_version_geometry ON geometry_version (geometry_id, spec_version);
