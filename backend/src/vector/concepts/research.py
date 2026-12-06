"""Research tasks for a concept investigation (Day 19.1).

A concept investigation asks the Research engine structured questions in five categories:

* ``existing_technologies``: what the candidate technology classes have demonstrated for each
  function;
* ``scientific_principles``: the principles and limits that govern the concept (and any
  conflict the assessment found);
* ``similar_systems``: published or existing systems similar to the concept;
* ``known_limitations``: limitations and failure modes of the candidate classes in the stated
  environment;
* ``open_questions``: the knowledge gaps of the assessment.

Tasks are *proposals*. Running one is a research run, which the user starts; the research
engine then retrieves sources only through its own Guardian-checked tools and source
restrictions. Evidence that comes back is imported with its full provenance (source, citation,
publication metadata, research run) and a relevance class against the task.

A research run searches the configured sources only. Its results never establish that a concept
is novel: the absence of a similar system in what was searched is not evidence of novelty.
"""

from __future__ import annotations

import re
from typing import Any

CATEGORIES = (
    "existing_technologies",
    "scientific_principles",
    "similar_systems",
    "known_limitations",
    "open_questions",
)
MAX_TASKS = 10
NOVELTY_NOTE = (
    "Searches cover only the configured sources and the local knowledge base; not finding a "
    "similar system is not evidence that the concept is novel. Novelty is not assessed."
)
_STOP = frozenset(
    re.findall(
        r"\w+",
        "the a an of for and or to in on with by from that this is are be it its at as which "
        "what how has have been can device system concept",
    )
)
_EXPECTED = {
    "existing_technologies": ["demonstrated performance", "test conditions", "scale"],
    "scientific_principles": ["established principle", "theoretical limit", "basis"],
    "similar_systems": ["existing implementation", "published design", "reported results"],
    "known_limitations": ["failure modes", "environmental limits", "degradation"],
    "open_questions": ["measurement", "experimental result", "review"],
}


def terms(text: str) -> list[str]:
    words = re.findall(r"[A-Za-z][A-Za-z0-9-]{2,}|[؀-ۿ]{3,}", text.lower())
    return list(dict.fromkeys(w for w in words if w not in _STOP))[:20]


def _q(lang: str, en: str, ar: str) -> str:
    return (ar if lang == "ar" else en)[:300]


def tasks(
    spec: dict[str, Any],
    assessment: dict[str, Any] | None,
    archs: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Structured research tasks (proposals) for the concept."""
    lang = spec.get("language", "en")
    title = spec["title"][:120]
    a = assessment or {}
    out: list[dict[str, Any]] = []

    def add(category: str, question: str, purpose: str, **links: list[str]) -> None:
        if len(out) >= MAX_TASKS:
            return
        out.append(
            {
                "id": f"RT{len(out) + 1}",
                "category": category,
                "question": question,
                "purpose": purpose,
                "links": {k: v for k, v in links.items() if v},
                "expected_evidence": _EXPECTED[category],
                "relevance_terms": terms(question),
                "status": "proposed",
                "research_id": None,
                "imported_evidence": [],
                "novelty_note": NOVELTY_NOTE,
            }
        )

    for t in a.get("technologies", [])[:3]:
        cands = [c["name"] for c in t["candidates"][:2]]
        if not cands:
            continue
        names = " and ".join(cands)
        add(
            "existing_technologies",
            _q(
                lang,
                f"How do {names} perform for: {t['text'][:160]}? (demonstrated performance)",
                f"ما الأداء الذي أظهرته تقنيات {names} من أجل: {t['text'][:160]}؟",
            ),
            f"evidence for the candidate classes of {t['requirement']}",
            requirements=[t["requirement"]],
            technologies=cands,
        )
    principles = [p for p in a.get("principles", []) if not str(p["id"]).startswith("D:")][:3]
    if principles:
        names = "; ".join(p["name"] for p in principles)
        add(
            "scientific_principles",
            _q(
                lang,
                f"{names}: which physical principles and limits govern {title}?",
                f"ما المبادئ والحدود الفيزيائية التي تحكم {title} ({names})؟",
            ),
            "the principles and theoretical limits the concept must respect",
            principles=[p["id"] for p in principles],
        )
    for c in a.get("conflicts", [])[:2]:
        add(
            "scientific_principles",
            _q(
                lang,
                f"{c['principle_name']}: what does it imply for a device that "
                f"'{c['matched'][:100]}'?",
                f"ماذا يعني {c['principle_name']} لجهاز '{c['matched'][:100]}'؟",
            ),
            "the established principle the stated concept conflicts with",
            principles=[c["principle"]],
        )
    add(
        "similar_systems",
        _q(
            lang,
            f"{title}: which existing or published systems are similar?",
            f"ما الأنظمة الموجودة أو المنشورة المشابهة لـ: {title}؟",
        ),
        "prior art and existing implementations (not a novelty search)",
    )
    env = " ".join(e["text"] for e in spec.get("environment", []))[:100]
    seen: set[str] = set()
    for arch in (archs or [])[:3]:
        classes = [
            c["name"]
            for c in arch["components"]
            if c.get("maturity") in ("established", "emerging", "research")
            and c["name"] not in seen
        ][:3]
        if not classes:
            continue
        seen.update(classes)
        names = ", ".join(classes)
        where = f" in {env}" if env else ""
        add(
            "known_limitations",
            _q(
                lang,
                f"{names}{where}: known limitations and failure modes?",
                f"ما القيود وأنماط الأعطال المعروفة لـ {names}{where}؟",
            ),
            f"limitations of the classes in {arch['id']} ({arch['name']})",
            architectures=[arch["id"]],
            technologies=classes,
        )
    for g in a.get("gaps", [])[:3]:
        add(
            "open_questions",
            _q(lang, g["text"][:280], g["text"][:280]),
            f"knowledge gap {g.get('id', '')} of the assessment",
            gaps=[g.get("id", "")],
        )
    return out


# Questions lead with the subject (technology classes, concept title, principle) because the
# research engine reads its subject from the first terms of the question.


def relevance(task: dict[str, Any], claim: str, source_relevance: str | None) -> tuple[str, str]:
    """Relevance class of one piece of research evidence for a task, with the reason. The
    research engine's own source class is kept; the task's terms decide between direct and
    indirect relevance."""
    tt = set(task.get("relevance_terms") or [])
    cw = set(terms(claim))
    overlap = sorted(tt & cw)
    share = len(overlap) / max(1, min(len(tt), 6))
    if source_relevance in ("weakly_related", "irrelevant"):
        return "indirect", f"source classed {source_relevance} by the research engine"
    if share >= 0.5 and source_relevance in (None, "directly_relevant"):
        return "direct", f"shares {', '.join(overlap[:6])} with the task"
    if source_relevance == "related_background" or share >= 0.25:
        return "related_background", (
            f"partial overlap ({', '.join(overlap[:6]) or 'none'}); source class "
            f"{source_relevance or 'unknown'}"
        )
    if not overlap:
        return "indirect", "no task term in the evidence"
    return "unclassified", "too little overlap to classify"
