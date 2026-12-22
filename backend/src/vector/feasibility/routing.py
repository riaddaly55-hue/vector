"""Which principle model, if any, fits a concept described in free text.

A verdict such as "inconsistent with physical law" must never come from a chance word. So:

* a model or a law screen runs only on a specific phrase, matched on whole words;
* the words before a phrase are checked for a negation ("not a fusion reactor");
* descriptions of software, print, games or decoration never trigger either;
* anything weaker only yields *suggestions*, and the concept stays unclassified until the user
  picks a model.
"""

from __future__ import annotations

import re

# Arabic words may carry the prefixes و / ف / ب / ل / ك and the article ال
_AR = r"(?<!\w)(?:[وفبلك]?ال|[وفبلك])?"


def _rx(*patterns: str) -> re.Pattern[str]:
    return re.compile("|".join(f"(?:{p})" for p in patterns), re.IGNORECASE)


def _w(p: str) -> str:
    return rf"\b(?:{p})\b"


_DEVICE = (
    "generator|machine|engine|motor|device|source|battery|drive|turbine|reactor|magnet|power plant"
)

STRONG: dict[str, re.Pattern[str]] = {
    "power_source": _rx(
        _w(
            r"fusion[- ](?:reactor|power(?:ed)?|generator|core|energy|battery|plant|drive|engine|"
            r"device|cell)s?"
        ),
        _w(r"(?:nuclear|cold|d-?t|deuterium(?:[- ]tritium)?|thermonuclear|magnetic) fusion"),
        _w(r"(?:powered|driven|power|energy) (?:by|from|using) (?:\w+ )?fusion"),
        _w(r"tokamak|stellarator|arc reactor"),
        _AR + r"اندماج(?:ي|ية|\s+نووي)?(?!\w)",
    ),
    "flight": _rx(
        _w(
            r"jet[- ]?packs?|flight packs?|flying backpacks?|jet suits?|flying suits?|"
            r"flight suits? with (?:\w+ )?(?:fans|jets|thrusters|rotors)|hover packs?|"
            r"rocket belts?|backpack helicopters?|"
            r"personal flight (?:pack|device|system|machine|vehicle|suit|unit)"
        ),
        _w(
            r"(?:backpack|suit|boots|belt|harness)\b.{0,30}\b(?:lets?|allows?|makes?)\b.{0,20}\b"
            r"(?:people|person|human|wearer|pilot|user|me|you|man|someone)\b.{0,12}\b(?:fly|hover)"
        ),
        _AR + r"(?:حقيبة\s+(?:ال)?طيران|حزمة\s+(?:ال)?نفاثة|طيران\s+(?:ال)?شخصي)",
    ),
    "protective": _rx(
        _w(
            r"(?:self|auto)[- ]?(?:healing|repairing|mending|regenerating)\b(?:[\w, -]{0,25})\b"
            r"(?:armou?r|vests?|protective (?:plate|panel|suit|shell)s?|shields?|body plates?)"
        ),
        _w(
            r"(?:armou?r|protective (?:plate|panel|suit|shell)s?)\b.{0,30}\b(?:(?:heals?|repairs?|"
            r"mends?|regenerates?) itself|self[- ]?(?:heal|repair)\w*|regenerat\w+)"
        ),
        _AR + r"درع\b.{0,20}ذاتي",
    ),
    "adhesive_fibre": _rx(
        _w(
            r"(?:adhesive|sticky|self-adhesive|gecko(?:[- ](?:like|inspired))?)(?: \w+)? "
            r"(?:fib(?:re|er)|thread|silk|filament|strand|cord)s?"
        ),
        _w(r"(?:fib(?:re|er)|thread|silk|filament)s?\b.{0,20}\b(?:sticks?|adheres?|bonds?) to"),
        _AR + r"(?:ألياف|ليف|خيط|حرير)\s+(?:ال)?لاصق",
    ),
    "display": _rx(
        _w(
            r"hologra(?:m|phic) (?:\w+ )?(?:displays?|projectors?|projections?|interfaces?|"
            r"screens?|user interface|table)"
        ),
        _w(r"(?:mid-?air|volumetric|floating|in-air) (?:\w+ )?(?:displays?|images?|holograms?)"),
        _w(r"hologra(?:m|phic image)s?\b.{0,25}\b(?:in (?:mid-?|empty |thin |the )?air|floating)"),
        _AR + r"(?:هولوغرام|هولوغرافي(?:ة)?|هولوجرام)(?!\w)",
    ),
}

