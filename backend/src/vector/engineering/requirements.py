"""Requirements extraction (English and Arabic, rule-based) and normalisation.

Extraction reads the problem statement sentence by sentence. A sentence with a modal verb is
a requirement: "must/shall/has to/needs to/is required to" and "يجب/يلزم/لا بد" are *must*;
"should/preferably" and "ينبغي/يفضل" are *should*; "may/optionally" and "يمكن/يجوز" are *may*.
A numeric criterion in the sentence ("x below 0.05 m", "at most 2 s", "لا يتجاوز 0.05") is
read as a condition, linked to a quantity only when the sentence names a quantity of the model
exactly (its identifier); otherwise it stays unlinked and is reported as needing a mapping.
Nothing is inferred beyond the words.

Normalisation merges the specified requirements with the extracted ones (an extracted
requirement repeating a specified one is dropped), and states for each requirement the
conditions that verify it and whether the model can produce the quantities they need.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from vector.engineering.constraints import Cond
from vector.engineering.spec import Condition, EngineeringProblem

_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫", "01234567890123456789.")
_SPLIT = re.compile(r"(?<!\d)\.(?!\d)|[;!?\n؛؟]")
_ARABIC = re.compile("[؀-ۿ]")
_MUST = re.compile(
    r"\b(must|shall|has to|have to|needs? to|is required to|are required to|required to)\b"
    r"|يجب|يلزم|لا ?بد",
    re.IGNORECASE,
)
_SHOULD = re.compile(
    r"\b(should|ought to|preferably|desirabl[ey])\b|ينبغي|يفضل|يستحسن", re.IGNORECASE
)
_MAY = re.compile(r"\b(may|optionally|could)\b|يمكن|يجوز", re.IGNORECASE)
_NUM = r"([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)"
_UNITS = (
    r"J/\(kg\*K\)|W/\(m\^2\*K\)|W/\(m\*K\)|N\*s/m|N/m|W/m\^2|m\^2|m/s\^2|rad/s|m/s|"
    r"kWh|Wh|MPa|GPa|kPa|Pa|mm|cm|km|kg|kN|kW|MW|kJ|Hz|min|ms|°C|m|s|g|N|W|J|K|h|%"
)
_UNIT = rf"(?:\s*({_UNITS})(?![A-Za-z]))?"
_OPS = {
    "<=": r"<=|≤|=<|at most|no more than|not (?:to )?exceed|not be (?:more|greater) than"
    r"|لا ي?تجاوز|لا تتجاوز|لا يزيد عن|لا تزيد عن",
    "<": r"<|below|less than|under|lower than|smaller than|أقل من|اقل من",
    ">=": r">=|≥|=>|at least|no less than|not (?:be )?(?:less|lower) than|على الأقل|لا يقل عن"
    r"|لا تقل عن",
    ">": r">|above|greater than|more than|higher than|exceeds?|أكبر من|أكثر من|أعلى من",
}
_CRIT = {
    op: re.compile(
        rf"(?:{words})\s*(?:([A-Za-z][A-Za-z0-9_]{{0,23}})\s+)?{_NUM}{_UNIT}", re.IGNORECASE
    )
    for op, words in _OPS.items()
}
_BETWEEN = re.compile(rf"(?:between|بين)\s+{_NUM}\s*(?:and|و)\s*{_NUM}{_UNIT}", re.IGNORECASE)


def _criterion(s: str) -> tuple[str, float, str | None, str, str | None] | None:
    """(operator, value, unit, phrase, name) of the first comparison in the sentence; name is
    an identifier written between the comparison and the number (Arabic order), if any."""
    best: tuple[int, int, str, re.Match[str]] | None = None
    for op, rx in _CRIT.items():
        m = rx.search(s)
        if m and (best is None or (m.start(), -len(m.group(0))) < (best[0], best[1])):
            best = (m.start(), -len(m.group(0)), op, m)
    if best is None:
        return None
    _, _, op, m = best
    return op, float(m.group(2)), m.group(3), m.group(0), m.group(1)


_NUM_UNIT = re.compile(rf"{_NUM}{_UNIT}")
_IDENT = re.compile(r"\b[A-Za-z][A-Za-z0-9_]{0,23}\b")


@dataclass
class Extracted:
    text: str
    priority: str
    language: str
    criterion: Condition | None
    phrase: str  # the matched criterion text
    linked: bool


def _priority(s: str) -> str | None:
    if _MUST.search(s):
        return "must"
    if _SHOULD.search(s):
        return "should"
    if _MAY.search(s):
        return "may"
    return None


def _quantity(sentence: str, quantities: set[str], at: int | None) -> str | None:
    """The quantity a criterion is about: the only model quantity the sentence names (units
    after numbers ignored; a multi-letter name preferred over one-letter names such as an
    article "A"), else the quantity named closest before the comparison."""
    blanked = _NUM_UNIT.sub(lambda m: " " * len(m.group(0)), sentence)
    hits = [(m.start(), m.group(0)) for m in _IDENT.finditer(blanked) if m.group(0) in quantities]
    names = {h[1] for h in hits}
    long_ = {n for n in names if len(n) > 1}
    if len(long_) == 1:
        return long_.pop()
    if len(names) == 1:
        return names.pop()
    if at is not None:
        before = [h for h in hits if h[0] < at]
        if before:
            return before[-1][1]
    return None


def extract(statement: str, quantities: set[str]) -> list[Extracted]:
    out: list[Extracted] = []
    text = statement.translate(_DIGITS).replace("−", "-")
    for raw in _SPLIT.split(text):
        s = " ".join(raw.split())
        if len(s) < 4:
            continue
        pr = _priority(s)
        if pr is None:
            continue
        lang = "ar" if _ARABIC.search(s) else "en"
        crit: Condition | None = None
        phrase = ""
        b = _BETWEEN.search(s)
        found = None if b else _criterion(s)
        at = b.start() if b else (s.find(found[3]) if found else None)
        named = found[4] if found else None
        q = named if named in quantities else _quantity(s, quantities, at)
        if b:
            phrase = b.group(0)
            lo, hi = float(b.group(1)), float(b.group(2))
            if q and hi > lo:
                crit = Condition(
                    quantity=q, operator="between", value=lo, upper=hi, unit=b.group(3)
                )
        elif found:
            op, value, unit, phrase, _ = found
            if q:
                crit = Condition.model_validate(
                    {"quantity": q, "operator": op, "value": value, "unit": unit}
                )
        out.append(
            Extracted(
                text=s[:500],
                priority=pr,
                language=lang,
                criterion=crit,
                phrase=phrase[:120],
                linked=crit is not None,
            )
        )
    return out[:40]


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s.]", " ", text.lower()).split())


def normalize(
    p: EngineeringProblem, conds: list[Cond], producible: set[str]
) -> tuple[list[dict[str, Any]], list[Cond]]:
    """Requirements with their verifying conditions and coverage; also the conditions of
    extracted requirements (to be evaluated like the others)."""
    out: list[dict[str, Any]] = []
    seen = {_norm(x.text) for x in p.requirements}
    seen_crit = {c.condition.text() for c in conds}
    extra: list[Cond] = []
    for spec_req in p.requirements:
        out.append(
            {
                "id": spec_req.id,
                "text": spec_req.text,
                "priority": spec_req.priority,
                "category": spec_req.category,
                "origin": spec_req.origin,
                "verification": spec_req.verification,
                "criterion": spec_req.criterion.text() if spec_req.criterion else None,
            }
        )
    n = 0
    for e in extract(p.statement, producible):
        if _norm(e.text) in seen:
            continue
        if e.criterion is not None and e.criterion.text() in seen_crit:
            continue
        n += 1
        rid = f"RX{n}"
        out.append(
            {
                "id": rid,
                "text": e.text,
                "priority": e.priority,
                "category": "performance" if e.phrase else "functional",
                "origin": "extracted",
                "language": e.language,
                "verification": "constraint_check" if e.criterion else "inspection",
                "criterion": e.criterion.text() if e.criterion else None,
                "unlinked_criterion": None if e.criterion or not e.phrase else e.phrase,
            }
        )
        if e.criterion is not None:
            extra.append(
                Cond(
                    f"{rid}.criterion",
                    "requirement",
                    e.criterion,
                    e.priority == "must",
                    rid,
                    e.text,
                )
            )
    all_conds = [*conds, *extra]
    for r in out:
        linked = [c for c in all_conds if c.requirement == r["id"]]
        r["conditions"] = [c.id for c in linked]
        if not linked:
            r["coverage"] = "not_verifiable"
            r["coverage_note"] = (
                f"the criterion '{r.get('unlinked_criterion')}' names no quantity of the model"
                if r.get("unlinked_criterion")
                else "no condition verifies this requirement"
            )
        elif all(c.condition.quantity in producible for c in linked):
            r["coverage"] = "verifiable"
        else:
            missing = sorted({c.condition.quantity for c in linked} - producible)
            r["coverage"] = "not_producible"
            r["coverage_note"] = f"the model does not produce {', '.join(missing)}"
    return out, extra
