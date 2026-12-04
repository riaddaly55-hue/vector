"""Durable approval storage.

Approvals live in the Guardian's own SQLite file (next to the hash-chained audit log, in a
separate, mutable table). Every state change is written through before it takes effect in
memory, so a restart keeps pending and approved-but-unused approvals with their original
expiry. The audit chain remains the tamper-evident record of who decided what; this table
holds only current state.

An approval stores the action request (tool, capabilities, scopes, risk, summary, taint) and
its fingerprint. Requests never contain secrets: tool arguments are represented by a digest.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from vector.kernel.storage import connect

_SCHEMA = """
CREATE TABLE IF NOT EXISTS guardian_approval (
    id          TEXT PRIMARY KEY,
    actor       TEXT NOT NULL,
    request     TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    reason      TEXT NOT NULL,
    created_at  REAL NOT NULL,
    expires_at  REAL NOT NULL,
    status      TEXT NOT NULL,
    decided_by  TEXT,
    meta        TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS guardian_approval_status ON guardian_approval (status);
"""


class ApprovalStore:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = connect(path)
        self._conn.executescript(_SCHEMA)
        self._conn.commit()

    def save(self, row: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO guardian_approval (id, actor, request, fingerprint, reason,"
                " created_at, expires_at, status, decided_by, meta)"
                " VALUES (:id, :actor, :request, :fingerprint, :reason, :created_at,"
                " :expires_at, :status, :decided_by, :meta)"
                " ON CONFLICT(id) DO UPDATE SET status=excluded.status,"
                " decided_by=excluded.decided_by, meta=excluded.meta",
                {
                    **row,
                    "request": json.dumps(row["request"], sort_keys=True),
                    "meta": json.dumps(row.get("meta") or {}, sort_keys=True),
                },
            )
            self._conn.commit()

    def load(self, statuses: tuple[str, ...]) -> list[dict[str, Any]]:
        marks = ",".join("?" for _ in statuses)
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM guardian_approval WHERE status IN ({marks})"  # noqa: S608
                " ORDER BY created_at",
                statuses,
            ).fetchall()
        return [
            {**dict(r), "request": json.loads(r["request"]), "meta": json.loads(r["meta"])}
            for r in rows
        ]

    def get(self, approval_id: str) -> dict[str, Any] | None:
        with self._lock:
            r = self._conn.execute(
                "SELECT * FROM guardian_approval WHERE id = ?", (approval_id,)
            ).fetchone()
        if r is None:
            return None
        return {**dict(r), "request": json.loads(r["request"]), "meta": json.loads(r["meta"])}

    def close(self) -> None:
        with self._lock:
            self._conn.close()
