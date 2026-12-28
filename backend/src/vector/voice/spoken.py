"""The part of a reply that is said aloud: one to three sentences.

The full reply (tables, checks, ids, file names) stays on the screen and in the conversation. This
module picks the sentences that carry the result and rewrites them for the ear: numbers rounded to
three figures, units as words, no markup, codes, paths or identifiers. Pure text in, text out; it
never adds a claim that is not in the reply.
"""

from __future__ import annotations

import math
import re

from vector.voice.text import clean_for_speech, detect_script_language, split_sentences

_FILE = re.compile(
    r"\S*\b[\w-]+\.(?:step|stp|stl|glb|gltf|3mf|dxf|pdf|png|jpe?g|csv|json|py|md|txt|mp4|gcode|nc|"
    r"inp|frd|xml|html|zip|obj|cir|hex|elf|c|h)\b",
    re.IGNORECASE,
)
_ID = re.compile(
    r"\b(?:[0-9a-f]{8}-[0-9a-f-]{20,}|(?=[0-9a-z_]*\d)[a-z]{1,4}_[0-9a-z]{8,}|(?=[0-9a-f]*\d)"
    r"(?=[0-9a-f]*[a-f])[0-9a-f]{10,}|sha256:\S+)\b",
    re.IGNORECASE,
)
_PATH = re.compile(r"(?<![\w])(?:~|\.{0,2})?/(?:[\w.-]+/)+[\w.-]*")
# "(engine: robot arm (CAD, solver), tool machine.arm)": what ran, not what came out
_TOOL = re.compile(r"\(\s*(?:engine|المحرك)\s*:(?:[^()]|\([^()]*\))*\)", re.IGNORECASE)
_DOTTED = re.compile(r"\b[a-z_]{2,}\.[a-z_]{2,}(?:\.[a-z_]+)*\b")  # science.numerical, s1.data.x
_TABLE = re.compile(r"\||\t|\s{3,}\S+\s{3,}|^\s*[-=:+ ]{4,}\s*$")
_JSON = re.compile(r'^\s*[\[{}\]"]|":\s')
_STEP = re.compile(r"^\s*[✓✗↪•·]|^\s*s\d+\b")
_META = re.compile(
    r"^\s*(?:verification\b|tool verification|planned by|engine\s*:|sources?\s*:|execution\b|"
    r"verification agent|التحقق\s*:|الخطة من|وكيل التحقق|المصادر?\s*:|the full|report\s*:)",
    re.IGNORECASE,
)
_FAILED_CHECK = re.compile(
    r"NOT verified|لم يتم التحقق|^\s*(?:verification|التحقق)\s*:\s*"
    r"(?:failed|refuted|invalid|unverified)",
    re.IGNORECASE | re.MULTILINE,
)
_QUESTION_OFFER = re.compile(
    r"^(?:would you like|do you want|shall i|let me know|تحب|هل تريد|عايزني)", re.IGNORECASE
)

