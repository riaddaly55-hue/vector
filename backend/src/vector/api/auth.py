"""Local API token: generated once, stored 0600 in the data directory.

The token is shown to the user as a URL fragment (``#token=...``), which browsers
never send to servers or write to access logs.
"""

from __future__ import annotations

import hmac
import os
import secrets
import stat
from pathlib import Path

TOKEN_FILE = "api_token"  # noqa: S105 - a file name, not a secret


def token_path(data_dir: Path) -> Path:
    return data_dir / TOKEN_FILE


def load_or_create_token(data_dir: Path) -> str:
    path = token_path(data_dir)
    if path.exists():
        token = path.read_text(encoding="utf-8").strip()
        if len(token) >= 32:
            return token
        path.unlink()  # corrupt/short token: regenerate
    data_dir.mkdir(parents=True, exist_ok=True)
    token = secrets.token_urlsafe(32)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(token)
    return token


def token_file_is_private(data_dir: Path) -> bool:
    path = token_path(data_dir)
    if not path.exists():
        return False
    mode = stat.S_IMODE(path.stat().st_mode)
    return mode & 0o077 == 0


def tokens_match(supplied: str | None, expected: str) -> bool:
    if not supplied:
        return False
    return hmac.compare_digest(supplied.encode(), expected.encode())
