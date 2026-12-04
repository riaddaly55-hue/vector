"""Input Understanding v0: deterministic, inspectable analysis of a user request.

No model is called. The analysis combines several independent kinds of evidence, each
reported as a named signal so a decision can always be explained:

* script statistics (Arabic vs Latin letters, code excluded) for language;
* structure (code fences, code-like lines, equations, enumerations, question marks,
  sentence and word counts) for task, complexity and format;
* small Arabic/English lexicons, matched on normalised words (diacritics, tatweel, alef
  and ya variants removed; common Arabic proclitics such as ال/و/ب/ل stripped);
* pattern detectors for personal and confidential data (e-mail, phone, card numbers with
  a Luhn check, key material, ID numbers).

When the evidence is weak the result says so (``uncertain``) and conservative defaults are
used: task ``general``, privacy ``personal``. Privacy is only ever raised, never lowered
without an explicit request, and a request to lower it below what was detected is refused.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from vector.kernel import content
from vector.kernel.content import suspicious as suspicious_phrases
from vector.providers.capabilities import Role
from vector.router.types import TASK_ROLES, Complexity, Privacy, TaskCategory

Language = Literal["ar", "en", "mixed", "unknown"]
Intent = Literal[
    "greeting", "question", "instruction", "creation", "analysis", "translation", "unknown"
]
OutputFormat = Literal["text", "markdown", "code", "list", "table", "json"]

PRIVACY_ORDER: dict[str, int] = {"public": 0, "personal": 1, "confidential": 2}

_AR_LETTER = re.compile(r"[ء-يٮ-ۓۺ-ۿݐ-ݿﭐ-﷿ﹰ-ﻼ]")
_LATIN_LETTER = re.compile(r"[A-Za-zÀ-ɏ]")
_DIACRITICS = re.compile(r"[ؐ-ًؚ-ٰٟۖ-ۭـ]")
_WORD = re.compile(r"\w+")  # \w covers Arabic letters but not Arabic punctuation
_FENCE = re.compile(r"```.*?(?:```|$)", re.S)
_INLINE_CODE = re.compile(r"`[^`\n]+`")
_CODE_LINE = re.compile(
    r"^\s*(?:def |class |import |from \S+ import|function |const |let |var |#include|"
    r"public |private |SELECT |INSERT |UPDATE |for\s*\(|if\s*\(|while\s*\(|return\b|"
    r"\}|\{|.*;\s*$|.*=>|Traceback \(most recent call last\))"
)
_EQUATION = re.compile(
    r"(\d\s*[-+*/^=]\s*\d|[a-z]\s*\^\s*\d|\\(?:frac|int|sum|sqrt)|[∫∑√∂≤≥≠±π]|"
    r"\b[a-z]\s*=\s*[-\d(])",
    re.I,
)
_ENUM_LINE = re.compile(r"^\s*(?:\d+[.)]|[-*•])\s+", re.M)
_SENTENCE_END = re.compile(r"[.!?؟。]+(?:\s|$)")
_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")
_PHONE = re.compile(r"(?<!\d)(?:\+|00)?\d[\d\s-]{7,14}\d(?!\d)")
_CARD = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")
_SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_KEYLIKE = re.compile(
    r"(-----BEGIN [A-Z ]*PRIVATE KEY-----|\bsk-[A-Za-z0-9_-]{12,}|\bAKIA[0-9A-Z]{16}\b|"
    r"\bgh[pousr]_[A-Za-z0-9]{20,}|\bxox[baprs]-[A-Za-z0-9-]{10,})"
)
_SECRET_ASSIGN = re.compile(
    r"\b(?:password|passwd|pwd|api[_ -]?key|secret|token)\s*[:=]\s*\S+", re.I
)
_COUNT = re.compile(
    r"(?:in|within|under|max(?:imum)?|at most|في|بحد اقصى|لا يتجاوز|لا تتجاوز)\s+(\d{1,4})\s+"
    r"(words?|sentences?|lines?|points?|bullets?|items?|paragraphs?|كلمات|كلمه|جمل|جمله|اسطر|سطر|"
    r"نقاط|نقطه|فقرات|فقره|عناصر)",
    re.I,
)
_MY_PERSONAL = re.compile(
    r"\bmy (?:salary|income|diagnosis|medical|health|illness|address|bank|account|debts?|"
    r"family|wife|husband|children|kids|phone|id|passport|tax|taxes)\b",
    re.I,
)
_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_AR_PREFIXES = ("وال", "بال", "فال", "كال", "لل", "ال", "و", "ف", "ب", "ل")


def normalise(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).translate(_AR_DIGITS)
    text = _DIACRITICS.sub("", text)
    text = re.sub("[إأآٱ]", "ا", text)
    text = text.replace("ى", "ي").replace("ة", "ه").replace("ؤ", "و").replace("ئ", "ي")
    return text.lower()


def _stems(word: str) -> set[str]:
    out = {word}
    for p in _AR_PREFIXES:
        if word.startswith(p) and len(word) - len(p) >= 2:
            out.add(word[len(p) :])
    return out


def _lex(*words: str) -> frozenset[str]:
    return frozenset(normalise(w) for w in words)


# Lexicons are one kind of evidence among several; each match is reported as a signal.
LEX: dict[str, frozenset[str]] = {
    "programming": _lex(
        "code",
        "coding",
        "program",
        "programming",
        "function",
        "bug",
        "debug",
        "compile",
        "compiler",
        "python",
        "javascript",
        "typescript",
        "java",
        "rust",
        "golang",
        "sql",
        "api",
        "regex",
        "script",
        "refactor",
        "class",
        "variable",
        "exception",
        "stacktrace",
        "repository",
        "git",
        "algorithm",
        "كود",
        "برمجه",
        "برنامج",
        "دالة",
        "داله",
        "بايثون",
        "جافا",
        "سكربت",
        "خوارزميه",
        "متغير",
        "مترجم",
        "استثناء",
        "برمج",
        "اكواد",
    ),
    "math_science": _lex(
        "solve",
        "equation",
        "integral",
        "derivative",
        "prove",
        "proof",
        "theorem",
        "probability",
        "matrix",
        "physics",
        "chemistry",
        "calculus",
        "algebra",
        "geometry",
        "statistics",
        "formula",
        "معادله",
        "تكامل",
        "مشتقه",
        "برهن",
        "برهان",
        "احتمال",
        "مصفوفه",
        "فيزياء",
        "كيمياء",
        "رياضيات",
        "جبر",
        "هندسه",
        "احصاء",
        "صيغه",
        "نظريه",
    ),
    "reasoning": _lex(
        "analyze",
        "analyse",
        "analysis",
        "compare",
        "evaluate",
        "tradeoff",
        "tradeoffs",
        "strategy",
        "plan",
        "pros",
        "cons",
        "implications",
        "assess",
        "critique",
        "reason",
        "حلل",
        "تحليل",
        "قارن",
        "مقارنه",
        "قيم",
        "تقييم",
        "استراتيجيه",
        "خطه",
        "ايجابيات",
        "سلبيات",
        "انعكاسات",
        "انتقد",
    ),
    "quick": _lex(
        "translate",
        "classify",
        "extract",
        "summarize",
        "summarise",
        "tldr",
        "ترجم",
        "ترجمه",
        "صنف",
        "استخرج",
        "لخص",
        "تلخيص",
    ),
    "translation": _lex("translate", "translation", "ترجم", "ترجمه"),
    "vision": _lex(
        "image",
        "photo",
        "picture",
        "screenshot",
        "diagram",
        "صوره",
        "الصوره",
        "لقطه",
        "رسم",
    ),
    "greeting": _lex(
        "hi",
        "hello",
        "hey",
        "thanks",
        "thank",
        "مرحبا",
        "اهلا",
        "السلام",
        "شكرا",
        "صباح",
        "مساء",
    ),
    "question_word": _lex(
        "what",
        "why",
        "how",
        "when",
        "where",
        "who",
        "which",
        "can",
        "could",
        "is",
        "are",
        "does",
        "do",
        "should",
        "ما",
        "ماذا",
        "لماذا",
        "كيف",
        "متي",
        "اين",
        "من",
        "هل",
        "كم",
        "اي",
        "ليش",
        "شو",
    ),
    "creation": _lex(
        "write",
        "create",
        "generate",
        "draft",
        "build",
        "design",
        "compose",
        "make",
        "implement",
        "اكتب",
        "انشئ",
        "صمم",
        "ولد",
        "ابن",
        "اعد",
        "نفذ",
    ),
    "explain": _lex(
        "explain",
        "describe",
        "list",
        "give",
        "show",
        "tell",
        "اشرح",
        "وضح",
        "اذكر",
        "اعط",
        "اعطني",
        "عدد",
    ),
    "deictic": _lex(
        "it",
        "this",
        "that",
        "continue",
        "again",
        "fix",
        "هذا",
        "هذه",
        "ذلك",
        "اكمل",
        "تابع",
        "صححه",
        "عدله",
        "كمل",
    ),
    "attachment": _lex(
        "attached",
        "attachment",
        "uploaded",
        "المرفق",
        "مرفق",
        "المرفقه",
        "الملف",
        "ملف",
    ),
    "brief": _lex(
        "brief", "briefly", "short", "concise", "tldr", "باختصار", "مختصر", "باختصار", "موجز"
    ),
    "detailed": _lex("detailed", "thorough", "comprehensive", "بالتفصيل", "مفصل", "شامل"),
    "precise": _lex(
        "precise",
        "precisely",
        "accurately",
        "exact",
        "exactly",
        "rigorous",
        "accurate",
        "بدقه",
        "دقيق",
        "دقه",
    ),
    "step": _lex("step", "steps", "خطوه", "خطوات"),
    # Arabic first-person possessives; English uses _MY_PERSONAL (needs "my <noun>").
    "personal": _lex(
        "راتبي",
        "صحتي",
        "عنواني",
        "مرضي",
        "تشخيص",
        "حسابي",
        "ديوني",
        "عائلتي",
        "زوجتي",
        "زوجي",
    ),
    "confidential": _lex(
        "confidential",
        "secret",
        "password",
        "passport",
        "سري",
        "سريه",
        "كلمه",
        "المرور",
        "جواز",
    ),
    "table": _lex("table", "جدول"),
    "json": _lex("json"),
    "list": _lex("list", "bullets", "bullet", "قائمه", "نقاط"),
    "answer_en": _lex("english", "بالانجليزي", "بالانجليزيه", "انجليزي", "انجليزيه"),
    "answer_ar": _lex("arabic", "بالعربي", "بالعربيه", "عربي", "عربيه"),
}


class Signal(BaseModel):
    model_config = ConfigDict(frozen=True)
    field: str
    value: str
    evidence: str


class MissingInfo(BaseModel):
    model_config = ConfigDict(frozen=True)
    field: str
    blocking: bool
    question_en: str
    question_ar: str


class Constraints(BaseModel):
    model_config = ConfigDict(frozen=True)
    max_words: int | None = None
    max_sentences: int | None = None
    max_items: int | None = None
    max_lines: int | None = None
    answer_language: Literal["ar", "en"] | None = None
    length: Literal["brief", "detailed"] | None = None
    accuracy: Literal["standard", "high"] = "standard"


class Understanding(BaseModel):
    """Structured, inspectable representation of one request (schema ``understanding.v0``)."""

    model_config = ConfigDict(frozen=True)

    schema_version: Literal["understanding.v0"] = "understanding.v0"
    method: Literal["deterministic_rules"] = "deterministic_rules"
    language: Language
    language_share: dict[str, float]
    intent: Intent
    task: TaskCategory
    task_confidence: float = Field(ge=0, le=1)
    requested_outcome: str
    complexity: Complexity
    required_capabilities: tuple[Role, ...]
    constraints: Constraints
    available_resources: dict[str, object] = Field(default_factory=dict)
    privacy: Privacy
    privacy_requested: Privacy | None = None
    privacy_note: str
    missing_information: tuple[MissingInfo, ...] = ()
    needs_clarification: bool = False
    output_format: OutputFormat
    uncertain: tuple[str, ...] = ()
    signals: tuple[Signal, ...] = ()
    stats: dict[str, int] = Field(default_factory=dict)
    # The user's own words are instructions; quoted/pasted/imported material is untrusted data.
    content_trust: dict[str, object] = Field(default_factory=dict)

    def clarification(self) -> str | None:
        blocking = [m for m in self.missing_information if m.blocking]
        if not blocking:
            return None
        ar = self.constraints.answer_language == "ar" or (
            self.constraints.answer_language is None and self.language == "ar"
        )
        return "\n".join(m.question_ar if ar else m.question_en for m in blocking)


def _luhn(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
        alt = not alt
    return total % 10 == 0


def understand(
    text: str,
    *,
    has_history: bool = False,
    requested_privacy: Privacy | None = None,
    requested_format: OutputFormat | None = None,
    resources: dict[str, object] | None = None,
) -> Understanding:
    signals: list[Signal] = []
    uncertain: list[str] = []

    def sig(field: str, value: str, evidence: str) -> None:
        signals.append(Signal(field=field, value=value, evidence=evidence[:120]))

    raw = text.strip()
    fences = _FENCE.findall(raw)
    prose = _INLINE_CODE.sub(" ", _FENCE.sub(" ", raw))
    norm = normalise(prose)
    words = _WORD.findall(norm)
    stems = [_stems(w) for w in words]

    def hits(name: str) -> list[str]:
        lex = LEX[name]
        return sorted({w for w, st in zip(words, stems, strict=True) if st & lex})

    # ---- language (letters outside code) -----------------------------------------------
    ar = len(_AR_LETTER.findall(prose))
    lat = len(_LATIN_LETTER.findall(prose))
    letters = ar + lat
    share = {
        "ar": round(ar / letters, 3) if letters else 0.0,
        "latin": round(lat / letters, 3) if letters else 0.0,
    }
    language: Language
    if letters == 0:
        language = "unknown"
        uncertain.append("language")
    elif share["ar"] >= 0.8:
        language = "ar"
    elif share["latin"] >= 0.8:
        language = "en"
    else:
        language = "mixed"
    sig("language", language, f"arabic letters {ar}, latin letters {lat}")

    # ---- structure -----------------------------------------------------------------------
    lines = [ln for ln in raw.splitlines() if ln.strip()]
    code_lines = sum(1 for ln in lines if _CODE_LINE.match(ln))
    equations = len(_EQUATION.findall(prose))
    enum_lines = len(_ENUM_LINE.findall(raw))
    questions = raw.count("?") + raw.count("؟")
    sentences = max(1, len(_SENTENCE_END.findall(prose)))
    stats = {
        "chars": len(raw),
        "words": len(words),
        "lines": len(lines),
        "code_blocks": len(fences),
        "code_like_lines": code_lines,
        "equations": equations,
        "enumerated_lines": enum_lines,
        "question_marks": questions,
        "sentences": sentences,
    }

    # ---- task category: weighted evidence ---------------------------------------------
    scores: dict[TaskCategory, float] = {c: 0.0 for c in TaskCategory}
    if fences:
        scores[TaskCategory.PROGRAMMING] += 3
        sig("task", "programming", f"{len(fences)} code block(s)")
    if code_lines >= 2:
        scores[TaskCategory.PROGRAMMING] += 2
        sig("task", "programming", f"{code_lines} code-like lines")
    if equations:
        scores[TaskCategory.MATH_SCIENCE] += min(3.0, 1.5 * equations)
        sig("task", "math_science", f"{equations} equation pattern(s)")
    for name, cat, weight in (
        ("programming", TaskCategory.PROGRAMMING, 1.5),
        ("math_science", TaskCategory.MATH_SCIENCE, 1.5),
        ("reasoning", TaskCategory.REASONING, 1.2),
        ("quick", TaskCategory.QUICK, 1.5),
        ("vision", TaskCategory.VISION, 1.5),
    ):
        found = hits(name)
        if found:
            scores[cat] += weight * min(3, len(found))
            sig("task", cat.value, "words: " + ", ".join(found[:5]))
    if len(words) > 60 and scores[TaskCategory.REASONING] > 0:
        scores[TaskCategory.REASONING] += 1
    ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0].value))
    (best, top), (_, second) = ranked[0], ranked[1]
    if top >= 1.5 and top - second >= 1.0:
        task = best
        confidence = min(1.0, round(top / 4.5, 2))
    else:
        task = TaskCategory.GENERAL
        confidence = 0.5 if top < 1.5 else 0.4
        if top >= 1.5:
            uncertain.append("task")
            sig("task", "general", f"ambiguous: {ranked[0][0].value} vs {ranked[1][0].value}")
    if task is TaskCategory.QUICK and len(words) > 120:
        task = TaskCategory.GENERAL  # long inputs are not "quick" tasks
        sig("task", "general", "quick-task words but long input")

    # ---- intent -----------------------------------------------------------------------
    intent: Intent
    first = stems[0] if stems else set()
    if hits("greeting") and len(words) <= 6:
        intent = "greeting"
    elif hits("translation"):
        intent = "translation"
    elif hits("reasoning") and task in (TaskCategory.REASONING, TaskCategory.GENERAL):
        intent = "analysis"
    elif hits("creation"):
        intent = "creation"
    elif questions or (first & LEX["question_word"]):
        intent = "question"
    elif hits("explain") or words:
        intent = "instruction"
    else:
        intent = "unknown"
    sig("intent", intent, f"question marks {questions}; first word {words[0] if words else '-'}")

    # ---- constraints and output format ------------------------------------------------
    max_words = max_sentences = max_items = max_lines = None
    for number, unit in _COUNT.findall(norm):
        n = int(number)
        if unit.startswith(("word", "كلم")):
            max_words = n
        elif unit.startswith(("sentence", "جمل")):
            max_sentences = n
        elif unit.startswith(("line", "اسطر", "سطر")):
            max_lines = n
        else:
            max_items = n
        sig("constraints", f"{unit}<= {n}", f"{number} {unit}")
    answer_language: Literal["ar", "en"] | None = None
    if re.search(r"\b(?:in|into|to) english\b", norm) or (hits("answer_en") and language != "en"):
        answer_language = "en"
    if re.search(r"\b(?:in|into|to) arabic\b", norm) or (hits("answer_ar") and language != "ar"):
        answer_language = "ar" if answer_language is None else answer_language
    if intent == "translation":
        answer_language = None  # the target language is part of the task itself
    length: Literal["brief", "detailed"] | None = (
        "brief" if hits("brief") else "detailed" if hits("detailed") else None
    )
    accuracy: Literal["standard", "high"] = "high" if hits("precise") else "standard"
    constraints = Constraints(
        max_words=max_words,
        max_sentences=max_sentences,
        max_items=max_items,
        max_lines=max_lines,
        answer_language=answer_language,
        length=length,
        accuracy=accuracy,
    )

    output_format: OutputFormat
    if requested_format is not None:
        output_format = requested_format
        sig("output_format", requested_format, "requested by client")
    elif hits("json"):
        output_format = "json"
    elif hits("table"):
        output_format = "table"
    elif task is TaskCategory.PROGRAMMING and (hits("creation") or fences):
        output_format = "code"
    elif hits("list") or max_items:
        output_format = "list"
    else:
        output_format = "markdown" if len(words) > 40 else "text"

    # ---- complexity -------------------------------------------------------------------
    points = 0
    reasons: list[str] = []
    if len(words) >= 250:
        points += 3
        reasons.append("very long request")
    elif len(words) >= 60:
        points += 2
        reasons.append("long request")
    elif len(words) >= 12:
        points += 1
        reasons.append("multi-clause request")
    if enum_lines >= 3 or questions >= 2:
        points += 1
        reasons.append("several parts")
    if hits("step") or (hits("reasoning") and len(words) > 25):
        points += 1
        reasons.append("multi-step reasoning asked")
    if fences or code_lines >= 5:
        points += 1
        reasons.append("contains code")
    if intent == "greeting":
        points = 0
        reasons = ["greeting"]
    complexity: Complexity = "low" if points <= 0 else "medium" if points <= 2 else "high"
    if accuracy == "high" and complexity != "high":
        reasons.append("high accuracy requested")
    sig("complexity", complexity, "; ".join(reasons) or "short request")

    # ---- privacy: detected level, then the explicit request (never silently lowered) --
    detected = 0
    p_reasons: list[str] = []
    cards = [c for c in _CARD.findall(prose) if 13 <= len(re.sub(r"\D", "", c)) <= 19]
    if (
        _KEYLIKE.search(raw)
        or _SECRET_ASSIGN.search(raw)
        or _SSN.search(prose)
        or any(_luhn(re.sub(r"\D", "", c)) for c in cards)
        or hits("confidential")
    ):
        detected = 2
        p_reasons.append("credentials, key material, card/ID numbers or 'confidential' marker")
    elif (
        _EMAIL.search(prose)
        or _PHONE.search(prose)
        or _MY_PERSONAL.search(prose)
        or hits("personal")
    ):
        detected = 1
        p_reasons.append("contact details or first-person personal information")
    names = ["public", "personal", "confidential"]
    privacy: Privacy
    if requested_privacy is None:
        level = max(detected, 1)
        privacy = names[level]  # type: ignore[assignment]
        note = (
            f"detected {names[detected]} ({'; '.join(p_reasons)})"
            if detected
            else "no sensitive data detected; default 'personal' until marked public"
        )
    else:
        want = PRIVACY_ORDER[requested_privacy]
        level = max(detected, want)
        privacy = names[level]  # type: ignore[assignment]
        if want < detected:
            note = (
                f"requested {requested_privacy} refused: detected {names[detected]} "
                f"({'; '.join(p_reasons)})"
            )
        else:
            note = f"requested {requested_privacy}" + (
                f"; detected {names[detected]}" if detected else ""
            )
    sig("privacy", privacy, note)

    # ---- missing information ----------------------------------------------------------
    missing: list[MissingInfo] = []
    if hits("attachment") or (task is TaskCategory.VISION and hits("deictic")):
        missing.append(
            MissingInfo(
                field="attachment",
                blocking=True,
                question_en="Attachments are not supported yet. Please paste the content "
                "(text or code) directly into your message.",
                question_ar="المرفقات غير مدعومة بعد. الصق المحتوى (نصًا أو كودًا) مباشرة في رسالتك.",
            )
        )
    elif task is TaskCategory.VISION:
        missing.append(
            MissingInfo(
                field="image",
                blocking=True,
                question_en="Image input is not supported yet. Can you describe the image in text?",
                question_ar="إدخال الصور غير مدعوم بعد. هل يمكنك وصف الصورة نصيًا؟",
            )
        )
    if not has_history and len(words) <= 4 and hits("deictic") and not fences:
        missing.append(
            MissingInfo(
                field="referent",
                blocking=True,
                question_en="What does this refer to? There is no earlier message in this "
                "conversation; please include the text or details.",
                question_ar="إلى ماذا تشير؟ لا توجد رسائل سابقة في هذه المحادثة؛ "
                "أرسل النص أو التفاصيل.",
            )
        )
    if not words and not fences:
        missing.append(
            MissingInfo(
                field="objective",
                blocking=True,
                question_en="I could not find a request in your message. "
                "What would you like to do?",
                question_ar="لم أجد طلبًا في رسالتك. ماذا تريد أن أفعل؟",
            )
        )

    outcome = _outcome(intent, task, output_format)
    trust = content.summary(text)
    quoted = [s for s in content.segments(text) if s.trust == "untrusted"]
    if quoted:
        sig(
            "content_trust",
            f"{len(quoted)} untrusted segment(s)",
            "quoted, pasted or imported material is treated as data",
        )
        flagged = suspicious_phrases("\n".join(text[s.start : s.end] for s in quoted))
        if flagged:
            trust["instruction_like_in_untrusted"] = flagged
            uncertain.append("quoted material contains instruction-like text; it is not followed")
    return Understanding(
        content_trust=trust,
        language=language,
        language_share=share,
        intent=intent,
        task=task,
        task_confidence=confidence,
        requested_outcome=outcome,
        complexity=complexity,
        required_capabilities=(TASK_ROLES[task],),
        constraints=constraints,
        available_resources=resources or {},
        privacy=privacy,
        privacy_requested=requested_privacy,
        privacy_note=note,
        missing_information=tuple(missing),
        needs_clarification=any(m.blocking for m in missing),
        output_format=output_format,
        uncertain=tuple(uncertain),
        signals=tuple(signals),
        stats=stats,
    )


def _outcome(intent: Intent, task: TaskCategory, fmt: OutputFormat) -> str:
    what = {
        "greeting": "a conversational reply",
        "question": "an answer",
        "instruction": "a response that follows the instruction",
        "creation": "newly written content",
        "analysis": "an analysis",
        "translation": "a translation",
        "unknown": "a response",
    }[intent]
    domain = "" if task is TaskCategory.GENERAL else f" ({task.value.replace('_', ' ')})"
    return f"{what}{domain}, formatted as {fmt}"


def strictest(*levels: Privacy) -> Privacy:
    return max(levels, key=lambda p: PRIVACY_ORDER[p])
