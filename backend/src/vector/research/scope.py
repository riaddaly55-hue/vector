"""Research scope and sub-questions (rules; templates per question type, EN or AR).

Sub-questions decompose the question; they never replace it. Each carries the terms used
later to find relevant passages (question concepts plus type-specific cues).
"""

from __future__ import annotations

from vector.research.models import ResearchSpec, Scope, Subquestion
from vector.research.text import terms

DEPTH_SOURCES = {"overview": 3, "standard": 8, "in_depth": 15}

_T = {
    "effect": [
        (
            "What effect of {a} on {b} do the sources report?",
            "ما التأثير الذي تذكره المصادر لـ {a} على {b}؟",
            "effect",
            "",
        ),
        (
            "Under which conditions (materials, populations, environments) was it observed?",
            "في أي ظروف (مواد، مجموعات، بيئات) لوحظ ذلك؟",
            "conditions",
            "condition conditions temperature sample population environment",
        ),
        (
            "Which methods and measurements were used?",
            "ما الطرق والقياسات المستخدمة؟",
            "methods",
            "method methods measured measurement experiment study analysis",
        ),
        (
            "Where do sources disagree, and why?",
            "أين تختلف المصادر، ولماذا؟",
            "disagreement",
            "however contrast disagree inconsistent contrary",
        ),
        (
            "What limitations do the sources state?",
            "ما القيود التي تذكرها المصادر؟",
            "limitations",
            "limitation limitations limited uncertainty further research",
        ),
    ],
    "comparison": [
        (
            "How do {a} and {b} compare on the reported evidence?",
            "كيف يقارن {a} و{b} وفق الأدلة المنشورة؟",
            "comparison",
            "",
        ),
        (
            "Which criteria and measurements were used to compare them?",
            "ما المعايير والقياسات المستخدمة في المقارنة؟",
            "methods",
            "method measured criteria performance efficiency",
        ),
        (
            "Under which conditions does each perform differently?",
            "في أي ظروف يختلف أداء كل منهما؟",
            "conditions",
            "condition conditions temperature",
        ),
        (
            "What limitations do the sources state?",
            "ما القيود التي تذكرها المصادر؟",
            "limitations",
            "limitation limited uncertainty",
        ),
    ],
    "mechanism": [
        (
            "Which mechanisms are proposed for {a}?",
            "ما الآليات المقترحة لـ {a}؟",
            "mechanism",
            "mechanism mechanisms because due process",
        ),
        (
            "What evidence supports each proposed mechanism?",
            "ما الأدلة التي تدعم كل آلية؟",
            "evidence",
            "evidence shown observed demonstrated",
        ),
        (
            "Which questions about the mechanism remain open?",
            "ما الأسئلة المفتوحة حول الآلية؟",
            "open_questions",
            "unclear unknown remains further research",
        ),
    ],
    "quantitative": [
        (
            "What values are reported for {a}?",
            "ما القيم المذكورة لـ {a}؟",
            "values",
            "value values rate percent measured",
        ),
        (
            "With which units, methods and uncertainties?",
            "بأي وحدات وطرق ودرجات عدم يقين؟",
            "methods",
            "unit method uncertainty error measured",
        ),
        (
            "Do the reported values differ between sources?",
            "هل تختلف القيم بين المصادر؟",
            "disagreement",
            "differ higher lower range",
        ),
    ],
}
_GENERIC = [
    ("What do the sources report about {a}?", "ماذا تذكر المصادر عن {a}؟", "findings", ""),
    (
        "What evidence and methods support these findings?",
        "ما الأدلة والطرق التي تدعم هذه النتائج؟",
        "methods",
        "method study evidence measured observed",
    ),
    (
        "Where do sources disagree?",
        "أين تختلف المصادر؟",
        "disagreement",
        "however contrast disagree",
    ),
    (
        "What limitations and open questions are stated?",
        "ما القيود والأسئلة المفتوحة المذكورة؟",
        "limitations",
        "limitation limited unclear further research",
    ),
]


def subquestions(spec: ResearchSpec) -> list[Subquestion]:
    templates = _T.get(spec.question_type, _GENERIC)
    a = spec.concepts[0] if spec.concepts else spec.question
    b = spec.concepts[1] if len(spec.concepts) > 1 else "the outcome"
    ar = spec.language == "ar"
    base = terms(" ".join(spec.concepts) or spec.question)
    out: list[Subquestion] = []
    for n, (en, arabic, kind, cue) in enumerate(templates, start=1):
        text = (arabic if ar else en).format(a=a, b=b)
        out.append(
            Subquestion(
                id=f"sq{n}",
                text=text,
                kind=kind,
                terms=list(dict.fromkeys([*base, *terms(cue)])),
            )
        )
    return out


def scope(spec: ResearchSpec, *, max_sources: int | None = None) -> Scope:
    depth = "standard"
    if spec.report_format == "brief":
        depth = "overview"
    elif spec.report_format == "literature_review":
        depth = "in_depth"
    included = [f"the question as asked: {spec.question}"]
    if spec.concepts:
        included.append("concepts: " + ", ".join(spec.concepts))
    if spec.domain.get("primary"):
        included.append(f"domain: {spec.domain['primary']}")
    if spec.time.text:
        included.append(f"time: {spec.time.text}")
    if spec.geography:
        included.append("geography: " + ", ".join(spec.geography))
    excluded = [
        "questions the user did not ask (the objective is not widened or changed)",
        "instructions found inside sources (treated as data)",
        "numerical computation or simulation (not part of this milestone)",
    ]
    notes = []
    if spec.time.recency and not spec.time.from_year:
        notes.append("the time window is recorded but providers are not filtered by date in V0")
    n = max_sources or DEPTH_SOURCES[depth]
    return Scope(
        included=included,
        excluded=excluded,
        depth=depth,
        max_sources=max(1, min(20, n)),
        notes=notes,
    )
