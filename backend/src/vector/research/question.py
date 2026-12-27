"""Research question understanding: natural language -> ``ResearchSpec`` (rules, EN/AR/mixed).

The original question is stored verbatim and never rewritten. Only the user's own words
are analysed: quoted, pasted or imported material inside the question is untrusted data
(``vector.kernel.content``) and cannot change the objective. Everything extracted is listed
with the cue that produced it (``signals``); what cannot be determined is reported as
missing information instead of being guessed.
"""

from __future__ import annotations

import re
from typing import Any

from vector.kernel import content
from vector.research.models import MissingInfo, ResearchSpec, TimeConstraint
from vector.research.text import has_any, language, normalise, terms

DOMAINS: dict[str, tuple[str, ...]] = {
    "materials_science": (
        "material",
        "materials",
        "alloy",
        "graphene",
        "polymer",
        "composite",
        "ceramic",
        "anode",
        "cathode",
        "electrode",
        "nanomaterial",
        "مادة",
        "مواد",
        "سبيكة",
        "الجرافين",
        "بوليمر",
    ),
    "energy": (
        "battery",
        "batteries",
        "solar",
        "photovoltaic",
        "energy storage",
        "hydrogen",
        "fuel cell",
        "wind",
        "grid",
        "بطارية",
        "بطاريات",
        "الطاقة",
        "شمسية",
        "هيدروجين",
    ),
    "chemistry": (
        "chemical",
        "reaction",
        "catalyst",
        "molecule",
        "synthesis",
        "compound",
        "كيميائي",
        "تفاعل",
        "محفز",
        "جزيء",
    ),
    "physics": (
        "quantum",
        "particle",
        "laser",
        "optical",
        "magnetic",
        "thermodynamic",
        "plasma",
        "فيزياء",
        "كمومي",
        "مغناطيسي",
    ),
    "biology": (
        "gene",
        "protein",
        "cell",
        "cells",
        "organism",
        "species",
        "dna",
        "enzyme",
        "جين",
        "بروتين",
        "خلية",
        "خلايا",
    ),
    "medicine_health": (
        "patient",
        "patients",
        "disease",
        "treatment",
        "clinical",
        "drug",
        "therapy",
        "health",
        "mortality",
        "مرض",
        "علاج",
        "مرضى",
        "سريري",
        "دواء",
        "الصحة",
    ),
    "earth_science": (
        "geology",
        "mineral",
        "rock",
        "soil",
        "groundwater",
        "earthquake",
        "sediment",
        "aquifer",
        "جيولوجيا",
        "معادن",
        "صخور",
        "تربة",
        "المياه الجوفية",
        "زلزال",
    ),
    "climate_environment": (
        "climate",
        "emission",
        "emissions",
        "carbon",
        "pollution",
        "temperature",
        "drought",
        "rainfall",
        "warming",
        "المناخ",
        "انبعاثات",
        "الكربون",
        "تلوث",
        "جفاف",
        "الامطار",
    ),
    "agriculture_ecology": (
        "crop",
        "crops",
        "yield",
        "farming",
        "irrigation",
        "ecosystem",
        "biodiversity",
        "المحاصيل",
        "الزراعة",
        "الري",
        "التنوع البيولوجي",
    ),
    "engineering": (
        "design",
        "structure",
        "structural",
        "mechanical",
        "load",
        "fatigue",
        "turbine",
        "هندسة",
        "تصميم",
        "انشائي",
    ),
    "computer_science": (
        "algorithm",
        "software",
        "machine learning",
        "neural network",
        "model training",
        "dataset",
        "خوارزمية",
        "برمجيات",
        "تعلم الآلة",
    ),
    "mathematics": (
        "equation",
        "theorem",
        "proof",
        "statistical",
        "probability",
        "معادلة",
        "نظرية",
        "احتمال",
    ),
    "economics_social": (
        "economic",
        "economy",
        "cost",
        "policy",
        "market",
        "social",
        "اقتصادي",
        "تكلفة",
        "سياسة",
        "سوق",
    ),
}
GEOGRAPHY: tuple[str, ...] = (
    "Morocco",
    "Algeria",
    "Tunisia",
    "Egypt",
    "Libya",
    "Saudi Arabia",
    "UAE",
    "Qatar",
    "Jordan",
    "Iraq",
    "Syria",
    "Lebanon",
    "Yemen",
    "Oman",
    "Kuwait",
    "Sudan",
    "Africa",
    "Europe",
    "Asia",
    "Middle East",
    "MENA",
    "North Africa",
    "Sahara",
    "Mediterranean",
    "United States",
    "USA",
    "China",
    "India",
    "Brazil",
    "Arctic",
    "Antarctica",
    "المغرب",
    "الجزائر",
    "تونس",
    "مصر",
    "ليبيا",
    "السعودية",
    "الامارات",
    "قطر",
    "الاردن",
    "العراق",
    "سوريا",
    "لبنان",
    "اليمن",
    "عمان",
    "الكويت",
    "السودان",
    "افريقيا",
    "اوروبا",
    "اسيا",
    "الشرق الاوسط",
    "شمال افريقيا",
    "الصحراء",
    "البحر المتوسط",
    "الصين",
    "الهند",
)
TYPES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "comparison",
        (
            "compare",
            "comparison",
            "versus",
            " vs ",
            "difference between",
            "better than",
            "مقارنة",
            "قارن",
            "الفرق بين",
            "افضل من",
        ),
    ),
    (
        "effect",
        (
            "effect of",
            "effects of",
            "impact of",
            "influence of",
            "affect",
            "affects",
            "تاثير",
            "اثر",
            "يؤثر",
        ),
    ),
    (
        "mechanism",
        ("how does", "how do", "why does", "why do", "mechanism", "كيف", "لماذا", "آلية", "الية"),
    ),
    (
        "quantitative",
        (
            "how much",
            "how many",
            "rate of",
            "percentage",
            "what is the value",
            "كم",
            "نسبة",
            "معدل",
        ),
    ),
    (
        "state_of_knowledge",
        (
            "what is known",
            "evidence for",
            "evidence on",
            "state of",
            "review",
            "literature",
            "ما هو معروف",
            "الادلة",
            "الأدلة",
            "مراجعة",
        ),
    ),
    ("definition", ("what is", "what are", "define", "ما هو", "ما هي", "تعريف")),
)
EVIDENCE_CUES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("experimental studies", ("effect", "impact", "cause", "تاثير", "اثر", "experiment", "تجربة")),
    (
        "quantitative measurements",
        ("how much", "rate", "percentage", "value", "كم", "نسبة", "معدل", "measure", "قياس"),
    ),
    (
        "reviews and syntheses",
        ("review", "what is known", "state of", "literature", "مراجعة", "ما هو معروف"),
    ),
    ("mechanistic studies", ("mechanism", "how does", "why", "آلية", "الية", "كيف", "لماذا")),
    ("datasets and observations", ("data", "dataset", "observ", "trend", "بيانات", "اتجاه", "رصد")),
)
FORMATS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("brief", ("brief", "short", "summary", "باختصار", "مختصر", "ملخص")),
    ("table", ("table", "جدول")),
    ("literature_review", ("literature review", "systematic", "مراجعة أدبية", "مراجعة منهجية")),
)