# unit as written -> (English words, Egyptian Arabic words)
_UNITS: dict[str, tuple[str, str]] = {
    "W/(m^2 K)": ("watts per square metre kelvin", "وات لكل متر مربع كلفن"),
    "W/(m² K)": ("watts per square metre kelvin", "وات لكل متر مربع كلفن"),
    "W/(m K)": ("watts per metre kelvin", "وات لكل متر كلفن"),
    "W/m^2": ("watts per square metre", "وات لكل متر مربع"),
    "W/m²": ("watts per square metre", "وات لكل متر مربع"),
    "kg/m^3": ("kilograms per cubic metre", "كيلو لكل متر مكعب"),
    "kg/m³": ("kilograms per cubic metre", "كيلو لكل متر مكعب"),
    "kg/m3": ("kilograms per cubic metre", "كيلو لكل متر مكعب"),
    "m/s^2": ("metres per second squared", "متر على ثانية تربيع"),
    "m/s²": ("metres per second squared", "متر على ثانية تربيع"),
    "m/s2": ("metres per second squared", "متر على ثانية تربيع"),
    "rad/s": ("radians per second", "راديان في الثانية"),
    "deg/s": ("degrees per second", "درجة في الثانية"),
    "km/h": ("kilometres an hour", "كيلومتر في الساعة"),
    "kg/s": ("kilograms per second", "كيلو في الثانية"),
    "kJ/kg": ("kilojoules per kilogram", "كيلو جول لكل كيلو"),
    "Wh/kg": ("watt hours per kilogram", "وات ساعة لكل كيلو"),
    "m/s": ("metres per second", "متر في الثانية"),
    "N/mm": ("newtons per millimetre", "نيوتن لكل ملي"),
    "N/m": ("newtons per metre", "نيوتن لكل متر"),
    "N*m": ("newton metres", "نيوتن متر"),
    "N·m": ("newton metres", "نيوتن متر"),
    "N m": ("newton metres", "نيوتن متر"),
    "Nm": ("newton metres", "نيوتن متر"),
    "mm²": ("square millimetres", "ملي مربع"),
    "mm^2": ("square millimetres", "ملي مربع"),
    "mm³": ("cubic millimetres", "ملي مكعب"),
    "mm^3": ("cubic millimetres", "ملي مكعب"),
    "m²": ("square metres", "متر مربع"),
    "m^2": ("square metres", "متر مربع"),
    "m³": ("cubic metres", "متر مكعب"),
    "m^3": ("cubic metres", "متر مكعب"),
    "GPa": ("gigapascals", "جيجا باسكال"),
    "MPa": ("megapascals", "ميجا باسكال"),
    "kPa": ("kilopascals", "كيلو باسكال"),
    "Pa": ("pascals", "باسكال"),
    "kWh": ("kilowatt hours", "كيلو وات ساعة"),
    "Wh": ("watt hours", "وات ساعة"),
    "mAh": ("milliamp hours", "ملي أمبير ساعة"),
    "MW": ("megawatts", "ميجا وات"),
    "kW": ("kilowatts", "كيلو وات"),
    "mW": ("milliwatts", "ملي وات"),
    "W": ("watts", "وات"),
    "kN": ("kilonewtons", "كيلو نيوتن"),
    "N": ("newtons", "نيوتن"),
    "kJ": ("kilojoules", "كيلو جول"),
    "MJ": ("megajoules", "ميجا جول"),
    "J": ("joules", "جول"),
    "km": ("kilometres", "كيلومتر"),
    "mm": ("millimetres", "ملي"),
    "cm": ("centimetres", "سنتي"),
    "µm": ("micrometres", "ميكرون"),
    "um": ("micrometres", "ميكرون"),
    "nm": ("nanometres", "نانومتر"),
    "m": ("metres", "متر"),
    "kg": ("kilograms", "كيلو"),
    "g": ("grams", "جرام"),
    "ms": ("milliseconds", "ملي ثانية"),
    "min": ("minutes", "دقيقة"),
    "s": ("seconds", "ثانية"),
    "h": ("hours", "ساعة"),
    "GHz": ("gigahertz", "جيجا هرتز"),
    "MHz": ("megahertz", "ميجا هرتز"),
    "kHz": ("kilohertz", "كيلو هرتز"),
    "Hz": ("hertz", "هرتز"),
    "rpm": ("r p m", "لفة في الدقيقة"),
    "°C": ("degrees Celsius", "درجة مئوية"),
    "degC": ("degrees Celsius", "درجة مئوية"),
    "K": ("kelvin", "كلفن"),
    "°": ("degrees", "درجة"),
    "deg": ("degrees", "درجة"),
    "mV": ("millivolts", "ملي فولت"),
    "kV": ("kilovolts", "كيلو فولت"),
    "V": ("volts", "فولت"),
    "mA": ("milliamps", "ملي أمبير"),
    "A": ("amps", "أمبير"),
    "kΩ": ("kilo-ohms", "كيلو أوم"),
    "Ω": ("ohms", "أوم"),
    "dB": ("decibels", "ديسيبل"),
    "%": ("percent", "في المية"),
}
_UNIT_KEYS = sorted(_UNITS, key=len, reverse=True)
_NUM = r"[-−+]?(?:\d{1,3}(?:[,٬]\d{3})+|\d+)(?:\.\d+)?(?:[eE][-+]?\d+)?"
_WITH_UNIT = re.compile(
    rf"(?P<n>{_NUM})\s?(?P<u>{'|'.join(re.escape(u) for u in _UNIT_KEYS)})(?![\w²³^/*·Ω])"
)
_BARE_NUM = re.compile(rf"(?<![\w.]){_NUM}(?![\w.]*\w)")
_LONG_M = re.compile(rf"(?P<n>{_NUM})\s(?P<u>metres?|meters?)\b(?!\s*(?:per|squared|kelvin))")


