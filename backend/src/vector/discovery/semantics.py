"""Scientific semantic understanding (Day 18): text → a structured *frame*.

From an English or Arabic problem description it extracts the objective and its type, the
variables (with their role: outcome, factor or condition), the stated relationships (source →
target, direction, and whether the text states causation or only association, as an
observation, a question or a supposition), measurements, constraints, and what is ambiguous
or missing. It works by explicit linguistic patterns, so every extracted element carries the
sentence and the cue it came from (``grounding``) and nothing is inferred that the text does
not say. A model may add to the frame (``modelassist``), but its additions are checked against
the text and labelled.

``draft_spec`` turns a frame into a ``discovery.problem.v0`` draft. Statements from the text
become ``assumption`` items (an observation reported in a problem description is not yet
knowledge: the user classifies it), suppositions become ``hypothesis`` items, and questions
become open questions. Nothing is run.
"""

from __future__ import annotations

import re
from typing import Any

from vector.memory.text import language as detect_language

SCHEMA = "discovery.semantics.v1"
MAX_SENTENCES = 80
MAX_VARIABLES = 24

_SENT = re.compile(r"(?<=[.!?؟؛;])\s+|\n+")
_NUM = re.compile(r"(?<![\w.])-?\d+(?:[.,]\d+)?(?:\s*[eE]-?\d+)?")
_UNIT = (
    r"(?:°\s?[CFK]|K|C|%|ppm|ppb|mol(?:/l|/L)?|M|mM|µM|uM|nm|µm|um|mm|cm|m|km|mg|g|kg|"
    r"ms|s|min|h|hr|hours?|days?|Hz|kHz|MHz|GHz|Pa|kPa|MPa|GPa|bar|atm|J|kJ|eV|W|kW|MW|"
    r"V|mV|A|mA|N|kN|L|mL|ml|rpm|dB|°|مئوية|كلفن|ثانية|دقيقة|ساعة|يوم|متر|كغ|غرام|بار)"
)
_MEASURE = re.compile(
    r"(?P<v>-?\d+(?:[.,]\d+)?)\s*(?:±\s*(?P<u>\d+(?:[.,]\d+)?)\s*)?(?P<unit>" + _UNIT + r")(?![\w])"
)

# ---- English ----------------------------------------------------------------------------------

