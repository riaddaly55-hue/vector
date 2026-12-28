"""Core ↔ engines: the Core picks an engine for a request and runs it through the tool service.

The Core reads the request with rules (no model, nothing in the message is executed) and, when
it recognises an engine operation, hands the tool id and structured arguments to the injected
:class:`EnginePort`. The API wires the port to the tool service, so Guardian decides and audits
every call exactly as if the user had invoked the tool; a call that needs approval waits for it.
The reply is the engine's own result and verification, never a model's paraphrase of it.

Recognisers are a list: each returns an :class:`EngineIntent` or None, and the first match wins.
New engines add a recogniser here (structured arguments only, validated by the tool's schema).
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from math import log
from typing import Any, Protocol

from vector.core.egyptian import to_standard
from vector.feasibility.concepts import find as find_concepts
from vector.feasibility.routing import law_screen, route


@dataclass(frozen=True)
class EngineIntent:
    tool_id: str
    arguments: dict[str, Any]
    engine: str  # a short engine name for the user ("scientific computing")
    summary: dict[str, str]  # "en" / "ar": what will be done
    # set when the arguments still name a target in words (a smart-home device): the Core
    # resolves it against the engine's own catalogue before running (see resolve_device)
    target: str | None = None


@dataclass
class EngineResult:
    status: str  # the tool execution status: completed | awaiting_approval | refused | failed ...
    output: dict[str, Any] = field(default_factory=dict)
    execution_id: str | None = None
    error: dict[str, Any] = field(default_factory=dict)
    rule: str | None = None  # the Guardian rule that decided it (e.g. "standing_grant")


class EnginePort(Protocol):
    def available(self, tool_id: str) -> bool: ...

    async def run(
        self,
        tool_id: str,
        arguments: dict[str, Any],
        *,
        actor: str,
        conversation_id: str,
        task_id: str,
    ) -> EngineResult: ...


# ---- recognisers --------------------------------------------------------------------------

# a maths expression: no letters runs longer than a function name, no prose
_MATH_CHARS = re.compile(r"^[0-9A-Za-z_+\-*/^().,= \t√πe]+$")
_FUNCS = {
    "sin", "cos", "tan", "exp", "log", "ln", "sqrt", "pi", "oo", "asin", "acos", "atan",
    "sinh", "cosh", "tanh", "abs",
}  # fmt: skip


def _math(text: str) -> str | None:
    """The expression if ``text`` is plainly a maths expression, else None."""
    t = text.strip().rstrip(".?!؟").strip()
    t = t.replace("^", "**").replace("√", "sqrt").replace("π", "pi").replace("−", "-")
    if not t or len(t) > 300 or not _MATH_CHARS.match(t):
        return None
    t = re.sub(r"(?<![A-Za-z_])(\d+(?:\.\d+)?)\s*([A-Za-z(])", r"\1*\2", t)  # 5x -> 5*x
    words = re.findall(r"[A-Za-z_]+", t)
    if any(len(w) > 1 and w.lower() not in _FUNCS for w in words):
        return None  # prose, not maths
    if not re.search(r"[0-9a-zA-Z]", t) or not re.search(r"[+\-*/=()]|\*\*", t):
        return None
    return t


_SOLVE = re.compile(
    r"^\s*(?:please\s+)?(?:solve|حل|حلّ)\s*:?\s*(?:for\s+([a-z])\s*:?\s*)?(.+)$", re.I
)
_DIFF = re.compile(
    r"^\s*(?:please\s+)?(?:differentiate|derive|(?:find\s+)?the\s+derivative\s+of|derivative\s+of|"
    r"اشتق|مشتقة)\s*:?\s*(.+?)(?:\s+(?:with\s+respect\s+to|wrt|بالنسبة\s+(?:إلى|ل))\s+([a-z]))?\s*$",
    re.I,
)
_INT = re.compile(
    r"^\s*(?:please\s+)?(?:integrate|(?:find\s+)?the\s+integral\s+of|integral\s+of|كامل|تكامل)"
    r"\s*:?\s*(.+?)(?:\s+(?:from|من)\s+(\S+)\s+(?:to|إلى|الى)\s+(\S+))?\s*$",
    re.I,
)
_SIMP = re.compile(
    r"^\s*(?:please\s+)?(simplify|expand|factor|factorise|factorize|بسّط|بسط|حلل|فك)\s*:?\s*(.+)$",
    re.I,
)
_MODES = {
    "simplify": "simplify", "بسّط": "simplify", "بسط": "simplify", "expand": "expand",
    "فك": "expand", "factor": "factor", "factorise": "factor", "factorize": "factor",
    "حلل": "factor",
}  # fmt: skip
_EVAL = re.compile(
    r"^\s*(?:please\s+)?(?:calculate|compute|evaluate|what\s+is|احسب)\s*:?\s*(.+)$", re.I
)


def _free(expr: str) -> list[str]:
    return [w for w in re.findall(r"[A-Za-z_]+", expr) if w.lower() not in _FUNCS and w != "e"]


def _variable(expr: str) -> str:
    names = _free(expr)
    return names[0] if names else "x"


_VERB = {"simplify": "Simplifying", "expand": "Expanding", "factor": "Factoring"}
_VERB_AR = {"simplify": "تبسيط", "expand": "فك", "factor": "تحليل"}


def _scientific(text: str) -> EngineIntent | None:
    eng = "scientific computing"
    m = _SOLVE.match(text)
    if m and (expr := _math(m.group(2))):
        args: dict[str, Any] = {"equations": [e.strip() for e in expr.split(",") if e.strip()]}
        if m.group(1):
            args["variables"] = [m.group(1)]
        return EngineIntent("math.solve", args, eng, {"en": f"Solving {expr}", "ar": f"حل {expr}"})
    m = _DIFF.match(text)
    if m and (expr := _math(m.group(1))):
        var = m.group(2) or _variable(expr)
        return EngineIntent(
            "math.differentiate",
            {"expression": expr, "variable": var},
            eng,
            {
                "en": f"Differentiating {expr} with respect to {var}",
                "ar": f"اشتقاق {expr} بالنسبة إلى {var}",
            },
        )
    m = _INT.match(text)
    if m and (expr := _math(m.group(1))):
        args = {"expression": expr, "variable": _variable(expr)}
        lo, hi = m.group(2), m.group(3)
        if lo and hi and _math(lo + "+0") and _math(hi + "+0"):
            args.update(lower=lo.replace("^", "**"), upper=hi.replace("^", "**"))
        return EngineIntent(
            "math.integrate", args, eng, {"en": f"Integrating {expr}", "ar": f"تكامل {expr}"}
        )
    m = _SIMP.match(text)
    if m and (expr := _math(m.group(2))):
        mode = _MODES.get(m.group(1).lower(), "simplify")
        return EngineIntent(
            "math.simplify",
            {"expression": expr, "mode": mode},
            eng,
            {"en": f"{_VERB[mode]} {expr}", "ar": f"{_VERB_AR[mode]} {expr}"},
        )
    m = _EVAL.match(text)
    if m and (expr := _math(m.group(1))) and "=" not in expr and not _free(expr):
        return EngineIntent(
            "math.simplify",
            {"expression": expr, "mode": "simplify"},
            eng,
            {"en": f"Evaluating {expr}", "ar": f"حساب {expr}"},
        )
    return None


_NUM = r"(\d+(?:\.\d+)?)"
_PLATE = re.compile(
    r"^\s*(?:please\s+)?(?:make|build|create|design|model|اصنع|ابن|ابنِ|أنشئ|صمم)\s+(?:a|an|لوحًا|لوحا|لوح)?\s*"
    r"(?:plate|لوحًا|لوحا|لوح)?\s*"
    + _NUM
    + r"\s*[x×]\s*"
    + _NUM
    + r"\s*[x×]\s*"
    + _NUM
    + r"\s*(mm|cm|m|مم)?(.*)$",
    re.I,
)
_HOLES = re.compile(r"(\d+)\s*(?:holes?|ثقوب|ثقبًا|ثقبا|ثقب)", re.I)
_DIAM = re.compile(r"(?:of|diameter|قطر|بقطر)\s*" + _NUM, re.I)
_PITCH = re.compile(
    r"(?:(?:pitch|spacing|تباعد|بتباعد|خطوة)\s*(?:of\s*)?"
    + _NUM
    + r"|"
    + _NUM
    + r"\s*(?:mm|cm|m|مم)?\s*(?:pitch|spacing|apart))",
    re.I,
)


def _plate(text: str) -> EngineIntent | None:
    """ "make a 120x80x8 mm plate with 4 holes of 10 mm at 25 mm pitch" → geometry.cad_plate
    (no export block, so nothing is written; the mesh is built and checked)."""
    m = _PLATE.match(text)
    if not m or not re.search(r"plate|لوح", text, re.I):
        return None
    length, width, thick = (float(m.group(i)) for i in (1, 2, 3))
    unit = {"مم": "mm", None: "mm"}.get(m.group(4), (m.group(4) or "mm").lower())
    req: dict[str, Any] = {"length": length, "width": width, "thickness": thick, "unit": unit}
    rest = m.group(5) or ""
    holes = _HOLES.search(rest)
    if holes:
        diam, pitch = _DIAM.search(rest), _PITCH.search(rest)
        if not diam:
            return None  # holes without a diameter: let the ordinary path ask
        req["hole_count"] = int(holes.group(1))
        req["hole_diameter"] = float(diam.group(1))
        if pitch:
            req["pitch"] = float(pitch.group(1) or pitch.group(2))
    dims = f"{length:g}×{width:g}×{thick:g} {unit}"
    return EngineIntent(
        "geometry.cad_plate",
        # buffers: the solid's own triangles, so the HUD can show the part in 3D (D3.2)
        {"requirements": req, "include_buffers": True},
        "CAD (mesh solids)",
        {"en": f"Building a {dims} plate", "ar": f"بناء لوح {dims}"},
    )


_DATASET = re.compile(
    r"^\s*(?:please\s+)?(?:analy[sz]e|find\s+patterns\s+in|explore|حلّل|حلل|استكشف)\s+"
    r"(?:the\s+)?(?:dataset|data|table|البيانات|الجدول|مجموعة\s+البيانات)?\s*:?\s*"
    r"([\w./-]+\.(?:csv|tsv|json))\s*$",
    re.I,
)


def _dataset(text: str) -> EngineIntent | None:
    """ "analyse dataset results/run.csv" → discovery.analyze_dataset (read-only; Guardian also
    checks fs.read on the file)."""
    m = _DATASET.match(text)
    if not m or ".." in m.group(1):
        return None
    path = m.group(1)
    return EngineIntent(
        "discovery.analyze_dataset",
        {"path": path},
        "pattern discovery",
        {"en": f"Analysing the dataset {path}", "ar": f"تحليل البيانات {path}"},
    )


# ---- forge (engineering capability build) -------------------------------------------------
# Only generic textbook assemblies are built from words; anything else goes to the planner.

_ASSEMBLY_VERB = re.compile(
    r"\b(?:design|build|model|make|create|generate|show)\b|صمّم|صمم|ابن|أنشئ|انشئ|اعرض", re.I
)
_NOT = re.compile(
    r"\b(?:don['’]?t|do\s+not|not|never|no|without|stop|cancel)\b|(?<!\w)(?:لا|بدون|دون|ليس|ألغ)(?!\w)",
    re.I,
)
_ASSEMBLIES: list[tuple[re.Pattern[str], str, dict[str, str]]] = [
    (
        re.compile(r"\brobot(?:ic)?\s+arm\b|ذراع\s+(?:ال)?روبوت", re.I),
        "robot_arm",
        {
            "en": "Building a three-joint robot arm assembly",
            "ar": "بناء تجميعة ذراع روبوت بثلاثة مفاصل",
        },
    ),
    (
        re.compile(
            r"\b(?:two|2)[\s-]bar\s+linkage\b|\bpin[- ]jointed\s+linkage\b|وصلة\s+بقضيبين", re.I
        ),
        "two_bar_linkage",
        {
            "en": "Building a pin-jointed two-bar linkage assembly",
            "ar": "بناء تجميعة وصلة بقضيبين ومسمار",
        },
    ),
]
# 3D FEA on the generic textbook benchmarks only (capability 2): a request names the benchmark
# and asks for stress, deflection, a stress concentration or natural frequencies.
_FEA_ASK = re.compile(
    r"\b(?:fea|finite[- ]element|stress(?:es)?|deflection|displacement|analy[sz]e|analysis|"
    r"simulate|natural\s+frequenc(?:y|ies)|modal|vibration\s+modes?|mode\s+shapes?|"
    r"stress\s+concentration|eigen\s*frequenc(?:y|ies))\b|إجهاد|انحراف|تحليل|عناصر\s+محدودة|"
    r"تردد(?:ات)?\s+(?:ال)?طبيعي|أنماط\s+الاهتزاز",
    re.I,
)
_FEA_MODAL = re.compile(
    r"\bnatural\s+frequenc(?:y|ies)\b|\bmodal\b|\bvibration\s+modes?\b|\bmode\s+shapes?\b|"
    r"\beigen\s*frequenc|تردد(?:ات)?\s+(?:ال)?طبيعي|أنماط\s+الاهتزاز",
    re.I,
)
_FEA_PLATE = re.compile(
    r"\bplate\s+with\s+(?:a\s+)?(?:central\s+|circular\s+)?hole\b|\bholed\s+plate\b|"
    r"\bstress\s+concentration\b|لوح\s+(?:به|بها|مع)?\s*ثقب|تركيز\s+الإجهاد",
    re.I,
)
_FEA_MATERIAL_WORD = re.compile(
    r"\b(?:alumin(?:i)?um|titanium|copper|brass|bronze|magnesium|nylon|abs|pla|wood|carbon|"
    r"stainless|cast\s+iron|concrete|plastic|polymer|composite)\b|ألمنيوم|تيتانيوم|نحاس",
    re.I,
)
# the NAFEMS LE1 benchmark has a fixed geometry, load and material, so its name ("LE1" has a
# digit) is enough on its own
_FEA_LE1 = re.compile(
    r"\bnafems\s+le-?1\b|\ble-?1\s+(?:benchmark|test|membrane)\b|"
    r"\belliptic(?:al)?\s+membrane\b|(?:ال)?غشاء\s+(?:ال)?(?:إ|ا)هليلجي",
    re.I,
)
_FEA_LE1_TOKEN = re.compile(r"\ble-?1\b", re.I)
# a request to explain a concept is a question for the model, not an analysis to run
_FEA_EXPLAIN = re.compile(
    r"\b(?:explain|define|definition|meaning|what\s+does)\b|"
    r"\bwhat\s+is\s+(?:an?\s+|the\s+)?(?:stress\s+concentration|fea|finite[- ]element|nafems)\b|"
    r"اشرح|عرّف|عرف\s|معنى|ما\s+(?:هو|هي)\s+(?:تركيز|العناصر|تحليل)",
    re.I,
)
_FEA_CANTILEVER = re.compile(r"\bcantilever(?:ed)?\b|كابولي|ناتئ", re.I)


def _fea(text: str) -> EngineIntent | None:
    """ "FEA of a steel cantilever" → forge.fea cantilever static; "natural frequencies of a
    cantilever" → modal; "stress concentration of a plate with a hole" → plate_with_hole."""
    if _FEA_EXPLAIN.search(text):
        return None
    if _FEA_LE1.search(text):
        # the benchmark is fixed; anything more (own numbers, a material, modal) is for the
        # planner, which can say what it changes
        rest = _FEA_LE1_TOKEN.sub(" ", text)
        if re.search(r"\d|[٠-٩]", rest) or _FEA_MATERIAL_WORD.search(text):
            return None
        if _FEA_MODAL.search(text):
            return None
        return EngineIntent(
            "forge.fea",
            {"analysis": "static", "template": "nafems_le1"},
            "FEA (gmsh + CalculiX)",
            {
                "en": "Running the NAFEMS LE1 elliptic membrane benchmark (3D FEA)",
                "ar": "تشغيل اختبار NAFEMS LE1 للغشاء الإهليلجي (عناصر محدودة ثلاثية الأبعاد)",
            },
        )
    if not _FEA_ASK.search(text):
        return None
    # a request with its own dimensions, loads or material goes to the planner, which fills
    # the template parameters; the recogniser would silently run the textbook defaults
    if re.search(r"\d|[٠-٩]", text) or _FEA_MATERIAL_WORD.search(text):
        return None
    if _FEA_PLATE.search(text):
        return EngineIntent(
            "forge.fea",
            {"analysis": "static", "template": "plate_with_hole"},
            "FEA (gmsh + CalculiX)",
            {
                "en": "Running a 3D FEA of a plate with a central hole in tension",
                "ar": "تشغيل تحليل عناصر محدودة ثلاثي الأبعاد للوح بثقب مركزي تحت الشد",
            },
        )
    if _FEA_CANTILEVER.search(text):
        modal = bool(_FEA_MODAL.search(text))
        return EngineIntent(
            "forge.fea",
            {"analysis": "modal" if modal else "static", "template": "cantilever"},
            "FEA (gmsh + CalculiX)",
            {
                "en": "Computing the natural frequencies of a cantilever beam (3D FEA)"
                if modal
                else "Running a 3D FEA of a cantilever beam with a tip load",
                "ar": "حساب الترددات الطبيعية لعارضة كابولية (عناصر محدودة ثلاثية الأبعاد)"
                if modal
                else "تشغيل تحليل عناصر محدودة ثلاثي الأبعاد لعارضة كابولية بحمل طرفي",
            },
        )
    return None


# Structural optimization on the generic benchmarks (capability 3). A request names an
# optimization and a benchmark; own numbers or materials go to the planner.
_OPT_ASK = re.compile(
    r"\b(?:optimi[sz](?:e|ed|ation|ing)|minimum[- ]weight|lightest|minimi[sz]e\s+(?:the\s+)?"
    r"(?:weight|mass|compliance)|size|sizing|topology)\b|تحسين|حسّن|حسِّن|أمثلة|أخف\s+وزن|"
    r"أقل\s+وزن|تحجيم|طوبولوجي",
    re.I,
)
_OPT_THREE_BAR = re.compile(
    r"\b(?:three|3)[- ]bar\s+truss\b|جمالون\s+(?:ب)?ثلاث(?:ة)?\s+قضبان", re.I
)
_OPT_TEN_BAR = re.compile(r"\b(?:ten|10)[- ]bar\s+truss\b|جمالون\s+(?:ب)?عشر(?:ة)?\s+قضبان", re.I)
# "topology" alone is too common ("topology of a joint"): an optimization word must follow
_OPT_TOPOLOGY = re.compile(
    r"\btopolog(?:y|ical)\s+optimi[sz]\w*|\btopology\s+design\b|"
    r"تحسين\s+(?:ال)?طوبولوجي|(?:ال)?تصميم\s+(?:ال)?طوبولوجي",
    re.I,
)
_OPT_MBB = re.compile(r"\bmbb\b|messerschmitt", re.I)
_OPT_TIE = re.compile(r"\btie[- ]?bar\b|\btie\s+rod\b|قضيب\s+شد", re.I)
_OPT_SIZE_FOR = re.compile(
    r"\b(?:size|sizing|optimi[sz]e)\b.*\b(?:height|depth|section)\b.*\bdeflection\b|"
    r"تحجيم.*(?:ارتفاع|مقطع).*انحراف",
    re.I,
)


# a question about the method is for the model, not a run
_OPT_EXPLAIN = re.compile(
    r"\b(?:how\s+(?:does|do|is|are)|tell\s+me\s+about|why|what\s+size)\b|"
    r"\bwhat\s+(?:is|are)\s+(?:an?\s+|the\s+)?(?:topology|structural|truss|ten|three|10|3)\b|"
    r"كيف\s+(?:يعمل|تعمل)|ما\s+(?:هو|هي)\s+(?:ال)?تحسين|أخبرني\s+عن",
    re.I,
)