# Real technologies that contain a strong phrase but obey different physics or need another model.
EXCEPT: dict[str, re.Pattern[str]] = {
    "power_source": _rx(_w(r"welding|splic(?:er|ing)|bonding|protein|spinal|cuisine|music|sensor")),
    "flight": _rx(_w(r"insurance|booking|butterfly|insect|bird")),
    "protective": _rx(_w(r"cables?|network|firewall|cluster")),
    "adhesive_fibre": _rx(_w(r"optics?|terrarium|carpet|tape")),
    "display": _rx(
        _w(
            r"windscreens?|windshields?|head-?up|hud|glasses|headsets?|goggles|waveguides?|foil|"
            r"fans?|storage|stickers?|microscop\w+|sights?|foam|fog|smoke|mist|pepper'?s ghost"
        )
    ),
}

# Loose words: they never decide, they only offer a model to the user.
HINTS: dict[str, re.Pattern[str]] = {
    "power_source": _rx(
        _w(r"fusion|plasma|reactor|power source|power core|energy core|energy source"),
        _AR + r"(?:مفاعل|مصدر\s+(?:ال)?طاقة)(?!\w)",
    ),
    "flight": _rx(
        _w(r"fly|flying|flight|hover\w*|levitat\w+|thrusters?|wings?"),
        _AR + r"(?:طيران|تحليق)(?!\w)",
        r"(?<!\w)يطير(?!\w)",
    ),
    "protective": _rx(
        _w(r"armou?r(?:ed)?|bulletproof|protective|self[- ]?(?:healing|repairing)"),
        _AR + r"(?:درع|واقي)(?!\w)",
        r"ذاتي\s+الإصلاح",
    ),
    "adhesive_fibre": _rx(
        _w(r"adhesives?|sticky|gecko|silk|web"),
        _AR + r"(?:لاصق|ألياف|حرير)(?!\w)",
    ),
    "display": _rx(
        _w(r"hologra\w+|3d displays?|floating (?:screen|image)|projection"),
        _AR + r"شاشة(?!\w)",
    ),
}

