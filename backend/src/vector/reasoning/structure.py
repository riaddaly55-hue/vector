"""Stages 1-5 of the reasoning pipeline, deterministic and model-free.

1. problem understanding   (statement, objective, known/unknown, assumptions, expressions)
2. classification          (lexicon scores in English and Arabic, with the signals that fired)
3. decomposition           (enumerations, separate questions, options, class templates)
4. dependencies            (explicit sequencing cues + template order; cycles rejected)
5. constraint analysis     (bounds with units, must / must-not, contradictions)

Nothing here answers the problem. It records what the user said, quoting it, and what is
missing. The user's request is kept verbatim in ``original_request``.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field

from vector.reasoning.constraints import extract
from vector.reasoning.mathcheck import expressions
from vector.reasoning.schemas import (
    Classification,
    Item,
    ProblemClass,
    ProblemRepresentation,
    StageRecord,
    Subproblem,
)
from vector.reasoning.text import clip, lang_of, normalize, sentences, template_language


@dataclass(frozen=True)
class ProblemInput:
    """What the Core hands over. Plain data, so this package never imports the Core."""

    text: str
    language: str | None = None
    complexity: str = "medium"
    intent: str | None = None
    missing_information: Sequence[str] = ()
    supplied_context: str | None = None
    project: str | None = None
    history_turns: int = 0
    available_resources: dict[str, object] = field(default_factory=dict)


# ---- lexicons ----------------------------------------------------------------------------

_LEX: dict[ProblemClass, list[str]] = {
    "decision": [
        r"\bshould (?:i|we)\b",
        r"\bwhich (?:one|option|should)\b",
        r"\bdecide\b",
        r"\bdecision\b",
        r"\bchoose\b",
        r"\bpick\b",
        r"\brecommend\b",
        r"\bbest (?:option|choice|approach)\b",
        r"\bworth it\b",
        r"هل يجب",
        r"هل أختار",
        r"أيهما",
        r"أختار",
        r"نختار",
        r"قرار",
        r"أقرر",
        r"تنصح",
        r"الخيار الأفضل",
    ],
    "comparison": [
        r"\bcompare\b",
        r"\bcomparison\b",
        r"\bvs\.?\b",
        r"\bversus\b",
        r"\bdifference between\b",
        r"\bbetter than\b",
        r"\bpros and cons\b",
        r"\btrade-?offs?\b",
        r"قارن",
        r"مقارنة",
        r"الفرق بين",
        r"أفضل من",
        r"مزايا وعيوب",
        r"إيجابيات وسلبيات",
    ],
    "causal": [
        r"\bwhy\b",
        r"\bcause[sd]?\b",
        r"\broot cause\b",
        r"\bbecause\b",
        r"\bdiagnos\w*",
        r"\bfail(?:s|ed|ing|ure)?\b",
        r"\berror\b",
        r"\bcrash\w*",
        r"\bslow(?:er|s|ed)?\b",
        r"\bstopped working\b",
        r"لماذا",
        r"سبب",
        r"أسباب",
        r"يسبب",
        r"عطل",
        r"خطأ",
        r"يتعطل",
        r"بطيء",
        r"توقف عن العمل",
        r"تشخيص",
    ],
    "mathematical": [
        r"\bsolve\b",
        r"\bequation\b",
        r"\bcalculate\b",
        r"\bcompute\b",
        r"\bprove\b",
        r"\bintegral\b",
        r"\bderivative\b",
        r"\bprobability\b",
        r"\d\s*[+*/^×÷]\s*\d",
        r"[=√∑∫]",
        r"احسب",
        r"معادلة",
        r"أثبت",
        r"حل المعادلة",
        r"احتمال",
        r"تكامل",
        r"مشتقة",
    ],
    "scientific_hypothesis": [
        r"\bhypothes[ie]s\b",
        r"\btheory\b",
        r"\bexperiment\w*",
        r"\bevidence\b",
        r"\bpeer.?review\w*",
        r"\bscientific\w*",
        r"\bphenomen\w*",
        r"\bmechanism\b",
        r"فرضية",
        r"فرضيات",
        r"نظرية",
        r"تجربة",
        r"تجارب",
        r"دليل",
        r"أدلة",
        r"علمي",
        r"ظاهرة",
    ],
    "design_constraint": [
        r"\bdesign\b",
        r"\barchitecture\b",
        r"\bconstraints?\b",
        r"\brequirements?\b",
        r"\bbudget\b",
        r"\bmust\b",
        r"\bwithin\b",
        r"\blimit(?:ed|s)?\b",
        r"صمم",
        r"تصميم",
        r"قيود",
        r"متطلبات",
        r"ميزانية",
        r"يجب",
        r"بنية",
    ],
    "explanation": [
        r"\bexplain\b",
        r"\bwhat is\b",
        r"\bwhat are\b",
        r"\bhow does\b",
        r"\bhow do\b",
        r"\bdescribe\b",
        r"اشرح",
        r"ما هو",
        r"ما هي",
        r"كيف يعمل",
        r"كيف تعمل",
        r"وضح",
    ],
    "planning": [
        r"\bplan\b",
        r"\bschedule\b",
        r"\broadmap\b",
        r"\bsteps to\b",
        r"\bmilestones?\b",
        r"خطة",
        r"جدول",
        r"خارطة طريق",
        r"خطوات",
    ],
}
_COMPILED = {k: [re.compile(p, re.IGNORECASE) for p in v] for k, v in _LEX.items()}
# Classes the reasoning pipeline is built for (``auto`` mode routes these to it).
ANALYTIC_CLASSES: frozenset[str] = frozenset(
    {
        "decision",
        "comparison",
        "causal",
        "scientific_hypothesis",
        "design_constraint",
        "mathematical",
    }
)

_QUESTION_START = re.compile(
    r"^(?:what|which|how|why|should|can|could|is|are|do|does|did|will|would|where|when|who|"
    r"هل|ما|ماذا|كيف|لماذا|أي|أيهما|متى|كم|أين|من)\b",
    re.IGNORECASE,
)
_ASSUME = re.compile(
    r"\b(?:assume|assuming|suppose|supposing|let'?s say|given that|if we assume)\b|"
    r"لنفترض|بافتراض|نفترض|على افتراض|إذا افترضنا|مع افتراض",
    re.IGNORECASE,
)
_ENUM = re.compile(r"^\s*(?:\d{1,2}[.)]|[-*•]|[a-zA-Z][.)]|\(\w\))\s+(.+)$")
_SEQUENTIAL = re.compile(
    r"^(?:then|after that|next|finally|based on|using the result|given the result)\b|"
    r"^(?:ثم|بعد ذلك|بعدها|أخيرا|أخيرًا|بناء على|بناءً على|باستخدام النتيجة)",
    re.IGNORECASE,
)
_CRITERIA = re.compile(
    r"\b(?:criteria|priority|priorities|important|matters?|cost|price|budget|performance|speed|"
    r"latency|security|reliab\w*|maintain\w*|time|risk)\b|"
    r"معايير|أولوية|مهم|تكلفة|سعر|ميزانية|أداء|سرعة|أمان|موثوقية|وقت|مخاطر",
    re.IGNORECASE,
)
_OBSERVATION = re.compile(
    r"\d|\b(?:when|after|since|every time|only when|log|error|message|measured)\b|"
    r"عندما|بعد|منذ|كل مرة|رسالة|سجل|قياس",
    re.IGNORECASE,
)

# ---- options -----------------------------------------------------------------------------

_END = r"(?=[?.,;!؟،؛]|$)"
_BETWEEN = re.compile(
    rf"\bbetween\s+(.{{1,80}}?)\s+and\s+(.{{1,80}}?){_END}|بين\s+(.{{1,80}}?)\s+و\s*(.{{1,80}}?){_END}",
    re.IGNORECASE,
)
_VERSUS = re.compile(
    rf"([^,;:?.!]{{1,80}}?)\s+(?:vs\.?|versus)\s+([^,;:?.!]{{1,80}}?){_END}", re.IGNORECASE
)
_CUE = re.compile(
    r".*\b(?:use|choose|pick|buy|adopt|take|go with|learn|hire|deploy|switch to|is it|should i|"
    r"should we|better|which is|prefer)\s+",
    re.IGNORECASE,
)
_AR_CUE = re.compile(r".*(?:هل|أيهما أفضل|أختار|نختار|نستخدم|أستخدم|أشتري|أفضل)\s+")


_TAIL = re.compile(
    r"\s+(?:for|in|on|with|as|to|when|if|because|لـ|في|على|من أجل|عند)\s+.*$", re.IGNORECASE
)


def _short(phrase: str, *, keep_end: bool) -> str:
    phrase = phrase.split(":")[-1] if keep_end else phrase
    if not keep_end:
        phrase = _TAIL.sub("", phrase)
    words = phrase.strip(" .,:;?!؟،").split()
    if len(words) > 5:
        words = words[-4:] if keep_end else words[:4]
    for lead in ("the", "a", "an", "to"):
        if words and words[0].lower() == lead and len(words) > 1:
            words = words[1:]
    return " ".join(words)


def _options(text: str, spans: list[tuple[int, int]], norm: str) -> list[str]:
    found: list[str] = []
    for m in _BETWEEN.finditer(norm):
        ga, gb = (1, 2) if m.group(1) else (3, 4)
        found += [
            _short(text[m.start(ga) : m.end(ga)], keep_end=False),
            _short(text[m.start(gb) : m.end(gb)], keep_end=False),
        ]
    for m in _VERSUS.finditer(norm):
        found += [
            _short(text[m.start(1) : m.end(1)], keep_end=True),
            _short(text[m.start(2) : m.end(2)], keep_end=False),
        ]
    for start, end in spans:
        s = text[start:end]
        if not (s.rstrip().endswith(("?", "؟")) or _QUESTION_START.match(s)):
            continue
        for sep, cue in ((r"\s+or\s+", _CUE), (r"\s+(?:أم|أو)\s+", _AR_CUE)):
            parts = re.split(sep, s.rstrip(" ?؟."), flags=re.IGNORECASE)
            if len(parts) < 2:
                continue
            head = cue.sub("", parts[0], count=1)
            items = [*re.split(r",\s*", head), *parts[1:]]
            found += [_short(p, keep_end=i < len(items) - 1) for i, p in enumerate(items)]
    lines = [
        ln
        for ln in text.splitlines()
        if re.match(r"^\s*(?:option|خيار|الخيار)\s*\w*\s*[:：-]", ln, re.I)
    ]
    found += [
        clip(re.sub(r"^\s*(?:option|خيار|الخيار)\s*\w*\s*[:：-]\s*", "", ln, flags=re.I), 80)
        for ln in lines
    ]
    out: list[str] = []
    for o in found:
        if o and len(o) <= 80 and o.casefold() not in {x.casefold() for x in out}:
            out.append(o)
    return out[:8]


# ---- templates (EN/AR) -------------------------------------------------------------------

_T: dict[str, tuple[str, str]] = {
    "constraints": (
        "Identify the hard constraints and check them for consistency",
        "تحديد القيود الصارمة والتحقق من اتساقها",
    ),
    "assess": ("Assess option: {x}", "تقييم الخيار: {x}"),
    "select": (
        "Compare the options and select one, with reasons",
        "مقارنة الخيارات واختيار أحدها مع التعليل",
    ),
    "observe": (
        "Collect the observations and symptoms that were given",
        "جمع الملاحظات والأعراض المذكورة",
    ),
    "causes": ("List candidate causes (hypotheses)", "سرد الأسباب المحتملة (فرضيات)"),
    "tests": (
        "Define a test that confirms or rules out each candidate cause",
        "تحديد اختبار يؤكد أو يستبعد كل سبب محتمل",
    ),
    "formalise": ("Formalise the quantities and relations", "صياغة الكميات والعلاقات رياضيًا"),
    "solve": ("Solve", "الحل"),
    "check": (
        "Check the result independently (substitution or recomputation)",
        "التحقق من النتيجة بشكل مستقل (التعويض أو إعادة الحساب)",
    ),
    "state_h": ("State the hypothesis precisely", "صياغة الفرضية بدقة"),
    "predict": ("Derive testable predictions", "استنتاج تنبؤات قابلة للاختبار"),
    "evidence": (
        "Identify the evidence that would support or refute it",
        "تحديد الأدلة التي تدعمها أو تنفيها",
    ),
    "design": (
        "Propose designs that satisfy the hard constraints",
        "اقتراح تصاميم تحقق القيود الصارمة",
    ),
    "explain": (
        "Identify the concepts to explain and their relations",
        "تحديد المفاهيم المطلوب شرحها والعلاقات بينها",
    ),
    "plan_note": (
        "Analyse the goal and its constraints (plan generation is not part of this engine)",
        "تحليل الهدف وقيوده (توليد الخطط ليس من مهام هذا المحرك)",
    ),
    "analyse": ("Analyse the problem", "تحليل المشكلة"),
    "conclude": (
        "Draw a conclusion and state its uncertainty",
        "استخلاص النتيجة وبيان درجة عدم اليقين",
    ),
    "answer": ("Answer: {x}", "الإجابة عن: {x}"),
}


def _t(key: str, lang: str, **kw: str) -> str:
    en, ar = _T[key]
    return (ar if lang == "ar" else en).format(**kw)


_EXPECTED: dict[str, tuple[str, str]] = {
    "decision": (
        "A recommended option with its rationale, conditions and risks",
        "خيار موصى به مع تعليله وشروطه ومخاطره",
    ),
    "comparison": (
        "A comparison of the options against the criteria and constraints",
        "مقارنة الخيارات وفق المعايير والقيود",
    ),
    "causal": (
        "Ranked candidate causes (hypotheses) with a test for each",
        "أسباب محتملة مرتبة (فرضيات) مع اختبار لكل منها",
    ),
    "mathematical": (
        "A result with its method and an independent check",
        "نتيجة مع طريقة الحل وتحقق مستقل",
    ),
    "scientific_hypothesis": (
        "An assessment of the hypothesis: predictions, evidence needed, status (untested)",
        "تقييم للفرضية: التنبؤات والأدلة المطلوبة وحالتها (غير مختبرة)",
    ),
    "design_constraint": (
        "A design that meets the hard constraints, or a statement that none can",
        "تصميم يحقق القيود الصارمة أو بيان بتعذر ذلك",
    ),
    "explanation": ("A structured explanation", "شرح منظم"),
    "planning": (
        "An analysis of the planning problem (no plan is generated in this milestone)",
        "تحليل لمسألة التخطيط (لا يتم توليد خطة في هذه المرحلة)",
    ),
    "general_analysis": ("A structured analysis and a conclusion", "تحليل منظم ونتيجة"),
}
_APPROACH: dict[str, tuple[str, str]] = {
    "comparative": (
        "Score each option against the stated criteria and constraints",
        "تقييم كل خيار وفق المعايير والقيود المذكورة",
    ),
    "constraint_based": (
        "Eliminate options that violate hard constraints, then rank the rest",
        "استبعاد الخيارات المخالفة للقيود الصارمة ثم ترتيب الباقي",
    ),
    "causal": (
        "Treat each candidate cause as a hypothesis and design a test that separates them",
        "معاملة كل سبب محتمل كفرضية وتصميم اختبار يميز بينها",
    ),
    "mathematical": (
        "Solve, then check the result by substitution or recomputation",
        "الحل ثم التحقق بالتعويض أو إعادة الحساب",
    ),
    "scientific_hypothesis": (
        "State the hypothesis, its testable predictions and what would refute it",
        "صياغة الفرضية وتنبؤاتها القابلة للاختبار وما قد ينفيها",
    ),
    "analytical": (
        "Decompose into subproblems and resolve them in dependency order",
        "تقسيم المشكلة إلى مسائل فرعية وحلها حسب ترتيب الاعتماد",
    ),
}


# ---- stages ------------------------------------------------------------------------------


def classify(text: str) -> Classification:
    norm = normalize(text)
    scores: dict[str, float] = {}
    signals: list[str] = []
    for cls, patterns in _COMPILED.items():
        hits = [p.pattern for p in patterns if p.search(norm)]
        if hits:
            scores[cls] = float(len(hits))
            signals += [f"{cls}: {h}" for h in hits[:3]]
    if not scores:
        return Classification(
            primary="general_analysis",
            scores={},
            signals=[],
            confidence="low",
            note="no class-specific signals; treated as general analysis",
        )
    # "why" questions about failures are diagnosis, not explanation
    ranked = sorted(scores.items(), key=lambda kv: (-kv[1], list(_LEX).index(kv[0])))  # type: ignore[arg-type]
    primary, top = ranked[0]
    second = ranked[1][1] if len(ranked) > 1 else 0.0
    confidence = "high" if top >= 2 and top > second else "medium" if top > second else "low"
    note = None
    if primary == "planning":
        note = "planning problems are analysed only; plan generation is not part of this engine"
    return Classification(
        primary=primary,
        secondary=[c for c, s in ranked[1:4] if s >= 1],
        scores=scores,
        signals=signals,
        confidence=confidence,
        note=note,
    )


def order_subproblems(subs: Sequence[Subproblem]) -> tuple[list[str], list[str]]:
    """Kahn topological order. Returns (order, problems): unknown references or a cycle."""
    ids = [s.id for s in subs]
    problems = [
        f"{s.id} depends on unknown {d}" for s in subs for d in s.depends_on if d not in ids
    ]
    indeg = {s.id: sum(1 for d in s.depends_on if d in ids) for s in subs}
    users: dict[str, list[str]] = {i: [] for i in ids}
    for s in subs:
        for d in s.depends_on:
            if d in users:
                users[d].append(s.id)
    ready = [i for i in ids if indeg[i] == 0]
    order: list[str] = []
    while ready:
        n = ready.pop(0)
        order.append(n)
        for u in users[n]:
            indeg[u] -= 1
            if indeg[u] == 0:
                ready.append(u)
    if len(order) != len(ids):
        stuck = sorted(i for i in ids if i not in order)
        problems.append("dependency cycle among " + ", ".join(stuck))
    return order, problems


def _decompose(
    text: str,
    spans: list[tuple[int, int]],
    questions: list[str],
    options: list[str],
    cls: ProblemClass,
    has_constraints: bool,
    lang: str,
) -> list[Subproblem]:
    subs: list[Subproblem] = []

    def add(t: str, deps: list[str] | None = None, basis: str = "rule_derived") -> str:
        sid = f"S{len(subs) + 1}"
        subs.append(Subproblem(id=sid, text=t, depends_on=deps or [], basis=basis))
        return sid

    base: list[str] = []
    if has_constraints:
        base.append(add(_t("constraints", lang)))
    enum = [m.group(1).strip() for ln in text.splitlines() if (m := _ENUM.match(ln))]
    if len(enum) >= 2 and not (cls in ("decision", "comparison") and len(options) >= 2):
        prev: str | None = None
        for item in enum[:10]:
            deps = [*base, prev] if prev and _SEQUENTIAL.match(item) else list(base)
            prev = add(clip(item, 200), deps, "user_statement")
        work = [s.id for s in subs if s.id not in base]
    elif len(options) >= 2:
        assessed = [add(_t("assess", lang, x=o), list(base)) for o in options]
        work = [add(_t("select", lang), assessed)]
    else:
        template = {
            "causal": ["observe", "causes", "tests"],
            "mathematical": ["formalise", "solve", "check"],
            "scientific_hypothesis": ["state_h", "predict", "evidence"],
            "design_constraint": ["design"],
            "explanation": ["explain"],
            "planning": ["plan_note"],
        }.get(cls, [])
        work = []
        if len(questions) >= 2:
            work = [
                add(_t("answer", lang, x=clip(q, 160)), list(base), "user_statement")
                for q in questions[:8]
            ]
        prev2: list[str] = list(base)
        for key in template:
            prev2 = [add(_t(key, lang), prev2 if prev2 else [])]
        work += prev2 if template else []
        if not work:
            work = [add(_t("analyse", lang), list(base))]
    leaves = [s.id for s in subs if not any(s.id in o.depends_on for o in subs)]
    add(_t("conclude", lang), sorted(set(leaves), key=lambda i: int(i[1:])))
    return subs


def structure(inp: ProblemInput) -> tuple[ProblemRepresentation, list[StageRecord]]:
    text = inp.text
    norm = normalize(text)
    lang = inp.language if inp.language in ("ar", "en", "mixed") else lang_of(text)
    tl = template_language(text, lang)
    spans = sentences(text)

    # 1. understanding ---------------------------------------------------------------
    questions, assumptions, known = [], [], []
    for start, end in spans:
        s = text[start:end]
        if s.rstrip().endswith(("?", "؟")) or _QUESTION_START.match(normalize(s)):
            questions.append(s)
        elif _ASSUME.search(s):
            assumptions.append(Item(text=s, basis="user_statement", quote=s))
        else:
            known.append(Item(text=s, basis="user_statement", quote=s))
    if inp.supplied_context:
        for start, end in sentences(inp.supplied_context)[:20]:
            q = inp.supplied_context[start:end]
            known.append(Item(text=q, basis="supplied_context", quote=q))
    objective = (
        " ".join(questions) if questions else (text if len(text) <= 400 else clip(text, 400))
    )
    statement = " ".join(i.text for i in known if i.basis == "user_statement") or objective
    exprs = expressions(text)

    # 2. classification -------------------------------------------------------------
    cl = classify(text)
    cls = cl.primary

    # 5 (needed by 3). constraints ----------------------------------------------------
    constraints, contradictions = extract(text)

    # 3. decomposition ----------------------------------------------------------------
    choice = [c for c in ("decision", "comparison") if c == cls or c in cl.secondary]
    options = _options(text, spans, norm) if choice else []
    if len(options) >= 2 and cls not in choice:
        # a question offering options is a choice first, whatever else it mentions
        best = max(choice, key=lambda c: cl.scores.get(c, 0.0))
        cl = cl.model_copy(
            update={
                "primary": best,
                "secondary": [cls, *[c for c in cl.secondary if c != best]][:3],
                "signals": [*cl.signals, f"{len(options)} options offered"],
            }
        )
        cls = cl.primary
    subs = _decompose(text, spans, questions, options, cls, bool(constraints), tl)

    # 4. dependencies -----------------------------------------------------------------
    order, problems = order_subproblems(subs)

    unknown: list[Item] = [
        Item(text=_t("answer", tl, x=clip(q, 200)), basis="rule_derived", quote=q)
        for q in questions[:8]
    ]
    for gap in inp.missing_information:
        unknown.append(Item(text=gap, basis="rule_derived"))
    if cls in ("decision", "comparison") and not _CRITERIA.search(norm):
        unknown.append(
            Item(
                text="Decision criteria and their priority were not stated"
                if tl == "en"
                else "لم تُذكر معايير القرار وأولوياتها",
                basis="rule_derived",
            )
        )
    if cls == "causal" and not _OBSERVATION.search(norm):
        unknown.append(
            Item(
                text="No observations, measurements or error messages were given"
                if tl == "en"
                else "لم تُذكر ملاحظات أو قياسات أو رسائل خطأ",
                basis="rule_derived",
            )
        )
    if cls == "scientific_hypothesis" and not inp.supplied_context:
        unknown.append(
            Item(
                text="No experimental data or sources were supplied; evidence cannot be "
                "assessed from the request alone"
                if tl == "en"
                else "لم تُقدَّم بيانات تجريبية أو مصادر؛ لا يمكن تقييم الأدلة من الطلب وحده",
                basis="rule_derived",
            )
        )
    if contradictions:
        unknown.append(
            Item(
                text="Which of the contradictory constraints takes priority"
                if tl == "en"
                else "أي القيود المتعارضة له الأولوية",
                basis="rule_derived",
            )
        )

    from vector.reasoning.strategies import select_strategy  # local: strategies import schemas

    strategy = select_strategy(cls, cl.secondary, options, constraints, contradictions)
    capabilities = (
        ["math_science"]
        if cls in ("mathematical", "scientific_hypothesis")
        else ["reasoning_advanced"]
    )
    approach_keys = [strategy.id] + (
        ["constraint_based"] if constraints and strategy.id != "constraint_based" else []
    )
    potential = [_APPROACH[k][1 if tl == "ar" else 0] for k in approach_keys if k in _APPROACH]
    verify: list[str] = []
    hard = [c.id for c in constraints if c.hard]
    if hard:
        verify.append(
            f"Check the selected approach against every hard constraint: {', '.join(hard)}"
        )
    for c in contradictions:
        verify.append(
            f"Resolve the contradiction between {' and '.join(c.constraints)} with the user"
        )
    verify += {
        "mathematical": [
            "Recompute or substitute the result; arithmetic claims are checked exactly"
        ],
        "scientific_hypothesis": [
            "The hypothesis needs an experiment or published evidence before it can be "
            "treated as a result"
        ],
        "causal": ["Confirm a cause with a test that changes only that factor"],
        "decision": ["Confirm the decision criteria and their priority with the user"],
        "comparison": ["Check that every option was assessed against the same criteria"],
    }.get(cls, [])
    context: list[str] = []
    if inp.supplied_context:
        context.append(f"user-supplied context ({len(inp.supplied_context)} characters)")
    if inp.project:
        context.append(f"project: {inp.project}")
    if inp.history_turns:
        context.append(f"{inp.history_turns} earlier message(s) in this conversation")

    rep = ProblemRepresentation(
        original_request=text,
        language=lang,
        problem_statement=statement,
        user_objective=objective,
        known_information=known,
        unknown_information=unknown,
        assumptions=assumptions,
        constraints=constraints,
        contradictions=contradictions,
        relevant_context=context,
        required_capabilities=capabilities,
        options=options,
        potential_approaches=potential,
        expected_result=_EXPECTED[cls][1 if tl == "ar" else 0],
        verification_requirements=verify,
        expressions=exprs,
        classification=cl,
        subproblems=subs,
        order=order,
    )
    stages = [
        StageRecord(
            index=1,
            name="problem_understanding",
            status="completed",
            method="deterministic_rules",
            summary=f"{len(questions)} question(s), {len(known)} stated fact(s), "
            f"{len(assumptions)} assumption(s), {len(unknown)} unknown(s), "
            f"{len(exprs)} expression(s)",
            output={
                "original_request": text,
                "language": lang,
                "problem_statement": statement,
                "user_objective": objective,
                "known_information": [i.model_dump() for i in known],
                "unknown_information": [i.model_dump() for i in unknown],
                "assumptions": [i.model_dump() for i in assumptions],
                "expressions": exprs,
                "relevant_context": context,
            },
        ),
        StageRecord(
            index=2,
            name="classification",
            status="completed",
            method="deterministic_rules",
            summary=f"{cls} ({cl.confidence} confidence); "
            f"strategy {strategy.id} ({strategy.status})",
            output={**cl.model_dump(), "strategy": strategy.id, "strategy_status": strategy.status},
        ),
        StageRecord(
            index=3,
            name="decomposition",
            status="completed",
            method="deterministic_rules",
            summary=f"{len(subs)} subproblem(s); {len(options)} option(s) detected",
            output={"subproblems": [s.model_dump() for s in subs], "options": options},
        ),
        StageRecord(
            index=4,
            name="dependencies",
            status="failed" if problems else "completed",
            method="deterministic_rules",
            summary="order " + " → ".join(order) if not problems else "; ".join(problems),
            output={
                "edges": [[d, s.id] for s in subs for d in s.depends_on],
                "order": order,
                "problems": problems,
            },
        ),
        StageRecord(
            index=5,
            name="constraint_analysis",
            status="completed",
            method="deterministic_rules",
            summary=f"{len(constraints)} constraint(s), {len(contradictions)} contradiction(s)",
            output={
                "constraints": [c.model_dump() for c in constraints],
                "contradictions": [c.model_dump() for c in contradictions],
            },
        ),
    ]
    return rep, stages


def structural_complexity(rep: ProblemRepresentation, base: str) -> str:
    levels = ["low", "medium", "high", "critical"]
    score = levels.index(base) if base in levels else 1
    if len(rep.subproblems) >= 5 or len(rep.constraints) >= 3 or rep.contradictions:
        score = max(score, 2)
    elif len(rep.subproblems) >= 3 or rep.constraints or len(rep.options) >= 2:
        score = max(score, 1)
    return levels[score]