_BODY_ROM = re.compile(r"\branges?\s+of\s+(?:motion|movement)\b|مدى\s+(?:ال)?حركة", re.I)
_BODY_REACH = re.compile(
    r"\b(?:arm\s+)?reach\s+(?:envelope|zone|distance|range)\b|\barm(?:'s)?\s+reach\b|"
    r"مدى\s+(?:ال)?وصول",
    re.I,
)
_BODY_SHOULDER = re.compile(r"\bshoulder\s+(?:moment|torque|load)\b|عزم\s+(?:ال)?كتف", re.I)
_BODY_COM = re.compile(
    r"\b(?:centre|center)\s+of\s+(?:mass|gravity)\b|مركز\s+(?:ال)?(?:كتلة|ثقل)", re.I
)
_BODY_SEGMENTS = re.compile(
    r"\bbody\s+segments?\b|\banthropometr\w*|قياسات\s+(?:ال)?جسم|أجزاء\s+(?:ال)?جسم", re.I
)
# Arabic joint words must stand alone ("مركبة", a vehicle, contains "ركب")
_AR_START, _AR_END = r"(?<![\w])(?:ال)?", r"(?![\w])"
_BODY_JOINTS = {
    "shoulder": rf"\bshoulders?\b|{_AR_START}كتف(?:ين)?{_AR_END}",
    "elbow": rf"\belbows?\b|{_AR_START}(?:مرفق|كوع)(?:ين)?{_AR_END}",
    "forearm": rf"\bforearms?\b|{_AR_START}ساعد(?:ين)?{_AR_END}",
    "wrist": rf"\bwrists?\b|{_AR_START}(?:رسغ|معصم)(?:ين)?{_AR_END}",
    "hip": rf"\bhips?\b|{_AR_START}ورك(?:ين)?{_AR_END}",
    "knee": rf"\bknees?\b|{_AR_START}ركب(?:ة|تين|تان)?{_AR_END}",
    "ankle": rf"\bankles?\b|{_AR_START}كاحل(?:ين)?{_AR_END}",
    "subtalar": r"\bsubtalar\b",
}
# a person must be named (or a human joint, for ranges of motion): "body", "arm", "shoulder" and
# "centre of mass" are everyday engineering words
_BODY_HUMAN = re.compile(
    r"\b(?:person|people|human|adult|man|woman|men|women|someone|subject|worker|operator|"
    r"user|wearer|patient|anthropometr\w*|stature|body\s+segments?)\b|"
    rf"{_AR_START}(?:شخص|إنسان|انسان|بالغ|رجل|امرأة|جسم\s+(?:ال)?إنسان){_AR_END}",
    re.I,
)
_BODY_HEIGHT = re.compile(r"(\d(?:\.\d+)?)\s*m\b(?!\w)|(\d{3})\s*cm\b", re.I)
_BODY_MASS = re.compile(
    r"(\d{2,3}(?:\.\d+)?)\s*kg\s+(?:person|adult|human|body|man|woman|subject)|"
    r"weigh\w*\s+(\d{2,3}(?:\.\d+)?)\s*kg",
    re.I,
)
_BODY_PAYLOAD = re.compile(
    r"(?:holding|carrying|lifting|with)\s+(?:a\s+)?(\d+(?:\.\d+)?)\s*kg|"
    r"(?:يحمل|حمل)\s+(\d+(?:\.\d+)?)\s*(?:kg|كغ|كجم)",
    re.I,
)
_BODY_MACHINE = re.compile(
    r"\b(?:robot\w*|manipulator|machine\w*|crane|excavator|mechanism|linkage|truss|gripper|"
    r"scara|shaft|bearing|rigid\s+body|pendulum|hinge|servo|motor|actuator|vehicle|car|"
    r"chassis|polyline|spline|firmware|microcontroller|mcu|eeprom|flash|memory|chip|atmega\w*|"
    r"stm32\w*|esp32|beam|bracket|gear\w*|cam|door|valve|e-?stop|panel|cabinet)\b|"
    rf"{_AR_START}(?:روبوت|آلة|الة|رافعة|مركبة|سيارة|مفصلة|محرك|عمود|محمل|بندول){_AR_END}",
    re.I,
)
_BODY_ANGLE = re.compile(r"(?:at|angle(?:\s+of)?)\s+(-?\d+(?:\.\d+)?)\s*(?:°|deg)", re.I)


def _body(text: str) -> EngineIntent | None:
    """Generic body model: "range of motion of the knee" → typical ROM; "arm reach envelope of
    a 1.80 m person" → reach; "shoulder moment holding 5 kg" → static shoulder moment; "centre of
    mass of a standing person" → posture CoM; "body segment masses for 80 kg" → segments.
    Machines are not people: a robot arm's reach or a crane's load stays with their engines."""
    if _BODY_MACHINE.search(text):
        return None
    joint = next((j for j, pat in _BODY_JOINTS.items() if re.search(pat, text, re.I)), None)
    human = bool(_BODY_HUMAN.search(text))
    if not human and not (joint and _BODY_ROM.search(text)):
        return None
    args: dict[str, Any] = {}
    if h := _BODY_HEIGHT.search(text):
        height = float(h.group(1)) if h.group(1) else float(h.group(2)) / 100
        if 1.0 <= height <= 2.3:
            args["height_m"] = height
    if m := _BODY_MASS.search(text):
        mass = float(m.group(1) or m.group(2))
        if 25 <= mass <= 250:
            args["mass_kg"] = mass
    tool, engine = "forge.body", "body model (generic adult)"
    if _BODY_ROM.search(text):
        name = joint or "all joints"
        return EngineIntent(
            tool,
            {"action": "rom", **({"joint": joint} if joint else {})},
            engine,
            {
                "en": f"Typical range of motion ({name}) from the generic body model",
                "ar": f"المدى النموذجي للحركة ({name}) من نموذج الجسم العام",
            },
        )
    if _BODY_SHOULDER.search(text):
        if p := _BODY_PAYLOAD.search(text):
            args["payload_kg"] = float(p.group(1) or p.group(2))
        if a := _BODY_ANGLE.search(text):
            args["shoulder_flexion_deg"] = float(a.group(1))
        return EngineIntent(
            tool,
            {"action": "shoulder_load", **args},
            engine,
            {
                "en": "Static shoulder moment of a held load (generic body model)",
                "ar": "العزم الساكن على الكتف لحمل مثبت (نموذج الجسم العام)",
            },
        )
    if _BODY_REACH.search(text):
        args.pop("mass_kg", None)
        return EngineIntent(
            tool,
            {"action": "reach", **args},
            engine,
            {
                "en": "Arm reach envelope (generic body model)",
                "ar": "نطاق وصول الذراع (نموذج الجسم العام)",
            },
        )
    if _BODY_COM.search(text):
        squat = re.search(r"squat|قرفصاء", text, re.I)
        if squat:  # a generic deep-squat posture, labelled as such in the summary
            # a balanced posture inside the typical ranges (CoM over the feet, checked in tests)
            args["angles"] = {
                "knee_flexion": 90,
                "ankle_dorsiflexion": 20,
                "trunk_lean": 45,
                "shoulder_flexion": 90,
            }
        posture = "a generic squat" if squat else "upright standing"
        return EngineIntent(
            tool,
            {"action": "pose", **args},
            engine,
            {
                "en": f"Whole-body centre of mass in {posture} (generic body model)",
                "ar": "مركز كتلة الجسم كاملاً (نموذج الجسم العام)",
            },
        )
    if _BODY_SEGMENTS.search(text):
        return EngineIntent(
            tool,
            {"action": "segments", **args},
            engine,
            {
                "en": "Body segment lengths, masses and inertia (generic body model)",
                "ar": "أطوال وكتل وعزوم قصور أجزاء الجسم (نموذج الجسم العام)",
            },
        )
    return None


def _optimize(text: str) -> EngineIntent | None:
    """ "optimize the three-bar truss" → truss sizing benchmark; "topology optimization of a
    cantilever" → SIMP; "size the cantilever height for a deflection limit" → FEA sizing."""
    if _FEA_EXPLAIN.search(text) or _OPT_EXPLAIN.search(text) or not _OPT_ASK.search(text):
        return None
    bench = _OPT_THREE_BAR.sub(" ", _OPT_TEN_BAR.sub(" ", text))
    if re.search(r"\d|[٠-٩]", bench) or _FEA_MATERIAL_WORD.search(text):
        return None
    tool, engine = "forge.optimize", "structural optimization"
    if _OPT_TEN_BAR.search(text):
        return EngineIntent(
            tool,
            {"kind": "truss", "truss": {"benchmark": "ten_bar"}},
            engine,
            {
                "en": "Sizing the ten-bar truss benchmark for minimum weight",
                "ar": "تحجيم جمالون القضبان العشرة المرجعي لأقل وزن",
            },
        )
    if _OPT_THREE_BAR.search(text):
        return EngineIntent(
            tool,
            {"kind": "truss", "truss": {"benchmark": "three_bar"}},
            engine,
            {
                "en": "Sizing the three-bar truss benchmark for minimum weight",
                "ar": "تحجيم جمالون القضبان الثلاثة المرجعي لأقل وزن",
            },
        )
    if _OPT_TOPOLOGY.search(text):
        problem = (
            "tie_bar"
            if _OPT_TIE.search(text)
            else "cantilever"
            if _FEA_CANTILEVER.search(text)
            else "mbb"
            if _OPT_MBB.search(text) or re.search(r"\bbeam\b|عارضة", text, re.I)
            else None
        )
        if problem is None:
            return None
        names = {
            "mbb": ("an MBB beam", "عارضة MBB"),
            "cantilever": ("a cantilever", "عارضة كابولية"),
            "tie_bar": ("a tie bar", "قضيب شد"),
        }[problem]
        # the tie bar runs at the size its closed-form check is verified for
        topo: dict[str, Any] = {"problem": problem}
        if problem == "tie_bar":
            topo.update({"nelx": 60, "nely": 30, "volume_fraction": 0.3})
        return EngineIntent(
            tool,
            {"kind": "topology", "topology": topo},
            engine,
            {
                "en": f"Running a 2D topology optimization of {names[0]} (SIMP)",
                "ar": f"تشغيل تحسين طوبولوجي ثنائي الأبعاد لـ{names[1]} (SIMP)",
            },
        )
    if _OPT_SIZE_FOR.search(text) and _FEA_CANTILEVER.search(text):
        return EngineIntent(
            tool,
            {"kind": "fea_sizing"},
            engine,
            {
                "en": "Sizing the cantilever height for a 1 mm tip deflection with 3D FEA runs",
                "ar": "تحجيم ارتفاع العارضة الكابولية لانحراف طرفي 1 مم بتحليلات عناصر محدودة",
            },
        )
    return None


# Multibody dynamics (capability 6, MuJoCo): textbook mechanisms and the generic robot arm.
# Only machines: a pendulum, a slider-crank, a robot arm or an explicit multibody/MuJoCo request.
# People (body model), stresses (FEA) and explanations stay with their own paths.
_MB_DOUBLE = re.compile(r"\bdouble\s+pendul(?:um|a)\b|بندول\s+مزدوج|نواس\s+مزدوج", re.I)
_MB_PENDULUM = re.compile(r"\bpendul(?:um|a)\b|(?<![\w])(?:ال)?(?:بندول|نواس)(?![\w])", re.I)
_MB_SLIDER = re.compile(
    r"\bslider[- ]crank\b|\bcrank[- ]slider\b|\bcrank\s+and\s+slider\b|"
    r"\bpiston[- ]crank\b|منزلق\s+و\s*(?:ال)?كرنك|(?:ال)?كرنك\s+و\s*(?:ال)?منزلق|"
    r"آلية\s+(?:ال)?كرنك",
    re.I,
)
_MB_ARM = re.compile(r"\brobot(?:ic)?\s+arm\b|ذراع\s+(?:ال)?روبوت", re.I)
_MB_TORQUE = re.compile(
    r"\b(?:holding|joint|static|gravity|motor|servo)\s+torques?\b|\btorques?\s+(?:at|on|of)\s+"
    r"(?:the\s+|each\s+|every\s+)?joints?\b|عزم(?:\s+(?:ال)?(?:مفاصل|تثبيت|الجاذبية))?",
    re.I,
)
_MB_MOTION = re.compile(
    r"\b(?:simulat\w*|dynamics|motion|physics|mujoco|multibody|multi-body|animate|trajectory|"
    r"period|swing\w*|oscillat\w*|kinematics|chao(?:s|tic)|energy)\b|"
    r"محاكاة|حاك|حركة|ديناميك|زمن\s+(?:ال)?دورة|فترة|اهتزاز|فوضو|طاقة",
    re.I,
)
# stresses and strength are FEA; a person is the body model; a question is for the model
_MB_NOT = re.compile(
    r"\b(?:stress\w*|fea|finite[- ]element|deflection|strain|buckling|person|human|people|"
    r"adult|man|woman|patient|wearer)\b|إجهاد|انحراف|شخص|إنسان|انسان",
    re.I,
)
_MB_EXPLAIN = re.compile(
    r"\b(?:explain|define|definition|history|invent\w*|how\s+(?:does|do|is|are)|why|"
    r"tell\s+me\s+about|what\s+(?:is|are)\s+(?:an?\s+|the\s+)?(?:double\s+|simple\s+)?"
    r"(?:pendul|slider|crank|multibody|mujoco))\b|اشرح|عرّف|ما\s+(?:هو|هي)|كيف\s+(?:يعمل|تعمل)",
    re.I,
)
_MB_LENGTH = re.compile(r"(\d+(?:\.\d+)?)\s*(m|cm|mm)\b(?!\w)", re.I)
_MB_ANGLE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:°|deg(?:rees?)?\b|درجة)", re.I)
_MB_RPM = re.compile(r"(\d+(?:\.\d+)?)\s*(?:rpm|r/min|دورة\s+(?:في|/)\s*(?:ال)?دقيقة)", re.I)
# a short demonstration motion of the robot-arm template (servo targets in degrees)
ARM_MOTION = [
    {"t": 0.0, "values": {"servo_turret": 0, "servo_upper_arm": 30, "servo_forearm": 60}},
    {"t": 1.5, "values": {"servo_turret": 60, "servo_upper_arm": 70, "servo_forearm": 20}},
    {"t": 3.0, "values": {"servo_turret": -30, "servo_upper_arm": 10, "servo_forearm": 90}},
]


def _multibody(text: str) -> EngineIntent | None:
    """ "simulate a double pendulum" → chaotic benchmark; "period of a 2 m pendulum at 60°" →
    pendulum; "slider-crank kinematics" → slider-crank; "holding torques of the robot arm" →
    arm statics; "simulate the robot arm motion" → the robot-arm template in MuJoCo."""
    if _MB_EXPLAIN.search(text) or _FEA_EXPLAIN.search(text) or _MB_NOT.search(text):
        return None
    if re.search(r"\b(?:don['’]?t|do\s+not|never|stop|cancel)\b|(?<!\w)لا(?!\w)", text, re.I):
        return None
    tool, engine = "forge.multibody", "multibody dynamics (MuJoCo)"
    rest = text
    if _MB_SLIDER.search(text) and (
        _MB_MOTION.search(text) or re.search(r"\bpiston\b|مكبس", text, re.I)
    ):
        bench: dict[str, Any] = {"name": "slider_crank"}
        if m := _MB_RPM.search(text):
            rpm = float(m.group(1))
            if not 1 <= rpm <= 1200:
                return None
            bench["rpm"] = rpm
            rest = rest.replace(m.group(0), " ")
        if re.search(r"\d|[٠-٩]", rest):
            return None  # own dimensions: the planner fills the benchmark fields
        return EngineIntent(
            tool,
            {"kind": "benchmark", "benchmark": bench},
            engine,
            {
                "en": "Simulating a slider-crank and checking the piston against the closed-form "
                "kinematics",
                "ar": "محاكاة آلية منزلق وكرنك ومقارنة المكبس بالحل المغلق للحركة",
            },
        )
    if _MB_DOUBLE.search(text) and _MB_MOTION.search(text):
        if re.search(r"\d|[٠-٩]", text):
            return None
        return EngineIntent(
            tool,
            {"kind": "benchmark", "benchmark": {"name": "double_pendulum"}},
            engine,
            {
                "en": "Simulating a double pendulum (chaotic): energy conservation and a check "
                "against an independent integration",
                "ar": "محاكاة بندول مزدوج (فوضوي): حفظ الطاقة ومقارنة بتكامل مستقل",
            },
        )
    if _MB_PENDULUM.search(text) and _MB_MOTION.search(text):
        bench = {"name": "pendulum"}
        if m := _MB_LENGTH.search(text):
            factor = {"m": 1.0, "cm": 0.01, "mm": 0.001}[m.group(2).lower()]
            length = float(m.group(1)) * factor
            if not 0.05 <= length <= 10:
                return None
            bench["length_m"] = length
            rest = rest.replace(m.group(0), " ")
        if m := _MB_ANGLE.search(rest):
            amp = float(m.group(1))
            if not 0.1 <= amp <= 179:
                return None
            bench["amplitudes_deg"] = [amp]
            rest = rest.replace(m.group(0), " ")
        if re.search(r"\d|[٠-٩]", rest):
            return None
        return EngineIntent(
            tool,
            {"kind": "benchmark", "benchmark": bench},
            engine,
            {
                "en": "Simulating a simple pendulum and checking its period against the "
                "small-angle and exact (elliptic-integral) periods",
                "ar": "محاكاة بندول بسيط ومقارنة زمن دورته بالصيغة للزوايا الصغيرة والصيغة الدقيقة",
            },
        )
    if _MB_ARM.search(text) and not re.search(r"\d|[٠-٩]", text):
        if _MB_TORQUE.search(text):
            return EngineIntent(
                tool,
                {"kind": "benchmark", "benchmark": {"name": "arm_statics"}},
                engine,
                {
                    "en": "Computing the robot arm's gravity holding torques (MuJoCo) and checking "
                    "them against hand statics",
                    "ar": "حساب عزوم التثبيت ضد الجاذبية لذراع الروبوت ومقارنتها بالحساب اليدوي",
                },
            )
        if re.search(
            r"\b(?:simulat\w*|dynamics|mujoco|multibody|multi-body|physics|motion\s+study|"
            r"animate)\b|محاكاة|ديناميك",
            text,
            re.I,
        ):
            return EngineIntent(
                tool,
                {
                    "kind": "assembly",
                    "analysis": "simulate",
                    "assembly": {"template": "robot_arm"},
                    "simulation": {"duration_s": 4.0, "controls": ARM_MOTION},
                },
                engine,
                {
                    "en": "Simulating the three-joint robot arm in MuJoCo (CAD masses, position "
                    "servos following a short motion)",
                    "ar": "محاكاة ذراع الروبوت ذي المفاصل الثلاثة في MuJoCo (كتل من CAD ومحركات "
                    "مؤازرة تتبع حركة قصيرة)",
                },
            )
    return None


_MATERIAL = re.compile(
    r"^\s*(?:what\s+are\s+the\s+|show\s+(?:me\s+)?(?:the\s+)?|give\s+me\s+the\s+)?"
    r"material\s+(?:properties|data)\s+(?:of|for)\s+"
    r"([A-Za-z0-9][A-Za-z0-9 \-./]{1,40}?)\s*[?.!]?\s*$",
    re.I,
)