_EN_STOP = {
    "the",
    "a",
    "an",
    "this",
    "that",
    "these",
    "those",
    "it",
    "its",
    "they",
    "we",
    "our",
    "i",
    "is",
    "are",
    "was",
    "were",
    "be",
    "been",
    "being",
    "of",
    "in",
    "on",
    "at",
    "by",
    "for",
    "with",
    "as",
    "to",
    "from",
    "and",
    "or",
    "but",
    "if",
    "when",
    "while",
    "than",
    "then",
    "so",
    "do",
    "does",
    "did",
    "not",
    "no",
    "can",
    "could",
    "may",
    "might",
    "will",
    "would",
    "should",
    "must",
    "which",
    "what",
    "why",
    "how",
    "who",
    "whether",
    "observed",
    "found",
    "seems",
    "appears",
    "suspect",
    "think",
    "believe",
    "also",
    "very",
    "more",
    "less",
    "higher",
    "lower",
    "increasing",
    "decreasing",
    "rising",
    "falling",
    "greater",
    "smaller",
    "larger",
    "high",
    "low",
    "some",
    "many",
    "much",
    "there",
    "here",
    "has",
    "have",
    "had",
    "between",
    "across",
    "under",
    "over",
    "about",
    "into",
    "during",
    "after",
    "before",
    "strongly",
    "weakly",
    "significantly",
    "clearly",
    "often",
    "usually",
    "always",
    "all",
    "any",
    "each",
    "both",
    "either",
    "only",
    "just",
    "however",
    "therefore",
    "thus",
    "hence",
    "increase",
    "decrease",
    "effect",
    "impact",
    "influence",
    "change",
    "changes",
    "level",
    "levels",
    "amount",
    "rate",
    "per",
    "us",
    "you",
    "data",
    "results",
    "study",
    "studies",
    "experiment",
    "experiments",
    "measured",
    "measurements",
    "show",
    "shows",
    "showed",
    "suggest",
    "suggests",
    "indicate",
    "indicates",
    "report",
    "reports",
    "reported",
    "reduction",
    "rise",
    "drop",
    "lead",
    "leads",
    "result",
    "cause",
    "causes",
    "above",
    "below",
    "stay",
    "stays",
    "exceed",
    "exceeds",
    "around",
    "approximately",
    "near",
    "beyond",
    "up",
    "down",
    "value",
    "equal",
    "equals",
    "reach",
    "reaches",
}
_EN_QUESTION = re.compile(
    r"^\s*(why|how|what|which|does|do|did|is|are|can|could|will|would|should|whether)\b", re.I
)
_EN_GOAL = re.compile(
    r"\b(we want to|we need to|our goal|the goal|the aim|aim is|objective is|we aim|"
    r"determine|find out|explain|investigate|identify|predict|estimate|optimi[sz]e|compare)\b",
    re.I,
)
_EN_SUPPOSE = re.compile(
    r"\b(we suspect|we think|we believe|we hypothesi[sz]e|hypothesis|perhaps|maybe|possibly|"
    r"might|may be|could be|presumably|it is possible)\b",
    re.I,
)
_EN_UP = r"(?:increases?|increased|rises?|rose|grows?|grew|goes up|went up|improves?)"
_EN_DOWN = r"(?:decreases?|decreased|falls?|fell|drops?|dropped|declines?|declined|goes down)"
_EN_CAUSE = (
    r"(?:causes?|caused|leads? to|led to|results? in|resulted in|drives?|drove|induces?|"
    r"induced|produces?|produced|triggers?|triggered)"
)
_EN_AFFECT = (
    r"(?:affects?|affected|influences?|influenced|impacts?|impacted|controls?|controlled|"
    r"determines?|determined|modulates?|modulated|regulates?|regulated|changes?|changed)"
)
_EN_RAISE = r"(?:raises?|raised|boosts?|boosted|enhances?|enhanced|accelerates?|accelerated|increases?|increased|improves?|improved)"  # noqa: E501
_EN_LOWER = r"(?:reduces?|reduced|lowers?|lowered|inhibits?|inhibited|suppresses?|suppressed|decreases?|decreased|slows?|slowed|limits?|limited)"  # noqa: E501
_EN_ADJ_UP = re.compile(
    r"^\s*(?:an?\s+)?(?:higher|more|greater|larger|increased|increasing|an increase in|"
    r"a rise in)\b",
    re.I,
)
_EN_ADJ_DOWN = re.compile(
    r"^\s*(?:an?\s+)?(?:lower|less|fewer|smaller|reduced|decreasing|a decrease in|"
    r"a reduction in|a drop in)\b",
    re.I,
)

# (regex, direction, claim_type, order) - order "ba": pre is the target, post the source
_EN_PATTERNS: list[tuple[re.Pattern[str], str, str, str]] = [
    (
        re.compile(
            r"\b(?:has|have|had|shows?|showed)\s+no\s+(?:effect|influence|impact)\s+on\b", re.I
        ),
        "null",
        "causal",
        "ab",
    ),
    (re.compile(r"\b(?:does|do|did)\s+not\s+" + _EN_AFFECT + r"\b", re.I), "null", "causal", "ab"),
    (
        re.compile(
            r"\bno\s+(?:significant\s+)?(?:effect|association|correlation|relationship|relation|link)\s+between\b",
            re.I,
        ),
        "null",
        "associational",
        "between",
    ),
    (
        re.compile(r"\b(?:is|are|was|were)\s+not\s+(?:correlated|associated)\s+with\b", re.I),
        "null",
        "associational",
        "ba",
    ),
    (re.compile(r"\b" + _EN_UP + r"\s+(?:with|as)\b", re.I), "increase", "associational", "ba"),
    (re.compile(r"\b" + _EN_DOWN + r"\s+(?:with|as)\b", re.I), "decrease", "associational", "ba"),
    (
        re.compile(
            r"\b(?:is|are|was|were)\s+positively\s+(?:correlated|associated)\s+with\b", re.I
        ),
        "increase",
        "associational",
        "ab",
    ),
    (
        re.compile(
            r"\b(?:is|are|was|were)\s+negatively\s+(?:correlated|associated)\s+with\b", re.I
        ),
        "decrease",
        "associational",
        "ab",
    ),
    (
        re.compile(r"\b(?:is|are|was|were)\s+(?:correlated|associated|linked)\s+with\b", re.I),
        "unspecified",
        "associational",
        "ab",
    ),
    (
        re.compile(
            r"\b(?:relationship|relation|association|correlation|link|connection)\s+between\b", re.I
        ),
        "unspecified",
        "associational",
        "between",
    ),
    (
        re.compile(r"\b(?:effect|impact|influence|role)\s+of\b", re.I),
        "unspecified",
        "causal",
        "of_on",
    ),
    (re.compile(r"\bdepends?\s+on\b", re.I), "unspecified", "unspecified", "ba"),
    (re.compile(r"\b" + _EN_CAUSE + r"\b", re.I), "unspecified", "causal", "ab"),
    (re.compile(r"\b" + _EN_RAISE + r"\b(?!\s+(?:with|as)\b)", re.I), "increase", "causal", "ab"),
    (re.compile(r"\b" + _EN_LOWER + r"\b(?!\s+(?:with|as)\b)", re.I), "decrease", "causal", "ab"),
    (re.compile(r"\b" + _EN_AFFECT + r"\b", re.I), "unspecified", "causal", "ab"),
]

