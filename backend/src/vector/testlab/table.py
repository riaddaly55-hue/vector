"""Reads measured tables (CSV text): finds the columns and brings them to one unit each."""

from __future__ import annotations

import csv
import itertools
import math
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
    guessed: list[str] = field(default_factory=list)


STRESS = {"mpa": 1, "n/mm2": 1, "n/mm²": 1, "n/mm^2": 1, "megapascal": 1, "kpa": 1e-3, "pa": 1e-6,
          "gpa": 1e3, "bar": 0.1, "psi": 0.00689476, "ksi": 6.89476, "msi": 6894.76,
          "kn/mm2": 1e3, "millipascal": 1e-9, "kgf/mm2": 9.80665, "kg/mm2": 9.80665}  # fmt: skip
FORCE = {"n": 1.0, "newton": 1.0, "newtons": 1.0, "kn": 1e3, "mn": 1e-3, "meganewton": 1e6,
         "dan": 10.0,
         "lbs": 4.44822, "lbf": 4.44822,
         "lb": 4.44822, "kgf": 9.80665, "kg": 9.80665, "gf": 0.00980665, "نيوتن": 1.0}  # fmt: skip
LENGTH = {"mm": 1.0, "cm": 10.0, "m": 1e3, "µm": 1e-3, "um": 1e-3, "in": 25.4, "inch": 25.4,
          "inches": 25.4, "ft": 304.8, "مم": 1.0}  # fmt: skip
TIME_S = {"s": 1.0, "sec": 1.0, "second": 1.0, "seconds": 1.0, "ms": 1e-3, "min": 60.0,
          "mins": 60.0, "minutes": 60.0, "h": 3600.0, "hr": 3600.0, "hrs": 3600.0, "hour": 3600.0,
          "hours": 3600.0, "d": 86400.0, "day": 86400.0, "days": 86400.0, "wk": 604800.0,
          "week": 604800.0, "weeks": 604800.0, "month": 2629800.0, "months": 2629800.0,
          "yr": 31557600.0, "year": 31557600.0, "years": 31557600.0, "ساعة": 3600.0,
          "يوم": 86400.0, "أسبوع": 604800.0, "سنة": 31557600.0, "ث": 1.0}  # fmt: skip
#: how a unit is written in an answer
SHOWN = {"mpa": "MPa", "n": "N", "c": "°C", "pa.s": "Pa·s", "pa": "Pa"}
#: short words in a heading that are no unit
WORDS = frozenset(
    """true eng test max min. mean avg no nr at of raw data oven air set real load
    head axis abs rel log corr cell peel lap load drop deg""".split()  # noqa: SIM905
)

STRAIN = Column("strain", r"strain(?![\s_]*rate)|elongation|انفعال|استطالة|^ε",
                {"%": 0.01, "percent": 0.01, "pct": 0.01, "mm/mm": 1, "m/m": 1, "in/in": 1,
                 "-": 1, "1": 1, "µε": 1e-6, "ue": 1e-6, "microstrain": 1e-6}, "?")  # fmt: skip
SIGMA = Column("stress", r"stress(?![\s_]*rate)|إجهاد|sigma|σ", STRESS, "mpa")
LOAD = Column("force", r"force|load|قوة|حمل", FORCE, "n")
TRAVEL = Column(
    "travel", r"extension|displacement|travel|crosshead|position|إزاحة|تمدد", LENGTH, "mm"
)
SPECIMEN = Column("specimen", r"specimen|sample|عينة|test\s*no", {}, text=True)
RATE = Column(
    "rate",
    r"shear[\s_]*rate|(?<!strain )(?<!strain_)rate|معدل",
    {"1/s": 1, "sec-1": 1, "1/sec": 1, "s-1": 1, "s^-1": 1, "s⁻¹": 1, "/s": 1, "1/min": 1 / 60},
    "1/s",
)
VISCOSITY = Column("viscosity", r"viscosity|لزوجة|eta|η",
                   {"pa.s": 1, "pa·s": 1, "pas": 1, "pa s": 1, "mpa.s": 1e-3, "mpa·s": 1e-3,
                    "mpas": 1e-3, "cp": 1e-3, "cps": 1e-3, "megapa.s": 1e6,
                    "p": 0.1, "kpa.s": 1e3}, "pa.s")  # fmt: skip
