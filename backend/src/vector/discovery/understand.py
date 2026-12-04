"""Recognising discovery requests (English and Arabic) and drafting a minimal specification.

Rules only. A drafted specification holds the request as the objective and, if the request
is a question, as an open question; it contains no knowledge items: facts, evidence and
assumptions are supplied by the user or imported from research, never inferred from wording.
"""

from __future__ import annotations

import re
from typing import Any

from vector.memory.cues import has_any

CUES = (
    "hypothesis",
    "hypotheses",
    "knowledge gap",
    "knowledge gaps",
    "research gap",
    "discovery",
    "discover",
    "investigate",
    "what explains",
    "why does",
    "competing explanations",
    "open question",
    "open questions",
    "فرضية",
    "فرضيات",
    "فجوة معرفية",
    "فجوات معرفية",
    "الفجوة المعرفية",
    "الفجوات المعرفية",
    "الفرضيات",
    "اكتشاف",
    "استكشاف",
    "تفسيرات متنافسة",
    "سؤال مفتوح",
    "أسئلة مفتوحة",
    "ما الذي يفسر",
)
_ARABIC = re.compile(r"[؀-ۿ]")


def language(text: str) -> str:
    letters = re.findall(r"[A-Za-z؀-ۿ]", text)
    ar = sum(1 for c in letters if _ARABIC.match(c))
    return "ar" if letters and ar / len(letters) >= 0.5 else "en"


def is_discovery_request(text: str) -> bool:
    return bool(has_any(text, CUES))


def draft_spec(text: str, domain: str = "other") -> dict[str, Any]:
    text = text.strip()[:4000]
    spec: dict[str, Any] = {
        "objective": text or "unspecified objective",
        "domain": domain,
        "language": language(text),
        "knowledge": [],
    }
    if text.endswith(("?", "؟")):
        spec["open_questions"] = [{"id": "Q1", "text": text[:1000]}]
    return spec
