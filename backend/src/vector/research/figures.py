"""Values reported by sources for the property asked about, and how well the sources agree.

Pure rules on the normalised text of the retrieved documents. A value counts when

* a sentence holds a number whose unit fits the property ("strength": MPa, not mm),
* the property named nearest to the number is the one asked about ("yield strength of 900 MPa
  and fatigue strength of 550 MPa" gives 550), and
* the subject is named in the sentence or the one before it, or the source is about it.

Every value keeps its sentence, page and the conditions named with it. Values are never
averaged into a "true" value: the answer states the range, the middle of the sources' own middles
and a confidence that follows a written rule. Lists read with "respectively", graphs, tables and
pictures are not read; this is stated with the result."""

from __future__ import annotations

import re
import statistics
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from typing import Any

from vector.research import normalize, relevance, units
from vector.research.models import ResearchSpec


@dataclass(frozen=True)
class Property:
    name: str
    words: str  # pattern
    kinds: tuple[str, ...]


def _p(name: str, words: str, *kinds: str) -> Property:
    return Property(name, words, kinds)


#: properties told apart; the more special ones first
PROPERTIES = [
    _p("fatigue strength", r"fatigue (?:strengths?|limits?|resistance|endurance)|endurance limits?"
       r"|fatigue[- ]endurance", "stress"),
    _p("yield strength", r"yield(?:ing)? (?:strengths?|stress(?:es)?|points?)|proof (?:strengths?|"
       r"stress(?:es)?)|\bYS\b|σ\s?(?:y|0\.2)\b", "stress"),
    _p("tensile strength", r"tensile strengths?|ultimate strengths?|\bUTS\b|breaking (?:strengths?|"
       r"stress)|fracture strengths?|intrinsic strengths?", "stress"),
    _p("compressive strength", r"compressi(?:ve|on) strengths?|crushing strengths?", "stress"),
    _p("flexural strength", r"(?:flexural|bending) strengths?|modul(?:us|i) of rupture", "stress"),
    _p("shear strength", r"(?:shear|adhesi(?:ve|on)|bond(?:ing)?) strengths?", "stress"),
    _p("shear modulus", r"shear modul(?:us|i)|modul(?:us|i) of rigidity", "stress"),
    _p("bulk modulus", r"bulk modul(?:us|i)", "stress"),
    _p("elastic modulus", r"(?:young[’'`]?s?|elastic(?:ity)?|tensile|e)[- ]modul(?:us|i)|"
       r"modul(?:us|i) of elasticity|(?:elastic )?stiffness", "stress"),
    _p("residual stress", r"residual stress(?:es)?", "stress"),
    _p("stress amplitude", r"stress (?:amplitudes?|levels?|ranges?)|(?:maximum|applied|mean|"
       r"alternating) stress(?:es)?", "stress"),
    _p("pressure", r"pressures?", "stress"),
    _p("fracture toughness", r"(?:fracture )?toughness|K\s?_?I?c\b|critical stress intensity",
       "toughness"),
    _p("hardness", r"(?:micro)?hardness", "hardness", "stress"),
    _p("thermal conductivity", r"(?:thermal|heat) conductivit(?:y|ies)|thermal conductance",
       "heat conductivity"),
    _p("heat transfer coefficient", r"heat[- ]transfer coefficients?", "heat transfer"),
    _p("specific heat", r"specific heats?|heat capacit(?:y|ies)", "heat capacity"),
    _p("thermal expansion", r"thermal expansion|expansion coefficients?|\bCTE\b", "expansion"),
    _p("electrical conductivity", r"(?:electric(?:al)?|ionic|electronic|ion)[- ]"
       r"conductivit(?:y|ies)|conductivit(?:y|ies)", "electric conductivity"),
    _p("electrical resistivity", r"resistivit(?:y|ies)", "resistivity"),
    _p("melting point", r"melting (?:points?|temperatures?)|liquidus|melts?(?= (?:at|near)\b)",
       "temperature"),
    _p("glass transition temperature", r"glass[- ]transition(?: temperatures?)?|\bT\s?g\b",
       "temperature"),
    _p("transition temperature", r"(?:critical|superconducting|transition) temperatures?|\bT\s?c\b",
       "temperature"),
    _p("band gap", r"band[- ]?gaps?", "photon energy"),
    _p("power conversion efficiency", r"(?:power[- ]conversion|conversion|cell|solar[- ]cell) "
       r"efficienc(?:y|ies)|\bPCEs?\b", "share"),
    _p("efficiency", r"efficienc(?:y|ies)", "share"),
    _p("energy density", r"(?:specific energ(?:y|ies)|(?:gravimetric )?energy densit(?:y|ies))",
       "specific energy", "energy per volume"),
    _p("specific capacity", r"(?:specific|reversible|discharge|charge|theoretical|initial|"
       r"gravimetric) capacit(?:y|ies)", "specific capacity"),
    _p("power density", r"(?:specific power|power densit(?:y|ies)|power[- ]to[- ]weight)",
       "specific power"),
    _p("current density", r"current densit(?:y|ies)", "current density"),
    _p("dielectric strength", r"(?:dielectric|breakdown) (?:strengths?|fields?)", "field"),
    _p("surface area", r"(?:specific )?surface areas?", "surface area"),
    _p("surface energy", r"surface (?:energ(?:y|ies)|tensions?)|interfacial energ(?:y|ies)|"
       r"adhesion energ(?:y|ies)", "surface energy"),
    _p("activation energy", r"activation energ(?:y|ies)", "molar energy", "photon energy"),
    _p("viscosity", r"viscosit(?:y|ies)", "viscosity"),
    _p("density", r"(?:mass |bulk )?densit(?:y|ies)", "density"),
    _p("porosity", r"porosit(?:y|ies)", "share"),
    _p("elongation", r"elongations?(?: at break| to failure)?|ductilit(?:y|ies)|strain at break|"
       r"failure strains?", "share"),
    _p("speed", r"(?:speeds?|velocit(?:y|ies))", "speed"),
    _p("frequency", r"frequenc(?:y|ies)", "frequency"),
    _p("lifetime", r"(?:life ?times?|service life|cycle life|half-li(?:fe|ves))", "time", "cycles"),
    _p("strength", r"strengths?", "stress"),
    _p("modulus", r"modul(?:us|i)", "stress"),
    _p("temperature", r"temperatures?", "temperature"),
    _p("thickness", r"thickness(?:es)?|diameters?|lengths?", "length"),
]  # fmt: skip
_FIND = [(p, re.compile(rf"(?<![A-Za-z])(?:{p.words})(?![A-Za-z])", re.I)) for p in PROPERTIES]
_FORMULA = re.compile(
    r"\b(?:[A-Z][a-z]?\d*(?:\.\d+)?-?){2,}(?:\d|[A-Z])[A-Za-z0-9]*\b|\b\d{3,4}[A-Z]\b"
)
_CITED = re.compile(
    r"\[\s?\d+(?:\s?[,–-]\s?\d+)*\s?\]|\bet al\b|\breported\b|\bhand-?books?\b|\btext-?books?\b|"
    r"\bdata ?sheets?\b|\bliterature\b|\bwell[- ]known\b|\bis known\b|\baccepted value\b|"
    r"\b(?:commonly|typically|usually|previous(?:ly)?)\b", re.I)  # fmt: skip