SHEAR = Column(
    "shear", r"stress|إجهاد|tau|τ", {"pa": 1, "kpa": 1e3, "mpa": 1e6, "millipascal": 1e-3}, "pa"
)
TEMP = Column(
    "temp",
    r"temp(?:erature)?|درجة|حرارة|^t(?![a-z])",
    {
        "c": 1,
        "°c": 1,
        "°م": 1,
        "celsius": 1,
        "k": 1,
        "°k": 1,
        "kelvin": 1,
        "f": 1,
        "°f": 1,
        "fahrenheit": 1,
    },
    "c",
)
TIME = Column("time", r"time|زمن|وقت|^t(?![a-z])", TIME_S, "h")
MODULUS = Column("modulus", r"modulus|stiffness|معامل|صلابة", STRESS, "mpa")
PROPERTY = Column("value", r"value|property|strength|elongation|strain|hardness|retention|"
                  r"toughness|result|response|"
                  r"قيمة|خاصية|مقاومة",
                  {}, "")  # fmt: skip


_GROUPS = re.compile(r"[+-]?[1-9]\d{0,2}(,\d{3})+(\.\d*)?")


def _number(s: str, comma: bool) -> float | None:
    """``comma``: the comma is the decimal sign and the point divides thousands."""
    s = s.strip().replace("\u2212", "-").translate(str.maketrans("٠١٢٣٤٥٦٧٨٩٫", "0123456789."))
    if comma:
        turned = s.translate(str.maketrans(",.", ".,"))
        s = turned if "," not in turned or _GROUPS.fullmatch(turned) else s
    if _GROUPS.fullmatch(s):
        s = s.replace(",", "")
    if len(s) > 32 or not re.fullmatch(r"[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d{1,3})?", s):
        return None
    v = float(s)
    return v if abs(v) < 1e30 else None


def clean(s: str) -> str:
    """Name of a group for answers: letters, digits and a few signs, short. The middle of a long
    name goes: the ends tell names apart."""
    s = re.sub(r"[^\w .+\-/%°]", "", s).strip()
    return (s if len(s) <= 24 else f"{s[:12].rstrip()}…{s[-11:].lstrip()}") or "?"


def distinct(raw: list[str]) -> list[str]:
    """Short names, different ones for different texts."""
    out: list[str] = []
    used: set[str] = set()
    count: dict[str, int] = {}
    for r in raw:
        name = base = clean(r)
        while name in used:
            count[base] = count.get(base, 1) + 1
            name = f"{base} ({count[base]})"
        used.add(name)
        out.append(name)
    return out


def split(text: str) -> tuple[list[list[str]], bool]:
    """Rows of cells, and whether the comma is a decimal sign."""
    rows, comma = _split(text)
    if len(rows[0]) > 200 or max(map(len, rows[0])) > 200:
        raise ValueError("at most 200 columns, each with a heading of at most 200 characters")
    return rows, comma


def _below(text: str, wanted: list[Column]) -> str:
    """Without the lines a machine writes above the table (specimen, date, width): from the first
    line that names two of the wanted columns."""
    lines = [x for x in text.replace("\r", "\n").split("\n") if x.strip()]
    for i, line in enumerate(lines[:40]):
        cells = [c.strip(' "') for c in re.split(r"[\t;,]", line)]
        if len(cells) > 1 and all(_PLAIN.fullmatch(c) for c in cells if c):
            return text  # numbers before any heading
        bare = [re.sub(r"[\[(].*", "", c).replace("_", " ").strip() for c in cells]
        if sum(any(re.search(c.names, b, re.I) for b in bare) for c in wanted) >= 2:
            return "\n".join(lines[i:])
    return text


