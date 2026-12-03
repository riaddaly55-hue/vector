-- 0003 model routing: budget reservations (the spending ledger the router enforces before a
-- request) and the routing decision log (why a model was or was not chosen).
-- Money is stored as integer micro-USD (1 USD = 1000000) so sums are exact on every engine.
CREATE TABLE budget_reservation (
    id               TEXT PRIMARY KEY,
    decision_id      TEXT NOT NULL,
    provider         TEXT NOT NULL,
    model            TEXT NOT NULL,
    kind             TEXT NOT NULL CHECK (kind IN ('priced', 'unknown_price')),
    amount_micros    INTEGER CHECK (amount_micros IS NULL OR amount_micros >= 0),
    status           TEXT NOT NULL CHECK (status IN ('held', 'settled', 'released')),
    settled_micros   INTEGER CHECK (settled_micros IS NULL OR settled_micros >= 0),
    overage_micros   INTEGER NOT NULL DEFAULT 0 CHECK (overage_micros >= 0),
    settle_basis     TEXT,
    period_day       TEXT NOT NULL,
    period_month     TEXT NOT NULL,
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL
);
CREATE INDEX ix_budget_day ON budget_reservation (period_day, status);
CREATE INDEX ix_budget_month ON budget_reservation (period_month, status);

CREATE TABLE routing_decision (
    id                 TEXT PRIMARY KEY,
    created_at         TEXT NOT NULL,
    dry_run            INTEGER NOT NULL CHECK (dry_run IN (0, 1)),
    task_category      TEXT NOT NULL,
    status             TEXT NOT NULL,
    selected_provider  TEXT,
    selected_model     TEXT,
    reason             TEXT NOT NULL,
    outcome            TEXT NOT NULL,
    detail             TEXT NOT NULL
);
CREATE INDEX ix_routing_created ON routing_decision (created_at);