#: the authors speak of what they did themselves
_FOUND_HERE = re.compile(
    r"\b(?:we|our|ours)\b|\b(?:this|the present|present) (?:work|study|paper|article)\b|"
    r"\b(?:was|were|been|as) (?:\w+ly )?(?:measured|determined|obtained|found|observed|recorded|"
    r"calculated|achieved|reached)\b|\bmeasure(?:d|ments?)\b|"
    r"\b(?:samples?|specimens?|devices?|films?)\b", re.I)  # fmt: skip
#: said of a case that is not real
_NOT_REAL = re.compile(
    r"\bif\b[^.;]{0,80}\b(?:were|was|would|could|had)\b|\b(?:would|suppos(?:e|ing)|imagin(?:e|ing)|"
    r"hypothetical(?:ly)?|assum(?:e|es|ed|ing)|we (?:need|require|want)|(?:is|are) required)\b",
    re.I)  # fmt: skip
_DENIED = re.compile(r"\b(?:not|never|nor|rather than|instead of)\s+(?:\w+\s+){0,2}$", re.I)
#: "a preload of 0.1 MPa", "heated to 100 °C", "printed at 200 bar": another quantity or a setting
_SETTING = re.compile(
    r"\b(?:preloads?|loads?|forces?|bias|setpoint|vacuum)\s+of\s+(?:\w+\s+)?$|"
    r"\b(?:heated|cooled|annealed|printed|aged|dried|tested|cured|held|kept|stored|sintered|pressed|"
    r"deposited|grown|operated|quenched|melted|extruded|moulded|molded)\s+(?:\w+\s+){0,2}"
    r"(?:to|at|from|under|with)\s+(?:about\s+)?$", re.I)  # fmt: skip
_LESS_THAN = re.compile(
    r"\s*(?:lower|higher|less|more|smaller|larger|greater|warmer|colder)\s+than\b"
)
#: made from the subject, but another substance: copper oxide, gallium nitride, silver nanofluid
_COMPOUND = re.compile(
    r"[\s-]+(?:(?:mon|di|tri|tetr|pent|sesqui|per)?(?:oxide|nitride|carbide|boride|sulfide|sulphide|"
    r"phosphide|arsenide|selenide|telluride|antimonide|silicide|fluoride|chloride|bromide|iodide|"
    r"hydride|hydroxide|carbonate|sulfate|sulphate|nitrate|phosphate|acetate|titanate|silicate|"
    r"niobate)|alloy|nano-?fluid|steel|bronze|brass|foam|ore|salt|matrix|composite|powder|paste|"
    r"substitute|tungsten|nanowires?|nanoparticles?|nanotubes?)s?\b", re.I)  # fmt: skip
#: "a pad with a thermal conductivity", "copper has a high thermal conductivity", "silver, whose"
#: the first word of a name: "copper", "316L", "4H-SiC", "7075 aluminium", but not "300 K"
_FIRST = r"(?:\d{3,5}\s+(?=[^\W\d]{4}))?(?=[\w-]*[^\W\d])\w"
_HOLDER = re.compile(
    rf"(?:^|[\s(])(?P<who>{_FIRST}[\w.-]*(?:[ ]+\w[\w.-]*){{0,4}})\s*(?:,\s*)?\s"
    r"(?:with|having|has|have|had|shows?|showed|exhibits?|exhibited|possess(?:es|ed)?|offers?|whose|"
    r"reach(?:es|ed)|"
    r"(?:which|that)\s+(?:has|have|had|shows?)|of\s+which\s+the)\s+"
    r"(?:(?:an?|the|its|their)\s+)?(?:(?!(?:and|or|but|whose|with|has|have|had|having|which|that|of)\b)"
    r"[\w-]+\s+){0,3}$", re.I)  # fmt: skip
_GENITIVE = re.compile(
    rf"(?P<who>{_FIRST}[\w.-]*(?:[ ]+\w[\w.-]*){{0,2}})['’]s?\s+(?:[\w-]+\s+){{0,2}}$"
)
_THAN = re.compile(
    r"\b(?:than|compared\s+(?:to|with)|versus|vs\.?|relative\s+to|exceeds|unlike)\s+(?:(?:that|those)\s+"
    r"of\s+)?(?:(?:the|an?|pure|bulk|conventional|ordinary|common)\s+)*"
    r"(?P<who>[^\W\d][\w-]*(?:\s+[^\W\d][\w-]*)?)", re.I)  # fmt: skip
_CUT = re.compile(
    r"(?<![\w-])(?:an?|the|of|in|on|by|to|for|from|through|into|onto|and|or|but|is|are|was|were|be|as|at|that|"
    r"which|with|using|use|used|than|between|under|over|its|their|this|these|we|our|both|each|"
    r"such)(?![\w-])", re.I)  # fmt: skip
