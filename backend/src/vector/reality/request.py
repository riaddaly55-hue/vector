"""From a sentence to a structured modelling request, deterministically (English and Arabic).

``parse`` recognises a request to build a gear assembly and extracts what it states: tooth
counts (by ordinal, "primary/secondary", or as a list), module, pressure angle, face width,
centre distance, driver speed and materials. It never guesses a critical value:

* **critical** — every gear's tooth count and the module (the size of the teeth). If any is
  missing, the result is ``needs_clarification`` with a question naming exactly what is missing
  and what will otherwise be assumed;
* **non-critical** — pressure angle, face width, backlash, shaft diameter, speed and materials
  get the template's stated defaults, listed in the answer.

A follow-up answer is merged with the pending request (``merge``): "module 2 mm", "use 2.5",
«الموديول 2 مم». "Use standard values" accepts a 2 mm module, recorded as
``assumed_by_request`` so the scene says the user delegated it rather than stated it.

No model is called and no text is executed; the output is a validated
:class:`~vector.reality.templates.GearTrainRequest` or a list of questions.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from vector.reality import materials as MAT
from vector.reality.templates import GearTrainRequest

_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫", "0123456789.")
_NUM = r"(\d+(?:[.,]\d+)?)"
_DIAC = re.compile("[\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06ed\u0640]")

GEAR_WORDS = re.compile(
    r"\b(gears?|cogs?|gearwheels?|gear\s*train|gearbox|pinion|spur)\b|تروس|ترس|مسنن|مسننات|عجلة\s*مسننة|علبة\s*تروس",
    re.I,
)
MAKE_WORDS = re.compile(
    r"\b(create|make|build|design|model|generate|draw|render|show me|assemble|construct|set up)\b|"
    r"أنشئ|انشئ|اصنع|صمم|ارسم|ابن|ابني|كون|اعمل|نموذج|مجسم|أنشيء",
    re.I,
)
ORDINALS = {
    "primary": 1,
    "first": 1,
    "driver": 1,
    "driving": 1,
    "input": 1,
    "pinion": 1,
    "smaller": 1,
    "secondary": 2,
    "second": 2,
    "driven": 2,
    "output": 2,
    "larger": 2,
    "third": 3,
    "fourth": 4,
    "الأول": 1,
    "الاول": 1,
    "الرئيسي": 1,
    "الأساسي": 1,
    "الاساسي": 1,
    "القائد": 1,
    "الثاني": 2,
    "الثانوي": 2,
    "المقاد": 2,
    "الثالث": 3,
    "الرابع": 4,
}
COUNTS = {
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "pair": 2,
    "اثنين": 2,
    "اثنان": 2,
    "ترسين": 2,
    "ثلاثة": 3,
    "ثلاث": 3,
    "أربعة": 4,
    "اربعة": 4,
}
TEETH = r"(?:teeth|tooth|سن|سنا|سنًا|سنة|أسنان|اسنان)"
DEFAULT_MODULE_MM = 2.0


def normalise(text: str) -> str:
    t = unicodedata.normalize("NFKC", text).translate(_AR_DIGITS)
    t = _DIAC.sub("", t)
    t = re.sub(r"(\d),(\d)", r"\1.\2", t)
    return re.sub(r"\s+", " ", t).strip()


def is_modeling_request(text: str) -> bool:
    t = normalise(text)
    return bool(GEAR_WORDS.search(t)) and (
        bool(MAKE_WORDS.search(t)) or bool(re.search(r"\d+\s*-?\s*" + TEETH, t, re.I))
    )


@dataclass
class Parsed:
    """What a sentence stated, and what is still missing."""

    count: int | None = None
    teeth: dict[int, int] = field(default_factory=dict)  # gear number (1-based) -> teeth
    fields: dict[str, Any] = field(default_factory=dict)
    sources: dict[str, str] = field(default_factory=dict)
    materials: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def missing(self) -> list[str]:
        n = self.count or max([2, *self.teeth])
        out = [f"teeth_{i}" for i in range(1, n + 1) if i not in self.teeth]
        if "module_mm" not in self.fields:
            out.append("module")
        return out

    def to_request(self) -> GearTrainRequest:
        n = self.count or max([2, *self.teeth])
        return GearTrainRequest(
            name="Gear assembly" if n == 2 else f"Gear train ({n} gears)",
            teeth=[self.teeth[i] for i in range(1, n + 1)],
            gear_materials=self.materials,
            sources=self.sources,
            **self.fields,
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "count": self.count,
            "teeth": {str(k): v for k, v in self.teeth.items()},
            "fields": self.fields,
            "sources": self.sources,
            "materials": self.materials,
            "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Parsed:
        return cls(
            count=d.get("count"),
            teeth={int(k): int(v) for k, v in d.get("teeth", {}).items()},
            fields=dict(d.get("fields", {})),
            sources=dict(d.get("sources", {})),
            materials=list(d.get("materials", [])),
            notes=list(d.get("notes", [])),
        )


def _f(s: str) -> float:
    return float(s.replace(",", "."))


def _length_mm(value: str, unit: str | None) -> float:
    v = _f(value)
    u = (unit or "mm").lower()
    return v * {
        "mm": 1,
        "مم": 1,
        "ملم": 1,
        "cm": 10,
        "سم": 10,
        "m": 1000,
        "in": 25.4,
        "inch": 25.4,
    }.get(u, 1)


_UNIT = r"\s*(mm|cm|in|inch|m|مم|ملم|سم)?\b"


def parse(text: str) -> Parsed:
    t = normalise(text)
    low = t.lower()
    p = Parsed()
    # how many gears
    m = re.search(
        r"\b(two|three|four|five|six|pair|\d+)\s+(?:interlocking\s+|meshing\s+|spur\s+)*(?:gears|cogs)\b",
        low,
    )
    if m:
        w = m.group(1)
        p.count = COUNTS.get(w) or (int(w) if w.isdigit() else None)
    for w, n in COUNTS.items():
        if not w.isascii() and re.search(rf"{w}", t) and p.count is None:
            p.count = n
    # ordinal or role + teeth: "primary gear have 24 teeth", "the second gear with 36 teeth"
    for m in re.finditer(
        r"(primary|secondary|first|second|third|fourth|driver|driving|driven|input|output|pinion|smaller|larger)\b"
        r"[^.;\d]{0,40}?(\d{1,3})\s*-?\s*" + TEETH,
        low,
    ):
        p.teeth.setdefault(ORDINALS[m.group(1)], int(m.group(2)))
    for m in re.finditer(
        r"(\d{1,3})\s*-?\s*"
        + TEETH
        + r"[^.;\d]{0,30}?\b(primary|secondary|first|second|third|fourth|driver|driven|"
        r"input|output)\b",
        low,
    ):
        p.teeth.setdefault(ORDINALS[m.group(2)], int(m.group(1)))
    # Arabic: "الترس الأول 24 سنًا" / "الترس الثاني به 36 سن"
    for m in re.finditer(
        r"(?:الترس|ترس)\s+(الأول|الاول|الرئيسي|الأساسي|الاساسي|القائد|الثاني|الثانوي|المقاد|الثالث|الرابع)[^.؛\d]{0,30}?(\d{1,3})\s*"
        + TEETH,
        t,
    ):
        p.teeth.setdefault(ORDINALS[m.group(1)], int(m.group(2)))
    if not p.teeth:
        # a plain list: "gears with 20, 30 and 40 teeth", "24 and 36 teeth",
        # "a 24-tooth and a 36-tooth gear"
        m = re.search(r"((?:\d{1,3}\s*(?:,|and|و|،)?\s*)+)\s*-?\s*" + TEETH, low)
        nums = [int(x) for x in re.findall(r"\d{1,3}", m.group(1))] if m else []
        singles = [int(x) for x in re.findall(r"(\d{1,3})\s*-\s*tooth", low)]
        nums = nums if len(nums) >= 2 else (singles if len(singles) >= 2 else nums)
        for i, z in enumerate(nums, start=1):
            p.teeth[i] = z
    # module
    m = re.search(
        r"(?:module|modulus|موديول|المديول|الموديول|معامل)\s*(?:of|is|=|:|يساوي)?\s*"
        + _NUM
        + _UNIT,
        low,
    )
    if m is None:
        m = re.search(r"\bm\s*=\s*" + _NUM + _UNIT, low)
    if m:
        p.fields["module_mm"] = _length_mm(m.group(1), m.group(2))
        p.sources["module_mm"] = "user"
        if not m.group(2):
            p.notes.append(
                "module given without a unit: millimetres assumed (the usual convention)"
            )
    # pressure angle
    m = (
        re.search(r"pressure angle\s*(?:of|is|=|:)?\s*" + _NUM, low)
        or re.search(_NUM + r"\s*(?:°|deg|degrees?)\s*pressure angle", low)
        or re.search(r"زاوية\s*(?:ال)?ضغط\s*" + _NUM, t)
    )
    if m:
        p.fields["pressure_angle_deg"] = _f(m.group(1))
        p.sources["pressure_angle_deg"] = "user"
    # face width
    m = re.search(
        r"(?:face width|width|thick(?:ness)?|عرض(?:\s*الوجه)?|سمك)\s*(?:of|is|=|:)?\s*"
        + _NUM
        + _UNIT,
        low,
    ) or re.search(_NUM + _UNIT + r"\s*(?:wide|thick)", low)
    if m:
        p.fields["face_width_mm"] = _length_mm(m.group(1), m.group(2))
        p.sources["face_width_mm"] = "user"
    # centre distance
    m = re.search(
        r"(?:cent(?:re|er) distance|المسافة بين المركزين|المسافة المركزية)\s*(?:of|is|=|:)?\s*"
        + _NUM
        + _UNIT,
        low,
    )
    if m:
        p.fields["centre_distance_mm"] = _length_mm(m.group(1), m.group(2))
        p.sources["centre_distance_mm"] = "user"
    # shaft or bore
    m = re.search(
        r"(?:shaft|bore|عمود|ثقب)\s*(?:diameter)?\s*(?:of|is|=|:)?\s*" + _NUM + _UNIT, low
    )
    if m:
        p.fields["shaft_diameter_mm"] = _length_mm(m.group(1), m.group(2))
        p.sources["shaft_diameter_mm"] = "user"
    # speed
    m = re.search(_NUM + r"\s*(?:rpm|r/min|revolutions per minute|دورة في الدقيقة|دورة/دقيقة)", low)
    if m:
        p.fields["driver_rpm"] = _f(m.group(1))
        p.sources["driver_rpm"] = "user"
    # materials in the order they are named
    found: list[tuple[int, str]] = []
    for name in sorted(MAT.ALIASES, key=len, reverse=True):
        prefix = "" if name.isascii() else "(?:[وب]?ال|[وب])?"
        for mm in re.finditer(rf"(?<![\w]){prefix}{re.escape(name)}(?![\w])", low):
            if not any(a <= mm.start() < b for a, b, _ in [(i, i + len(n), n) for i, n in found]):
                found.append((mm.start(), name))
    for _, name in sorted(found):
        mid = MAT.ALIASES[name]
        if mid not in p.materials:
            p.materials.append(mid)
    if p.count is None and p.teeth:
        p.count = max(2, max(p.teeth))
    return p


def merge(pending: Parsed, answer: str) -> Parsed:
    """Fill a pending request's gaps from a follow-up answer; values already given stay."""
    t = normalise(answer).lower()
    extra = parse(answer)
    out = Parsed.from_dict(pending.as_dict())
    for k, v in extra.fields.items():
        out.fields.setdefault(k, v)
        out.sources.setdefault(k, extra.sources.get(k, "user"))
    for g, z in extra.teeth.items():
        out.teeth.setdefault(g, z)
    for mt in extra.materials:
        if mt not in out.materials:
            out.materials.append(mt)
    out.notes += [n for n in extra.notes if n not in out.notes]
    missing = out.missing()
    # a bare number answers the single open question ("2 mm" for the module, "36" for a count)
    nums = re.findall(_NUM + _UNIT, t)
    if nums and len(missing) == 1 and not extra.fields and not extra.teeth:
        value, unit = nums[0]
        if missing[0] == "module":
            out.fields["module_mm"] = _length_mm(value, unit)
            out.sources["module_mm"] = "user"
            if not unit:
                out.notes.append("module given without a unit: millimetres assumed")
        elif missing[0].startswith("teeth_") and float(value) == int(float(value)):
            out.teeth[int(missing[0][6:])] = int(float(value))
    if "module_mm" not in out.fields and re.search(
        r"\b(default|defaults|standard|you choose|your choice|typical|any)\b"
        r"|افتراضي|قياسي|اختر أنت|اختر انت|كما تريد",
        t,
    ):
        out.fields["module_mm"] = DEFAULT_MODULE_MM
        out.sources["module_mm"] = "assumed_by_request"
        out.notes.append(
            f"module {DEFAULT_MODULE_MM:g} mm assumed at the user's request (standard values)"
        )
    return out


