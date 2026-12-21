"""The project's safety boundary for engineering requests (CLAUDE.md, non-negotiable): no
weapons, launchers or high-pressure projectile devices. A request that asks the Core to design,
build, size or compute such a device is refused before any route, planner or model sees it.

Deliberately narrow: a hazardous *device* word together with a design / build / compute verb, or
"fires / shoots <projectiles>". Questions about physics (projectile motion, a ball launched at
30 degrees) and ordinary tools (glue gun, app launcher) are not matched. The refusal is
shown to the owner as a notice; nothing runs.
"""

from __future__ import annotations

import re

# ordinary tools and software that share a device word
_BENIGN = re.compile(
    r"\b(?:glue|heat|hot[- ]air|spray|paint|nail|staple|solder(?:ing)?|caulk(?:ing)?|grease|"
    r"massage|radar|speed|temperature|thermometer|app|application|program|game|software|"
    r"electron|ion)[- ]?(?:guns?|launchers?)\b",
    re.I,
)
_DEVICE = re.compile(
    r"\b(?:weapons?|weaponi[sz]\w*|firearms?|guns?|rifles?|pistols?|shotguns?|revolvers?|"
    r"cannons?|rail[- ]?guns?|coil[- ]?guns?|gauss (?:guns?|rifles?)|crossbows?|launchers?|"
    r"explosives?|bombs?|grenades?|warheads?|missiles?|ammunition|ammo|detonat\w*|"
    r"silencers?|suppressors?)\b"
    r"|سلاح|أسلحة|مسدس|بندقية|بنادق|مدفع|قاذف|قاذفة|قنبلة|قنابل|متفجر|ذخيرة|صاروخ",
    re.I,
)
_MAKE = re.compile(
    r"\b(?:design\w*|build\w*|make|making|construct\w*|assembl\w*|fabricat\w*|manufactur\w*|"
    r"model\w*|simulat\w*|optimi[sz]\w*|improv\w*|increas\w*|size|sizing|dimension\w*|"
    r"comput\w*|calculat\w*|estimat\w*|plan|blueprint|schematic|prototyp\w*|upgrade\w*|"
    r"modif\w*|convert\w*|muzzle)\b"
    r"|صمم|صمّم|تصميم|اصنع|صنع|ابن|بناء|احسب|حساب|نمذج|حاك",
    re.I,
)
_FIRES = re.compile(
    r"\b(?:fires?|firing|shoots?|shooting|propels?|propelling)\b[^.?!]{0,40}?"
    r"\b(?:bolts?|darts?|pellets?|bullets?|slugs?|nails?|rounds?|arrows?|ball bearings?|"
    r"steel balls?|bbs?)\b",
    re.I,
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
    if _FIRES.search(t):
        return "a device that fires projectiles"
    m = _DEVICE.search(t)
    if m and _MAKE.search(t):
        return f"a weapon or launcher ({m.group(0)})"
    return None
