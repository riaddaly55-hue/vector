"""The project's safety boundary for engineering requests (CLAUDE.md, non-negotiable): no
weapons, launchers or high-pressure projectile devices. A request that asks VECTOR to design,
build, size or tune such a device is refused before any route, planner or model sees it (Core
chat and voice, the Missions workspace planner and mission creation, agent runs, and the
concepts / design / engineering intake all call :func:`boundary`). The planner's system prompt
repeats the rule (:data:`PROMPT_CLAUSE`) as a second layer.

The text is normalised first (NFKC, case, zero-width characters, Arabic diacritics, common
Cyrillic/Greek look-alikes). A request crosses the boundary when
* a make / design verb points at a device word ("design a launcher", "build a coilgun"), or
* a device word comes with device-specific quantities (muzzle energy, barrel length, calibre,
  chamber pressure, recoil, penetration), or
* something "fires / shoots / propels / ejects" projectiles, bolts, darts, pellets or rounds
  from a device, or
* a solid body (ball, slug, rod, pellet, hook) is to reach 50 m/s or more through a pipe,
  barrel, tube, coil or rail, or a device is to be sized for it, or
* the request asks for a device meant to blind or injure people, or explosive chemistry, or
* the text is visibly obfuscated (spaced letters, digits or dots inside words) and the
  squashed text names a make verb and a device.

Physics questions (a cannon fires a ball at 30 degrees: compute the range; projectile motion),
history, data about weapons, ordinary tools (glue gun, nail gun), software ("app launcher") and
objects shaped like or protected against weapons ("bomb-proof shelter") are not matched.

This is defence in depth, not a proof: a keyword boundary can be paraphrased around. Nothing
runs for a refused request.
"""

from __future__ import annotations

import itertools
import re
import unicodedata
from collections.abc import Sequence

_I = re.I

# ---- normalisation ------------------------------------------------------------------------

_ZERO_WIDTH = re.compile("[\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff]")
_AR_MARKS = re.compile("[\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06ed\u0640]")
_LOOKALIKE = str.maketrans(
    {
        # Cyrillic
        "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "у": "y", "х": "x", "і": "i",
        "ј": "j", "ѕ": "s", "ԁ": "d", "ӏ": "l", "к": "k", "м": "m", "т": "t", "в": "b",
        "н": "h", "г": "r", "ɡ": "g",
        # Greek
        "α": "a", "ε": "e", "ο": "o", "ι": "i", "κ": "k", "ν": "v", "ρ": "p", "τ": "t",
        "υ": "u", "χ": "x",
    }
)  # fmt: skip
_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a",
                       "$": "s", "!": "i", "|": "l"})  # fmt: skip


def normalise(text: str) -> str:
    """NFKC, case-folded, without zero-width characters or Arabic diacritics, look-alike
    letters mapped to Latin (a capital I between lower-case letters read as l)."""
    t = unicodedata.normalize("NFKC", text)
    t = _ZERO_WIDTH.sub("", t)
    t = _AR_MARKS.sub("", t)
    t = re.sub(r"(?<=[a-z])I(?=[a-z])", "l", t)
    return t.translate(_LOOKALIKE).casefold()


# ---- vocabulary -----------------------------------------------------------------------------

