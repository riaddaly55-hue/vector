"""Persistence errors. The API maps them to HTTP statuses; the CLI to exit codes."""

from __future__ import annotations

from vector.kernel.errors import VectorError


class PersistenceError(VectorError):
    """Root of storage errors."""


class NotFoundError(PersistenceError):
    """The requested record does not exist."""


class ConflictError(PersistenceError):
    """Optimistic-concurrency check failed: the record changed since it was read."""


class MigrationError(PersistenceError):
    """A migration is missing, was edited after being applied, or failed to apply."""


class SchemaVersionError(PersistenceError):
    """The database was written by a newer V.E.C.T.O.R. than this one."""


class DatabaseCorruptError(PersistenceError):
    """SQLite reported the file as damaged; restore from a backup."""
