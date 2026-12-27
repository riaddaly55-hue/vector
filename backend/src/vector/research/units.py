"""Units as papers write them, and numbers with them (pure; standard library only).

``numbers`` finds values, ranges and tolerances with a unit in a sentence and gives them in one
unit per kind of quantity, so that sources can be compared. Lost superscripts (``10 7 cycles``,
``W m-1 K-1``) are common in text taken from PDF files and are read as what they were."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

#: kind of quantity -> (unit shown, [(pattern of the unit, factor to the unit shown)])
_D = r"\s?[·⋅*.\s]?\s?"  # between two units
_I = r"\s?(?:\^|\*\*)?\s?[-−–]\s?1"  # to the power of -1
#: degree signs as PDF files give them: °, the letter º, ring operators, a ring above
_DEG = r"[°º◦∘˚]"
_K = rf"(?:{_DEG}\s?C|K)"
KINDS: dict[str, tuple[str, list[tuple[str, float]]]] = {
    "toughness": ("MPa·m^½", [
        (rf"MPa{_D}(?:√\s?\(?m\)?|m\s?\^?\s?\(?(?:1/2|0\.5|½)\)?|sqrt\(?m\)?)", 1.0),
        (rf"kPa{_D}(?:√\s?\(?m\)?|m\s?\^?\s?\(?(?:1/2|0\.5|½)\)?)", 1e-3),
        (rf"ksi{_D}(?:√\s?in\.?|in\s?\^?\s?(?:1/2|0\.5|½))", 1.0988),
    ]),
    "viscosity": ("Pa·s", [(rf"mPa{_D}s", 1e-3), (rf"Pa{_D}s", 1.0), (r"cP", 1e-3)]),
    "stress": ("MPa", [
        (r"GPa", 1e3), (r"MPa", 1.0), (r"kPa", 1e-3), (r"N\s?/\s?mm\s?(?:\^?2|²)", 1.0),
        (r"ksi", 6.894757), (r"psi", 6.894757e-3), (r"bar", 0.1), (r"TPa", 1e6), (r"Pa", 1e-6),
    ]),
    "heat conductivity": ("W/(m·K)", [
        (rf"W\s?/\s?\(?\s?m{_D}{_K}\)?", 1.0), (rf"W\s?/\s?m\s?/\s?{_K}", 1.0),
        (rf"W{_D}m{_I}{_D}{_K}{_I}", 1.0), (rf"W{_D}\(\s?m{_D}{_K}\s?\){_I}", 1.0),
        (rf"kW\s?/\s?\(?\s?m{_D}{_K}\)?", 1e3),
        (rf"mW\s?/\s?\(?\s?m{_D}{_K}\)?", 1e-3), (rf"mW{_D}m{_I}{_D}{_K}{_I}", 1e-3),
        (rf"W\s?/\s?\(?\s?cm{_D}{_K}\)?", 100.0),
    ]),
    "heat transfer": ("W/(m²·K)", [
        (rf"W\s?/\s?\(?\s?m\s?(?:\^?2|²){_D}{_K}\)?", 1.0),
        (rf"kW\s?/\s?\(?\s?m\s?(?:\^?2|²){_D}{_K}\)?", 1e3),
        (rf"W{_D}m\s?\^?\s?[-−–]\s?2{_D}{_K}{_I}", 1.0),
    ]),
    "heat capacity": ("J/(kg·K)", [
        (rf"kJ\s?/\s?\(?\s?kg{_D}{_K}\)?", 1e3), (rf"J\s?/\s?\(?\s?kg{_D}{_K}\)?", 1.0),
        (rf"J\s?/\s?\(?\s?g{_D}{_K}\)?", 1e3), (rf"J{_D}kg{_I}{_D}{_K}{_I}", 1.0),
        (rf"kJ{_D}kg{_I}{_D}{_K}{_I}", 1e3), (rf"J{_D}g{_I}{_D}{_K}{_I}", 1e3),
    ]),
    "expansion": ("1e-6/K", [
        (rf"(?:ppm|µm\s?/\s?m)\s?/\s?{_K}", 1.0), (rf"ppm{_D}{_K}{_I}", 1.0),
        (rf"(?:/\s?{_K}|{_K}{_I})", 1e6),
    ]),
    "electric conductivity": ("S/m", [
        (rf"MS\s?/\s?m|MS{_D}m{_I}", 1e6), (rf"mS\s?/\s?cm|mS{_D}cm{_I}", 0.1),
        (rf"S\s?/\s?cm|S{_D}cm{_I}", 100.0), (rf"S\s?/\s?m|S{_D}m{_I}", 1.0),
    ]),
    "resistivity": ("Ω·m", [
        (rf"[µμ]\s?[ΩΩ]{_D}cm", 1e-8), (rf"n[ΩΩ]{_D}m", 1e-9), (rf"m[ΩΩ]{_D}cm", 1e-5),
        (rf"[ΩΩ]{_D}cm", 1e-2), (rf"[ΩΩ]{_D}m", 1.0),
    ]),
    "density": ("kg/m³", [
        (rf"g\s?/\s?(?:cm\s?(?:\^?3|³)|cc)|g{_D}cm\s?\^?\s?[-−–]\s?3", 1e3),
        (rf"kg\s?/\s?m\s?(?:\^?3|³)|kg{_D}m\s?\^?\s?[-−–]\s?3", 1.0),
        (r"mg\s?/\s?cm\s?(?:\^?3|³)", 1.0),
    ]),
    "specific energy": ("Wh/kg", [
        (rf"kWh\s?/\s?kg|kWh{_D}kg{_I}", 1e3), (rf"Wh\s?/\s?kg|W{_D}h{_D}kg{_I}|Wh{_D}kg{_I}", 1.0),
        (rf"MJ\s?/\s?kg|MJ{_D}kg{_I}", 277.7778), (rf"kJ\s?/\s?kg|kJ{_D}kg{_I}", 0.2777778),
    ]),
    "energy per volume": ("Wh/L", [(rf"Wh\s?/\s?[Ll]|Wh{_D}[Ll]{_I}", 1.0)]),
    "specific capacity": ("mAh/g", [
        (rf"mA\s?h\s?/\s?g|mA{_D}h{_D}g{_I}", 1.0), (rf"A\s?h\s?/\s?kg|A{_D}h{_D}kg{_I}", 1.0),
    ]),
    "specific power": ("W/kg", [
        (rf"kW\s?/\s?kg|kW{_D}kg{_I}", 1e3), (rf"W\s?/\s?kg|W{_D}kg{_I}", 1.0),
    ]),
    "current density": ("mA/cm²", [
        (rf"mA\s?/\s?cm\s?(?:\^?2|²)|mA{_D}cm\s?\^?\s?[-−–]\s?2", 1.0),
        (rf"A\s?/\s?cm\s?(?:\^?2|²)|A{_D}cm\s?\^?\s?[-−–]\s?2", 1e3),
        (rf"A\s?/\s?m\s?(?:\^?2|²)|A{_D}m\s?\^?\s?[-−–]\s?2", 0.1),
    ]),
    "surface energy": ("mJ/m²", [
        (r"mJ\s?/\s?m\s?(?:\^?2|²)|mN\s?/\s?m", 1.0), (r"kJ\s?/\s?m\s?(?:\^?2|²)", 1e6),
        (r"J\s?/\s?m\s?(?:\^?2|²)|N\s?/\s?m", 1e3),
    ]),
    "surface area": ("m²/g", [
        (rf"m\s?(?:\^?2|²)\s?/\s?g|m\s?(?:\^?2|²){_D}g{_I}", 1.0),
    ]),
    "field": ("kV/mm", [
        (r"[kK]V\s?/\s?mm|MV\s?/\s?m", 1.0), (r"[kK]V\s?/\s?cm", 0.1), (r"V\s?/\s?m", 1e-6),
    ]),
    "speed": ("m/s", [
        (r"km\s?/\s?h", 1 / 3.6), (r"km\s?/\s?s", 1e3), (rf"mm\s?/\s?s|mm{_D}s{_I}", 1e-3),
        (rf"m\s?/\s?s(?!\s?(?:\^?2|²))|m{_D}s{_I}", 1.0),
    ]),
    "molar energy": ("kJ/mol", [
        (rf"kJ\s?/\s?mol|kJ{_D}mol{_I}", 1.0), (rf"kcal\s?/\s?mol|kcal{_D}mol{_I}", 4.184),
    ]),
    "hardness": ("HV", [(r"HV(?:\s?\d+(?:\.\d+)?)?", 1.0)]),
    "voltage": ("V", [(r"mV", 1e-3), (r"kV", 1e3), (r"V", 1.0)]),
    "photon energy": ("eV", [(r"meV", 1e-3), (r"MeV", 1e6), (r"keV", 1e3), (r"eV", 1.0)]),
    "frequency": ("Hz", [(r"GHz", 1e9), (r"MHz", 1e6), (r"kHz", 1e3), (r"Hz", 1.0)]),
    "power": ("W", [(r"mW", 1e-3), (r"kW", 1e3), (r"MW", 1e6), (r"W", 1.0)]),
    "energy": ("J", [(r"kJ", 1e3), (r"MJ", 1e6), (r"mJ", 1e-3), (r"kWh", 3.6e6), (r"J", 1.0)]),
    "force": ("N", [(r"kN", 1e3), (r"mN", 1e-3), (r"N", 1.0)]),
    "cycles": ("cycles", [(r"cycles", 1.0)]),
    "time": ("h", [
        (r"hours|hrs?|h", 1.0), (r"days", 24.0), (r"years", 8766.0), (r"minutes|min", 1 / 60),
        (r"seconds|sec|s", 1 / 3600),
    ]),
    "length": ("mm", [
        (r"nm", 1e-6), (r"[µμ]m|um", 1e-3), (r"mm", 1.0), (r"cm", 10.0), (r"km", 1e6),
        (r"m", 1e3),
    ]),
    "mass": ("kg", [(r"mg", 1e-6), (r"kg", 1.0), (r"g", 1e-3)]),
    "temperature": ("°C", [(rf"{_DEG}\s?C|℃", 1.0), (rf"{_DEG}\s?F|℉", 5 / 9), (r"K", 1.0)]),
    "share": ("%", [(r"%|percent|per cent", 1.0)]),
}  # fmt: skip

_UNITS = [
    (kind, re.compile(rf"\s?(?:{pattern})(?![A-Za-z²³½√µ°/^·⋅]|\s?[-−–]\s?1\b)"), factor)
    for kind, (_, units) in KINDS.items()
    for pattern, factor in units
]
#: words that look like a chemical formula but are units
NAMES = frozenset([
    "MPa", "GPa", "kPa", "TPa", "Pa", "mAh", "Wh", "kWh", "Hz", "kHz", "MHz", "GHz", "eV", "keV",
    "meV", "MeV", "kV", "mV", "MV", "kW", "MW", "mW", "kN", "mN", "kJ", "MJ", "mJ", "HV",
])  # fmt: skip
_SUP = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻", "0123456789-")
_NUM = (
    r"(?:\d{1,3}(?:[, \u2009]\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+)"
    r"(?:\s?(?:×|x|·|⋅|\*)\s?10\s?\^?\s?\{?(?P<{0}>[-−–]?\s?\d{1,2}|[⁻⁰¹²³⁴⁵⁶⁷⁸⁹]+)\}?|"
    r"[eE](?P<{1}>[-+−]?\d{1,3}))?"
)


def _num(name: str) -> str:
    return f"(?P<{name}>" + _NUM.replace("{0}", name + "p").replace("{1}", name + "e") + ")"


_VALUE = re.compile(
    rf"(?<![\w.,/^\[×])(?<!×\s)(?P<sign>[-−–~≈]\s?)?{_num('a')}"
    rf"(?:\s?(?:±|\+/-|\+\s?[-−])\s?{_num('tol')}|"
    rf"(?P<mid>\s?(?:–|—|-|−|to|~|and)\s?){_num('b')})?"
)


# (4.84 ± 0.44) × 10^3 to (5.30 ± 0.48) × 10^3
_TOL = (
    r"\(\s?(\d+(?:\.\d+)?)\s?±\s?(\d+(?:\.\d+)?)\s?\)\s?[×x·]"
    r"\s?10\s?\^?\s?([-−–]?\d{1,2}|[⁻⁰¹²³⁴⁵⁶⁷⁸⁹]+)"
)
_WITH_TOL = re.compile(rf"{_TOL}(?:\s?(?:to|–|-|−|and)\s?{_TOL})?")


@dataclass(frozen=True)
class Number:
    kind: str
    low: float  # in the unit of the kind
    high: float
    tolerance: float | None
    unit: str
    text: str
    start: int
    end: int

    @property
    def middle(self) -> float:
        return (self.low + self.high) / 2


def _value(m: re.Match[str], name: str) -> float | None:
    raw = m.group(name)
    if raw is None:
        return None
    p, e = m.group(name + "p"), m.group(name + "e")
    head = re.match(r"[\d., \u2009]*\d", raw)
    if head is None:
        return None
    v = float(re.sub(r"[, \u2009]", "", head.group(0)))
    if p:
        v *= 10.0 ** int(p.translate(_SUP).replace("−", "-").replace("–", "-").replace(" ", ""))
    elif e:
        v *= 10.0 ** int(e.replace("−", "-"))
    return v if math.isfinite(v) else None


def _unit(text: str, at: int, kinds: set[str] | None) -> tuple[str, float, int, str] | None:
    """The longest unit that starts here."""
    best: tuple[str, float, int, str] | None = None
    for kind, pattern, factor in _UNITS:
        m = pattern.match(text, at)
        if m and (best is None or m.end() > best[2]):
            best = kind, factor, m.end(), m.group(0).strip()
    return best if best is None or kinds is None or best[0] in kinds else None


def numbers(text: str, kinds: set[str] | None = None) -> list[Number]:
    """Every number with a unit of these kinds (all kinds without ``kinds``)."""
    out: list[Number] = []
    for w in _WITH_TOL.finditer(text):
        found = _unit(text, w.end(), kinds)
        if found is None:
            continue
        kind, factor, stop, _ = found
        ends = []
        for value, tol, power in (w.groups()[:3], w.groups()[3:]):
            if value:
                ten = 10.0 ** int(re.sub("[−–]", "-", power.translate(_SUP))) * factor
                ends.append((float(value) * ten, float(tol) * ten))
        out.append(
            Number(kind, min(ends)[0], max(ends)[0], max(e[1] for e in ends), KINDS[kind][0],
                   text[w.start() : stop].strip(), w.start(), stop)
        )  # fmt: skip
        text = text[: w.start()] + "~" * (stop - w.start()) + text[stop:]
    pos = 0
    while m := _VALUE.search(text, pos):
        pos = m.end("a")
        a, b, tol = _value(m, "a"), _value(m, "b"), _value(m, "tol")
        if a is None:
            continue
        end = m.end()
        got = _unit(text, end, None)
        between = re.search(r"\bbetween\s*$", text[: m.start()], re.I)
        if b is not None and m.group("mid").strip() == "and" and not between:
            b, end = None, m.end("a")  # "20 MPa and 30 MPa", "5 and 8 mm": two values
            got = _unit(text, end, None) or got
        if got is None and b is None and tol is None:
            continue
        if got is None or (b is None and tol is None and _unit(text, m.end("a"), None) is None
                           and m.group("mid") is None):  # fmt: skip
            end = m.end("a")
            got, b, tol = _unit(text, end, None), None, None
        if got is None:
            continue
        kind, factor, stop, name = got
        first = _unit(text, m.end("a"), None)
        if b is None and first is not None:
            # "20 MPa to 30 MPa": the unit stands behind both
            more = re.match(r"\s?(?:–|—|-|−|to|and)\s?", text[stop:])
            word = more.group(0).strip() if more else ""
            if more and (word != "and" or between):
                n = _VALUE.match(text, stop + more.end())
                other = _unit(text, n.end("a"), None) if n else None
                if n and other and other[0] == kind and n.group("b") is None:
                    b0 = _value(n, "a")
                    if b0 is not None and b0 * other[1] > a * factor:
                        b, stop = b0 * other[1] / factor, other[2]
        sign = -1.0 if (m.group("sign") or "").strip() in ("-", "−") else 1.0
        shift = 0.0
        if kind == "temperature":
            shift = -273.15 if name == "K" else -160 / 9 if name[-1] in "F℉" else 0.0
        low = sign * a * factor + shift
        high = low if b is None else b * factor + shift
        pos = stop
        shown = text[m.start() : stop].strip()
        if shown.endswith(")") and "(" not in shown:
            shown = shown[:-1].rstrip()
        if m.group("mid") and m.group("mid").strip() == "and" and first is None and not between:
            # "5 and 8 mm": this is the first of two values, the other follows
            pos, shown = m.start("b"), f"{m.group('a')} {name}"
        if kinds is not None and kind not in kinds:
            continue
        if high < low:
            low, high = high, low
        out.append(
            Number(kind, low, high, tol * factor if tol is not None else None, KINDS[kind][0],
                   shown, m.start(), pos)
        )  # fmt: skip
    return out
