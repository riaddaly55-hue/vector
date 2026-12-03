"""SQLite connection helper tuned for a low-RAM, single-user edge node."""

from __future__ import annotations

import sqlite3
from pathlib import Path


def connect(path: Path | str, *, readonly: bool = False) -> sqlite3.Connection:
    """Open a SQLite connection with WAL, foreign keys and a busy timeout.

    ``check_same_thread=False``: callers must serialise access (e.g. with a lock).
    """
    if readonly:
        uri = f"file:{Path(path).as_posix()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, check_same_thread=False, timeout=5.0)
    else:
        conn = sqlite3.connect(str(path), check_same_thread=False, timeout=5.0)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    # Keep the page cache small: ~2 MB per connection.
    conn.execute("PRAGMA cache_size=-2000")
    conn.row_factory = sqlite3.Row
    return conn