def _forge(text: str) -> EngineIntent | None:
    """ "design a robot arm assembly and export STEP" → forge.cad_assembly (generic template);
    "material properties of Ti-6Al-4V" → forge.materials."""
    opt = _optimize(text)
    if opt is not None:
        return opt
    bod = _body(text)
    if bod is not None:
        return bod
    fea = _fea(text)
    if fea is not None:
        return fea
    mb = _multibody(text)
    if mb is not None:
        return mb
    m = _MATERIAL.match(text)
    if m:
        name = m.group(1).strip()
        return EngineIntent(
            "forge.materials",
            {"action": "get", "material": name},
            "materials database",
            {
                "en": f"Looking up {name} in the materials database",
                "ar": f"البحث عن {name} في قاعدة المواد",
            },
        )
    # the two ready assemblies follow no numbers and no "not": such a wish goes to the planner
    said = re.sub(r"\b(?:2[\s-]bar|3[\s-](?:joint(?:ed)?|axis|axes)|3-?d)\b", " ", text, flags=re.I)
    if not _ASSEMBLY_VERB.search(text) or re.search(r"\d", said) or _NOT.search(text):
        return None
    for pattern, template, summary in _ASSEMBLIES:
        if pattern.search(text):
            return EngineIntent(
                "forge.cad_assembly",
                {"template": template, "sweep_samples": 7},
                "CAD (OpenCascade B-rep)",
                summary,
            )
    return None


# ---- smart home -----------------------------------------------------------------------------
# A command names an action and a device in words. The words are resolved against the device
# list the home engine itself returns (through the tool service), never guessed: an unknown
# target falls through to the ordinary chat path and an ambiguous one asks which device.

_HOME_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"^(?:please\s+)?(?:turn|switch)\s+on\s+(.+)$", re.I), "turn_on"),
    (re.compile(r"^(?:please\s+)?(?:turn|switch)\s+off\s+(.+)$", re.I), "turn_off"),
    (re.compile(r"^(?:please\s+)?(?:turn|switch)\s+(.+?)\s+on$", re.I), "turn_on"),
    (re.compile(r"^(?:please\s+)?(?:turn|switch)\s+(.+?)\s+off$", re.I), "turn_off"),
    (re.compile(r"^(?:please\s+)?unlock\s+(.+)$", re.I), "unlock"),
    (re.compile(r"^(?:please\s+)?lock\s+(.+)$", re.I), "lock"),
    (re.compile(r"^(?:please\s+)?open\s+(.+)$", re.I), "open"),
    (re.compile(r"^(?:please\s+)?close\s+(.+)$", re.I), "close"),
    (
        re.compile(
            r"^(?:please\s+)?set\s+(.+?)\s+to\s+(-?\d+(?:\.\d+)?)\s*"
            r"(%|percent|°c|°|degrees?|c)?$",
            re.I,
        ),
        "set",
    ),
    (re.compile(r"^(?:من فضلك\s+)?(?:شغّل|شغل|أشعل|اشعل)\s+(.+)$"), "turn_on"),
    (re.compile(r"^(?:من فضلك\s+)?(?:أطفئ|اطفئ|أطفي|اطفي|أوقف|اوقف)\s+(.+)$"), "turn_off"),
    (re.compile(r"^(?:من فضلك\s+)?(?:افتح|أفتح)\s+قفل\s+(.+)$"), "unlock"),
    (re.compile(r"^(?:من فضلك\s+)?(?:اقفل|أقفل)\s+(.+)$"), "lock"),
    (re.compile(r"^(?:من فضلك\s+)?(?:افتح|أفتح)\s+(.+)$"), "open"),
    (re.compile(r"^(?:من فضلك\s+)?(?:أغلق|اغلق)\s+(.+)$"), "close"),
    (
        re.compile(
            r"^(?:من فضلك\s+)?(?:اضبط|اجعل)\s+(.+?)\s+(?:على|إلى|الى)\s+"
            r"(-?\d+(?:\.\d+)?)\s*(%|درجة|°)?$"
        ),
        "set",
    ),
]

# words that make a phrase a device phrase; without one, "open the research workspace" or
# "turn off notifications" is not a smart-home command
_DEVICE_NOUNS = {
    "light", "lights", "lamp", "thermostat", "heating", "heater", "lock", "door", "blind",
    "blinds", "curtain", "curtains", "shade", "shades", "kettle", "plug", "outlet", "socket",
    "switch", "fan", "sensor", "ضوء", "الضوء", "إضاءة", "الإضاءة", "اضاءة", "الاضاءة", "نور",
    "النور", "مصباح", "المصباح", "الباب", "باب", "الستارة", "ستارة", "الستائر", "الغلاية",
    "غلاية", "منظم", "الثرموستات", "التدفئة", "القفل",
}  # fmt: skip

_SYNONYMS = {
    "lights": "light", "lamp": "light", "blinds": "blind", "curtain": "blind",
    "curtains": "blind", "shade": "blind", "shades": "blind", "heating": "thermostat",
    "heater": "thermostat", "socket": "outlet", "plug": "outlet", "lounge": "living",
    "ضوء": "light", "الضوء": "light", "إضاءة": "light", "الإضاءة": "light", "اضاءة": "light",
    "الاضاءة": "light", "نور": "light", "النور": "light", "مصباح": "light", "المصباح": "light",
    "الباب": "door", "باب": "door", "الأمامي": "front", "الامامي": "front",
    "الستارة": "blind", "ستارة": "blind", "الستائر": "blind", "الغلاية": "kettle",
    "غلاية": "kettle", "الثرموستات": "thermostat", "منظم": "thermostat", "التدفئة": "thermostat",
    "القفل": "lock", "المعيشة": "living", "الصالة": "living", "الممر": "hallway",
    "النوم": "bedroom", "المطبخ": "kitchen",
}  # fmt: skip

_STOP = {"the", "a", "an", "my", "in", "of", "on", "at", "please", "غرفة", "في", "الحرارة"}

# the capability each action needs (mirrors vector.home.model.NEEDS; kept here because the
# Core sits below the home package)
_HOME_NEEDS = {
    "turn_on": "switch", "turn_off": "switch", "lock": "lock", "unlock": "lock",
    "open": "cover", "close": "cover", "set_brightness": "dimmer",
    "set_setpoint": "thermostat", "set_position": "cover",
}  # fmt: skip


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[\w؀-ۿ]+", text.lower()) if w]


def _home(text: str) -> EngineIntent | None:
    """ "turn on the living room light" / "شغّل ضوء الصالة" / "set the thermostat to 21 degrees"
    → home.command with the device still in words (``target``)."""
    s = text.strip().rstrip(".!؟?")
    for pat, action in _HOME_PATTERNS:
        m = pat.match(s)
        if not m:
            continue
        target = m.group(1).strip()
        if not any(w in _DEVICE_NOUNS for w in _words(target)):
            return None
        args: dict[str, Any] = {"action": action}
        if action == "set":
            args["value"] = float(m.group(2))
            unit = (m.group(3) or "").lower()
            args["unit"] = "%" if unit in ("%", "percent") else ("°C" if unit else "")
        return EngineIntent(
            "home.command",
            args,
            "smart home",
            {"en": f"Smart-home command: {action.replace('_', ' ')} {target}",
             "ar": f"أمر المنزل الذكي: {target}"},
            target=target,
        )  # fmt: skip
    return None


def _device_words(d: dict[str, Any]) -> set[str]:
    words = set(_words(str(d.get("name", ""))))
    words |= set(_words(str(d.get("room_id") or "").replace("_", " ")))
    words.add(str(d.get("device_class", "")))
    return {_SYNONYMS.get(w, w) for w in words}


def _caps(d: dict[str, Any]) -> set[str]:
    return {str(c.get("kind")) for c in d.get("capabilities") or [] if isinstance(c, dict)}


def _set_action(args: dict[str, Any], caps: set[str]) -> str | None:
    unit = args.get("unit")
    if "thermostat" in caps and unit != "%":
        return "set_setpoint"
    if "dimmer" in caps and unit != "°C":
        return "set_brightness"
    if "cover" in caps and unit != "°C":
        return "set_position"
    return None


def resolve_device(
    intent: EngineIntent, devices: list[dict[str, Any]]
) -> tuple[EngineIntent | None, list[dict[str, Any]]]:
    """Match ``intent.target`` to one device that supports the action.

    Returns (resolved intent, []) on a unique match, (None, candidates) when several devices
    match equally well, and (None, []) when none does."""
    wanted = {_SYNONYMS.get(w, w) for w in _words(intent.target or "")} - _STOP
    action = str(intent.arguments["action"])
    scored: list[tuple[int, dict[str, Any], str]] = []
    for d in devices:
        caps = _caps(d)
        act = _set_action(intent.arguments, caps) if action == "set" else action
        if act is None or _HOME_NEEDS.get(act) not in caps:
            continue
        words = _device_words(d)
        nouns = {_SYNONYMS.get(w, w) for w in _words(intent.target or "") if w in _DEVICE_NOUNS}
        if not nouns & words:
            continue  # the device noun ("light", "door") must match
        scored.append((len(wanted & words), d, act))
    if not scored:
        return None, []
    best = max(s for s, _, _ in scored)
    top = [(d, act) for s, d, act in scored if s == best]
    if len(top) > 1:
        return None, [d for d, _ in top]
    device, act = top[0]
    args: dict[str, Any] = {"device_id": device["id"], "action": act}
    if "value" in intent.arguments:
        args["value"] = intent.arguments["value"]
    return (
        EngineIntent(
            intent.tool_id,
            args,
            intent.engine,
            {"en": f"{act.replace('_', ' ')}: {device.get('name', device['id'])}",
             "ar": f"{act}: {device.get('name', device['id'])}"},
        ),
        [],
    )  # fmt: skip


_SEQUENCE_WORD = re.compile(r"\b(?:then|after\s+that|compare)\b|\bثم\b", re.I)

# "is a personal flight pack feasible?" / "feasibility of …" / "جدوى …" → the principle models.
_FEASIBLE = [
    re.compile(
        r"^(?:please\s+|can\s+you\s+)?(?:(?:analy[sz]e|assess|evaluate|check|study|estimate)\s+)?"
        r"(?:the\s+)?feasibility\s+(?:analysis\s+)?(?:of|for)\s+(.+)$",
        re.I | re.S,
    ),
    re.compile(
        r"^(?:is|are|would)\s+(.+?)\s+(?:be\s+)?(?:physically\s+|technically\s+|really\s+)?"
        r"(?:feasible|possible\s+to\s+build)\s*(?:today|now|yet)?$",
        re.I | re.S,
    ),
    re.compile(r"^(?:من فضلك\s+)?(?:حلّ?ل|قيّ?م|ادرس|احسب)?\s*(?:ال)?جدوى\s+(.+)$", re.S),
]
# "feasibility of this" names no concept, and a plan or a schedule is not a device
_NO_CONCEPT = re.compile(
    r"^(?:(?:this|that|it|my|our|the)\s+)?(?:it|this|that|these|those|idea|plan|schedule|"
    r"project|solution|approach|above)\b|^(?:هذا|هذه|ذلك|الفكرة|المشروع|الخطة)\b|^(?:we|you|they|i)$",
    re.I,
)


def _one_line(text: str) -> str | None:
    """Whitespace collapsed, or None for a long message: the patterns below are for one short
    request, and a bounded input bounds their backtracking (security audit, 2026-12-22)."""
    return " ".join(text.split()) if len(text) <= 600 else None


def _feasibility(text: str) -> EngineIntent | None:
    """Only concepts a principle model or the physics screen knows: "is a merger feasible?" and
    unknown devices stay with the Core."""
    line = _one_line(text)
    if line is None:
        return None
    t = line.rstrip(".?!؟").strip()
    for pattern in _FEASIBLE:
        m = pattern.match(t)
        if not m:
            continue
        concept = re.sub(r"^(?:an?|the)\s+", "", m.group(1).strip(), flags=re.I)
        if _NO_CONCEPT.match(concept) or _SEQUENCE_WORD.search(concept):
            return None
        if not 2 <= len(concept) <= 400:
            return None
        if not (route(concept)[0] or law_screen(concept) or find_concepts(concept)):
            return None
        return EngineIntent(
            "feasibility.analyze",
            {"concept": concept},
            "feasibility analysis",
            {
                "en": f"Feasibility of: {concept}",
                "ar": f"تحليل جدوى: {concept}",
            },
        )
    return None


# One-step flight requests with every number accounted for; anything else (a second step, an
# unknown quantity) goes to the planner. Values the text does not give keep the tool's defaults.
_N = r"(?<![\d.])(\d{1,7}(?:\.\d{1,6})?)"
_ROTOR_WORDS = {"quad": 4, "hex": 6, "octo": 8, "رباعية": 4, "سداسية": 6, "ثمانية": 8}
_MULTIROTOR = re.compile(
    r"\b(?:multi-?rotors?|multi-?copters?|drones?|quad-?(?:rotor|copter)s?|hexa?-?(?:rotor|copter)s?|"
    r"octo-?(?:rotor|copter)s?)\b|(?:متعددة|رباعية|سداسية|ثمانية)\s+(?:ال)?مراوح",
    re.I,
)
_VTOL = re.compile(r"\bvtol\b|\blift[- ]plus[- ]cruise\b|\bquad-?planes?\b", re.I)
_FLY_VERB = re.compile(r"\bsimulate\b|حاك|محاكاة", re.I)
_SIZE_VERB = re.compile(r"\b(?:size|design|dimension)\b|صمم|صمّم|تصميم", re.I)


# Every word left after the numbers must be one of these, so a question, a negation, a story, a
# drawing of a part or a device command is never read as a simulation request.
_FLIGHT_WORDS = frozenset(
    """a an the of with and for to at after in on using please me can you could
    size design dimension simulate calculate compute simulation flight flying mission
    payload mass rotors rotor propellers diameter each hover hovering endurance minutes minute time
    electric carry carries carrying lift lifts lifting that motor failing fails failure failed out
    pid lqr controller control cruise cruising vertical gust distance vtol quadplane plus
    احسب صمم صمّم تصميم حاك محاكاة لحمولة حمولة بحمولة مع في من لمدة مدة و ذات بقطر قطر
    تحويم المحرك محرك تعطل عطل يتوقف عند بعد كهربائية طائرة لطائرة مسيرة مسيّرة""".split()  # noqa: SIM905
)


def _take(text: str, pattern: str, lo: float, hi: float) -> tuple[str, float | None, bool]:
    """Remove the first match of ``pattern``; (rest, value, in range or absent)."""
    m = re.search(pattern, text, re.I)
    if m is None:
        return text, None, True
    v = float(next(g for g in m.groups() if g is not None))
    return text[: m.start()] + " " + text[m.end() :], v, lo <= v <= hi


def _flight(text: str) -> EngineIntent | None:
    """ "size a drone for a 100 kg payload with 8 rotors" → flight.design; "simulate a quadrotor
    with motor 1 failing at 10 s" → flight.simulate; "simulate a 12 kg VTOL" → flight.vtol."""
    line = _one_line(text)
    if line is None:
        return None
    t = line.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    if _SEQUENCE_WORD.search(t) or _FEA_EXPLAIN.search(t) or _MB_EXPLAIN.search(t):
        return None
    craft = _MULTIROTOR.search(t)
    args: dict[str, Any] = {}
    fields: list[tuple[str, str, float, float]]
    if _VTOL.search(t) and _FLY_VERB.search(t):
        tool, name_en, name_ar = "flight.vtol", "VTOL mission", "مهمة إقلاع عمودي"
        fields = [
            ("gust_ms", rf"{_N}\s*m/s\s+(?:vertical\s+)?gusts?", 0, 10),
            ("cruise_ms", rf"(?:cruis\w*\s+)?at\s+{_N}\s*m/s", 8, 100),
            ("height_m", rf"{_N}\s*m\s+(?:height|altitude|high)", 10, 200),
            ("distance_m", rf"{_N}\s*m\b(?!/)", 100, 5000),
            ("mass_kg", rf"{_N}\s*kg", 1, 2000),
        ]
    elif craft and _SIZE_VERB.search(t):
        tool, name_en, name_ar = "flight.design", "Multirotor design", "تصميم طائرة متعددة المراوح"
        fields = [
            ("payload_kg", rf"{_N}\s*(?:kg|كغم?|كجم|كيلو(?:غرام|جرام)?)", 0.01, 2000),
            ("endurance_min", rf"{_N}\s*(?:min(?:ute)?s?\b|دقيقة|دقائق)", 0.1, 240),
            ("rotors", rf"{_N}\s*(?:rotors?\b|مراوح|مروحة)", 4, 16),
            ("rotor_diameter_m", rf"{_N}\s*(?:m\b(?!/)|م(?!\w)|متر)", 0.05, 10),
        ]
    elif craft and _FLY_VERB.search(t):
        tool, name_en, name_ar = "flight.simulate", "Multirotor simulation", "محاكاة طائرة"
        fields = [
            (
                "fail_time_s",
                rf"(?:at|after|عند|بعد)\s+{_N}\s*(?:s\b|sec\w*|ث(?!\w)|ثاني?ة|ثوان)",
                0,
                119,
            ),
            ("fail_motor", rf"(?:motor|المحرك)\s+{_N}", 1, 16),
            ("mass_kg", rf"{_N}\s*(?:kg|كغم?|كجم)", 0.3, 2000),
            ("rotors", rf"{_N}\s*(?:rotors?\b|مراوح|مروحة)", 4, 16),
        ]
        if re.search(r"\blqr\b", t, re.I):
            args["controller"] = "lqr"
    else:
        return None
    for key, pattern, lo, hi in fields:
        t, v, ok = _take(t, pattern, lo, hi)
        if not ok:
            return None
        if v is not None:
            args[key] = v
    if re.search(r"\d", t) or (tool == "flight.design" and "payload_kg" not in args):
        return None
    if tool == "flight.simulate" and re.search(r"\b(?:gust|payload|distance)\b|حمولة", t, re.I):
        return None  # asked for, but not readable here: never answered without it
    if set(re.findall(r"[^\W\d_]+", _MULTIROTOR.sub(" ", t).lower())) - _FLIGHT_WORDS:
        return None
    if craft and "rotors" not in args:
        named = next(
            (n for w, n in _ROTOR_WORDS.items() if craft.group(0).lower().startswith(w)), 0
        )
        if named:
            args["rotors"] = named
    if "rotors" in args:
        args["rotors"] = int(args["rotors"])
        if args["rotors"] not in (4, 6, 8, 10, 12, 16):
            return None
    if tool == "flight.simulate":
        failing = re.search(r"\bfail\w*|\bmotor[- ]out\b|\bout\b|تعطل|عطل|يتوقف", t, re.I)
        motor = args.pop("fail_motor", None)
        if failing and "fail_time_s" in args:
            args["fail_motor"] = int(motor or 1) - 1  # the tool counts motors from 0
            if args["fail_motor"] >= args.get("rotors", 4):
                return None
        elif failing or motor is not None or "fail_time_s" in args:
            return None  # a failure without its time, or a time for something else
    return EngineIntent(
        tool, args, "flight models", {"en": f"{name_en} (model, not a flight test)", "ar": name_ar}
    )


# One-line machine-element requests: every number must be claimed by a field with its unit and
# every remaining word must be known, otherwise the planner reads the request.
_PART_WORDS = frozenset(
    """a an the of with and for to at in on is are what please me can you could find show get
    calculate compute analyse analyze check size design estimate rate give strength safety factor
    factors life rating load loads loaded radial axial force speed ratio efficiency torque pair gear
    gears gearbox gearset set planetary epicyclic teeth tooth module width face input output dynamic
    static sun planet planets ring carrier spur steel bearing bearings ball roller rolling iso
    lead screw screws power trapezoidal acme square thread threaded single double triple start
    starts pitch diameter raise lower lift friction coefficient self locking hours fixed its
    احسب حساب صمم افحص علبة تروس مجموعة كوكبية كوكبي ترس شمسي كوكب كواكب الشمس الكوكب سن أسنان
    نسبة كفاءة عمر محمل تحت حمل عند مع و في من على لولب نقل حركة خطوة قطر احتكاك""".split()  # noqa: SIM905
)
_KN = r"(kn|n)\b"
_RPM = rf"{_N}\s*(?:rpm|r/min|د/د|دورة في الدقيقة)"


