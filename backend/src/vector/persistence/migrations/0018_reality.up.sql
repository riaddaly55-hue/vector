-- Day 4 (Phase C): Reality Engine V0.
--
-- reality_scene: one row per modelled scene. "document" holds the current reality.scene.v1
-- scene document (canonical JSON; its SHA-256 is "digest"). "state" holds what was derived
-- from it when it was last built: pair analyses, mesh reports, kinematics and the request it
-- came from (with the source of every value). Geometry buffers are not stored: they are
-- regenerated deterministically from the document. "version" is the row version (lost-update
-- guard); "scene_version" is the document's own version.
--
-- reality_version: append-only log of every document version (actor, reason, changes).

CREATE TABLE reality_scene (
    id                   TEXT PRIMARY KEY,
    name                 TEXT NOT NULL,
    template             TEXT NOT NULL,
    scene_version        INTEGER NOT NULL DEFAULT 1,
    digest               TEXT NOT NULL,
    conversation_id      TEXT,
    actor                TEXT NOT NULL,
    version              INTEGER NOT NULL DEFAULT 1,
    document             TEXT NOT NULL DEFAULT '{}',
    state                TEXT NOT NULL DEFAULT '{}',
    created_at           TEXT NOT NULL,
    updated_at           TEXT NOT NULL
);
CREATE INDEX reality_scene_updated ON reality_scene (updated_at);

CREATE TABLE reality_version (
    id                   TEXT PRIMARY KEY,
    scene_id             TEXT NOT NULL REFERENCES reality_scene (id) ON DELETE CASCADE,
    scene_version        INTEGER NOT NULL,
    digest               TEXT NOT NULL,
    actor                TEXT NOT NULL,
    reason               TEXT NOT NULL,
    changes              TEXT NOT NULL DEFAULT '{}',
    document             TEXT NOT NULL DEFAULT '{}',
    created_at           TEXT NOT NULL,
    UNIQUE (scene_id, scene_version)
);
CREATE INDEX reality_version_scene ON reality_version (scene_id, scene_version);
