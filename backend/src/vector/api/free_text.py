"""The safety boundary for tool arguments: numbers with some names and questions between them.

The boundary's patterns take quadratic time on long text, so text no tool needs is refused before
it is read. Nothing is skipped: what is accepted is checked in full, beside the event loop, and
names also as single words: ``build_a_...``, ``buildA...``, and without the letter that begins the
name of a part in a circuit."""

from __future__ import annotations

import asyncio
import re
from typing import Any

from fastapi import HTTPException

from vector.api.safety_gate import _texts, guard
from vector.core import safety

EACH, TOGETHER, COUNT = 8_000, 16_000, 2_000  # characters; texts


#: the letter a circuit needs before the name of a part ("Rlamp in out 1k")
_PART = re.compile(r"(?m)^\s*[A-Za-z](?=[A-Za-z]{2})")
_ARTICLE = re.compile(r"\bA(?=[a-z]{4})")  # "buildAthing"
_HUMP = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")


def _apart(text: str) -> str:
    """``wordsWrittenTogether`` as single words."""
    return _ARTICLE.sub("a ", _HUMP.sub(" ", text))


def _crossing(texts: list[str]) -> str | None:
    for text in texts:
        words = text.replace("_", " ")
        for t in {text, words, _apart(words), _apart(_PART.sub("", words))}:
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