def _force(text: str, before: str) -> tuple[str, float | None]:
    """Remove "<before> <number> <kN or N>"; newtons."""
    m = re.search(rf"{before}\s*(?:=|of|is)?\s*{_N}\s*{_KN}", text, re.I)
    if m is None:
        return text, None
    v = float(m.group(1)) * (1000 if m.group(2).lower() == "kn" else 1)
    return text[: m.start()] + " " + text[m.end() :], v


def _actuator(text: str) -> EngineIntent | None:
    """ "planetary gearbox with sun 30 and planet 18 teeth" → actuator.planetary; gear-pair
    strength, bearing life and power screws likewise, when every input is stated."""
    line = _one_line(text)
    if line is None:
        return None
    t = line.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")).replace("·", "")
    if _SEQUENCE_WORD.search(t) or _FEA_EXPLAIN.search(t) or _MB_EXPLAIN.search(t):
        return None
    args: dict[str, Any] = {}
    fields: list[tuple[str, str, float, float]]
    need: tuple[str, ...]
    if re.search(r"\bplanetary\b|\bepicyclic\b|كوكبي", t, re.I):
        tool, name_en, name_ar = "actuator.planetary", "Planetary gearbox", "علبة تروس كوكبية"
        need = ("sun", "planet")
        # "sun fixed, input ring": the role and member words, read in pairs in either order
        words = re.compile(
            r"\b(fixed|input|output|ring|carrier|sun(?!\s+(?:gear\s+)?(?:(?:of|with)\s+)?\d))\b",
            re.I,
        )
        if re.search(
            r"\bsun(?:\s+gear)?\s+(?:(?:of|with)\s+)?\d+\s*(?:teeth\s+)?(?:fixed|input|output)\b",
            t,
            re.I,
        ):
            return None  # "sun 30 input": the pairs below would slip by one word
        said = [w.lower() for w in words.findall(t)]
        roles: dict[str, str] = {}
        for pair in zip(said[::2], said[1::2], strict=False):
            role = [w for w in pair if w in ("fixed", "input", "output")]
            member = [w for w in pair if w not in role]
            if len(role) == 1 and len(member) == 1:
                roles[role[0]] = member[0]
        if 2 * len(roles) != len(said):
            return None  # a member is named but its part is not clear
        t = words.sub(" ", t)
        if roles:
            fixed = roles.get("fixed", "ring")
            rest = [k for k in ("sun", "carrier", "ring") if k not in (fixed, roles.get("output"))]
            given = roles.get("input") or (rest[0] if "output" in roles or fixed == "ring" else "")
            if not given or len({fixed, given, roles.get("output", "")}) < 3:
                return None
            args |= {"fixed": fixed, "input": given}
        fields = [
            ("planets", rf"{_N}\s+(?:planets|كواكب)", 2, 8),
            ("sun", rf"(?:\bsun(?:\s+gear)?(?:\s+(?:of|with))?|الشمس|شمسي)\s+{_N}", 8, 200),
            ("planet", rf"(?:\bplanets?(?:\s+(?:of|with))?|الكوكب|كوكب)\s+{_N}", 8, 200),
            ("module_mm", rf"\bmodule\s+{_N}(?:\s*mm)?", 0.2, 50),
            ("torque_nm", rf"{_N}\s*n\s*m\b", 1e-5, 1e7),
            ("rpm", _RPM, 0.1, 100000),
        ]
    elif re.search(r"\bgears?\b", t, re.I) and re.search(
        r"\b(?:strength|safety|iso\s*6336|rate)\b", t, re.I
    ):
        tool, name_en, name_ar = "actuator.gear_pair", "Gear strength", "متانة التروس"
        need = ("z1", "z2", "module_mm", "face_width_mm", "torque_nm", "rpm")
        t = re.sub(r"\biso\s*6336\b", " ", t, flags=re.I)
        m = re.search(rf"{_N}\s*(?:/|and|:|x|×|to)\s*{_N}(?=\s*(?:teeth|tooth))", t, re.I)
        if m is None or not all(float(g).is_integer() for g in m.groups()):
            return None
        args |= {"z1": int(m.group(1)), "z2": int(m.group(2))}
        if not (8 <= args["z1"] <= 200 and 8 <= args["z2"] <= 1000):
            return None
        t = t[: m.start()] + " " + t[m.end() :]
        fields = [
            ("module_mm", rf"\bmodule\s+{_N}(?:\s*mm)?", 0.3, 50),
            ("face_width_mm", rf"{_N}\s*mm\s+(?:face\s+)?wid(?:e|th)", 1, 1000),
            ("face_width_mm", rf"\b(?:face\s+)?width\s+(?:of\s+)?{_N}\s*mm", 1, 1000),
            ("torque_nm", rf"{_N}\s*n\s*m\b", 1e-4, 1e7),
            ("rpm", _RPM, 0.1, 30000),
        ]
    elif re.search(r"\bbearing\b", t, re.I) and re.search(r"\blife\b", t, re.I):
        tool, name_en, name_ar = "actuator.bearing", "Bearing life (ISO 281)", "عمر المحمل"
        need = ("dynamic_load_n", "static_load_n", "radial_n")
        if re.search(r"\broller\b", t, re.I):
            args["kind"] = "roller"
        for key, before in (
            ("static_load_n", r"\bc0\b"),
            ("dynamic_load_n", r"\bc\b"),
            ("axial_n", r"\baxial(?:\s+(?:load|force))?"),
            ("radial_n", r"\b(?:radial\s+)?(?:load|force)|\bradial"),
        ):
            t, v = _force(t, f"(?:{before})")
            if v is not None:
                args[key] = v
        fields = [("rpm", _RPM, 0.1, 200000)]
    elif re.search(r"\b(?:lead|power|trapezoidal|acme)[- ]?screws?\b", t, re.I):
        tool, name_en, name_ar = "actuator.lead_screw", "Power screw", "لولب نقل الحركة"
        need = ("major_mm", "pitch_mm", "force_n")
        if re.search(r"\bsquare\b", t, re.I):
            args["thread_half_angle_deg"] = 0
        elif re.search(r"\bacme\b", t, re.I):
            args["thread_half_angle_deg"] = 14.5
        starts = re.search(r"\b(single|double|triple)[- ]start\b", t, re.I)
        if starts:
            args["starts"] = {"single": 1, "double": 2, "triple": 3}[starts.group(1).lower()]
        elif re.search(r"\b(?:double|triple|starts)\b", t, re.I):
            return None
        m = re.search(rf"{_N}\s*{_KN}", t, re.I)
        if m is None:
            return None
        args["force_n"] = float(m.group(1)) * (1000 if m.group(2).lower() == "kn" else 1)
        t = t[: m.start()] + " " + t[m.end() :]
        if re.search(rf"{_N}\s*mm\s+pitch\s+{_N}\s*mm", t, re.I):
            return None  # the pitch could be either number
        fields = [
            ("pitch_mm", rf"{_N}\s*mm\s+pitch", 0.2, 100),
            ("pitch_mm", rf"\bpitch\s+{_N}\s*mm", 0.2, 100),
            ("friction", rf"\bfriction(?:\s+coefficient)?\s+{_N}", 0.01, 0.6),
            ("major_mm", rf"{_N}\s*mm", 1, 300),
        ]
    else:
        return None
    for key, pattern, lo, hi in fields:
        if key in args:
            continue
        t, v, ok = _take(t, pattern, lo, hi)
        if not ok:
            return None
        if v is not None:
            args[key] = v
    if re.search(r"\d", t) or any(k not in args for k in need):
        return None
    if set(re.findall(r"[^\W\d_]+", t.lower())) - _PART_WORDS:
        return None
    for key in ("sun", "planet", "planets"):
        if key in args:
            if not float(args[key]).is_integer():
                return None
            args[key] = int(args[key])
    return EngineIntent(
        tool, args, "actuator models", {"en": f"{name_en} (sizing calculation)", "ar": name_ar}
    )


# ---- robots (vector.robotics): only the built-in robots and generic cells, fully stated

_ROBOTS: list[tuple[str, re.Pattern[str]]] = [
    ("puma560", re.compile(r"\bpuma(?:[- ]?560)?\b|بوما(?:\s*560)?", re.I)),
    ("stanford", re.compile(r"\bstanford\b", re.I)),
    ("scara", re.compile(r"\bscara\b|سكارا", re.I)),
    (
        "six_axis",
        re.compile(r"\b(?:six|6)[- ]?(?:axis|axes|dof)\b|سداسي(?:ة)?(?:\s+المحاور)?", re.I),
    ),
    ("gantry", re.compile(r"\bgantry\b|جسري(?:ة)?", re.I)),
    ("planar2", re.compile(r"\b(?:planar\s+)?2r\b|\btwo[- ]link(?:\s+planar)?\b", re.I)),
]
_ROBOT_WORDS = frozenset(
    """a an the of for to at with and in is what please show me calculate compute find run simulate
    robot robots robotic arm arms manipulator assembly cell cells simulation demo example built
    workspace reach reachable volume forward inverse direct kinematics pose position joint joints
    angles degrees degree deg tool point target m meters metres its two pair generic
    ما هو هي احسب أوجد حاك حاكي محاكاة شغل شغّل روبوت الروبوت روبوتات روبوتية ذراع الذراع بذراعين
    ذراعين خلية تجميع التجميع نطاق مدى الوصول وصول عمل العمل فضاء الحركيات حركيات الأمامية أمامية
    العكسية عكسية عند إلى الى في من على مع درجة درجات متر م""".split()  # noqa: SIM905
)
_NUM_ROW = re.compile(r"[-−+]?\d+(?:\.\d+)?(?:\s*[, ،]\s*[-−+]?\d+(?:\.\d+)?)+")


def _robot(text: str) -> EngineIntent | None:
    """ "simulate a two-arm assembly cell" → robot.cell; "workspace of a Puma 560" →
    robot.workspace; "forward kinematics of a SCARA at 30 45 0.1 0" → robot.kinematics."""
    line = _one_line(text)
    if line is None:
        return None
    t = line.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩−°", "0123456789- "))
    if _SEQUENCE_WORD.search(t) or _FEA_EXPLAIN.search(t):
        return None
    named = [(k, p) for k, p in _ROBOTS if p.search(t)]
    args: dict[str, Any]
    if re.search(r"\bassembly\s+cell\b|خلية\s+(?:ال)?تجميع", t, re.I):
        example = {"gantry": "gantry_and_arm", "scara": "scara_pair"}
        if len(named) > 1 or (named and named[0][0] not in (*example, "six_axis")):
            return None
        if re.search(r"\btwo\s+gantr|\bpair\s+of\s+gantr", t, re.I):
            return None
        args = {"example": example.get(named[0][0] if named else "", "two_arms")}
        tool, name_en, name_ar = "robot.cell", "Assembly-cell simulation", "محاكاة خلية تجميع"
        t = re.sub(r"\btwo[- ]arm(?:ed)?\b", " ", t, flags=re.I)
    elif len(named) != 1:
        return None
    elif re.search(
        r"\b(?:workspace|reach)\b|(?:نطاق|مدى|فضاء)\s+(?:الوصول|العمل|عمل|وصول)", t, re.I
    ):
        tool, name_en, name_ar = "robot.workspace", "Robot workspace", "مدى وصول الروبوت"
        args = {"robot": {"model": named[0][0]}}
    elif re.search(r"\bkinematics\b|حركيات", t, re.I):
        tool, name_en, name_ar = "robot.kinematics", "Robot kinematics", "حركيات الروبوت"
        args = {"robot": {"model": named[0][0]}}
        inverse = re.search(r"\binverse\b|عكسية", t, re.I)
        if bool(inverse) == bool(re.search(r"\bforward\b|\bdirect\b|أمامية", t, re.I)):
            return None
        rest = named[0][1].sub(" ", t)
        rows = _NUM_ROW.findall(rest)
        if len(rows) != 1:
            return None
        nums = [float(x) for x in re.findall(r"[-+]?\d+(?:\.\d+)?", rows[0])]
        t = _NUM_ROW.sub(" ", rest)
        # lengths are metres and angles degrees here: anything else is left to the planner
        angle, length = (
            re.search(p, t, re.I)
            for p in (
                r"\bdeg(?:rees?)?\b|درج(?:ة|ات)",
                r"\bm(?:et(?:er|re)s?)?\b|متر|(?<!\w)م(?!\w)",
            )
        )
        if (inverse and angle) or (not inverse and length):
            return None
        if inverse:
            if len(nums) != 3 or max(map(abs, nums)) > 20:
                return None
            args["target"] = {"xyz": nums}
        elif len(nums) != {"scara": 4, "gantry": 4, "planar2": 2}.get(named[0][0], 6):
            return None
        else:
            args["q"] = nums
    else:
        return None
    for _, p in named:
        t = p.sub(" ", t)
    if re.search(r"\d", t) or set(re.findall(r"[^\W\d_]+", t.lower())) - _ROBOT_WORDS:
        return None
    return EngineIntent(
        tool, args, "robot models", {"en": f"{name_en} (simulation)", "ar": name_ar}
    )


# ---- sensors (vector.sensors): named library cameras and fully stated questions

_CAMERAS: list[tuple[str, re.Pattern[str]]] = [
    ("imx219", re.compile(r"\bimx219\b|\braspberry\s+pi\s+camera\s+(?:module\s+)?(?:v)?2\b", re.I)),
    ("imx708", re.compile(r"\bimx708\b|\braspberry\s+pi\s+camera\s+(?:module\s+)?(?:v)?3\b", re.I)),
    ("ov5647", re.compile(r"\bov5647\b|\braspberry\s+pi\s+camera\s+(?:module\s+)?(?:v)?1\b", re.I)),
]
_RANGERS = [
    ("hcsr04", "ultrasonic", r"\bhc-?sr0?4\b"), ("vl53l0x", "tof", r"\bvl53l0x\b"),
    ("vl53l1x", "tof", r"\bvl53l1x\b"), ("vl53l5cx", "tof", r"\bvl53l5cx\b"),
    ("tfminiplus", "tof", r"\btf-?mini(?:[ -]?plus)?\b"), ("vlp16", "lidar", r"\bvlp-?16\b"),
    ("iwr6843", "radar", r"\biwr6843\b"),
]  # fmt: skip
_LENGTH = {"mm": 0.001, "cm": 0.01, "m": 1.0, "مم": 0.001, "ملم": 0.001, "سم": 0.01, "م": 1.0,
           "متر": 1.0, "أمتار": 1.0}  # fmt: skip
_SENSOR_WORDS = frozenset(
    """which can with measure measures measuring accuracy accurate error precision within up
    far reach range maximum max أي مستشعر المستشعر يقيس قياس لقياس يمكنه مسافة حتى
    بدقة دقة خطأ بخطأ مدى أقصى
    a an the of for to at in and on by is are what whats show me please calculate compute find
    how many much does do give field view camera module sensor away distance m meter meters metre
    metres
    dew point humidity relative temperature air rh percent c celsius deg degrees
    pt100 pt resistance ohm ohms resistor value rtd
    place put position cameras sensors room area cover coverage choose best places need
    ما هو هي احسب أوجد مجال الرؤية رؤية كاميرا لكاميرا الكاميرا على بعد من في عند و متر م
    نقطة الندى ندى رطوبة ورطوبة نسبية حرارة درجة الحرارة مئوية بالمئة بالمائة مقاومة أوم
    ضع وزع كاميرات مستشعرات غرفة مساحتها تغطية لتغطية""".split()  # noqa: SIM905
)
_NUM = r"([-+]?\d+(?:\.\d+)?)"


def _sensor(text: str) -> EngineIntent | None:
    """ "field of view of the IMX219 at 2 m", "dew point at 25 °C and 60 %", "Pt100 resistance at
    100 °C", "place 3 cameras in an 8 x 6 m room" and the same in Arabic."""
    line = _one_line(text)
    if line is None:
        return None
    t = line.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩−٫", "0123456789-."))
    if _SEQUENCE_WORD.search(t) or _FEA_EXPLAIN.search(t):
        return None
    args: dict[str, Any]
    cams = [(k, p) for k, p in _CAMERAS if p.search(t)]
    if len(cams) == 1 and re.search(r"\bfield\s+of\s+view\b|مجال\s+(?:ال)?رؤية", t, re.I):
        t = cams[0][1].sub(" ", t)
        args = {"part": cams[0][0]}
        m = re.search(_NUM + r"\s*(?:m|met(?:er|re)s?|متر|م)(?!\w)", t, re.I)
        if m:
            args["distance_m"] = float(m[1])
            t = t.replace(m[0], " ", 1)
        tool, en, ar = "sensor.camera", "Camera model", "نموذج كاميرا"
    elif re.search(r"\bdew\s+point\b|نقطة\s+الندى", t, re.I):
        c = re.search(_NUM + r"\s*(?:°\s*c?\b|deg\w*\s*c?\b|c\b|درجة|°)", t, re.I)
        h = re.search(_NUM + r"\s*(?:%|٪|percent|بالمئة|بالمائة)", t, re.I)
        if not c or not h:
            return None
        args = {"quantity": "humidity", "temperature_c": float(c[1]), "humidity": float(h[1])}
        t = t.replace(c[0], " ", 1).replace(h[0], " ", 1)
        tool, en, ar = "sensor.environment", "Humidity and dew point", "الرطوبة ونقطة الندى"
    elif re.search(r"\bpt\s?100\b", t, re.I):
        t = re.sub(r"\bpt\s?100\b", " ", t, flags=re.I)
        o = re.search(_NUM + r"\s*(?:Ω|ohms?\b|أوم)", t, re.I)
        c = re.search(_NUM + r"\s*(?:°\s*c?\b|deg\w*\s*c?\b|c\b|درجة|°)", t, re.I)
        if bool(o) == bool(c):
            return None
        args = {"quantity": "rtd", "ohm" if o else "temperature_c": float((o or c)[1])}  # type: ignore[index]
        t = t.replace((o or c)[0], " ", 1)  # type: ignore[index]
        tool, en, ar = "sensor.environment", "Pt100 thermometer", "مقياس حرارة Pt100"
    elif re.search(r"\b(?:range|reach|far)\b|مدى", t, re.I) and (
        one := [(k, m, p) for k, m, p in _RANGERS if re.search(p, t, re.I)]
    ):
        if len(one) > 1:
            return None
        t = re.sub(one[0][2], " ", t, flags=re.I)
        args = {"method": one[0][1], "part": one[0][0]}
        tool, en, ar = "sensor.range", "Distance sensor model", "نموذج مستشعر مسافة"
    elif re.search(r"\b(?:which|what)\s+sensors?\b|أي\s+مستشعر", t, re.I):
        # "which sensor can measure 5 m with 1 cm accuracy"; "1 cm to 5 m" is a range
        if re.search(r"\d\s*(?:[mc]?m|\w+)\s*(?:to|up\s+to|-|إلى|حتى)\s*\d", t, re.I):
            return None
        two = re.findall(_NUM + r"\s*(mm|cm|m|مم|ملم|سم|متر|أمتار|م)(?!\w)", t, re.I)
        if not 1 <= len(two) <= 2:
            return None
        far, *fine = sorted((float(v) * _LENGTH[u.lower()] for v, u in two), reverse=True)
        if far <= 0 or (fine and fine[0] <= 0):
            return None
        args = {"quantity": "distance", "value": far, **({"error": fine[0]} if fine else {})}
        t = re.sub(_NUM + r"\s*(?:mm|cm|m|مم|ملم|سم|متر|أمتار|م)(?!\w)", " ", t, flags=re.I)
        tool, en, ar = "sensor.choose", "Choice of a sensor", "اختيار مستشعر"
    else:
        n = re.search(r"\b(\d)\s+(?:cameras|sensors)\b|(\d)\s+(?:كاميرات|مستشعرات)", t, re.I)
        a = re.search(
            _NUM
            + r"\s*(?:m\b|متر|م\b)?\s*(?:x|×|by|في|على)\s*"
            + _NUM
            + r"\s*(?:m\b|met(?:er|re)s?\b|متر|م\b)",
            t,
            re.I,
        )
        if (
            not n
            or not a
            or not re.search(r"\b(?:place|put|position|cover)\b|ضع|وزع|تغطية", t, re.I)
        ):
            return None
        args = {
            "count": int(n[1] or n[2]),
            "area_m": [float(a[1]), float(a[2])],
            "boxes": [],
            "step_m": max(0.1, max(float(a[1]), float(a[2])) / 100),
        }
        if not 1 <= args["count"] <= 8 or not all(0.5 <= v <= 200 for v in args["area_m"]):
            return None
        t = t.replace(n[0], " ", 1).replace(a[0], " ", 1)
        tool, en, ar = "sensor.coverage", "Sensor placement", "توزيع المستشعرات"
    if re.search(r"\d", t) or set(re.findall(r"[^\W\d_]+", t.lower())) - _SENSOR_WORDS:
        return None
    return EngineIntent(tool, args, "sensor models", {"en": f"{en} (model)", "ar": ar})