# ---- Arabic -----------------------------------------------------------------------------------

_AR_STOP = {
    "في",
    "على",
    "من",
    "إلى",
    "الى",
    "عن",
    "مع",
    "عند",
    "بين",
    "هذا",
    "هذه",
    "ذلك",
    "تلك",
    "هو",
    "هي",
    "هم",
    "نحن",
    "أن",
    "ان",
    "إن",
    "قد",
    "لقد",
    "كان",
    "كانت",
    "يكون",
    "تكون",
    "ما",
    "ماذا",
    "لماذا",
    "كيف",
    "هل",
    "أي",
    "التي",
    "الذي",
    "الذين",
    "كل",
    "بعض",
    "لا",
    "لم",
    "لن",
    "ثم",
    "أو",
    "او",
    "و",
    "ف",
    "ب",
    "ل",
    "زيادة",
    "ارتفاع",
    "انخفاض",
    "نقص",
    "كلما",
    "عندما",
    "حيث",
    "أيضا",
    "جدا",
    "أكثر",
    "أقل",
    "نلاحظ",
    "لاحظنا",
    "وجدنا",
    "يبدو",
    "نعتقد",
    "نظن",
    "ربما",
    "العلاقة",
    "تأثير",
    "أثر",
    "دور",
    "مستوى",
    "معدل",
}
_AR_QUESTION = re.compile(r"^\s*(لماذا|كيف|ما|ماذا|هل|أي|ايّ|أيّ|متى)\b|[؟?]\s*$")
_AR_GOAL = re.compile(r"(نريد|نود|نهدف|الهدف|هدفنا|نحاول|تحديد|تفسير|نفسر|التنبؤ|مقارنة|تحسين)")
_AR_SUPPOSE = re.compile(r"(نعتقد|نظن|نفترض|نشك|ربما|قد يكون|من المحتمل|فرضية|يحتمل)")
_AR_UP_V = r"(?:يزداد|يزيد|تزداد|تزيد|يرتفع|ترتفع|يتحسن|تتحسن)"
_AR_DOWN_V = r"(?:يقل|يقلّ|تقل|تقلّ|ينخفض|تنخفض|يتناقص|تتناقص|ينقص|تنقص|يتراجع|تتراجع)"
_AR_CAUSE_V = r"(?:يسبب|تسبب|يسبّب|تسبّب|يؤدي\s+إلى|تؤدي\s+إلى|يؤدي\s+الى|تؤدي\s+الى)"
_AR_AFFECT_V = r"(?:يؤثر|تؤثر|يتحكم|تتحكم)"
_AR_ON = r"(?:على|في|ب)"
_AR_PATTERNS: list[tuple[re.Pattern[str], str, str]] = [
    # كلما زاد A زاد/قل B
    (
        re.compile(
            r"كلما\s+(?:زاد|ازداد|ارتفع|زادت|ارتفعت)\s+(?P<a>.+?)\s+(?:زاد|ازداد|ارتفع|زادت|ارتفعت|يزداد|يزيد|تزداد|تزيد)\s+(?P<b>.+)"
        ),
        "increase",
        "associational",
    ),
    (
        re.compile(
            r"كلما\s+(?:زاد|ازداد|ارتفع|زادت|ارتفعت)\s+(?P<a>.+?)\s+(?:قل|قلت|انخفض|انخفضت|نقص|نقصت|يقل|تقل|ينخفض|تنخفض)\s+(?P<b>.+)"
        ),
        "decrease",
        "associational",
    ),
    (
        re.compile(r"لا\s+" + _AR_AFFECT_V + r"\s+(?P<a>.+?)\s+" + _AR_ON + r"\s*(?P<b>.+)"),
        "null",
        "causal",
    ),
    (
        re.compile(r"لا\s+(?:توجد|يوجد)\s+(?:علاقة|ارتباط)\s+بين\s+(?P<a>.+?)\s+و\s*(?P<b>.+)"),
        "null",
        "associational",
    ),
    (
        re.compile(
            _AR_UP_V + r"\s+(?P<b>.+?)\s+(?:مع|بزيادة|بارتفاع)\s+(?:زيادة\s+|ارتفاع\s+)?(?P<a>.+)"
        ),
        "increase",
        "associational",
    ),
    (
        re.compile(
            _AR_DOWN_V + r"\s+(?P<b>.+?)\s+(?:مع|بزيادة|بارتفاع)\s+(?:زيادة\s+|ارتفاع\s+)?(?P<a>.+)"
        ),
        "decrease",
        "associational",
    ),
    (
        re.compile(r"(?:يرتبط|ترتبط)\s+(?P<b>.+?)\s+(?:ب|مع\s+)(?P<a>.+)"),
        "unspecified",
        "associational",
    ),
    (
        re.compile(r"(?:العلاقة|علاقة|الارتباط)\s+بين\s+(?P<a>.+?)\s+و\s*(?P<b>.+)"),
        "unspecified",
        "associational",
    ),
    (
        re.compile(r"(?:أثر|اثر|تأثير|تاثير|دور)\s+(?P<a>.+?)\s+" + _AR_ON + r"\s*(?P<b>.+)"),
        "unspecified",
        "causal",
    ),
    (
        re.compile(r"(?P<a>.+?)\s+" + _AR_CAUSE_V + r"\s+(?:زيادة\s+|ارتفاع\s+)(?P<b>.+)"),
        "increase",
        "causal",
    ),
    (
        re.compile(r"(?P<a>.+?)\s+" + _AR_CAUSE_V + r"\s+(?:انخفاض\s+|نقص\s+|تراجع\s+)(?P<b>.+)"),
        "decrease",
        "causal",
    ),
    (re.compile(r"(?P<a>.+?)\s+" + _AR_CAUSE_V + r"\s+(?P<b>.+)"), "unspecified", "causal"),
    (
        re.compile(r"^\s*" + _AR_AFFECT_V + r"\s+(?P<a>.+?)\s+" + _AR_ON + r"\s+(?P<b>.+)"),
        "unspecified",
        "causal",
    ),
    (
        re.compile(r"(?P<a>.+?)\s+" + _AR_AFFECT_V + r"\s+" + _AR_ON + r"\s+(?P<b>.+)"),
        "unspecified",
        "causal",
    ),
    (
        re.compile(_AR_AFFECT_V + r"\s+(?P<a>.+?)\s+" + _AR_ON + r"\s+(?P<b>.+)"),
        "unspecified",
        "causal",
    ),
]
_AR_CLITIC = re.compile(r"^(?:و|ف|ب|ل)(?=ال)")

