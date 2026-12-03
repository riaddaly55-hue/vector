-- 0002 usage ledger: one row per model request, whatever its outcome.
-- Token counts are what the provider reported (NULL when it reported nothing); cost is kept
-- separate, as a decimal string, and only when a configured price exists (else 'unknown').
CREATE TABLE usage_record (
    id                 TEXT PRIMARY KEY,
    provider           TEXT NOT NULL,
    model              TEXT NOT NULL,
    operation          TEXT NOT NULL CHECK (operation IN ('generate', 'stream')),
    status             TEXT NOT NULL CHECK (status IN ('ok', 'error', 'cancelled')),
    error_kind         TEXT,
    input_tokens       INTEGER CHECK (input_tokens IS NULL OR input_tokens >= 0),
    output_tokens      INTEGER CHECK (output_tokens IS NULL OR output_tokens >= 0),
    usage_source       TEXT NOT NULL CHECK (usage_source IN ('provider', 'none')),
    duration_ms        INTEGER NOT NULL CHECK (duration_ms >= 0),
    cost_status        TEXT NOT NULL CHECK (cost_status IN ('estimated', 'unknown')),
    cost_estimate_usd  TEXT,
    pricing_source     TEXT,
    provider_request_id TEXT,
    conversation_id    TEXT REFERENCES conversation (id) ON DELETE SET NULL,
    created_at         TEXT NOT NULL
);
CREATE INDEX ix_usage_created ON usage_record (created_at);
CREATE INDEX ix_usage_provider_model ON usage_record (provider, model);