# ---- headset (vector.headset): fully stated radio, heat, display and neck questions

_HEADSET_WORDS = frozenset(
    """a an the of for to at in and on by is are what whats which show me please calculate compute
    find how much many far does do give with link budget range reach signal strength through
    ble bluetooth low energy le wifi wi fi lora m meter meters metre metres away distance
    outdoors outdoor outside office free space building open room
    heat index humidity relative temperature air rh percent c celsius deg degrees
    microdisplay microdisplays micro display displays screen screens panel field view fov wide
    pixels pixel per degree sharp gives fits fit choose best need headset hmd
    neck load torque device head worn mounted g gram grams mm ahead forward front ear wearing
    ما هو هي كم احسب أوجد مدى وصلة ميزانية الوصلة إشارة بلوتوث واي فاي لورا على بعد مسافة في من عند
    و متر م مكتب المكتب الخارج مبنى فضاء حر مؤشر الحرارة حرارة رطوبة ورطوبة درجة مئوية بالمئة
    بالمائة العزم عزم الرقبة رقبة على لجهاز جهاز كتلته كتلة غ غرام مم أمام الأذن شاشة شاشات أي مجال
    رؤية الرؤية بكسل لكل تناسب""".split()  # noqa: SIM905
)
_LINKS = [
    ("ble", re.compile(r"\bble\b|\bbluetooth(?:\s+(?:le|low\s+energy))?\b|بلوتوث", re.I)),
    ("wifi", re.compile(r"\bwi-?\s?fi\b|واي\s*فاي", re.I)),
    ("lora", re.compile(r"\blora\b|لورا", re.I)),
]
_PLACES = [
    ("office", re.compile(r"\boffice\b|مكتب", re.I)),
    ("outdoor", re.compile(r"\boutdoors?\b|\boutside\b|الخارج", re.I)),
    ("free", re.compile(r"\bfree\s+space\b|فضاء\s+حر", re.I)),
    ("indoor_open", re.compile(r"\bopen\s+room\b", re.I)),
    ("building", re.compile(r"\bbuilding\b|مبنى", re.I)),
]


def _headset(text: str) -> EngineIntent | None:
    """ "BLE link budget at 30 m in an office", "heat index at 35 °C and 60 % humidity", "neck
    torque of a 350 g headset 60 mm ahead", "which micro display for a 40° field of view at 30
    pixels per degree" and the same in Arabic."""
    line = _one_line(text)
    if line is None:
        return None
    t = line.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩−٫", "0123456789-."))
    if _SEQUENCE_WORD.search(t) or _FEA_EXPLAIN.search(t):
        return None
    temp = re.search(_NUM + r"\s*(?:°\s*c?\b|deg\w*\s*c?\b|c\b|درجة|°)", t, re.I)
    args: dict[str, Any]
    if re.search(r"\bheat\s+index\b|مؤشر\s+الحرارة", t, re.I):
        h = re.search(_NUM + r"\s*(?:%|٪|percent|بالمئة|بالمائة)", t, re.I)
        if not temp or not h:
            return None
        args = {"temperature_c": float(temp[1]), "humidity": float(h[1])}
        used, tool, en, ar = [temp, h], "surroundings", "Heat index", "مؤشر الحرارة"
    elif re.search(r"\bneck\b|الرقبة", t, re.I):
        g = re.search(_NUM + r"\s*(?:g|grams?|غ|غرام)(?!\w)", t, re.I)
        d = re.search(_NUM + r"\s*(?:mm|مم)(?!\w)", t, re.I)
        if not g or not d:
            return None
        args = {"mass_g": float(g[1]), "forward_mm": float(d[1])}
        used, tool, en, ar = [g, d], "fit", "Load on the neck", "الحمل على الرقبة"
    elif re.search(r"\bdisplays?\b|\bmicrodisplays?\b|شاش", t, re.I):
        p = re.search(_NUM + r"\s*(?:pixels?\s+per\s+degree|بكسل\s+لكل\s+درجة)", t, re.I)
        if not temp or not p:
            return None
        args = {"fov_deg": float(temp[1]), "pixels_per_degree": float(p[1])}
        used, tool, en, ar = [temp, p], "display", "Choice of display", "اختيار الشاشة"
    else:
        links = [k for k, q in _LINKS if q.search(t)]
        d = re.search(_NUM + r"\s*(?:m|met(?:er|re)s?|متر|م)(?!\w)", t, re.I)
        asks = r"\blink\s+budget\b|\brange\b|\breach\b|\bsignal\b|\bhow\s+far\b|مدى|وصلة|إشارة"
        places = [k for k, q in _PLACES if q.search(t)]
        if len(links) != 1 or len(places) > 1 or not re.search(asks, t, re.I):
            return None
        args = {"link": links[0], **({"distance_m": float(d[1])} if d else {})}
        if places:
            args["place"] = places[0]
        used, tool, en, ar = [d] if d else [], "radio", "Radio link budget", "ميزانية الوصلة"
    for m in used:
        t = t.replace(m[0], " ", 1)
    if re.search(r"\d", t) or set(re.findall(r"[^\W\d_]+", t.lower())) - _HEADSET_WORDS:
        return None
    return EngineIntent(
        f"headset.{tool}", args, "headset models", {"en": f"{en} (model)", "ar": ar}
    )


_LIGHT_WORDS = frozenset(
    """a an the of for to at in and with by is are what whats which show me please calculate compute
    find how much many do does need i we use choose best from give gives long bright brightness
    led leds light lighting lux lx level lumen lumens lm white room lamp lamps each m meter meters
    metre metres x series resistor resistance supply v volt volts ma milliamp milliamps on office
    classroom workshop corridor storage k kelvin colour color temperature warm neutral
    ما هو هي أي كم احسب أوجد من في على مع عند و غرفة الغرفة إضاءة الإضاءة شدة لوكس لومن مصباح
    مصابيح لكل كل متر م مقاومة المقاومة توالي التوالي ليد لد ثنائي فولت ف مللي أمبير بيضاء
    أبيض أحتاج لإعطاء لـ ل مكتب صف فصل ورشة ممر مخزن كلفن""".split()  # noqa: SIM905
)
_ROOMS = [
    ("office", r"\boffice\b|مكتب"), ("classroom", r"\bclassroom\b|فصل|صف"),
    ("workshop", r"\bworkshop\b|ورشة"), ("corridor", r"\bcorridor\b|ممر"),
    ("storage", r"\bstorage\b|مخزن"),
]  # fmt: skip


