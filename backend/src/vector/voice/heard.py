"""Transcript to request: spoken Egyptian numbers and units as the Core's parsers expect them.

"خلي الطول تلتمية وعشرين ملي" becomes "خلي الطول 320 مم". Only number words, and unit words that
follow a number, are changed; every other word is passed on exactly as it was recognized.
"""

from __future__ import annotations

import re

from vector.voice.wake import normalize

_SMALL = {
    "صفر": 0, "واحد": 1, "واحده": 1, "اتنين": 2, "اثنين": 2, "تلاته": 3, "ثلاثه": 3, "تلات": 3,
    "اربعه": 4, "اربع": 4, "خمسه": 5, "خمس": 5, "سته": 6, "ست": 6, "سبعه": 7, "سبع": 7,
    "تمانيه": 8, "ثمانيه": 8, "تمن": 8, "تسعه": 9, "تسع": 9, "عشره": 10, "عشر": 10,
    "حداشر": 11, "احداشر": 11, "اتناشر": 12, "تلتاشر": 13, "تلاتاشر": 13, "اربعتاشر": 14,
    "خمستاشر": 15, "ستاشر": 16, "سبعتاشر": 17, "تمنتاشر": 18, "تمانتاشر": 18, "تسعتاشر": 19,
    "عشرين": 20, "تلاتين": 30, "ثلاثين": 30, "اربعين": 40, "خمسين": 50, "ستين": 60,
    "سبعين": 70, "تمانين": 80, "ثمانين": 80, "تسعين": 90,
    "ميه": 100, "مايه": 100, "مءه": 100, "ميتين": 200, "مايتين": 200, "تلتميه": 300,
    "ثلاثميه": 300, "تلاتميه": 300, "ربعميه": 400, "اربعميه": 400, "خمسميه": 500, "خمسمايه": 500,
    "ستميه": 600, "ستمايه": 600, "سبعميه": 700, "تمنميه": 800, "تمانميه": 800, "تسعميه": 900,
}  # fmt: skip
_SCALE = {"الف": 1000, "الاف": 1000, "تلاف": 1000, "مليون": 1_000_000}
_WHOLE = {"الفين": 2000}
# one of these alone is an ordinary word ("one of them", "a hundred", "six"), not a number
_NOT_ALONE = {"واحد", "واحده", "ست", "عشر"}
_UNIT = {
    "ملي": "مم", "مللي": "مم", "ملليمتر": "مم", "مليمتر": "مم", "سنتي": "سم", "سنتيمتر": "سم",
    "كيلو": "كجم", "كيلوجرام": "كجم", "جرام": "جم", "درجه": "درجة", "نيوتن": "نيوتن",
}  # fmt: skip
# "خمسة كيلو وات" is kilowatts, not kilograms
_COMPOUND = {
    "وات", "واط", "نيوتن", "متر", "هرتز", "باسكال", "بسكال", "فولت", "جول", "امبير", "ثانيه", "اوم",
}  # fmt: skip
_TOKEN = re.compile(r"\s+")
_EDGE = re.compile(r"^(\W*)(.*?)(\W*)$", re.DOTALL)


def _part(word: str) -> tuple[int, bool] | None:
    """(value, is_scale) of a number word, with or without a leading و."""
    for w in (word, word[1:] if word.startswith("و") and len(word) > 3 else ""):
        if w in _SMALL:
            return _SMALL[w], False
        if w in _WHOLE:
            return _WHOLE[w], False
        if w in _SCALE:
            return _SCALE[w], True
    return None


def to_request(text: str) -> str:
    tokens = _TOKEN.split(text.strip())
    out: list[str] = []
    i = 0
    after_number = False
    while i < len(tokens):
        first = normalize(tokens[i])
        found = _part(first) if first else None
        if found is None:
            pre, core, post = _match(tokens[i])
            following = normalize(tokens[i + 1]) if i + 1 < len(tokens) else ""
            if after_number and first in _UNIT and following not in _COMPOUND:
                out.append(pre + _UNIT[first] + post)
            else:
                out.append(tokens[i])
            after_number = bool(re.fullmatch(r"[\d٠-٩.,٫]+", core))
            i += 1
            continue
        total, group, j = 0, 0, i
        while j < len(tokens):
            word = normalize(tokens[j])
            nxt = _part(word) if word else None
            if nxt is None or (j > i and _match(tokens[j - 1])[2]):  # punctuation ends a number
                break
            value, scale = nxt
            if j > i and not scale and not word.startswith("و"):
                break  # "خمسة ستة": two numbers, not one
            if scale:
                total += max(1, group) * value
                group = 0
            else:
                group += value
            j += 1
        half = j < len(tokens) and normalize(tokens[j]) == "ونص"
        if j == i + 1 and first in _NOT_ALONE and not half:
            nxt_word = normalize(tokens[j]) if j < len(tokens) else ""
            if nxt_word not in _UNIT:
                out.append(tokens[i])
                after_number = False
                i += 1
                continue
        number = str(total + group) + (".5" if half else "")
        j += half
        out.append(_match(tokens[i])[0] + number + _match(tokens[j - 1])[2])
        after_number = not _match(tokens[j - 1])[2]
        i = j
    return " ".join(out)


def _match(token: str) -> tuple[str, str, str]:
    m = _EDGE.match(token)
    assert m is not None
    return m[1], m[2], m[3]
