-- Long projects (Directive #4, capability 15): the plan of a project.
--
-- project_plan: one row per project that has a plan; "state" holds the JSON record (tasks,
-- milestones, decisions, log). It goes with its project.

CREATE TABLE project_plan (
    project_id           TEXT PRIMARY KEY REFERENCES project (id) ON DELETE CASCADE,
    actor                TEXT NOT NULL,
    state                TEXT NOT NULL,
    updated_at           TEXT NOT NULL,
    version              INTEGER NOT NULL DEFAULT 1
);
