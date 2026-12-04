"""Claim cues shared by research and discovery (moved from ``vector.research`` on Day 17 so
that the discovery library, which sits below the tools layer, reuses the same rules).

Rules only: cue phrases (English and Arabic) for direction of an effect, null results,
limitations, methods and conditions, and quantities with units. Nothing here classifies a
statement as true.
"""

from __future__ import annotations

import re
from typing import Any

from vector.memory.text import normalise

__all__ = [
    "CONDITIONS",
    "DECREASE",
    "INCREASE",
    "LIMITATION",
    "METHODS",
    "NULL",
    "UNIT",
    "has_any",
    "polarity",
    "quantities",
]


def has_any(text: str, cues: tuple[str, ...]) -> list[str]:
    """Cue phrases present in ``text`` (normalised, word-bounded for Latin script)."""
    low = normalise(text)
    found = []
    for cue in cues:
        c = normalise(cue)
        if re.search(r"[a-z]", c):
            if re.search(rf"(?<![a-z]){re.escape(c)}(?![a-z])", low):
                found.append(cue)
        elif c in low:
            found.append(cue)
    return found


LIMITATION = (
    "limitation",
    "limitations",
    "small sample",
    "further research",
    "further studies",
    "not clear",
    "unclear",
    "remains unknown",
    "caveat",
    "uncertain",
    "محدودية",
    "قيود",
    "مزيد من البحث",
    "غير واضح",
)
INCREASE = (
    "increase",
    "increases",
    "increased",
    "increasing",
    "higher",
    "improve",
    "improves",
    "improved",
    "enhance",
    "enhances",
    "enhanced",
    "raise",
    "raises",
    "boost",
    "boosts",
    "greater",
    "gain",
    "rise",
    "rises",
    "زياده",
    "زيادة",
    "يزيد",
    "ارتفاع",
    "تحسن",
    "يحسن",
    "اعلى",
    "أعلى",
)
DECREASE = (
    "decrease",
    "decreases",
    "decreased",
    "reduce",
    "reduces",
    "reduced",
    "lower",
    "decline",
    "declines",
    "drop",
    "drops",
    "worsen",
    "worsens",
    "degrade",
    "degrades",
    "degraded",
    "loss",
    "انخفاض",
    "نقص",
    "يقلل",
    "تراجع",
    "اقل",
    "أقل",
    "يخفض",
)
NULL = (
    "no significant",
    "no effect",
    "did not",
    "does not",
    "not significantly",
    "no difference",
    "no change",
    "no measurable",
    "لا يوجد",
    "لم يؤثر",
    "لا يؤثر",
    "لم يكن",
)
METHODS = (
    "randomized controlled",
    "randomised controlled",
    "meta-analysis",
    "systematic review",
    "cohort",
    "case-control",
    "cross-sectional",
    "observational",
    "simulation",
    "simulated",
    "numerical model",
    "in vitro",
    "in vivo",
    "field study",
    "field trial",
    "laboratory",
    "survey",
    "dft",
    "density functional",
    "experiment",
    "electrochemical",
    "spectroscopy",
    "مخبري",
    "ميداني",
    "محاكاة",
    "تجريبي",
    "مسح",
)
CONDITIONS = (
    "mice",
    "rats",
    "humans",
    "patients",
    "children",
    "adults",
    "cells",
    "plants",
    "soil",
    "seawater",
    "freshwater",
    "room temperature",
    "high temperature",
    "low temperature",
    "high humidity",
    "arid",
    "humid",
    "laboratory conditions",
    "field conditions",
    "الفئران",
    "المرضى",
    "الاطفال",
    "الخلايا",
    "النباتات",
    "التربة",
    "درجة حرارة الغرفة",
    "درجات حرارة مرتفعة",
    "جافة",
    "رطبة",
)
UNIT = (
    r"%|percent|°c|°f|k\b|mah/g|mah|wh/kg|w/kg|mpa|gpa|kpa|pa\b|mg/l|mg|g/l|kg|km|mm|cm|"
    r"nm|µm|um|m\b|ppm|ppb|years|cycles|hours|days|ev|kj/mol|mw|kw|gw|v\b|ma\b"
)
_QTY = re.compile(rf"(?<![\w.])(\d+(?:[.,]\d+)?)\s*({UNIT})", re.I)
_TEMP = re.compile(r"(?<![\w.])(-?\d+(?:\.\d+)?)\s*°\s*c", re.I)


def polarity(text: str) -> str:
    if has_any(text, NULL):
        return "null"
    up, down = len(has_any(text, INCREASE)), len(has_any(text, DECREASE))
    if up > down:
        return "increase"
    if down > up:
        return "decrease"
    return "neutral"


def quantities(text: str) -> list[dict[str, Any]]:
    out = []
    for m in _QTY.finditer(text):
        try:
            value = float(m.group(1).replace(",", "."))
        except ValueError:
            continue
        out.append({"value": value, "unit": m.group(2).lower(), "text": m.group(0)})
    for m in _TEMP.finditer(text):
        out.append({"value": float(m.group(1)), "unit": "°c", "text": m.group(0)})
    return out[:8]