_IS_A = re.compile(r"\b(?:is|are|was|were|as|being|remains?)\s+(?:one\s+of\s+)?(?:an?\s+|the\s+)?"
                   r"(?:(?!(?:by|with|to|from|in|on|into|onto|than)\s)[\w-]+\s+){0,3}$"
    , re.I)  # fmt: skip
_LISTED = re.compile(r"\brespectively\b", re.I)
# "an increase of 20 %", "a mean error of 2.6 %", "28 % higher": not a value of the property
_CHANGE = (
    r"(?:increas|decreas|improv|reduc|rais|ris|enhanc|drop|differ|chang|higher|lower|greater|less|"
    r"gain|loss|exceed|boost|contribut|error|MAE|RMSE|deviat|uncertain|accura|scatter|weigh)\w*"
)
_NOT_A_VALUE = re.compile(
    rf"\b{_CHANGE}\s+(?:\w+\s+){{0,3}}(?:by|of|is|was)\s+(?:\w+\s+){{0,2}}$", re.I
)
_NOT_AFTER = re.compile(
    r"^\s?\)?,?\s*(?:relative|absolute|higher|lower|greater|less|more|increase|decrease|improve|"
    r"reduc|enhance|gain|drop|loss|error|of (?:the|its|their)\b|compared|smaller|larger|thick|wide|"
    r"surface|coverage|confidence|humidity|probabil|of\s)",
    re.I,
)
# "3.2, 2.0 and 1.7 MPa": a list for several samples; "between 0 and 39 K"; "10 W/mK at 4.2 K"
_IN_A_LIST = re.compile(r"\d\s*(?:,\s*(?:and\s+)?|\s+and\s+|\s+)$|\bany (?:\w+\s+){1,3}$")
_AT_OF_ANOTHER = re.compile(r"\d[^,;.]{1,20}\sat\s+$")
# "below Tc", "a difference in Tc": the property is named, its value is not given
_ONLY_NAMED = re.compile(r"(?:\b(?:below|above|near|under|over|differences? (?:in|of|between))\s+"
                         r"(?:the\s+|its\s+)?|[Δ∆δ]\s?)$", re.I)  # fmt: skip
# "twice the 8.57 g/cm3 of niobium", "200 °C above that of iron": said of something else
_MEASURE_OF_ANOTHER = re.compile(
    r"\b(?:twice|thrice|half|double|triple|times|compared (?:with|to)|than|versus|vs\.?)\s+"
    r"(?:about\s+|only\s+)?(?:the|its|their)\s+$", re.I)  # fmt: skip
_STEP_FROM = re.compile(
    r"\s*(?:(?:above|below|over|under|beyond)\s+(?:that|those|the\s+value)\b|"
    r"(?:higher|lower|more|less|greater|smaller|larger|hotter|colder|denser|lighter|stronger|"
    r"stiffer)\s+than\b)", re.I)  # fmt: skip
_COMPUTED = re.compile(
    r"\b(?:theor(?:y|etical\w*)|simulat\w+|calculat\w+|predict\w*|comput\w+|limit(?:ing|s)?|"
    r"Shockley|MD|DFT|first[- ]principles|molecular dynamics|estimat\w+|numerical\w*|target\w*)\b",
    re.I,
)
_CONDITIONS = re.compile(
    r"\bR\s?=\s?[-−–]?\s?\d(?:\.\d+)?|"
    r"\b(?:10\s?\^?\s?\d{1,2}|\d(?:\.\d+)?\s?[×x]\s?10\s?\^?\s?\d{1,2}|\d+ million)\s+cycles|"
    r"\b(?:at|near|above|below)\s+(?:room temperature|ambient temperature|"
    r"\d+(?:\.\d+)?\s?(?:°\s?C|K)\b)|"
    r"\b(?:as-?built|as-?printed|as-?fabricated|as-?cast|as-?received|as-?deposited|HIP(?:ed|ped)?|"
    r"hot isostatic(?:ally)? press(?:ing|ed)|heat[- ]treated|annealed|machined|polished|wrought|"
    r"stress[- ]relieved|quenched|tempered|aged|sintered|forged|cold[- ]rolled|single[- ]layer|"
    r"monolayer|bilayer|few-layer|suspended|supported|porous|dense|dry|humid|in vacuum|in air|"
    r"horizontal(?:ly)?|vertical(?:ly)?|(?:ultra)?high[- ]cycle|simulat\w+|calculat\w+|predicted|"
    r"theoretical(?:ly)?|measured|experimental(?:ly)?)\b", re.I
)  # fmt: skip


@dataclass
class Asked:
    """What the question asks for."""

    name: str
    kinds: tuple[str, ...]
    subject: str
    keys: tuple[str, ...]  # words of the subject a sentence must have one of
    all_words: tuple[str, ...] = ()
    accept: set[str] = field(default_factory=set)  # names of properties that count
    aliases: frozenset[str] = frozenset()  # short names a paper gives the subject ("PDMS")

    def named_in(self, words: Iterable[str]) -> bool:
        have = set(words)
        return all(k in have for k in self.keys) or bool(self.aliases & have)

    def learn(self, text: str) -> Asked:
        """With the short names this text introduces: "magnesium diboride (MgB2)"."""
        got = set(self.aliases)
        phrase = r"\s+".join(re.escape(w) for w in self.subject.split()[-3:])
        for m in re.finditer(rf"{phrase}s?\s*[(\[]\s*([A-Z][\w-]{{1,11}})\s*[)\]]", text, re.I):
            if sum(c.isupper() for c in m.group(1)) >= 2:
                got |= set(relevance.words(m.group(1)))
        return replace(self, aliases=frozenset(got))


#: another material made from the one asked about: "carbon-doped MgB2", "graphene laminate"
_VARIANT = re.compile(
    r"\b(?:(?!un)[\w-]*doped|doping|(?:nano)?composites?|laminates?|blends?|reinforced|irradiated|"
    r"(?!un)[\w-]*filled|foams?|lattices?|functionali[sz]ed|intercalated|hybrids?|coated|decorated|"
    r"aerogels?|heterostructures?|nanoribbons?|tandem|bilayer)\b", re.I
)  # fmt: skip