# ---- ambiguity ----------------------------------------------------------------------------------

_VAGUE = re.compile(
    r"\b(some|several|many|a lot|lots|significant(?:ly)?|substantial(?:ly)?|considerabl[ey]|"
    r"often|sometimes|usually|a bit|slightly|strongly|high|low|large|small|fast|slow)\b|"
    r"(بعض|كثير|كثيرا|غالبا|أحيانا|بشكل كبير|بشكل ملحوظ|قليلا|مرتفع|منخفض)",
    re.I,
)
_PRONOUN_START = re.compile(r"^\s*(it|this|that|they|these|those|هذا|هذه|ذلك|هو|هي)\b", re.I)
_COMPARE_NO_BASE = re.compile(
    r"\b(better|worse|improved|more efficient|less efficient)\b(?![^.]*\b(than|compared|vs\.?|versus)\b)",  # noqa: E501
    re.I,
)
_CONSTRAINT = re.compile(
    r"\b(must|must not|cannot|can't|should not|required|at most|at least|no more than|"
    r"less than|more than|below|above|between|within|up to|limited to|budget)\b|"
    r"(يجب|لا يجوز|لا يمكن|على الأقل|على الأكثر|لا يتجاوز|أقل من|أكثر من|بين|ضمن|حد أقصى|ميزانية)",
    re.I,
)
_CONDITION = re.compile(
    r"\b(at|under|in|for|during)\s+(?:a\s+|the\s+)?(?:constant\s+|fixed\s+)?"
    r"(?P<what>[a-z][a-z ]{1,30}?)\s+(?:of\s+)?-?\d",
    re.I,
)