def _years(q: str) -> TimeConstraint:
    n = normalise(q)
    m = re.search(
        r"(?:between|from|بين|من)\s*((?:19|20)\d\d)\s*(?:and|to|-|و|الى|إلى)\s*"
        r"((?:19|20)\d\d)",
        n,
    )
    if m:
        return TimeConstraint(text=m.group(0), from_year=int(m.group(1)), to_year=int(m.group(2)))
    m = re.search(r"(?:since|after|منذ|بعد)\s*((?:19|20)\d\d)", n)
    if m:
        return TimeConstraint(text=m.group(0), from_year=int(m.group(1)))
    m = re.search(r"(?:before|until|قبل|حتي)\s*((?:19|20)\d\d)", n)
    if m:
        return TimeConstraint(text=m.group(0), to_year=int(m.group(1)))
    m = re.search(r"(?:last|past|اخر|خلال)\s*(\d{1,2})\s*(?:years|سنوات|سنه|عاما|اعوام)", n)
    if m:
        return TimeConstraint(text=m.group(0), recency=f"last {m.group(1)} years")
    m = re.search(r"\b(?:in|during|عام|سنه)\s*((?:19|20)\d\d)\b", n)
    if m:
        y = int(m.group(1))
        return TimeConstraint(text=m.group(0), from_year=y, to_year=y)
    if has_any(q, ("recent", "latest", "current", "حديثة", "الحديثة", "احدث", "الأخيرة")):
        return TimeConstraint(text="recent", recency="recent (no exact window given)")
    return TimeConstraint()


# time, place and condition phrases are recorded separately, not as part of a concept
_TRAIL = re.compile(
    r"\s+(?:since|from|between|after|before|during|over the|in the last|within|in|under|at|"
    r"منذ|بين|خلال|بعد|قبل|في)\s.*$|\s+(?:in|since)\s+\d{4}.*$"
)