def asked(spec: ResearchSpec) -> Asked | None:
    """The property and the subject of the question, or ``None`` when no known one is named."""
    if spec.question_type in ("effect", "mechanism", "comparison"):
        return None
    found = None
    if len(spec.concepts) == 2:
        subject, where = spec.concepts
    else:  # only short ones of the kind "PLA tensile strength"
        words = (spec.english or spec.question).strip(" ?.").split()
        cut = next((i for i in range(1, len(words))
                    if any(p.fullmatch(" ".join(words[i:])) for _, p in _FIND)), 0)  # fmt: skip
        if not cut or len(words) > 6 or not words[0][0].isupper():
            return None
        subject, where = " ".join(words[:cut]), " ".join(words[cut:])
    for p, pattern in _FIND:
        m = pattern.search(where)
        if m:
            found = p, m
            break
    if found is None:
        return None
    p, m = found
    own = set(relevance.words(m.group(0)))
    written = re.search(re.escape(subject), spec.english or spec.question, re.I)
    subject = written.group(0) if written else subject
    words = [w for w in relevance.words(subject) if w not in own]
    if not words:
        words = [w for w in relevance.words(spec.english or spec.question) if w not in own]
        subject = " ".join(words)
    keys = [w for w in words if re.search(r"\d", w)]
    keys = keys or [w for w in words if w not in relevance.GENERIC] or words
    if not keys:
        return None
    return Asked(p.name, p.kinds, subject, tuple(dict.fromkeys(keys)), tuple(words),
                 {"modulus": {"modulus", "elastic modulus"},
                  "elastic modulus": {"modulus", "elastic modulus"}}.get(p.name, {p.name}),
    )  # fmt: skip


def _mentions(text: str) -> list[tuple[int, int, str]]:
    """Properties named in a sentence; of overlapping ones the more special."""
    taken: list[tuple[int, int, str]] = []
    for p, pattern in _FIND:
        for m in pattern.finditer(text):
            if _ONLY_NAMED.search(text[: m.start()]) or re.search(
                r"\b(?:room|ambient)\s+$", text[: m.start()], re.I
            ):
                continue
            if not any(m.start() < e and s < m.end() for s, e, _ in taken):
                taken.append((m.start(), m.end(), p.name))
    return sorted(taken)


def _belongs(text: str, n: units.Number, named: list[tuple[int, int, str]], fits: set[str]) -> str:
    """The property a number belongs to: the nearest before it, else one shortly behind."""
    before = [x for x in named if x[1] <= n.start and x[2] in fits]
    if before:
        gap = text[before[-1][1] : n.start]
        if len(gap) <= 120 and not re.search(r"[;:]\s|\b(?:while|whereas|although|but)\b", gap):
            return before[-1][2]
    after = [x for x in named if n.end <= x[0] <= n.end + 40 and x[2] in fits
             and ";" not in text[n.end : x[0]]]  # fmt: skip
    return after[0][2] if after else ""


#: names of materials as a last word: "for aluminium", "for epoxy"
_MATTER = re.compile(r"(?:\w{3,}(?:ium|inum|ylene|oxide|nitride|carbide)|copper|silver|gold|"
    r"iron|tin|lead|"
                     r"zinc|nickel|(?:\w+-)?steel|brass|bronze|graphite|diamond|graphene|silicon|epoxy|"
                     r"glass|concrete|wood|rubber|water|air|[A-Z]{2,6})$")  # fmt: skip


_OWN = frozenset([
    "sample", "specimen", "part", "alloy", "device", "film", "structure", "coupon",
    "component", "build", "layer", "sheet", "these", "this", "our", "it", "such", "all", "both",
    "each", "which",
])  # fmt: skip


_OF_WHAT = re.compile(
    rf"\s+(?:values?\s+)?(?:of|for|in)\s+(?:the\s+|an?\s+)?({_FIRST}[\w-]*\s?"
    r"(?:\w[\w-]*\s?){0,4})"
)


def _plain(text: str, keys: Iterable[str], all_words: Iterable[str]) -> bool | None:
    """Whether a phrase names the subject itself (True), something made from it like its oxide
    or alloy (False), or does not name it (None)."""
    keys, known = set(keys), set(all_words)
    got: bool | None = None
    for m in re.finditer(r"[^\W_]+(?:[-–][^\W_]+)*", text):
        if not set(relevance.words(m.group(0))) & keys:
            continue
        behind = _COMPOUND.match(text, m.end())
        exempt = re.search(r"\d", m.group(0)) or (
            behind is not None and set(relevance.words(behind.group(0))) & known)  # fmt: skip
        if behind is None or exempt:
            return True
        got = False
    return got


#: "of about", "in the range of", "of the order of": no name, only how exact the number is
_ROUGHLY = re.compile(
    r"\s+(?:values?\s+)?(?:(?:is|was|as|of|in|at|for|to|between|from|the|an?|about|approximately|approx\.?|"
    r"around|nearly|almost|roughly|circa|ca\.?|some|only|just|well|slightly|close|typically|up|over|"
    r"above|below|under|more|less|greater|higher|lower|than|at least|at most|least|most|maximum|"
    r"order|range|region|high|low|as high as|as low as|beyond|exactly|~|≈|∼)"
    r"[\s,]+)*$", re.I)  # fmt: skip
#: "higher than about 300", "than previously thought": compared with no other material
_NO_ONE = re.compile(r"(?:about|around|some|roughly|nearly|approximately|its|their|previous\w*|"
                     r"expected|or|usual)\b", re.I)  # fmt: skip
#: what may stand behind the name of a material without making another thing of it; a word that is
#: neither here nor a verb leaves open whose value it is ("copper heat pipe", "copper mesh")
_STILL = re.compile(
    r"(?:samples?|specimens?|films?|foils?|wires?|plates?|sheets?|rods?|bars?|blocks?|dis[ck]s?|"
    r"crystals?|ingots?|coupons?|filaments?|fibers?|fibres?|parts?|metal|material|itself|alone|"
    r"alloys?(?=\s\S*\d)|\S*\d\S*)$", re.I)  # fmt: skip
