"""Rule-based memory extraction from user messages and task results (Arabic and English).

Extraction proposes *candidates*; it decides nothing about storage (see ``classification``).
Each rule is named and the exact sentence it matched is kept as the quote, so every memory
can be traced back to the words it came from.

What is deliberately not extracted:
* questions (a question asserts nothing about the user or project);
* sentences asking to forget something (``forget``, ``don't remember``, ``انسَ``);
* anything containing a secret (checked again by the classifier);
* instructions about memory permissions or privacy: those are only changed through the
  authenticated management API, never by message content.

Epistemic status is assigned by who said it: the user's own sentences are ``user_stated``
(``user_confirmed`` inside an explicit "remember that ..."), hedged user sentences are
``hypothesis``, and anything a model produced is ``model_claim``/``inference``/``hypothesis``.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from vector.memory.models import Candidate, Epistemic, Kind, Privacy
from vector.memory.text import canonical, language, normalise, terms

MAX_QUOTE = 500
_SPLIT = re.compile(r"(?<=[.!?؟؛;])\s+|\n+")
_QUESTION_START = re.compile(
    r"^(?:what|why|how|when|where|who|which|is|are|do|does|did|can|could|should|would|"
    r"هل|ما|ماذا|لماذا|كيف|متى|اين|أين|من هو|من هي)\b",
    re.I,
)
_FORGET = re.compile(
    r"(?i)\b(?:forget|don'?t remember|do not remember|stop remembering)\b|انس|لا تتذكر"
)
_HEDGE = re.compile(
    r"(?i)\b(?:maybe|perhaps|probably|i think|i guess|i'?m not sure|might|possibly)\b|"
    r"ربما|اظن|أظن|اعتقد|أعتقد|لست متاكد|لست متأكد|قد يكون"
)
_UPDATE = re.compile(
    r"(?i)\b(?:from now on|changed? (?:it )?to|switch(?:ed)? to|instead(?: of)?|no longer|"
    r"not anymore|anymore|actually|now (?:it'?s|we|i|use)|update:|correction:|moved to)\b|"
    r"بدلا|بدلًا|بدلاً|من الآن|الآن|لم يعد|لم نعد|غيرنا|تغير|تصحيح"
)
_REMEMBER = re.compile(
    r"(?i)^(?:please\s+)?(?:remember|note|keep in mind)(?: that)?\s*[:,]?\s+(.+)$|"
    r"^(?:من فضلك\s+)?(?:تذكر|تذكري|احفظ|خذ في الاعتبار)\s+(?:ان|أن|أنّ)?\s*[:،]?\s*(.+)$"
)
_SPEC_KEYS = (
    r"port|version|database|db|framework|language|runtime|python version|node version|"
    r"deadline|budget|timeout|limit|max(?:imum)? [\w ]{1,20}|min(?:imum)? [\w ]{1,20}|"
    r"api (?:base )?url|endpoint|host|target platform|platform|license|build tool|"
    r"package manager|test framework|orm|frontend|backend|stack|architecture"
)
_PATH = re.compile(
    r"(?<![\w/])((?:[\w.-]+/)+[\w.-]+\.\w{1,6}|[\w-]+\.(?:py|ts|tsx|js|jsx|md|sql|ya?ml|toml|"
    r"json|rs|go|java|kt|swift|c|cpp|h|sh|cfg|ini|env\.example))\b"
)
_LANG_PREF = re.compile(
    r"(?i)\b(?:always\s+)?(?:answer|reply|respond|write|talk)(?: to me)?(?: always)? in "
    r"(arabic|english)\b|\bi prefer (arabic|english)\b|"
    r"(?:اجب|أجب|اجبني|أجبني|رد|ردّ|تحدث|اكتب)(?:\s+علي)?(?:\s+دائما)?\s+(?:ب|باللغه |باللغة )"
    r"(العربيه|العربية|الانجليزيه|الإنجليزية|الانجليزية)"
)
_LENGTH_PREF = re.compile(
    r"(?i)\bi prefer (short|brief|concise|detailed|long|thorough) (?:answers|replies|responses)\b|"
    r"\bkeep (?:your )?answers (short|brief|concise)\b|"
    r"(?:افضل|أفضل|احب|أحب) (?:ال)?(?:اجابات|إجابات|ردود) (?:ال)?(مختصره|مختصرة|قصيره|قصيرة|مفصله|"
    r"مفصلة)"
)


@dataclass(frozen=True)
class Rule:
    name: str
    kind: Kind
    pattern: re.Pattern[str]
    project_only: bool = False
    privacy: Privacy = "personal"
    importance: int = 3
    build: Callable[[re.Match[str], str], tuple[str | None, str | None]] | None = None


def _g(m: re.Match[str]) -> str:
    return next((x for x in m.groups() if x), "").strip(" .,;:!؟،\"'«»")


def _subject(prefix: str) -> Callable[[re.Match[str], str], tuple[str | None, str | None]]:
    def build(m: re.Match[str], _s: str) -> tuple[str | None, str | None]:
        value = _g(m)
        return (prefix, value) if value else (None, None)

    return build


def _lang_value(m: re.Match[str], _s: str) -> tuple[str | None, str | None]:
    v = normalise(_g(m))
    return "pref:answer_language", ("ar" if v.startswith(("arab", "الع")) else "en")


def _length_value(m: re.Match[str], _s: str) -> tuple[str | None, str | None]:
    v = normalise(_g(m))
    brief = v.startswith(("short", "brief", "concise", "مختصر", "قصير"))
    return "pref:answer_length", ("brief" if brief else "detailed")


def _choice(m: re.Match[str], _s: str) -> tuple[str | None, str | None]:
    tool, purpose = m.group("tool"), m.group("purpose")
    key = " ".join(terms(purpose)[:3])
    return (f"choice:{key}", tool.strip(" .,")) if key else (None, None)


def _spec(m: re.Match[str], _s: str) -> tuple[str | None, str | None]:
    key = " ".join(terms(m.group("key"))[:3])
    value = m.group("value").strip(" .,;")
    return (f"spec:{key}", value) if key and value else (None, None)


def _concept(m: re.Match[str], _s: str) -> tuple[str | None, str | None]:
    key = " ".join(terms(m.group("term"))[:4])
    return (f"concept:{key}", m.group("meaning").strip(" .,;")) if key else (None, None)


I = re.I  # noqa: E741
RULES: tuple[Rule, ...] = (
    # ---- long-term: preferences and stable personal facts ------------------------------
    Rule("answer_language", "preference", _LANG_PREF, importance=4, build=_lang_value),
    Rule("answer_length", "preference", _LENGTH_PREF, importance=3, build=_length_value),
    Rule(
        "name",
        "identity",
        re.compile(
            r"(?i)\b(?:my name is|call me)\s+([A-Z][\w'-]+(?: [A-Z][\w'-]+){0,2})|"
            r"(?:اسمي|ناديني)\s+([^\s.,،]+(?:\s+(?!و)[^\s.,،]+)?)"
        ),
        importance=4,
        build=_subject("identity:name"),
    ),
    Rule(
        "workplace",
        "personal_fact",
        re.compile(
            r"(?i)\bi (?:work|am working) (?:at|for)\s+(.{2,60})|"
            r"(?:اعمل|أعمل) (?:في|لدى|لدي)\s+(.{2,60})"
        ),
        build=_subject("personal:workplace"),
    ),
    Rule(
        "location",
        "personal_fact",
        re.compile(
            r"(?i)\bi (?:live|am based) in\s+(.{2,60})|"
            r"(?:اسكن|أسكن|اعيش|أعيش|اقيم|أقيم) في\s+(.{2,60})"
        ),
        build=_subject("personal:location"),
    ),
    Rule(
        "timezone",
        "preference",
        re.compile(r"(?i)\bmy time ?zone is\s+(\S{2,40})|منطقتي الزمنية (?:هي)?\s*(\S{2,40})"),
        build=_subject("pref:timezone"),
    ),
    Rule(
        "preference",
        "preference",
        re.compile(
            r"(?i)\bi (?:prefer|always want|like it when|don'?t like|do not like|dislike|"
            r"hate)\s+(.{3,})|"
            r""
            r"(?:افضل|أفضل|أفضّل|لا احب|لا أحب|اكره|أكره)\s+(.{3,})"
        ),
    ),
    Rule(
        "long_term_objective",
        "long_term_objective",
        re.compile(
            r"(?i)\bmy (?:long[- ]term )?(?:goal|objective|aim) is\s+(.{3,})|"
            r"(?:هدفي|غايتي) (?:هو|هي)?\s*(.{3,})"
        ),
        importance=4,
    ),
    # ---- project knowledge (only inside a project) -------------------------------------
    Rule(
        "project_objective",
        "project_objective",
        re.compile(
            r"(?i)\b(?:the|this|our) project(?:'s)? (?:goal|objective|aim|purpose) is\s+(.{3,})|"
            r"هدف (?:ال)?مشروع (?:هو)?\s*(.{3,})"
        ),
        project_only=True,
        importance=5,
    ),
    Rule(
        "choice",
        "decision",
        re.compile(
            r"(?i)\b(?:we(?:'ll| will| have)? (?:decided to |chose to |agreed to )?|decision:\s*)"
            r"(?:use|go with|adopt|switch to)\s+(?P<tool>[\w.+#-]+(?: [\w.+#-]+)?) "
            r"(?:for|as) (?:the |our )?(?P<purpose>[\w -]{2,40})"
        ),
        project_only=True,
        importance=4,
        build=_choice,
    ),
    Rule(
        "decision",
        "decision",
        re.compile(
            r"(?i)\bwe (?:have )?(?:decided|agreed|chose)\b(.*)|\bdecision:\s*(.+)|"
            r"(?:قررنا|اتفقنا|القرار)\s*[:]?\s*(.+)"
        ),
        project_only=True,
        importance=4,
    ),
    Rule(
        "specification",
        "specification",
        re.compile(
            rf"(?i)\b(?:the |our )?(?P<key>{_SPEC_KEYS}) (?:is|will be|should be|must be|=|:)\s+"
            r"(?P<value>[^.;]{1,80})"
        ),
        project_only=True,
        importance=4,
        build=_spec,
    ),
    Rule(
        "ar_specification",
        "specification",
        re.compile(
            r"(?P<key>المنفذ|الاصدار|الإصدار|قاعده البيانات|قاعدة البيانات|الموعد النهائي|"
            r"الميزانيه|"
            r"الميزانية|اطار العمل|إطار العمل|لغه البرمجه|لغة البرمجة|المنصه|المنصة)\s+(?:هو|هي|"
            r":)?\s*"
            r"(?P<value>[^.؛]{1,80})"
        ),
        project_only=True,
        importance=4,
        build=_spec,
    ),
    Rule(
        "constraint",
        "constraint",
        re.compile(
            r"(?i)\b(?:must not|must never|should never|cannot exceed|must stay|must remain|"
            r"is not allowed)\b(.*)|"
            r"(?:يجب ان لا|يجب ألا|لا يجوز|يمنع|ممنوع)\s*(.+)"
        ),
        project_only=True,
        importance=4,
    ),
    Rule(
        "resolution",
        "resolution",
        re.compile(
            r"(?i)\b(?:fixed|resolved|solved|the fix (?:was|is)|workaround)\b(.*)|"
            r"(?:تم اصلاح|تم إصلاح|تم حل|حللنا|اصلحنا|أصلحنا)\s*(.+)"
        ),
        project_only=True,
    ),
    Rule(
        "issue",
        "issue",
        re.compile(
            r"(?i)\b(?:bug|issue|problem|error|crash(?:es)?|fails?|failing|broken|"
            r"regression)\b(.*)|"
            r"(?:مشكله|مشكلة|خطا|خطأ|عطل|يفشل|لا يعمل)\s*(.*)"
        ),
        project_only=True,
    ),
    Rule(
        "completed",
        "completed_work",
        re.compile(
            r"(?i)\b(?:we|i) (?:have )?(?:finished|completed|implemented|shipped|merged|"
            r"deployed)\b(.*)|"
            r"(?:انهينا|أنهينا|اكملنا|أكملنا|انتهينا من|نفذنا)\s*(.+)"
        ),
        project_only=True,
    ),
    Rule(
        "pending",
        "pending_task",
        re.compile(
            r"(?i)\b(?:todo|to do|still need to|we need to|next step(?: is)?|pending|"
            r"remaining work)\b\s*:?\s*(.*)|"
            r"(?:لا يزال علينا|ما زال علينا|علينا لاحقا|الخطوه التاليه|الخطوة التالية|متبقي)\s*(.+)"
        ),
        project_only=True,
    ),
    Rule(
        "milestone",
        "milestone",
        re.compile(
            r"(?i)\b(?:milestone|release date|launch date|due (?:on|by))\b\s*:?\s*(.+)|"
            r"(?:المرحله|المرحلة|موعد الاطلاق|موعد الإطلاق|موعد التسليم)\s*(.+)"
        ),
        project_only=True,
        importance=4,
    ),
    Rule(
        "dependency",
        "dependency",
        re.compile(
            r"(?i)\b(?:depends on|requires|dependency|we use|built (?:with|on))\s+(.{2,})|"
            r"(?:يعتمد على|نستخدم|مبني على)\s+(.{2,})"
        ),
        project_only=True,
    ),
    Rule(
        "file",
        "file",
        re.compile(
            rf"(?i)(?:(?:important|main|key|entry[- ]point|config(?:uration)?|core) file|file|"
            rf"الملف)\b.*?{_PATH.pattern}|"
            rf"{_PATH.pattern}.*?\b(?:is|contains|holds|defines|يحتوي|هو)\b"
        ),
        project_only=True,
    ),
    # ---- semantic: definitions and relations -------------------------------------------
    Rule(
        "definition",
        "definition",
        re.compile(
            r"(?i)^(?:in this project,?\s*)?(?P<term>[\w؀-ۿ][\w؀-ۿ .+#-]{1,40}?) "
            r"(?:means|refers to|stands for|is defined as|is short for)\s+(?P<meaning>.{3,})|"
            r"^(?:define|definition of)\s+(?P<term2>.{2,40}?)\s*[:=]\s*(?P<meaning2>.{3,})"
        ),
        privacy="public",
        build=lambda m, s: _concept_any(m),
    ),
    Rule(
        "ar_definition",
        "definition",
        re.compile(
            r"^(?:المقصود ب|يقصد ب)?(?P<term>[؀-ۿ\w][؀-ۿ\w .-]{1,40}?)\s+"
            r"(?:يعني|تعني|هو عباره عن|هو عبارة عن|هي عبارة عن|هي عباره عن|اختصار ل|"
            r"اختصار لـ)\s+(?P<meaning>.{3,})"
        ),
        privacy="public",
        build=_concept,
    ),
    Rule(
        "relation",
        "relation",
        re.compile(
            r"(?i)^(?P<a>[\w][\w .+#-]{1,40}?) (?P<rel>depends on|is part of|is a type of|"
            r"is a kind of|"
            r"extends|uses|implements) (?P<b>[\w][\w .+#-]{1,40})$|"
            r"^(?P<a2>[؀-ۿ\w][؀-ۿ\w .-]{1,40}?) (?P<rel2>جزء من|نوع من|يستخدم|يعتمد على) "
            r"(?P<b2>.{2,40})$"
        ),
        privacy="public",
    ),
    # ---- episodic: lessons the user states -------------------------------------------
    Rule(
        "lesson",
        "lesson",
        re.compile(
            r"(?i)\blesson(?:s)? learned\s*:?\s*(.+)|\bnext time,?\s+(.+)|"
            r"(?:الدرس المستفاد|الدرس)\s*[:]?\s*(.+)"
        ),
        importance=4,
    ),
)


def _concept_any(m: re.Match[str]) -> tuple[str | None, str | None]:
    gd = m.groupdict()
    term = gd.get("term") or gd.get("term2") or ""
    meaning = gd.get("meaning") or gd.get("meaning2") or ""
    key = " ".join(terms(term)[:4])
    return (f"concept:{key}", meaning.strip(" .,;")) if key and meaning else (None, None)


EPISODIC_KINDS = frozenset({"lesson"})
SEMANTIC_KINDS = frozenset({"definition", "relation"})


def sentences(text: str) -> list[str]:
    return [s.strip() for s in _SPLIT.split(text) if s and s.strip()]


def is_question(sentence: str) -> bool:
    s = sentence.strip()
    return s.endswith(("?", "؟")) or bool(_QUESTION_START.match(normalise(s)) and len(s) < 160)


def extract_user(text: str, *, in_project: bool) -> list[Candidate]:
    """Candidates from one user message, sentence by sentence."""
    out: list[Candidate] = []
    for sentence in sentences(text):
        if is_question(sentence) or _FORGET.search(sentence):
            continue
        body, confirmed = sentence, False
        m = _REMEMBER.match(sentence)
        if m:
            body, confirmed = _g(m), True
        found = _rules(body, sentence, in_project=in_project, confirmed=confirmed)
        if not found and confirmed and len(terms(body)) >= 2:
            found = [
                _make(
                    "explicit_memory",
                    body,
                    sentence,
                    rule="remember",
                    subject=None,
                    value=None,
                    epistemic="user_confirmed",
                    importance=4,
                    privacy="personal",
                )
            ]
        out.extend(found)
    return out


def _rules(body: str, sentence: str, *, in_project: bool, confirmed: bool) -> list[Candidate]:
    """The first matching rule wins. Further *keyed* rules (with a subject, e.g. the user's
    name and workplace in one sentence) may add candidates after a keyed first match."""
    found: list[Candidate] = []
    for rule in RULES:
        if found and rule.build is None:
            continue
        cand = _apply(
            rule, body, sentence, in_project=in_project, confirmed=confirmed, span=bool(found)
        )
        if cand is None or any(f.subject == cand.subject for f in found):
            continue
        found.append(cand)
        if cand.subject is None or rule.kind in ("definition", "relation", "decision"):
            break
    return found


def _apply(
    rule: Rule, body: str, sentence: str, *, in_project: bool, confirmed: bool, span: bool
) -> Candidate | None:
    norm_body = body.strip()
    if rule.project_only and not in_project:
        return None
    m = rule.pattern.search(norm_body) or rule.pattern.search(normalise(norm_body))
    if m is None:
        return None
    subject, value = rule.build(m, norm_body) if rule.build else (None, None)
    if rule.build and subject is None:
        return None
    links: list[str] = []
    if rule.kind == "relation":
        gd = m.groupdict()
        a = (gd.get("a") or gd.get("a2") or "").strip()
        b = (gd.get("b") or gd.get("b2") or "").strip()
        rel = (gd.get("rel") or gd.get("rel2") or "").strip()
        links = [x for x in (a, b) if x]
        subject = f"relation:{' '.join(terms(a)[:3])}:{rel}:{' '.join(terms(b)[:3])}"
    elif rule.kind == "definition" and subject:
        links = [subject.split(":", 1)[1]]
    epistemic: Epistemic = "user_confirmed" if confirmed else "user_stated"
    if _HEDGE.search(sentence) and not confirmed:
        epistemic = "hypothesis"
    return _make(
        rule.kind,
        m.group(0).strip(" .,;،") if span else norm_body,
        sentence,
        rule=rule.name,
        subject=subject,
        value=value,
        epistemic=epistemic,
        importance=rule.importance + (1 if confirmed else 0),
        privacy=rule.privacy,
        links=links,
        update=bool(_UPDATE.search(sentence)),
    )
    return None


def _make(
    kind: Kind,
    content: str,
    quote: str,
    *,
    rule: str,
    subject: str | None,
    value: str | None,
    epistemic: Epistemic,
    importance: int,
    privacy: Privacy,
    links: Iterable[str] = (),
    update: bool = False,
) -> Candidate:
    content = content.strip()
    if content and content[0].islower() and kind not in ("file",):
        content = content[0].upper() + content[1:]
    return Candidate(
        kind=kind,
        content=content[:MAX_QUOTE],
        subject=subject,
        value=(value or None) and value[:200],
        epistemic=epistemic,
        importance=max(1, min(5, importance)),
        privacy=privacy,
        rule=rule,
        quote=quote[:MAX_QUOTE],
        update_cue=update,
        link_to=list(links),
        language=language(content),
    )


def objective_candidate(text: str) -> Candidate | None:
    """The current request as short-term context (expires; never long-term)."""
    first = sentences(text)[:1]
    if not first or len(terms(text)) < 2:
        return None
    summary = text.strip().replace("\n", " ")
    summary = summary[:300] + ("…" if len(summary) > 300 else "")
    return _make(
        "current_objective",
        summary,
        first[0],
        rule="current_objective",
        subject="objective",
        value=None,
        epistemic="temporary_context",
        importance=2,
        privacy="personal",
    )


def task_outcome_candidates(
    *,
    objective: str,
    mode: str,
    state: str,
    error_code: str | None,
    conclusion: str | None,
    conclusion_status: str | None,
    plan_title: str | None,
    plan_status: str | None,
) -> list[Candidate]:
    """Episodic records of what happened. The system's own record of a task outcome is a
    ``system_record`` (it did happen); what a model concluded stays a ``model_claim`` or
    ``hypothesis`` candidate that the user has to confirm before it is used as knowledge."""
    title = objective.strip().replace("\n", " ")[:120]
    out: list[Candidate] = []
    if state == "completed":
        what = {"plan": "planned", "reason": "analysed", "reasoning": "analysed"}.get(
            mode, "answered"
        )
        text = f"Request '{title}' was {what} successfully."
    else:
        text = f"Request '{title}' ended as {state}" + (f" ({error_code})." if error_code else ".")
    out.append(
        _make(
            "task_outcome",
            text,
            title,
            rule=f"task_{state}",
            subject=None,
            value=state,
            epistemic="system_record",
            importance=3 if state == "completed" else 2,
            privacy="personal",
        )
    )
    if plan_title:
        out.append(
            _make(
                "event",
                f"Plan '{plan_title[:120]}' was drafted (status {plan_status}).",
                title,
                rule="plan_created",
                subject=None,
                value=plan_status,
                epistemic="system_record",
                importance=3,
                privacy="personal",
            )
        )
    if conclusion:
        epistemic: Epistemic = (
            "hypothesis" if conclusion_status in ("hypothesis", "uncertain") else "model_claim"
        )
        out.append(
            _make(
                "task_outcome",
                f"Model conclusion for '{title}': {conclusion[:400]}",
                conclusion[:MAX_QUOTE],
                rule="reasoning_conclusion",
                subject=None,
                value=None,
                epistemic=epistemic,
                importance=3,
                privacy="personal",
            )
        )
    return out


def research_candidates(
    *,
    question: str,
    outcome: str,
    findings: Iterable[str],
    hypotheses: Iterable[str],
    privacy: Privacy,
) -> list[Candidate]:
    """Episodic record of a research run (a system record of what happened), plus its
    source-reported findings and its hypotheses as *candidates*: they are external,
    unverified or speculative and are never turned into active facts automatically."""
    title = question.strip().replace("\n", " ")[:120]
    out = [
        _make(
            "task_outcome",
            f"Research '{title}': {outcome}",
            title,
            rule="research_outcome",
            subject=None,
            value=None,
            epistemic="system_record",
            importance=3,
            privacy=privacy,
        )
    ]
    for f in list(findings)[:3]:
        out.append(
            _make(
                "lesson",
                f"Source-reported (unverified) finding from research '{title[:60]}': {f[:300]}",
                f[:MAX_QUOTE],
                rule="research_finding",
                subject=None,
                value=None,
                epistemic="inference",
                importance=2,
                privacy=privacy,
            )
        )
    for h in list(hypotheses)[:3]:
        out.append(
            _make(
                "lesson",
                f"Hypothesis (not a finding) from research '{title[:60]}': {h[:300]}",
                h[:MAX_QUOTE],
                rule="research_hypothesis",
                subject=None,
                value=None,
                epistemic="hypothesis",
                importance=2,
                privacy=privacy,
            )
        )
    return out


def engineering_candidates(
    *,
    name: str,
    refs: dict[str, str],
    summary: str,
    conclusions: Iterable[str],
    privacy: Privacy,
) -> list[Candidate]:
    """A reference to an engineering analysis for project memory (a system record of what
    was analysed, carrying the analysis id in provenance) plus its conclusions as
    *candidates*. Conclusions of a model analysis are inferences in the stated model; they
    never become confirmed facts unless the user confirms them, and feasibility is never
    implied."""
    title = name.strip().replace("\n", " ")[:100]
    aid = refs.get("engineering_analysis", "")
    ref = _make(
        "completed_work",
        f"Engineering analysis '{title}' (analysis {aid}): {summary[:300]}. "
        "Engineering feasibility not established.",
        f"{title} ({aid})",
        rule="engineering_analysis",
        subject=f"engineering_analysis:{aid}",
        value=summary[:200],
        epistemic="system_record",
        importance=3,
        privacy=privacy,
    )
    out = [ref.model_copy(update={"refs": dict(refs)})]
    for c in list(conclusions)[:3]:
        cand = _make(
            "lesson",
            f"Unverified conclusion of engineering analysis {aid} (in the stated model only; "
            f"feasibility not established): {c[:300]}",
            c[:MAX_QUOTE],
            rule="engineering_conclusion",
            subject=None,
            value=None,
            epistemic="inference",
            importance=2,
            privacy=privacy,
        )
        out.append(cand.model_copy(update={"refs": dict(refs)}))
    return out


def computation_candidates(
    *, kind: str, name: str, refs: dict[str, str], summary: str, privacy: Privacy
) -> list[Candidate]:
    """A reference to a scientific computation or simulation for project memory: one system
    record of what was computed and its verification status, carrying the computation id in
    provenance. The values are results under the stated inputs; the record says so and never
    claims the inputs or the model are true."""
    cid = refs.get("computation", "")
    title = name.strip().replace("\n", " ")[:100] or kind
    ref = _make(
        "completed_work",
        f"{kind.capitalize()} '{title}' (computation {cid}): {summary[:400]}. "
        "Computed under the stated inputs and model; their truth is not established.",
        f"{title} ({cid})",
        rule="computation_result",
        subject=f"computation:{cid}",
        value=summary[:200],
        epistemic="system_record",
        importance=3,
        privacy=privacy,
    )
    return [ref.model_copy(update={"refs": dict(refs)})]


def concept_candidates(
    *, name: str, refs: dict[str, str], summary: str, privacy: Privacy
) -> list[Candidate]:
    """A reference to a concept investigation for project memory: one system record of its
    state and findings, with the concept id in provenance. A concept is an investigation; the
    record never says the concept works or is feasible."""
    cid = refs.get("concept", "")
    title = name.strip().replace("\n", " ")[:100] or "concept"
    ref = _make(
        "completed_work",
        f"Concept investigation '{title}' (concept {cid}): {summary[:400]}. "
        "An investigation, not an invention; feasibility not established.",
        f"{title} ({cid})",
        rule="concept_investigation",
        subject=f"concept:{cid}",
        value=summary[:200],
        epistemic="system_record",
        importance=3,
        privacy=privacy,
    )
    return [ref.model_copy(update={"refs": dict(refs)})]


MISSION_RULE = "mission_outcome"
MISSION_SUBJECT = "mission_key:"


def mission_key(values: Iterable[str], objective: str) -> str:
    """Canonical key of a mission: its stated values (``name=value unit``, normalised and
    sorted) and its normalised objective. The same values and objective give the same key
    whatever the order, case, spacing or punctuation they were written in, so repeating a
    mission reinforces (or supersedes) its earlier record instead of duplicating it."""
    items: set[str] = set()
    for v in values:
        name, sep, rest = v.partition("=")
        item = f"{canonical(name)}={canonical(rest)}" if sep else canonical(v)
        if item.strip("="):
            items.add(item)
    return "values:" + ";".join(sorted(items)) + "|objective:" + canonical(objective)


def mission_subject(values: Iterable[str], objective: str) -> str:
    """The memory subject for a mission key (a digest, so it carries no stated values)."""
    return (
        MISSION_SUBJECT + hashlib.sha256(mission_key(values, objective).encode()).hexdigest()[:24]
    )


def mission_candidates(
    *,
    mission_id: str,
    title: str,
    objective: str,
    status: str,
    values: Iterable[str],
    results: Iterable[str],
    privacy: Privacy,
) -> list[Candidate]:
    """An episodic system record of a finished mission: the values the user stated and the
    results that passed their checks, with the mission id in provenance. Execution events,
    intermediate states and unverified results are not stored.

    The subject is the mission's canonical key (stated values + objective), not its id: the
    same mission run again with the same outcome status reinforces the earlier record (one
    record, one source per run); a different outcome status supersedes it (the earlier record
    stays, ``superseded``, with its history and sources)."""
    vals_all = list(values)
    t = title.strip().replace("\n", " ")[:90]
    goal = objective.strip().replace("\n", " ")[:200]
    vals = "; ".join(vals_all[:12])
    res = "; ".join(list(results)[:6])
    body = (
        f"Mission '{t}' ({status}). Objective: {goal} Stated values: {vals or 'none'}. "
        f"Verified results: {res or 'none'}."
    )
    subject = mission_subject(vals_all, objective)
    rec = _make(
        "task_outcome",
        body[:1500],
        f"{t} ({mission_id})",
        rule=MISSION_RULE,
        subject=subject,
        value=status,
        epistemic="system_record",
        importance=3,
        privacy=privacy,
    )
    return [
        rec.model_copy(
            update={"refs": {"mission": mission_id, "mission_key": subject[len(MISSION_SUBJECT) :]}}
        )
    ]


PLAN_RULE = "plan_result"
PLAN_SUBJECT = "plan_key:"


def plan_subject(objective: str) -> str:
    """The memory subject of a planned mission (a digest of its normalised objective)."""
    return PLAN_SUBJECT + hashlib.sha256(canonical(objective).encode()).hexdigest()[:24]


def plan_result_candidates(
    *,
    run_id: str,
    objective: str,
    answer: str,
    results: Iterable[str],
    privacy: Privacy,
) -> list[Candidate]:
    """An episodic system record of a plan whose result passed every check: the objective,
    the answer and the tool results it came from, with the plan run id in provenance. Only
    verified plans are recorded; the record is context for later planning, never evidence
    (later answers are computed again by tools)."""
    goal = objective.strip().replace("\n", " ")[:300]
    res = "; ".join(list(results)[:6])
    body = (
        f"Verified result of an earlier plan. Objective: {goal} Answer: "
        f"{answer.strip()[:400]} Tool results: {res or 'none'}."
    )
    rec = _make(
        "task_outcome",
        body[:1500],
        f"{goal[:90]} ({run_id})",
        rule=PLAN_RULE,
        subject=plan_subject(objective),
        # the answer's digest is part of the value: the same objective verified again with a
        # different answer supersedes the older record instead of reinforcing a stale one
        value="verified:" + hashlib.sha256(answer.strip().encode()).hexdigest()[:16],
        epistemic="system_record",
        importance=3,
        privacy=privacy,
    )
    return [rec.model_copy(update={"refs": {"plan_run": run_id}})]


def programming_candidates(
    *,
    kind: str,
    name: str,
    refs: dict[str, str],
    summary: str,
    items: Iterable[tuple[str, str]],
    privacy: Privacy,
) -> list[Candidate]:
    """A reference to a programming record (project structure, code analysis, diagnosis,
    patch or verification) for project memory: a system record of what was analysed, with
    the record id in provenance, plus up to five *candidates* (important modules, suspected
    or statically confirmed defects, refactoring needs, an applied patch). Every candidate is
    an inference: a diagnosis is never reproduced and an applied patch is never verified by
    V0, so none of them becomes a confirmed fact unless the user confirms it."""
    title = name.strip().replace("\n", " ")[:100]
    rid = refs.get("programming_record", "")
    ref = _make(
        "completed_work",
        f"Programming {kind} '{title}' (record {rid}): {summary[:300]}. Static analysis only; "
        "no code was executed.",
        f"{title} ({rid})",
        rule="programming_record",
        subject=f"programming_record:{rid}",
        value=summary[:200],
        epistemic="system_record",
        importance=3,
        privacy=privacy,
    )
    out = [ref.model_copy(update={"refs": dict(refs)})]
    for mkind, content in list(items)[:5]:
        cand = _make(
            mkind,  # type: ignore[arg-type]
            f"Unverified ({kind} {rid}): {content[:300]}",
            content[:MAX_QUOTE],
            rule="programming_finding",
            subject=None,
            value=None,
            epistemic="inference",
            importance=2,
            privacy=privacy,
        )
        out.append(cand.model_copy(update={"refs": dict(refs)}))
    return out


def discovery_candidates(
    *,
    name: str,
    refs: dict[str, str],
    summary: str,
    hypotheses: Iterable[str],
    privacy: Privacy,
) -> list[Candidate]:
    """A reference to a discovery project for project memory: a system record of the project
    (its id in provenance) plus up to five of its hypotheses as *candidates* with epistemic
    ``hypothesis``. A hypothesis never becomes a fact here; only the user can confirm it."""
    title = name.strip().replace("\n", " ")[:100]
    did = refs.get("discovery_project", "")
    ref = _make(
        "completed_work",
        f"Discovery project '{title}' ({did}): {summary[:300]}. Hypotheses are proposals, "
        "not findings.",
        f"{title} ({did})",
        rule="discovery_project",
        subject=f"discovery_project:{did}",
        value=summary[:200],
        epistemic="system_record",
        importance=3,
        privacy=privacy,
    )
    out = [ref.model_copy(update={"refs": dict(refs)})]
    for content in list(hypotheses)[:5]:
        cand = _make(
            "relation",
            f"Hypothesis (unverified, discovery {did}): {content[:300]}",
            content[:MAX_QUOTE],
            rule="discovery_hypothesis",
            subject=None,
            value=None,
            epistemic="hypothesis",
            importance=2,
            privacy=privacy,
        )
        out.append(cand.model_copy(update={"refs": dict(refs)}))
    return out