def _light(text: str) -> EngineIntent | None:
    """ "Light level in a 6 x 4 m office with 8 lamps of 3000 lm", "series resistor for 3 white
    LEDs at 20 mA on 12 V", "which LEDs give 1000 lm at 4000 K" and the same in Arabic."""
    line = _one_line(text)
    if line is None:
        return None
    t = line.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩−٫", "0123456789-."))
    t = re.sub(r"(?<=\d)[,،](?=\d{3}(?!\d))", "", t)  # 3,000
    if _SEQUENCE_WORD.search(t) or _FEA_EXPLAIN.search(t):
        return None
    lm = re.search(_NUM + r"\s*(?:lm|lumens?|لومن)(?!\w)", t, re.I)
    args: dict[str, Any]
    size = re.search(
        _NUM + r"\s*(?:m\s*)?(?:x|×|by|في)\s*" + _NUM + r"\s*(?:m|met\w+|متر|م)(?!\w)", t
    )
    lamps = re.search(r"(?<![\d.])(\d{1,3})\s*(?:lamps?|مصابيح|مصباح)", t, re.I)
    if size and lamps and lm:
        n = int(lamps[1])
        a, b = float(size[1]), float(size[2])
        pairs = [(n // k, k) for k in range(1, 21) if n % k == 0 and n // k <= 20]
        if not pairs or min(a, b) < 0.1 or max(a, b) > 1000:
            return None
        # the grid whose squares are nearest to square
        nx, ny = min(pairs, key=lambda q: abs(log((a / q[0]) / (b / q[1]))))
        args = {"length_m": a, "width_m": b, "lamps_x": nx, "lamps_y": ny,
                "lamp_lumen": float(lm[1])}  # fmt: skip
        args |= next(({"use": k} for k, q in _ROOMS if re.search(q, t, re.I)), {})
        used, tool, en, ar = [size, lamps, lm], "room", "Room lighting", "إضاءة الغرفة"
    elif re.search(r"\bresist(?:or|ance)\b|مقاومة", t, re.I):
        count = re.search(r"(?<![\d.])(\d{1,2})\s*(?:white\s+)?(?:leds?|ليد|لد)", t, re.I)
        ma = re.search(_NUM + r"\s*(?:ma|milliamps?|مللي\s+أمبير)(?!\w)", t, re.I)
        volt = re.search(_NUM + r"\s*(?:v|volts?|فولت)(?!\w)", t, re.I)
        if not count or not ma or not volt:
            return None
        args = {"kind": "resistor", "led": "white5mm" if float(ma[1]) <= 30 else "xpg3",
                "series": int(count[1]), "led_ma": float(ma[1]),
                "supply_v": float(volt[1])}  # fmt: skip
        used, tool, en, ar = [count, ma, volt], "driver", "LED driver", "مغذي الليد"
    elif lm and re.search(r"\bleds?\b|ليد|لد", t, re.I):
        k = re.search(_NUM + r"\s*(?:k|kelvin|كلفن)(?!\w)", t, re.I)
        args = {"lumen": float(lm[1]), **({"cct": float(k[1])} if k else {})}
        used, tool, en, ar = [lm, *([k] if k else [])], "led", "Choice of LEDs", "اختيار الليد"
    else:
        return None
    for m in used:
        t = t.replace(m[0], " ", 1)
    if re.search(r"\d", t) or set(re.findall(r"[^\W\d_]+", t.lower())) - _LIGHT_WORDS:
        return None
    return EngineIntent(f"light.{tool}", args, "lighting models", {"en": f"{en} (model)", "ar": ar})


_PROTECT_WORDS = frozenset(
    """a an the of for to at in and with by is are does do what whats which how me please calculate
    compute find show need must be i we mean means meaning code rating enclosure ip protection thick
    thickness foam cushion pad cushioning drop dropped falling falls fall from on onto kg kilogram
    kilograms m meter meters metre metres mm g deceleration under below keep stay polystyrene
    polypropylene polyethylene expanded eps epp pe eva sheet block mass body object box creepage
    clearance distance distances spacing required minimum v volt volts rms mains reinforced basic
    insulation pollution degree o ring rings oring groove squeeze bore piston rod bar pressure
    design size
    ما ماذا معنى يعني تعني هو هي كم احسب أوجد من في على عند و درجة الحماية حماية الرمز رمز سقوط
    يسقط سقطت كتلة جسم رغوة الرغوة وسادة سماكة سمك كغ كيلوغرام متر م مم ملم مليمتر مسافة مسافات
    الزحف والزحف الخلوص والخلوص الهوائي السطحية العزل عزل فولت لـ ل لجهد جهد معزز المعزز أساسي
    حلقة الحلقة مانعة تسرب التسرب أورينغ مكبس لمكبس عمود لعمود قضيب لقضيب قطر
    بقطر قطره بضغط ضغط بار تباطؤ أقل
    بوليسترين بوليبروبيلين بوليإيثيلين موسع""".split()  # noqa: SIM905
)
#: foams a request can name, with the usual density
_FOAMS = [
    (r"\beps\b|polystyrene|بوليسترين", "eps40"),
    (r"\bepp\b|polypropylene|بوليبروبيلين", "epp60"),
    (r"\bpe\b|polyethylene|بوليإيثيلين", "pe35"),
    (r"\beva\b", "eva100"),
]


def _protect(text: str) -> EngineIntent | None:
    """ "What does IP67 mean", "creepage and clearance for 230 V", "drop 5 kg from 1 m on 30 mm of
    EPP foam", "O-ring for a 50 mm bore at 100 bar" and the same in Arabic."""
    line = _one_line(text)
    if line is None:
        return None
    t = line.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩−٫", "0123456789-."))
    args: dict[str, Any]
    used: list[re.Match[str]] = []

    def number(unit: str) -> float | None:
        m = re.search(_NUM + r"\s*(?:" + unit + r")(?!\w)", t, re.I)
        if m is None:
            return None
        used.append(m)
        return float(m[1])

    code = re.search(r"\bIP\s?([0-6X])([0-9X])\b", t)
    if _SEQUENCE_WORD.search(t) or (_FEA_EXPLAIN.search(t) and not code):
        return None
    if code:
        used, args = [code], {"solid": code[1], "water": code[2], "code_only": True}
        tool, en, ar = "enclosure", "Meaning of an IP code", "معنى رمز الحماية"
    elif re.search(r"\bcreepage\b|\bclearance\b|الزحف|الخلوص", t, re.I):
        volt = number("v|volts?|فولت")
        if volt is None or not 1 <= volt <= 1000:
            return None
        args = {"working_v": volt}
        degree = re.search(r"(?:pollution\s+degree|درجة\s+التلوث)\s*([1-3])(?!\d)", t, re.I)
        if degree:
            args["degree"] = int(degree[1])
            used.append(degree)
        if re.search(r"\breinforced\b|معزز", t, re.I):
            args["reinforced"] = True
        tool, en, ar = "spacing", "Spacing of live parts", "مسافات العزل الكهربائي"
    elif re.search(r"\bo-?\s?rings?\b|حلقة\s+(?:مانعة|تسرب)|أورينغ", t, re.I):
        bore, bar = number("mm|مم|ملم|مليمتر"), number("bar|بار")
        if bore is None or not 11 <= bore <= 3000 or (bar or 0) > 1000:
            return None
        rod = re.search(r"\brod\b|عمود|قضيب", t, re.I)
        args = {"kind": "rod" if rod else "piston", "bore_mm": bore}
        if bar is not None:
            args["bar"] = bar
        tool, en, ar = "seal", "O-ring and groove", "حلقة منع التسرب ومجراها"
    elif re.search(r"\bfoam\b|\bcushion|رغوة|وسادة", t, re.I):
        kg, thick, limit = number("kg|kilograms?|كغ|كيلوغرام"), number("mm|مم|ملم"), number("g")
        height = number("m|met(?:er|re)s?|متر|م")
        kinds = [x for x in _FOAMS if re.search(x[0], t, re.I)]
        # "from 30 mm onto 1 m of foam": the units say which is which only in the usual order
        if re.search(r"(?:from|من)\s+" + _NUM + r"\s*(?:mm|مم|ملم)", t, re.I):
            return None
        if kg is None or height is None or len(kinds) != 1 or (thick is None and limit is None):
            return None
        if not (0.001 <= kg <= 2000 and 0.001 <= height <= 60):
            return None
        args = {"mass_kg": kg, "drop_m": height, "foam": kinds[0][1]}
        args |= {"thick_mm": thick} if thick is not None else {}
        args |= {"limit_g": limit} if limit is not None else {}
        tool, en, ar = "cushion", "Impact cushion", "وسادة الصدمات"
    else:
        return None
    for m in used:
        t = t.replace(m[0], " ", 1)
    if re.search(r"\d", t) or set(re.findall(r"[^\W\d_]+", t.lower())) - _PROTECT_WORDS:
        return None
    return EngineIntent(
        f"protect.{tool}", args, "protection models", {"en": f"{en} (model)", "ar": ar}
    )


_TEST_WORDS = frozenset(
    """analyse analyze evaluate read check this these the my our a an of for from with data
    test tests results result measured measurement measurements table csv tensile stress
    strain curve
    viscosity rheology flow peel t strap ageing aging accelerated relaxation creep
    compare groups
    please and at life c s use temperature in width wide mm
    حلل اقرأ قيّم قيم هذا هذه بيانات البيانات اختبار الاختبار نتائج النتائج جدول الجدول
    الشد شد اللزوجة
    لزوجة التقشير تقشير التقادم تقادم الاسترخاء استرخاء قارن المجموعات عند درجة م من في
    عمر العمر عرض مم""".split()  # noqa: SIM905
)
_MELT_WORDS = frozenset(
    """melt spinning spin of pp pet pla polyester polypropylene fibre fiber fibres at m min
    cooling time for a an the mm part wall thick thickness what is moulded molded injection
    غزل صهر الغزل من البوليستر البولي بروبيلين ألياف بسرعة م د زمن تبريد قطعة سماكة مم ما
    هو""".split()  # noqa: SIM905
)
_POLYMERS = (
    (r"\bpp\b|polypropylene|بروبيلين", "pp"), (r"\bpet\b|polyester|بوليستر", "pet"),
    (r"\bpla\b", "pla"),
)  # fmt: skip


_FIT = re.compile(
    r"^(?:(?:and|then|و)\s*)?(?:please\s+)?(?:fit|find|determine|adjust|عاير|أوجد|جد|لائم)\s+"
    r"(?:the\s+values?\s+(?:of\s+)?|قيم(?:ة)?\s+)?(?P<names>[A-Za-z_]\w*"
    r"(?:(?:\s*[,،]\s*(?:and\s+)?|\s+and\s+|\s+و\s*)[A-Za-z_]\w*){0,3})"
    r"(?:\s+(?:to|from)\s+(?:the|this|these)\s+(?:data|table|measurements|results))?$",
    re.I)  # fmt: skip
_EQUATION = re.compile(r"[A-Za-z_]\w*(?:\s*/\s*dt|\s*\(\s*0\s*\)|')?\s*=[^=]+")


def _equation(piece: str) -> bool:
    """ "y = 2*x", not "y = 2*x and order new parts": no two words side by side."""
    right = re.sub(r"\[[^\]]*\]|#.*", " ", piece.partition("=")[2])
    right = re.sub(r"\b(?:if|else|and|or|not)\b(?=.*\belse\b)|\belse\b", "+", right)
    return bool(_EQUATION.fullmatch(piece)) and not re.search(r"[\w)]\s+[^\W\d]", right.strip())


#: "Do they fit y = ...", "Does the model y = ... match my data?": said around the equations
_FITS = re.compile(
    r"^(?:(?:here\s+are|these\s+are)\s+(?:my|the|our)\s+[\w ]{3,40}[.:]\s*)?"
    r"(?:(?:do|does)\s+(?:they|these|it|this|my|the)\s+(?:(?:test\s+|measured\s+)?(?:data|results|"
    r"measurements|values|points|table)\s+)?(?:fit|match|agree\s+with|follow)\s+(?:to\s+)?"
    r"(?:(?:the|this|my)\s+)?(?:model|equations?|formula)?\s*:?\s*"
    r"|does\s+(?:the|this|my)\s+(?:model|equation|formula)\s+(?=[A-Za-z_]\w*\s*=)"
    r"|هل\s+(?:توافق|تطابق|تتفق)\s+(?:هذه\s+)?(?:القياسات|النتائج|البيانات)\s+(?:مع\s+)?"
    r"(?:النموذج|المعادلة|المعادلات)?\s*:?\s*"
    r"|قارن\s+(?:هذه\s+)?(?:نتائج\s+الاختبار|القياسات|النتائج|البيانات)\s+(?:مع|ب)\s*"
    r"(?:المحاكاة|النموذج|المعادلة|المعادلات)?\s*:?\s*)", re.I)  # fmt: skip
#: a question ends behind the equations
_FITS_END = re.compile(
    r"\s+(?:fit|match|describe|explain|agree\s+with)\s+(?:my|the|these|this)\s+"
    r"[\w ]{3,30}[?.]?\s*$", re.I)  # fmt: skip
_BESIDE = re.compile(
    r"^(?:please\s+)?(?:compare|check|test|قارن)\s+(?:(?:this|these|the|my|هذه|هذا)\s+)?"
    r"(?:(?:measured|test|القياسات|النتائج|الجدول|البيانات)\s*)?"
    r"(?:(?:data|table|measurements|results|values)\s+)?"
    r"(?:with|to|against|مع|ب)\s*(?:(?:the|this|my)\s+)?(?:model|equations?|formula|theory|النموذج|"
    r"المعادلة|المعادلات)?\s*:?\s*", re.I)  # fmt: skip


_BLANKS = re.compile(r"[^\S\n]+")


def _beside(text: str) -> EngineIntent | None:
    """A pasted table after the equations it is to be compared with: "Compare with
    y = k*x, k = 2, fit k" and then the rows."""
    if len(text) > 200_000:
        return None
    lines = [x.strip() for x in text.strip().splitlines() if x.strip()]
    # runs of blanks as one, so that no pattern below has to try them all
    short = [_BLANKS.sub(lambda m: "\t" if "\t" in m[0] else " ", x) for x in lines[:60]]
    number = r"[+\-\u2212]?[\d.]+(?:[eE][+\-]?\d+)?"
    row = re.compile(rf"{number}(?:\s*[,;\t]\s*{number})+")
    first = next((i for i, x in enumerate(short) if len(x) <= 5000 and row.fullmatch(x)), None)
    if first is None or first < 2 or len(lines) - first < 3:
        return None
    if not all(re.search(r"\d", x) and re.search(r"[,;\t]", x) for x in lines[first:]):
        return None
    head = first - 1
    if "=" in lines[head]:
        return None  # no headings
    if not re.search(r"[A-Za-z_\u0600-\u06ff]{2}|\b\w\b\s*[,;\t]", lines[head]):
        return None
    before = "\n".join(short[:head]).translate(_AR_NUM)
    if len(before) > 4000:
        return None
    before = _FITS_END.sub("", _FITS.sub("", before.strip(), count=1))
    before = _BESIDE.sub("", before, count=1)
    before = re.sub(r"\s+(?:and|with|where|و|حيث)\s*(?=[A-Za-z_]\w*\s*=)", ";", before)
    if "=" not in before:
        return None
    model, fit = [], []
    for piece in _pieces(before):
        if m := _FIT.match(piece):
            fit += re.findall(r"[A-Za-z_]\w*", re.sub(r"\band\b", " ", m["names"]))
        elif _equation(piece):
            model.append(piece)
        else:
            return None
    if not model or len(fit) > 4:
        return None
    args: dict[str, Any] = {"model": "\n".join(model), "csv": "\n".join(lines[head:])}
    if fit:
        args["fit"] = [{"name": k} for k in dict.fromkeys(fit)]
    return EngineIntent(
        "lab.compare",
        args,
        "virtual laboratory",
        {"en": "Test data against the model", "ar": "بيانات الاختبار مقابل النموذج"},
    )


def pasted_table(text: str) -> EngineIntent | None:
    """A pasted table of measurements, with at most a short line before it, or after equations."""
    if beside := _beside(text):
        return beside
    lines = [x.strip() for x in text.strip().splitlines() if x.strip()]
    first = next((i for i, x in enumerate(lines[:3]) if len(re.split(r"[,;\t]", x)) > 1), None)
    if first is None or len(lines) - first < 5 or len(text) > 200_000:
        return None
    units = not re.search(r"\d", re.sub(r"\d(?=[)\]])|1/", "", lines[first + 1]))
    if not all(re.search(r"\d", x) and re.search(r"[,;\t]", x)
               for x in lines[first + 1 + units :]):  # fmt: skip
        return None
    intro, head = " ".join(lines[:first]), lines[first].lower()
    if len(intro) > 200 or len(head) > 300:
        return None
    t = intro.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩−٫", "0123456789-.")).lower()
    args: dict[str, Any] = {"csv": "\n".join(lines[first:])}

    def has(*names: str) -> bool:
        return all(re.search(n, head) for n in names)

    warm, time = r"temp|حرارة", r"time|زمن"
    take: tuple[str, str] | None = None
    if has(r"strain(?![\s_]*rate)|elongation|انفعال", r"stress|إجهاد"):
        tool, en, ar = "tensile", "Tensile test", "اختبار الشد"
    elif has(r"(?<!strain )(?<!strain_)rate|معدل", r"viscosity|لزوجة|stress|إجهاد"):
        tool, en, ar = "rheology", "Viscosity data", "بيانات اللزوجة"
    elif has(time, r"modulus|معامل"):
        tool, en, ar = "relax", "Relaxation and creep", "الاسترخاء والزحف"
    elif has(warm, time):
        tool, en, ar = "ageing", "Accelerated ageing", "التقادم المسرّع"
        take = (r"\s*(?:°\s*c|c|°?\s*م)(?!\w)", "use_c")
    elif has(r"travel|extension|displacement|إزاحة", r"force|load|قوة") and re.search(
        r"\bpeel\b|تقشير", t
    ):
        tool, en, ar = "peel", "Peel test", "اختبار التقشير"
        take = (r"\s*(?:mm|مم)", "width_mm")
        if re.search(r"\bt[- ]?peel\b", t):
            args["kind"] = "t"
    elif has(r"^(?:group|series|material|treatment|مجموعة)") and re.search(r"compare|قارن", t):
        tool, en, ar = "compare", "Compare groups", "مقارنة المجموعات"
    else:
        return None
    if take and (m := re.search(_NUM + take[0], t)):
        args[take[1]] = float(m[1])
        t = t.replace(m[0], " ", 1)
    if re.search(r"\d", t) or set(re.findall(r"[^\W\d_]+", t)) - _TEST_WORDS:
        return None
    return EngineIntent(f"testlab.{tool}", args, "test lab models", {"en": en, "ar": ar})


_EXPERIMENT = re.compile(
    r"^(?:please\s+)?(?:(?:plan|design|make|prepare)\s+(?:an?\s+|the\s+)?(?:test\s+plan|experiments?|"
    r"design\s+of\s+experiments|doe)|design\s+of\s+experiments|doe|test\s+plan)\s*"
    r"(?:(?:with|for|over|varying|of)\s+)?(?:(?:the\s+)?(?:\w+\s+)?factors?\s*:?\s*)?:?\s*(?P<a>.+)$"
    r"|^(?:صمم|خطط|ضع|أعد)\s+(?:لي\s+)?(?:خطة\s+)?(?:تجارب|تجربة|اختبارات|اختبار)\s*"
    r"(?:(?:مع|ل|من)\s*(?:\w+\s+)?عوامل)?\s*:?\s*(?P<b>.+)$", re.I)  # fmt: skip
_FACTOR = re.compile(
    rf"^(?:(?:and|و)\s*)?(?:the\s+|vary\s+)?(?P<name>[^\W\d][\w ]{{0,38}}?)\s+"
    rf"(?:from\s+|between\s+|من\s+|بين\s+)?"
    rf"(?P<low>-?{_NUM[1:-1]})\s*(?P<u>[^\W\d][\w/·²³]{{0,9}}|°\s?[CF]|%)?\s*(?:to|and|-|–|إلى|و)\s*"
    rf"(?P<high>-?{_NUM[1:-1]})\s*(?P<unit>[^\W\d][\w/·²³]{{0,9}}|°\s?[CF]|%)?$", re.I)  # fmt: skip


def _experiment(line: str) -> EngineIntent | None:
    """ "Plan an experiment with 3 factors: temperature 20 to 80 °C, pressure 1 to 5 bar"."""
    m = _EXPERIMENT.match(line.translate(_AR_NUM).strip().rstrip(".!؟?"))
    if m is None:
        return None
    factors = []
    for piece in re.split(
        r"\s*[,،;]\s*|\s+and\s+(?=[^\W\d][\w ]*\s+(?:from\s+)?-?\d)", m["a"] or m["b"]
    ):
        f = _FACTOR.match(piece.strip())
        if f and re.match(r"(?:child|children|kids|people|adults|patients|students)\b",
                          f["name"], re.I):  # fmt: skip
            return None  # who takes part, not what is changed
        if f is None or float(f["high"]) <= float(f["low"]):
            return None
        unit = (f["unit"] or f["u"] or "").replace(" ", "")
        unit = {"C": "°C", "F": "°F"}.get(unit, unit)
        factors.append({"name": f["name"].strip(), "low": float(f["low"]),
                        "high": float(f["high"]), **({"unit": unit} if unit else {})})  # fmt: skip
    if not 1 <= len(factors) <= 7:
        return None
    return EngineIntent("testlab.plan", {"factors": factors}, "experiment planner",
                        {"en": "Test plan", "ar": "خطة الاختبار"})  # fmt: skip


def _testlab(text: str) -> EngineIntent | None:
    """A pasted table; "melt spinning of PET at 1500 m/min"; "cooling time of a 3 mm PP part"."""
    pasted = pasted_table(text)
    line = _one_line(text)
    if pasted or line is None or _SEQUENCE_WORD.search(line):
        return pasted
    if planned := _experiment(line):
        return planned
    t = line.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩−٫", "0123456789-.")).lower()
    kinds = [key for pattern, key in _POLYMERS if re.search(pattern, t)]
    if len(kinds) != 1:
        return None
    args: dict[str, Any] = {"polymer": kinds[0]}
    if re.search(r"\bmelt[- ]spin|غزل", t):
        m = re.search(_NUM + r"\s*(?:m\s*/\s*min|م\s*/\s*د)(?!\w)", t)
        if m is None or not 1 <= float(m[1]) <= 8000:
            return None
        args["speed_m_min"] = float(m[1])
        tool, en, ar = "melt_spin", "Melt spinning (model)", "غزل الصهر"
    elif re.search(r"\bcooling\s+time\b|زمن\s+تبريد", t):
        m = re.search(_NUM + r"\s*(?:mm|مم)(?!\w)", t)
        if m is None or not 0.1 <= float(m[1]) <= 50:
            return None
        args["wall_mm"] = float(m[1])
        tool, en, ar = "process", "Cooling time (model)", "زمن التبريد"
    else:
        return None
    t = t.replace(m[0], " ", 1)
    if re.search(r"\d", t) or set(re.findall(r"[^\W\d_]+", t)) - _MELT_WORDS:
        return None
    return EngineIntent(f"testlab.{tool}", args, "test lab models", {"en": en, "ar": ar})


_BATTERY_WORDS = """a an the for of and with at on in what which size sized battery do i need needed
    is pack choose pick design that runs run running supply supplying load drive motor machine
    to me give ما حجم البطارية بطارية المطلوبة مطلوبة أحتاج احتاج لحمل حمل على عند لمدة مع
    جهد بجهد قدرة بقدرة صمم اختر تشغل لتشغيل محرك و"""
_FAILURE_WORDS = """a an the for of and with in on fmea analysis analyse analyze do make show list
    give me please what are is possible usual effects effect machine table its their to from
    أنماط العطل الفشل الأعطال وآثارها آثار تحليل ما هي في من مع و اعرض لي حلل"""
_STOP_WORDS = """a an the from at with of for in and what is it its how long brake braking
    deceleration decelerating speed calculate compute please
    من بسرعة سرعة مع بتباطؤ تباطؤ احسب ما هي و عند"""
_PID_MOTOR = (
    r"(?:please\s+)?(?:(?:design|tune|make|calculate|give me|show)\s+)?(?:an?\s+)?pid(?:\s+"
    r"(?:controller|loop|gains))?\s+for\s+(?:an?\s+|the\s+speed\s+of\s+an?\s+)?(?:small\s+)?(?:dc\s+)?"
    r"motor(?:\s+speed)?|(?:صمم\s+|احسب\s+)?(?:متحكم\s+)?pid\s+لمحرك"
)
_ARM_WORDS = """you could would i want need like us
    a an the and with for of on in to at that which can its it please me my small simple
    desktop robot robotic arm manipulator design make build create plan develop complete full whole
    new
    reach reaches reaching long length payload load loads carry carries lift lifts lifting hold
    holds weight capacity up max maximum least battery batteries run runs running time hours hour
    three axis axes joint joints degrees freedom everything including include drawings parts list
    report bom table bench mounted quarter turn per second seconds move moves mm cm m kg s h g
    صم صمم صمّم أريد اريد تصميم ذراع روبوت الروبوت روبوتية آلية صغيرة صغير بسيطة كاملة مدى بمدى
    المدى مداها مداه حمولة بحمولة وحمولة الحمولة حمل تحمل ترفع يرفع وزن بوزن كغ كغم كيلوغرام جرام
    غرام مم ملم سم متر ثلاثة محاور مع بطارية تعمل لمدة ساعة ساعات ساعتين
    كجم كيلو كيلوجرام يحمل ويحمل طول بوزن بحمل لحمل حتى نحو
    ذراعا روبوتيا آليا لحمولة ولحمولة صغيرا يصل سطح المكتب
    هل يمكنك تستطيع أحتاج احتاج
    و من في على إلى لي"""


_ARM_OTHER = re.compile(
    r"\b(?:make|plan)\b.*\barm(?:['’]s)?\s+(?:move|motion|lift|carry|hold|turn|reach)\b|\bweigh(?:s|ing)?\b|"
    r"\b(?:max(?:imum)?|total|own)\s+(?:weight|mass)\b|وزنها|وزنه"
)
_ARM_READ = (
    r"(?:\band\s+|\bwith\s+)?(?:an?\s+)?\b(?:literature\s+(?:search|review)|search\s+(?:the\s+)?"
    r"literature)\b|(?:و|مع\s+)?(?:بحث|البحث|ابحث)\s+في\s+(?:الأدبيات|المراجع|الأبحاث)"
)
_ARM_SAG = (
    r"(?:\bat\s+most\s+|\bless\s+than\s+|\bunder\s+|\bmax(?:imum)?\s+)?" + _NUM
    + r"\s*mm\s+(?:of\s+)?(?:sag|deflection|droop)\b|\b(?:sag|deflection|droop)\s+(?:of\s+|"
    r"below\s+|under\s+|at\s+most\s+|less\s+than\s+)*" + _NUM + r"\s*mm\b|"
    r"(?:هبوط|انحناء|ترخيم)\s+(?:لا\s+يتجاوز\s+|أقل\s+من\s+|أقصى\s+)?" + _NUM + r"\s*(?:مم|ملم)"
)  # fmt: skip
_PLASTIC = r"\b(?:pla|petg|abs|asa|tpu|pa)\b"
_METALS = (
    (r"alumini?um|الألمنيوم|ألمنيوم|الومنيوم", "al6061-t6"),
    (r"steel|فولاذ|صلب", "steel-1018"),
)
_WORKSHOP_WORDS = """a an the of for in with by to and please can you me mm x hole holes drilled
    corner corners plate block part piece bar slice slicing sliced print printing printed printer
    d filament gcode g code tool toolpath toolpaths path paths mill milling milled machine
    machining cnc make create generate show calculate prepare layers
    شرائح قطع قطعة لقطعة لكتلة القطعة لوح لوحة للوح للوحة كتلة اطبع طباعة للطباعة ثلاثية الأبعاد
    مسارات مسار الأداة تفريز فرز
    اصنع احسب مم مع في من و ثقب ثقوب أربعة ×"""


def _workshop(text: str) -> EngineIntent | None:
    """ "Slice a 60 x 40 x 10 mm plate with four 5 mm holes in PETG"; "tool paths for a 60 x 40 x 10
    mm aluminium plate with a 10 mm hole"."""
    line = _one_line(text)
    if line is None or _SEQUENCE_WORD.search(line):
        return None
    t = line.translate(_AR_NUM).lower()
    printing = re.search(r"\bslic(?:e|ing|ed)\b|\b3d[\s-]?print|\bg-?code\b.*\bprint|طباعة|اطبع", t)
    milling = re.search(r"\btool\s?paths?\b|\bmill(?:ing|ed)?\b|\bcnc\b|مسارات?\s+الأداة|تفريز", t)
    if bool(printing) == bool(milling):
        return None
    size = re.search(
        _NUM + r"\s*(?:mm)?\s*[x×*]\s*" + _NUM + r"\s*(?:mm)?\s*[x×*]\s*" + _NUM + r"\s*(?:mm|مم)",
        t,
    )
    if size is None:
        return None
    x, y, z = (float(size[i]) for i in (1, 2, 3))
    left = t.replace(size[0], " ", 1)
    count = {
        "a": 1,
        "one": 1,
        "two": 2,
        "four": 4,
        "1": 1,
        "2": 2,
        "4": 4,
        "ثقبين": 2,
        "أربعة": 4,
        "اربعة": 4,
    }
    hole = re.search(
        r"\b(a|one|two|four|1|2|4)\s+(?=[^,]*\bholes?\b)(?:holes?\s+of\s+)?" + _NUM
        + r"\s*mm(?:\s+(?:corner\s+)?holes?)?", left,
    ) or re.search(
        r"(?:(أربعة|اربعة|4|2)\s+)?(?:ثقوب|ثقب|قطر|(?=ثقبين))(?:(ثقبين))?\s+(?:قطرها\s+|قطره\s+|بقطر\s+)?"
        + _NUM + r"\s*مم", left)  # fmt: skip
    features: list[dict[str, Any]] = [{"op": "box", "x": x, "y": y, "z": z}]
    if hole:
        many = [str(x) for x in hole.groups()[:-1] if x]
        n, d = count.get(many[0] if many else "", 1), float(hole.groups()[-1])
        left = left.replace(hole[0], " ", 1)
        a, b = x / 2 - max(1.5 * d, 5), y / 2 - max(1.5 * d, 5)
        spots = {1: [[0, 0]], 2: [[-a, 0], [a, 0]], 4: [[i, j] for i in (-a, a) for j in (-b, b)]}
        if d >= 0.9 * min(x, y) or (n > 1 and a <= d / 2) or (n == 4 and b <= d / 2):
            return None
        features.append({"op": "hole", "diameter": d, "points": spots[n]})
    plastic = re.search(_PLASTIC, left)
    metal = next((k for rule, k in _METALS if re.search(rule, left)), None)
    left = re.sub(_PLASTIC, " ", left)
    for rule, _ in _METALS:
        left = re.sub(rule, " ", left)
    left = re.sub(r"\b3d\b", " ", left)
    if re.search(r"\d", left) or set(re.findall(r"[^\W\d_]+", left)) - set(_WORKSHOP_WORDS.split()):
        return None
    if (
        (printing and metal)
        or (milling and plastic)
        or not (max(x, y, z) <= 600 and min(x, y, z) > 0)
    ):
        return None
    part: dict[str, Any] = {"name": "plate", "features": features}
    if printing:
        args: dict[str, Any] = {"part": part}
        if plastic:
            args["plastic"] = plastic[0].upper()
        return EngineIntent(
            "forge.slice", args, "PrusaSlicer, checked against the solid",
            {"en": "Layers for a filament printer", "ar": "شرائح للطباعة ثلاثية الأبعاد"},
        )  # fmt: skip
    part["material"] = metal or "al6061-t6"
    return EngineIntent(
        "forge.mill", {"part": part}, "milling paths, checked by simulation",
        {"en": "Tool paths for a three-axis mill", "ar": "مسارات أداة لمفرزة ثلاثية المحاور"},
    )  # fmt: skip


_CIRCUIT_LINE = re.compile(r"^[RCLVIDQMSU][A-Za-z_]{0,8}\d[A-Za-z0-9_]{0,3}\s+\S+\s+\S+")
_CIRCUIT_WORDS = """a an the this that of for with to and me please can you simulate simulation run
    analyse analyze calculate check circuit frequency response in over time dc board pcb make lay
    out layout design create gerber files schematic
    حاكي حاك احسب افحص هذه هذا الدائرة دائرة التالية استجابة التردد ارسم صمم لوحة إلكترونية
    الكترونية مطبوعة لهذه"""
_FILTER_WORDS = """a an the of for with to and me please can you simulate design calculate make show
    rc low pass filter cut off cutoff corner frequency at first order simple khz hz
    مرشح مرر ترددات منخفضة تمرير منخفض تردد قطع عند صمم احسب كيلوهرتز هرتز"""
_FIRMWARE_WORDS = """a an the of for with to and that which me please can you write make create
    generate firmware program code controller speed motor hold holds holding keep keeps at rpm pid
    microcontroller arduino atmega in c constant
    اكتب برنامج متحكم للتحكم التحكم في سرعة محرك المحرك بسرعة عند دورة الدقيقة دقيقة ثابتة"""


def _known(left: str, words: str) -> bool:
    return not re.search(r"\d", left) and not set(re.findall(r"[^\W\d_]+", left)) - set(
        words.split()
    )


def _electronics(text: str) -> EngineIntent | None:
    """A circuit as text ("Simulate this circuit: V1 in 0 12; R1 in out 1k; …"), "RC low-pass filter
    at 1 kHz", "firmware that holds a motor at 1500 rpm"."""
    from vector.electronics.circuit import CircuitError, parse

    if len(text) > 7000:
        return None
    parts: list[str] = []
    rest: list[str] = []
    for piece in re.split(r"[\n;]|(?<=[^\d\s]):(?=\s)", text.strip()):
        line = piece.strip().rstrip(".")
        (parts if _CIRCUIT_LINE.match(line) else rest).append(line)
    if len(parts) >= 2:
        said = " ".join(rest).lower()
        try:
            parse("\n".join(parts))
        except CircuitError:
            return None
        if not _known(said, _CIRCUIT_WORDS):
            return None
        args: dict[str, Any] = {"circuit": "\n".join(parts)}
        if re.search(r"\bboard\b|\bpcb\b|\bgerber\b|لوحة", said):
            return EngineIntent(
                "forge.board", args, "ngspice and VECTOR's board layout",
                {"en": "Circuit board", "ar": "لوحة إلكترونية"},
            )  # fmt: skip
        if re.search(r"frequency|التردد", said):
            args["analysis"] = "frequency"
        elif re.search(r"\bdc\b", said):
            args["analysis"] = "dc"
        return EngineIntent("forge.circuit", args, "ngspice",
                            {"en": "Circuit simulation", "ar": "محاكاة دائرة"})  # fmt: skip
    line = _one_line(text)
    if line is None or _SEQUENCE_WORD.search(line):
        return None
    t = line.translate(_AR_NUM).lower()
    if re.search(r"\blow[\s-]?pass\b|مرشح.*منخفض", t):
        m = re.search(_NUM + r"\s*(khz|hz|كيلوهرتز|هرتز)(?!\w)", t)
        if m is None or not _known(t.replace(m[0], " ", 1), _FILTER_WORDS):
            return None
        hz = float(m[1]) * (1000 if m[2] in ("khz", "كيلوهرتز") else 1)
        if not 1 <= hz <= 1e6:
            return None
        # a resistor between 1 and 10 kΩ, the capacitor a power of ten
        farad = 10.0 ** math.floor(math.log10(1 / (2 * math.pi * 1000 * hz)))
        ohm = 1 / (2 * math.pi * hz * farad)
        deck = f"V1 in 0 0\nR1 in out {ohm:.4g}\nC1 out 0 {farad * 1e9:.4g}n"
        return EngineIntent(
            "forge.circuit",
            {"circuit": deck, "analysis": "frequency", "low_hz": hz / 100, "high_hz": hz * 100},
            "ngspice", {"en": "RC low-pass filter", "ar": "مرشح تمرير منخفض"},
        )  # fmt: skip
    if re.search(r"\bfirmware\b|\b(?:program|code)\b.*\bcontroller\b|برنامج.*(?:متحكم|تحكم)", t):
        m = re.search(_NUM + r"\s*(?:rpm|دورة)(?!\w)", t)
        if m is None or not _known(t.replace(m[0], " ", 1), _FIRMWARE_WORDS):
            return None
        rpm = float(m[1])
        if not 100 <= rpm <= 20_000:
            return None
        # the sensor gives 2 V at the target, the motor reaches twice the target at full output
        gain = rpm / 50
        return EngineIntent(
            "forge.firmware",
            {"target": rpm, "per_volt": rpm / 1.5, "gain": gain, "push": -rpm / 5,
             "kp": 0.9 / gain, "ki": 12 / gain},
            "avr-gcc and simavr",
            {"en": "Firmware for a speed controller", "ar": "برنامج متحكم سرعة"},
        )  # fmt: skip
    return None


_LINK_WORDS = """a an the of for with to and over at per is it can does do i me please check test
    simulate calculate telemetry data link serial cable line uart radio channels channel values
    sensors sensor signals times second baud hz khz ms frames rate loss lost packets packet carry
    send enough fast % delay
    هل وصلة بيانات قياس عن بعد قنوات قناة مرة في الثانية بسرعة باود احسب افحص محاكاة حاك هرتز"""


def _telemetry(text: str) -> EngineIntent | None:
    """ "Telemetry of 8 channels at 100 Hz over 115200 baud"; "radio telemetry of 6 channels at
    50 Hz with 3 % loss"."""
    line = _one_line(text)
    if line is None or _SEQUENCE_WORD.search(line):
        return None
    t = line.translate(_AR_NUM).lower()
    chans = re.search(r"(\d{1,2})\s*(?:channels?|values|sensors|signals|قنوات|قناة)(?!\w)", t)
    rate = re.search(_NUM + r"\s*(?:hz|times (?:a|per) second|هرتز|مرة في الثانية)(?!\w)", t)
    if chans is None or rate is None:
        return None
    baud = re.search(r"(\d{3,8})\s*(?:baud|باود)(?!\w)", t)
    radio = re.search(r"\bradio\b", t)
    if not (baud or radio) or (baud and radio):
        return None
    args: dict[str, Any] = {"channels": int(chans[1]), "rate_hz": float(rate[1])}
    left = t.replace(chans[0], " ", 1).replace(rate[0], " ", 1)
    if baud:
        args["baud"] = int(baud[1])
        left = left.replace(baud[0], " ", 1)
    else:
        args["kind"] = "radio"
    for key, pat in (("loss", _NUM + r"\s*%\s*(?:loss|lost|of (?:the )?packets lost)?"),
                     ("delay_ms", _NUM + r"\s*ms(?: delay)?")):  # fmt: skip
        m = re.search(pat, left)
        if m and (key != "loss" or radio):
            args[key] = float(m[1]) / 100 if key == "loss" else float(m[1])
            left = left.replace(m[0], " ", 1)
    ok = 1 <= args["channels"] <= 32 and 0.4 <= args["rate_hz"] <= 1000
    ok = ok and 300 <= args.get("baud", 300) <= 12_000_000 and args.get("loss", 0) <= 0.9
    if not ok or args.get("delay_ms", 0) > 5000 or not _known(left, _LINK_WORDS):
        return None
    return EngineIntent("telemetry.link", args, "VECTOR's link model",
                        {"en": "Telemetry link", "ar": "وصلة قياس عن بعد"})  # fmt: skip


def _machine(text: str) -> EngineIntent | None:
    """ "Design a small robot arm with 450 mm reach for 1 kg"; "battery for 60 W at 24 V for 3
    hours"; "stopping distance from 1.5 m/s with 4 m/s²"; "FMEA of a motor, gearbox and brake"."""
    line = _one_line(text)
    if line is None or _SEQUENCE_WORD.search(line):
        return None
    t = line.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩−٫", "0123456789-.")).lower()
    t = re.sub("[\u064b-\u0652]", "", t)  # Arabic vowel marks
    t = re.sub(r"نصف\s+متر", "500 مم", t)
    used: list[str] = []

    def number(unit: str, times: float = 1.0) -> float | None:
        m = re.search(_NUM + r"[\s-]*(?:" + unit + r")(?!\w|/|²|\s*/)", t)
        if m is None:
            return None
        used.append(m[0])
        return float(m[1]) * times

    def rest() -> str:
        out = t
        for x in used:
            out = out.replace(x, " ", 1)
        return out

    args: dict[str, Any] = {}
    if re.search(
        r"\b(?:design|make|build|create|plan|develop)\b|\b(?:need|want)\s+an?\b|صمم|تصميم", t
    ) and re.search(r"\brobot(?:ic)?\s+arm\b|\bmanipulator\b|ذراعا?\s+(?:ال)?(?:روبوت|آلية)", t):
        if _NOT.search(t) or _ARM_OTHER.search(t):
            return None  # "make a robot arm move", "a robot arm weighing 2 kg"
        read = re.search(_ARM_READ, t)
        if read:
            used.append(read[0])
        sag = re.search(_ARM_SAG, t)
        if sag:
            used.append(sag[0])
            t = t.replace(sag[0], " ", 1)  # its millimetres are no reach
            used.pop()
        kg = number("kg|kgs|kilograms?|kilos?|كغ|كغم|كجم|كيلوغرام|كيلوجرام|كيلو") or number(
            "g|grams?|غرام|جرام", 1e-3
        )
        reach = (number("mm|مم|ملم") or number("cm|سم", 10)
                 or number("m|metres?|meters?|متر", 1000))  # fmt: skip
        if kg is None and reach is None:
            return None
        if (kg is not None and not 0.1 <= kg <= 5) or (
            reach is not None and not 300 <= reach <= 900
        ):
            return None  # other sizes and kinds: the Core answers, or plans with the other tools
        if kg is not None:
            args["payload_kg"] = kg
        if sag:
            args["sag_mm"] = float(sag[1] or sag[2] or sag[3])
            if not 0.1 <= args["sag_mm"] <= 20:
                return None
        if read:
            args["literature"] = True
        if reach is not None:
            args["reach_mm"] = reach
        quick = re.search(
            r"(?:quarter\s+turn|moves?)\s+(?:in|within)\s+" + _NUM + r"\s*(?:s|seconds?)\b", t
        )
        if quick:
            used.append(quick[0])
            args["move_s"] = float(quick[1])
            if not 0.4 <= args["move_s"] <= 5:
                return None
        hours = number("h|hours?|ساعات|ساعة")
        if hours is not None:
            if not 0.1 <= hours <= 24:
                return None
            args["hours"] = hours
        left = rest()
        if re.search(r"\d", left) or set(re.findall(r"[^\W\d_]+", left)) - set(_ARM_WORDS.split()):
            return None
        return EngineIntent(
            "machine.arm", args, "robot arm design (CAD, finite elements, MuJoCo, system models)",
            {"en": "Designing a robot arm in one go: material, drives, strength, motion, "
             "controller, battery, heat, failures, drawings, parts and report (about a minute)",
             "ar": "تصميم ذراع روبوت كاملة: المادة والمحركات والمتانة والحركة والمتحكم والبطارية "
             "والحرارة والأعطال والرسومات والقطع والتقرير (نحو دقيقة)"},
        )  # fmt: skip
    m = re.search(r"\bstop(?:ping)?\s+(?:distance|way|time)\b|مسافة\s+(?:التوقف|الكبح)", t)
    if m:
        used.append(m[0])
        brake = number(r"m/s\s?(?:²|\^2|2)|م/ث\s?(?:²|2)|م/ث²")
        speed = number(r"m/s|م/ث")
        words = set(re.findall(r"[^\W\d_]+", rest())) - set(_STOP_WORDS.split())
        if speed is None or brake is None or words or re.search(r"\d", rest()):
            return None
        if not (0 < speed <= 1e4 and 1e-3 <= brake <= 1e5):
            return None
        return EngineIntent(
            "system.stop", {"speed": speed, "brake": brake}, "machine system models",
            {"en": "Stopping way", "ar": "مسافة التوقف"},
        )  # fmt: skip
    if re.fullmatch(_PID_MOTOR, t.strip(" .?!؟")):
        return EngineIntent(
            "system.control", {"plant": "motor_speed", "crossover_hz": 10.0},
            "machine system models",
            {"en": "PID loop for the speed of a small motor (example values; give yours in the "
             "machine lab)",
             "ar": "حلقة PID لسرعة محرك صغير (قيم مثال؛ أدخل قيمك في مختبر الآلات)"},
        )  # fmt: skip
    if re.search(r"\bfmea\b|\bfailure\s+modes?\b|أنماط\s+(?:العطل|الفشل|الأعطال)", t):
        kinds = [(r"motors?|محرك", "motor"), (r"gearbox(?:es)?|gears?|علبة\s+تروس|تروس", "gearbox"),
                 (r"brakes?|مكبح|فرامل", "brake"), (r"bearings?|محمل", "bearing"),
                 (r"battery|batteries|بطارية", "battery"), (r"wiring|cables?|أسلاك", "wiring"),
                 (r"controllers?|متحكم", "controller"),
                 (r"sensors?|encoders?|حساس|مستشعر", "sensor"),
                 (r"grippers?|قابض", "gripper"), (r"software|برمجيات", "software"),
                 (r"frame|structure|هيكل", "structure")]  # fmt: skip
        found = [
            k for p, k in kinds if re.search(r"(?<!\w)و?(?:لل|بال|ال|[لب])?(?:" + p + r")(?!\w)", t)
        ]
        left = t
        for p, _ in kinds:
            left = re.sub(r"(?<!\w)و?(?:لل|بال|ال|[لب])?(?:" + p + r")(?!\w)", " ", left)
        left = re.sub(r"\bfailure\s+modes?\b", " ", left)
        words = set(re.findall(r"[^\W\d_]+", left)) - set(_FAILURE_WORDS.split())
        if not found or words or re.search(r"\d", t):  # what it does not know, the Core answers
            return None
        return EngineIntent(
            "system.failures", {"parts": "; ".join(f"{k}, {k}" for k in found)},
            "machine system models",
            {"en": "Failure modes and effects", "ar": "أنماط العطل وآثارها"},
        )  # fmt: skip
    if re.search(r"\bbattery\b|بطارية", t):
        watt, volt = number("w|watts?|واط"), number("v|volts?|فولت")
        hours = number("h|hours?|ساعات|ساعة") or number("min|minutes?|دقيقة|دقائق", 1 / 60)
        words = set(re.findall(r"[^\W\d_]+", rest())) - set(_BATTERY_WORDS.split())
        if watt is None or volt is None or hours is None or words or re.search(r"\d", rest()):
            return None
        if not (0 < watt <= 1e5 and 1 <= volt <= 1000 and 0.01 <= hours <= 2000):
            return None
        return EngineIntent(
            "system.power", {"loads": f"load, {watt:g}", "volts": volt, "hours": hours},
            "machine system models",
            {"en": "Battery, wire and fuse", "ar": "البطارية والسلك والمصهر"},
        )  # fmt: skip
    return None


_AR_NUM = str.maketrans("٠١٢٣٤٥٦٧٨٩−٫", "0123456789-.")
_ASK_BENCH = re.compile(
    r"\b(?:run|show|start)\b.{0,20}\bbenchmarks?\b|"
    r"\bbenchmarks?\b.{0,30}\b(?:published|reference)\b|"
    r"\b(?:compare|check)\b.{0,30}\b(?:models|calculations|results)\b.{0,20}"
    r"\b(?:published|reference)\s+(?:values|results)\b|"
    r"(?:شغ[ّ]?ل|اعرض|نف[ّ]?ذ).{0,20}(?:الاختبارات|الحالات)\s+المرجعية|"
    r"قارن.{0,30}(?:القيم|النتائج)\s+المنشورة",
    re.I,
)
_ASK_FIELDS = re.compile(
    r"\b(?:what|which)\s+(?:scientific\s+|science\s+)?(?:fields|domains|sciences|disciplines)\b"
    r".{0,30}\b(?:cover|calculate|support|work)|"
    r"(?:ما|أي)\s+(?:هي\s+)?(?:المجالات|التخصصات|العلوم|مجالات|تخصصات).{0,30}(?:تغط|تحسب|تدعم|الحساب|حسابها)",
    re.I,
)
_RATE = re.compile(r"\bd([A-Za-z_]\w*)\s*/\s*dt\s*=|(?<![\w'])([A-Za-z_]\w*)'\s*=(?!=)")
_UNTIL = re.compile(
    r"^(?:until|up\s+to|to|for|over|from\s+t?\s*=?\s*0\s+to|حتى|لمدة|إلى)\s+(?:t\s*=\s*)?"
    r"(\d+(?:\.\d+)?(?:e[-+]?\d+)?)\s*(s|seconds?|sec|time\s+units|ms|milliseconds?|min|minutes?|"
    r"h|hours?|days?|ثانية|ثوان|دقيقة|دقائق|ساعة|ساعات|يوم|أيام)?$", re.I)  # fmt: skip
_TIME_UNITS = (("ms", r"ms|milli"), ("min", r"min|دق"), ("h", r"h|ساع"), ("day", r"day|يوم|أيام"))
_IN_SECONDS = {"ms": 1e-3, "min": 60.0, "h": 3600.0, "day": 86400.0}
_SI_CONSTANTS = ("g0", "c0", "kB", "h_planck", "sigma_sb", "G_newton", "q_e", "eps0", "mu0")
_LEAD = re.compile(
    r"^\s*(?:please\s+)?(?:simulate|solve|model|integrate|run|plot|حاكِ?|حل[ّ]?|ارسم|احسب)\b[^=:\n]*?:?"
    r"(?=\s*(?:\n|d?[A-Za-z_]\w*(?:\s*/\s*dt|\(0\)|')?\s*=))", re.I)  # fmt: skip


def _pieces(text: str) -> list[str]:
    """Split at new lines, semicolons and at commas outside brackets."""
    out, deep = [""], 0
    for ch in text:
        deep += (ch == "(") - (ch == ")")
        if ch in "\n;؛" or (ch in ",،" and deep == 0):
            out.append("")
        else:
            out[-1] += ch
    return [p.strip().rstrip(".؟?").strip() for p in out if p.strip(" .\t")]


def _lab(text: str) -> EngineIntent | None:
    """Rate equations written out ("dx/dt = -0.5*x, x(0) = 10, until t = 20"), the reference
    cases, and the question which fields are covered."""
    if len(text) < 200 and "=" not in text:
        for ask, tool, en, ar in (
            (_ASK_BENCH, "benchmarks", "Reference cases", "الحالات المرجعية"),
            (_ASK_FIELDS, "fields", "Fields covered", "المجالات المغطاة"),
        ):
            if ask.search(text):
                return EngineIntent(f"lab.{tool}", {}, "virtual laboratory", {"en": en, "ar": ar})
    if len(text) > 4000 or not _RATE.search(text):
        return None
    lines, end, unit = [], None, ""
    text = _LEAD.sub("", text.translate(_AR_NUM), count=1)
    # "T(0) = 90 for 5 minutes": the time starts a piece of its own
    text = re.sub(
        r"\s+(?=(?:for|until|over|up\s+to|حتى|لمدة)\s+(?:t\s*=\s*)?\d)", ";", text, flags=re.I
    )
    for piece in _pieces(text):
        stop = _UNTIL.match(re.sub(r"^and\s+|^و\s*", "", piece, flags=re.I))
        if stop and end is None:
            end, unit = float(stop[1]), (stop[2] or "").lower()
        elif _equation(piece):
            lines.append(piece)
        else:
            return None
    started = {m[1] for x in lines if (m := re.match(r"([A-Za-z_]\w*)\s*\(", x))}
    if {m[1] or m[2] for x in lines if (m := _RATE.match(x))} - started or end == 0:
        return None  # a start value is missing: nothing is guessed
    args: dict[str, Any] = {"model": "\n".join(lines)}
    en, ar = "Model (equations)", "نموذج المعادلات"
    if end is not None:
        args["end"] = end
        kind = next((k for k, rule in _TIME_UNITS if re.match(rule, unit)), None) if unit else None
        if kind and any(
            re.search(rf"\b{k}\b", text) and not any(re.match(rf"{k}\b", x) for x in lines)
            for k in _SI_CONSTANTS
        ):
            args["end"] = end * _IN_SECONDS[kind]  # g0 and the like are written in seconds
            en, ar = f"{en}, t in seconds", f"{ar}، الزمن بالثواني"
        elif kind:  # rates per minute or per second? The tool answers both ways
            args["unit"] = kind
    return EngineIntent("lab.model", args, "virtual laboratory", {"en": en, "ar": ar})


_TASK = r"(?:the\s+)?(?:task\s+|المهمة\s+|مهمة\s+)?(T\d{1,4})"
_IN_PROJECT = r"(?:\s+(?:in|of|to)\s+(?:the\s+)?project\s+(?P<p>[^:]{1,120}?)|\s+(?:في|إلى)\s+(?:ال)?مشروع\s+(?P<q>[^:]{1,120}?))?"  # noqa: E501
_STATES = (
    ("done", r"done|finished|completed?|ready|تمت|انتهت|منجزة|مكتملة"),
    ("doing", r"started|running|in progress|بدأت|جارية"),
    ("blocked", r"blocked|stuck|متوقفة|معطلة"),
    ("dropped", r"dropped|cancell?ed|not needed|ملغاة"),
)
_PROJECT_STATE = re.compile(
    rf"^(?:please\s+)?(?:mark\s+|set\s+)?{_TASK}\s+(?:is\s+|as\s+|to\s+|has\s+|now\s+)*"
    rf"(?P<s>{'|'.join(p for _, p in _STATES)}){_IN_PROJECT}"
    r"(?:\s*(?:,|because|since|:|لأن|بسبب)\s*(?P<why>.{3,500}))?$", re.I)  # fmt: skip
_PROJECT_BOARD = re.compile(
    r"^(?:(?:please\s+)?(?:show|open|what\s+is|what's|give\s+me|how\s+is|where\s+is)\s+(?:me\s+)?)?"
    r"(?:the\s+)?(?:(?:project\s+(?:board|status|forecast|plan))(?:\s+(?:of|for)\s+(?P<p>.{1,120}))?"
    r"|(?:status|board|forecast|plan|next(?:\s+(?:task|tasks|step|steps))?)\s+(?:of|in|for)\s+"
    r"(?:the\s+)?project(?:\s+(?P<q>.{1,120}))?|my\s+projects)$"
    r"|^(?:اعرض\s+)?(?:لوحة|حالة|توقعات)\s+(?:ال)?مشروع(?:\s+(?P<r>.{1,120}))?$", re.I)  # fmt: skip
_PROJECT_NEW = re.compile(
    r"^(?:please\s+)?(?:create|open|start|begin)\s+(?:a\s+)?(?:new\s+)?project\s+"
    r"(?:called|named)\s+(?P<p>[^\n:]{1,200}?)\s*(?::\s*(?P<l>.+))?$"
    r"|^(?:أنشئ|افتح|ابدأ)\s+مشروع(?:ا|اً)?\s+(?:جديد(?:ا|اً)?\s+)?(?:باسم|اسمه)\s+"
    r"(?P<q>[^\n:]{1,200}?)\s*(?::\s*(?P<m>.+))?$", re.I | re.S)  # fmt: skip
_PROJECT_DECIDE = re.compile(
    r"^(?:decision|decided|we\s+decided|record\s+(?:the|a)\s+decision)\s+(?:in|for)\s+(?:the\s+)?"
    r"project\s+(?P<p>[^:\n]{1,120}):\s*(?P<w>.{3,900}?)\s*,?\s+(?:because|since)\s+(?P<y>.{3,900})$"
    r"|^قرار\s+في\s+(?:ال)?مشروع(?:\s+(?P<q>[^:\n]{1,120}))?\s*:\s*(?P<v>.{3,900}?)\s*،?\s+"
    r"(?:لأن(?:ه|ها|هم|هما)?|بسبب)\s+(?P<z>.{3,900})$", re.I | re.S)  # fmt: skip
_PROJECT_ADD = re.compile(
    r"^(?:please\s+)?add\s+(?:a\s+|the\s+)?task\s+[\"“']?(?P<t>[^\"”\n]{2,200}?)[\"”']?"
    r"(?:,?\s+(?:taking|for|of|\()\s*(?P<d>\d+(?:\.\d+)?)\s*(?:working\s+)?days?\)?)?"
    r"(?:,?\s+after\s+(?P<n>T\d{1,4}(?:\s*(?:,|and)\s*T\d{1,4})*))?"
    r"\s+to\s+(?:the\s+)?project(?:\s+(?P<p>.{1,120}))?$", re.I)  # fmt: skip


_PROJECT_ASK = re.compile(
    r"^when\s+(?:will|does|is)\s+(?:the\s+|my\s+)?project(?:\s+(?P<p>.{1,120}?))?\s+(?:be\s+|going\s+to\s+"
    r"be\s+)?(?:finished|done|ready|complete|finish|end)$"
    r"|^what\s+(?:is|are)\s+(?:blocked|next|the\s+next\s+(?:task|step)s?|late|open)\s+(?:in|for|of)\s+"
    r"(?:the\s+|my\s+)?project(?:\s+(?P<q>.{1,120}))?$"
    r"|^متى\s+(?:ينتهي|سينتهي|يكتمل)\s+(?:ال)?مشروع(?:\s+(?P<r>.{1,120}))?$"
    r"|^ما\s+(?:هي\s+)?(?:المهمة|الخطوة)\s+(?:التالية|القادمة)(?:\s+في\s+(?:ال)?مشروع(?:\s+"
    r"(?P<s>.{1,120}))?)?$", re.I)  # fmt: skip
_AR_DAYS = {"يوم": 1.0, "يومين": 2.0, "أسبوع": 5.0, "أسبوعين": 10.0}
_PROJECT_ADD_AR = re.compile(
    r"^أضف\s+مهمة\s+[\"“«]?(?P<t>[^\"”»\n]{2,200}?)[\"”»]?"
    r"(?:\s+(?:لمدة|مدتها)\s+(?P<d>يومين|يوم|أسبوعين|أسبوع|(?P<k>\d+(?:\.\d+)?)\s*(?:أيام|يوما|يومًا|يوم)))?"
    r"(?:\s+بعد\s+(?P<n>T\d{1,4}(?:\s*(?:,|،|و)\s*T\d{1,4})*))?"
    r"(?:\s+(?:إلى|في)\s+(?:ال)?مشروع(?:\s+(?P<p>.{1,120}))?)?$", re.I)  # fmt: skip


#: "when is the project meeting done?", "when does the tax bill end?": no project of the owner
_NOT_BOARD = re.compile(
    r"^when\s+(?:will|does|is)\s+(?:the\s+|my\s+)?project\s+(?:meeting|call|review|manager|budget|"
    r"presentation|funding)\b|^متى\s+\S+\s+مشروع\s+(?:قانون|قرار)\b", re.I)  # fmt: skip


def _project(text: str) -> EngineIntent | None:
    """ "Project status of Pump test"; "T12 is done"; "decision in project Pump test: ... because
    ..."; "create a project called Pump test: task | 3 | #1". Tasks are named by their id."""
    s = text.translate(_AR_NUM).strip().rstrip(".!؟?").strip()
    if not s or len(s) > 8000 or _NOT_BOARD.match(s):
        return None

    def made(tool: str, args: dict[str, Any], en: str, ar: str) -> EngineIntent:
        args = {k: v for k, v in args.items() if v}
        return EngineIntent(f"project.{tool}", args, "long projects", {"en": en, "ar": ar})

    def first(m: re.Match[str], *names: str) -> str:
        got = m.groupdict()
        return next((got[n].strip(" \"“”'") for n in names if got.get(n)), "")

    if m := _PROJECT_NEW.match(s):
        return made("edit", {"action": "create", "name": first(m, "p", "q"),
                             "lines": first(m, "l", "m")}, "New project", "مشروع جديد")  # fmt: skip
    if m := _PROJECT_DECIDE.match(s):
        return made("edit", {"action": "decide", "project": first(m, "p", "q"),
                             "what": first(m, "w", "v"), "why": first(m, "y", "z")},
                    "Decision kept", "حفظ القرار")  # fmt: skip
    if "\n" in s or _SEQUENCE_WORD.search(s):
        return None
    if m := _PROJECT_STATE.match(s):
        state = next(k for k, p in _STATES if re.fullmatch(p, m["s"], re.I))
        return made("edit", {"action": "state", "task": m[1].upper(), "status": state,
                             "project": first(m, "p", "q"), "why": (m["why"] or "").strip()},
                    f"{m[1].upper()}: {state}", f"تحديث {m[1].upper()}")  # fmt: skip
    if m := _PROJECT_ADD.match(s):
        task = {"title": m["t"].strip(), "needs": re.findall(r"T\d+", m["n"] or "", re.I)}
        if m["d"]:
            task["days"] = float(m["d"])
        return made("edit", {"action": "add", "project": first(m, "p"), "tasks": [task]},
                    "New task", "مهمة جديدة")  # fmt: skip
    if re.fullmatch(r"(?:show|open|load)\s+(?:me\s+)?(?:the\s+|an?\s+)?(?:example|demo)\s+project|"
                    r"(?:اعرض|افتح)\s+المشروع\s+(?:المثال|التجريبي)", s, re.I):  # fmt: skip
        return made("edit", {"action": "example"}, "Example project", "مشروع مثال")
    if m := _PROJECT_ADD_AR.match(s):
        task = {"title": m["t"].strip(), "needs": re.findall(r"T\d+", m["n"] or "", re.I)}
        if m["d"]:
            task["days"] = float(_AR_DAYS.get(m["d"], m["k"] or 0) or 1)
        return made("edit", {"action": "add", "project": first(m, "p"), "tasks": [task]},
                    "New task", "مهمة جديدة")  # fmt: skip
    if m := _PROJECT_ASK.match(s) or _PROJECT_BOARD.match(s):
        return made(
            "board", {"project": first(m, "p", "q", "r", "s")}, "Project board", "لوحة المشروع"
        )
    return None


_PAPERS = (r"(?:(?:scientific|research|published|open[- ]access|peer[- ]reviewed|recent)\s+)*"
           r"(?:papers?|literature|studies|publications|articles)")  # fmt: skip
_RESEARCH_NEW = re.compile(
    r"^(?:please\s+)?(?:(?:do|start|run|make)\s+(?:a\s+|some\s+)?(?:deep\s+)?research|"
    r"(?:deep(?:ly)?\s+)?research)\s*(?::|on\b|about\b|into\b|(?=the\s+\w))\s*(?P<a>.{8,1500})$"
    rf"|^(?:please\s+)?(?:find|get|collect)\s+(?:me\s+)?(?:some\s+)?{_PAPERS}\s+(?:on|about|for)\s+"
    r"(?P<f>.{8,1500})$"
    r"|^(?:please\s+)?(?:do|make|write|start)\s+(?:a\s+)?literature\s+(?:review|search|survey)\s+(?:on|of|"
    r"about|for)\s+(?P<g>.{8,1500})$"
    rf"|^(?:please\s+)?(?:search|check|go\s+through)\s+(?:the\s+)?{_PAPERS}\s*(?::|for|on|about)\s+"
    r"(?P<b>.{8,1500})$"
    rf"|^what\s+(?:do|does)\s+(?:the\s+)?{_PAPERS}\s+(?:say|report|give|know|find)s?\s+"
    r"(?:about|on|for)\s+(?P<c>.{8,1500})$"
    r"|^(?:ابدأ\s+|أجر\s+|اعمل\s+)?(?:بحث(?:ا|اً)?\s+(?:علمي(?:ا|اً)?|معمق(?:ا|اً)?|عميق(?:ا|اً)?))\s*"
    r"(?::|عن|حول|في)\s*(?P<d>.{4,1500})$"
    r"|^ابحث\s+عن\s+(?:أوراق|أبحاث|دراسات|بحوث)(?:\s+علمية)?\s+(?:عن|حول|في)\s+(?P<h>.{4,1500})$"
    r"|^ابحث\s+في\s+(?:الأوراق|الأبحاث|الدراسات)(?:\s+العلمية)?\s*(?::|عن|حول)\s*(?P<e>.{4,1500})$",
    re.I | re.S)  # fmt: skip
_RESEARCH_ANSWER = re.compile(
    r"^(?:(?:please\s+)?(?:show|give|read|open)\s+(?:me\s+)?)?(?:the\s+)?research\s+(?:answer|result)s?"
    r"(?:\s+(?:on|for|about)\s+(?P<a>.{2,200}))?$"
    r"|^what\s+did\s+(?:the|my)\s+research\s+(?:find|say|give)(?:\s+(?:on|about)\s+(?P<b>.{2,200}))?$"
    r"|^(?:ما\s+(?:هي\s+)?|اعرض\s+)?نتيجة\s+البحث(?:\s+(?:عن|حول)\s+(?P<c>.{2,200}))?$",
    re.I)  # fmt: skip


#: the owner's own files, the news and places to go are not in the literature
_NOT_PAPERS = re.compile(
    r"\b(?:in|from)\s+(?:my|our|this|these|the)\s+(?:files?|folders?|documents?|notes?|"
    r"pdfs?|library)\b|"
    r"\b(?:i|we)\s+(?:\w+\s+)?(?:uploaded|attached|sent|wrote|saved)\b|"
    r"\bthe\s+(?:uploaded|attached)\s+(?:files?|documents?|pdfs?|papers?)\b|"
    r"\bmy\s+(?:neighbou?r|tax|bank|house|home|car|holiday|trip|order|invoice|company|family|cv)\b|"
    r"\b(?:the|latest)\s+(?:\w+\s+)?(?:news|weather)\b(?!\s+\w+(?:ing|s)\b)|\b(?:today|tonight|this\s+week)$|\bin\s+town\b|\bnear\s+me\b|"
    r"\bbest\s+(?:\w+\s+)?(?:restaurants?|hotels?|shops?|flights?|places?)\b|"
    r"ملفاتي|أرفقت|رفعته?|أخبار|مطعم|فندق", re.I)  # fmt: skip


def _research(text: str) -> EngineIntent | None:
    """ "Research: what is the fatigue strength of ...?"; "what do papers report on ..."; "what
    did the research find". Only an explicit wish for papers starts one."""
    s = text.strip()
    if m := _RESEARCH_ANSWER.match(s.rstrip(".!؟? ")):
        which = next((g for g in m.groups() if g), "").strip()
        return EngineIntent("research.answer", {"research": which} if which else {},
                            "deep research",
                            {"en": "Research answer", "ar": "نتيجة البحث"})  # fmt: skip
    if m := _RESEARCH_NEW.match(s):
        question = next(g for g in m.groups() if g).strip()
        if _NOT_PAPERS.search(question):
            return None
        return EngineIntent("research.start", {"question": question}, "deep research",
                            {"en": "Deep research", "ar": "بحث معمّق"})  # fmt: skip
    return None


RECOGNISERS: list[Callable[[str], EngineIntent | None]] = [
    _scientific,
    _plate,
    _machine,
    _workshop,
    _electronics,
    _telemetry,
    _forge,
    _dataset,
    _feasibility,
    _flight,
    _actuator,
    _robot,
    _sensor,
    _headset,
    _light,
    _protect,
    _testlab,
    _lab,
    _project,
    _research,
    _home,
]


def read_intent(text: str) -> EngineIntent | None:
    """The engine operation this message asks for, or None (then the Core answers normally)."""
    found = _recognise(text)
    if found is None and (again := to_standard(text)) != text:
        found = _recognise(again)
    return found


def _recognise(text: str) -> EngineIntent | None:
    for rec in RECOGNISERS:
        try:
            intent = rec(text)
        except (ArithmeticError, ValueError):  # odd numbers in a sentence: the Core answers
            continue
        if intent is not None:
            return intent
    return None


def _exact(v: Any) -> str | None:
    if isinstance(v, dict) and "exact" in v:
        return str(v["exact"] if v["exact"] is not None else v.get("numeric"))
    return None


def format_result(result: Any) -> str:
    """The engine's computed values as plain text (exact forms; nothing is re-derived here)."""
    if not isinstance(result, dict):
        return "" if result is None else str(result)
    sols = result.get("solutions")
    if isinstance(sols, list):
        parts = []
        for sol in sols:
            if isinstance(sol, dict):
                parts.append(", ".join(f"{k} = {_exact(v) or v}" for k, v in sol.items()))
        return "; ".join(parts) if parts else "no solution"
    lines = []
    for key, val in result.items():
        if (txt := _exact(val)) is not None:
            lines.append(f"{key} = {txt}")
    return "\n".join(lines)


def _home_text(out: dict[str, Any], lang: str) -> str:
    """A device command's outcome from the engine's own before/after states."""
    dev = out["device"]
    name = dev.get("name") or dev.get("id")
    before, after = out.get("before") or {}, out.get("after") or {}
    changed = {k: after[k] for k in after if before.get(k) != after.get(k)}
    state = ", ".join(f"{k} = {v}" for k, v in (changed or after).items()) or "no state reported"
    detail = str(out.get("verification_detail") or "")
    if detail:
        detail = f"read back: {detail}"
    notice = str(out.get("simulation_notice") or "")
    del lang  # the engine's own detail and notice are English; the state is language-neutral
    return "\n".join(x for x in (f"{name}: {state}", detail, notice) if x)


def reply(intent: EngineIntent, res: EngineResult, lang: str) -> str:
    """The user-facing text: what was done, the engine's own summary and its verification."""
    head = intent.summary.get(lang) or intent.summary["en"]
    out = res.output
    body = format_result(out.get("result")) or str(out.get("text") or "").strip()
    if lang == "ar" and isinstance(out.get("data"), dict) and out["data"].get("text_ar"):
        body = str(out["data"]["text_ar"])  # the tool said it in Arabic as well
    if not body and isinstance(out.get("device"), dict):
        body = _home_text(out, lang)
    ver = out.get("verification") or {}
    status = ver.get("status") if isinstance(ver, dict) else (ver if isinstance(ver, str) else None)
    if status is None and isinstance(out.get("verdict"), str):
        status = str(out["verdict"])
    if status and isinstance(ver, dict) and ver.get("summary"):
        status = f"{status} ({ver['summary']})"
    if lang == "ar":
        tail = f"التحقق: {status}" if status else ""
        engine = f"(المحرك: {intent.engine}، الأداة {intent.tool_id})"
    else:
        tail = f"Verification: {status}" if status else ""
        engine = f"(engine: {intent.engine}, tool {intent.tool_id})"
    return "\n\n".join(x for x in (f"{head} {engine}", body, tail) if x)
