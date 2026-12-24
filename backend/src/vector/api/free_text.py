"""The safety boundary for tool arguments: numbers with some names and questions between them.

The boundary's patterns take quadratic time on long text, so text no tool needs is refused before
it is read. Nothing is skipped: what is accepted is checked in full, names also with their
underscores read as spaces (``build_a_...``), beside the event loop."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import HTTPException

from vector.api.safety_gate import _texts, guard
from vector.core import safety

EACH, TOGETHER, COUNT = 8_000, 16_000, 2_000  # characters; texts


def _crossing(texts: list[str]) -> str | None:
    for text in texts:
        for t in {text, text.replace("_", " ")}:
            if t and safety.boundary(t):
                return t
    return None


async def guard_arguments(c: Any, arguments: Any, action: str) -> None:
    texts = _texts(arguments, [])
    if len(texts) > COUNT or any(len(t) > EACH for t in texts) or sum(map(len, texts)) > TOGETHER:
        raise HTTPException(
            status_code=413,
            detail={
                "code": "too_long",
                "message": f"at most {EACH} characters in one text, {TOGETHER} together and "
                f"{COUNT} texts",
            },
        )
    if (text := await asyncio.to_thread(_crossing, texts)) is not None:
        guard(c, text, action)  # refuses and writes the audit entry
