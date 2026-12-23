"""Words that change the model open in the engineering studio, read by fixed rules.

"Change the upper arm length to 260 mm", "make the forearm 20 mm shorter", "add a NEMA 17
motor", "remove the motor": each becomes one ``forge.design`` build that starts from the
parameters and added parts of the model that is open. A request that names the detailed arm
works without an open studio too and starts from the default design.

A message is taken only when all of it is understood: after the names, values, verbs and small
words are taken out nothing may be left (:data:`_SMALL`). "Do not ..." changes nothing, and a
question never builds. Anything about another job (a stress
analysis, a path, a render) goes on to the other recognisers and the planner, which are told what
is open (:func:`context`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from vector.forge.added import MAX_ADDED
from vector.forge.designs.arm6 import PARAMS
from vector.forge.library import CATALOGUE, Component

DESIGN = "arm6"
MAX_TEXT = 400

NAMES_AR = {
    "upper_arm_length": "طول العضد",
    "forearm_length": "طول الساعد",
    "base_diameter": "قطر برج القاعدة",
    "arm_width": "سماكة العضد",
    "housing_fillet": "تدوير حواف الهيكل",
    "plate_size": "مقاس لوح القاعدة",
    "finish": "اللون",
}

# first match wins, so the longer phrases stand before the shorter ones they contain
_NAMES: list[tuple[str, str]] = [
    ("arm_width", r"(?:upper[\s-]?arm|arm)(?:'s)?\s+(?:thickness|width)|"
                  r"(?:thickness|width)\s+of\s+the\s+(?:upper\s+)?arm|(?:سماكة|عرض)\s+(?:العضد|الذراع)"),
    ("upper_arm_length", r"(?:length\s+of\s+the\s+)?upper[\s-]?arm(?:'s)?(?:\s+length)?|"
                         r"(?:طول\s+)?(?:العضد|الذراع\s+(?:العلوية|العلوي|العليا))"),
    ("forearm_length", r"(?:length\s+of\s+the\s+)?(?:forearm|fore[\s-]arm|lower\s+arm)(?:'s)?"
                       r"(?:\s+length)?|(?:طول\s+)?(?:الساعد|الذراع\s+(?:السفلية|السفلي|السفلى))"),
    ("plate_size", r"(?:size\s+of\s+the\s+)?base[\s-]?plate(?:\s+(?:size|width))?|"
                   r"(?:مقاس\s+|حجم\s+)?(?:لوح|لوحة|صفيحة)\s+القاعدة"),
    ("base_diameter", r"(?:diameter\s+of\s+the\s+)?base(?:\s+tower)?(?:\s+diameter)?|"
                      r"قطر\s+(?:برج\s+)?القاعدة"),
    ("housing_fillet", r"(?:housing\s+|edge\s+)?(?:fillets?|rounding)(?:\s+radius)?|"
                       r"(?:تدوير|نصف\s+قطر)\s+(?:حواف|الحواف)(?:\s+الهيكل)?"),
]  # fmt: skip
_NAME = re.compile("|".join(f"(?P<{n}>{p})" for n, p in _NAMES), re.I)
_WHITE = re.compile(r"\b(?:white|amber)\b|(?:أبيض|ابيض|الأبيض|كهرماني)", re.I)
_SILVER = re.compile(r"\b(?:silver|graphite|metallic)\b|(?:فضي|الفضي|جرافيت)", re.I)

_VALUE = re.compile(
    r"(?P<by>\bby\s+|بمقدار\s+|(?<!\w)بـ?\s?)?(?P<n>[-+]?(?:\d{1,3}(?:,\d{3})+|\d+(?:[.,]\d+)?))\s*"
    r"(?P<u>mm|millimet(?:er|re)s?|cm|centimet(?:er|re)s?|m|met(?:er|re)s?|in|inch(?:es)?|"
    r'"|%|percent|مم|ملم|مليمتر|ملي|سم|سنتيمتر|سنتمتر|متر|بوصة|بالمئة|بالمائة)?(?!\w)'
    r"(?:\s+(?P<rel>longer|wider|thicker|bigger|larger|more|taller|shorter|narrower|thinner|"
    r"smaller|less|أطول|اطول|أعرض|اعرض|أكبر|اكبر|أقصر|اقصر|أصغر|اصغر|أضيق|اضيق)\b)?",
    re.I,
)
_LESS = re.compile(r"short|narrow|thin|small|less|قصر|صغر|ضيق", re.I)
_GROW = re.compile(
    r"\b(?:increase|extend|stretch|lengthen|widen|enlarge|grow|raise|longer|wider|thicker|bigger|larger)"
    r"\b|(?:زد|زِد|زيادة|طوّل|كبّر|كبر|وسّع|أطول|اطول|أكبر|اكبر|أعرض|اعرض)(?!\w)",
    re.I,
)
_SHRINK = re.compile(
    r"\b(?:decrease|reduce|shorten|shrink|narrow|cut|trim|shorter|narrower|thinner|smaller)\b|"
    r"(?:قصّر|قصر|قلّل|قلل|صغّر|صغر|أقصر|اقصر|أصغر|اصغر|أنقص|انقص|أضيق|اضيق)(?!\w)",
    re.I,
)
_VERB = re.compile(
    r"\b(?:change|set|make|adjust|modify|resize|turn|paint|colou?r|use|give|put|with|open|build|"
    r"design|create|show|load|to|should\s+be|be)\b|=|(?:غيّر|غير|اجعل|إجعل|اضبط|عدّل|عدل|افتح|ابن|"
    r"صمّم|صمم|اعرض|أنشئ|لوّن|لون|بطول|إلى|الى|خلي|خلّي|أريد|اريد)",
    re.I,
)
_OPEN = re.compile(
    r"^(?:please\s+)?(?:open|show|load|build|start)\b.*\b(?:studio|design|model|arm)\b|"
    r"^(?:من فضلك\s+)?(?:افتح|اعرض|ابن)\s+",
    re.I,
)
# the one detailed design, by name
_ARM = re.compile(
    r"\b(?:detailed\s+(?:\w+\s+){0,2}(?:robot\s+)?arm|(?:6|six)[\s-]?(?:axis|dof)\s+(?:desktop\s+)?"
    r"(?:robot(?:ic)?\s+)?arm\s+(?:design|model)|arm6)\b|"
    r"\bdetailed\s+(?:6|six)[\s-]?(?:axis|dof)\b|(?:الذراع|ذراع)\s+(?:\S+\s+){0,3}(?:المفصّ?لة|التفصيلية)",
    re.I,
)
_STUDIO = re.compile(r"\b(?:engineering\s+)?studio\b|(?:الاستوديو|استوديو)", re.I)
_SIX = re.compile(
    r"\b(?:6|six)[\s-]?(?:axis|dof)\b|\brobot(?:ic)?\s+arm\b|\bsix\s+axes\b|سداسي|(?:ستة|6)\s+محاور",
    re.I,
)
# another job than changing the model, or another arm than this one
_OTHER = re.compile(
    r"\b(?:stress|fea|finite|simulat\w*|analy[sz]\w*|optimi[sz]\w*|render\w*|export\w*|print\w*|"
    r"slic\w+|path|trajector\w+|plan|reach\w*|workspace|kinematic\w*|torques?|cost|compare|price|"
    r"research|person|human|patient|man|woman|body|why|explain|calculate|compute|load|payload|"
    r"twin|gripper|cell|email|write|code|scara|puma|gantry)\b|"
    r"إجهاد|حلّ?ل|محاكاة|حاكِ|مسار|خطّ?ط|عزم|احسب|إنسان|شخص|لماذا|اشرح|قارن|صدّ?ر",
    re.I,
)
_ASK = re.compile(
    r"^(?:what|how|tell\s+me|is|are|does|do(?!\s+not\b)|did|should|would|will|if|why|which|when|suppose)\b(?!\s+you)|"
    r"^(?!(?:please\s+)?(?:can|could|would|will)\s+you\b).*[?؟]$|^(?:ما|كم|هل|ماذا|لماذا|لو|إذا|اذا)\s",
    re.I,
)
_NOT = re.compile(
    r"\b(?:do\s+not|don['’]?t|never|not|no|without|avoid|stop|cannot|can['’]?t|shouldn['’]?t|won['’]?t)\b|"
    r"(?<!\w)(?:لا|لن|لم|ليس|بدون|دون|تجنّ?ب)(?!\w)",
    re.I,
)
# "from 220 mm to 280 mm": the first number only says where it is now
_FROM = re.compile(
    r"(?:\bfrom|(?<!\w)من)\s+\d+(?:[.,]\d+)?\s*(?:mm|cm|m|in(?:ch(?:es)?)?|%|مم|ملم|سم|متر)?\s+"
    r"(?=(?:to|إلى|الى)\s)",
    re.I,
)
# words that carry no meaning of their own next to a name and a value
_WORDS = """
    a about adjust also an and arm at axis be bigger bit both build but by can change color
    colors colour colours could create cut decrease design desktop detailed dof each
    engineering enlarge exactly extend finish for give grow has have i in increase is it its
    just keep larger lengthen less let's lets like little load longer look make me model
    modify more my narrow narrower need new now of on open paint please put raise reduce
    resize robot robotic same set shorten shorter should show shrink slightly smaller so
    start stretch studio taller that the then thicker thinner this to trim turn us use value
    want we widen wider with would you
    أريد أصغر أضيق أطول أعرض أقصر أقل أكبر أكثر أن أنشئ أنقص إجعل إلى ابن اجعل اجعله اجعلها
    اريد استوديو اصغر اضبط اضيق اطول اعرض افتح اقصر اقل اكبر اكثر الآن الاستوديو الان
    التصميم الذراع الروبوت اللون النموذج الى ان انقص ب بطول بـ بمقدار تكون ثم خلي خلّي ذراع
    زد زيادة زِد صغر صغّر صمم صمّم طوّل عدل عدّل على غير غيّر فضلك في قصر قصّر قلل قليلا
    قليلًا قلّل كبر كبّر ل لون لوّن من هو هي و وسّع يكون