#: verbs end the name
_VERB = re.compile(
    r"(?:has|have|had|having|shows?|showed|exhibits?|exhibited|equals?|reach(?:es|ed)|"
    r"amounts?|measured|determined|obtained|found|reported|exceeds?|exceeded|lies|varies|ranges?|"
    r"decreases|increases|falls|rises)$", re.I)  # fmt: skip
#: and what may stand before it
_PURE = re.compile(
    r"(?:pure|bulk|solid|metallic|ordinary|common|conventional|commercial\w*|commercially|high|purity|"
    r"high-purity|ultra-?pure|oxygen-free|electrolytic\w*|tough|pitch|polycrystalline|crystalline|"
    r"single-crystal\w*|annealed|suspended|supported|free-?standing|exfoliated|monolayer|"
    r"single-layer|cast|as-\w+|wrought|forged|rolled|cold-\w+|hot-\w+|drawn|machined|"
    r"printed|sintered|aged|amorphous|dense|measured|undoped|unfilled|neat|virgin|dry|"
    r"\S*\d\S*)$", re.I)  # fmt: skip
#: the name behind these is what something else is compared with, laid on or used instead of
_RIVAL = re.compile(
    r"\b(?:on|onto|against|than|unlike|versus|vs\.?|beats?|beat(?:en)?|surpass(?:es|ed|ing)?|"
    r"outperform(?:s|ed|ing)?|exceed(?:s|ed|ing)?|(?:in\s+)?(?:place|instead|lieu)\s+of|"
    r"replac(?:es|ed|ing)|(?:in\s+contrast|contrary|relative|similar|superior|inferior|next|"
    r"compared|comparable)\s+(?:to|with)|compared\s+against|"
    r"(?:alloys?|compounds?|forms?|derivatives?|mixtures?|blends?|composites?|oxides?|salts?)\s+(?:of|with)|"
    r"(?!(?:measur|found|obtain|observ|report|determin|reach))\w+(?:ed|own|aid)\s+(?:to|by|with|in|into|"
    r"onto|from)|as\s+(?:good|high|low)\s+as)\s+"
    r"(?:(?:that|those)\s+of\s+)?(?:(?:the|an?|pure|bulk)\s+)*$", re.I)  # fmt: skip

_BESIDE = re.compile(r"\b(?:than|unlike|versus|vs\.?|(?:in\s+contrast|contrary|relative|similar|"
                     r"compared|comparable)\s+(?:to|with))\s", re.I)  # fmt: skip


def _names(phrase: str, keys: set[str], known: set[str], ahead: str = "") -> bool | None:
    """Whether a noun phrase that holds a word of the subject is the subject itself (True), another
    thing named after it (False), or possibly another thing (None)."""
    words = list(re.finditer(r"[^\s,;()\[\]]+", phrase))
    if not (keys <= set(relevance.words(phrase)) or set(relevance.words(phrase)) & known - keys):
        return None  # only a part of the name
    got: bool | None = False
    for i, m in enumerate(words):
        token = set(relevance.words(m.group(0)))
        if not token & keys:
            continue
        if _RIVAL.search(ahead + phrase[: m.start()]):
            continue
        rest = [p for p in re.split(r"[-–/]", m.group(0)) if p and not re.search(r"\d", p)
                and not set(relevance.words(p)) & known]  # fmt: skip
        if rest and re.search(r"[-–/]", m.group(0)) and not token <= keys:
            continue  # "copper-nickel", "PLA/flax"
        if (
            not re.search(r"\d", m.group(0))
            and _COMPOUND.match(phrase, m.end())
            and not (i + 1 < len(words) and set(relevance.words(words[i + 1].group(0))) & known)
        ):
            continue
        k = i + 1
        while k < len(words) and set(relevance.words(words[k].group(0))) & known:
            k += 1
        # "copper wire", but not "copper wire bundle"
        while k < len(words) and _STILL.match(words[k].group(0)):
            k += 1
        after = words[k].group(0) if k < len(words) else ""
        joined = phrase[words[k - 1].end() : words[k].start()] if after else ""
        front = [w.group(0) for w in words[:i] if not set(relevance.words(w.group(0))) & known]
        if (not after or joined.strip() or _VERB.match(after)) and all(map(_PURE.match, front)):
            return True
        got = None
    return got


def _noun(phrase: str, known: set[str]) -> str:
    """The phrase up to the first bare number that is no part of the subject's name: "Inconel 718"
    for Inconel 718, but "copper" of "copper 400"."""
    for m in re.finditer(r"(?<![\w-])\d+(?![\w-])", phrase):
        if m.start() and not set(relevance.words(m[0])) & known:
            return phrase[: m.start()]
    return phrase


#: what may stand between a name and the property when the name owns it
_OWNS = re.compile(
    r"\s*(?:\([^()]{1,30}\)\s*)?(?:,[^,]{3,60},\s*)?"
    r"(?:(?:is|are|was|were)\s+(?:an?|the|one\s+of\s+the)\s+(?:(?!than\b|which\b)[\w-]+\s+){1,6}"
    r"with\s+|"
    r",\s+(?:an?|the)\s+(?:(?!than\b|which\b|of\b)[\w-]+\s+){1,6}with\s+|"
    r"(?:(?:typically|usually|generally|also|itself|alone)\s+)?(?:has|have|had|having|with|shows?|showed|"
    r"exhibits?|exhibited|possess(?:es|ed)?|offers?|delivers?|reach(?:es|ed)?|(?:has|have)\s+reached|of|whose)\s+)"
    r"(?:(?:an?|the|its|their)\s+)?(?:(?!(?:than|which|of|with|and|or)\b)[\w-]+\s+){0,3}$|"
    r"\s+(?:(?!(?:than|which|of|with|and|or|has|is|was)\b)[\w-]+\s+){0,2}$|"
    r"['’]s?\s+(?:[\w-]+\s+){0,2}$", re.I)  # fmt: skip
