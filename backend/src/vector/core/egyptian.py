"""Everyday Egyptian words as the recognisers' Arabic: "اعمللي دراع روبوت طوله 600 ملي" is read as
"صمم ذراع روبوت مداه 600 مم". Used only as a second attempt when a message was not understood as it
stands, and only for recognising; the message itself is stored and shown as it was written.
"""

from __future__ import annotations

import re

_L, _R = r"(?<!\w)(?P<and>و?)", r"(?!\w)"
_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(_L + a + _R), r"\g<and>" + b)
    for a, b in (
        # requests
        (r"(?:اعمل|إعمل|أعمل|اعملي|اعمللي|اعمل\s+لي|إعملي)", "صمم"),
        (r"(?:صمملي|صمم\s+لي|صممي)", "صمم"),
        (r"(?:احسبلي|احسبهالي|احسب\s+لي)", "احسب"),
        (r"(?:ع[اا][يو]ز|محتاج)[هة]?\s+(?:[اأ]عمل|[اأ]صمم)", "صمم"),
        (r"(?:عايز|عاوز|عايزه|عايزة|عاوزه|عاوزة)", "أريد"),
        (r"(?:وريني|ورّيني|فرجني)", "اعرض"),
        # things
        (r"دراع", "ذراع"), (r"الدراع", "الذراع"), (r"روبوتي", "روبوت"),
        (r"(?:يشيل|تشيل|بيشيل|بتشيل)", "يحمل"),
        (r"الالومنيوم|الالمونيوم|الألمونيوم", "الألومنيوم"),
        # numbers and units
        (r"نص\s+متر", "نصف متر"), (r"نص\s+كيلو", "0.5 كجم"),
        (r"(?:يشيل|يحمل)\s+كيلو", "يحمل 1 كجم"), (r"وزن\s+كيلو", "وزن 1 كجم"),
        # small words
        (r"(?:كام|بكام)", "كم"), (r"(?:إيه|ايه)", "ما"), (r"(?:اللي|إللي)", "الذي"),
        (r"(?:ده|دي|دا)", "هذا"), (r"علشان|عشان", "لكي"), (r"دلوقتي", "الآن"),
    )
]  # fmt: skip
_UNITS = [
    (re.compile(r"(?<=\d)\s*(?:ملي|مللي)(?!\w)"), " مم"),
    (re.compile(r"(?<=\d)\s*سنتي(?!\w)"), " سم"),
]
# "طوله 600 مم" of an arm is its reach
_ARM_LONG = re.compile(r"(ذراع.*?)(?<!\w)(?:و?طول[هة]ا?|بطول|طول)(?!\w)")


def to_standard(text: str) -> str:
    """The same request in the recognisers' words; unchanged when nothing applies."""
    if not re.search("[\u0600-\u06ff]", text) or len(text) > 600:
        return text
    out = text
    for pattern, word in [*_UNITS, *_RULES]:
        out = pattern.sub(word, out)
    return _ARM_LONG.sub(r"\1مداه", out)


__all__ = ["to_standard"]