"""
_SMALL = frozenset(_WORDS.split())
_QUESTION = (
    r"\b(?:what|how|much|long|wide|thick|big|large|tell|current|currently)\b|ما|كم|هو|هي|يبلغ"
)
# a property of a part that this design does not offer
_PROPERTY = re.compile(
    r"\b(?:thickness|thick|height|high|tall|width|wide|depth|deep|mass|weight|heavy|angle|degrees?|"
    r"rotat\w+|material|alumini?um|steel|holes?|drill|bore|long|length|diameter|radius|size)\b|"
    r"سماكة|سمك|ارتفاع|عرض|عمق|كتلة|وزن|زاوية|درجة|دوّر|مادة|ألمنيوم|فولاذ|ثقب|ثقوب|طول|قطر",
    re.I,
)
_ADD = re.compile(
    r"^(?:please\s+)?(?:add|insert|place|attach|put)\s+(?:(?P<n>\d|one|two|three|four)\s+|"
    r"an?\s+|another\s+|the\s+)?(?P<what>.+?)$|"
    r"^(?:من فضلك\s+)?(?:أضف|اضف|ضع|أدخل|ادخل)\s+(?P<ar>.+?)$",
    re.I,
)
_REMOVE = re.compile(
    r"^(?:please\s+)?(?:remove|delete|take\s+(?:off|away|out))\s+(?P<all>all\s+|every\s+)?"
    r"(?:the\s+|an?\s+|my\s+)?(?P<what>.+?)$|"
    r"^(?:من فضلك\s+)?(?:احذف|أزل|ازل|امسح)\s+(?P<allar>كل\s+|جميع\s+)?(?P<ar>.+?)$",
    re.I,
)
_WHERE = re.compile(
    r"\s+(?:to|on|onto|in|into|from|next\s+to|beside)\s+(?:the\s+|my\s+|this\s+)?(?:open\s+)?"
    r"(?:base(?:\s+plate)?|upper\s+arm|forearm|wrist|model|design|arm|studio|assembly|robot|scene|ground|it|table)$|"
    r"\s+(?:إلى|الى|على|في|من|بجانب)\s+(?:النموذج|التصميم|الذراع|الاستوديو|الأرض)$",
    re.I,
)
_COUNT = {"one": 1, "two": 2, "three": 3, "four": 4}
_SCALE = {"c": 10.0, "س": 10.0, "i": 25.4, '"': 25.4, "ب": 25.4}


@dataclass(frozen=True)
class Edit:
    """What to do: build with ``arguments``, or (``arguments`` None) only say ``text``."""

    text: dict[str, str]
    arguments: dict[str, Any] | None = None


@dataclass(frozen=True)
class _Model:
    """The model that is open: every parameter and the added parts."""

    params: dict[str, float]
    added: list[dict[str, Any]] = field(default_factory=list)

    def edit(self, text: dict[str, str], **over: Any) -> Edit:
        return Edit(
            text,
            {
                "action": "build",
                "design": DESIGN,
                "params": over.get("params", self.params),
                "added": over.get("added", self.added),
                "quality": "draft",
            },
        )


def _model(studio: dict[str, Any] | None) -> _Model:
    given = (studio or {}).get("params") or {}
    params = {k: float(given.get(k, v[0])) for k, v in PARAMS.items()}
    return _Model(params, list((studio or {}).get("added") or []))


def context(studio: dict[str, Any] | None) -> str | None:
    """One line for the planner: what is open and how a tool call changes it."""
    if not studio or studio.get("design", DESIGN) != DESIGN:
        return None
    m = _model(studio)
    parts = ", ".join(f"{a.get('key')} ({a.get('component')})" for a in m.added) or "none"
    values = ", ".join(f"{k}={v:g}" for k, v in m.params.items())
    return (
        f"The engineering studio is open on the detailed 6-axis arm (forge.design, design "
        f"{DESIGN}). Its parameters now: {values}. Added parts: {parts}. To change it, call "
        "forge.design with action build and ALL these params, with the changed ones replaced."
    )


def _fmt(name: str, v: float) -> str:
    unit = PARAMS[name][3]
    return f"{round(v, 3):g}{' ' + unit if unit else ''}"


def _label(name: str) -> str:
    return PARAMS[name][4].split(" (")[0].split(":")[0]


def _range(name: str) -> str:
    lo, hi = PARAMS[name][1:3]
    return f"{lo:g}-{hi:g} {PARAMS[name][3]}"


def _absolute(v: float, unit: str) -> float:
    u = unit.lower()
    if (u.startswith("m") and not u.startswith(("mm", "mill"))) or u == "متر":
        return v * 1000.0
    return v * _SCALE.get(u[:1], 1.0)


def _finish_word(v: float) -> tuple[str, str]:
    return (
        ("white and amber", "أبيض وكهرماني") if v >= 0.5 else ("silver and graphite", "فضي وجرافيت")
    )


def _number(text: str) -> float:
    if re.fullmatch(r"[-+]?\d{1,3}(?:,\d{3})+", text):
        return float(text.replace(",", ""))
    return float(text.replace(",", "."))


def _changes(text: str, now: dict[str, float]) -> tuple[dict[str, float], list[str], str] | None:
    """The new values the text gives, the parameters it names without one, and what was not
    understood."""
    # the "6" of "6-axis" is no value, and neither is the old one in "from 220 to 280"
    text = _FROM.sub(" ", _SIX.sub(" ", _ARM.sub(" ", text)))
    found: list[tuple[str, re.Match[str]]] = []
    for m in _NAME.finditer(text):
        name = str(m.lastgroup)
        if name not in {n for n, _ in found}:
            found.append((name, m))
    out: dict[str, float] = {}
    missing: list[str] = []
    used = [m.span() for _, m in found]
    head = text[: found[0][1].start()] if found else ""
    fixed: set[str] = set()  # given as a value, not as a change
    done = 0
    for i, (name, m) in enumerate(found):
        end = found[i + 1][1].start() if i + 1 < len(found) else len(text)
        shift, val = m.end(), _VALUE.search(text[m.end() : end])
        if val is None and i == 0:
            shift, val = 0, _VALUE.search(head)
        if val is None:
            missing.append(name)
            continue
        at = shift + val.start(), shift + val.end()
        n, unit = _number(val["n"]), val["u"] or ""
        near = text[done : m.start()] + " " + text[m.end() : end]
        done = max(done, at[1])
        used.append(at)
        # "20 mm longer", "by 20 mm" and "increase ..." are changes; "to 260 mm" is a value
        to = re.search(r"(?:\bto|=|إلى|الى)\s*$", text[: at[0]], re.I)
        if not (_GROW.search(near) or _SHRINK.search(near)):
            near = head  # "increase the upper arm by 10 and the forearm by 5"
        less = bool(_LESS.search(val["rel"])) if val["rel"] else bool(_SHRINK.search(near))
        more = not less and bool(val["rel"] or _GROW.search(near))
        percent = unit in ("%", "percent", "بالمئة", "بالمائة")
        signed = val["n"][0] in "+-"
        if to or not (val["by"] or less or more or signed):
            out[name] = now[name] * n / 100.0 if percent else _absolute(n, unit)
            fixed.add(name)
        elif not (less or more or signed):
            missing.append(name)  # "by 20 mm", but which way?
        else:
            step = now[name] * n / 100.0 if percent else _absolute(n, unit)
            out[name] = now[name] + (-abs(step) if less else step)
    # "the upper arm and the forearm to 250 mm": one value for both
    if missing and len(fixed) == len(out) == 1 and found[-1][0] in fixed:
        out |= dict.fromkeys(missing, next(iter(out.values())))
        missing = []
    if (white := _WHITE.search(text)) or _SILVER.search(text):
        out["finish"] = 1.0 if white else 0.0
    if not (out or missing):
        return None
    rest = list(text)
    for a, b in used:
        rest[a:b] = " " * (b - a)
    left = _SILVER.sub(" ", _WHITE.sub(" ", _STUDIO.sub(" ", "".join(rest))))
    words = [
        w
        for w in re.findall(r"(?:[^\W_]|[\u064b-\u0652])+(?:['’][^\W_]+)?|[%°]", left)
        if not _small(w)
    ]
    if found and all(n.endswith("_length") for n, _ in found):
        words = [w for w in words if w.lower() not in ("long", "length", "طول")]
    return out, missing, " ".join(words)


def _small(word: str) -> bool:
    w = word.lower()
    return w in _SMALL or (w[0] in "وب" and w[1:] in _SMALL)


def _components(words: str) -> list[Component]:
    """Library parts whose id, name or family holds every word (plural and spacing ignored)."""
    text = re.sub(r"\b(nema|m|gt)\s+(\d)", r"\1\2", words.lower())
    toks = [
        t[:-1] if len(t) > 3 and t.endswith("s") else t
        for t in re.findall(r"[a-z0-9.]+", text)
        if t not in {"a", "an", "the", "part", "of", "size", "stepper", "component"}
    ]
    if not toks:
        return []
    hits = []
    for c in CATALOGUE.values():
        kind = "motor" if c.family in ("stepper", "bldc", "servo") else ""
        hay = f"{c.id} {c.name} {c.family} {kind}".lower()
        squeezed = re.sub(r"[\s_-]", "", hay)
        if all(t in hay or t in squeezed for t in toks):
            hits.append(c)
    exact = [c for c in hits if re.sub(r"[\s_-]", "", c.id) == "".join(toks)]
    return exact or hits


_AR_WORDS = {
    "محرك": "motor", "محركا": "motor", "محركًا": "motor", "المحرك": "motor", "سيرفو": "servo",
    "برغي": "screw", "برغيا": "screw", "برغيًا": "screw", "البرغي": "screw", "مسمار": "screw",
    "صامولة": "nut", "محمل": "bearing", "محملا": "bearing", "المحمل": "bearing", "نيما": "nema",
    "حساس": "sensor", "مستشعر": "sensor", "بطارية": "battery", "لوحة": "board",
    "ترس": "gear", "بكرة": "pulley", "المحركات": "motor", "محركات": "motor", "البراغي": "screw",
    "براغي": "screw", "المحامل": "bearing", "محامل": "bearing",
}  # fmt: skip


def _english(text: str) -> str:
    return " ".join(_AR_WORDS.get(w, w) for w in text.split())


def _key(cid: str, taken: set[str]) -> str:
    base = re.sub(r"[^a-z0-9_]", "_", cid)[:19]
    n = 1
    while f"{base}_{n}" in taken:
        n += 1
    return f"{base}_{n}"


def _names(rows: list[Component]) -> str:
    return ", ".join(c.name for c in rows[:6]) + (f" (+{len(rows) - 6})" if len(rows) > 6 else "")


def _add(text: str, m: _Model) -> Edit | None:
    hit = _ADD.match(text)
    if not hit:
        return None
    what = _WHERE.sub("", _english(hit["ar"] or hit["what"]))
    rows = _components(what)
    if not rows:
        return None
    # "a NEMA 17 motor" comes in three lengths: take one and name the others; "a bearing" is
    # too open to choose for the user
    sized = bool(re.search(r"\d", what)) and len({c.family for c in rows}) == 1
    if len(rows) > 1 and not sized:
        return Edit({
            "en": f"The library has {len(rows)} parts like that: {_names(rows)}. Which one?",
            "ar": f"في المكتبة {len(rows)} قطع مشابهة: {_names(rows)}. أيّها تريد؟",
        })  # fmt: skip
    part = rows[0]
    n = _COUNT.get((hit["n"] or "1").lower(), 0) or int(hit["n"] or 1)
    if len(m.added) + n > MAX_ADDED:
        return Edit({
            "en": f"The model already has {len(m.added)} added parts; {MAX_ADDED} is the limit.",
            "ar": f"في النموذج {len(m.added)} قطعة مضافة؛ الحد {MAX_ADDED}.",
        })  # fmt: skip
    added = list(m.added)
    for _ in range(max(1, n)):
        key = _key(part.id, {str(a.get("key")) for a in added})
        added.append({"key": key, "component": part.id, "length": None, "mate": None})
    more = _names(rows[1:])
    many = f"{n} × " if n > 1 else ""
    return m.edit(
        {
            "en": f"Adding {many}{part.name}, standing beside the arm. Drag the part from the "
            "library onto a face to mount it there"
            + (f". The library also has {more}" if more else ""),
            "ar": f"إضافة {many}{part.name} بجانب الذراع. اسحب القطعة من المكتبة إلى وجه لتثبيتها"
            + (f". في المكتبة أيضًا: {more}" if more else ""),
        },
        added=added,
    )


def _remove(text: str, m: _Model) -> Edit | None:
    hit = _REMOVE.match(text)
    if not hit:
        return None
    what = _WHERE.sub("", _english(hit["ar"] or hit["what"])).strip()
    every = bool(hit["all"] or hit["allar"] or re.search(r"\bparts$|القطع", what))
    ids = {c.id for c in _components(what)}
    generic = bool(re.fullmatch(r"(?:added\s+)?parts?|القطع(?:ة)?(?:\s+المضافة)?", what, re.I))
    if not ids and not generic and what not in {str(a.get("key")) for a in m.added}:
        return None
    gone = [a for a in m.added if generic or a.get("component") in ids or a.get("key") == what]
    if not gone:
        have = ", ".join(str(a.get("key")) for a in m.added)
        return Edit({
            "en": f"No such added part. Added parts now: {have or 'none'}. The arm's own parts "
            "belong to the design and cannot be removed.",
            "ar": f"لا توجد قطعة مضافة كهذه. القطع المضافة الآن: {have or 'لا شيء'}. "
            "قطع الذراع نفسها جزء من التصميم ولا تُحذف.",
        })  # fmt: skip
    if not every:
        gone = gone[-1:]  # "remove the motor" takes the last one added
    keys = {a.get("key") for a in gone}
    names = ", ".join(str(k) for k in sorted(map(str, keys)))
    return m.edit(
        {"en": f"Removing {names}", "ar": f"حذف {names}"},
        added=[a for a in m.added if a.get("key") not in keys],
    )


def read(text: str, studio: dict[str, Any] | None = None) -> Edit | None:
    """The change this message asks for, or None when it is about something else."""
    if len(text) > MAX_TEXT:
        return None
    line = " ".join(text.split()).strip(" .!")
    is_open = studio is not None and studio.get("design", DESIGN) == DESIGN
    named = bool(_ARM.search(line) or (_STUDIO.search(line) and _SIX.search(line)))
    if not (is_open or named) or _OTHER.search(line):
        return None
    m = _model(studio if is_open else None)
    question, no = bool(_ASK.search(line)), bool(_NOT.search(line))
    if is_open and not question and not no:
        moved = _add(line, m) or _remove(line, m)
        if moved is not None:
            return moved
    # words about parts never set a parameter: "put a 200 mm hole in the base plate"
    parts = is_open and bool(_ADD.match(line) or _REMOVE.match(line))
    got = _changes(line, m.params)
    if got is None:
        if named and not parts and _OPEN.search(line) and not no and not question:
            return m.edit({
                "en": "Building the detailed 6-axis arm for the engineering studio",
                "ar": "بناء الذراع المفصّلة سداسية المحاور لاستوديو الهندسة",
            })  # fmt: skip
        return None
    new, missing, rest = got
    if no:
        # "do not make the forearm longer": understood as far as it matters
        return Edit({
            "en": "Nothing was changed. The model stays as it is.",
            "ar": "لم يتغير شيء. النموذج باقٍ كما هو.",
        }) if not question else None  # fmt: skip
    if rest and is_open and not question and _PROPERTY.search(rest):
        have = ", ".join(_label(k) for k in PARAMS)
        return Edit({
            "en": f"Nothing was changed: this design has no setting for “{rest}” here. "
            f"What can be set: {have}. Joints are turned with the joint sliders.",
            "ar": f"لم يتغير شيء: لا يوجد في هذا التصميم إعداد لـ«{rest}» هنا. "
            f"ما يمكن ضبطه: {'، '.join(NAMES_AR[k] for k in PARAMS)}. "
            "تُدار المفاصل بمنزلقات المفاصل.",
        })  # fmt: skip
    if parts or (new and (question or rest or ("finish" in new and missing))):
        return None
    asks = question or _VERB.search(line) or _GROW.search(line) or _SHRINK.search(line)
    if not asks:
        return None
    if missing and not new:
        if rest and not question:
            return None
        if question and re.search(r"[^\W\d_]", re.sub(_QUESTION, " ", rest, flags=re.I)):
            return None
        name = missing[0]
        now = f"{_fmt(name, m.params[name])}"
        return Edit({
            "en": f"{_label(name)} is {now} now; it can be {_range(name)}."
            + ("" if question else " Which value do you want?"),
            "ar": f"{NAMES_AR[name]} الآن {now}؛ المدى الممكن {_range(name)}."
            + ("" if question else " ما القيمة التي تريدها؟"),
        })  # fmt: skip
    if missing:
        return Edit({
            "en": f"I read a value for {_label(next(iter(new)))} but none for "
            f"{_label(missing[0])}, so nothing was changed. Please give both.",
            "ar": f"وجدت قيمة لـ{NAMES_AR[next(iter(new))]} ولم أجد قيمة لـ{NAMES_AR[missing[0]]}، "
            "لذلك لم يتغير شيء. اذكر القيمتين.",
        })  # fmt: skip
    for name, v in new.items():
        lo, hi = PARAMS[name][1:3]
        if not lo <= v <= hi:
            return Edit({
                "en": f"{_label(name)} can be {_range(name)}; {_fmt(name, v)} is outside that, so "
                f"nothing was changed (it is {_fmt(name, m.params[name])} now).",
                "ar": f"{NAMES_AR[name]}: المدى الممكن {_range(name)}، والقيمة {_fmt(name, v)} "
                f"خارجه، لذلك لم يتغير شيء (القيمة الآن {_fmt(name, m.params[name])}).",
            })  # fmt: skip
    en, ar = [], []
    for name, v in new.items():
        old = m.params[name]
        if name == "finish":
            (a, b), (c, d) = _finish_word(old), _finish_word(v)
            en.append(f"Finish {a} → {c}")
            ar.append(f"اللون {b} → {d}")
        else:
            en.append(f"{_label(name)} {_fmt(name, old)} → {_fmt(name, v)}")
            ar.append(f"{NAMES_AR[name]} {_fmt(name, old)} → {_fmt(name, v)}")
    return m.edit({"en": "; ".join(en), "ar": "؛ ".join(ar)}, params=m.params | new)