_MESSAGES = {
    "direction_unspecified": (
        "The direction of the relationship between {a} and {b} is not stated.",
        "اتجاه العلاقة بين {a} و{b} غير محدد.",
    ),
    "causal_language": (
        "The text states that {a} causes or affects {b}, but not how this was established "
        "(experiment, observation or model).",
        "يذكر النص أن {a} يسبب {b} أو يؤثر فيه دون بيان كيف ثبت ذلك (تجربة أم ملاحظة أم نموذج).",
    ),
    "vague_quantity": (
        "Vague quantity '{w}' without a number.",
        "كمية غامضة '{w}' دون رقم.",
    ),
    "unclear_reference": (
        "Sentence starts with '{w}', whose reference may be unclear.",
        "تبدأ الجملة بـ '{w}' وقد يكون المرجع غير واضح.",
    ),
    "missing_unit": ("The number {w} has no unit.", "الرقم {w} بلا وحدة."),
    "comparison_without_baseline": (
        "'{w}' compared with what? No baseline is given.",
        "'{w}' مقارنة بماذا؟ لم يُذكر خط أساس.",
    ),
    "no_objective": (
        "No explicit question or objective was found.",
        "لم يُعثر على سؤال أو هدف صريح.",
    ),
    "no_outcome": (
        "No outcome variable could be identified.",
        "لم يمكن تحديد متغير النتيجة.",
    ),
    "no_data": (
        "No data or measurements are given for {a} and {b}.",
        "لا توجد بيانات أو قياسات لـ {a} و{b}.",
    ),
    "no_conditions": (
        "The conditions (range, population, setting) are not stated.",
        "لم تُذكر الظروف (المدى، العينة، البيئة).",
    ),
    "no_uncertainty": (
        "Measurements are given without uncertainty.",
        "القياسات مذكورة دون عدم يقين.",
    ),
    "no_relationship": (
        "No relationship between variables could be identified in the text.",
        "لم يمكن تحديد علاقة بين متغيرات في النص.",
    ),
}


def _msg(kind: str, lang: str, **kw: str) -> str:
    en, ar = _MESSAGES[kind]
    return (ar if lang == "ar" else en).format(**kw)


def sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENT.split(text) if s and s.strip()][:MAX_SENTENCES]


def ident(label: str, taken: set[str]) -> str:
    """A spec identifier for a variable label (``^[A-Za-z][A-Za-z0-9_]{0,23}$``)."""
    base = re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")
    if not base or not base[0].isalpha():
        base = "v"
    base = base[:20]
    if base == "v" or base in taken:
        n = 1
        while f"{base}{n}" in taken:
            n += 1
        base = f"{base}{n}"
    return base


def _np_en(words: list[str], *, take: str) -> str:
    """The noun phrase at the end (take="tail") or start (take="head") of a word list."""
    seq = words if take == "head" else list(reversed(words))
    out: list[str] = []
    started = False
    for w in seq:
        lw = w.lower().strip(",.:;()\"'?!؟")
        if not lw:
            continue
        if not re.fullmatch(r"[a-z][a-z0-9\-]*", lw) or lw in _EN_STOP:
            if started:
                break
            if take == "head" and lw in _EN_STOP:
                continue  # skip leading determiners / adjectives
            if take == "tail" and lw in _EN_STOP:
                break
            continue
        started = True
        out.append(lw)
        if len(out) == 3:
            break
    if take == "tail":
        out.reverse()
    return " ".join(out)


def _np_ar(text: str) -> str:
    out: list[str] = []
    for w in text.split():
        w = w.strip("،,.؟?!:؛;()\"'")
        w = _AR_CLITIC.sub("", w)
        if not w or w in _AR_STOP or _NUM.fullmatch(w):
            if out:
                break
            continue
        out.append(w)
        if len(out) == 3:
            break
    return " ".join(out)


def _direction_from_adjectives(pre: str, post: str, base: str) -> str:
    pre_tail = " ".join(pre.split()[-4:])
    a_down = bool(re.search(r"\b(lower|less|fewer|smaller|reduced|decreasing)\b", pre_tail, re.I))
    b_up = _EN_ADJ_UP.search(post) is not None
    b_down = _EN_ADJ_DOWN.search(post) is not None
    if base != "unspecified" and not (b_up or b_down):
        b_up, b_down = base == "increase", base == "decrease"
    if not (b_up or b_down):
        return base
    if a_down:
        return "decrease" if b_up else "increase"
    return "increase" if b_up else "decrease"