#: where a clause begins, so that the name behind it is its subject
_BEGINS = re.compile(
    r"(?:^|[,;:]|\b(?:that|and|but|while|whereas|because|since|as|where|if|both))\s*$", re.I
)
#: what may follow the name in "the conductivity of copper is"
_ENDS = re.compile(
    r"\s*(?:$|[,(]|(?:is|are|was|were|has|had|can|may|lies|at|in|on\s+the|near|after|before|under|"
    r"below|above|from|to|between|reach\w*|decreas\w*|increas\w*|rang\w*|var\w*|equal\w*|amount\w*|"
    r"exceed\w*|f[ae]lls?|rises?|rose|measured|determined|found|reported|of|as|along|with|"
    r"about|around|approximately|=|≈|~)(?![\w-]))", re.I)  # fmt: skip


def _surely(text: str, prop: tuple[int, int, str], n: units.Number, ask: Asked) -> bool:
    """Whether the sentence has one of the few plain forms that leave no doubt about the owner:
    "copper has a P of", "the P of copper is", "copper's P", "copper is a metal with a P of". All
    others may be right, but never count as certain."""
    if prop[1] > n.start:
        what = re.match(r"\s+(?:of|for)\s+", text[prop[1] :])
        return bool(what) and _is_name(text, prop[1] + what.end(), ask) is not None  # type: ignore
    behind = re.match(r"\s+(?:values?\s+)?of\s+", text[prop[1] : n.start])
    if behind:
        end = _is_name(text, prop[1] + behind.end(), ask)
        if end is not None:
            return bool(_ENDS.match(text, end))
    before = text[: prop[0]]
    for m in re.finditer(r"(?<![\w-])[\w(]", before):
        if not _BEGINS.search(before[: m.start()]):
            continue
        end = _is_name(text, m.start(), ask)
        if end is not None and end <= len(before) and _OWNS.match(before[end:]):
            return True
    return False


def _is_name(text: str, at: int, ask: Asked) -> int | None:
    """The end of the noun phrase that starts here if it is the subject and nothing else."""
    known = {*ask.all_words, *ask.keys, *ask.aliases}
    need = set(ask.keys)
    seen: set[str] = set()
    end = at
    for k, m in enumerate(re.finditer(r"[^\s,;:()\[\]'’]+", text[at : at + 160])):
        gap = text[end : at + m.start()]
        if gap.strip() and k:
            break
        word = m[0]
        mine = set(relevance.words(word))
        if mine & known:
            parts = re.split(r"[-–/]", word) if not mine <= known else []
            if any(p and not re.search(r"\d", p) and not set(relevance.words(p)) & known
                   for p in parts):  # fmt: skip
                return None
            seen |= mine & known
        elif seen:
            if not _STILL.match(word):
                break
        elif not (_PURE.match(word) or re.fullmatch(r"(?:the|our|this|these|an?)", word, re.I)):
            return None
        end = at + m.end()
    return end if need <= seen or seen & set(ask.aliases) else None


def _owner(text: str, prop: tuple[int, int, str], n: units.Number, ask: Asked) -> bool | None:
    """Whose property a sentence gives: the subject's (True), something else's (False), or not
    said clearly enough (None). Only a plain name counts as the subject."""
    if ask.aliases:  # "magnesium diboride (MgB2) with a Tc of 39 K": the same name twice

        def blank(m: re.Match[str]) -> str:
            return " " * len(m[0]) if set(relevance.words(m[1])) & ask.aliases else m[0]

        text = re.sub(r"\(\s*([\w-]{2,14})\s*\)", blank, text)
    keys = set(ask.keys)
    known = {*ask.all_words, *ask.keys, *ask.aliases}
    mark = keys | set(ask.aliases)

    def of(phrase: str, ahead: str = "") -> bool | None:
        # the head of the phrase: "solder on copper" is solder
        head = next((h for h in _CUT.split(phrase) if h.strip()), "")
        here = set(relevance.words(head))
        if here & mark:
            alias = here & set(ask.aliases)
            return _names(head, alias or keys, known, ahead)
        words = {w.casefold().rstrip("s") for w in re.findall(r"\w+", head)}
        if not words or words & (_OWN | _ANY) or head.strip()[:1].isdigit():
            return None
        return False

    before = text[: prop[0]] if prop[1] <= n.start else ""
    if prop[0] >= n.end:  # "398 W/(m·K) for the thermal conductivity of copper"
        what = _OF_WHAT.match(text, prop[1])
        return of(_noun(what.group(1), known)) if what else None
    if _ABOUT_IT.search(before):
        return False
    gap = text[prop[1] : n.start]
    than = None if _ROUGHLY.match(gap) else _THAN.search(gap)
    if (
        than
        and not re.search(r"\bth(?:at|ose)\b", than[0])
        and re.match(r"[\w\s-]*,\s*$", gap[than.end() :])
    ):
        return False  # "than gallium nitride, 6.2 eV": it may be of either
    if than and not _NO_ONE.match(than["who"]) and not _GOES_ON.search(gap[than.end() :]):
        other = of(than["who"])
        return False if other is None else other
    what = None if _ROUGHLY.match(gap) else _OF_WHAT.match(text, prop[1])
    if what:
        both = re.match(r"(?:(?!(?:is|are|was|were|has|had|at)\s)[\w-]+\s+){1,4}(?:and|or)\s+"
                        r"(?!(?:is|was|its|the|that|then|has|had|can)\b)"
                        r"[^\W\d][\w-]*\s+(?:is|are|was|were)\b",
                        text[what.start(1) :])  # fmt: skip
        return False if both else of(_noun(what.group(1), known))
    if re.search(r"\b(?:the\s+)?latter\b", before, re.I):
        return False
    held = _GENITIVE.search(before) or _HOLDER.search(before)
    if held is None:
        # "the copper thermal conductivity"
        near = _CUT.split(before)[-1]
        if not near.strip() or not set(relevance.words(near)) & mark:
            return False if (of_it := _MADE_OF.search(before)) and of(of_it[1]) is False else None
        return _names(near, set(relevance.words(near)) & set(ask.aliases) or keys, known,
                      before[: len(before) - len(near)])  # fmt: skip
    who = _CUT.split(held["who"])[-1].strip()
    if not who:
        return None
    ahead = before[: held.start("who") + len(held["who"]) - len(who)]
    got = of(who, ahead)
    if set(relevance.words(who)) & mark:
        return got
    if not re.search(r"\bwhose\s", before[held.end("who") :], re.I):
        # "copper, unlike steel, has": the other is only what the first is compared with
        beside = [m for m in _BESIDE.finditer(ahead + who) if m.start() >= len(ahead) - 30]
        if beside:
            return of(before[: beside[-1].start()].lstrip()) or None
    # "copper is a metal with ...", "copper, a metal with ..."
    if _IS_A.search(ahead + who + " ") or re.search(r",\s+(?:an?|the)\s+$", ahead):
        lead = re.split(r",|\b(?:is|are|was|were|as|being|remains?)\b", ahead)[0]
        return of(re.sub(r"^\s*(?:the|an?)\s+", "", lead, flags=re.I)) or None
    if got is None and re.search(r"\ban?\s+$", ahead, re.I):
        return False  # "coated with a film whose ...": a thing of its own
    return got