LAWS: dict[str, re.Pattern[str]] = {
    "energy": _rx(
        _w(r"perpetual[- ]motion|perpetu+m mobile"),
        _w(
            r"(?:100 ?(?:%|percent)|perfectly)[- ]efficien(?:t|cy) "
            r"(?:heat|steam|car|thermal) engines?"
        ),
        _w(
            r"(?:heat|steam|thermal|car) engine\b.{0,30}\b(?:100 ?(?:%|percent)|perfectly)[- ]"
            r"efficien(?:t|cy)"
        ),
        _w(
            r"(?:generator|machine|motor|engine|battery)s?\b.{0,12}\b"
            r"(?:power|charg|driv|run)(?:s|es|ing) itself"
        ),
        _w(
            r"(?:runs?|works?|turns?|spins?|operates?|running) without (?:any |an? )?"
            r"(?:energy|power|fuel)(?: source| input| supply)(?! from)"
        ),
        _w(
            r"(?:heat|steam|thermal) engines? (?:with|at|of) (?:an? )?(?:efficiency of )?"
            r"100 ?(?:%|percent)"
        ),
        _w(
            r"water[- ](?:fuell?ed (?:cars?|engines?)|powered cars?)|(?:runs?|running) on "
            r"(?:only |just |tap |plain )?water (?:alone|instead of (?:petrol|gasoline|fuel))"
        ),
        _w(r"over-?unity"),
        _w(rf"(?:free|infinite|endless|unlimited|limitless)[- ]energy (?:\w+ )?(?:{_DEVICE})s?"),
        _w(
            r"(?:creat|mak|generat|produc|giv|deliver)(?:es?|ing) (?:\w+ )?(?:energy|power|"
            r"electricity) (?:from|out of) nothing"
        ),
        _w(
            r"more (?:energy|power|electricity) (?:out )?than (?:it |they )?(?:uses?|consumes?|"
            r"takes? in|receives?|is put in|goes in|you put in|its input|the input)"
        ),
        _w(
            r"(?:no|without(?: any)?|zero|needs no|never needs) (?:fuel|energy|power|energy input|"
            r"power source|recharging)\b.{0,25}\b(?:runs?|works?|turns?|spins?|moves?)?\s?"
            r"(?:forever|indefinitely|eternally)"
        ),
        _w(
            r"(?:runs?|works?|turns?|spins?) (?:forever|indefinitely|eternally)\b.{0,25}\b"
            r"(?:no|without(?: any)?|zero) (?:fuel|energy|power|input|source|recharging)"
        ),
        _AR + r"حركة\s+(?:ال)?(?:دائمة|أبدية)",
        r"أبدية\s+(?:ال)?حركة",
        _AR + r"طاقة\s+(?:لا\s+نهائية|من\s+(?:(?:ال)?عدم|لا\s*شيء))",
        _AR + r"(?:محرك|سيارة)\s+(?:[تي]عمل|[تي]سير)\s+ب(?:ال)?ماء",
        _AR + r"محرك\s+(?:حراري\s+)?بكفاءة\s+(?:100|١٠٠)\s*[%٪]",
    ),
    "momentum": _rx(
        _w(
            r"reactionless (?:\w+ )?(?:drives?|thrusters?|engines?|propulsion|motors?|"
            r"space-?(?:ships?|crafts?)|rockets?)"
        ),
        r"^\W*(?:an? |the )?reactionless propulsion\W*$",
        _w(
            r"(?:space|rocket|star-?ship) ?(?:\w+ )?(?:drives?|engines?|thrusters?|propulsion) "
            r"(?:without|that needs no|with no|using no) (?:any )?(?:propellant|reaction mass)"
        ),
        _w(r"em-?drive"),
        _w(
            r"(?:propellant-?less|propellant-free) (?:\w+ )?(?:thrusters?|drives?|engines?|"
            r"propulsion|rockets?)"
        ),
        _w(r"inertial (?:drives?|propulsion|thrusters?)"),
        _AR + r"محرك\s+بلا\s+رد\s+فعل",
    ),
    "gravity": _rx(
        _w(
            r"anti-? ?gravity (?:\w+ )?(?:belts?|boots?|engines?|drives?|devices?|vehicles?|"
            r"crafts?|cars?|platforms?|generators?|suits?|ships?|machines?|propulsion|fields?|"
            r"thrusters?|hoverboards?|shoes|discs?)"
        ),
        r"^\W*(?:an? |the )?anti-? ?gravity\W*$",
        _w(r"gravity (?:shield(?:ing)?|cancell?(?:er|ing|ation)|blocker)"),
        _w(
            r"(?:shield(?:s|ing)?|cancell?(?:s|ing)?|block(?:s|ing)?|revers(?:es?|ing)|"
            r"(?:switch|turn)(?:es|s|ing)? off) gravity"
        ),
        _AR + r"مضاد(?:ة)?\s+(?:ل)?(?:ل|ال)?جاذبية",
        _AR + r"عازل\s+(?:ال)?جاذبية",
    ),
    "light_speed": _rx(
        _w(r"(?:faster|quicker)[- ]than[- ](?:the speed of )?light"),
        _w(r"ftl (?:drives?|travel|ships?|engines?|comm\w*|signals?|messag\w+|propulsion)"),
        _w(
            r"(?:quantum )?entanglement(?:-based)? (?:communicators?|radios?|phones?|telephones?|"
            r"telegraphs?|messengers?|walkie-?talkies?)"
        ),
        _w(
            r"instant(?:aneous)? (?:\w+ )?(?:communicat\w+|messag\w+|signal\w*) (?:across|between|"
            r"over) (?:\w+ )?(?:stars?|planets?|galax\w+|light[- ]years?)"
        ),
        _w(
            r"instant(?:aneous)? (?:\w+ )?communicat\w+ (?:with|to|from) (?:the |a )?(?:mars|"
            r"venus|jupiter|saturn|pluto|moon|(?:other |distant )?(?:planets?|stars?|galax\w+))"
        ),
        _w(r"warp (?:drives?|engines?|ships?)"),
        _w(r"hyperdrives?"),
        _w(r"superluminal (?:travel|signals?|comm\w*|ships?|messag\w+)"),
        _AR + r"أسرع\s+من\s+(?:سرعة\s+)?(?:ال)?ضوء",
        _AR + r"محرك\s+(?:ال)?(?:التواء|اعوجاج)",
    ),
}

# a named natural source closes the energy balance ("runs forever" then means "while the sun
# shines"); it does not excuse a claim of perpetual motion or of energy from nothing
_SOURCE = _rx(
    _w(
        r"solar|sun(?:light)?|wind|tidal|tides?|waves?|geothermal|hydro\w*|mills?|water-?wheels?|"
        r"heat pumps?|cop|air condition\w*|radioisotope|betavoltaic|nuclear|photovoltaic"
    ),
)
_NO_EXCUSE = _rx(_w(r"perpetual|perpetuum|over-?unity|from nothing|out of nothing"))

