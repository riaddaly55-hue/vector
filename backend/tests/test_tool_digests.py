"""A tool's stored definition is keyed by id and version. Changing a definition without bumping its
version makes the registry refuse to start on existing data ("was stored with a different
definition"), so every owner with a data directory would be locked out after an update. This test
keeps a committed fingerprint per id@version and fails when a definition changes in place.

After a deliberate change: bump the tool's version, then refresh the snapshot with
``UPDATE_TOOL_DIGESTS=1 uv run pytest tests/test_tool_digests.py``.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from vector.tools import builtin_tools
from vector.tools.home import home_tools
from vector.tools.spatial import spatial_tools

SNAPSHOT = Path(__file__).with_name("tool_digests.json")


def _all_tools() -> list[Any]:
    # every tool the app registers: the builtins plus the spatial and home tools (definitions
    # do not depend on the services the handlers close over)
    home: Any = None
    return [*builtin_tools(), *spatial_tools(None), *home_tools(home)]


def test_tool_definitions_change_only_with_a_new_version() -> None:
    current = {
        f"{t.definition.id}@{t.definition.version}": t.definition.digest() for t in _all_tools()
    }
    known: dict[str, str] = json.loads(SNAPSHOT.read_text()) if SNAPSHOT.exists() else {}
    if os.environ.get("UPDATE_TOOL_DIGESTS") == "1":
        changed = [k for k in current if k in known and known[k] != current[k]]
        assert not changed, f"changed in place, bump the version first: {changed}"
        SNAPSHOT.write_text(json.dumps({**known, **current}, indent=1, sort_keys=True) + "\n")
        return
    changed = sorted(k for k in current if k in known and known[k] != current[k])
    assert not changed, (
        f"tool definitions changed without a version bump: {changed}; existing data directories "
        "would refuse to start. Bump each tool's version, then refresh the snapshot "
        "(see this file's docstring)."
    )
    missing = sorted(set(current) - set(known))
    assert not missing, f"new tool versions not in the snapshot (refresh it): {missing}"