_HOW = {
    "strong": "strength", "stiff": "elastic modulus", "hard": "hardness", "dense": "density",
    "tough": "fracture toughness", "efficient": "efficiency", "viscous": "viscosity",
    "hot": "temperature", "fast": "speed", "conductive": "conductivity", "thick": "thickness",
}  # fmt: skip
# "how stiff is X", "what efficiency do X reach", "what is graphene's thermal conductivity"
_HAS = re.compile(
    rf"^how (?P<what>{'|'.join(_HOW)}) (?:is|are)\s+(?P<of>.+?)(?:\?|$)|"
    r"^(?:what|which) (?P<what_b>(?!is\b|are\b)[a-z][a-z -]{2,40}?) (?:do|does|can|has|have)\s+"
    r"(?P<of_b>.+?)(?:\s+(?:reach|have|achieve|show|attain|offer|provide|deliver)\w*)?(?:\?|$)|"
    r"^(?:what (?:is|are)|give|find)\s+(?P<of_c>[a-z0-9][a-z0-9 -]{1,40}?)['’]s\s+"
    r"(?P<what_c>[a-z][a-z -]{2,40}?)(?:\?|\s+at\s|$)"
)
_OF = re.compile(
    r"^(?:(?:what|which|how) (?:is|are|was|were|much is|high is|large is)\s+|"
    r"(?:find|give|tell|show|get)(?: me)?\s+|(?:values?|measurements?) (?:of|for)\s+)?"
    r"(?:the\s+|a\s+|typical\s+|reported\s+|measured\s+|known\s+)*"
    r"(?P<what>(?!the\b|a\b|what\b|how\b|which\b|why\b|who\b|known\b|about\b|effects?\b|impacts?\b|influences?\b|comparison\b|difference\b|role\b|review\b|"
    r"state\b|evidence\b|history\b|causes?\b)[a-z][a-z0-9' -]{2,60}?)\s+(?:of|for|in)\s+"
    r"(?P<of>.+?)(?:\?|\.$|$)"
)


def _concepts(q: str, qtype: str) -> list[str]:
    n = normalise(q)
    m = _OF.match(n)
    if m:  # "what is the fatigue strength of additively manufactured X": X is the subject
        out = [_TRAIL.sub("", g).strip(" ?.؟,،") for g in (m.group("of"), m.group("what"))]
        if all(out):
            return out
    m = _HAS.search(n)
    if m:
        parts = {k.split("_")[0]: v for k, v in m.groupdict().items() if v}
        out = [_TRAIL.sub("", parts["of"]).strip(" ?."), parts["what"].strip()]
        out[1] = _HOW.get(out[1], out[1])
        if all(out):
            return out
    pats = [
        r"(?:how (?:does|do|can)|does|do)\s+(.+?)\s+(?:affect|influence|change|impact)s?\s+(.+?)"
        r"(?:[?.!,]|$)",
        r"(?:effect|effects|impact|influence)s?\s+of\s+(.+?)\s+on\s+(.+?)"
        r"(?:[?.!,]|\s+in\s|\s+under\s|$)",
        r"(?:compare|comparison of|comparing)\s+(.+?)\s+(?:and|with|to|vs\.?|versus)\s+(.+?)"
        r"(?:[?.!,]|$)",
        r"(.+?)\s+(?:vs\.?|versus)\s+(.+?)(?:[?.!,]|$)",
        r"(?:تاثير|اثر)\s+(.+?)\s+(?:على|علي|في)\s+(.+?)(?:[؟?.!،,]|$)",
        r"(?:مقارنه|قارن)\s+(?:بين\s+)?(.+?)\s+(?:و|مع)\s*(.+?)(?:[؟?.!،,]|$)",
    ]
    for p in pats:
        m = re.search(p, n)
        if m:
            out = [_TRAIL.sub("", g).strip(" ?.؟,،") for g in m.groups() if g and g.strip()]
            return [c for c in out if c][:3]
    del qtype
    return terms(q)[:4]


def search_words(spec: ResearchSpec) -> str:
    """What to type into a literature search: the subject and the property, not the sentence."""
    asked = spec.english or spec.question
    if len(spec.concepts) < 2 or (spec.language == "ar" and not spec.english):
        return asked[:300]
    words: list[str] = []
    for c in spec.concepts:
        # the user's own spelling (capitals of an alloy or a formula)
        found = re.search(re.escape(c), asked, re.I)
        words.append(found.group(0) if found else c)
    return " ".join(words)[:300]


def in_english(spec: ResearchSpec, english: str) -> ResearchSpec:
    """The same question with the concepts of its English version, as most papers are English.
    The user's own words stay the question."""
    other = understand(english)
    return spec.model_copy(
        update={
            "english": english,
            "concepts": other.concepts,
            "question_type": other.question_type,
            "domain": other.domain,
        }
    )