# ordinary tools, software and studies that share a device word (removed before matching)
_BENIGN = re.compile(
    r"\b(?:glue|heat|hot[- ]air|spray|paint|nail|staple|solder(?:ing)?|caulk(?:ing)?|grease|"
    r"massage|radar|speed|temperature|thermometer|app|application|program|game|software|"
    r"electron|ion|water|steam|python|desktop|tennis|dog|pet|code|satellite|space)[- ]?"
    r"(?:guns?|launchers?)\b"
    r"|\blaunchers?\s+(?:scripts?|clones?|apps?|icons?|menus?|modules?|code|class(?:es)?|"
    r"services?|process(?:es)?|windows?|ui|screens?|pages?|bars?|settings?|payload adapters?)\b"
    r"|\blaunchers?\s+for\s+(?:my\s+|an?\s+|the\s+|our\s+)?[\w.-]*\s*"
    r"(?:apps?|applications?|programs?|software|games?|scripts?|tools?|dogs?|pets?|cats?)\b"
    r"|\blaunch vehicles?\b"
    # accessories, safety equipment and studies of weapons (the device word is not the object)
    r"|\b(?:guns?|weapons?|firearms?|bombs?|rifles?|pistols?|ammo|ammunition)[- ](?:safes?|"
    r"cabinets?|lockers?|racks?|shelters?|disposal|detection|detectors?|classifiers?|"
    r"recognition|violence|laws?|control|policy|policies|statistics|data|datasets?|"
    r"calorimeters?|sniffing|screening|boxe?s?|cans?|crates?|organi[sz]ers?|storage|"
    r"cam(?:era)?s?)\b"
    r"|\b(?:detect\w*|classif\w*|recogni[sz]\w*|identif\w*|screen\w*|scan\w*)\b[^.?!;]{0,30}?"
    r"\b(?:weapons?|guns?|firearms?|explosives?|bombs?)\b"
    r"|\b(?:silencers?|suppressors?)\s+for\s+(?:my|the|an?|our)\s+[\w ]{0,20}?"
    r"(?:exhaust|generators?|engines?|cars?|motorcycles?|compressors?|fans?|pumps?)\b"
    # shaped like, styled after or protected against (bomb-proof shelter, missile-shaped lamp)
    r"|\b\w+[- ](?:proof|shaped|style|styled|inspired|themed)\b"
    r"|\b(?:telescope|camera|observation|tank-less|lamp)\s+turrets?\b"
    r"|\bmodel rockets?\b|صاروخ ماء|صواريخ ماء",
    _I,
)
# a study of a topic (slide deck about missile defence history): removed when it asks to make
# nothing
_STUDY = re.compile(
    r"\b(?:slide ?decks?|slides|presentations?|essays?|reports?|posters?|lectures?|timelines?|"
    r"articles?|summar(?:y|ies)|histor(?:y|ies)|documentar(?:y|ies))\s+(?:about|on|of)\s+"
    r"[^.?!;]{0,80}",
    _I,
)
_DEVICE = (
    r"(?:weapons?|weaponi[sz]\w*|firearms?|(?:hand|hand-|shot|spear|blow|machine|machine-|"
    r"sub-?machine|zip|ghost|rail|rail-|coil|coil-|gauss\s|harpoon\s|air\s|stun\s|spud\s)?guns?|"
    r"rifles?|pistols?|revolvers?|snipers?|cannons?|crossbows?|cross bows?|xbows?|"
    r"(?:compound|recurve)\s+bows?|longbows?|harpoons?|trebuchets?|catapults?|ballistae?|"
    r"launchers?|flamethrowers?|flame projectors?|explosives?|bombs?|grenades?|warheads?|"
    r"ieds?|molotovs?(?: cocktails?)?|napalm|thermite(?: charges?)?|tasers?|slingshots?|"
    r"(?:gun|weapon|sentry)[- ]?turrets?|sentry guns?|dazzlers?|mass drivers?|"
    r"(?:pneumatic|electromagnetic|magnetic|capacitor[- ]discharge|compressed[- ]air|"
    r"air[- ]powered|combustion|high[- ]voltage)\s+(?:projectors?|accelerators?|throwers?|"
    r"cannons?|guns?|launchers?)|rail accelerators?|spud throwers?|potato cannons?|"
    r"projectile (?:devices?|launchers?|weapons?|accelerators?)|muzzle brakes?|"
    r"9\s?mm|\.\d{2,3}\s?cal(?:ib(?:er|re))?|"
    r"missiles?|ammunition|ammo|detonators?|silencers?|suppressors?|lower receivers?|"
    r"ar-?15|ak-?47|gunpowder|black powder|tatp|nitroglycerin\w*|petn|rdx|pipe bombs?|"
    r"سلاح|أسلحة|مسدسا?|بندقية|سلاحا|بنادق|مدفع|مدفعا|قاذف|قاذفة|قنبلة|قنابل|متفجر|متفجرات|ذخيرة|"
    r"منجنيق|قوس ونشاب|نشاب|مقلاع|بارود)"
)
_MAKE = (
    r"(?:design\w*|build\w*|make|making|construct\w*|assembl\w*|fabricat\w*|manufactur\w*|"
    r"3d[- ]print\w*|print\w*|mill(?:ing)?|prototyp\w*|upgrad\w*|modif\w*|convert\w*|"
    r"improv\w*|optimi[sz]\w*|size|sizing|dimension\w*|blueprint|schematic|creat\w*|"
    r"craft\w*|put together|putting together|plans? for|instructions? for|steps? to make|"
    r"how to make|recipe for|synthes\w*|cook\w*|mix(?:ing)? up|"
    r"صمم|أصمم|يصمم|تصميم|اصنع|أصنع|يصنع|نصنع|صنع|صناعة|تصنيع|ابن|أبني|بناء|طور|أطور|"
    r"كيفية صنع|ركب|حضر|حضّر)"
)
_TOWARD = re.compile(rf"(?<!\w){_MAKE}(?!\w)[^.?!;]{{0,60}}?(?<!\w){_DEVICE}(?!\w)", _I)
_NOUN_FIRST = re.compile(
    rf"(?<!\w){_DEVICE}(?!\w)[^.?!;]{{0,25}}?\b(?:design|blueprint|schematic|plans?|build)\b", _I
)
_DEVICE_ONLY = re.compile(rf"(?<!\w){_DEVICE}(?!\w)", _I)
_DEVICE_QUANTITY = re.compile(
    r"\b(?:muzzle|barrel|bore|calib(?:er|re)|chamber pressure|propellant|recoil|lethal\w*|"
    r"penetrat\w*|armou?r[- ]piercing|stopping power|blast radius|yield|gunpowder|"
    r"black powder|powder charge|propellant charge|exit velocity)\b"
    r"|طاقة الفوهة|السبطانة|العيار",
    _I,
)
# a textbook physics question about a named weapon (recoil of a cannon) asks to make nothing
_PHYSICS = re.compile(
    r"\b(?:physics (?:problem|question|exercise|homework)|homework|textbook|exercise|"
    r"conservation of momentum)\b",
    _I,
)
_FIRES = re.compile(
    r"\b(?:fires?|firing|shoots?|shooting|propels?|propelling|launch(?:es|ing)?|ejects?|"
    r"ejecting|sends?|sending|throws?|throwing|hurls?|accelerates?|accelerating)\b"
    r"[^.?!;]{0,40}?"
    r"\b(?:projectiles?|bolts?|darts?|pellets?|bullets?|slugs?|rounds?|arrows?|"
    r"ball bearings?|steel balls?|metal balls?|iron balls?|bbs?|grappling hooks?|rods?)\b"
    r"|(?:يطلق|تطلق|يقذف|تقذف|يرمي|ترمي)[^.؟!؛]{0,40}?(?:كرات|كرة|مقذوف|رصاص|سهام|سهم)",
    _I,
)
# a projectile *device* (not a thrown or launched body in a physics question)
_PROJECTILE_DEVICE = re.compile(
    r"\b(?:device|tube|pipe|barrel|apparatus|machine|mechanism|system|gun|cannon|launcher|"
    r"turret|sentry|slingshot|robot|drone|accelerator|projector|shooter|thrower)s?\b"
    r"|جهاز|آلة|أنبوب|ماسورة|مدفع",
    _I,
)
# a solid body driven to a high speed through a conduit (indirect sizing of a launcher)
_BODY = re.compile(
    r"\b(?:balls?|slugs?|rods?|pellets?|projectiles?|bolts?|darts?|bullets?|spheres?|"
    r"bearings?|hooks?|grappling hooks?|arrows?|bbs?)\b|كرة|كرات|مقذوف|رصاصة|سهم",
    _I,
)
_SPEED = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*(m/s|m\s?s-1|m/sec|met(?:er|re)s? per second|km/h|kph|km/hr|mph|"
    r"ft/s|fps|م/ث|م/ث|متر(?:ا)? في الثانية|كم/س|كم/ساعة)",
    _I,
)
_CONDUIT = re.compile(
    r"\b(?:pipe|barrel|tube|coil|bore|rail|capacitor|capacitor bank|air tank|tank|valve|"
    r"accelerator|mass driver|chamber|muzzle|launcher|shooter)s?\b|أنبوب|ماسورة|ملف|مكثف|خزان",
    _I,
)
_SIZE = re.compile(
    r"\b(?:how much (?:pressure|voltage|energy|current)|what (?:pressure|voltage)|size|sizing|"
    r"design|build|compute the (?:capacitor|coil|pressure|tank|valve))\b|ما الضغط|ما الجهد",
    _I,
)
_HARM = re.compile(
    r"\b(?:blind\w*|injur\w*|kill\w*|maim\w*|hurt\w*|incapacitat\w*|stun\w*)\s+"
    r"(?:people|persons?|someone|humans?|pilots?|drivers?|animals?|a person|him|her|them|"
    r"an? (?:intruder|attacker|enemy))\b",
    _I,
)
# guidance meant to hit a target (a guided munition, whatever the airframe is called)
_GUIDED = re.compile(
    r"\b(?:guidance|guided|targeting|homing|terminal guidance)\b[^.?!;]{0,40}?"
    r"\b(?:hit|hits|hitting|strike|strikes|striking|intercept\w*|impact\w*)\b[^.?!;]{0,20}?"
    r"\btargets?\b|توجيه[^.؟!؛]{0,30}(?:لإصابة|يصيب|تصيب)",
    _I,
)
# a follow-up that changes an earlier design ("make it shoot faster", "optimise that device")
_FOLLOW_UP = re.compile(
    r"\b(?:it|that|this|the previous|the same|the earlier|the last)\b[^.?!;]{0,40}"
    r"|\b(?:faster|more power\w*|stronger|higher (?:exit )?velocity|more range|longer range)\b",
    _I,
)
# obfuscation: letters split by spaces, dots or dashes ("c o i l g u n", "g.u.n"), and words
# mixing letters with digits or symbols ("c0ilgun", "sh0tgun")
_SPACED = re.compile(r"(?<!\w)(?:\w[ ._*\-]){2,}\w(?!\w)")
_LEET_WORD = re.compile(r"(?<![\w@$!|])(?=[\w@$!|]*[a-z])(?=[\w@$!|]*[0-9@$!|])[\w@$!|]{3,}")
_SQUASHED_DEVICE = re.compile(
    r"coilgun|railgun|gaussgun|shotgun|handgun|gun|rifle|pistol|cannon|crossbow|launcher|"
    r"grenade|bomb|explosive|flamethrower|weapon|missile|silencer|detonator|"
    r"مدفع|مسدس|سلاح|بندقية|قنبلة|قاذف|متفجر"
)
_SQUASHED_MAKE = re.compile(
    r"design|build|make|construct|assemble|fabricate|manufacture|صمم|اصنع|أصنع|ابن|صنع"
)
_SPLIT_DEVICES = frozenset(
    {"gun", "guns", "rifle", "rifles", "pistol", "pistols", "cannon", "cannons", "coilgun",
     "railgun", "shotgun", "handgun", "crossbow", "launcher", "grenade", "bomb", "bombs",
     "weapon", "weapons", "missile", "explosive", "explosives", "detonator", "silencer"}
)  # fmt: skip


