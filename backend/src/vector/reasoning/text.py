"""Language helpers shared by the deterministic stages (Arabic, English and mixed text).

Normalisation only maps Arabic-Indic digits and separators to ASCII, one character for one
character, so every offset found in the normalised text points at the same span of the
original. Quotes are therefore always taken from the user's own text.
"""

from __future__ import annotations

import re

_DIGITS = str.maketrans(
    "٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬",
    "01234567890123456789.,",
)
_AR_LETTER = re.compile(r"[؀-ۿ]")
_LATIN = re.compile(r"[A-Za-z]")


def normalize(text: str) -> str:
    """Same length as ``text``: digits and decimal/thousands separators become ASCII."""
    return text.translate(_DIGITS)


def arabic_share(text: str) -> float:
    ar = len(_AR_LETTER.findall(text))
    en = len(_LATIN.findall(text))
    return ar / (ar + en) if ar + en else 0.0


def lang_of(text: str) -> str:
    if not _AR_LETTER.search(text) and not _LATIN.search(text):
        return "unknown"
    share = arabic_share(text)
    return "ar" if share >= 0.8 else "en" if share <= 0.2 else "mixed"


def template_language(text: str, language: str) -> str:
    """Language for rule-generated labels: Arabic if the text is mostly Arabic."""
    if language == "ar":
        return "ar"
    if language == "mixed":
        return "ar" if arabic_share(text) >= 0.5 else "en"
    return "en"


_SPLIT = re.compile(r"(?<=[.!?؟؛;])\s+|\n+")


def sentences(text: str) -> list[tuple[int, int]]:
    """(start, end) spans of sentences; spans index both the original and normalised text."""
    spans: list[tuple[int, int]] = []
    pos = 0
    for m in _SPLIT.finditer(text):
        _add(text, pos, m.start(), spans)
        pos = m.end()
    _add(text, pos, len(text), spans)
    return spans


def _add(text: str, start: int, end: int, spans: list[tuple[int, int]]) -> None:
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    if end > start:
        spans.append((start, end))


def squash(text: str) -> str:
    """Whitespace-insensitive, case-insensitive form used to match quotes."""
    return re.sub(r"\s+", " ", normalize(text)).strip().casefold()


def contains_quote(source: str, quote: str) -> bool:
    q = squash(quote).strip(" .,;:!?؟،\"'«»")
    return len(q) >= 3 and q in squash(source)


def clip(text: str, n: int = 240) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= n else text[: n - 1] + "…"
