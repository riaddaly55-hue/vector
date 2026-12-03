"""Append-only, hash-chained audit log stored in its own SQLite file.

Each record's hash covers its content and the previous record's hash, so any edit,
deletion or reordering is detectable by ``verify()``. SQLite triggers additionally
reject UPDATE and DELETE through normal connections.
"""

from __future__ import annotations

import hashlib
import json
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from vector.kernel.redaction import redact
from vector.kernel.storage import connect

GENESIS = "0" * 64

_SCHEMA = """
CREATE TABLE IF NOT EXISTS audit_event (
    seq        INTEGER PRIMARY KEY AUTOINCREMENT,
    ts         TEXT NOT NULL,
    actor      TEXT NOT NULL,
    action     TEXT NOT NULL,
    outcome    TEXT NOT NULL,
    payload    TEXT NOT NULL,
    prev_hash  TEXT NOT NULL,
    hash       TEXT NOT NULL UNIQUE
);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_event
BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_event
BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;
"""


@dataclass(frozen=True)
class AuditRecord:
    seq: int
    ts: str
    actor: str
    action: str
    outcome: str
    payload: dict[str, Any]
    prev_hash: str
    hash: str


@dataclass(frozen=True)
class AuditVerification:
    ok: bool
    records: int
    first_invalid_seq: int | None = None
    detail: str = ""


def _digest(prev_hash: str, ts: str, actor: str, action: str, outcome: str, payload: str) -> str:
    material = json.dumps(
        [prev_hash, ts, actor, action, outcome, payload], separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(material.encode()).hexdigest()


class AuditLog:
    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = connect(path)
        self._conn.executescript(_SCHEMA)
        self._conn.commit()

    def append(
        self, actor: str, action: str, outcome: str, payload: dict[str, Any] | None = None
    ) -> AuditRecord:
        body = json.dumps(redact(payload or {}), sort_keys=True, ensure_ascii=False, default=str)
        ts = datetime.now(UTC).isoformat()
        with self._lock:
            row = self._conn.execute(
                "SELECT hash FROM audit_event ORDER BY seq DESC LIMIT 1"
            ).fetchone()
            prev = row["hash"] if row else GENESIS
            digest = _digest(prev, ts, actor, action, outcome, body)
            cur = self._conn.execute(
                "INSERT INTO audit_event (ts, actor, action, outcome, payload, prev_hash, hash)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (ts, actor, action, outcome, body, prev, digest),
            )
            self._conn.commit()
            seq = int(cur.lastrowid or 0)
        return AuditRecord(seq, ts, actor, action, outcome, json.loads(body), prev, digest)

    def recent(self, limit: int = 50) -> list[AuditRecord]:
        limit = max(1, min(limit, 500))
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM audit_event ORDER BY seq DESC LIMIT ?", (limit,)
            ).fetchall()
        return [
            AuditRecord(
                r["seq"],
                r["ts"],
                r["actor"],
                r["action"],
                r["outcome"],
                json.loads(r["payload"]),
                r["prev_hash"],
                r["hash"],
            )
            for r in rows
        ]

    def verify(self) -> AuditVerification:
        prev = GENESIS
        count = 0
        last_seq = 0
        with self._lock:
            rows = self._conn.execute("SELECT * FROM audit_event ORDER BY seq ASC").fetchall()
        for r in rows:
            count += 1
            if r["seq"] != last_seq + 1:
                return AuditVerification(False, count, r["seq"], "sequence gap (record removed)")
            last_seq = r["seq"]
            if r["prev_hash"] != prev:
                return AuditVerification(False, count, r["seq"], "broken chain link")
            expected = _digest(
                r["prev_hash"], r["ts"], r["actor"], r["action"], r["outcome"], r["payload"]
            )
            if expected != r["hash"]:
                return AuditVerification(False, count, r["seq"], "content hash mismatch")
            prev = r["hash"]
        return AuditVerification(True, count)

    def close(self) -> None:
        with self._lock:
            self._conn.close()