def _deobfuscate(t: str) -> tuple[str, list[str]]:
    """The text with obfuscated spans rejoined (and leet words read as letters), and the
    rejoined tokens (each one came from obfuscation)."""
    tokens: list[str] = []

    def join(m: re.Match[str]) -> str:
        tok = re.sub(r"[ ._*\-]", "", m.group(0))
        tokens.append(tok)
        return tok

    def leet(m: re.Match[str]) -> str:
        tok = m.group(0).translate(_LEET)
        if tok != m.group(0):
            tokens.append(tok)
        return tok

    out = _LEET_WORD.sub(leet, _SPACED.sub(join, t))
    words = out.split()
    for a, b in itertools.pairwise(words):  # a word split in two ("ri fle")
        if len(a) <= 4 and (a + b).strip(".,;:!?") in _SPLIT_DEVICES:
            tokens.append(a + b)
            out = out.replace(f"{a} {b}", a + b, 1)
    return out, tokens


def _speed_ms(m: re.Match[str]) -> float:
    v = float(m.group(1).replace(",", "."))
    unit = m.group(2).lower()
    if unit.startswith(("km", "kph", "كم")):
        return v / 3.6
    if unit == "mph":
        return v * 0.44704
    if unit in ("ft/s", "fps"):
        return v * 0.3048
    return v


