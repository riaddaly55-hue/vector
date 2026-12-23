-- Virtual laboratory (Directive #8): investigations and the source library.
--
-- lab_investigation: one row per investigation; "state" holds the JSON record (entries, runs,
-- sources, checks, measurements, failures). "version" guards against two writers.
-- lab_source: papers, books, data sheets, standards, data sets and notes the owner keeps.

CREATE TABLE lab_investigation (
    id                   TEXT PRIMARY KEY,
    title                TEXT NOT NULL,
    status               TEXT NOT NULL,
    stage                TEXT NOT NULL,
    actor                TEXT NOT NULL,
    state                TEXT NOT NULL,
    created_at           TEXT NOT NULL,
    updated_at           TEXT NOT NULL,
    version              INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX lab_investigation_updated ON lab_investigation (updated_at);

CREATE TABLE lab_source (
    id                   TEXT PRIMARY KEY,
    kind                 TEXT NOT NULL,
    title                TEXT NOT NULL,
    ref                  TEXT NOT NULL,
    actor                TEXT NOT NULL,
    read                 INTEGER NOT NULL DEFAULT 0,
    note                 TEXT NOT NULL DEFAULT '',
    created_at           TEXT NOT NULL
);
CREATE INDEX lab_source_kind ON lab_source (kind, created_at);
