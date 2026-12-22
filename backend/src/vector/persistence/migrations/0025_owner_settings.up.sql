-- Owner personality and behaviour settings (SUPERVISOR DIRECTIVE #7, vector.core.persona): one
-- row per installation (key 'owner'); data is the OwnerSettings JSON. Read by every model
-- prompt (Core chat, planner, agents, Missions planner); the safety boundary is not stored here.
CREATE TABLE owner_setting (
    key         TEXT PRIMARY KEY,
    data        TEXT NOT NULL DEFAULT '{}',
    updated_at  TEXT NOT NULL
);
