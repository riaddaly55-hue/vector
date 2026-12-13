"""Core ↔ Reality Engine: the port the Core uses to turn a modelling request into a scene.

The Core recognises and parses the request deterministically (``vector.reality.request``: no
model, no executed text). When every critical value is present it asks the injected
:class:`ModelingPort` to create the scene. The API wires the port to the tool service, so
Guardian decides the ``reality.create`` call (capability ``reality.modeling``) and audits it;
the Core never imports Guardian or the tool service.

Missing critical values (tooth counts, module) are asked for; the pending parse is stored in
the clarification message's metadata and merged with the user's next message.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from vector.reality import request as RQ

PENDING_CODE = "reality_needs_input"


@dataclass
class ModelingResult:
    """What the port reports back. ``status`` is the tool execution status."""

    status: str  # the tool execution status: completed | refused | awaiting_approval | failed ...
    scene_id: str | None = None
    overview: dict[str, Any] = field(default_factory=dict)
    explanation: dict[str, str] = field(default_factory=dict)
    execution_id: str | None = None
    error: dict[str, Any] = field(default_factory=dict)


class ModelingPort(Protocol):
    async def create(
        self, request: dict[str, Any], *, actor: str, conversation_id: str, task_id: str
    ) -> ModelingResult: ...


@dataclass
class Intent:
    """The deterministic reading of one message."""

    parsed: RQ.Parsed
    merged: bool  # completed a pending request from an earlier clarification
    missing: list[str]


def question(parsed: RQ.Parsed, lang: str) -> str:
    return RQ.question(parsed, lang)


def read(text: str, pending: dict[str, Any] | None) -> Intent | None:
    """A modelling intent for this message, or None when it is not one.

    A pending request is continued unless the message is itself a new modelling request.
    """
    if RQ.is_modeling_request(text):
        p = RQ.parse(text)
        return Intent(p, False, p.missing())
    if pending is not None:
        try:
            p = RQ.merge(RQ.Parsed.from_dict(pending), text)
        except (TypeError, ValueError, KeyError):
            return None
        if p.as_dict() == RQ.Parsed.from_dict(pending).as_dict():
            return None  # the answer added nothing: treat it as an ordinary message
        return Intent(p, True, p.missing())
    return None