def _split(text: str) -> tuple[list[list[str]], bool]:
    lines = [x for x in text.replace("\r", "\n").replace("\ufeff", "").split("\n")
             if x.strip() and not x.lstrip().startswith("#")]  # fmt: skip
    if len(lines) > MAX_ROWS + 1:
        raise ValueError(f"at most {MAX_ROWS} rows")
    if len(lines) < 2:
        raise ValueError("give a table: one row of headings, then one row for each measurement")
    probe = lines[1]
    sign = next((c for c in ("\t", ";", ",") if c in re.sub(r'"[^"]*"', "", probe)), None)
    if sign is None:
        # single words and numbers divided by blanks; the heading may hold brackets
        return [re.split(r"\s{2,}|\s+(?![\[(])", x.strip()) for x in lines], False
    try:
        rows = [[c.strip() for c in next(csv.reader([x], delimiter=sign, skipinitialspace=True))]
                for x in lines]  # fmt: skip
    except csv.Error as exc:
        raise ValueError("the table cannot be read") from exc
    for n, cells in enumerate(rows[1:], 2):
        if any(cells[len(rows[0]) :]):
            raise ValueError(f"row {n} has more cells than the first row: put numbers that hold "
                             "a comma in quotes")  # fmt: skip
    # which sign is the decimal one? the last of both in a cell, else the one that cannot divide
    # thousands
    point = comma = 0
    for cells in rows[1:200]:
        for c in cells:
            if not _PLAIN.fullmatch(c):
                continue
            if "," in c and "." in c:
                comma += 9 * (c.rfind(",") > c.rfind("."))
                point += 9 * (c.rfind(".") > c.rfind(","))
            elif "," in c:
                comma += 1 if sign != "," or not _GROUPS.fullmatch(c) else 0
            else:
                point += "." in c
    if comma > point and sign != ",":
        dots = [[c for r in rows[1:200] if i < len(r) and _PLAIN.fullmatch(c := r[i])]
                for i in range(len(rows[0]))]  # fmt: skip
        with_comma = [c for col in dots for c in col if "," in c]
        if all(_GROUPS.fullmatch(c) for c in with_comma):
            return rows, _smoother(dots)
    return rows, comma > point


_PLAIN = re.compile(r"[+\-\u2212]?[\d.,]+([eE][+-]?\d+)?")


def _smoother(cols: list[list[str]]) -> bool:
    """Every comma could divide thousands or be a decimal sign: take the reading in which the
    numbers of a column follow each other more closely. True: decimal sign."""
    jumps = [0.0, 0.0]
    for col in cols:
        if not any("," in c for c in col):
            continue
        for way in (0, 1):
            v = [abs(_number(c, way == 1) or 0.0) for c in col]
            v = [x for x in v if x > 0]
            jumps[way] += sum(abs(math.log(b / a)) for a, b in itertools.pairwise(v))
    if abs(jumps[0] - jumps[1]) < 0.5:
        raise ValueError(
            "the commas can divide thousands or be decimal signs: write 1250 or 1.25 instead"
        )
    return jumps[1] < jumps[0]


def _norm(unit: str) -> str:
    """One way to write a unit: small letters, no blanks around signs. Capitals tell mega from
    milli."""
    u = unit.strip().replace("º", "°").replace("µ", "µ").replace("μ", "µ")
    u = re.sub(r"\s*([/*·.^])\s*", r"\1", u.replace("⋅", "·"))
    if u in ("MN", "mPa"):
        return {"MN": "meganewton", "mPa": "millipascal"}[u]
    big = re.fullmatch(r"MPa[ .*·-]?s", u)
    u = re.sub(r"^deg\.? ?([cfk])$", r"°\1", u.lower())
    if re.fullmatch(r"[mk]?pa[ .*·-]?s(ec)?", u):
        u = re.sub(r"[ .*·-]?s(ec)?$", ".s", u)
    return "megapa.s" if big else u


def _brackets(head: str) -> list[str]:
    return [_norm(m) for m in re.findall(r"[\[(]([^\[(\])]{0,40})[\])]", head) if m.strip()]


def _unit(head: str, col: Column) -> str:
    """Unit in the heading, "" without one; a short word that may be an unknown unit is refused."""
    held = _brackets(head)
    for unit in held:
        if unit in col.units:
            return unit
    known = ", ".join(col.units)
    strange = [u for u in held if u not in WORDS]
    if strange and len(held) == 1:
        raise ValueError(
            f"unit {clean(strange[0])!r} of the column {col.key} is not known; use one of {known}"
        )
    bare = re.sub(r"[\[(].*", "", head).replace("_", " ").strip()
    rest = re.sub(col.names, " ", bare, count=1, flags=re.I).strip(" ,:-/=")
    if (whole := _norm(rest)) in col.units and whole not in ("1", "-"):
        return whole
    words = [w for w in map(_norm, re.split(r"[\s,:=]+", rest)) if w]
    for w in reversed(words):
        if w in col.units and w not in ("1", "-"):
            return w
    for w in words:
        short = 1 < len(w) <= 4 and not re.fullmatch(r"(ch|no)?\.?\d+", w) and w not in WORDS
        if short or re.search(r"[/²^%°·]", w):
            raise ValueError(
                f"is {clean(w)!r} in the heading of {col.key} a unit? It is not known: write one "
                f"in brackets, of {known}"
            )
    return ""


