-- Day 15: Engineering Intelligence Engine v0.
--
-- engineering_analysis: one row per analysis, with the full analysis record as JSON in
-- "record" (problem specification, stages, requirements, missing information, conditions,
-- model, candidates, computations with their ids, results with their basis, evaluation,
-- comparison, verification, assessment, uncertainties, limitations). The computations it used
-- are rows of scientific_computation; their ids are in the record. The columns hold what is
-- queried.

CREATE TABLE engineering_analysis (
    id                   TEXT PRIMARY KEY,
    name                 TEXT NOT NULL,
    domain               TEXT NOT NULL,
    status               TEXT NOT NULL,
    verification_status  TEXT NOT NULL,
    problem_digest       TEXT NOT NULL,
    execution_id         TEXT,
    actor                TEXT NOT NULL,
    research_id          TEXT REFERENCES research_project (id) ON DELETE SET NULL,
    record               TEXT NOT NULL DEFAULT '{}',
    created_at           TEXT NOT NULL
);
CREATE INDEX engineering_analysis_research ON engineering_analysis (research_id);
CREATE INDEX engineering_analysis_created ON engineering_analysis (created_at);
