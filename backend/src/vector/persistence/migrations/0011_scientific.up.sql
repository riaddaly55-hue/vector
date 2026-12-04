-- Day 13: Scientific Computing Engine v0.
--
-- scientific_computation: one row per computation (completed, failed, timed out, cancelled),
-- with the full computation record as JSON in "record" (input, normalised representation,
-- parameters, assumptions, units, output, method, precision, convergence, verification,
-- warnings, errors, duration, library versions, isolation report, reproducibility metadata).
-- "context" holds how the computation is used (for example by a research project: its
-- purpose and which evidence its inputs came from). The columns hold what is queried.

CREATE TABLE scientific_computation (
    id                   TEXT PRIMARY KEY,
    operation            TEXT NOT NULL,
    status               TEXT NOT NULL,
    verification_status  TEXT NOT NULL,
    request_digest       TEXT NOT NULL,
    execution_id         TEXT,
    actor                TEXT NOT NULL,
    research_id          TEXT REFERENCES research_project (id) ON DELETE SET NULL,
    record               TEXT NOT NULL DEFAULT '{}',
    context              TEXT NOT NULL DEFAULT '{}',
    created_at           TEXT NOT NULL
);
CREATE INDEX scientific_computation_execution ON scientific_computation (execution_id);
CREATE INDEX scientific_computation_research ON scientific_computation (research_id);
CREATE INDEX scientific_computation_operation ON scientific_computation (operation, created_at);
