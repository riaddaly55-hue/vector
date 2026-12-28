"""What the owner says to the interface itself: open, rotate, explode, undo, show the text.

``parse`` turns a transcript into one :class:`Command`, or ``None`` when it is not purely an
interface command; then the words go to the Core like any other request. English and Egyptian
Arabic, with the spelling variety of a speech recognizer: words are compared after
normalization and with a small tolerance.

The rule that keeps requests safe from being swallowed: **every** word must be understood (as a
verb, an object, an amount or a filler). "Rotate the arm" is a command; "rotate the arm and
compute the stress" is work for the Core.

The interface receives the command as a ``ui.command`` event and does it; nothing here changes
data, runs a tool or approves anything. ``COMMANDS`` lists them all (docs/interface-contract.md).
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from functools import cache
from importlib import resources
from typing import Any

from vector.voice.wake import normalize

# name -> what the interface does (args in the event)
COMMANDS: dict[str, str] = {
    "open": "open a workspace: args.view, or args.screen for a dashboard page",
    "home": "go to the Orb screen and close everything",
    "close": "close the open workspace or picture",
    "back": "go back one screen",
    "view.rotate": "turn the model: args.x, args.y in degrees",
    "view.spin": "args.on: turn slowly by itself, or stop",
    "view.zoom": "args.factor above 1 comes closer",
    "view.fit": "show the whole model",
    "view.explode": "args.amount 0 (assembled) to 1 (apart)",
    "motion.play": "play the motion or simulation",
    "motion.pause": "pause it",
    "edit.undo": "take back the last change of the model",
    "edit.redo": "do it again",
    "text.show": "open the conversation",
    "text.hide": "close the conversation",
    "speech.stop": "stop talking",
    "speech.repeat": "say the last thing again",
    "session.sleep": "switch the microphone off",
    "session.wake_mode": "args.on: listen for the wake word only, or for everything",
    "power.set": "args.mode light | full | auto",
    "style.tune": "args.tune serious | humour | brief | talkative",
}

# which commands act on an open model
NEEDS_MODEL = frozenset(c for c in COMMANDS if c.startswith(("view.", "motion.", "edit.")))


@dataclass(frozen=True)
class Command:
    name: str
    args: dict[str, Any] = field(default_factory=dict)

    def event(self) -> dict[str, Any]:
        return {"type": "ui.command", "command": self.name, "args": self.args}


def _w(text: str) -> tuple[str, ...]:
    return tuple(normalize(text).split())


def _set(text: str) -> frozenset[str]:
    return frozenset(_w(text))


# words that carry nothing: politeness, articles, "it", "the model"
_FILLER = _set(
    "please now then the a an it its this that them for me my can could would you will just hey ok "
    "okay vector so and to of up bit little some more again screen view window model arm robot "
    "part parts design object thing whole machine side one i want need let lets us see workspace "
    "على علي لي ليا لو سمحت من فضلك دلوقتي الان بقى بقا كده كدا ده دي دا ديه هذا هذه يا فيكتور "
    "عايز عاوز عايزه ممكن شويه شويا شوي كمان تاني الموديل موديل المودل الذراع دراع الدراع الروبوت "
    "القطعه القطع الجزء الاجزاء التصميم المجسم الشكل الشاشه شاشه في الي ال و ناحيه الناحيه جهه بس "
    "كله كلها طب طيب خلاص معلش ليه لنا من عن بتاع بتاعي انا انت"
)
_OPEN = _set(
    "open show launch start bring go take enter افتح افتحلي افتحي وريني هات هاتلي شغل روح "
    "ادخل اعرض اعرضلي خش"
)
_CLOSE = _set("close exit quit dismiss shut hide اقفل اقفلي سكر اغلق اطلع اخرج شيل اخفي قفل")
_LEFT = _set("left شمال الشمال يسار اليسار شمالا يسارا")
_RIGHT = _set("right يمين اليمين يمينا")
_UP = _set("up above top فوق لفوق اعلي")
_DOWN = _set("down below bottom under تحت لتحت اسفل")
_AROUND = _set("around round حوالين نفسه نفسها")
_ROTATE = _set("rotate turn spin roll tilt لف لفه لفها دور دوره دورها اللف لفلي دورلي لفي")
_BACKWARD = _set("back backward behind ورا لورا الخلف")
_ZOOM = _set("zoom زوم الزوم")
_NEAR = _set("in closer near bigger enlarge magnify قرب قربه قربها قربلي كبر كبره كبرها جوه اقرب")
_FAR = _set("out away farther further smaller ابعد بعد بعده بعدها صغر صغره صغرها بره ابعدها")
_EXPLODE = _set(
    "explode exploded apart separate disassemble فك فكك فكه فكها فككه فككها فرقع انفجار افصل فصل"
)
_ASSEMBLE = _set(
    "assemble together reassemble collapse assembled join ركب ركبه ركبها جمع جمعه جمعها لم لمه لمها"
)
_PLAY = _set("play run animate move start simulate شغل شغله شغلها حرك حركه حركها ابدا اتحرك")
_MOTION = _set(
    "motion movement animation simulation video الحركه حركه المحاكاه محاكاه الانيميشن الفيديو"
)
_PAUSE = _set("pause freeze hold stop وقف وقفه وقفها ثبت ثبته")
_STOP = _set("stop quiet silence enough shush اسكت بس كفايه كفايا وقف خلاص اصمت")
_TALK = _set("talking speaking كلام الكلام تتكلم")
_UNDO = _set("undo تراجع ارجع الغي رجعه رجعها رجع")
_REDO = _set("redo")
_BACK = _set("back previous return ارجع رجوع رجعني السابق ورا لورا")
_HOME = _set("home main orb الرئيسيه البدايه الكوره الاورب الرءيسيه البيت")
_FIT = _set("fit reset center centre whole entire اضبط ضبط وسط نص كامل كامله")
_TEXT = _set(
    "text chat conversation transcript words typing written كلام الكلام النص نص الشات شات "
    "المحادثه محادثه كتابه الكتابه مكتوب"
)
_REPEAT = _set("repeat again كرر كررها عيد عيدها اعد قولها")
_NUMBER_WORDS = {
    **dict(zip(_w("ten twenty thirty forty sixty ninety"), (10, 20, 30, 40, 60, 90), strict=True)),
    **dict(zip(_w("عشره عشرين تلاتين اربعين ستين تسعين"), (10, 20, 30, 40, 60, 90), strict=True)),
}
_DEGREES = _set("degree degrees درجه درجات")

# whole phrases, checked first (after normalization); fillers around them are allowed
_PHRASES: list[tuple[str, str, dict[str, Any]]] = [
    ("go to sleep", "session.sleep", {}),
    ("sleep", "session.sleep", {}),
    ("microphone off", "session.sleep", {}),
    ("mic off", "session.sleep", {}),
    ("stop listening", "session.sleep", {}),
    ("goodbye", "session.sleep", {}),
    ("نام", "session.sleep", {}),
    ("اقفل المايك", "session.sleep", {}),
    ("اقفل الميكروفون", "session.sleep", {}),
    ("متسمعش", "session.sleep", {}),
    ("ما تسمعش", "session.sleep", {}),
    ("مع السلامه", "session.sleep", {}),
    ("wait for your name", "session.wake_mode", {"on": True}),
    ("wake word on", "session.wake_mode", {"on": True}),
    ("only when i call you", "session.wake_mode", {"on": True}),
    ("استني اسمك", "session.wake_mode", {"on": True}),
    ("لما اناديك بس", "session.wake_mode", {"on": True}),
    ("wake word off", "session.wake_mode", {"on": False}),
    ("free conversation", "session.wake_mode", {"on": False}),
    ("listen all the time", "session.wake_mode", {"on": False}),
    ("محادثه حره", "session.wake_mode", {"on": False}),
    ("اسمعني علطول", "session.wake_mode", {"on": False}),
    ("اسمعني علي طول", "session.wake_mode", {"on": False}),
    ("light mode", "power.set", {"mode": "light"}),
    ("low power", "power.set", {"mode": "light"}),
    ("وضع خفيف", "power.set", {"mode": "light"}),
    ("الوضع الخفيف", "power.set", {"mode": "light"}),
    ("full quality", "power.set", {"mode": "full"}),
    ("high quality", "power.set", {"mode": "full"}),
    ("جوده كامله", "power.set", {"mode": "full"}),
    ("جوده عاليه", "power.set", {"mode": "full"}),
    ("automatic quality", "power.set", {"mode": "auto"}),
    ("جوده تلقاءيه", "power.set", {"mode": "auto"}),
    ("more serious", "style.tune", {"tune": "serious"}),
    ("be serious", "style.tune", {"tune": "serious"}),
    ("less humour", "style.tune", {"tune": "serious"}),
    ("less humor", "style.tune", {"tune": "serious"}),
    ("no jokes", "style.tune", {"tune": "serious"}),
    ("خليك جد", "style.tune", {"tune": "serious"}),
    ("خليك جاد", "style.tune", {"tune": "serious"}),
    ("جد اكتر", "style.tune", {"tune": "serious"}),
    ("جديه اكتر", "style.tune", {"tune": "serious"}),
    ("بلاش هزار", "style.tune", {"tune": "serious"}),
    ("من غير هزار", "style.tune", {"tune": "serious"}),
    ("more humour", "style.tune", {"tune": "humour"}),
    ("more humor", "style.tune", {"tune": "humour"}),
    ("be funnier", "style.tune", {"tune": "humour"}),
    ("more jokes", "style.tune", {"tune": "humour"}),
    ("هزر اكتر", "style.tune", {"tune": "humour"}),
    ("هزار اكتر", "style.tune", {"tune": "humour"}),
    ("خفه دم", "style.tune", {"tune": "humour"}),
    ("خليك خفيف", "style.tune", {"tune": "humour"}),
    ("talk less", "style.tune", {"tune": "brief"}),
    ("speak less", "style.tune", {"tune": "brief"}),
    ("shorter answers", "style.tune", {"tune": "brief"}),
    ("be brief", "style.tune", {"tune": "brief"}),
    ("كلام اقل", "style.tune", {"tune": "brief"}),
    ("اتكلم اقل", "style.tune", {"tune": "brief"}),
    ("قلل كلام", "style.tune", {"tune": "brief"}),
    ("قلل الكلام", "style.tune", {"tune": "brief"}),
    ("اختصر", "style.tune", {"tune": "brief"}),
    ("talk more", "style.tune", {"tune": "talkative"}),
    ("explain more", "style.tune", {"tune": "talkative"}),
    ("longer answers", "style.tune", {"tune": "talkative"}),
    ("اشرح اكتر", "style.tune", {"tune": "talkative"}),
    ("اتكلم اكتر", "style.tune", {"tune": "talkative"}),
    ("كلام اكتر", "style.tune", {"tune": "talkative"}),
    ("say that again", "speech.repeat", {}),
    ("what did you say", "speech.repeat", {}),
    ("قولها تاني", "speech.repeat", {}),
    ("بتقول ايه", "speech.repeat", {}),
    ("قلت ايه", "speech.repeat", {}),
    ("put it back together", "view.explode", {"amount": 0.0}),
    ("ركبه تاني", "view.explode", {"amount": 0.0}),
    ("start over", "view.fit", {}),
    ("stop spinning", "view.spin", {"on": False}),
    ("stop rotating", "view.spin", {"on": False}),
    ("stop turning", "view.spin", {"on": False}),
    ("وقف اللف", "view.spin", {"on": False}),
    ("وقف لف", "view.spin", {"on": False}),
    ("keep spinning", "view.spin", {"on": True}),
    ("keep turning", "view.spin", {"on": True}),
    ("spin slowly", "view.spin", {"on": True}),
    ("لف علي طول", "view.spin", {"on": True}),
    ("لف علطول", "view.spin", {"on": True}),
    ("لف لوحدك", "view.spin", {"on": True}),
    ("undo that", "edit.undo", {}),
    ("take that back", "edit.undo", {}),
    ("الغي التعديل", "edit.undo", {}),
    ("تراجع عن التعديل", "edit.undo", {}),
    ("ارجع في التعديل", "edit.undo", {}),
    ("رجع التعديل", "edit.undo", {}),
    ("الغي اخر تعديل", "edit.undo", {}),
    ("اعمل التعديل تاني", "edit.redo", {}),
    ("do it again", "edit.redo", {}),
    ("go back", "back", {}),
    ("ارجع لورا", "back", {}),
    ("الشاشه اللي فاتت", "back", {}),
]


@cache
def targets() -> tuple[tuple[tuple[str, ...], dict[str, Any]], ...]:
    """(words, target) for every workspace name, longest first; from config/commands.json, the
    same list the typed commands use."""
    raw = json.loads(resources.files("vector.config").joinpath("commands.json").read_text("utf-8"))
    out = []
    for row in raw["targets"]:
        args = {k: v for k, v in row.items() if k != "names"}
        for name in row["names"]:
            if words := _w(name):
                out.append((words, args))
    return tuple(sorted(out, key=lambda r: -len(" ".join(r[0]))))


def _near(a: str, b: str) -> bool:
    if a == b:
        return True
    if {a, b} == {"close", "closer"}:  # one letter apart, opposite meanings
        return False
    n = min(len(a), len(b))
    if n < 4 or abs(len(a) - len(b)) > 2 or a.isdigit() or b.isdigit():
        return False
    return SequenceMatcher(None, a, b).ratio() >= (0.84 if n >= 6 else 0.88)


def _in(word: str, words: Iterable[str]) -> bool:
    return any(_near(word, w) for w in words)


def _bare(word: str) -> str:
    """An Arabic word without a leading و or لل/ل/ب/ال (and, to, with, the)."""
    for p in ("وال", "بال", "لل", "ال", "و", "ل", "ب"):
        if word.startswith(p) and len(word) - len(p) >= 3 and "؀" <= word[0] <= "ۿ":
            return word[len(p) :]
    return word


def _find(words: list[str], phrase: tuple[str, ...], *, bare: bool = False) -> int:
    n = len(phrase)
    for i in range(len(words) - n + 1):
        if all(
            _near(words[i + k], phrase[k])
            or (bare and _near(_bare(words[i + k]), _bare(phrase[k])))
            for k in range(n)
        ):
            return i
    return -1


def _rest_is_filler(words: list[str], *allowed: frozenset[str]) -> bool:
    return all(w in _FILLER or any(_in(w, a) for a in allowed) for w in words)


def _amount(words: list[str]) -> tuple[float | None, list[str]]:
    """A number of degrees or percent, and the words without it."""
    out, value = [], None
    for w in words:
        if value is None and re.fullmatch(r"\d{1,3}", w):
            value = float(w)
        elif value is None and w in _NUMBER_WORDS:
            value = float(_NUMBER_WORDS[w])
        elif w in _DEGREES or w == "percent" or w == "الميه":
            continue
        else:
            out.append(w)
    return value, out


def parse(text: str) -> Command | None:
    words = normalize(text).split()
    if not words or len(words) > 10:
        return None
    # 1. whole phrases
    for phrase, name, args in _phrases():
        i = _find(words, phrase)
        if i >= 0 and _rest_is_filler(words[:i] + words[i + len(phrase) :]):
            return Command(name, dict(args))
    amount, w = _amount(words)

    def has(group: frozenset[str]) -> bool:
        return any(_in(x, group) for x in w)

    # 2. the conversation text
    if has(_TEXT) and (has(_OPEN) or has(_CLOSE)) and _rest_is_filler(w, _TEXT, _OPEN, _CLOSE):
        return Command("text.hide" if has(_CLOSE) else "text.show")
    # 3. movements of the model
    if (cmd := _movement(w, amount)) is not None:
        return cmd
    # 4. open a workspace by name (the verb may be missing when the name stands alone)
    if amount is None:
        for name_words, target in targets():
            i = _find(w, name_words, bare=True)
            if i < 0:
                continue
            rest = w[:i] + w[i + len(name_words) :]
            if any(_in(x, _CLOSE) for x in rest) and _rest_is_filler(rest, _CLOSE):
                return Command("close")
            opening = any(_in(x, _OPEN) for x in rest)
            if (opening or not rest) and _rest_is_filler(rest, _OPEN):
                if target.get("view") == "home":
                    return Command("home")
                return Command("open", dict(target))
    # 5. single verbs
    checks: list[tuple[str, frozenset[str], tuple[frozenset[str], ...]]] = [
        ("speech.repeat", _REPEAT, ()),
        ("home", _HOME, (_OPEN, _BACK)),
        ("speech.stop", _STOP, (_TALK,)),
        ("edit.redo", _REDO, ()),
        ("close", _CLOSE, ()),
        ("edit.undo", _set("undo تراجع الغي"), ()),
        ("back", _BACK, (_OPEN,)),
    ]
    if amount is None:
        for name, verb, extra in checks:
            if has(verb) and _rest_is_filler(w, verb, *extra):
                return Command(name)
    return None


def _movement(w: list[str], amount: float | None) -> Command | None:
    def has(group: frozenset[str]) -> bool:
        return any(_in(x, group) for x in w)

    way = (_LEFT, _RIGHT, _UP, _DOWN, _AROUND, _BACKWARD)
    if has(_ROTATE) and _rest_is_filler(w, _ROTATE, *way):
        deg = amount if amount is not None else 45.0
        if has(_LEFT):
            return Command("view.rotate", {"x": 0.0, "y": -deg})
        if has(_RIGHT):
            return Command("view.rotate", {"x": 0.0, "y": deg})
        if has(_UP):
            return Command("view.rotate", {"x": -min(deg, 80.0), "y": 0.0})
        if has(_DOWN):
            return Command("view.rotate", {"x": min(deg, 80.0), "y": 0.0})
        if has(_BACKWARD) or has(_AROUND):
            return Command("view.rotate", {"x": 0.0, "y": 180.0})
        return Command("view.rotate", {"x": 0.0, "y": deg})
    if (has(_ZOOM) or has(_NEAR) or has(_FAR)) and _rest_is_filler(w, _ZOOM, _NEAR, _FAR):
        if has(_FAR):
            return Command("view.zoom", {"factor": 0.7})
        return Command("view.zoom", {"factor": 1.4})
    if has(_ASSEMBLE) and _rest_is_filler(w, _ASSEMBLE):
        return Command("view.explode", {"amount": 0.0})
    explode_extra = _set("take pull make view")
    if has(_EXPLODE) and _rest_is_filler(w, _EXPLODE, explode_extra):
        share = 1.0 if amount is None else max(0.0, min(1.0, amount / 100.0))
        return Command("view.explode", {"amount": share})
    if has(_MOTION) and _rest_is_filler(w, _MOTION, _PLAY, _PAUSE, _OPEN):
        if has(_PAUSE):
            return Command("motion.pause")
        if has(_PLAY):
            return Command("motion.play")
    if any(x in _set("play animate حركه حركها حرك شغله شغلها") for x in w) and _rest_is_filler(
        w, _PLAY
    ):
        return Command("motion.play")
    if any(x in _set("pause freeze وقفه وقفها ثبته") for x in w) and _rest_is_filler(w, _PAUSE):
        return Command("motion.pause")
    if has(_FIT) and _rest_is_filler(w, _FIT, _OPEN):
        return Command("view.fit")
    return None


@cache
def _phrases() -> tuple[tuple[tuple[str, ...], str, dict[str, Any]], ...]:
    rows = [(_w(p), name, args) for p, name, args in _PHRASES]
    return tuple(sorted(rows, key=lambda r: -len(r[0])))


# ---- yes and no ----------------------------------------------------------------------------------

_YES = _set(
    "yes yeah yep approve approved confirm confirmed ايوه ايوا اه نعم موافق وافق ماشي تمام اكيد"
)
_NO = _set(
    "no nope deny denied cancel refuse dont never لا لاء لأ مش بلاش الغي ارفض رفض ماتعملش متعملش"
)


def answer(text: str) -> str | None:
    """``yes``, ``no`` or None. Any word of refusal wins; a long sentence is no answer."""
    words = normalize(text).split()
    if not words or len(words) > 8:
        return None
    if any(w in _NO for w in words):
        return "no"
    return "yes" if any(w in _YES for w in words) else None


def says(text: str, word: str) -> bool:
    """Whether ``word`` (the one-time word on the screen) is among the spoken words."""
    want = normalize(word)
    return any(_near(w, want) or _near(_bare(w), want) for w in normalize(text).split())