#: "the uncertainty of the thermal conductivity": not the property itself
_ABOUT_IT = re.compile(
    r"\b(?:uncertaint(?:y|ies)|errors?|accuracy|precision|scatter|spread|deviations?|differences?|"
    r"changes?|increases?|decreases?|ratios?|gradients?|variations?|reductions?)\s+(?:of|in|for|on)\s+"
    r"(?:the\s+|its\s+)?(?:\w+\s+)?$|\b(?:lattice|phonon\w*|interface|interfacial|contact)\s+$",
    re.I)  # fmt: skip
#: "insulated with foam of thermal conductivity 0.03"
_MADE_OF = re.compile(
    r"\b(?:with|in|by|using)\s+(?:an?\s+)?([^\W\d][\w-]*)\s+of\s+(?:\w+\s+)?$", re.I
)
#: "higher than that of ABS, reaching 50 MPa": back to the first
_GOES_ON = re.compile(r",\s+(?:reaching|at|with|and\s+(?:was|reached|is))\s+(?:\w+\s+)?$", re.I)


#: words that do not say what something is made of
_ANY = frozenset(["material", "metal", "substance", "value", "one", "result", "measurement",
                  "solid", "element", "crystal", "bulk", "sampling"])  # fmt: skip


def of_source(
    ask: Asked, text: normalize.Normalized, title: str, abstract: str = ""
) -> list[dict[str, Any]]:
    """The values one document reports."""
    ask = ask.learn(text.text)
    names = (*ask.keys, *ask.aliases)
    spans = normalize.sentences(text)
    kinds = set(ask.kinds)
    fits = {p.name for p in PROPERTIES if set(p.kinds) & kinds}
    title_words = set(relevance.words(title))
    about = ask.named_in(title_words) or (
        not _FORMULA.search(title) and ask.named_in(relevance.words(abstract))
    )
    own_variant = bool(_VARIANT.search(ask.subject))
    out: list[dict[str, Any]] = []
    seen: set[tuple[float, float]] = set()
    for i, sp in enumerate(spans):
        if sp.heading or sp.in_references or not re.search(r"\d", sp.text):
            continue
        if re.search(r"\w{81}", sp.text):  # no language has such words
            continue
        if normalize.is_reference_entry(sp.text) or normalize.is_table_text(sp.text):
            continue
        named = _mentions(sp.text)
        if not any(x[2] in ask.accept for x in named) or _LISTED.search(sp.text):
            continue
        said = re.sub(r"^\s*Assuming\s[^\d,;]{3,80},\s", "", sp.text)  # how it was worked out
        if _NOT_REAL.search(said) or _plain(sp.text, names, ask.all_words) is False:
            continue
        words = set(relevance.words(sp.text))
        here = ask.named_in(words)
        if not here:
            before = spans[i - 1].text if i and not spans[i - 1].heading else ""
            here_before = ask.named_in(relevance.words(before))
            if (_FORMULA.search(sp.text) and not about) or not (about or here_before):
                continue
            if any(not set(relevance.words(f)) & set(names)
                   for f in _FORMULA.findall(sp.text) if re.search(r"\d", f)):  # fmt: skip
                continue  # another material is named
        for n in units.numbers(sp.text, kinds):
            if _belongs(sp.text, n, named, fits) not in ask.accept:
                continue
            before_it = sp.text[: n.start]
            mine = [x for x in named if x[2] in ask.accept and x[1] <= n.start]
            mine = mine[-1:] or [x for x in named if x[2] in ask.accept and x[0] >= n.end][:1]
            owner = _owner(sp.text, mine[0], n, ask) if mine else None
            if owner and not _surely(sp.text, mine[0], n, ask):
                owner = None
            aim = re.match(r"\s*(?:for|in)\s+(?:the\s+)?([^\W\d][\w-]*)"
                           r"(?=\s+(?:and|but)\b|[,.;]|$)",
                           sp.text[n.end :])  # fmt: skip
            if owner is None and aim and set(relevance.words(aim[1])) & set(names):
                owner = True
            elif aim and _MATTER.match(aim[1]) and not set(relevance.words(aim[1])) & set(names):
                owner = False  # "237 W/(m·K) for aluminium"
            if owner is False or _DENIED.search(before_it) or _SETTING.search(before_it):
                continue
            if _LESS_THAN.match(sp.text, n.end) or (
                n.kind == "share" and _NOT_AFTER.match(sp.text[n.end :])
            ):
                continue
            if _MEASURE_OF_ANOTHER.search(before_it) or _STEP_FROM.match(sp.text, n.end):
                continue
            if _IN_A_LIST.search(before_it) or (n.low == 0 < n.high):
                continue
            if n.kind == "temperature" and _AT_OF_ANOTHER.search(before_it):
                continue
            if _NOT_A_VALUE.search(sp.text[: n.start]) or (n.high <= 0 and n.kind != "temperature"):
                continue
            if (n.low, n.high) in seen:
                continue
            seen.add((n.low, n.high))
            start, end = text.to_original(sp.start, sp.end)
            out.append(
                {
                    "low": n.low, "high": n.high, "tolerance": n.tolerance, "unit": n.unit,
                    "kind": n.kind, "written": n.text, "sentence": sp.text.strip(),
                    "start": start, "end": end, "subject_in_sentence": here,
                    "conditions": list(dict.fromkeys(
                        " ".join(c.group(0).split()) for find in (_CONDITIONS, _VARIANT)
                        for c in find.finditer(sp.text)))[:6],
                    "cited": bool(_CITED.search(sp.text)),
                    "own": bool(_FOUND_HERE.search(sp.text)) and not _CITED.search(sp.text),
                    "owner": owner is True,
                    "variant": bool(_VARIANT.search(sp.text)) and not own_variant,
                    "computed": bool(_COMPUTED.search(sp.text)),
                }
            )  # fmt: skip
            if len(out) >= 40:
                return out
    return out


