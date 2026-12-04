"""Rule-based reading of short English and Arabic computation requests.

``interpret("solve x^2 - 5x + 6 = 0")`` or ``interpret("حل المعادلة x^2 - 5x + 6 = 0")``
returns the tool and the structured, schema-validated arguments it implies, or ``None`` when
no rule matches. Nothing is computed or executed here: the result is a proposal that still
goes through the Tool Registry and Guardian. Rules are deliberately narrow; a request they do
not recognise is left to a model or to the user, never guessed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from vector.scientific.catalog import OPERATIONS
from vector.scientific.errors import ComputeError
from vector.scientific.expr import parse, parse_equation

_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_TASHKEEL = re.compile("[ً-ْـ]")
_NUMBER_LIST = r"([-+]?\d[\d.eE+\-]*(?:\s*[,;]\s*[-+]?\d[\d.eE+\-]*)+)"


@dataclass(frozen=True)
class Interpretation:
    tool_id: str
    arguments: dict[str, Any]
    language: str  # "en" | "ar"
    rule: str
    notes: tuple[str, ...] = field(default_factory=tuple)


def _clean(text: str) -> str:
    t = text.translate(_DIGITS).replace("،", ",").replace("؛", ";").replace("٫", ".")
    t = _TASHKEEL.sub("", t)
    t = re.sub("[أإآ]", "ا", t).replace("ى", "ي")
    return re.sub(r"\s+", " ", t).strip().rstrip("?.؟!")


def _numbers(s: str) -> list[float]:
    return [float(x) for x in re.split(r"\s*[,;]\s*", s.strip()) if x]


def _equations(s: str) -> list[str]:
    parts = [p.strip() for p in re.split(r"\s*;\s*|\s+and\s+|\s+و\s+", s) if p.strip()]
    if len(parts) == 1 and s.count("=") > 1 and "," in s:
        parts = [p.strip() for p in s.split(",") if p.strip()]
    return parts


def _var(expr: str, given: str | None) -> str:
    if given:
        return given
    names = re.findall(r"(?<![A-Za-z])([a-z])(?![A-Za-z(])", expr)
    return "x" if "x" in names or not names else sorted(set(names))[0]


Rule = tuple[str, str, re.Pattern[str]]
_SIMPLIFY_MODES = {
    "simplify": "simplify",
    "expand": "expand",
    "factor": "factor",
    "factorise": "factor",
    "factorize": "factor",
    "بسط": "simplify",
    "اختصر": "simplify",
    "انشر": "expand",
    "فك": "expand",
    "حلل": "factor",
}
_STAT_WORDS = {
    "mean": "describe",
    "average": "describe",
    "median": "describe",
    "variance": "describe",
    "standard deviation": "describe",
    "describe": "describe",
    "statistics of": "describe",
    "outliers in": "outliers",
    "outliers of": "outliers",
    "المتوسط": "describe",
    "متوسط": "describe",
    "الوسط الحسابي": "describe",
    "الوسيط": "describe",
    "التباين": "describe",
    "الانحراف المعياري": "describe",
    "احصاءات": "describe",
    "القيم الشاذة في": "outliers",
}

_EN: list[tuple[str, re.Pattern[str]]] = [
    (
        "solve",
        re.compile(
            r"^(?:solve|find the solutions? (?:of|to))\s+(?:the\s+)?"
            r"(?:equations?|system)?\s*:?\s*(?P<eq>.+?)"
            r"(?:\s+for\s+(?P<vars>[a-z](?:\s*,\s*[a-z])*))?$",
            re.I,
        ),
    ),
    (
        "differentiate",
        re.compile(
            r"^(?:differentiate|find the derivative of|derivative of)\s+"
            r"(?P<expr>.+?)(?:\s+with respect to\s+(?P<var>[a-z]\w*))?"
            r"(?:\s+at\s+[a-z]\w*\s*=\s*(?P<at>\S+))?$",
            re.I,
        ),
    ),
    (
        "integrate",
        re.compile(
            r"^(?:integrate|integral of|find the integral of)\s+(?P<expr>.+?)"
            r"(?:\s+d(?P<dvar>[a-z]))?(?:\s+with respect to\s+(?P<var>[a-z]\w*))?"
            r"(?:\s+from\s+(?P<lo>\S+)\s+to\s+(?P<hi>\S+))?$",
            re.I,
        ),
    ),
    (
        "limit",
        re.compile(
            r"^(?:limit of|find the limit of)\s+(?P<expr>.+?)\s+as\s+(?P<var>[a-z]\w*)"
            r"\s*(?:->|→|approaches|tends to|goes to)\s*(?P<point>\S+)$",
            re.I,
        ),
    ),
    (
        "convert",
        re.compile(
            r"^(?:convert\s+)?(?P<value>[-+]?\d[\d.]*(?:e[-+]?\d+)?)\s*"
            r"(?P<from>.+?)\s+(?:to|into|in)\s+(?P<to>.+)$",
            re.I,
        ),
    ),
    (
        "equivalent",
        re.compile(
            r"^(?:is|are)\s+(?P<a>.+?)\s+(?:equal to|equivalent to|and)\s+"
            r"(?P<b>.+?)(?:\s+(?:equivalent|equal|identical))?$",
            re.I,
        ),
    ),
    (
        "simplify",
        re.compile(r"^(?P<mode>simplify|expand|factor|factorise|factorize)\s+(?P<expr>.+)$", re.I),
    ),
]
_AR: list[tuple[str, re.Pattern[str]]] = [
    (
        "solve",
        re.compile(
            r"^(?:حل|اوجد حل|اوجد حلول|جد حل)\s*(?:المعادلة|المعادلات|النظام)?\s*:?\s*"
            r"(?P<eq>.+?)(?:\s+بالنسبة\s+(?:الي|ل)\s*(?P<vars>[a-z](?:\s*,\s*[a-z])*))?$"
        ),
    ),
    (
        "differentiate",
        re.compile(
            r"^(?:اشتق|احسب مشتقة|مشتقة|جد مشتقة|اوجد مشتقة)\s+(?:الدالة\s+)?"
            r"(?P<expr>.+?)(?:\s+بالنسبة\s+(?:الي|ل)\s*(?P<var>[a-z]\w*))?"
            r"(?:\s+عند\s+[a-z]\w*\s*=\s*(?P<at>\S+))?$"
        ),
    ),
    (
        "integrate",
        re.compile(
            r"^(?:كامل|احسب تكامل|تكامل|اوجد تكامل)\s+(?:الدالة\s+)?(?P<expr>.+?)"
            r"(?:\s+بالنسبة\s+(?:الي|ل)\s*(?P<var>[a-z]\w*))?"
            r"(?:\s+من\s+(?P<lo>\S+)\s+(?:الي|حتي)\s+(?P<hi>\S+))?$"
        ),
    ),
    (
        "limit",
        re.compile(
            r"^(?:نهاية|احسب نهاية|اوجد نهاية)\s+(?P<expr>.+?)\s+عندما\s+"
            r"(?P<var>[a-z]\w*)\s*(?:->|→|تقترب من|يقترب من|تؤول الي|يؤول الي)\s*"
            r"(?P<point>\S+)$"
        ),
    ),
    (
        "convert",
        re.compile(
            r"^(?:حول|تحويل|كم يساوي)\s+(?P<value>[-+]?\d[\d.]*)\s*(?P<from>.+?)"
            r"\s+(?:الي|ل|بال)\s*(?P<to>.+)$"
        ),
    ),
    ("equivalent", re.compile(r"^هل\s+(?P<a>.+?)\s+(?:يساوي|تساوي|مكافئ ل|مكافئة ل)\s*(?P<b>.+)$")),
    ("simplify", re.compile(r"^(?P<mode>بسط|اختصر|انشر|فك|حلل)\s+(?:المقدار\s+)?(?P<expr>.+)$")),
]


def _stats(t: str, lang: str) -> Interpretation | None:
    for word, analysis in sorted(_STAT_WORDS.items(), key=lambda kv: -len(kv[0])):
        m = re.match(
            rf"^(?:(?:compute|find|calculate|احسب|اوجد)\s+)?(?:the\s+)?{re.escape(word)}"
            rf"\s+(?:of\s+|للقيم\s+|للاعداد\s+|القيم\s+|ل\s*)?{_NUMBER_LIST}$",
            t,
            re.I,
        )
        if m:
            return _make(
                "science.statistics",
                {"analysis": analysis, "x": _numbers(m.group(1))},
                lang,
                "statistics",
            )
    return None


def _make(tool: str, args: dict[str, Any], lang: str, rule: str) -> Interpretation | None:
    try:
        OPERATIONS[tool].spec.model_validate(args)
        for key in ("expression", "left", "right", "lower", "upper", "point", "at"):
            if isinstance(args.get(key), str):
                parse(args[key])
        for eq in args.get("equations", []):
            parse_equation(eq)
    except (ValidationError, ValueError, ComputeError):
        return None  # not a well-formed request: nothing is proposed
    return Interpretation(tool, args, lang, rule)


def interpret(text: str) -> Interpretation | None:
    if not isinstance(text, str) or not text.strip() or len(text) > 2000:
        return None
    t = _clean(text)
    lang = "ar" if re.search(r"[؀-ۿ]", t) else "en"
    rules = _AR if lang == "ar" else _EN
    for rule, pattern in rules:
        m = pattern.match(t)
        if m is None:
            continue
        g = m.groupdict()
        if rule == "solve":
            eqs = _equations(g["eq"])
            args: dict[str, Any] = {"equations": eqs}
            if g.get("vars"):
                args["variables"] = [v.strip() for v in g["vars"].split(",")]
            found = _make("math.solve", args, lang, rule)
        elif rule == "differentiate":
            args = {"expression": g["expr"], "variable": _var(g["expr"], g.get("var"))}
            if g.get("at"):
                args["at"] = g["at"]
            found = _make("math.differentiate", args, lang, rule)
        elif rule == "integrate":
            args = {
                "expression": g["expr"],
                "variable": _var(g["expr"], g.get("var") or g.get("dvar")),
            }
            if g.get("lo") and g.get("hi"):
                args |= {"lower": g["lo"], "upper": g["hi"]}
            found = _make("math.integrate", args, lang, rule)
        elif rule == "limit":
            found = _make(
                "math.limit",
                {"expression": g["expr"], "variable": g["var"], "point": g["point"]},
                lang,
                rule,
            )
        elif rule == "convert":
            found = _make(
                "science.unit_convert",
                {
                    "value": float(g["value"]),
                    "from_unit": g["from"].strip(),
                    "to_unit": g["to"].strip(),
                },
                lang,
                rule,
            )
        elif rule == "equivalent":
            found = _make("math.equivalent", {"left": g["a"], "right": g["b"]}, lang, rule)
        else:
            found = _make(
                "math.simplify",
                {"expression": g["expr"], "mode": _SIMPLIFY_MODES[g["mode"].lower()]},
                lang,
                rule,
            )
        if found is not None:
            return found
    return _stats(t, lang)
