"""Wake phrase: local, configurable, off by default.

There is no always-on cloud listener and no separate keyword network. When wake mode is on, the
session still only hears audio the user explicitly started the microphone for (the indicator is lit
the whole time). Each speech segment the VAD closes is transcribed locally by a small Whisper model
and matched against the configured phrases (Arabic and English, e.g. ``vector`` / ``فيكتور``). A
match opens a turn; words said after the phrase in the same breath ("Vector, what's on my calendar")
become the command, so the user need not pause. Segments without the phrase are dropped and never
reach Core or any log.

Why not a dedicated keyword model: openWakeWord's pretrained models are CC BY-NC-SA (non-commercial)
and a custom "vector" model needs training data we do not have; Whisper is already a dependency, is
multilingual, and its accuracy on the phrase is measured in
docs/verification/phase-c-day-3-voice.md.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher

from vector.voice.ports import SpeechRecognizer, Transcript

DEFAULT_PHRASES = ("vector", "فيكتور")
_DIACRITICS = re.compile("[ً-ٰٟـ]")
_ALEF = str.maketrans(
    {"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه", "ڤ": "ف", "ؤ": "و", "ئ": "ي"}
)
_WORD = re.compile(r"[\w']+", re.UNICODE)
_LEADING_FILLER = {"hey", "ok", "okay", "hi", "يا", "اهلا", "هاي"}
# The first sound must agree: "Victor" still wakes "vector", "Hector" does not.
_ONSET = [set("vfwفو"), set("bpب"), set("kcqgكقج"), set("tطت"), set("dدض"), set("sصسز")]


def _onset_ok(cand: str, phrase: str) -> bool:
    a, b = cand[:1], phrase[:1]
    return a == b or any(a in group and b in group for group in _ONSET)


def normalize(text: str) -> str:
    t = unicodedata.normalize("NFKC", text).lower()
    t = _DIACRITICS.sub("", t).translate(_ALEF)
    return " ".join(_WORD.findall(t))


@dataclass(frozen=True)
class WakeMatch:
    phrase: str
    heard: str
    score: float
    command: str  # what followed the phrase, already in the speaker's words ("" if nothing)


class WakePhrases:
    """Fuzzy matcher for the configured phrases near the start of an utterance."""

    def __init__(
        self,
        phrases: tuple[str, ...] | list[str] = DEFAULT_PHRASES,
        *,
        threshold: float = 0.8,
        search_words: int = 3,
    ) -> None:
        cleaned = tuple(p for p in (normalize(p) for p in phrases) if p)
        if not cleaned:
            raise ValueError("at least one wake phrase is required")
        if not 0.5 <= threshold <= 1.0:
            raise ValueError("threshold must be in 0.5..1.0")
        self.phrases = cleaned
        self.threshold = threshold
        self.search_words = search_words

    def match(self, text: str) -> WakeMatch | None:
        raw_words = _WORD.findall(unicodedata.normalize("NFKC", text))
        words = [normalize(w) for w in raw_words]
        best: WakeMatch | None = None
        for phrase in self.phrases:
            n = len(phrase.split())
            start_limit = min(len(words) - n + 1, self.search_words)
            for i in range(max(start_limit, 0)):
                if any(w not in _LEADING_FILLER for w in words[:i]):
                    break  # only fillers ("hey", "يا") may precede the phrase
                cand = " ".join(words[i : i + n])
                score = (
                    SequenceMatcher(None, cand, phrase).ratio() if _onset_ok(cand, phrase) else 0.0
                )
                if score >= self.threshold and (best is None or score > best.score):
                    best = WakeMatch(
                        phrase=phrase,
                        heard=cand,
                        score=round(score, 3),
                        command=_after(text, raw_words, i + n),
                    )
        return best


def _after(text: str, raw_words: list[str], k: int) -> str:
    if k >= len(raw_words):
        return ""
    pos = 0
    for w in raw_words[:k]:
        pos = text.find(w, pos) + len(w)
    return text[pos:].lstrip(" ,،.!?؟:-").strip()


class WakeSpotter:
    """Runs the small local recognizer on one closed speech segment and looks for the phrase."""

    def __init__(
        self,
        recognizer: SpeechRecognizer,
        phrases: WakePhrases,
        *,
        languages: tuple[str, ...] = ("ar", "en"),
        max_segment_s: float = 8.0,
    ) -> None:
        self.recognizer = recognizer
        self.phrases = phrases
        self.languages = languages
        self.max_segment_s = max_segment_s

    def spot(self, pcm16: bytes) -> tuple[WakeMatch | None, Transcript]:
        transcript = self.recognizer.transcribe(
            pcm16, language=None, allowed_languages=self.languages, prompt=None, fast=True
        )
        return self.phrases.match(transcript.text), transcript
