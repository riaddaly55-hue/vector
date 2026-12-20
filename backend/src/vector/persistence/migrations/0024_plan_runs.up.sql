-- Core plan runs (docs/core.md, "Model-planned engine missions"): one row per model-planned
-- engine mission the Core executed, so a plan survives a restart and can resume from the step
-- that waited for the owner's approval without re-running the steps that completed.
--
-- data: the plan report as JSON (plan, planned_by, model calls, step runs, step outputs, checks,
-- verdict). paused_execution_id: the tool execution held for approval while status is
-- awaiting_approval. status: running | awaiting_approval | interrupted | completed | failed |
-- refused.
CREATE TABLE core_plan_run (
    id                   TEXT PRIMARY KEY,
    conversation_id      TEXT NOT NULL,
    task_id              TEXT NOT NULL,
    request_id           TEXT NOT NULL,
    objective            TEXT NOT NULL,
    status               TEXT NOT NULL,
    paused_execution_id  TEXT,
    data                 TEXT NOT NULL DEFAULT '{}',
    created_at           TEXT NOT NULL,
    updated_at           TEXT NOT NULL
);
CREATE INDEX core_plan_run_updated ON core_plan_run (updated_at);
CREATE INDEX core_plan_run_paused ON core_plan_run (paused_execution_id);