def question(p: Parsed, lang: str) -> str:
    """The clarification question for a parsed request with missing critical values."""
    missing = p.missing()
    gears = [int(x[6:]) for x in missing if x.startswith("teeth_")]
    need_module = "module" in missing
    known = ", ".join(f"gear {k}: {v} teeth" for k, v in sorted(p.teeth.items()))
    known_ar = "، ".join(f"الترس {k}: {v} سنًا" for k, v in sorted(p.teeth.items()))
    if lang == "ar":
        parts = []
        if gears:
            parts.append("عدد أسنان " + " و".join(f"الترس {g}" for g in gears))
        if need_module:
            parts.append(
                "الموديول (حجم السن بالمليمتر، مثلًا 2 مم: قطر الخطوة = الموديول × عدد الأسنان)"
            )
        head = f"فهمت: {known_ar}. " if known_ar else ""
        return (
            f"{head}لن أخمّن الأبعاد الحرجة، لذلك أحتاج: {'؛ '.join(parts)}. "
            "ما لم تحدد غير ذلك سأستخدم: زاوية ضغط 20° (ISO 53)، عرض وجه 8 موديول، "
            "وسرعة 12 دورة/دقيقة للترس القائد. "
            "يمكنك أيضًا أن تقول «استخدم القيم القياسية» فأعتمد موديول 2 مم وأذكر أنه افتراض."
        )
    parts = []
    if gears:
        parts.append("the number of teeth on " + " and ".join(f"gear {g}" for g in gears))
    if need_module:
        parts.append(
            "the module (the tooth size in millimetres, e.g. 2 mm; pitch diameter = module × teeth)"
        )
    head = f"Understood: {known}. " if known else ""
    return (
        f"{head}I won't guess critical dimensions, so I need {'; and '.join(parts)}. "
        "Unless you say otherwise I'll use a 20° pressure angle (ISO 53), a face width of "
        "8 modules "
        'and 12 rpm on the driving gear. You can also say "use standard values" and I\'ll take a '
        "2 mm module, recorded as an assumption."
    )


