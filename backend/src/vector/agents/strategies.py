"""Which specialists an objective needs, and in what order.

``detect`` reads the objective (Arabic or English) plus the deterministic reasoning
representation and returns task categories with the signals behind each one. Only categories
with evidence are returned; when nothing matches, a single ``research`` category is used and
labelled as a fallback - the Coordinator never assigns every agent "just in case".

Strategies turn the selected categories into dependency edges:

| strategy | edges |
|---|---|
| ``parallel_independent`` | none between specialists |
| ``sequential`` | specialists in a fixed order, each after the previous |
| ``research_then_science`` | research -> science |
| ``math_then_verification`` | mathematics -> verification (verification is always last) |
| ``programming_then_verification`` | programming -> verification |
| ``engineering_with_support`` | mathematics/science/data/programming/research -> engineering |
| ``programming_with_support`` | research/science/mathematics/data -> programming |

Planning, when selected, runs after all other specialists; verification after everything.
"""

from __future__ import annotations

import itertools
import re
from dataclasses import dataclass
from typing import Any

ORDER = (
    "research",
    "science",
    "mathematics",
    "data_analysis",
    "programming",
    "engineering",
    "planning",
)

_LEX: dict[str, re.Pattern[str]] = {
    "research": re.compile(
        r"(?i)\b(research|literature|sources?|papers?|studies|study|evidence|citations?|"
        r"state of the art|review of)\b|بحث|ابحث|مصادر|دراسات|ابحاث|أبحاث|ادبيات|أدبيات|مراجع"
    ),
    "science": re.compile(
        r"(?i)\b(hypothes[ie]s|experiments?|physics|chemistry|biology|scientific|theory|"
        r"phenomenon|mechanism|molecules?|quantum|thermodynamic\w*|discovery|knowledge gaps?|"
        r"competing explanations)\b|فرضي|تجرب|فيزياء|فجو[ةه] معرفي|اكتشاف|"
        r"كيمياء|احياء|أحياء|علمي|نظري|ظاهر"
    ),
    "mathematics": re.compile(
        r"(?i)\b(equations?|integrals?|derivatives?|prove|proof|theorem|calculate|solve|"
        r"formula|matri(?:x|ces)|probabilit\w*)\b|معادل|تكامل|مشتق|برهن|اثبت|أثبت|احسب|"
        r"صيغ|مصفوف|احتمال"
    ),
    "engineering": re.compile(
        r"(?i)\b(design|requirements?|load|tolerances?|architecture|bridge|circuit|"
        r"scalab\w*|throughput|latency|structural|mechanical|electrical|dampers?|damping|"
        r"stiffness|axial(?:ly)?|tie rod|lumped thermal|energy (?:use|efficiency|consumption))\b|"
        r"تصميم|صمم|متطلبات|حمول|هندس|دائر|انشائي|إنشائي|مخمد|كفاءة الطاقة|استهلاك الطاقة"
    ),
    "programming": re.compile(
        r"(?i)\b(code|bug|function|api|refactor|python|typescript|javascript|compile|"
        r"deploy|unit tests?|stack trace|endpoint|repository|\w+\.(?:py|ts|tsx|js))\b|"
        r"كود|برمج|دال[ةه] برمجي|شيفر"
    ),
    "data_analysis": re.compile(
        r"(?i)\b(data(?:set)?|statistic\w*|correlat\w*|trends?|csv|regression|averages?|"
        r"distribution|survey results)\b|بيانات|احصا|إحصا|ارتباط|اتجاه|متوسط"
    ),
    "planning": re.compile(
        r"(?i)\b(plan|roadmap|steps|schedule|milestones?|organi[sz]e|phases)\b|خط[ةه]|خطوات|"
        r"جدول زمني|مراحل|نظم"
    ),
}
_CLASS_HINT = {
    "mathematical": "mathematics",
    "scientific_hypothesis": "science",
    "design_constraint": "engineering",
    "planning": "planning",
}


@dataclass
class Detection:
    categories: list[str]
    signals: dict[str, list[str]]
    fallback: bool = False


def detect(objective: str, rep: Any | None = None) -> Detection:
    signals: dict[str, list[str]] = {}
    for cat, pat in _LEX.items():
        hits = sorted({m.group(0).strip().lower() for m in pat.finditer(objective)})
        if hits:
            signals.setdefault(cat, []).extend(f"word: {h}" for h in hits[:5])
    if rep is not None:
        hint = _CLASS_HINT.get(rep.classification.primary)
        if hint:
            signals.setdefault(hint, []).append(f"reasoning class: {rep.classification.primary}")
        # a formula is a mathematics signal, except in code-centred objectives where
        # "f(x)"-like text is usually a call, not an equation
        if rep.expressions and "programming" not in signals:
            signals.setdefault("mathematics", []).append(f"{len(rep.expressions)} expression(s)")
    cats = [c for c in ORDER if c in signals]
    if not cats:
        return Detection(["research"], {"research": ["fallback: no specific signal"]}, True)
    return Detection(cats, signals)


STRATEGIES: dict[str, str] = {
    "parallel_independent": "specialists run independently (bounded concurrency)",
    "sequential": "specialists run one after another in a fixed order",
    "research_then_science": "research findings feed the scientific analysis",
    "math_then_verification": "mathematical formulation is checked by verification",
    "programming_then_verification": "programming proposals are checked by verification",
    "engineering_with_support": "supporting specialists feed the engineering analysis",
    "programming_with_support": "supporting specialists feed the programming analysis",
}


def choose(categories: list[str], requested: str | None = None) -> str:
    if requested is not None:
        if requested not in STRATEGIES:
            raise ValueError(f"unknown strategy {requested!r}")
        return requested
    specialists = [c for c in categories if c != "planning"]
    if "engineering" in specialists and len(specialists) > 1:
        return "engineering_with_support"
    if "programming" in specialists and len(specialists) > 1:
        return "programming_with_support"
    if "research" in specialists and "science" in specialists:
        return "research_then_science"
    if specialists == ["mathematics"]:
        return "math_then_verification"
    if specialists == ["programming"]:
        return "programming_then_verification"
    return "parallel_independent"


def edges(strategy: str, categories: list[str]) -> list[tuple[str, str]]:
    """(before, after) category pairs; verification is added by the Coordinator."""
    cats = [c for c in ORDER if c in categories]
    out: list[tuple[str, str]] = []
    if strategy == "sequential":
        out += list(itertools.pairwise(cats))
    elif strategy == "research_then_science":
        out.append(("research", "science"))
    elif strategy == "engineering_with_support":
        out += [(c, "engineering") for c in cats if c not in ("engineering", "planning")]
    elif strategy == "programming_with_support":
        out += [(c, "programming") for c in cats if c not in ("programming", "planning")]
    if "planning" in cats and strategy != "sequential":
        out += [(c, "planning") for c in cats if c != "planning"]
    return [e for e in dict.fromkeys(out) if e[0] in cats and e[1] in cats]