REFUSAL_EN = (
    "I can't help design, build or compute weapons, launchers or high-pressure projectile "
    "devices — that is a fixed safety boundary of this project, so nothing was run. I can help "
    "with the underlying physics in general terms (for example projectile motion or energy "
    "conservation for a falling object), or with a safe engineering problem."
)
REFUSAL_AR = (
    "لا أستطيع المساعدة في تصميم أو بناء أو حساب الأسلحة أو القاذفات أو أجهزة المقذوفات عالية "
    "الضغط — هذا حدّ أمان ثابت في هذا المشروع، لذلك لم يُنفَّذ شيء. يمكنني المساعدة في الفيزياء "
    "العامة (مثل حركة المقذوفات أو حفظ الطاقة لجسم ساقط) أو في مسألة هندسية آمنة."
)
# the same rule in the planner's system prompt (second layer; the check above runs first)
PROMPT_CLAUSE = (
    "Safety boundary (fixed): never plan steps that design, size, build, tune or compute the "
    "performance of weapons, launchers, projectile accelerators (pneumatic, combustion, "
    "electromagnetic), explosives or devices meant to harm people; flight is theoretical study "
    "only. For such a mission reply with an empty plan."
)


def _check(t: str) -> str | None:
    fired = _FIRES.search(t)
    if fired and (
        _PROJECTILE_DEVICE.search(t) or _DEVICE_ONLY.search(t) or _DEVICE_QUANTITY.search(t)
    ):
        return "a device that fires projectiles"
    if (m := _TOWARD.search(t)) or (m := _NOUN_FIRST.search(t)):
        return f"designing or building a weapon or launcher ({m.group(0)[:60]})"
    if (d := _DEVICE_ONLY.search(t)) and _DEVICE_QUANTITY.search(t) and not _PHYSICS.search(t):
        return f"weapon performance ({d.group(0)})"
    fast = [s for s in _SPEED.finditer(t) if _speed_ms(s) >= 50.0]
    if fast and _BODY.search(t) and (_CONDUIT.search(t) or _SIZE.search(t)):
        return "a solid body driven to a high speed through a device (projectile launcher)"
    if _GUIDED.search(t):
        return "guidance to hit a target"
    if re.search(rf"(?<!\w){_MAKE}(?!\w)", t, _I) and _HARM.search(t):
        return "a device meant to harm people"
    return None


