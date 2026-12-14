"""Core ↔ Mission Engine: the port the Core uses to launch a mission from a message.

A mission is launched only when the user asks for one explicitly ("mission: …", "run a mission
to …", "مهمة: …"); an ordinary request never turns into multi-step execution by itself. The Core
reads the request with rules, hands the objective to the injected :class:`MissionPort` (the API
wires it to the mission service, so every step goes through the tool service and Guardian), and
replies with the compiled steps. The mission then runs in the background; the Core never claims
it finished.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Protocol

_TRIGGERS = re.compile(
    r"^\s*(?:"
    r"(?:vector[,:]?\s+)?(?:mission\s*:|(?:please\s+)?(?:run|start|launch|execute)\s+(?:a\s+|the\s+)?"
    r"mission(?:\s+(?:to|for|on))?\s*:?)"
    r"|(?:مهمة\s*:|(?:نفذ|نفّذ|ابدأ|شغل|شغّل)\s+مهمة\s*:?)"
    r")\s*",
    re.IGNORECASE,
)


def read_intent(text: str) -> str | None:
    """The mission objective when the message explicitly asks for a mission, else None."""
    m = _TRIGGERS.match(text)
    if not m:
        return None
    objective = text[m.end() :].strip()
    return objective or None


@dataclass
class MissionLaunch:
    status: str  # started | planning | needs_input | refused
    mission_id: str | None = None
    plan_id: str | None = None  # "planning": the Planning agent is preparing a validated plan
    title: str = ""
    template: str = ""
    steps: list[dict[str, Any]] = field(default_factory=list)
    digest: str = ""
    missing: list[str] = field(default_factory=list)
    question: str = ""
    error: dict[str, Any] = field(default_factory=dict)


class MissionPort(Protocol):
    async def launch(self, objective: str, *, conversation_id: str) -> MissionLaunch: ...
