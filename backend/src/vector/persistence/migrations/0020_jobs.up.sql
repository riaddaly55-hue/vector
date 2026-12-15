-- Durable job queue (local SQLite adapter of the JobQueue port, ADR-0003 / ADR-0031).
--
-- job: one row per unit of background work. A worker claims a queued job by taking a lease
-- (lease_owner, lease_until) in the same IMMEDIATE transaction that moves it to "running", so two
-- workers can never run the same job. A job whose lease expired, or whose owner is a process
-- that no longer exists, is recovered on start-up: retried if its kind is safe to re-run, else
-- marked "interrupted". dedup_key prevents two active jobs for the same thing (e.g. one run of a
-- mission at a time).
CREATE TABLE job (
    id              TEXT PRIMARY KEY,
    kind            TEXT NOT NULL,
    payload         TEXT NOT NULL DEFAULT '{}',
    status          TEXT NOT NULL,
    priority        INTEGER NOT NULL DEFAULT 0,
    attempts        INTEGER NOT NULL DEFAULT 0,
    max_attempts    INTEGER NOT NULL DEFAULT 1,
    dedup_key       TEXT,
    run_after       TEXT NOT NULL,
    lease_owner     TEXT,
    lease_until     TEXT,
    result          TEXT NOT NULL DEFAULT '{}',
    error           TEXT NOT NULL DEFAULT '{}',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    started_at      TEXT,
    finished_at     TEXT
);
CREATE INDEX job_ready ON job (status, priority DESC, run_after, created_at);
CREATE INDEX job_kind ON job (kind, status);
CREATE UNIQUE INDEX job_active_dedup ON job (dedup_key)
    WHERE dedup_key IS NOT NULL AND status IN ('queued', 'running');
