-- Day 12: Research Engine v0 and trust gaps.
--
-- content_taint: untrusted material that entered a scope without a tool execution (text the
-- user quoted or pasted into an objective, uploaded documents). Tool proposals from a tainted
-- scope are tainted automatically, exactly like tool_taint.
--
-- research_*: research projects (bound to an optional project), immutable runs (a
-- continuation is a new run), per-stage outputs, sources with trust and provenance, extracted
-- documents, evidence, claims, contradictions, hypotheses, citations and reports. Rich
-- structures are JSON in "body"; the columns hold what is queried or constrained.

CREATE TABLE content_taint (
    scope       TEXT NOT NULL,
    ref         TEXT NOT NULL,
    kind        TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    PRIMARY KEY (scope, ref)
);

CREATE TABLE research_project (
    id          TEXT PRIMARY KEY,
    project_id  TEXT REFERENCES project (id) ON DELETE CASCADE,
    title       TEXT NOT NULL,
    question    TEXT NOT NULL,
    language    TEXT NOT NULL,
    privacy     TEXT NOT NULL,
    status      TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE INDEX research_project_project ON research_project (project_id);

CREATE TABLE research_run (
    id           TEXT PRIMARY KEY,
    research_id  TEXT NOT NULL REFERENCES research_project (id) ON DELETE CASCADE,
    seq          INTEGER NOT NULL,
    status       TEXT NOT NULL,
    mode         TEXT NOT NULL,
    spec         TEXT NOT NULL DEFAULT '{}',
    summary      TEXT NOT NULL DEFAULT '{}',
    error        TEXT NOT NULL DEFAULT '{}',
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL,
    finished_at  TEXT,
    UNIQUE (research_id, seq)
);
CREATE INDEX research_run_status ON research_run (status);

CREATE TABLE research_stage (
    run_id       TEXT NOT NULL REFERENCES research_run (id) ON DELETE CASCADE,
    stage        TEXT NOT NULL,
    seq          INTEGER NOT NULL,
    status       TEXT NOT NULL,
    output       TEXT NOT NULL DEFAULT '{}',
    started_at   TEXT NOT NULL,
    finished_at  TEXT,
    PRIMARY KEY (run_id, stage)
);

CREATE TABLE research_source (
    id              TEXT PRIMARY KEY,
    research_id     TEXT NOT NULL REFERENCES research_project (id) ON DELETE CASCADE,
    kind            TEXT NOT NULL,
    ref             TEXT NOT NULL,
    title           TEXT NOT NULL,
    provider        TEXT NOT NULL,
    status          TEXT NOT NULL,
    trust           TEXT NOT NULL,
    execution_id    TEXT,
    content_sha256  TEXT,
    retrieved_at    TEXT,
    body            TEXT NOT NULL DEFAULT '{}',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    UNIQUE (research_id, kind, ref)
);

CREATE TABLE research_document (
    source_id   TEXT PRIMARY KEY REFERENCES research_source (id) ON DELETE CASCADE,
    format      TEXT NOT NULL,
    status      TEXT NOT NULL,
    text        TEXT NOT NULL,
    body        TEXT NOT NULL DEFAULT '{}',
    created_at  TEXT NOT NULL
);

CREATE TABLE research_evidence (
    id                   TEXT PRIMARY KEY,
    research_id          TEXT NOT NULL REFERENCES research_project (id) ON DELETE CASCADE,
    run_id               TEXT NOT NULL REFERENCES research_run (id) ON DELETE CASCADE,
    source_id            TEXT NOT NULL REFERENCES research_source (id) ON DELETE CASCADE,
    evidence_type        TEXT NOT NULL,
    verification_status  TEXT NOT NULL,
    trust                TEXT NOT NULL,
    body                 TEXT NOT NULL DEFAULT '{}',
    created_at           TEXT NOT NULL,
    updated_at           TEXT NOT NULL
);
CREATE INDEX research_evidence_run ON research_evidence (run_id);

CREATE TABLE research_claim (
    id           TEXT PRIMARY KEY,
    research_id  TEXT NOT NULL REFERENCES research_project (id) ON DELETE CASCADE,
    run_id       TEXT NOT NULL REFERENCES research_run (id) ON DELETE CASCADE,
    status       TEXT NOT NULL,
    body         TEXT NOT NULL DEFAULT '{}',
    created_at   TEXT NOT NULL
);
CREATE INDEX research_claim_run ON research_claim (run_id);

CREATE TABLE research_contradiction (
    id           TEXT PRIMARY KEY,
    research_id  TEXT NOT NULL REFERENCES research_project (id) ON DELETE CASCADE,
    run_id       TEXT NOT NULL REFERENCES research_run (id) ON DELETE CASCADE,
    status       TEXT NOT NULL,
    body         TEXT NOT NULL DEFAULT '{}',
    created_at   TEXT NOT NULL
);
CREATE INDEX research_contradiction_run ON research_contradiction (run_id);

CREATE TABLE research_hypothesis (
    id           TEXT PRIMARY KEY,
    research_id  TEXT NOT NULL REFERENCES research_project (id) ON DELETE CASCADE,
    run_id       TEXT NOT NULL REFERENCES research_run (id) ON DELETE CASCADE,
    status       TEXT NOT NULL,
    body         TEXT NOT NULL DEFAULT '{}',
    created_at   TEXT NOT NULL
);
CREATE INDEX research_hypothesis_run ON research_hypothesis (run_id);

CREATE TABLE research_citation (
    id           TEXT PRIMARY KEY,
    research_id  TEXT NOT NULL REFERENCES research_project (id) ON DELETE CASCADE,
    source_id    TEXT NOT NULL REFERENCES research_source (id) ON DELETE CASCADE,
    label        TEXT NOT NULL,
    body         TEXT NOT NULL DEFAULT '{}',
    created_at   TEXT NOT NULL,
    UNIQUE (research_id, source_id)
);

CREATE TABLE research_report (
    run_id      TEXT PRIMARY KEY REFERENCES research_run (id) ON DELETE CASCADE,
    status      TEXT NOT NULL,
    body        TEXT NOT NULL DEFAULT '{}',
    markdown    TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
