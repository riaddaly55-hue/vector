"""Reads measured tables (CSV text): finds the columns and brings them to one unit each."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

MAX_ROWS = 20_000


@dataclass(frozen=True)
class Column:
    """``names``: pattern for the heading; ``units``: factor to the unit used here; ``usual``: unit
    assumed when the heading has none."""

    key: str
    names: str
    units: dict[str, float]
    usual: str = ""
    text: bool = False


@dataclass
class Table:
    numbers: dict[str, list[float]] = field(default_factory=dict)
    texts: dict[str, list[str]] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    skipped: int = 0


STRESS = {"mpa": 1, "n/mm2": 1, "n/mm²": 1, "kpa": 1e-3, "pa": 1e-6, "gpa": 1e3, "psi": 0.00689476}
FORCE = {"n": 1.0, "kn": 1e3, "lbf": 4.44822, "kgf": 9.80665, "نيوتن": 1.0}
LENGTH = {"mm": 1.0, "cm": 10.0, "m": 1e3, "µm": 1e-3, "um": 1e-3, "in": 25.4, "مم": 1.0}
TIME_S = {"s": 1.0, "sec": 1.0, "ms": 1e-3, "min": 60.0, "h": 3600.0, "hours": 3600.0, "d": 86400.0,
          "days": 86400.0, "ساعة": 3600.0, "يوم": 86400.0, "ث": 1.0}  # fmt: skip

STRAIN = Column("strain", r"strain|elongation|انفعال|استطالة",
                {"%": 0.01, "mm/mm": 1, "m/m": 1, "-": 1, "1": 1, "µε": 1e-6}, "?")  # fmt: skip
SIGMA = Column("stress", r"stress|إجهاد|sigma|σ", STRESS, "mpa")
LOAD = Column("force", r"force|load|قوة|حمل", FORCE, "n")
TRAVEL = Column(
    "travel", r"extension|displacement|travel|crosshead|position|إزاحة|تمدد", LENGTH, "mm"
)
SPECIMEN = Column("specimen", r"specimen|sample|عينة|test\s*no", {}, text=True)
RATE = Column(
    "rate", r"shear\s*rate|rate|معدل", {"1/s": 1, "s-1": 1, "s^-1": 1, "s⁻¹": 1, "/s": 1}, "1/s"
)
VISCOSITY = Column("viscosity", r"viscosity|لزوجة|eta|η",
                   {"pa.s": 1, "pa·s": 1, "pas": 1, "pa s": 1, "mpa.s": 1e-3, "mpa·s": 1e-3,
                    "mpas": 1e-3, "cp": 1e-3, "p": 0.1, "kpa.s": 1e3}, "pa.s")  # fmt: skip
SHEAR = Column("shear", r"stress|إجهاد|tau|τ", {"pa": 1, "kpa": 1e3, "mpa": 1e6}, "pa")
TEMP = Column("temp", r"temp\w*|درجة|حرارة|^t$", {"c": 1, "°c": 1, "°م": 1, "k": 1}, "c")
TIME = Column("time", r"time|زمن|وقت", TIME_S, "h")
MODULUS = Column("modulus", r"modulus|stiffness|معامل|صلابة", STRESS, "mpa")
PROPERTY = Column("value", r"value|property|strength|retention|toughness|result|response|"
                  r"قيمة|خاصية|مقاومة",
                  {}, "")  # fmt: skip


def _number(s: str, comma: bool) -> float | None:
    s = s.strip().replace("\u2212", "-").translate(str.maketrans("٠١٢٣٤٥٦٧٨٩٫", "0123456789."))
    if comma:
        s = s.replace(",", ".")
    if len(s) > 32 or not re.fullmatch(r"[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d{1,3})?", s):
        return None
    v = float(s)
    return v if abs(v) < 1e30 else None


def clean(s: str) -> str:
    """Name of a group for answers: letters, digits and a few signs, short."""
    return re.sub(r"[^\w .+\-/%°]", "", s).strip()[:24] or "?"


def split(text: str) -> tuple[list[list[str]], bool]:
    """Rows of cells, and whether the comma is a decimal sign."""
    lines = [x for x in text.replace("\r", "\n").replace("\ufeff", "").split("\n")
             if x.strip() and not x.lstrip().startswith("#")]  # fmt: skip
    if len(lines) > MAX_ROWS + 1:
        raise ValueError(f"at most {MAX_ROWS} rows")
    if len(lines) < 2:
        raise ValueError("give a table: one row of headings, then one row for each measurement")
    probe = lines[min(1, len(lines) - 1)]
    sign = next((c for c in ("\t", ";") if c in probe), None)
    if sign:
        dots = sum("." in x for x in lines[1:20])
        commas = sum("," in x for x in lines[1:20])
        return [[c.strip().strip('"') for c in x.split(sign)] for x in lines], commas > dots
    if "," in probe:
        return [[c.strip().strip('"') for c in x.split(",")] for x in lines], False
    # single words and numbers divided by blanks; the heading may hold brackets
    return [re.split(r"\s{2,}|\s+(?![\[(])", x.strip()) for x in lines], False


def _unit(head: str) -> str:
    m = re.search(r"[\[(]\s*([^\])]{0,20}?)\s*[\])]", head)
    if m:
        return m[1].lower()
    m = re.search(r"[_\s,/](%|[a-zµ]{1,4}(?:[./·]?s)?)$", head.strip().lower())
    return m[1] if m else ""


def read(text: str, wanted: list[Column], order: tuple[str, ...] = ()) -> Table:
    """The wanted columns that exist. ``order``: what the columns are when there is no heading."""
    rows, comma = split(text)
    out, by_key = Table(), {c.key: c for c in wanted}
    first = [_number(c, comma) for c in rows[0]]
    if all(v is not None for v in first) and order:
        found = {k: i for i, k in enumerate(order[: len(first)])}
        heads = [""] * len(first)
        body = rows
        out.notes.append("no headings: read as " + ", ".join(found))
    else:
        heads, body, found = rows[0], rows[1:], {}
        for c in wanted:
            for i, h in enumerate(heads):
                bare = re.sub(r"[\[(].*", "", h).strip().lower()
                if i not in found.values() and re.search(c.names, bare, re.I):
                    found[c.key] = i
                    break
    scale: dict[str, float] = {}
    for key, i in found.items():
        c = by_key[key]
        if c.text:
            continue
        unit = _unit(heads[i]) if c.units else ""
        if unit and unit not in c.units and re.search(r"[\[(]", heads[i]):
            raise ValueError(f"unit {clean(unit)!r} of the column {key} is not known; use one of "
                             + ", ".join(c.units))  # fmt: skip
        if unit not in c.units:
            unit = c.usual
            if c.units and c.usual != "?":
                out.notes.append(f"{key} read in {'°C' if key == 'temp' else c.usual}")
        scale[key] = c.units.get(unit, 1.0) if unit != "?" else -1.0
        if key == "temp" and unit == "k":
            scale[key] = -2.0
    keep: dict[str, list[float]] = {k: [] for k in found if not by_key[k].text}
    words: dict[str, list[str]] = {k: [] for k in found if by_key[k].text}
    for r in body:
        got = {
            k: _number(r[i], comma) if i < len(r) else None for k, i in found.items() if k in keep
        }
        if any(v is None for v in got.values()):
            out.skipped += 1
            continue
        for k, v in got.items():
            keep[k].append(float(v or 0.0))
        for k in words:
            words[k].append(clean(r[found[k]]) if found[k] < len(r) else "?")
    if out.skipped:
        out.notes.append(f"{out.skipped} rows without numbers left out")
    for k, vs in keep.items():
        s = scale[k]
        if s == -1.0:  # strain without a unit: percent when it goes past 1.5
            s = 0.01 if vs and max(vs) > 1.5 else 1.0
            out.notes.append(f"{k} has no unit: read as {'percent' if s == 0.01 else 'a fraction'}")
        out.numbers[k] = [v - 273.15 for v in vs] if s == -2.0 else [v * s for v in vs]
    out.texts = words
    if not any(out.numbers.values()):
        raise ValueError("no rows with numbers in the columns "
                         + ", ".join(c.key for c in wanted if not c.text))  # fmt: skip
    return out


def groups(t: Table, key: str) -> list[tuple[str, list[int]]]:
    """Rows of each name in a text column, in the order they come."""
    names = t.texts.get(key)
    if not names:
        return [("1", list(range(len(next(iter(t.numbers.values()))))))]
    seen: dict[str, list[int]] = {}
    for i, n in enumerate(names):
        seen.setdefault(n, []).append(i)
    return list(seen.items())
