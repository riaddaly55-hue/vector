"""Stage 5: constraint extraction and contradiction detection (deterministic, EN/AR).

Numeric bounds are read with their unit and converted to a base unit per dimension, so
"at most 2 hours" and "at least 150 minutes" on the same subject are recognised as
incompatible. Currencies are never converted into each other (no exchange rates are known),
so bounds in different currencies are never compared. Must / must-not statements about the
same action are flagged too. Every contradiction quotes the user's own text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from vector.reasoning.schemas import Constraint, Contradiction
from vector.reasoning.text import normalize, sentences

# unit -> (dimension, factor to base unit)
_UNITS: dict[str, tuple[str, float]] = {}


def _unit(dimension: str, factor: float, *names: str) -> None:
    for n in names:
        _UNITS[n] = (dimension, factor)


_unit("time", 1e-3, "ms", "millisecond", "milliseconds", "ملي ثانية", "مللي ثانية")
_unit("time", 1, "s", "sec", "secs", "second", "seconds", "ثانية", "ثوان", "ثواني")
_unit("time", 60, "min", "mins", "minute", "minutes", "دقيقة", "دقائق")
_unit("time", 3600, "h", "hr", "hrs", "hour", "hours", "ساعة", "ساعات")
_unit("time", 86400, "day", "days", "يوم", "أيام", "ايام", "يومًا", "يوما")
_unit("time", 604800, "week", "weeks", "أسبوع", "أسابيع", "اسبوع", "اسابيع")
_unit("time", 2_592_000, "month", "months", "شهر", "أشهر", "شهور", "اشهر")
_unit("time", 31_536_000, "year", "years", "سنة", "سنوات", "عام", "أعوام")
_unit("data", 1e3, "kb")
_unit("data", 1e6, "mb", "ميجابايت", "ميغابايت")
_unit("data", 1e9, "gb", "جيجابايت", "غيغابايت", "جيجا")
_unit("data", 1e12, "tb", "تيرابايت")
_unit("mass", 1e-3, "g", "gram", "grams", "غرام", "جرام")
_unit("mass", 1, "kg", "kilogram", "kilograms", "كيلوغرام", "كيلوجرام", "كغ", "كجم")
_unit("length", 1e-2, "cm")
_unit("length", 1, "m", "meter", "meters", "metre", "metres", "متر", "أمتار")
_unit("length", 1e3, "km", "kilometer", "kilometers", "كيلومتر", "كم")
_unit("power", 1, "w", "watt", "watts", "واط")
_unit("power", 1e3, "kw", "كيلوواط")
_unit("percent", 1, "%", "percent", "بالمئة", "بالمائة", "٪")
_unit("money:usd", 1, "$", "usd", "dollar", "dollars", "دولار", "دولارات")
_unit("money:eur", 1, "€", "eur", "euro", "euros", "يورو")
_unit("money:sar", 1, "sar", "riyal", "riyals", "ريال")
_unit("money:aed", 1, "aed", "dirham", "dirhams", "درهم")
_unit("count", 1, "users", "user", "people", "items", "requests", "مستخدم", "مستخدمين", "شخص")

_UNIT_RE = "|".join(sorted((re.escape(u) for u in _UNITS), key=len, reverse=True))
_NUM = r"(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
_CUR = r"([$€])?\s?"
_QTY = rf"{_CUR}{_NUM}\s?(?:({_UNIT_RE})(?![A-Za-zء-ي]))?"

_UPPER_PRE = (
    r"at most|no more than|not more than|maximum(?: of)?|max\.?|under|less than|below|up to|"
    r"not (?:to )?exceed|cannot exceed|can't exceed|must not exceed|within|<=|≤|<|"
    r"(?:أ|و)?لا\s+(?:يزيد|تزيد|يتجاوز|تتجاوز|يتعدى|تتعدى)\s+(?:[\u0621-\u064A]+\s+)?(?:عن|على)|"
    r"(?:و)?لا\s+(?:يزيد|تزيد|يتجاوز|تتجاوز|يتعدى|تتعدى)|بحد أقصى|كحد أقصى|"
    r"أقل من|اقل من|خلال|في غضون|حتى"
)
_LOWER_PRE = (
    r"at least|no less than|not less than|minimum(?: of)?|min\.?|more than|over|above|>=|≥|>|"
    r"(?:و)?لا\s+(?:يقل|تقل)\s+عن|بحد أدنى|كحد أدنى|على الأقل|أكثر من|اكثر من"
)
_INNER_SUBJECT = re.compile(r"لا\s+\S+\s+([\u0621-\u064A]+)\s+(?:عن|على)$")
# a negation just before a lower-bound marker ("not take more than") turns it into a cap
_NEGATED = re.compile(r"\b(?:not|never|n't)(?:\s+\w+){0,2}\s*$", re.IGNORECASE)
_EXACT_PRE = r"exactly|precisely|بالضبط|تماما"
_UPPER_POST = r"or less|or fewer|at most|max(?:imum)?|كحد أقصى|أو أقل|او أقل"
_LOWER_POST = r"or more|at least|minimum|كحد أدنى|على الأقل|أو أكثر|او أكثر"

_BOUND = re.compile(
    rf"(?P<pre>{_UPPER_PRE}|{_LOWER_PRE}|{_EXACT_PRE})\s*{_QTY}"
    rf"|{_QTY}\s*(?P<post>{_UPPER_POST}|{_LOWER_POST})",
    re.IGNORECASE,
)
_UPPER_SET = re.compile(rf"^(?:{_UPPER_PRE}|{_UPPER_POST})$", re.IGNORECASE)
_LOWER_SET = re.compile(rf"^(?:{_LOWER_PRE}|{_LOWER_POST})$", re.IGNORECASE)

_MUST_NOT = re.compile(
    r"\b(?:must not|mustn't|must never|is not allowed to|are not allowed to|may not)\b\s+(.+)"
    r"|(?:يجب\s+(?:ألا|أن\s+لا|الا)|لا\s+يجب\s+أن|ممنوع|يمنع|غير\s+مسموح)\s+(.+)",
    re.IGNORECASE,
)
_SHOULD_NOT = re.compile(
    r"\b(?:should not|shouldn't|preferably not)\b\s+(.+)|(?:يفضل\s+ألا)\s+(.+)", re.IGNORECASE
)
_MUST = re.compile(
    r"\b(?:must|has to|have to|needs to|need to|is required to|are required to)\b\s+(.+)"
    r"|(?:يجب\s+أن|لا\s+بد\s+أن|لابد\s+أن|يلزم\s+أن|يجب)\s+(.+)",
    re.IGNORECASE,
)
_PREFER = re.compile(
    r"\b(?:should|preferably|ideally|would like to)\b\s+(.+)"
    r"|(?:يفضل\s+أن|يستحسن\s+أن|ينبغي\s+أن)\s+(.+)",
    re.IGNORECASE,
)
# "I need to decide between ..." states the task, not a constraint on the solution.
_TASK_VERB = re.compile(
    r"^(?:decide|choose|pick|select|know|understand|figure|find out|determine|compare|"
    r"analy[sz]e|evaluate|assess|exceed|go over|surpass|be (?:more|less|over|under)|"
    r"يتجاوز|تتجاوز|يزيد|تزيد|يقل|تقل|أقرر|نقرر|أختار|نختار|أعرف|نعرف|أفهم|أحدد|نحدد|أقارن|نقارن)",
    re.IGNORECASE,
)
_RULES = (
    (_MUST_NOT, "must_not", True),
    (_SHOULD_NOT, "must_not", False),
    (_MUST, "must", True),
    (_PREFER, "preference", False),
)
_STOP = {
    "the",
    "a",
    "an",
    "our",
    "my",
    "its",
    "their",
    "this",
    "that",
    "be",
    "is",
    "are",
    "was",
    "must",
    "should",
    "and",
    "but",
    "with",
    "of",
    "for",
    "to",
    "it",
    "we",
    "i",
    "total",
    "at",
    "most",
    "least",
    "not",
    "no",
    "than",
    "more",
    "less",
    "up",
    "or",
    "can",
    "will",
    "needs",
    "need",
    "requires",
    "require",
    "takes",
    "take",
    "has",
    "have",
    "been",
    "within",
    "و",
    "أن",
    "ان",
    "يكون",
    "تكون",
    "في",
    "من",
    "على",
    "إلى",
    "الى",
    "لكن",
    "ولكن",
    "مع",
}
_WORD = re.compile(r"[A-Za-zء-ي][A-Za-zء-ي'-]*")


@dataclass
class _Bound:
    kind: str
    value: float
    unit: str | None
    dimension: str | None
    canonical: float | None
    subject: str | None
    text: str


def _subject(before: str) -> str | None:
    words = [w for w in _WORD.findall(before)[-4:] if w.casefold() not in _STOP]
    if not words:
        return None
    w = str(words[-1]).casefold()
    return w[2:] if w.startswith("ال") and len(w) > 4 else w  # Arabic definite article


def _qty(
    cur: str | None, num: str, unit: str | None
) -> tuple[float, str | None, str | None, float | None]:
    value = float(num.replace(",", ""))
    name = (cur or unit or "").casefold() or None
    if name and name in _UNITS:
        dim, factor = _UNITS[name]
        return value, name, dim, value * factor
    return value, name, None, None


def extract(text: str) -> tuple[list[Constraint], list[Contradiction]]:
    norm = normalize(text)
    found: list[Constraint] = []
    bounds: list[tuple[str, _Bound]] = []
    for start, end in sentences(norm):
        s = norm[start:end]
        last_subject: str | None = None
        prev_end = 0
        for m in _BOUND.finditer(s):
            g = m.groupdict()
            marker = (g["pre"] or g["post"] or "").strip()
            groups = m.groups()
            # groups: pre, cur, num, unit, cur2, num2, unit2, post
            cur, num, unit = (groups[1], groups[2], groups[3]) if g["pre"] else groups[4:7]
            if num is None:
                continue
            if _UPPER_SET.match(marker):
                kind = "upper_bound"
            elif _LOWER_SET.match(marker):
                # "must not take more than 2 s" / "should never be over 5 W" cap the value
                negated = g["pre"] and _NEGATED.search(s[max(0, m.start() - 30) : m.start()])
                kind = "upper_bound" if negated else "lower_bound"
            else:
                kind = "exact"
            value, uname, dim, canonical = _qty(cur, num, unit)
            inner = _INNER_SUBJECT.search(marker)  # "ألا تزيد المدة عن": the subject is inside
            subject = (
                (_subject(inner.group(1)) if inner else None)
                or _subject(s[prev_end : m.start()])
                or last_subject
            )
            last_subject = subject
            prev_end = m.end()
            cid = f"C{len(found) + 1}"
            quote = text[start + m.start() : start + m.end()].strip()
            found.append(
                Constraint(
                    id=cid,
                    text=quote,
                    kind=kind,
                    subject=subject,
                    value=value,
                    unit=uname,
                    dimension=dim,
                    canonical_value=canonical,
                    hard=True,
                )
            )
            bounds.append((cid, _Bound(kind, value, uname, dim, canonical, subject, quote)))
        if s.rstrip().endswith(("?", "؟")):
            continue  # a question asks; it does not constrain the answer
        for rx, kind, hard in _RULES:
            m2 = rx.search(s)
            if m2 is None:
                continue
            raw_obj = m2.group(1) or m2.group(2) or ""
            obj = _clause(raw_obj)
            if _BOUND.search(raw_obj) and len(_WORD.findall(obj)) <= 1:
                break  # "must not take more than 2 s": the numeric bound already states it
            if obj and not _TASK_VERB.match(obj):
                found.append(
                    Constraint(
                        id=f"C{len(found) + 1}",
                        text=text[start:end],
                        kind=kind,
                        subject=_action_key(obj),
                        hard=hard,
                    )
                )
            break
    return found, _contradictions(found, bounds)


_JOIN = re.compile(r"\s+(?:and|but|while|whereas)\s+|\s+و(?=[\u0621-\u064A])", re.IGNORECASE)


def _clause(obj: str) -> str:
    """The modal's own clause: stop at a numeric bound or at the next joined clause."""
    bound = _BOUND.search(obj)
    if bound is not None:
        obj = obj[: bound.start()]
        joins = list(_JOIN.finditer(obj))
        if joins:
            obj = obj[: joins[-1].start()]
    return obj.strip(" .,;:!?؟،")