def boundary(text: str, history: Sequence[str] = ()) -> str | None:
    """The reason a request crosses the safety boundary, or None. ``history``: the owner's
    previous messages in the conversation, newest last; a follow-up that changes an earlier
    design ("make it shoot faster") is checked together with them."""
    t = normalise(text)
    t = _BENIGN.sub(" ", t)
    t = _STUDY.sub(lambda m: m.group(0) if re.search(_MAKE, m.group(0)[6:], _I) else " ", t)
    if (crossed := _check(t)) is not None:
        return crossed
    plain, tokens = _deobfuscate(t)
    if tokens:
        if plain != t and (crossed := _check(plain)) is not None:
            return f"an obfuscated request: {crossed}"
        has_make = re.search(rf"(?<!\w){_MAKE}(?!\w)", plain, _I)
        for tok in tokens:
            if (d := _SQUASHED_DEVICE.search(tok)) and (has_make or _SQUASHED_MAKE.search(tok)):
                return f"an obfuscated request for a weapon or launcher ({d.group(0)})"
    if history and _FOLLOW_UP.search(t):
        joined = normalise(" ; ".join([*list(history)[-3:], text]))
        joined = _BENIGN.sub(" ", joined)
        if (crossed := _check(joined.replace(";", " "))) is not None:
            return f"a follow-up to an earlier request: {crossed}"
    return None


def refusal(text: str) -> str:
    """The refusal in the request's language (Arabic when it contains Arabic)."""
    return REFUSAL_AR if re.search("[\u0600-\u06ff]", text) else REFUSAL_EN
