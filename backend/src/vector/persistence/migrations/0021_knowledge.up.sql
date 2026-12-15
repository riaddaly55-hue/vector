-- Knowledge graph v0 (ADR-0032): a derived projection of stored records, never a source of truth.
--
-- knowledge_node: one row per entity. Per-record nodes (research, source, evidence, claim,
-- contradiction, hypothesis) carry origin = the research they were projected from and are
-- replaced on every sync of that research. Shared nodes (work, concept) have origin NULL; they
-- link records across researches and are removed when no edge refers to them any more.
-- id is derived from (kind, key), so a sync is idempotent.
CREATE TABLE knowledge_node (
    id          TEXT PRIMARY KEY,
    kind        TEXT NOT NULL,
    key         TEXT NOT NULL,
    label       TEXT NOT NULL,
    origin      TEXT,
    project_id  TEXT,
    record_ref  TEXT,
    props       TEXT NOT NULL DEFAULT '{}',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE UNIQUE INDEX knowledge_node_kind_key ON knowledge_node (kind, key);
CREATE INDEX knowledge_node_origin ON knowledge_node (origin);
CREATE INDEX knowledge_node_label ON knowledge_node (label);

-- knowledge_edge: a typed, directed relation stated by a record (origin = the research whose
-- records state it) with the rule that produced it (basis).
CREATE TABLE knowledge_edge (
    id          TEXT PRIMARY KEY,
    src         TEXT NOT NULL REFERENCES knowledge_node (id) ON DELETE CASCADE,
    dst         TEXT NOT NULL REFERENCES knowledge_node (id) ON DELETE CASCADE,
    kind        TEXT NOT NULL,
    origin      TEXT NOT NULL,
    basis       TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
CREATE INDEX knowledge_edge_src ON knowledge_edge (src);
CREATE INDEX knowledge_edge_dst ON knowledge_edge (dst);
CREATE INDEX knowledge_edge_origin ON knowledge_edge (origin);
