"""Small dimensional analysis for parameter and constraint units (no optional package).

``parse("W/(m^2*K)")`` returns ``(scale_to_SI, dims)`` with ``dims`` the exponents of
(m, kg, s, A, K, mol, cd), or ``None`` for a unit it does not know. It supports SI base and
common derived units, decimal prefixes, ``*``, ``/``, ``^`` and parentheses. Affine
temperature units (°C, °F) are recognised as temperatures but flagged: their conversion needs
an offset, so they are never silently scaled. Unknown units are reported as unknown, not
guessed. Full unit arithmetic stays with ``science.quantity`` (Pint, optional).
"""

from __future__ import annotations

import re

Dims = tuple[int, int, int, int, int, int, int]
_Z: Dims = (0, 0, 0, 0, 0, 0, 0)


def _d(m: int = 0, kg: int = 0, s: int = 0, a: int = 0, k: int = 0, mol: int = 0) -> Dims:
    return (m, kg, s, a, k, mol, 0)


BASE: dict[str, tuple[float, Dims]] = {
    "m": (1.0, _d(m=1)),
    "g": (1e-3, _d(kg=1)),
    "s": (1.0, _d(s=1)),
    "A": (1.0, _d(a=1)),
    "K": (1.0, _d(k=1)),
    "mol": (1.0, _d(mol=1)),
    "cd": (1.0, (0, 0, 0, 0, 0, 0, 1)),
    "N": (1.0, _d(m=1, kg=1, s=-2)),
    "J": (1.0, _d(m=2, kg=1, s=-2)),
    "W": (1.0, _d(m=2, kg=1, s=-3)),
    "Pa": (1.0, _d(m=-1, kg=1, s=-2)),
    "Hz": (1.0, _d(s=-1)),
    "C": (1.0, _d(s=1, a=1)),
    "V": (1.0, _d(m=2, kg=1, s=-3, a=-1)),
    "ohm": (1.0, _d(m=2, kg=1, s=-3, a=-2)),
    "Ω": (1.0, _d(m=2, kg=1, s=-3, a=-2)),
    "F": (1.0, _d(m=-2, kg=-1, s=4, a=2)),
    "T": (1.0, _d(kg=1, s=-2, a=-1)),
    "Wb": (1.0, _d(m=2, kg=1, s=-2, a=-1)),
    "H": (1.0, _d(m=2, kg=1, s=-2, a=-2)),
    "L": (1e-3, _d(m=3)),
    "l": (1e-3, _d(m=3)),
    "bar": (1e5, _d(m=-1, kg=1, s=-2)),
    "eV": (1.602176634e-19, _d(m=2, kg=1, s=-2)),
    "Wh": (3600.0, _d(m=2, kg=1, s=-2)),
    "Ah": (3600.0, _d(s=1, a=1)),
    "t": (1000.0, _d(kg=1)),  # tonne
}
# non-prefixable units
PLAIN: dict[str, tuple[float, Dims]] = {
    "min": (60.0, _d(s=1)),
    "h": (3600.0, _d(s=1)),
    "hr": (3600.0, _d(s=1)),
    "hour": (3600.0, _d(s=1)),
    "hours": (3600.0, _d(s=1)),
    "day": (86400.0, _d(s=1)),
    "days": (86400.0, _d(s=1)),
    "year": (31557600.0, _d(s=1)),
    "years": (31557600.0, _d(s=1)),
    "yr": (31557600.0, _d(s=1)),
    "week": (604800.0, _d(s=1)),
    "weeks": (604800.0, _d(s=1)),
    "month": (2629800.0, _d(s=1)),  # mean Gregorian month (1/12 year)
    "months": (2629800.0, _d(s=1)),
    "rpm": (1 / 60, _d(s=-1)),
    "percent": (0.01, _Z),
    "%": (0.01, _Z),
    "1": (1.0, _Z),
    "dimensionless": (1.0, _Z),
    "deg": (0.017453292519943295, _Z),
    "rad": (1.0, _Z),
    "kgf": (9.80665, _d(m=1, kg=1, s=-2)),
}
AFFINE = {"°C", "degC", "celsius", "°F", "degF", "fahrenheit"}
PREFIX = {
    "p": 1e-12,
    "n": 1e-9,
    "u": 1e-6,
    "µ": 1e-6,
    "μ": 1e-6,
    "m": 1e-3,
    "c": 1e-2,
    "d": 1e-1,
    "k": 1e3,
    "M": 1e6,
    "G": 1e9,
    "T": 1e12,
}
# Arabic and spelled-out aliases used by the intake
ALIASES = {
    "كيلوواط": "kW",
    "كيلو واط": "kW",
    "ميغاواط": "MW",
    "واط": "W",
    "كيلوواط ساعة": "kWh",
    "واط ساعة": "Wh",
    "كغ": "kg",
    "كجم": "kg",
    "كيلوغرام": "kg",
    "كيلوجرام": "kg",
    "غرام": "g",
    "جرام": "g",
    "طن": "t",
    "متر": "m",
    "م": "m",
    "كم": "km",
    "كيلومتر": "km",
    "سم": "cm",
    "ملم": "mm",
    "ساعة": "h",
    "ساعات": "h",
    "دقيقة": "min",
    "دقائق": "min",
    "ثانية": "s",
    "ثوان": "s",
    "يوم": "day",
    "أيام": "day",
    "شهر": "month",
    "أشهر": "month",
    "شهور": "month",
    "أسبوع": "week",
    "أسابيع": "week",
    "سنة": "year",
    "سنوات": "year",
    "ملي واط": "mW",
    "ميلي واط": "mW",
    "درجة مئوية": "°C",
    "كلفن": "K",
    "فولت": "V",
    "أمبير": "A",
    "باسكال": "Pa",
    "لتر": "L",
    "نيوتن": "N",
    "جول": "J",
    "كم/ساعة": "km/h",
    "kph": "km/h",
    "mph": "mi/h",
    "watts": "W",
    "watt": "W",
    "kilowatts": "kW",
    "kilowatt": "kW",
    "kilograms": "kg",
    "kilogram": "kg",
    "grams": "g",
    "meters": "m",
    "metres": "m",
    "kilometers": "km",
    "kilometres": "km",
    "seconds": "s",
    "minutes": "min",
    "volts": "V",
    "liters": "L",
    "litres": "L",
}
PLAIN["mi"] = (1609.344, _d(m=1))
PLAIN["ft"] = (0.3048, _d(m=1))
PLAIN["in"] = (0.0254, _d(m=1))
PLAIN["lb"] = (0.45359237, _d(kg=1))