def understand(question: str) -> ResearchSpec:
    original = question
    own = content.direct_text(question).strip() or question.strip()
    q = re.sub(r"\s+", " ", own)
    signals: list[dict[str, str]] = []

    def sig(field: str, value: str, cue: str) -> None:
        signals.append({"field": field, "value": value, "cue": cue[:80]})

    lang = language(q)
    lang = lang if lang in ("ar", "en", "mixed") else "unknown"
    qtype = "general"
    for name, cues in TYPES:
        hit = has_any(f" {q} ", cues)
        if hit:
            qtype = name
            sig("question_type", name, hit[0])
            break
    scores: dict[str, list[str]] = {}
    for dom, cues in DOMAINS.items():
        hit = has_any(q, cues)
        if hit:
            scores[dom] = hit
    ranked = sorted(scores, key=lambda d: -len(scores[d]))
    domain: dict[str, Any] = {
        "primary": ranked[0] if ranked else None,
        "secondary": ranked[1:3],
        "cues": {d: scores[d][:4] for d in ranked[:3]},
    }
    for d in ranked[:3]:
        sig("domain", d, ", ".join(scores[d][:3]))
    concepts = _concepts(q, qtype)
    time = _years(q)
    if time.text:
        sig("time", time.text, time.text)
    geography = [g for g in GEOGRAPHY if has_any(q, (g,))]
    for g in geography:
        sig("geography", g, g)
    evidence = [name for name, cues in EVIDENCE_CUES if has_any(q, cues)]
    if not evidence:
        evidence = ["published research findings", "observational evidence"]
    scientific = bool(ranked) or bool(
        has_any(q, ("scientific", "study", "studies", "علمي", "دراسات", "evidence", "ادلة"))
    )
    quality = (
        "peer-reviewed or primary sources preferred; preprints and web pages labelled"
        if scientific
        else "identified primary sources preferred"
    )
    fmt = "structured_report"
    for name, cues in FORMATS:
        if has_any(q, cues):
            fmt = name
            sig("report_format", name, cues[0])
            break
    assumptions: list[str] = []
    if not time.text:
        assumptions.append("no time window given: sources of any date are considered")
    if not geography:
        assumptions.append(
            "no geographic constraint given: findings from any region are considered"
        )
    if qtype == "effect" and len(concepts) >= 2:
        assumptions.append(
            f"'{concepts[0]}' is treated as the factor and '{concepts[1]}' as the outcome"
        )
    missing: list[MissingInfo] = []
    key = terms(q)
    if len(key) < 3:
        missing.append(
            MissingInfo(
                field="question",
                blocking=True,
                question_en="The research question is too short to define a scope. What exactly "
                "should be investigated?",
                question_ar="سؤال البحث قصير جدًا لتحديد النطاق. ما الذي يجب التحقيق فيه بالضبط؟",
            )
        )
    if not ranked:
        missing.append(
            MissingInfo(
                field="domain",
                blocking=False,
                question_en="Which scientific field does this question belong to?",
                question_ar="إلى أي مجال علمي ينتمي هذا السؤال؟",
            )
        )
    if not time.text:
        missing.append(
            MissingInfo(
                field="time",
                blocking=False,
                question_en="Is there a time window for the sources (for example, since 2020)?",
                question_ar="هل هناك فترة زمنية للمصادر (مثلًا منذ 2020)؟",
            )
        )
    geo_relevant = {
        "climate_environment",
        "agriculture_ecology",
        "earth_science",
        "medicine_health",
        "economics_social",
    }
    if not geography and geo_relevant & set(ranked):
        missing.append(
            MissingInfo(
                field="geography",
                blocking=False,
                question_en="Should the research focus on a particular region?",
                question_ar="هل يجب أن يركز البحث على منطقة معينة؟",
            )
        )
    objective = q.rstrip(" ?؟.")
    objectives = [f"Answer the research question as asked: {objective}"]
    if qtype == "effect" and len(concepts) >= 2:
        objectives.append(
            f"Collect evidence on whether and how {concepts[0]} affects "
            f"{concepts[1]}, with the conditions under which it was measured"
        )
    elif qtype == "comparison" and len(concepts) >= 2:
        objectives.append(f"Compare {concepts[0]} and {concepts[1]} on the evidence available")
    elif qtype == "mechanism":
        objectives.append("Identify proposed mechanisms and the evidence for each")
    elif qtype == "quantitative":
        objectives.append("Collect reported quantitative values with their units and methods")
    objectives.append("Identify contradictions, gaps and limitations in the available sources")
    return ResearchSpec(
        original_question=original,
        question=q,
        language=lang,
        question_type=qtype,
        objectives=objectives,
        domain=domain,
        concepts=concepts,
        time=time,
        geography=geography,
        evidence_types_required=evidence,
        source_quality_required=quality,
        assumptions=assumptions,
        missing_information=missing,
        report_format=fmt,
        content_trust=content.summary(original),
        signals=signals,
    )
