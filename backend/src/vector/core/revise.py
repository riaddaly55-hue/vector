"""A change to the machine that was just designed: "make the upper arm 320 mm long", "with 2 kg
instead", "longer reach, 700 mm", "خلي العضد 320 ملي".

The previous design's own arguments are taken, the named ones replaced, and the same tool builds it
again. Fixed rules, and only when the whole message is understood: a question, a negation or a word
that says something else goes on to the other recognisers.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from vector.core.engines import EngineIntent

ARM = "machine.arm"
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫", "0123456789.")
_VOWELS = re.compile("[\u064b-\u0652]")
_N = r"(?P<n>\d+(?:\.\d+)?)"
_MM = {"mm": 1.0, "cm": 10.0, "m": 1000.0}
_LEN = (
    r"(?:(?P<cm>cm|centimet(?:er|re)s?|سم|سنتي(?:متر)?|سنتيمتر)|"
    r"(?P<mm>mm|millimet(?:er|re)s?|مم|ملم|ملي(?:متر)?|مليمتر)|(?P<m>m|met(?:er|re)s?|متر))(?!\w)"
)
_KG = r"(?:(?P<kg>kg|kilos?|kilograms?|كجم|كغ|كيلو(?:جرام|غرام)?)|(?P<g>g|grams?|جرام|غرام))(?!\w)"

# argument -> (names, unit, smallest, largest, English, Arabic)
_FIELDS: dict[str, tuple[str, str, float, float, str, str]] = {
    "upper_mm": (
        r"upper[\s-]?arm|(?:ال)?عضد|(?:ال)?[دذ]راع\s+(?:ال)?(?:علوي[ةه]?|فوقاني[ةه]?)",
        _LEN, 100, 700, "upper arm", "العضد",
    ),
    "fore_mm": (
        r"fore[\s-]?arm|lower\s+arm|(?:ال)?ساعد|(?:ال)?[دذ]راع\s+(?:ال)?(?:سفلي[ةه]?|تحتاني[ةه]?)",
        _LEN, 80, 700, "forearm", "الساعد",
    ),
    "reach_mm": (
        r"\breach\b|\barm\b|(?:ال)?مدى|(?:ال)?[دذ]راع|(?:ال)?وصول|(?:ال)?طول(?:[هة]ا?)?",
        _LEN, 300, 900, "reach", "المدى",
    ),
    "payload_kg": (
        r"payload|load|carry|lift|hold|(?:ال)?حمول[ةه]|(?:ال)?حمل|[يت]?شيل|[يت]رفع",
        _KG, 0.1, 5, "payload", "الحمولة",
    ),
}  # fmt: skip
_OTHER = re.compile(
    r"\b(?:not|don['’]?t|never|without|why|how|what|which|if|would|should|does|is|are|stress|"
    r"compare|cost|motor|gripper|add|remove|material|steel|titanium|gear)\b|[?؟]|"
    r"(?<!\w)(?:لا|مش|ليه|إيه|ايه|كام|لو|هل|ضيف|شيلي)(?!\w)"
)
_WORDS = """make set change turn put let us let's it its the a an to of and with now please be is
    that up only just instead can you could me for use give have length long longer short shorter so
    bigger smaller increase decrease reduce extend raise lower heavier lighter by arm robot robotic
    model design weight mass reach load payload millimetre millimeter
    خلي خليه خليها خلّي اعمل اعملي اعمله اعملها غير غيّر غيره طول طوله طولها الطول يبقى تبقى يكون
    بقى من فضلك لو سمحت كده بس دلوقتي بدل ل الى إلى ب ال على وزن بوزن كبر كبّر صغر صغّر زود زوّد
    قلل قلّل قصر قصّر دراع الدراع ذراع الذراع الروبوت روبوت تكون عايز عايزه عايزها اللي و هو هي
    أطول اطول أقصر اقصر أكبر اكبر"""
_SMALL = frozenset(_WORDS.split())
_MORE = {"more", "less", "زيادة", "كمان"}
_BY = re.compile(r"\bby\s*$|(?:بمقدار|(?<!\w)ب)\s*$")
_AFTER = re.compile(r"\s*(?:longer|shorter|more|less|أطول|اطول|أقصر|اقصر|زيادة|كمان)")
_CHANGE_AR = re.compile(r"(?<!\w)(?:زود|زوّد|قلل|قلّل|قصر|قصّر|كبر|كبّر|صغر|صغّر)(?!\w)")
_TO_AR = re.compile(r"(?<!\w)(?:ل|لـ|إلى|الى|لحد)\s*$")
_DOWN = re.compile(
    r"\b(?:short\w*|reduce|decrease|lower|less|smaller)\b|قصر|قصّر|قلل|قلّل|صغر|صغّر|أقل|اقل"
)


def _fmt(key: str, v: float) -> tuple[str, str]:
    kg = key.endswith("_kg")
    return f"{v:g} {'kg' if kg else 'mm'}", f"{v:g} {'كجم' if kg else 'مم'}"


def _one(clause: str) -> tuple[str, float, float] | None:
    """(argument, value, sign: 0 for the new value itself, ±1 for a change by it)"""
    for key, (names, unit, *_rest) in _FIELDS.items():
        name = re.search(names, clause)
        value = re.search(_N + r"\s*" + unit, clause)
        if value is None or (name is None and key != "payload_kg"):
            continue
        left = clause.replace(value[0], " ", 1)
        if name is not None:
            left = left.replace(name[0], " ", 1)
        sign = 0.0
        before, after = clause[: value.start()], clause[value.end() :]
        if (
            _BY.search(before)
            or _AFTER.match(after)
            or (_CHANGE_AR.search(before) and not _TO_AR.search(before))
        ):
            sign = -1.0 if _DOWN.search(clause) else 1.0
        words = set(re.findall(r"[^\W\d_]+(?:['’][a-z]+)?", left)) - _MORE
        if re.search(r"\d", left) or words - _SMALL:
            return None
        g = value.groupdict()
        scale = (
            next((_MM[k] for k in _MM if g.get(k)), 1.0) if "mm" in g else (1e-3 if g["g"] else 1.0)
        )
        return key, float(value["n"]) * scale, sign
    return None


def read(text: str, tool_id: str, arguments: Mapping[str, Any]) -> EngineIntent | None:
    """The same design again with the named changes, or None when the message is not that."""
    if tool_id != ARM or len(text) > 200 or "\n" in text.strip():
        return None
    t = _VOWELS.sub("", text.translate(_DIGITS).lower()).strip(" .!،,")
    if _OTHER.search(t):
        return None
    args = dict(arguments)
    named: list[tuple[str, float]] = []
    for clause in re.split(r"\s*(?:,|،|\band\b|(?<!\w)و(?=\s))\s*", t):
        hit = _one(clause)
        if hit is None:
            return None
        key, value, sign = hit
        if sign:
            reach = float(args.get("reach_mm", 450))
            upper = float(args.get("upper_mm") or round(0.55 * reach))
            now = {"upper_mm": upper, "fore_mm": reach - upper, "reach_mm": reach,
                   "payload_kg": float(args.get("payload_kg", 1))}[key]  # fmt: skip
            value = now + sign * value
        lo, hi = _FIELDS[key][2:4]
        if not lo <= value <= hi or key in dict(named):
            return None
        named.append((key, round(value, 3)))
        if key == "fore_mm":  # the upper arm stays; the reach follows
            reach = float(args.get("reach_mm", 450))
            args["upper_mm"] = float(args.get("upper_mm") or round(0.55 * reach))
            args["reach_mm"] = args["upper_mm"] + value
        elif key == "reach_mm":
            args["reach_mm"] = round(value, 3)
            if "upper_mm" not in dict(named):
                args.pop("upper_mm", None)
        else:
            args[key] = round(value, 3)
    reach = float(args.get("reach_mm", 450))
    share = float(args["upper_mm"]) / reach if args.get("upper_mm") else 0.55
    if not 300 <= reach <= 900 or not 0.35 <= share <= 0.7:
        return None
    en = ", ".join(f"{_FIELDS[k][4]} {_fmt(k, v)[0]}" for k, v in named)
    ar = "، ".join(f"{_FIELDS[k][5]} {_fmt(k, v)[1]}" for k, v in named)
    return EngineIntent(
        ARM, args, "robot arm design (CAD, finite elements, MuJoCo, system models)",
        {"en": f"The same arm again with {en}", "ar": f"نفس الذراع مع {ar}"},
    )  # fmt: skip


__all__ = ["read"]
