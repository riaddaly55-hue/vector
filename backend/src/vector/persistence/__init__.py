"""Relational persistence: ports, the SQLite adapter, migrations and services (ADR-0015)."""

from vector.persistence.errors import (
    ConflictError,
    DatabaseCorruptError,
    MigrationError,
    NotFoundError,
    PersistenceError,
    SchemaVersionError,
)
from vector.persistence.service import ConversationService
from vector.persistence.sqlite import Database, IntegrityReport

DB_FILENAME = "vector.db"

__all__ = [
    "DB_FILENAME",
    "ConflictError",
    "ConversationService",
    "Database",
    "DatabaseCorruptError",
    "IntegrityReport",
    "MigrationError",
    "NotFoundError",
    "PersistenceError",
    "SchemaVersionError",
]