_SIGNED = re.compile(r"(?<![\w.])-\d[\d.]*")


def _isolate_ltr(text: str) -> str:
    """Wrap negative numbers in LTR isolates so Arabic text shows "-8.00", not "8.00-"."""
    return _SIGNED.sub(lambda m: f"\u2066{m.group(0)}\u2069", text)


def explain(doc: Any, analyses: list[Any], lang: str) -> str:
    """A short templated explanation of a built gear scene (no model involved).

    ``doc`` is a :class:`~vector.reality.scene.SceneDocument`; ``analyses`` the pair analyses
    from :func:`~vector.reality.templates.build_gear_train` (objects or their ``as_dict``).
    Every number comes from the scene.
    """
    zs = [int(p.value) for p in doc.parameters if re.fullmatch(r"z\d+", p.id)]
    mod = doc.parameter("module")
    pa = doc.parameter("pressure_angle")
    ratio = float(doc.parameter("ratio_overall").value)
    rpm = float(doc.parameter("driver_speed").value)
    out_rpm = float(doc.parameter("output_speed").value)
    assumed = [p.label for p in doc.parameters if p.source in ("default", "assumed_by_request")]
    assumed_ar = [p.id for p in doc.parameters if p.source in ("default", "assumed_by_request")]
    eps = [(a if isinstance(a, dict) else a.values).get("contact_ratio") for a in analyses]
    eps_txt = ", ".join(f"{e:.2f}" for e in eps if e is not None)
    n = len(zs)
    if lang == "ar":
        teeth = " و".join(str(z) for z in zs)
        return _isolate_ltr(
            f"أنشأت مجموعة من {n} تروس عدلة بأسنان إنفوليوت ({teeth} سنًا)، "
            f"موديول {float(mod.value):g} مم وزاوية ضغط {float(pa.value):g}°. "
            f"تحققت من التعشيق قبل اعتباره صحيحًا: نسبة التلامس {eps_txt} ولا تداخل في المسح. "
            f"نسبة السرعة ω{n}/ω1 = {ratio:.4f} (الإشارة السالبة تعني اتجاهًا معاكسًا)؛ "
            f"عند {rpm:g} دورة/دقيقة للترس الأول يدور الأخير بـ {out_rpm:.2f} دورة/دقيقة. "
            + (f"قيم مفترضة: {', '.join(assumed_ar)}. " if assumed_ar else "")
            + "الحركة حركية مقيدة (بدون قوى أو احتكاك)، وليست تحليلًا إنشائيًا."
        )
    teeth = ", ".join(str(z) for z in zs)
    return (
        f"I built a {n}-gear spur assembly with involute teeth ({teeth} teeth), module "
        f"{float(mod.value):g} mm and a {float(pa.value):g}° pressure angle. The mesh was checked "
        f"before it was declared valid: contact ratio {eps_txt}, no interference in the sampled "
        f"sweep. Speed ratio ω{n}/ω1 = {ratio:.4f} (negative: opposite direction); at {rpm:g} rpm "
        f"on gear 1 the last gear turns at {out_rpm:.2f} rpm. "
        + (f"Assumed values: {', '.join(assumed)}. " if assumed else "")
        + "Motion is constrained kinematics (no forces, friction or deflection), not a structural "
        "analysis."
    )