def _relations_en(s: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for rx, direction, claim, order in _EN_PATTERNS:
        for m in rx.finditer(s):
            pre, post = s[: m.start()], s[m.end() :]
            if order == "between":
                parts = re.split(r"\s+and\s+", post, maxsplit=1)
                if len(parts) < 2:
                    continue
                a = _np_en(parts[0].split(), take="head")
                b = _np_en(parts[1].split(), take="head")
            elif order == "of_on":
                parts = re.split(r"\s+on\s+", post, maxsplit=1)
                if len(parts) < 2:
                    continue
                a = _np_en(parts[0].split(), take="head")
                b = _np_en(parts[1].split(), take="head")
            else:
                left = _np_en(pre.split(), take="tail")
                right = _np_en(post.split(), take="head")
                a, b = (right, left) if order == "ba" else (left, right)
                if claim == "causal" and order == "ab":
                    direction = _direction_from_adjectives(pre, post, direction)
            if a and b and a != b:
                found.append(
                    {
                        "source": a,
                        "target": b,
                        "direction": direction,
                        "claim_type": claim,
                        "cue": m.group(0).strip(),
                    }
                )
        if found:
            break  # the first (most specific) matching pattern wins for a sentence
    return found


def _relations_ar(s: str) -> list[dict[str, Any]]:
    for rx, direction, claim in _AR_PATTERNS:
        m = rx.search(s)
        if not m:
            continue
        a, b = _np_ar(m.group("a")), _np_ar(m.group("b"))
        if a and b and a != b:
            cue = s[m.start() : m.start() + 24].split()[0]
            return [
                {"source": a, "target": b, "direction": direction, "claim_type": claim, "cue": cue}
            ]
    return []


def _objective_type(text: str) -> str:
    t = text.lower()
    rules = (
        ("explain", r"\b(why|explain|cause of|reason|mechanism)\b|لماذا|تفسير|نفسر|سبب|آلية"),
        ("predict", r"\b(predict|forecast|estimate|extrapolat)\w*|تنبؤ|نتنبأ|توقع|تقدير"),
        ("compare", r"\b(compare|which (?:of|model|one)|versus|vs\.?)\b|مقارنة|أي النموذجين|أيهما"),
        (
            "optimise",
            r"\b(optimi[sz]e|maximi[sz]e|minimi[sz]e|best|improve)\w*|تحسين|أفضل|تعظيم|تقليل",
        ),
        (
            "test",
            r"^\s*(does|do|is|are|can|whether)\b|^\s*هل|\bwhether\b|اختبار|"
            r"\beffect of\b|تأثير|أثر",
        ),
    )
    for name, rx in rules:
        if re.search(rx, t):
            return name
    return "describe"


def understand(text: str, *, language: str | None = None) -> dict[str, Any]:
    text = text.strip()[:20_000]
    lang = language or detect_language(text)
    lang = "ar" if lang == "ar" else "en"
    sents = sentences(text)
    labels: dict[str, dict[str, Any]] = {}
    rels: list[dict[str, Any]] = []
    objective = ""
    objective_sentence = None
    constraints: list[dict[str, Any]] = []
    measurements: list[dict[str, Any]] = []
    ambiguities: list[dict[str, Any]] = []

    def var(label: str, idx: int) -> str:
        e = labels.setdefault(label, {"label": label, "sentences": [], "roles": set()})
        if idx not in e["sentences"]:
            e["sentences"].append(idx)
        return label

    for idx, s in enumerate(sents):
        is_ar = bool(re.search(r"[؀-ۿ]", s))
        question = bool(re.search(r"[?؟]\s*$", s)) or bool(
            (_AR_QUESTION if is_ar else _EN_QUESTION).search(s)
        )
        goal = bool((_AR_GOAL if is_ar else _EN_GOAL).search(s))
        if not objective and (question or goal):
            objective, objective_sentence = s, idx
        supposed = bool((_AR_SUPPOSE if is_ar else _EN_SUPPOSE).search(s))
        asserted_as = "question" if question else "supposition" if supposed else "observation"
        for r in _relations_ar(s) if is_ar else _relations_en(s):
            src, tgt = var(r["source"], idx), var(r["target"], idx)
            labels[src]["roles"].add("factor")
            labels[tgt]["roles"].add("outcome")
            rels.append(
                {
                    **r,
                    "source": src,
                    "target": tgt,
                    "asserted_as": asserted_as,
                    "grounding": {"sentence": idx, "text": s[:300], "cue": r["cue"]},
                    "origin": "rules",
                }
            )
        for m in _MEASURE.finditer(s):
            before = s[: m.start()]
            label = (
                _np_ar(" ".join(before.split()[-4:]))
                if is_ar
                else _np_en(before.split()[-5:], take="tail")
            )
            measurements.append(
                {
                    "label": label or None,
                    "value": float(m.group("v").replace(",", ".")),
                    "uncertainty": float(m.group("u").replace(",", ".")) if m.group("u") else None,
                    "unit": m.group("unit").strip(),
                    "grounding": {"sentence": idx, "text": m.group(0)},
                }
            )
        if _CONSTRAINT.search(s) and (
            _NUM.search(s) or re.search(r"\b(must|cannot)\b|يجب|لا يمكن", s, re.I)
        ):
            kind = (
                "requirement"
                if re.search(
                    r"\b(must|must not|cannot|required|should not)\b|يجب|لا يجوز|لا يمكن", s, re.I
                )
                else "range"
                if re.search(r"\b(between|within)\b|بين|ضمن", s, re.I)
                else "bound"
            )
            constraints.append({"text": s[:300], "kind": kind, "grounding": {"sentence": idx}})
        for m in _CONDITION.finditer(s):
            what = _np_en(m.group("what").split(), take="tail")
            if what:
                labels.setdefault(what, {"label": what, "sentences": [idx], "roles": set()})[
                    "roles"
                ].add("condition")
        # ambiguity
        has_num = bool(_NUM.search(s))
        for m in _VAGUE.finditer(s):
            if not has_num:
                w = m.group(0)
                ambiguities.append(
                    {
                        "kind": "vague_quantity",
                        "text": _msg("vague_quantity", lang, w=w),
                        "grounding": {"sentence": idx, "cue": w},
                    }
                )
                break
        pm = _PRONOUN_START.search(s)
        if pm and idx > 0:
            ambiguities.append(
                {
                    "kind": "unclear_reference",
                    "text": _msg("unclear_reference", lang, w=pm.group(1)),
                    "grounding": {"sentence": idx, "cue": pm.group(1)},
                }
            )
        cm = _COMPARE_NO_BASE.search(s)
        if cm:
            ambiguities.append(
                {
                    "kind": "comparison_without_baseline",
                    "text": _msg("comparison_without_baseline", lang, w=cm.group(1)),
                    "grounding": {"sentence": idx, "cue": cm.group(1)},
                }
            )
        units_at = {m.start() for m in _MEASURE.finditer(s)}
        for m in _NUM.finditer(s):
            num = m.group(0)
            if m.start() in units_at or re.fullmatch(r"(19|20)\d\d", num):
                continue
            after = s[m.end() : m.end() + 12]
            if re.match(
                r"\s*(" + _UNIT + r"|times|fold|samples?|points?|runs?|cases?|"
                r"subjects?|patients?|mice|cells|replicates?|%|مرة|عينة|عينات)",
                after,
            ):
                continue
            if re.search(
                r"(?i)\b(?:[A-Z]\d|n\s*=|table|figure|fig\.?|step|day|phase)\s*$",
                s[max(0, m.start() - 8) : m.start()],
            ):
                continue
            ambiguities.append(
                {
                    "kind": "missing_unit",
                    "text": _msg("missing_unit", lang, w=num),
                    "grounding": {"sentence": idx, "cue": num},
                }
            )

    # variables: ids, roles
    taken: set[str] = set()
    variables = []
    for label, e in list(labels.items())[:MAX_VARIABLES]:
        vid = ident(label, taken) if re.fullmatch(r"[a-z0-9 \-]+", label) else ident("v", taken)
        taken.add(vid)
        roles = e["roles"]
        role = (
            "outcome"
            if "outcome" in roles and "factor" not in roles
            else "factor"
            if "factor" in roles and "outcome" not in roles
            else "mediator_or_both"
            if {"outcome", "factor"} <= roles
            else "condition"
            if "condition" in roles
            else "unknown"
        )
        measured = [
            m
            for m in measurements
            if m["label"] and (m["label"] == label or label in m["label"] or m["label"] in label)
        ]
        variables.append(
            {
                "id": vid,
                "label": label,
                "role": role,
                "sentences": e["sentences"],
                "measured": bool(measured),
                "units": sorted({m["unit"] for m in measured}),
            }
        )
    by_label = {v["label"]: v for v in variables}
    out_rels = []
    for n, r in enumerate(rels, 1):
        if r["source"] not in by_label or r["target"] not in by_label:
            continue
        out_rels.append(
            {
                "id": f"R{n}",
                **r,
                "source": by_label[r["source"]]["id"],
                "target": by_label[r["target"]]["id"],
                "source_label": r["source"],
                "target_label": r["target"],
            }
        )

    # relationship-level ambiguity and missing information
    missing: list[dict[str, Any]] = []
    for r in out_rels:
        g = {"relationship": r["id"], "sentence": r["grounding"]["sentence"]}
        a, b = r["source_label"], r["target_label"]
        if r["direction"] == "unspecified":
            ambiguities.append(
                {
                    "kind": "direction_unspecified",
                    "text": _msg("direction_unspecified", lang, a=a, b=b),
                    "grounding": g,
                }
            )
        if r["claim_type"] == "causal" and r["asserted_as"] == "observation":
            ambiguities.append(
                {
                    "kind": "causal_language",
                    "text": _msg("causal_language", lang, a=a, b=b),
                    "grounding": g,
                }
            )
        if not (by_label[a]["measured"] and by_label[b]["measured"]):
            missing.append(
                {
                    "kind": "no_data",
                    "text": _msg("no_data", lang, a=a, b=b),
                    "relationship": r["id"],
                }
            )
    if not objective:
        missing.append({"kind": "no_objective", "text": _msg("no_objective", lang)})
    if variables and not any(v["role"] in ("outcome", "mediator_or_both") for v in variables):
        missing.append({"kind": "no_outcome", "text": _msg("no_outcome", lang)})
    if not out_rels:
        missing.append({"kind": "no_relationship", "text": _msg("no_relationship", lang)})
    if out_rels and not any(v["role"] == "condition" for v in variables) and not constraints:
        missing.append({"kind": "no_conditions", "text": _msg("no_conditions", lang)})
    if measurements and all(m["uncertainty"] is None for m in measurements):
        missing.append({"kind": "no_uncertainty", "text": _msg("no_uncertainty", lang)})

    seen: set[tuple[str, str]] = set()
    dedup_amb = []
    for x in ambiguities:
        key = (x["kind"], str(x.get("grounding")))
        if key not in seen:
            seen.add(key)
            dedup_amb.append(x)
    return {
        "schema": SCHEMA,
        "language": lang,
        "objective": objective or (sents[0] if sents else ""),
        "objective_explicit": bool(objective),
        "objective_sentence": objective_sentence,
        "objective_type": _objective_type(objective or text[:500]),
        "sentences": sents,
        "variables": variables,
        "relationships": out_rels,
        "measurements": measurements[:50],
        "constraints": constraints[:30],
        "ambiguities": dedup_amb[:60],
        "missing_information": missing[:40],
        "method": "rules",
        "note": "Extracted by explicit linguistic patterns; each element cites its sentence. "
        "It records what the text says, not whether it is true.",
    }


def draft_spec(frame: dict[str, Any], *, domain: str = "other") -> dict[str, Any]:
    """A ``discovery.problem.v0`` draft from a frame. Statements become assumptions (the user
    decides what is established), suppositions become hypotheses; nothing is promoted."""
    lang = frame["language"]
    items: list[dict[str, Any]] = []
    questions: list[dict[str, Any]] = []
    pol = {"increase": "increase", "decrease": "decrease", "null": "null"}
    for r in frame["relationships"]:
        text = frame["sentences"][r["grounding"]["sentence"]][:2000]
        variables = [r["source"], r["target"]]
        if r["asserted_as"] == "question":
            if not any(q["text"] == text for q in questions):
                questions.append(
                    {"id": f"Q{len(questions) + 1}", "text": text[:1000], "variables": variables}
                )
            continue
        items.append(
            {
                "id": f"K{len(items) + 1}",
                "kind": "hypothesis" if r["asserted_as"] == "supposition" else "assumption",
                "statement": text,
                "variables": variables,
                "polarity": pol.get(r["direction"]),
                "provenance": [
                    {
                        "source": "user",
                        "note": "stated in the problem description; classify it (established, "
                        "source_supported with a reference, or keep as assumption)",
                    }
                ],
            }
        )
    if frame["objective_explicit"] and not questions and frame["relationships"]:
        r = frame["relationships"][0]
        questions.append(
            {"id": "Q1", "text": frame["objective"][:1000], "variables": [r["source"], r["target"]]}
        )
    elif frame["objective_explicit"] and not questions:
        questions.append({"id": "Q1", "text": frame["objective"][:1000]})
    glossary = {v["id"]: v["label"][:200] for v in frame["variables"] if v["id"] != v["label"]}
    return {
        "objective": (frame["objective"] or "(no objective stated)")[:4000],
        "domain": domain,
        "language": lang,
        "knowledge": items[:300],
        "open_questions": questions[:30],
        "constraints": [c["text"] for c in frame["constraints"]][:30],
        "limitations": [a["text"][:300] for a in frame["missing_information"]][:30],
        "glossary": glossary,
    }