_TOKEN = re.compile(r"\s*(\(|\)|\*|/|\^|·|-?[0-9]+(?:\.[0-9]+)?|[A-Za-zµμΩ°%][A-Za-z0-9µμΩ°%]*)")


def is_affine(unit: str | None) -> bool:
    return bool(unit) and unit.strip() in AFFINE  # type: ignore[union-attr]


def _symbol(sym: str) -> tuple[float, Dims] | None:
    if sym in PLAIN:
        return PLAIN[sym]
    if sym in BASE:
        return BASE[sym]
    if sym == "kg":
        return (1.0, _d(kg=1))
    for p, f in PREFIX.items():
        if sym.startswith(p) and sym[len(p) :] in BASE:
            sc, dims = BASE[sym[len(p) :]]
            return (f * sc, dims)
    return None


def _mul(a: tuple[float, Dims], b: tuple[float, Dims], sign: int = 1) -> tuple[float, Dims]:
    return (
        a[0] * (b[0] ** sign),
        tuple(x + sign * y for x, y in zip(a[1], b[1], strict=True)),  # type: ignore[return-value]
    )


def _pow(a: tuple[float, Dims], n: int) -> tuple[float, Dims]:
    return (a[0] ** n, tuple(x * n for x in a[1]))  # type: ignore[return-value]


def parse(unit: str | None) -> tuple[float, Dims] | None:
    if unit is None:
        return None
    u = ALIASES.get(unit.strip(), unit.strip())
    if u in AFFINE:
        return (1.0, _d(k=1))
    pos = 0
    tokens: list[str] = []
    while pos < len(u):
        m = _TOKEN.match(u, pos)
        if m is None:
            return None
        tokens.append(m.group(1))
        pos = m.end()
    if not tokens:
        return None
    i = 0

    def factor() -> tuple[float, Dims] | None:
        nonlocal i
        if i >= len(tokens):
            return None
        tok = tokens[i]
        if tok == "(":
            i += 1
            v = expr()
            if v is None or i >= len(tokens) or tokens[i] != ")":
                return None
            i += 1
        elif re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", tok):
            i += 1
            v = (float(tok), _Z)
        else:
            i += 1
            v = _symbol(tok)
            if v is None:
                return None
        if i < len(tokens) and tokens[i] == "^":
            i += 1
            if i >= len(tokens) or not re.fullmatch(r"-?[0-9]+", tokens[i]):
                return None
            v = _pow(v, int(tokens[i]))
            i += 1
        return v

    def expr() -> tuple[float, Dims] | None:
        nonlocal i
        v = factor()
        while v is not None and i < len(tokens) and tokens[i] in ("*", "/", "·"):
            op = tokens[i]
            i += 1
            w = factor()
            if w is None:
                return None
            v = _mul(v, w, -1 if op == "/" else 1)
        return v

    out = expr()
    return out if out is not None and i == len(tokens) else None


def compatible(a: str | None, b: str | None) -> bool | None:
    """True/False when both units are known; None when either is unknown or missing."""
    pa, pb = parse(a), parse(b)
    if pa is None or pb is None:
        return None
    return pa[1] == pb[1]


def to_si(value: float, unit: str | None) -> float | None:
    """Value in SI base units; None for unknown or affine units (offset needed)."""
    if unit is None or is_affine(unit):
        return None
    p = parse(unit)
    return None if p is None else value * p[0]


NAMES = {
    _d(m=2, kg=1, s=-3): "power",
    _d(m=2, kg=1, s=-2): "energy",
    _d(kg=1): "mass",
    _d(m=1): "length",
    _d(s=1): "time",
    _d(k=1): "temperature",
    _d(m=1, s=-1): "speed",
    _d(m=-1, kg=1, s=-2): "pressure",
    _d(m=1, kg=1, s=-2): "force",
    _d(m=3): "volume",
    _d(m=2): "area",
    _Z: "dimensionless",
    _d(m=2, s=-2): "specific energy",
    _d(m=2, s=-3): "specific power",
}


def dimension_name(unit: str | None) -> str | None:
    p = parse(unit)
    return None if p is None else NAMES.get(p[1], "derived")
