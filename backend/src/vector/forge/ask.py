"""Words that change the model open in the engineering studio, read by fixed rules.

"Change the upper arm length to 260 mm", "make the forearm 20 mm shorter", "add a NEMA 17
motor", "remove the motor": each becomes one ``forge.design`` build that starts from the
parameters and added parts of the model that is open. A request that names the detailed arm
works without an open studio too and starts from the default design.

A message is taken only when all of it is understood. Anything about another job (a stress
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
    r"(?P<by>\bby\s+|بمقدار\s+|(?<!\w)ب\s?)?(?P<n>[-+]?\d+(?:[.,]\d+)?)\s*"
    r"(?P<u>mm|millimet(?:er|re)s?|cm|centimet(?:er|re)s?|m|met(?:er|re)s?|in|inch(?:es)?|"
    r'"|%|percent|مم|ملم|مليمتر|ملي|سم|سنتيمتر|سنتمتر|متر|بوصة|بالمئة|بالمائة)?(?!\w)'
    r"(?:\s+(?P<rel>longer|wider|thicker|bigger|larger|more|taller|shorter|narrower|thinner|"
    r"smaller|less|أطول|اطول|أعرض|اعرض|أكبر|اكبر|أقصر|اقصر|أصغر|اصغر|أضيق|اضيق)\b)?",
    re.I,
)
_LESS = re.compile(r"short|narrow|thin|small|less|قصر|صغر|ضيق", re.I)
_GROW = re.compile(
    r"\b(?:increase|extend|lengthen|widen|enlarge|grow|raise|longer|wider|thicker|bigger|larger)"
    r"\b|(?:زد|زِد|طوّل|طول\s+أكثر|كبّر|كبر|وسّع|أطول|اطول|أكبر|اكبر)",
    re.I,
)
_SHRINK = re.compile(
    r"\b(?:decrease|reduce|shorten|shrink|narrow|cut|trim|shorter|narrower|thinner|smaller)\b|"
    r"(?:قصّر|قصر|قلّل|قلل|صغّر|صغر|أقصر|اقصر|أصغر|اصغر|أنقص|انقص)",
    re.I,
)
_VERB = re.compile(
    r"\b(?:change|set|make|adjust|modify|resize|turn|paint|colou?r|use|give|put|with|open|build|"
    r"design|create|show|load|to|should\s+be|be)\b|=|(?:غيّر|غير|اجعل|إجعل|اضبط|عدّل|عدل|افتح|ابن|"
    r"صمّم|صمم|اعرض|أنشئ|لوّن|لون|بطول|إلى|الى)",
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
    r"^(?:what|how\s+(?:long|wide|thick|big|large)|tell\s+me)\b|\?$|؟$|^(?:ما|كم)\s", re.I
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
    r"(?:model|design|arm|studio|assembly|robot|scene|ground|it|table)$|"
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


def _changes(text: str, now: dict[str, float]) -> tuple[dict[str, float], list[str]] | None:
    """The new values the text gives, and the parameters it names without one."""
    text = _SIX.sub(" ", text)  # the "6" of "6-axis" is no value
    found: list[tuple[str, re.Match[str]]] = []
    for m in _NAME.finditer(text):
        name = str(m.lastgroup)
        if name not in {n for n, _ in found}:
            found.append((name, m))
    out: dict[str, float] = {}
    missing: list[str] = []
    for i, (name, m) in enumerate(found):
        start = found[i - 1][1].end() if i else 0
        end = found[i + 1][1].start() if i + 1 < len(found) else len(text)
        before, after = text[start : m.start()], text[m.end() : end]
        val = _VALUE.search(after)
        if val is None or (i + 1 < len(found) and not re.search(r"\d", after)):
            val = _VALUE.search(before) if i == 0 else None
        if val is None:
            missing.append(name)
            continue
        n = float(val["n"].replace(",", "."))
        unit = val["u"] or ""
        near = before + " " + after
        # "20 mm longer", "by 20 mm" and "increase ... by" are changes; "to 260 mm" is a value
        ahead = after[: val.start()] if val.string is after else ""
        to = re.search(r"\bto\s*$|=\s*$|(?:إلى|الى)\s*$", ahead, re.I)
        relative = bool(val["by"] or val["rel"] or n < 0 or val["n"].startswith("+")) and not to
        if not relative and unit in ("%", "percent", "بالمئة", "بالمائة"):
            out[name] = now[name] * n / 100.0
            continue
        if not relative:
            out[name] = _absolute(n, unit)
            continue
        less = bool(_LESS.search(val["rel"])) if val["rel"] else bool(_SHRINK.search(near))
        if not val["rel"] and not less and n > 0 and not _GROW.search(near) and val["n"][0] != "+":
            missing.append(name)
            continue
        step = now[name] * n / 100.0 if unit in ("%", "percent", "بالمئة", "بالمائة") else (
            _absolute(n, unit)
        )  # fmt: skip
        out[name] = now[name] + (-abs(step) if less else step)
    if _WHITE.search(text) or _SILVER.search(text):
        out["finish"] = 1.0 if _WHITE.search(text) else 0.0
    return (out, missing) if out or missing else None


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
    "ترس": "gear", "بكرة": "pulley",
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
    every = bool(hit["all"] or hit["allar"])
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
    if is_open:
        moved = _add(line, m) or _remove(line, m)
        if moved is not None:
            return moved
    got = _changes(line, m.params)
    if got is None:
        if named and _OPEN.search(line):
            return m.edit({
                "en": "Building the detailed 6-axis arm for the engineering studio",
                "ar": "بناء الذراع المفصّلة سداسية المحاور لاستوديو الهندسة",
            })  # fmt: skip
        return None
    new, missing = got
    if missing and not new:
        name = missing[0]
        is_question = bool(_ASK.search(line))
        if not (is_question or _VERB.search(line) or _GROW.search(line) or _SHRINK.search(line)):
            return None
        now = f"{_fmt(name, m.params[name])}"
        return Edit({
            "en": f"{_label(name)} is {now} now; it can be {_range(name)}."
            + ("" if is_question else " Which value do you want?"),
            "ar": f"{NAMES_AR[name]} الآن {now}؛ المدى الممكن {_range(name)}."
            + ("" if is_question else " ما القيمة التي تريدها؟"),
        })  # fmt: skip
    if not (_VERB.search(line) or _GROW.search(line) or _SHRINK.search(line)):
        return None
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
