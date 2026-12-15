-- Smart home (docs/smart-home.md): device registry, state history, command log, automations.
-- 9001 is a placeholder number; the integrator renumbers it to follow the latest migration.
--
-- home_room / home_device: the registry. A device belongs to one adapter (simulator or
-- home_assistant) and is identified there by external_id. simulated = 1 marks virtual-home
-- devices. safety is 'low' or 'high' (never below the device class default).
CREATE TABLE home_room (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    created_at  TEXT NOT NULL
);

CREATE TABLE home_device (
    id            TEXT PRIMARY KEY,
    adapter       TEXT NOT NULL,
    external_id   TEXT NOT NULL,
    name          TEXT NOT NULL,
    room_id       TEXT REFERENCES home_room (id) ON DELETE SET NULL,
    device_class  TEXT NOT NULL,
    capabilities  TEXT NOT NULL DEFAULT '[]',
    safety        TEXT NOT NULL,
    simulated     INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);
CREATE UNIQUE INDEX home_device_adapter_external ON home_device (adapter, external_id);

-- home_state: append-only history of states read from devices (source: read, before, verify).
CREATE TABLE home_state (
    id           TEXT PRIMARY KEY,
    device_id    TEXT NOT NULL REFERENCES home_device (id) ON DELETE CASCADE,
    source       TEXT NOT NULL,
    state        TEXT NOT NULL,
    observed_at  TEXT NOT NULL
);
CREATE INDEX home_state_device ON home_state (device_id, observed_at);

-- home_command: every command that reached an adapter, with the tool execution that carried it
-- and the read-back verification (verified, unverified, failed).
CREATE TABLE home_command (
    id             TEXT PRIMARY KEY,
    device_id      TEXT NOT NULL REFERENCES home_device (id) ON DELETE CASCADE,
    execution_id   TEXT NOT NULL,
    actor          TEXT NOT NULL,
    command        TEXT NOT NULL,
    outcome        TEXT NOT NULL,
    detail         TEXT NOT NULL DEFAULT '{}',
    simulated      INTEGER NOT NULL DEFAULT 0,
    automation_id  TEXT,
    created_at     TEXT NOT NULL
);
CREATE INDEX home_command_device ON home_command (device_id, created_at);

-- home_automation: rules (trigger + actions). Stored only; there is no scheduler. Running one
-- proposes each action as a home.command that always needs the owner's approval.
CREATE TABLE home_automation (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    rule        TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