LAW_EXCEPT: dict[str, re.Pattern[str]] = {
    "momentum": _rx(_w(r"sails?|tethers?|beamed|laser|photon|magnetic|maglev|rail|navigation")),
    "gravity": _rx(_w(r"treadmills?|yoga|hammocks?|chairs?|racers?|physiotherapy|simulat\w+")),
    "light_speed": _rx(_w(r"cherenkov|phase velocity|expansion of (?:space|the universe)")),
}

# Not a physical device making the claim: software, media, decoration, food, study.
_NOT_DEVICE = _rx(
    _w(
        r"apps?|software|plug-?ins?|website|spreadsheet|calculators?|simulators?|simulation|games?|"
        r"toys?|books?|novels?|films?|movies?|posters?|stickers?|prints?|paintings?|cuisine|"
        r"cook(?:ing|book)|recipes?|costumes?|cosplay|debunk\w*|history of|documentary|museum|"
        r"lecture|course|perturbation|gibbs|helmholtz"
    ),
    _AR + r"(?:تطبيق|برنامج|لعبة|كتاب|فيلم|ملصق)(?!\w)",
)

_NEGATION = _rx(
    r"\b(?:not|isn't|is not|no|without|non|never|instead of|rather than|replaces?|unlike)"
    r"(?:[- ](?:an?|the|any|really|actually))?[- ]*(?:\w+[- ]+){0,2}$",
    r"(?<!\w)(?:ليس|ليست|بدون|بلا|غير)\s+(?:\w+\s+){0,2}$",
)


# "like in the ... films", "based on the novel by ...": where an idea comes from, not what it is
_ORIGIN = re.compile(
    r"\b(?:like|as|seen|just as|based on|inspired by|taken from|from)\b[^.;]{0,60}?\b(?:films?|"
    r"movies?|novels?|books?|games?|comics?|series|cartoons?|anime|stor(?:y|ies))\b[^.;,]*",
    re.IGNORECASE,
)


def _plain(concept: str) -> str:
    """The description in lower case without the work of fiction it names as its origin."""
    return _ORIGIN.sub(" ", concept).lower()


def _hits(rx: re.Pattern[str], text: str) -> list[str]:
    """Matches that are not negated by the words just before them."""
    out = []
    for m in rx.finditer(text):
        if not _NEGATION.search(text[max(0, m.start() - 40) : m.start()]):
            out.append(" ".join(m.group(0).split()))
    return list(dict.fromkeys(out))


def route(concept: str) -> tuple[str | None, list[str], list[str]]:
    """(model or None, phrases that matched, models to suggest)."""
    text = _plain(concept)
    device = not _NOT_DEVICE.search(text)
    found: dict[str, list[str]] = {}
    for cat, rx in STRONG.items():
        hits = _hits(rx, text)
        if hits and device and not (cat in EXCEPT and EXCEPT[cat].search(text)):
            found[cat] = hits
    if len(found) == 1:
        cat, hits = next(iter(found.items()))
        return cat, hits, []
    # none, or several at once ("a fusion-powered jetpack"): the user decides
    if not device:
        return None, [], []
    hints = [c for c, rx in HINTS.items() if c in found or _hits(rx, text)]
    return None, [], hints


def law_screen(concept: str) -> tuple[str, str] | None:
    """(law key, matched phrase) when the description claims a violation of a physical law."""
    text = _plain(concept)
    if _NOT_DEVICE.search(text):
        return None
    for key, rx in LAWS.items():
        hits = _law_hits(key, rx, text)
        if hits:
            return key, hits[0]
    return None


def _law_hits(key: str, rx: re.Pattern[str], text: str) -> list[str]:
    if key in LAW_EXCEPT and LAW_EXCEPT[key].search(text):
        return []
    if key == "energy" and _SOURCE.search(text) and not _NO_EXCUSE.search(text):
        return []
    return _hits(rx, text)


def named(rx: re.Pattern[str], concept: str) -> str | None:
    """The phrase, when a device description names it without a negation."""
    text = _plain(concept)
    hits = [] if _NOT_DEVICE.search(text) else _hits(rx, text)
    return hits[0] if hits else None