def _action_key(obj: str) -> str:
    words = [w.casefold() for w in _WORD.findall(obj) if w.casefold() not in _STOP]
    return " ".join(words[:6])


def _contradictions(
    found: list[Constraint], bounds: list[tuple[str, _Bound]]
) -> list[Contradiction]:
    out: list[Contradiction] = []
    groups: dict[tuple[str, str], list[tuple[str, _Bound]]] = {}
    for cid, b in bounds:
        if b.dimension is None or b.canonical is None:
            continue
        groups.setdefault((b.dimension, b.subject or b.dimension), []).append((cid, b))
    for (dim, subject), items in groups.items():
        uppers = [(c, b) for c, b in items if b.kind in ("upper_bound", "exact")]
        lowers = [(c, b) for c, b in items if b.kind in ("lower_bound", "exact")]
        for cu, bu in uppers:
            for cl, bl in lowers:
                if cu == cl or bu.canonical is None or bl.canonical is None:
                    continue
                if bl.canonical > bu.canonical:
                    out.append(
                        Contradiction(
                            constraints=sorted({cu, cl}),
                            explanation=(
                                f'"{bl.text}" and "{bu.text}" cannot both hold for '
                                f"{subject} ({dim}): the lower bound exceeds the upper bound"
                            ),
                        )
                    )
    musts = [c for c in found if c.kind == "must" and c.subject]
    nots = [c for c in found if c.kind == "must_not" and c.subject]
    for must in musts:
        for forbid in nots:
            if must.subject == forbid.subject:
                out.append(
                    Contradiction(
                        constraints=[must.id, forbid.id],
                        explanation=f'"{must.text}" requires what "{forbid.text}" forbids',
                    )
                )
    seen: set[tuple[str, ...]] = set()
    unique = []
    for c in out:
        key = tuple(c.constraints)
        if key not in seen:
            seen.add(key)
            unique.append(c)
    return unique
