"""The project's safety boundary at the HTTP entry points that take free text outside Core chat
and the Missions service (agent runs, concepts, design, engineering intake): a request that
crosses it is refused with HTTP 422 ``safety_boundary`` and audited; nothing runs."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException

from vector.core import safety as SAFETY


def _texts(value: Any, out: list[str]) -> list[str]:
    if isinstance(value, str):
        out.append(value)
    elif isinstance(value, dict):
        for v in value.values():
            _texts(v, out)
    elif isinstance(value, list | tuple):
        for v in value:
            _texts(v, out)
    return out


def guard(c: Any, payload: Any, action: str) -> None:
    """Refuse (422) when any text in ``payload`` crosses the safety boundary."""
    texts = _texts(payload, [])
    for text in texts:
        if crossed := SAFETY.boundary(text):
            c.guardian.audit.append("user:owner", action, "refused", {"reason": crossed})
            raise HTTPException(
                status_code=422,
                detail={"code": "safety_boundary", "message": SAFETY.refusal(text)},
            )
