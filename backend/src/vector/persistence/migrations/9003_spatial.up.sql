-- Spatial intelligence: AR anchors (WP-SPATIAL; placeholder number, renumbered on integration).
--
-- spatial_anchor: one row per named point or plane fixed in a reference frame (frame, e.g.
-- "target:desk-board", a calibration target's frame in metres). "state" holds the JSON
-- geometry: position, unit normal and extent for planes, one-sigma uncertainty, note, meta.
-- No image or pixel data is ever stored. "version" is the row version.

CREATE TABLE spatial_anchor (
    id                   TEXT PRIMARY KEY,
    name                 TEXT NOT NULL,
    kind                 TEXT NOT NULL,
    frame                TEXT NOT NULL,
    actor                TEXT NOT NULL,
    state                TEXT NOT NULL DEFAULT '{}',
    created_at           TEXT NOT NULL,
    updated_at           TEXT NOT NULL,
    version              INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX spatial_anchor_frame ON spatial_anchor (frame, created_at);
