"""The safety boundary for tool arguments: numbers with some names and questions between them.

The boundary's patterns take quadratic time on long text, so text no tool needs is refused before
it is read. Nothing is skipped: what is accepted is checked in full."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException

from vector.api.safety_gate import _texts, guard

EACH, TOGETHER = 8_000, 16_000  # characters


def guard_arguments(c: Any, arguments: Any, action: str) -> None:
    texts = _texts(arguments, [])
    if any(len(t) > EACH for t in texts) or sum(map(len, texts)) > TOGETHER:
        raise HTTPException(
            status_code=413,
            detail={
                "code": "too_long",
                "message": f"at most {EACH} characters in one text and {TOGETHER} together",
            },
        )
    guard(c, arguments, action)
