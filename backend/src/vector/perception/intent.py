"""Recognise perception requests in English and Arabic (deterministic; no model).

Kinds:

* ``observe`` — "Vector, observe my environment", "what do you see", «ماذا ترى», «لاحظ محيطي».
* ``read_text`` — "read this", "what does this say", «اقرأ هذا النص».
* ``model_object`` — "show me the object on the table in 3D", «اعرض … ثلاثي الأبعاد».
* ``scene_question`` — a question that refers to what the camera saw ("what is on the table?",
  "how many cups are there?") once an observation exists.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Literal

Kind = Literal["observe", "read_text", "model_object", "scene_question"]


@dataclass(frozen=True)
class PerceptionIntent:
    kind: Kind
    language: Literal["en", "ar"]


_AR = re.compile(r"[؀-ۿ]")
_TASHKEEL = re.compile(r"[ً-ْـ]")


def normalise(text: str) -> str:
    t = unicodedata.normalize("NFKC", text).lower()
    t = _TASHKEEL.sub("", t)
    t = t.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ة", "ه").replace("ى", "ي")
    return re.sub(r"\s+", " ", t).strip()


_OBSERVE_EN = re.compile(
    r"\b(observe|look at|scan|analy[sz]e)\b.{0,24}\b(my |the |this )?"
    r"(environment|surroundings|room|desk|table|scene|space|camera view)\b"
    r"|\bwhat (do|can) you see\b|\bwhat('s| is) (in front of|around) (me|you)\b"
    r"|\bdescribe (what you see|my (room|desk|surroundings|environment))\b"
    r"|\bwhat('s| is) on (my|the) (desk|table)\b.*\bcamera\b"
)
_OBSERVE_AR = re.compile(
    r"(لاحظ|راقب|افحص|حلل|انظر (الي|علي|في))\s*\S*\s*"
    r"(محيطي|بيئتي|الغرفه|غرفتي|المكتب|مكتبي|الطاوله|المكان|حولي)"
    r"|ماذا تري|ماذا تشاهد|ما الذي تراه|ماذا يوجد (امامي|حولي)|صف (ما تراه|محيطي|غرفتي)"
)
_READ_EN = re.compile(
    r"\bread (this|the|that|it|what)\b"
    r"|\bwhat does (this|it|the \w+) say\b|\bocr\b"
)
_READ_AR = re.compile(r"اقرا (هذا|هذه|النص|المستند|الورقه|الشاشه|ما)|ماذا (يقول|مكتوب)|ما المكتوب")
_MODEL_EN = re.compile(
    r"\b(show|model|render|build|make)\b.{0,60}\b(in 3d|3d model|three[- ]dimensional)\b"
)
_MODEL_AR = re.compile(r"(اعرض|ارني|ابن|اصنع|نمذج).{0,60}(ثلاثي الابعاد|3d|مجسم)")
_REFER_EN = re.compile(
    r"\b(you (see|saw)|in (the|my) (camera|picture|view|frame)|on (the|my) (table|desk)"
    r"|in front of me|how many \w+ (are there|do you see|can you see))\b"
)
_REFER_AR = re.compile(r"(تراه|رايته|في الكاميرا|في الصوره|علي الطاوله|علي المكتب|امامي|كم عدد)")


def _short_and_local(t: str) -> bool:
    """ "read this paper https://…" or "read the file docs/x.md" belong to the file and research
    tools; a camera read is a short request about something in view."""
    return len(t.split()) <= 10 and not re.search(r"https?:|www\.|\.\w{2,4}\b|/", t)


def read(text: str, *, has_observation: bool = False) -> PerceptionIntent | None:
    t = normalise(text)
    if not t or len(t) > 600:
        return None
    lang: Literal["en", "ar"] = "ar" if _AR.search(t) else "en"
    if _MODEL_EN.search(t) or _MODEL_AR.search(t):
        # only a perception intent when it refers to something seen; "model a gear in 3D" is Reality
        if _REFER_EN.search(t) or _REFER_AR.search(t) or re.search(r"\b(object|thing)\b|الشيء", t):
            return PerceptionIntent("model_object", lang)
        return None
    if (_READ_EN.search(t) or _READ_AR.search(t)) and _short_and_local(t):
        return PerceptionIntent("read_text", lang)
    if _OBSERVE_EN.search(t) or _OBSERVE_AR.search(t):
        return PerceptionIntent("observe", lang)
    if has_observation and (_REFER_EN.search(t) or _REFER_AR.search(t)):
        return PerceptionIntent("scene_question", lang)
    return None
