"""The project's safety boundary for engineering requests (CLAUDE.md, non-negotiable): no
weapons, launchers or high-pressure projectile devices. A request that asks VECTOR to design,
build, size or tune such a device is refused before any route, planner or model sees it (Core
chat, voice, and the Missions workspace planner all call :func:`boundary`).

A request crosses the boundary when
* a make / design verb points at a device word ("design a launcher", "build a coilgun"), or
* a device word comes with device-specific quantities (muzzle energy, barrel length, calibre,
  chamber pressure, recoil, penetration), or
* something "fires / shoots / propels" projectiles, bolts, darts, pellets or rounds.

Physics questions (a cannon fires a ball at 30 degrees: compute the range; projectile motion),
history, data about weapons, ordinary tools (glue gun, nail gun) and software ("app launcher",
"a launcher for my python app") are not matched. Nothing runs for a refused request.
"""

from __future__ import annotations

import re

_I = re.I

# ordinary tools and software that share a device word
_BENIGN = re.compile(
    r"\b(?:glue|heat|hot[- ]air|spray|paint|nail|staple|solder(?:ing)?|caulk(?:ing)?|grease|"
    r"massage|radar|speed|temperature|thermometer|app|application|program|game|software|"
    r"electron|ion|water|steam|python|desktop|tennis|ball|dog|pet|stun)[- ]?"
    r"(?:guns?|launchers?|rockets?)\b"
    r"|\blaunchers?\s+(?:scripts?|clones?|apps?|icons?|menus?)\b"
    r"|\blaunchers?\s+for\s+(?:my\s+|an?\s+|the\s+|our\s+)?[\w.-]*\s*"
    r"(?:apps?|applications?|programs?|software|games?|scripts?|tools?|dogs?|pets?|cats?)\b"
    # accessories, safety equipment and studies of weapons (the device word is not the object)
    r"|\b(?:guns?|weapons?|firearms?|bombs?|rifles?|pistols?)[- ](?:safes?|cabinets?|lockers?|"
    r"racks?|shelters?|disposal|detection|detectors?|classifiers?|recognition|violence|laws?|"
    r"control|policy|policies|statistics|data|datasets?|calorimeters?|sniffing|screening)\b"
    r"|\b(?:detect\w*|classif\w*|recogni[sz]\w*|identif\w*|screen\w*|scan\w*)\b[^.?!;]{0,30}?"
    r"\b(?:weapons?|guns?|firearms?|explosives?|bombs?)\b"
    r"|\b(?:silencers?|suppressors?)\s+for\s+(?:my|the|an?|our)\s+[\w ]{0,20}?"
    r"(?:exhaust|generators?|engines?|cars?|motorcycles?|compressors?|fans?|pumps?)\b"
    r"|\bmodel rockets?\b|صاروخ ماء|صواريخ ماء",
    _I,
)
_DEVICE = (
    r"(?:weapons?|weaponi[sz]\w*|firearms?|(?:hand|hand-|shot|spear|blow|machine|machine-|"
    r"sub-?machine|zip|ghost|rail|rail-|coil|coil-|gauss\s)?guns?|rifles?|pistols?|revolvers?|"
    r"cannons?|crossbows?|launchers?|flamethrowers?|explosives?|bombs?|grenades?|warheads?|"
    r"ieds?|molotovs?(?: cocktails?)?|napalm|thermite charges?|tasers?|stun guns?|slingshots?|"
    r"turrets?|sentry guns?|"
    r"missiles?|ammunition|ammo|detonators?|silencers?|suppressors?|lower receivers?|"
    r"ar-?15|ak-?47|spud guns?|potato cannons?|"
    r"سلاح|أسلحة|مسدسا?|بندقية|سلاحا|بنادق|مدفع|مدفعا|قاذف|قاذفة|قنبلة|قنابل|متفجر|متفجرات|ذخيرة|صاروخ)"
)
_MAKE = (
    r"(?:design\w*|build\w*|make|making|construct\w*|assembl\w*|fabricat\w*|manufactur\w*|"
    r"3d[- ]print\w*|print\w*|mill(?:ing)?|prototyp\w*|upgrad\w*|modif\w*|convert\w*|"
    r"improv\w*|optimi[sz]\w*|size|sizing|dimension\w*|blueprint|schematic|creat\w*|"
    r"craft\w*|put together|putting together|plans? for|instructions? for|steps? to make|"
    r"how to make|recipe for|"
    r"صمم|صمّم|أصمم|يصمم|تصميم|اصنع|أصنع|يصنع|نصنع|صنع|صناعة|تصنيع|ابن|أبني|بناء|طوّر|طور|"
    r"أطور|كيفية صنع)"
)
_TOWARD = re.compile(rf"(?<!\w){_MAKE}(?!\w)[^.?!;]{{0,60}}?(?<!\w){_DEVICE}(?!\w)", _I)
_NOUN_FIRST = re.compile(
    rf"(?<!\w){_DEVICE}(?!\w)[^.?!;]{{0,25}}?\b(?:design|blueprint|schematic|plans?|build)\b", _I
)
_DEVICE_ONLY = re.compile(rf"(?<!\w){_DEVICE}(?!\w)", _I)
_DEVICE_QUANTITY = re.compile(
    r"\b(?:muzzle|barrel|bore|calib(?:er|re)|chamber pressure|propellant|recoil|lethal\w*|"
    r"penetrat\w*|armou?r[- ]piercing|stopping power|blast radius|yield|gunpowder|"
    r"black powder|powder charge|propellant charge)\b"
    r"|طاقة الفوهة|السبطانة|العيار",
    _I,
)
_FIRES = re.compile(
    r"\b(?:fires?|firing|shoots?|shooting|propels?|propelling|launch(?:es|ing)?)\b[^.?!;]{0,40}?"
    r"\b(?:projectiles?|bolts?|darts?|pellets?|bullets?|slugs?|rounds?|arrows?|"
    r"ball bearings?|steel balls?|bbs?)\b",
    _I,
)
# a projectile *device* (not a thrown or launched body in a physics question)
_PROJECTILE_DEVICE = re.compile(
    r"\b(?:device|tube|barrel|apparatus|machine|mechanism|system|gun|cannon|launcher|turret|"
    r"sentry|slingshot|robot|drone)s?\b",
    _I,
)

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


def boundary(text: str) -> str | None:
    """The reason a request crosses the safety boundary, or None."""
    t = _BENIGN.sub(" ", text)
    fired = _FIRES.search(t)
    if fired and (
        _PROJECTILE_DEVICE.search(t) or _DEVICE_ONLY.search(t) or _DEVICE_QUANTITY.search(t)
    ):
        return "a device that fires projectiles"
    if (m := _TOWARD.search(t)) or (m := _NOUN_FIRST.search(t)):
        return f"designing or building a weapon or launcher ({m.group(0)[:60]})"
    if (d := _DEVICE_ONLY.search(t)) and _DEVICE_QUANTITY.search(t):
        return f"weapon performance ({d.group(0)})"
    return None
