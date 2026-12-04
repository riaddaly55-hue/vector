"""Text helpers for research (Arabic, English, mixed). Built on the memory normaliser."""

from __future__ import annotations

import re
from dataclasses import dataclass

from vector.memory.cues import has_any
from vector.memory.text import jaccard, language, normalise, terms

__all__ = ["Sentence", "has_any", "jaccard", "language", "normalise", "sentences", "terms"]

_SPLIT = re.compile(r"(?<=[.!?؟؛])\s+|\n{1,}")


@dataclass(frozen=True)
class Sentence:
    start: int
    end: int
    text: str


def sentences(text: str, *, min_len: int = 30, max_len: int = 600) -> list[Sentence]:
    """Sentences with exact character offsets into ``text`` (excerpts are never rewritten)."""
    out: list[Sentence] = []
    pos = 0
    for m in _SPLIT.finditer(text + "\n"):
        start, end = pos, m.start()
        pos = m.end()
        chunk = text[start:end]
        lead = len(chunk) - len(chunk.lstrip())
        trail = len(chunk.rstrip())
        s, e = start + lead, start + trail
        if e - s < min_len:
            continue
        if e - s > max_len:
            e = s + max_len
        out.append(Sentence(s, e, text[s:e]))
    return out