def _say(x: float) -> str:
    return f"{x:,.4g}" if abs(x) < 1e4 else f"{x:.4g}" if abs(x) >= 1e6 else f"{x:,.0f}"


def span(low: float, high: float, unit: str) -> str:
    a, b = _say(low), _say(high)
    return f"{a} {unit}" if a == b else f"{a} to {b} {unit}"


def judge(ask: Asked, values: Iterable[dict[str, Any]]) -> dict[str, Any] | None:
    """How well the sources agree. ``values`` need ``source_id`` and ``work`` (the same for two
    copies of one work)."""
    rows = list(values)
    if not rows:
        return None
    by_kind: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by_kind.setdefault(r["kind"], []).append(r)
    kind = max(by_kind, key=lambda k: (len({r["work"] for r in by_kind[k]}), len(by_kind[k])))
    every = by_kind[kind]
    if kind == "temperature" and 2 * sum(r["written"].endswith("K") for r in every) > len(every):
        # said in kelvin, as for superconductors: then answered in kelvin
        for r in every:
            r |= {"low": r["low"] + 273.15, "high": r["high"] + 273.15, "unit": "K"}
    # values said of the subject itself count before those of a text about it, and measured ones
    # before calculated ones
    rows = [r for r in every if r["subject_in_sentence"]] or every
    rows = [r for r in rows if not r.get("variant")] or rows
    # and those said of nothing but the subject, once three works give one
    plain = [r for r in rows if r.get("owner", True)]
    rows = plain if len({r["work"] for r in plain}) >= 3 else rows
    measured = [r for r in rows if not r["computed"]]
    rows = measured or rows
    for r in every:
        r["counted"] = any(r is x for x in rows)
    # a few values from the context only help where little else was found
    shown = [r for r in every if r["counted"] or r["subject_in_sentence"] or len(rows) < 3]
    unit = rows[0]["unit"]
    works: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        works.setdefault(r["work"], []).append(r)
    middles: dict[str, float] = {}
    for w, rs in works.items():
        # what the source found itself counts before what it quotes from others
        own = [r for r in rs if not r["cited"]] or rs
        middles[w] = statistics.median((r["low"] + r["high"]) / 2 for r in own)
    centre = statistics.median(middles.values())
    low, high = min(r["low"] for r in rows), max(r["high"] for r in rows)
    # differences count against the value itself; a temperature against the kelvin scale
    base = abs(centre + 273.15) if rows[0]["unit"] == "°C" else abs(centre)
    off = {w: abs(m - centre) / base if base else 0.0 for w, m in middles.items()}
    n = len(works)
    own_n = sum(any(r.get("own", True) and not r["cited"] for r in rs) for rs in works.values())
    sure_n = sum(any(r.get("owner", True) for r in rs) for rs in works.values())
    worst = max(off.values())
    if n >= 3 and own_n >= 2 and sure_n >= 2 and worst <= 0.10 and high - low <= 0.35 * base:
        level, why = "high", f"{n} independent sources agree within 10 %"
    elif n >= 2 and not sure_n:
        level, why = "low", f"{n} sources, but none says plainly that the value is that of " \
                            f"{ask.subject}"  # fmt: skip
    elif n >= 2 and base and high - low > 0.7 * base:
        level = "low"
        why = f"the values of {n} sources lie far apart, from {_say(low)} to {_say(high)} {unit}"
    elif n >= 2 and worst <= 0.25:
        level, why = (
            "medium",
            f"{n} independent sources agree within {max(1, round(100 * worst))} %"
            + ("" if own_n >= 2 or n < 3 or worst > 0.1 else ", but mostly quote it from others"),
        )
    elif n == 1:
        level, why = "low", "only one source gives a value"
    else:
        level = "low"
        why = f"{n} sources differ by up to {round(100 * worst)} % from the middle one"
    apart = []
    for w, m in middles.items():
        if n >= 3 and off[w] > 0.5:
            ratio = m / centre if centre else 0
            slip = any(abs(ratio / f - 1) < 0.25 for f in (1000, 1e-3))
            apart.append({"work": w, "middle": m, "possible_unit_slip": slip})
    if 2 * len(apart) >= n:  # then nothing stands apart: the sources simply disagree
        apart = [a for a in apart if a["possible_unit_slip"]]
    named = sorted({c.lower() for r in rows for c in r["conditions"]})
    text = f"{ask.name.capitalize()} of {ask.subject}: " + span(low, high, unit)
    text += " (calculated" if not measured else " ("
    text += ", " if not measured else ""
    text += f"{len(rows)} value{'s' * (len(rows) > 1)} from {n} source{'s' * (n > 1)}"
    text += f"; middle {_say(centre)} {unit})" if len(rows) > 1 else ")"
    return {
        "property": ask.name, "subject": ask.subject, "unit": unit, "low": low, "high": high,
        "title": f"{ask.name.capitalize()} of {ask.subject}",
        "middle": centre, "sources": n, "own_results": own_n, "values": len(rows),
        "confidence": level, "why": why, "apart": apart, "conditions": named[:12],
        "calculated": not measured, "left_out": len(every) - len(shown),
        "text": text, "rows": sorted(shown, key=lambda r: not r["counted"]),
        "note": "Read from sentences only: values in tables, graphs and lists with "
                "“respectively” are not included. Conditions differ between sources.",
    }  # fmt: skip
