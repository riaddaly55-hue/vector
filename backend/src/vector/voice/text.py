"""Text for speech: cleaning a reply for the ear, splitting it into sentences as it streams, and
tagging Arabic-script and Latin-script runs so each is spoken with the right language token by the
same voice.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_ARABIC = re.compile("[؀-ۿݐ-ݿࢠ-ࣿﭐ-﷿ﹰ-﻿]")
_LATIN = re.compile("[A-Za-zÀ-ɏ]")
_CODE_BLOCK = re.compile(r"```.*?```", re.DOTALL)
_INLINE_CODE = re.compile(r"`([^`]*)`")
_LINK = re.compile(r"\[([^\]]+)\]\((?:[^)]+)\)")
_URL = re.compile(r"https?://\S+")
_MARKUP = re.compile(r"(^|\s)[#>*\-+]+\s|[*_~]{1,3}")
# A sentence ends at . ! ? … or the Arabic question mark / full stop, followed by space or the end;
# or at a line break. A period between digits (3.5) or after a single capital letter (J. Smith) does
# not end one.
_END = re.compile(r"(?<!\d)(?<!\b[A-Z])[.!?…؟۔]+(?=\s|$)|[\n\r]+")
_ABBREV = re.compile(r"\b(?:e\.g|i\.e|etc|Mr|Mrs|Ms|Dr|Prof|vs|No|St)\.$", re.IGNORECASE)
MAX_SENTENCE_CHARS = 280


def clean_for_speech(text: str) -> str:
    """Remove what should not be read aloud: code blocks, markup, raw URLs (said as "link")."""
    t = _CODE_BLOCK.sub(" ", text)
    t = _INLINE_CODE.sub(r"\1", t)
    t = _LINK.sub(r"\1", t)
    t = _URL.sub(
        lambda m: " رابط " if _ARABIC.search(text) and not _LATIN.search(text) else " link ", t
    )
    t = _MARKUP.sub(" ", t)
    return re.sub(r"[ \t]+", " ", t).strip()


def detect_script_language(text: str, default: str = "en") -> str:
    """``ar`` if the text is mostly Arabic script, ``en`` if mostly Latin, else ``default``."""
    ar, la = len(_ARABIC.findall(text)), len(_LATIN.findall(text))
    if ar == la == 0:
        return default
    return "ar" if ar >= la else "en"


def language_runs(text: str, default: str = "en") -> list[tuple[str, str]]:
    """Split mixed Arabic/English text into (language, text) runs. Digits and punctuation stay with
    the run they are in; a run of only neutral characters joins the previous run."""
    runs: list[tuple[str, str]] = []
    cur_lang: str | None = None
    buf = ""
    for word in re.findall(r"\S+\s*", text):
        lang = "ar" if _ARABIC.search(word) else "en" if _LATIN.search(word) else None
        if lang is None or lang == cur_lang or cur_lang is None:
            cur_lang = cur_lang or lang
            buf += word
            continue
        runs.append((cur_lang, buf.strip()))
        cur_lang, buf = lang, word
    if buf.strip():
        runs.append((cur_lang or default, buf.strip()))
    # merge tiny runs (a single Latin acronym inside Arabic, e.g. "API") into their neighbours'
    # language only when they are under 3 characters, to avoid switching language tokens for one
    # letter
    merged: list[tuple[str, str]] = []
    for lang, t in runs:
        if merged and (len(t) < 3 or merged[-1][0] == lang):
            merged[-1] = (merged[-1][0], merged[-1][1] + " " + t)
        else:
            merged.append((lang, t))
    return merged


@dataclass
class SentenceStream:
    """Feeds streamed text and yields complete sentences as soon as they end, so the first sentence
    can be spoken while the rest is still being generated."""

    buffer: str = ""
    emitted: list[str] = field(default_factory=list)

    def feed(self, delta: str) -> list[str]:
        self.buffer += delta
        out: list[str] = []
        while True:
            cut = self._cut()
            if cut is None:
                break
            sentence, self.buffer = self.buffer[:cut].strip(), self.buffer[cut:]
            if sentence:
                out.append(sentence)
        self.emitted.extend(out)
        return out

    def flush(self) -> list[str]:
        rest, self.buffer = self.buffer.strip(), ""
        out = [rest] if rest else []
        self.emitted.extend(out)
        return out

    def _cut(self) -> int | None:
        start = 0
        while True:
            m = _END.search(self.buffer, start)
            if m is None:
                break
            if not _ABBREV.search(self.buffer[: m.end()]):
                return m.end()
            start = m.end()
        if (
            len(self.buffer) > MAX_SENTENCE_CHARS
        ):  # a very long clause: break at the last comma or space
            window = self.buffer[:MAX_SENTENCE_CHARS]
            for sep in ("،", ",", ";", "؛", ":", " "):
                i = window.rfind(sep)
                if i > MAX_SENTENCE_CHARS // 3:
                    return i + 1
            return MAX_SENTENCE_CHARS
        return None


def split_sentences(text: str) -> list[str]:
    s = SentenceStream()
    return s.feed(text) + s.flush()
