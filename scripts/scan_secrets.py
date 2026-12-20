#!/usr/bin/env python3
"""Fail if tracked files contain likely credentials. Runs in CI and pre-commit.

Usage: python3 scripts/scan_secrets.py [files...]   (defaults to `git ls-files`)
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

PATTERNS = {
    "anthropic": re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}"),
    "openai": re.compile(r"sk-(?:proj-)?[A-Za-z0-9]{32,}"),
    "github": re.compile(r"gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{50,}"),
    "aws": re.compile(r"AKIA[0-9A-Z]{16}"),
    "google": re.compile(r"AIza[0-9A-Za-z_\-]{35}"),
    # Newer Google AI Studio keys and Google OAuth access tokens.
    "google_token": re.compile(r"\b(?:AQ\.[A-Za-z0-9_\-]{30,}|ya29\.[A-Za-z0-9_\-]{20,})"),
    "private_key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
}
# Test fixtures intentionally contain fake secret-shaped strings.
ALLOW_PATHS = ("backend/tests/", "scripts/scan_secrets.py")
SKIP_SUFFIXES = (".png", ".jpg", ".pdf", ".ico", ".woff", ".woff2", ".lock", ".yaml.lock")


def main(argv: list[str]) -> int:
    files = argv or subprocess.run(  # noqa: S603
        ["git", "ls-files"], capture_output=True, text=True, check=True  # noqa: S607
    ).stdout.split()
    hits = []
    for name in files:
        if name.startswith(ALLOW_PATHS) or name.endswith(SKIP_SUFFIXES):
            continue
        path = Path(name)
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for kind, pattern in PATTERNS.items():
            for match in pattern.finditer(text):
                line = text.count("\n", 0, match.start()) + 1
                hits.append(f"{name}:{line}: possible {kind} secret")
    for hit in hits:
        print(hit)
    print(f"secret scan: {len(files)} files, {len(hits)} findings")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