_ONES = [
    "صفر", "واحد", "اتنين", "تلاتة", "أربعة", "خمسة", "ستة", "سبعة", "تمانية", "تسعة", "عشرة",
    "حداشر", "اتناشر", "تلتاشر", "أربعتاشر", "خمستاشر", "ستاشر", "سبعتاشر", "تمنتاشر", "تسعتاشر",
]  # fmt: skip
_TENS = ["_", "_", "عشرين", "تلاتين", "أربعين", "خمسين", "ستين", "سبعين", "تمانين", "تسعين"]
_HUNDREDS = [
    "_", "مية", "ميتين", "تلتمية", "ربعمية", "خمسمية", "ستمية", "سبعمية", "تمنمية", "تسعمية",
]  # fmt: skip
# before thousands and millions
_FEW = ["_", "_", "_", "تلات", "أربع", "خمس", "ست", "سبع", "تمن", "تسع", "عشر"]


def _count_ar(n: int) -> str:
    """0..999 999 999 in Egyptian Arabic words."""
    if n < 20:
        return _ONES[n]
    if n < 100:
        tens = _TENS[n // 10]
        return tens if n % 10 == 0 else f"{_ONES[n % 10]} و{tens}"
    if n < 1000:
        rest = n % 100
        return _HUNDREDS[n // 100] + (f" و{_count_ar(rest)}" if rest else "")
    size, one, two, many = (
        (1000, "ألف", "ألفين", "تلاف") if n < 1_000_000 else (1_000_000, "مليون", "2", "ملايين")
    )
    k, rest = divmod(n, size)
    if k == 1:
        head = one
    elif k == 2:
        head = two if size == 1000 else "اتنين مليون"
    elif k <= 10:
        head = f"{_FEW[k]} {many}"
    else:
        head = f"{_count_ar(k)} {one}"
    return head + (f" و{_count_ar(rest)}" if rest else "")


def number_ar(said: str) -> str:
    """A number already rounded by :func:`say_number`, in Egyptian Arabic words. The voice reads
    Arabic digits badly (measured by transcribing it), and words correctly."""
    sign = "سالب " if said.startswith("-") else ""
    whole, _, part = said.lstrip("-").partition(".")
    if not whole.isdigit() or len(whole) > 9:
        return said
    if part == "5":
        half = "نص" if whole == "0" else f"{_count_ar(int(whole))} ونص"
        return sign + half
    out = sign + _count_ar(int(whole))
    if part:
        lead = len(part) - len(part.lstrip("0"))
        zeros = "صفر " * lead
        out += f" فاصلة {zeros}{_count_ar(int(part))}"
    return out


def _value(text: str) -> float:
    return float(text.replace(",", "").replace("٬", "").replace("−", "-"))


def say_number(value: float) -> str:
    """Three figures, plain notation: 39.8956 → "39.9", 332798 → "333000"."""
    if value == 0 or not math.isfinite(value):
        return "0" if value == 0 else str(value)
    if value == int(value) and abs(value) < 10_000:
        return str(int(value))
    digits = 2 - math.floor(math.log10(abs(value)))
    r = round(value, digits)
    if abs(r) >= 1000:
        return str(int(r))
    return f"{r:.{max(0, min(digits, 6))}f}".rstrip("0").rstrip(".") if digits > 0 else str(int(r))


def _numbers(text: str, lang: str) -> str:
    k = 1 if lang == "ar" else 0

    def number(value: float) -> str:
        return number_ar(say_number(value)) if k else say_number(value)

    def bare(m: re.Match[str]) -> str:
        if re.fullmatch(r"(?:19|20)\d\d", m[0]) and not k:  # a year, as it is written
            return m[0]
        try:
            return number(_value(m[0]))
        except ValueError:
            return m[0]

    def metres(m: re.Match[str]) -> str:
        v = _value(m["n"])
        return f"{v * 1e3} mm" if 0 < abs(v) < 0.1 else m[0]

    def unit(m: re.Match[str]) -> str:
        v, u = _value(m["n"]), m["u"]
        if u == "m" and 0 < abs(v) < 0.1:
            v, u = v * 1e3, "mm"
        elif u == "Pa" and abs(v) >= 1e6:
            v, u = v / 1e6, "MPa"
        elif u == "W" and abs(v) >= 10_000:
            v, u = v / 1e3, "kW"
        said, words = number(v), _UNITS[u][k]
        if said == "1" and k == 0:
            words = _one(words)
        return f"{said} {words}"

    text = re.sub(r"(\d) ?g(?= (?:accel|load|force|of accel))", r"\1 gee", text)
    if k:
        for a, b in _ARABIC_UNITS:
            text = re.sub(rf"(?<=\d) ?{a}\b", f" {b}", text)
    text = _LONG_M.sub(metres, text)
    text = _WITH_UNIT.sub(unit, text)
    return _BARE_NUM.sub(bare, text)


def _one(words: str) -> str:
    first, _, rest = words.partition(" ")
    first = {"feet": "foot", "r": "r", "hertz": "hertz", "degrees": "degree"}.get(
        first, first[:-1] if first.endswith("s") else first
    )
    return f"{first} {rest}".strip()


_ARABIC_UNITS = (("كغ", "كيلو"), ("كجم", "كيلو"), ("واط", "وات"), ("ملم", "ملي"), ("مم", "ملي"))


def _speakable(line: str) -> str | None:
    if not line.strip() or _TABLE.search(line) or _JSON.search(line) or _STEP.search(line):
        return None
    if _META.search(line):
        return None
    t = _TOOL.sub("", line)
    t = _PATH.sub(" ", _FILE.sub(" ", _ID.sub(" ", t)))
    t = _DOTTED.sub(" ", t)
    t = t.replace("≈", " ").replace("→", ",").replace("×", " by ").replace("≥", " at least ")
    t = re.sub(r"\$[^$]*\$", " ", t)
    t = re.sub(r"^\s*(?:\d{1,2}|[a-z])[.)]\s+", "", t)  # list numbers
    t = re.sub(r"\(\s*[,;:]?\s*\)|\[\s*\]", " ", t)
    t = re.sub(r"\s+([,.;:!?،؛])", r"\1", re.sub(r"\s{2,}", " ", t)).strip(" -–:,;")
    letters = sum(ch.isalpha() for ch in t)
    symbols = sum(ch in "=<>{}[]_\\^|*/" for ch in t)
    if letters < 3 or symbols > max(3, letters // 12):
        return None
    return t


def failed_check(text: str) -> bool:
    """The reply itself says that its result was not verified."""
    return bool(_FAILED_CHECK.search(text))


def summary(text: str, language: str, *, sentences: int = 3, max_chars: int = 420) -> str:
    """The sentences to say for a finished reply; empty when nothing in it can be said."""
    kept: list[str] = []
    results = "\n".join(line for line in text.splitlines() if not _TOOL.search(line))
    for line in clean_lines(results) or clean_lines(text):  # what was asked for is not the result
        for s in split_sentences(line):
            s = s.strip()
            if len(s) >= 3 and not _QUESTION_OFFER.match(s) and s not in kept:
                kept.append(s)
    own = [s for s in kept if detect_script_language(s, language) == language]
    pool = own or kept
    if not pool:
        return ""
    # the first sentence, then the ones with numbers, in the order of the reply
    chosen = [0] + [i for i, s in enumerate(pool) if i and re.search(r"\d", s)]
    chosen += [i for i in range(1, len(pool)) if i not in chosen]
    out: list[int] = []
    size = 0
    for i in chosen:
        if len(out) >= sentences or (out and size + len(pool[i]) > max_chars):
            break
        out.append(i)
        size += len(pool[i])
    said = [_numbers(_shorten(pool[i]), language) for i in sorted(out)]
    return " ".join(s if s[-1] in ".!?؟…" else s + "." for s in said if s)


def clean_lines(text: str) -> list[str]:
    body = re.sub(r"```.*?```", "\n", text, flags=re.DOTALL)
    out = []
    for raw in body.splitlines():
        if re.match(r"\s*#{1,6}\s", raw):  # a heading is not a sentence
            continue
        t = _speakable(raw)
        if t is not None and (t := clean_for_speech(t).strip()):
            out.append(t)
    return out


def sentence(text: str, language: str) -> str:
    """One streamed sentence of a model's reply, made speakable ("" to skip it)."""
    parts = clean_lines(text)
    return _numbers(" ".join(parts), language).strip() if parts else ""


def _shorten(s: str, limit: int = 260) -> str:
    if len(s) <= limit:
        return s
    cut = max(s.rfind(x, 0, limit) for x in (";", "؛", ". ", ", ", "، "))
    return s[: cut if cut > limit // 3 else s.rfind(" ", 0, limit)].rstrip(" ,;،؛") + "."


def reason(message: str, language: str) -> str:
    """Why something failed, in one sentence that can be said."""
    said = summary(message, language, sentences=1, max_chars=200)
    return said if said else ""


__all__ = ["failed_check", "reason", "say_number", "sentence", "summary"]