def _joined(rows: list[list[str]], found: dict[str, int], cols: dict[str, Column]) -> bool:
    """Is the row below the headings a row of units? Then it is joined to them."""
    below = rows[1]
    cells = {k: _norm(below[i].strip("[]() ")) for k, i in found.items()
             if i < len(below) and cols[k].units and below[i].strip()}  # fmt: skip
    if not cells or any(re.fullmatch(r"[-+]?[\d.,]+", c) and c != "1" for c in cells.values()):
        return False
    sure = any(u in cols[k].units and u not in ("1", "-") for k, u in cells.items())
    if not sure and not any(below[found[k]].lstrip()[:1] in ("(", "[") for k in cells):
        return False
    for k in cells:
        i = found[k]
        rows[0][i] = f"{rows[0][i]} ({below[i].strip().strip('[]()')})"
    return True


def read(text: str, wanted: list[Column], order: tuple[str, ...] = ()) -> Table:
    """The wanted columns that exist. ``order``: what the columns are when there is no heading."""
    rows, comma = split(_below(text, wanted))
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
                bare = re.sub(r"[\[(].*", "", h).replace("_", " ").strip().lower()
                if i in found.values() or not re.search(c.names, bare, re.I):
                    continue
                # "t (h)" is a time, not a temperature: another column knows this unit
                other = [u for u in _brackets(h) if u not in c.units]
                if other and any(re.search(q.names, bare, re.I) and set(other) & set(q.units)
                                 for q in wanted if q is not c):  # fmt: skip
                    continue
                found[c.key] = i
                break
        if len(rows) > 2 and _joined(rows, found, by_key):
            heads, body = rows[0], rows[2:]
    scale: dict[str, float] = {}
    for key, i in found.items():
        c = by_key[key]
        if c.text:
            continue
        unit = _unit(heads[i], c) if c.units else ""
        if unit not in c.units:
            unit = c.usual
            if c.units and c.usual != "?":
                out.notes.append(f"{key} read in {SHOWN.get(c.usual, c.usual)}")
        if unit == "millipascal" and c.units is STRESS:
            unit = "mpa"  # nobody pulls plastic with a thousandth of a pascal
            out.notes.append(f"{key} in mPa read as MPa")
        elif unit in ("millipascal", "megapa.s"):
            big = unit == "megapa.s"
            out.notes.append(f"{key} read in {'megapascal seconds' if big else 'millipascal'}")
        scale[key] = c.units.get(unit, 1.0) if unit != "?" else -1.0
        if key == "temp" and unit in ("k", "°k", "kelvin"):
            scale[key] = -2.0
        elif key == "temp" and unit in ("f", "°f", "fahrenheit"):
            scale[key] = -3.0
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
            words[k].append(r[found[k]].strip() if found[k] < len(r) else "")
    if out.skipped:
        out.notes.append(
            f"{out.skipped} row{'s' if out.skipped > 1 else ''} without numbers left out"
        )
    for k, vs in keep.items():
        s = scale[k]
        if s == -1.0:
            out.guessed.append(k)  # strain without a unit: percent when it goes past 1.5
            s = 0.01 if vs and max(vs) > 1.5 else 1.0
            out.notes.append(f"{k} has no unit: read as {'percent' if s == 0.01 else 'a fraction'}")
        if s == -2.0:
            out.numbers[k] = [v - 273.15 for v in vs]
        elif s == -3.0:
            out.numbers[k] = [(v - 32) / 1.8 for v in vs]
        else:
            out.numbers[k] = [v * s for v in vs]
        if k == "temp" and min(out.numbers[k], default=0) <= -273.15:
            raise ValueError("a temperature at or below absolute zero: check its unit")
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
    return list(zip(distinct(list(seen)), seen.values(), strict=True))
