#!/usr/bin/env python3
"""PreToolUse hook for Bash: block destructive or secret-leaking commands.

Exit 2 blocks the command and shows the reason to Claude. Anything else is allowed.
Kept deliberately small: it blocks only clear cases, never ordinary work.
"""

from __future__ import annotations

import json
import re
import sys

RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bgit\s+push\b[^\n;&|]*\s(--force\b|-f\b|--force-with-lease\b|\+\S)"),
     "force push is not allowed; push normally or ask the owner"),
    (re.compile(r"\bgit\s+push\b[^\n;&|]*[\s:]main(\s|$)"),
     "pushing to main is not allowed; open a pull request from a claude/* branch"),
    (re.compile(r"\bgit\s+reset\s+--hard\b"),
     "git reset --hard can destroy work; use git stash or a new branch"),
    (re.compile(r"\bgit\s+clean\b[^\n;&|]*-[a-zA-Z]*x"),
     "git clean -x would delete ignored files such as .env and local data"),
    (re.compile(r"\brm\s+-[a-zA-Z]*[rR][a-zA-Z]*\s+(-[a-zA-Z]+\s+)*(/|~|\$HOME|\.|\*|\./?\*?)(\s|$)"),
     "recursive delete of /, ~, the repository root or * is not allowed"),
    (re.compile(r"\bgit\s+add\b[^\n;&|]*(^|\s)(\S*/)?\.env(\s|$)"),
     ".env holds secrets and must never be committed"),
    (re.compile(r"\b(cat|less|more|head|tail|bat)\s+(\S*/)?\.env(\s|$)"),
     "do not print .env; it holds secrets"),
    (re.compile(r"\bprintenv\b|\benv\s*($|\||;|&)|\becho\s+[^\n]*\$\{?[A-Z_]*(KEY|TOKEN|SECRET|PASSWORD)"),
     "do not print environment secrets"),
]


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        return 0
    command = str((data.get("tool_input") or {}).get("command", ""))
    for pattern, reason in RULES:
        if pattern.search(command):
            print(f"Blocked by .claude/hooks/guard_bash.py: {reason}", file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
