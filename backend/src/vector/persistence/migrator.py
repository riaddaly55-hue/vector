"""Versioned, checksummed SQL migrations with up and down scripts.

Migrations are ``migrations/NNNN_<name>.up.sql`` and ``.down.sql`` files written in the
portable SQL subset described in ADR-0015, so the same files run on SQLite and PostgreSQL.
Each migration applies inside one transaction together with its ``schema_migrations`` row,
so a failure leaves the database at the previous version. An applied migration whose file
later changes is reported as a ``MigrationError`` rather than silently skipped.
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib import resources

from vector.persistence.errors import MigrationError, SchemaVersionError

_FILE = re.compile(r"^(\d{4})_([a-z0-9_]+)\.(up|down)\.sql$")

_LEDGER = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version    INTEGER PRIMARY KEY,
    name       TEXT NOT NULL,
    checksum   TEXT NOT NULL,
    applied_at TEXT NOT NULL
)
"""


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    up: str
    down: str

    @property
    def checksum(self) -> str:
        return hashlib.sha256(self.up.encode()).hexdigest()


@dataclass(frozen=True)
class MigrationStatus:
    current: int
    latest: int
    applied: tuple[int, ...]
    pending: tuple[int, ...]

    @property
    def up_to_date(self) -> bool:
        return not self.pending and self.current == self.latest


def discover(package: str = "vector.persistence.migrations") -> list[Migration]:
    found: dict[int, dict[str, str]] = {}
    for entry in resources.files(package).iterdir():
        match = _FILE.match(entry.name)
        if not match:
            continue
        version, name, direction = int(match[1]), match[2], match[3]
        slot = found.setdefault(version, {"name": name})
        if slot["name"] != name:
            raise MigrationError(f"migration {version:04d} has two names")
        slot[direction] = entry.read_text(encoding="utf-8")
    migrations = []
    for expected, version in enumerate(sorted(found), start=1):
        slot = found[version]
        if version != expected:
            raise MigrationError(f"migration numbering gap before {version:04d}")
        if "up" not in slot or "down" not in slot:
            raise MigrationError(f"migration {version:04d} needs both up and down scripts")
        migrations.append(Migration(version, slot["name"], slot["up"], slot["down"]))
    return migrations


def split_statements(script: str) -> list[str]:
    """Split a script into statements using SQLite's own completeness check."""
    statements: list[str] = []
    buffer = ""
    for line in script.splitlines(keepends=True):
        buffer += line
        if sqlite3.complete_statement(buffer):
            text = buffer.strip()
            if _strip_comments(text):
                statements.append(text)
            buffer = ""
    if _strip_comments(buffer):
        raise MigrationError("migration ends with an incomplete statement")
    return statements


def _strip_comments(text: str) -> str:
    return "\n".join(line for line in text.splitlines() if not line.strip().startswith("--")).strip(
        " \n;"
    )


class Migrator:
    def __init__(self, conn: sqlite3.Connection, migrations: list[Migration] | None = None):
        if conn.isolation_level is not None:
            raise MigrationError("migrator needs an autocommit connection (isolation_level=None)")
        self._conn = conn
        self.migrations = migrations if migrations is not None else discover()
        self._conn.execute(_LEDGER)

    @property
    def latest(self) -> int:
        return self.migrations[-1].version if self.migrations else 0

    def _applied(self) -> dict[int, str]:
        rows = self._conn.execute("SELECT version, checksum FROM schema_migrations").fetchall()
        return {int(r[0]): str(r[1]) for r in rows}

    def status(self) -> MigrationStatus:
        applied = self._applied()
        known = {m.version: m for m in self.migrations}
        unknown = sorted(v for v in applied if v not in known)
        if unknown:
            raise SchemaVersionError(
                f"database is at schema {max(applied)} but this build knows only up to "
                f"{self.latest}; upgrade V.E.C.T.O.R. or restore an older backup"
            )
        for version, checksum in applied.items():
            if known[version].checksum != checksum:
                raise MigrationError(
                    f"migration {version:04d}_{known[version].name} changed after it was applied"
                )
        current = max(applied, default=0)
        pending = tuple(m.version for m in self.migrations if m.version not in applied)
        return MigrationStatus(current, self.latest, tuple(sorted(applied)), pending)

    def migrate(self, target: int | None = None) -> list[tuple[str, int]]:
        """Move to ``target`` (default: latest). Returns the steps taken, in order."""
        status = self.status()
        target = self.latest if target is None else target
        if not 0 <= target <= self.latest:
            raise MigrationError(f"target {target} outside 0..{self.latest}")
        steps: list[tuple[str, int]] = []
        for m in self.migrations:
            if m.version <= target and m.version in status.pending:
                self._run(m, "up")
                steps.append(("up", m.version))
        for m in reversed(self.migrations):
            if m.version > target and m.version in status.applied:
                self._run(m, "down")
                steps.append(("down", m.version))
        return steps

    def _run(self, m: Migration, direction: str) -> None:
        script = m.up if direction == "up" else m.down
        conn = self._conn
        conn.execute("BEGIN IMMEDIATE")
        try:
            for statement in split_statements(script):
                conn.execute(statement)
            if direction == "up":
                conn.execute(
                    "INSERT INTO schema_migrations (version, name, checksum, applied_at)"
                    " VALUES (?, ?, ?, ?)",
                    (m.version, m.name, m.checksum, datetime.now(UTC).isoformat()),
                )
            else:
                conn.execute("DELETE FROM schema_migrations WHERE version = ?", (m.version,))
            violations = conn.execute("PRAGMA foreign_key_check").fetchall()
            if violations:
                raise MigrationError(f"foreign key violations after migration: {len(violations)}")
            conn.execute("COMMIT")
        except Exception as exc:
            conn.execute("ROLLBACK")
            if isinstance(exc, MigrationError):
                raise
            raise MigrationError(
                f"migration {m.version:04d}_{m.name} ({direction}) failed: {exc}"
            ) from exc
