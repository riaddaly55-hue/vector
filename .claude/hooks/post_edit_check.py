#!/usr/bin/env python3
"""PostToolUse hook for Edit/Write: fast checks on the one file that changed.

1. Secret scan (always): stops a key from ever reaching a commit.
2. Ruff lint for backend Python files, only if ruff is already installed (never installs).

Exit 2 shows the findings to Claude so it fixes them right away. The full gates still run
before commit (see the vector-gates skill); this only catches problems early and cheaply.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).resolve().parents[2])


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        return 0
    raw = str((data.get("tool_input") or {}).get("file_path", ""))
    if not raw:
        return 0
    path = Path(raw)
    if not path.is_absolute():
        path = ROOT / path
    try:
        rel = path.resolve().relative_to(ROOT.resolve())
    except ValueError:
        return 0  # outside the repository
    if not path.is_file():
        return 0

    problems: list[str] = []

    scan = subprocess.run(  # noqa: S603
        [sys.executable, str(ROOT / "scripts" / "scan_secrets.py"), str(rel)],
        cwd=ROOT, capture_output=True, text=True, timeout=20, check=False,
    )
    if scan.returncode != 0:
        problems.append("Possible secret written to a tracked file. Remove it and use .env or "
                        "the Guardian vault instead:\n" + scan.stdout.strip())

    if rel.suffix == ".py" and rel.parts[0] == "backend":
        ruff = shutil.which("ruff") or str(ROOT / "backend" / ".venv" / "bin" / "ruff")
        if Path(ruff).is_file():
            lint = subprocess.run(  # noqa: S603
                [ruff, "check", "--quiet", str(rel.relative_to("backend"))],
                cwd=ROOT / "backend", capture_output=True, text=True, timeout=30, check=False,
            )
            if lint.returncode != 0 and lint.stdout.strip():
                problems.append("ruff:\n" + lint.stdout.strip()[:2000])

    if problems:
        print("\n\n".join(problems), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
