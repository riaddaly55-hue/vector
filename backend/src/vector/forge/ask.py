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
from vector.forge.designs import PARAM, arm6, enclosure, walker
from vector.forge.library import CATALOGUE, Component

MAX_TEXT = 400

_ARM_AR = {
    "upper_arm_length": "طول العضد",
    "forearm_length": "طول الساعد",
    "base_diameter": "قطر برج القاعدة",
    "arm_width": "سماكة العضد",
    "housing_fillet": "تدوير حواف الهيكل",
    "plate_size": "مقاس لوح القاعدة",
    "finish": "اللون",
}

# first match wins, so the longer phrases stand before the shorter ones they contain
_ARM_NAMES: list[tuple[str, str]] = [
    ("arm_width", r"(?:upper[\s-]?arm|arm)(?:'s)?\s+(?:thickness|width)|"
                  r"(?:thickness|width)\s+of\s+the\s+(?:upper\s+)?arm|(?:سماكة|عرض)\s+(?:العضد|الذراع)"),
    ("upper_arm_length", r"(?:length\s+of\s+the\s+)?upper[\s-]?arm(?:'s)?(?:\s+length)?|"
                         r"(?:طول\s+)?(?:العضد|(?<=\s)عضد(?=\s+\d)|الذراع\s+(?:العلوية|العلوي|العليا))"),
    ("forearm_length", r"(?:length\s+of\s+the\s+)?(?:forearm|fore[\s-]arm|lower\s+arm)(?:'s)?"
                       r"(?:\s+length)?|(?:طول\s+)?(?:الساعد|(?<=\s)و?ساعد(?=\s+\d)|الذراع\s+(?:السفلية|السفلي|السفلى))"),
    ("plate_size", r"(?:size\s+of\s+the\s+)?base[\s-]?plate(?:\s+(?:size|width))?|"
                   r"(?:مقاس\s+|حجم\s+)?(?:لوح|لوحة|صفيحة)\s+القاعدة"),
    ("base_diameter", r"(?:diameter\s+of\s+the\s+)?base(?:\s+tower)?(?:\s+diameter)?|"
                      r"قطر\s+(?:برج\s+)?القاعدة"),
    ("housing_fillet", r"(?:housing\s+|edge\s+)?(?:fillets?|rounding)(?:\s+radius)?|"
                       r"(?:تدوير|نصف\s+قطر)\s+(?:حواف|الحواف)(?:\s+الهيكل)?"),
]  # fmt: skip
_ENCLOSURE_AR = {
    "radius": "نصف القطر عند المفصلات",
    "dome_height": "ارتفاع القبة",
    "gap": "الفراغ بين الألواح",
    "thickness": "سماكة الألواح",
    "petal_angle": "زاوية فتح البتلات",
    "crown_angle": "زاوية فتح ألواح التاج",
    "finish": "اللون",
}
_ENCLOSURE_NAMES: list[tuple[str, str]] = [
    ("petal_angle", r"(?:opening\s+)?angle\s+of\s+the\s+(?:lower\s+panels?|petals?)|"
                    r"petals?(?:'s)?(?:\s+(?:opening\s+)?angle)?|زاوية\s+(?:فتح\s+)?البتلات|البتلات"),
    ("crown_angle", r"(?:opening\s+)?angle\s+of\s+the\s+(?:upper\s+panels?|crowns?)|"
                    r"crowns?(?:\s+panels?)?(?:\s+(?:opening\s+)?angle)?|"
                    r"زاوية\s+(?:فتح\s+)?(?:ألواح\s+)?التاج|ألواح\s+التاج|التاج"),
    ("thickness", r"panels?(?=\b.*\bthick\b)|thick\s+are\s+the\s+panels|"
                  r"(?:panel|wall)\s+thickness|thickness(?:\s+of\s+the\s+(?:panels?|walls?))?|"
                  r"سماكة(?:\s+(?:الألواح|الجدار))?"),
    ("gap", r"(?:panel\s+)?gaps?(?:\s+between\s+the\s+panels)?|"
            r"(?:الفراغ|فراغ|الفجوة|فجوة)(?:\s+بين\s+الألواح)?"),
    ("dome_height", r"(?:height\s+of\s+the\s+)?dome(?:'s)?(?:\s+height)?|height|"
                    r"(?:ارتفاع\s+)?القبة|الارتفاع"),
    ("radius", r"radius(?:\s+of\s+the\s+(?:enclosure|dome|base))?|نصف\s+القطر|نصف\s+قطر\s+القبة"),
]  # fmt: skip
_WALKER_AR = {
    "upper_leg": "طول الساق العليا",
    "lower_leg": "طول الساق السفلى",
    "body_length": "طول الجسم",
    "body_width": "عرض الجسم",
    "plate_gap": "الفراغ بين الألواح",
    "spring_coils": "عدد لفات النابض",
    "finish": "اللون",
}
_WALKER_NAMES: list[tuple[str, str]] = [
    ("upper_leg", r"(?:length\s+of\s+the\s+)?(?:upper\s+legs?|thighs?)(?:'s)?(?:\s+length)?|"
                  r"(?:طول\s+)?(?:الساق|السيقان|الأرجل|الرجل)\s+العليا|"
                  r"(?:طول\s+)?(?:الفخذ|الأفخاذ)"),
    ("lower_leg", r"(?:length\s+of\s+the\s+)?(?:lower\s+legs?|shins?|cal(?:f|ves))"
                  r"(?:'s)?(?:\s+length)?|"
                  r"(?:طول\s+)?(?:الساق|السيقان|الأرجل|الرجل)\s+السفلى"),
    ("body_width", r"width\s+of\s+the\s+body|body(?:'s)?\s+width|"
                   r"body(?=\b.*\b(?:wide|wider|narrower)\b)|"
                   r"عرض\s+(?:الجسم|الهيكل)"),
    ("body_length", r"(?:length\s+of\s+the\s+)?body(?:'s)?(?:\s+length)?|"
                    r"(?:طول\s+)?(?:الجسم|الهيكل)"),
    ("plate_gap", r"(?:plate\s+|panel\s+)?gaps?(?:\s+between\s+the\s+(?:plates|panels))?|"
                  r"(?:الفراغ|فراغ|الفجوة|فجوة)(?:\s+بين\s+الألواح)?"),
    ("spring_coils", r"(?:number\s+of\s+)?(?:spring\s+)?coils?"
                     r"(?:\s+(?:of|in)\s+(?:the|each)\s+(?:leg\s+)?springs?)?|"
                     r"(?:عدد\s+)?(?:لفات|اللفات)(?:\s+(?:النابض|النوابض))?"),
]  # fmt: skip
_LIGHT = re.compile(
    r"\b(?:white|amber|silver|gold(?:en)?)\b|(?:أبيض|ابيض|كهرماني|فضي|الفضي|ذهبي|الذهبي)", re.I
)

_VALUE = re.compile(
    r"(?P<by>\bby\s+|بمقدار\s+|(?<!\w)بـ?\s?)?(?P<n>[-+]?(?:\d{1,3}(?:,\d{3})+|\d+(?:[.,]\d+)?))\s*"
    r"(?P<u>mm|millimet(?:er|re)s?|cm|centimet(?:er|re)s?|m|met(?:er|re)s?|in|inch(?:es)?|"
    r'"|%|percent|°|deg(?:rees?)?|درجة|مم|ملم|مليمتر|ملي|سم|سنتيمتر|سنتمتر|متر|بوصة|بالمئة|بالمائة)?(?!\w)'
    r"(?:\s+(?P<rel>longer|wider|thicker|bigger|larger|more|taller|higher|shorter|lower|"
    r"narrower|thinner|smaller|less|أعلى|اعلى|أطول|اطول|أعرض|اعرض|أكبر|اكبر|أقصر|اقصر|أصغر|اصغر|أضيق|اضيق|"
    r"أخفض|اخفض)\b)?",
    re.I,
)
_BEFORE = re.compile(
    r"(?<![\w.,+-])\d+(?:[.,]\d+)?\s*(?:mm|cm|in(?:ch(?:es)?)?|\"|مم|ملم|سم)?\s+$", re.I
)
_LESS = re.compile(r"short|narrow|thin|small|less|lower|قصر|صغر|ضيق|خفض", re.I)
_GROW = re.compile(
    r"\b(?:increase|extend|stretch|lengthen|widen|enlarge|grow|raise|longer|wider|thicker|bigger|larger"
    r"|taller|higher)\b|(?:زد|زِد|زيادة|طوّل|كبّر|كبر|وسّع|أطول|اطول|أكبر|اكبر|أعرض|اعرض|أعلى|اعلى)(?!\w)",
    re.I,
)
_SHRINK = re.compile(
    r"\b(?:decrease|reduce|shorten|shrink|narrow|cut|trim|shorter|narrower|thinner|smaller"
    r"|lower(?!\s+arm))\b|"
    r"(?:قصّر|قصر|قلّل|قلل|صغّر|صغر|أقصر|اقصر|أصغر|اصغر|أنقص|انقص|أضيق|اضيق|أخفض|اخفض)(?!\w)",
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
# the detailed designs, by name
_ARM = re.compile(
    r"\b(?:detailed\s+(?:\w+\s+){0,2}(?:robot\s+)?arm|(?:6|six)[\s-]?(?:axis|dof)\s+(?:desktop\s+)?"
    r"(?:robot(?:ic)?\s+)?arm\s+(?:design|model)|arm6)\b|"
    r"\bdetailed\s+(?:6|six)[\s-]?(?:axis|dof)\b|(?:الذراع|ذراع)\s+(?:\S+\s+){0,3}(?:المفصّ?لة|التفصيلية)",
    re.I,
)
# a plain "design a six-axis arm" is this one too; with a task or a load it is the whole chain's
_ARM_ASKED = (
    r"^(?:please\s+)?(?:(?:open|show|load|build|design|make|create|model)\s+(?:me\s+)?(?:an?|the)\s+"
    r"(?:detailed\s+)?(?:6|six)[\s-]?axis\s+(?:desktop\s+)?(?:robot(?:ic)?\s+)?arm|"
    r"(?:من فضلك\s+)?(?:افتح|اعرض|ابن|صمم|صمّم|أنشئ|اصنع)\s+(?:لي\s+)?(?:الذراع|ذراع[اً]*)\s+"
    r"(?:(?:روبوت|روبوتي[اًة]*|آلي[اًة]*|الآلية|الروبوتية)\s+)?(?:ال)?سداسي(?:ة|ا|ًا)?\s+(?:ال)?محاور)"
)
_ARM_PLAIN = re.compile(
    _ARM_ASKED + r"(?:\s+in\s+the\s+(?:engineering\s+)?studio|\s+في\s+الاستوديو)?$", re.I
)
_ARM_ASKED_FOR = re.compile(_ARM_ASKED + r"(?=\s|$)", re.I)
_ENCLOSURE = re.compile(
    r"\b(?:(?:opening|transforming|unfolding|folding|moving|motori[sz]ed)\s+(?:curved\s+)?"
    r"(?:panels?\s+)?enclosure|(?:curved\s+)?panel(?:l?ed)?\s+enclosure|"
    r"enclosure\s+(?:with|whose)\s+(?:\w+\s+){0,3}panels?(?:\s+that)?\s+(?:open(?:ing)?|unfold)|"
    r"(?:domed?\s+)?(?:enclosure|housing|dome)\s+(?:with|whose)\s+(?:\w+\s+){0,2}(?:opening|moving|unfolding|"
    r"transforming)\s+(?:petals?|(?:curved\s+)?panels?))\b|"
    r"(?:الحاوية|حاوية|العلبة|علبة|الصندوق|صندوق)\s+(?:\S+\s+){0,2}(?:الألواح|بألواح|ألواحها|ألواح)",
    re.I,
)
_WALKER = re.compile(
    r"\b(?:(?:four|4)[\s-]?legged|quadruped(?:al)?|walking|legged)\s+(?:inspection\s+)?"
    r"(?:machine|robot|walker|platform)\b|\b(?:hard[\s-]?surface|showcase)\s+(?:showcase\s+)?machine\b|"
    r"\bquadruped\b|(?:الآلة|آلة|الة|الروبوت|روبوت)\s+(?:\S+\s+){0,2}(?:رباعي(?:ة)?\s+(?:الأرجل|الارجل|القوائم)|"
    r"(?:ذات|بأربع|باربع)\s+(?:أربع\s+|اربع\s+)?(?:أرجل|ارجل))|رباعي(?:ة)?\s+(?:الأرجل|الارجل|القوائم)|"
    r"(?:الآلة|آلة|الروبوت|روبوت)\s+(?:بأربع|باربع|بأربعة)\s+(?:أرجل|ارجل)",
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
    higher lower want we widen wider with would you
    أريد أصغر أضيق أطول أعرض أقصر أقل أكبر أكثر أن أنشئ أنقص إجعل إلى ابن اجعل اجعله اجعلها
    أعلى اعلى أخفض اخفض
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
_KIND = re.compile(  # words for the machine itself, left over next to a name and a value
    r"\b(?:machines?|walkers?|pistons?|vents?|inspection|legs?|legged|plates?|springs?|number|of|"
    r"enclosures?|panels?|curved|opening|transforming|dome[ds]?|petals?|"
    r"housing|egg|shaped|motors?|servos?|cover|"
    r"thick|motori[sz]ed|moving|unfold(?:ing)?|enclosure)\b|"
    r"(?<!\w)(?:الآلة|آلة|الأرجل|أرجل|النوابض|النابض|عدد|الحاوية|حاوية|العلبة|علبة|الصندوق|صندوق|الألواح|ألواح|بألواح|ألواحها|فتح|تفتح|وتغلق|تنفتح|تتفتح|منحنية|بمحركات|بمحرك|محركات|اصنع|لي|ذات|متحركة|المتحركة)(?!\w)",
    re.I,
)
# "open the panels" of an enclosure that is on the screen is its motion, no new build
_MOVE = re.compile(
    r"^(?:please\s+)?(?:(?:make|let)\s+it\s+)?(?:open|close|shut|unfold|fold|walk|step|crouch|move)\b|"
    r"^(?:افتح|أغلق|اغلق|حرّ?ك|امش|اخفض)(?:\s|$)",
    re.I,
)
_BUILD = re.compile(
    r"\b(?:open|show|load|build|start|design|make|create|model|need|want)\b|"
    r"^(?:من فضلك\s+)?(?:افتح|اعرض|ابن|صمم|صمّم|أنشئ|اصنع|أريد|اريد)\s",
    re.I,
)


@dataclass(frozen=True)
class Design:
    """The words of one design: how it is called, its settings, its two finishes."""

    key: str
    params: dict[str, PARAM]
    arabic: dict[str, str]
    names: re.Pattern[str]
    called: re.Pattern[str]
    light: re.Pattern[str]  # finish 1
    dark: re.Pattern[str]  # finish 0
    finishes: tuple[tuple[str, str], tuple[str, str]]  # English and Arabic of 0 and 1
    what: tuple[str, str]
    planner: str
    own_parts: tuple[str, str]


def _named(rows: list[tuple[str, str]]) -> re.Pattern[str]:
    return re.compile("|".join(f"(?P<{n}>{p})" for n, p in rows), re.I)


ARM = Design(
    "arm6",
    arm6.PARAMS,
    _ARM_AR,
    _named(_ARM_NAMES),
    _ARM,
    re.compile(r"\b(?:white|amber)\b|(?:أبيض|ابيض|الأبيض|كهرماني)", re.I),
    re.compile(r"\b(?:silver|graphite|metallic)\b|(?:فضي|الفضي|جرافيت)", re.I),
    (("silver and graphite", "فضي وجرافيت"), ("white and amber", "أبيض وكهرماني")),
    ("the detailed 6-axis arm", "الذراع المفصّلة سداسية المحاور"),
    "detailed 6-axis arm",
    ("The arm's own parts", "قطع الذراع نفسها"),
)
ENCLOSURE = Design(
    "enclosure",
    enclosure.PARAMS,
    _ENCLOSURE_AR,
    _named(_ENCLOSURE_NAMES),
    _ENCLOSURE,
    _LIGHT,
    re.compile(r"\b(?:dark|black|orange)\b|(?:أسود|اسود|داكن|برتقالي)", re.I),
    (("dark and orange", "داكن وبرتقالي"), ("silver and gold", "فضي وذهبي")),
    ("the opening panel enclosure", "الحاوية ذات الألواح المتحركة"),
    "opening panel enclosure",
    ("The enclosure's own parts", "قطع الحاوية نفسها"),
)
WALKER = Design(
    "walker",
    walker.PARAMS,
    _WALKER_AR,
    _named(_WALKER_NAMES),
    _WALKER,
    re.compile(r"\b(?:white|gold(?:en)?)\b|(?:أبيض|ابيض|ذهبي|الذهبي)", re.I),
    re.compile(r"\b(?:dark|black|graphite|orange)\b|(?:أسود|اسود|داكن|جرافيت|برتقالي)", re.I),
    (("graphite and orange", "جرافيت وبرتقالي"), ("white and gold", "أبيض وذهبي")),
    ("the four-legged inspection machine", "آلة الفحص رباعية الأرجل"),
    "four-legged inspection machine",
    ("The machine's own parts", "قطع الآلة نفسها"),
)
WORDS = {d.key: d for d in (ARM, ENCLOSURE, WALKER)}
# asked to open or play a design that is on the screen already
_PLAYS = {
    "enclosure": {
        "en": "The enclosure is open in the studio. Its panels move with the joint "
        "sliders, and “Open and close” under Motion study plays the whole sequence.",
        "ar": "الحاوية مفتوحة في الاستوديو. تتحرك ألواحها بمنزلقات المفاصل، وزر «فتح "
        "وإغلاق» في دراسة الحركة يشغّل التسلسل كاملًا.",
    },
    "walker": {
        "en": "The machine is open in the studio. Its legs move with the joint sliders, and "
        "“Crouch, step and lean” under Motion study plays the whole sequence.",
        "ar": "الآلة مفتوحة في الاستوديو. تتحرك أرجلها بمنزلقات المفاصل، وزر «انخفاض وخطو "
        "وميل» في دراسة الحركة يشغّل التسلسل كاملًا.",
    },
}

_COUNT = {"one": 1, "two": 2, "three": 3, "four": 4}
_SCALE = {"c": 10.0, "س": 10.0, "i": 25.4, '"': 25.4, "ب": 25.4}


@dataclass(frozen=True)
class Edit:
    """What to do: build with ``arguments``, or (``arguments`` None) only say ``text``."""

    text: dict[str, str]
    arguments: dict[str, Any] | None = None
    tool: str = "forge.design"
    engine: str = "CAD (OpenCascade B-rep)"


@dataclass(frozen=True)
class _Model:
    """The model that is open: every parameter and the added parts."""

    design: Design
    params: dict[str, float]
    added: list[dict[str, Any]] = field(default_factory=list)

    def edit(self, text: dict[str, str], **over: Any) -> Edit:
        return Edit(
            text,
            {
                "action": "build",
                "design": self.design.key,
                "params": over.get("params", self.params),
                "added": over.get("added", self.added),
                "quality": "draft",
            },
        )


def _model(design: Design, studio: dict[str, Any] | None) -> _Model:
    given = (studio or {}).get("params") or {}
    params = {k: float(given.get(k, v[0])) for k, v in design.params.items()}
    return _Model(design, params, list((studio or {}).get("added") or []))


def _opened(studio: dict[str, Any] | None) -> Design | None:
    return WORDS.get(str(studio.get("design", ARM.key))) if studio else None


def context(studio: dict[str, Any] | None) -> str | None:
    """One line for the planner: what is open and how a tool call changes it."""
    design = _opened(studio)
    if design is None:
        return None
    m = _model(design, studio)
    parts = ", ".join(str(a.get("component")) for a in m.added) or "none"
    values = ", ".join(f"{k}={v:g}" for k, v in m.params.items())
    return (
        f"Studio: {design.planner} open. To change it call forge.design, action build, design "
        f"{design.key}, with ALL params, the changed ones replaced: {values}. Added parts: {parts}"
    )


def _fmt(d: Design, name: str, v: float) -> str:
    unit = d.params[name][3]
    return f"{round(v, 3):g}{' ' + unit if unit else ''}"


def _label(d: Design, name: str) -> str:
    return d.params[name][4].split(" (")[0].split(":")[0]


def _range(d: Design, name: str) -> str:
    lo, hi = d.params[name][1:3]
    return f"{lo:g}-{hi:g} {d.params[name][3]}"


def _absolute(v: float, unit: str) -> float:
    u = unit.lower()
    if (u.startswith("m") and not u.startswith(("mm", "mill"))) or u == "متر":
        return v * 1000.0
    return v * _SCALE.get(u[:1], 1.0)


def _number(text: str) -> float:
    if re.fullmatch(r"[-+]?\d{1,3}(?:,\d{3})+", text):
        return float(text.replace(",", ""))
    return float(text.replace(",", "."))


_ANGLE = ("°", "deg", "degree", "degrees", "درجة")


def _changes(
    d: Design, text: str, now: dict[str, float]
) -> tuple[dict[str, float], list[str], str] | None:
    """The new values the text gives, the parameters it names without one, and what was not
    understood."""
    # the "6" of "6-axis" is no value, and neither is the old one in "from 220 to 280"
    text = _FROM.sub(" ", _SIX.sub(" ", d.called.sub(" ", text)))
    found: list[tuple[str, re.Match[str]]] = []
    for m in d.names.finditer(text):
        name = str(m.lastgroup)
        if name not in {n for n, _ in found}:
            found.append((name, m))
    out: dict[str, float] = {}
    missing: list[str] = []
    used = [m.span() for _, m in found]
    # "a 250 mm upper arm and a 230 mm forearm": each value stands right before its name
    ahead = [_BEFORE.search(text[: m.start()]) for _, m in found]
    if sum(b is not None for b in ahead) < 2 or ahead[0] is None:
        ahead = [None] * len(found)
    head = text[: found[0][1].start()] if found else ""
    fixed: set[str] = set()  # given as a value, not as a change
    done = 0
    for i, (name, m) in enumerate(found):
        end = found[i + 1][1].start() if i + 1 < len(found) else len(text)
        own, following = ahead[i], ahead[i + 1] if i + 1 < len(found) else None
        if following is not None:
            end = following.start()
        shift, val = m.end(), _VALUE.search(text[m.end() : end])
        if own is not None and not val:
            shift, val = 0, _VALUE.search(text[: m.start()], own.start())
        if val is None and i == 0:
            shift, val = 0, _VALUE.search(head)
        if val is None:
            missing.append(name)
            continue
        at = shift + val.start(), shift + val.end()
        n, unit = _number(val["n"]), val["u"] or ""
        near = text[done : m.start()] + " " + text[m.end() : end]
        done = max(done, at[1])
        turns = d.params[name][3] == "deg"
        wrong = turns != (unit.lower() in _ANGLE)
        if unit and unit not in ("%", "percent", "بالمئة", "بالمائة") and wrong:
            # degrees for a length: the unit stays as not understood; mm for an angle: asked again
            used.append(at if turns else (shift + val.start("n"), shift + val.end("n")))
            missing.append(name)
            continue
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
    if (light := d.light.search(text)) or d.dark.search(text):
        out["finish"] = 1.0 if light else 0.0
    if not (out or missing):
        return None
    rest = list(text)
    for a, b in used:
        rest[a:b] = " " * (b - a)
    words = _unknown(d, d.dark.sub(" ", d.light.sub(" ", "".join(rest))))
    if found and all(n.endswith("_length") for n, _ in found):
        words = [w for w in words if w.lower() not in ("long", "length", "طول")]
    return out, missing, " ".join(words)


def _unknown(d: Design, text: str) -> list[str]:
    """The words that mean neither the design itself nor nothing."""
    left = _STUDIO.sub(" ", text)
    if d is not ARM:
        left = _KIND.sub(" ", left)
    found = re.findall(r"(?:[^\W_]|[\u064b-\u0652])+(?:['’][^\W_]+)?|[%°]", left)
    return [w for w in found if not _small(w)]


def _small(word: str) -> bool:
    w = word.lower()
    return w in _SMALL or (w[0] in "وب" and w[1:] in _SMALL)


def _components(words: str) -> list[Component]:
    """Library parts whose id, name or family holds every word (plural and spacing ignored)."""
    text = re.sub(r"\b(nema|m|gt)\s+(\d)", r"\1\2", words.lower())
    if re.search(r"[^\W\da-z_]", text):  # a word in another alphabet nobody translated
        return []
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
    "أردوينو": "arduino", "اردوينو": "arduino", "أونو": "uno", "اونو": "uno",
    "راسبيري": "raspberry", "راسبري": "raspberry", "باي": "pi",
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
            "en": f"Adding {many}{part.name}, standing beside the model. Drag the part from the "
            "library onto a face to mount it there"
            + (f". The library also has {more}" if more else ""),
            "ar": f"إضافة {many}{part.name} بجانب النموذج. اسحب القطعة من المكتبة إلى وجه لتثبيتها"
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
            "en": f"No such added part. Added parts now: {have or 'none'}. "
            f"{m.design.own_parts[0]} belong to the design and cannot be removed.",
            "ar": f"لا توجد قطعة مضافة كهذه. القطع المضافة الآن: {have or 'لا شيء'}. "
            f"{m.design.own_parts[1]} جزء من التصميم ولا تُحذف.",
        })  # fmt: skip
    if not every:
        gone = gone[-1:]  # "remove the motor" takes the last one added
    keys = {a.get("key") for a in gone}
    names = ", ".join(str(k) for k in sorted(map(str, keys)))
    return m.edit(
        {"en": f"Removing {names}", "ar": f"حذف {names}"},
        added=[a for a in m.added if a.get("key") not in keys],
    )


# --- the six-axis arm through the whole chain in one request (tool machine.studio)

_JOBS = {
    "picture": r"render(?:ing|ed)?s?|pictures?|images?|photos?|photoreal(?:istic)?|still|"
               r"صورة|صوره|واقعية",
    "strength": r"strength|strong|stress(?:es)?|fea|finite[\s-]elements?|"
                r"المتانة|متانة|متانتها|متانته|الإجهاد|الاجهاد|إجهاد",
    "motion": r"motions?|movements?|animat\w+|pick[\s-]and[\s-]place|collisions?|"
              r"الحركة|حركة|حركتها|حركته|التصادم|الالتقاط",
    "physics": r"physics|simulat\w+|mujoco|torques?|control\s+panel|"
               r"الفيزياء|فيزياء|محاكاة|المحاكاة|العزوم|حاك",
    "report": r"reports?|write[\s-]?up|تقريرا?|التقرير",
    "parts": r"parts?\s+list|bom|bill\s+of\s+materials|قائمة\s+(?:القطع|قطع|الأجزاء)",
}  # fmt: skip
_JOB = {
    k: re.compile(rf"\b(?:{v})\b|(?<!\w)[وب]?ا?ل?(?:{v})(?!\w)", re.I) for k, v in _JOBS.items()
}
_ALL = re.compile(
    r"\b(?:do\s+)?(?:everything|the\s+(?:whole|full|entire)\s+(?:chain|run|lot)|from\s+start\s+to\s+"
    r"finish|end[\s-]to[\s-]end|full\s+studio\s+run|studio\s+run)\b|كل\s+شيء|كل\s+الخطوات|من\s+البداية\s+"
    r"(?:إلى|الى|حتى)\s+النهاية",
    re.I,
)
_AXES = re.compile(
    r"\b(?:6|six)[\s-]*(?:axis|axes|dof)\s+(?:\w+\s+){0,2}arm\b|"
    r"\b(?:robot(?:ic)?\s+)?arm\s+with\s+(?:6|six)\s+(?:axes|joints)\b|\bdetailed\s+(?:\w+\s+){0,2}arm\b|"
    r"ذراعا?\s+(?:\S+\s+){0,2}?(?:سداسية|سداسي|بستة|بست|ذات\s+ستة|ذات\s+6)\s*(?:المحاور|محاور)?|"
    r"الذراع\s+(?:\S+\s+)?(?:السداسية|سداسية)\s*(?:المحاور)?",
    re.I,
)
_LOAD = re.compile(
    r"(?:(?:for|with|(?:to|that\s+can|which\s+can|able\s+to|can)\s+(?:lift|carry|hold)|"
    r"(?:that|which)\s+(?:lifts|carries|holds)|lifting|carrying|and)\s+)?"
    r"(?:an?\s+)?(?:(?:payload|load)\s+(?:of\s+)?)?(?P<n>(?<!-)\d+(?:[.,]\d+)?)\s*(?P<u>kg|kilos?|kilograms?|g|grams?|lbs?|pounds?|oz|ounces?)\b"
    r"(?:\s+(?:payload|load|part|weight))?|"
    r"(?:ل|ب)?(?:حمولة|حمل|لحمل|تحمل|يحمل|ترفع|لرفع)\s+(?P<m>(?<!-)\d+(?:[.,]\d+)?|نصف|ربع)\s*(?P<v>كغم|كغ|كجم|كيلوغرام|كيلو|غرام|جرام|غ)(?!\w)",
    re.I,
)
_NO_PICTURE = re.compile(
    r"[,،]?\s*(?:but\s+|and\s+)?(?:without|no)\s+(?:an?\s+|any\s+|the\s+)?(?:render(?:ing)?s?|pictures?|images?|photos?)\b|"
    r"[,،]?\s*(?:بدون|دون|بلا)\s+صورة",
    re.I,
)
_MOUNTED = re.compile(
    r"(?:[,،]?\s*(?:(?:and\s+)?(?:with|add|mount|put|place|fit)|and)\s+|,\s*)(?P<what>(?:(?!\bwith\b|\bmm\b).)+?)\s+"
    r"(?:mounted\s+)?(?:on|to|onto)\s+(?:it['’]?s\s+|the\s+)?(?:base(?:\s*plate)?|plate|foot)\b|"
    r"[,،]?\s*و?(?:مع|أضف|اضف|ركب|ضع)\s+(?P<ar>.+?)\s+على\s+(?:لوح\s+)?(?:القاعدة|قاعدته|قاعدتها)",
    re.I,
)
_CHAIN = """
    aluminium aluminum pdf فحص
    all alone analyse analysis analyze as at bill by calculate can check checked checks collision
    compute could deliver desktop do draw each end engineering file finally finish first full get
    give go i in including into its last list materials me need new next now of one onto out photo
    please plus prepare produce run same shot show simulate small step steps strong studio take test
    tested that then through together too up verify via want well what whole will would write you
    your lifts carries holds
    افحص احسب اكتب ارسم وارسم واكتب وافحص واحسب اختبر واختبر قم بتصميم تصميم التصميم صمم
    ابن اصنع اعمل نفذ مع ثم
    لها له كاملة كامل واحدة دفعة طلب واحد الذراع ذراع ذراعا آلية الية روبوت روبوتية مكتبية مفصلة
    بطول طول طولها طوله لي من فضلك أريد اريد و في على كل لحمولة لحمل أنشئ انشئ قائمة القطع التقرير
"""
_CHAIN_WORDS = frozenset(_CHAIN.split())
_KILOS = {"g": 0.001, "gr": 0.001, "غر": 0.001, "جر": 0.001, "غ": 0.001, "lb": 0.45359237,
          "po": 0.45359237, "oz": 0.028349523, "ou": 0.028349523}  # fmt: skip
_HEAVIEST = 3.0  # kg, of the strength model


def _listed(what: str) -> list[Component] | None:
    """The library parts of "a NEMA 17 motor and a Raspberry Pi 4", or None if one is unclear."""
    out: list[Component] = []
    for one in re.split(r"\s*(?:,|،|\band\b|(?<!\w)و(?=\s|\w))\s*", what):
        n = re.match(r"(?:(two|three|four|[2-4])\s+(?=\D)|(?:an?|the|one)\s+)", one, re.I)
        name = _english(one[n.end() :] if n else one)
        if not name:
            continue
        rows = _components(name)
        if not rows or (len(rows) > 1 and not re.search(r"\d", name)):
            return None
        many = (n[1] or "1").lower() if n else "1"
        out += [rows[0]] * (_COUNT.get(many) or int(many))
    return out


_MADE = re.compile(  # a new arm; without one of these words the arm on the screen is meant
    r"\b(?:design|build|make|create|new|another|want|need)\b|(?<!\w)(?:و?صمم|تصميم|ابن|اصنع|اعمل|أنشئ|انشئ|"
    r"أريد|اريد|جديدة)(?!\w)",
    re.I,
)
_SEEN = re.compile(  # results that are there already, no reason to calculate for minutes
    r"^(?:please\s+)?(?:show|open|print|where|give|send|write|see|view|display)\b|"
    r"\balready\b|^(?:اعرض|أرني|ارني|افتح|أعطني|اعطني|اطبع|اكتب|هات)\s",
    re.I,
)


_PLAIN = (  # other ways to write an amount or a count, brought to the one the rules read
    (re.compile(r"(?<=\d)-(?=(?:kg|g|lbs?|mm|cm)\b)", re.I), " "),
    (re.compile(r"\b(?:that|which)\s+(?:must|should|has\s+to|have\s+to|needs?\s+to|will|would|"
                r"could)\s+(?:be\s+able\s+to\s+)?(?=(?:lift|carry|hold)\b)", re.I), "that can "),
    (re.compile(r"(?<=\d)(\s*mm)\s+(?:thick|wide)\s+upper\s+arm\b", re.I),
     r"\1 upper arm width"),
    (re.compile(r"\b(pi\s+\d|uno)\s+(?:boards?|computers?)\b", re.I), r"\1"),
    (re.compile(r"(?<!\w)(\d+)\s*(كغم|كغ|كجم|كيلوغرام|كيلو)\s+ونصف(?!\w)"), r"\1.5 \2"),
    (re.compile(r"(?<!\w)(?:كيلوغرام|كيلو)(?:\s+واحد)?\s+ونصف(?!\w)"), "1.5 كغ"),
    (re.compile(r"(?<!\w)(?:كيلوغرام|كيلو)\s+واحد(?!\w)"), "1 كغ"),
    (re.compile(r"(?<!\w)(?:(?:التي|الذي)\s+)?(?:تستطيع|يستطيع|تقدر|يمكنها|قادرة\s+على)\s+"
                r"(?:أن\s+)?(?:رفع|حمل|ترفع|تحمل)(?!\w)"), "ترفع"),
    (re.compile(r"(?<!\w)(و?)محركين(?!\w)"), r"\1two محرك"),
)  # fmt: skip
_WITH = re.compile(  # "with a Raspberry Pi 4": where it goes is said in the answer
    r"(?:[,،]?\s*(?:(?:and\s+)?(?:with|add)|and)\s+(?P<what>(?:(?!\band\b|\bwith\b)[^,;:.])+?)|"
    r"[,،]?\s*و?(?:مع|أضف|اضف)\s+(?P<ar>[^،,;:.]+?))"
    r"(?=\s*(?:[,،;:]|\.(?!\d)|$|\b(?:for|to|that|and|then)\b|(?<!\w)(?:و\w|لحمولة|ترفع|تحمل)))",
    re.I,
)
_SIZED = re.compile(r"(?<!\w)[وب](?=(?:ساعد|عضد)\s+\d)")  # "بساعد 240 مم وعضد 280 مم"


def everything(line: str, studio: dict[str, Any] | None = None) -> Edit | None:
    """ "Design a six-axis arm with a 260 mm upper arm for 0.5 kg, check its strength, simulate it,
    render a picture and write the report": all of it in one run. Two jobs besides the design, or
    "everything", make it one; anything not understood leaves it to the planner. Without "design"
    or the like the arm open in the studio is taken, with its sizes and added parts."""
    t = line.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩٫", "0123456789."))
    t = re.sub("[\u064b-\u0652]", "", t)
    if not _AXES.search(t):
        return None
    for rx, plain in _PLAIN:
        t = rx.sub(plain, t)
    t = _SIZED.sub(" ", t)
    picture = not _NO_PICTURE.search(t)
    t = _NO_PICTURE.sub(" ", t)
    if _NOT.search(t) or _ASK.search(_ALL.sub("it", t, 1) if _ALL.match(t) else t):
        return None
    jobs = {k for k, rx in _JOB.items() if rx.search(t)}
    whole, made = bool(_ALL.search(t)), bool(_MADE.search(t))
    if len(jobs) < 2 and not whole:
        return None
    if not made and not whole and _SEEN.search(t):
        return None
    opened = _model(ARM, studio) if not made and _opened(studio) is ARM else None
    parts: list[Component] = []
    while mounted := _MOUNTED.search(t):
        found = _listed(mounted["what"] or mounted["ar"])
        if not found or len(parts) + len(found) > 4:
            return None
        parts += found
        t = t[: mounted.start()] + " , " + t[mounted.end() :]
    for more in reversed(list(_WITH.finditer(t))):
        what = more["what"] or more["ar"]
        found = _listed(what) if re.search(r"[^\W\d_]{3}", what) else None
        # motors without a place may be meant as the drives of the arm
        drives = any(c.family in ("stepper", "bldc", "servo") for c in found or [])
        if found and not drives and len(parts) + len(found) <= 4:
            parts = found + parts
            t = t[: more.start()] + " , " + t[more.end() :]
    t = _AXES.sub(" ", _ALL.sub(" ", t))
    load = _LOAD.search(t)
    kg = None
    if load:
        n, unit = load["n"] or load["m"], (load["u"] or load["v"]).lower()
        one = _KILOS.get(unit[:2], 1.0)
        kg = round(one * ({"نصف": 0.5, "ربع": 0.25}.get(n) or _number(n)), 6)
        t = t[: load.start()] + " " + t[load.end() :]
    for rx in _JOB.values():
        t = rx.sub(" ", t)
    got = _changes(ARM, t, {k: v[0] for k, v in arm6.PARAMS.items()})
    sizes, missing, rest = got if got is not None else ({}, [], " ".join(_unknown(ARM, t)))
    if missing:
        return None
    left = [w for w in re.findall(r"[^\W_]+", rest.lower())]
    if any(w not in _CHAIN_WORDS and w[1:] not in _CHAIN_WORDS for w in left):
        return None
    old = opened.added if opened else []
    if any(a.get("length") for a in old):
        return Edit({
            "en": "The open arm has an added part cut to its own length, which this run cannot "
            "take along. Nothing was started.",
            "ar": "في الذراع المفتوحة قطعة مضافة بطول خاص لا يستطيع هذا التشغيل أخذها. "
            "لم يبدأ شيء.",
        })  # fmt: skip
    away = [a for a in old if (a.get("mate") or {}).get("host", "base_plate") != "base_plate"]
    if away:
        names = ", ".join(CATALOGUE[str(a["component"])].name for a in away)
        return Edit({
            "en": f"The open arm carries {names} away from the base plate. This run takes added "
            "parts on the base plate only, and moving them would leave their weight out of the "
            "strength and the torques. Nothing was started.",
            "ar": f"في الذراع المفتوحة {names} مثبتة بعيدًا عن لوح القاعدة. يقبل هذا التشغيل القطع "
            "المضافة على لوح القاعدة فقط، ونقلها يُسقط وزنها من حساب المتانة والعزوم. لم يبدأ شيء.",
        })  # fmt: skip
    if len(old) + len(parts) > 4:
        return Edit({
            "en": f"The open arm has {len(old)} added parts; this run takes four at most, on the "
            "base plate. Nothing was started.",
            "ar": f"في الذراع المفتوحة {len(old)} قطع مضافة؛ يقبل هذا التشغيل أربعًا على الأكثر "
            "على لوح القاعدة. لم يبدأ شيء.",
        })  # fmt: skip
    if opened:
        parts = [CATALOGUE[str(a["component"])] for a in old] + parts
        now = {k: v for k, v in opened.params.items() if v != arm6.PARAMS[k][0]}
        if parts and "plate_size" not in sizes:
            now["plate_size"] = 260.0  # said in the text
        sizes = now | sizes
    if kg is not None and not 0 <= kg <= _HEAVIEST:
        return Edit({
            "en": f"This arm is calculated for a payload up to {_HEAVIEST:g} kg, not {kg:g} kg; "
            "nothing was started.",
            "ar": f"تُحسب هذه الذراع لحمولة حتى {_HEAVIEST:g} كغ، لا {kg:g} كغ؛ لم يبدأ شيء.",
        })  # fmt: skip
    for name, v in sizes.items():
        lo, hi = arm6.PARAMS[name][1:3]
        if not lo <= v <= hi:
            return Edit({
                "en": f"{_label(ARM, name)} can be {_range(ARM, name)}; {_fmt(ARM, name, v)} is "
                "outside that, so nothing was started.",
                "ar": f"{ARM.arabic[name]}: المدى الممكن {_range(ARM, name)}، والقيمة "
                f"{_fmt(ARM, name, v)} خارجه، لذلك لم يبدأ شيء.",
            })  # fmt: skip
    if parts and 0 < sizes.get("plate_size", 0) < 260:
        return Edit({
            "en": "Parts on the base plate need its widest size, 260 mm; nothing was started.",
            "ar": "القطع على لوح القاعدة تحتاج أكبر مقاس له، 260 مم؛ لم يبدأ شيء.",
        })  # fmt: skip
    args: dict[str, Any] = {"params": sizes, "parts": [c.id for c in parts], "picture": picture}
    if kg is not None:
        args["payload_kg"] = kg
    which = (
        ("The arm open in the studio in one go", "الذراع المفتوحة في الاستوديو دفعة واحدة")
        if opened
        else ("Six-axis arm in one go", "الذراع سداسية المحاور دفعة واحدة")
        if made or sizes
        else ("No arm is open, so the standard six-axis arm in one go",
              "لا توجد ذراع مفتوحة، فالذراع القياسية سداسية المحاور دفعة واحدة")
    )  # fmt: skip
    grown = opened is not None and bool(parts) and opened.params["plate_size"] != 260
    names = ", ".join(c.name for c in parts)
    pdf = bool(re.search(r"\bpdf\b", line, re.I))
    wide = (" (made 260 mm wide)", " (بعد توسيعه إلى 260 مم)") if grown else ("", "")
    return Edit(
        {
            "en": f"{which[0]}: design, collisions along its motion, strength, physics, "
            + ("picture, " if picture else "") + "parts list and report (two to four minutes)"
            + (f". On the base plate{wide[0]}: {names}" if parts else "")
            + (". The report is a Markdown file, not a PDF" if pdf else ""),
            "ar": f"{which[1]}: التصميم والتصادم على طول الحركة والمتانة "
            "والفيزياء" + (" والصورة" if picture else "")
            + " وقائمة القطع والتقرير (من دقيقتين إلى أربع)"
            + (f". على لوح القاعدة{wide[1]}: {names}" if parts else "")
            + (". التقرير ملف Markdown وليس PDF" if pdf else ""),
        },
        args,
        "machine.studio",
        "CAD, finite elements, MuJoCo, Blender",
    )  # fmt: skip


def read(text: str, studio: dict[str, Any] | None = None) -> Edit | None:
    """The change this message asks for, or None when it is about something else."""
    if len(text) > MAX_TEXT:
        return None
    line = " ".join(text.split()).strip(" .!")
    whole = everything(line, studio)
    if whole is not None:
        return whole
    opened = _opened(studio)
    said = (
        ENCLOSURE
        if _ENCLOSURE.search(line)
        else WALKER
        if _WALKER.search(line)
        else ARM
        if _ARM.search(line)
        or _ARM_ASKED_FOR.search(line)
        or (_STUDIO.search(line) and _SIX.search(line))
        else None
    )
    d = said or opened
    # the body is a part of the machine, not a person
    about = re.sub(r"\bbody\b", " ", line, flags=re.I) if d is WALKER else line
    if d is None or _OTHER.search(about):
        return None
    is_open, named = opened is d, said is not None
    m = _model(d, studio if is_open else None)
    question, no = bool(_ASK.search(line)), bool(_NOT.search(line))
    if is_open and not question and not no:
        moved = _add(line, m) or _remove(line, m)
        if moved is not None:
            return moved
    # words about parts never set a parameter: "put a 200 mm hole in the base plate"
    parts = is_open and bool(_ADD.match(line) or _REMOVE.match(line))
    got = _changes(d, line, m.params)
    if got is None and d is not ARM:
        if no or question or parts or _unknown(d, _MOVE.sub(" ", d.called.sub(" ", line))):
            return None
        if is_open and _MOVE.search(line) and not _STUDIO.search(line):
            return Edit(_PLAYS[d.key])
        if not (named and _BUILD.search(line)):
            return None
        return m.edit({
            "en": f"Building {d.what[0]} for the engineering studio",
            "ar": f"بناء {d.what[1]} لاستوديو الهندسة",
        })  # fmt: skip
    if got is None:
        opens = _ARM_PLAIN.search(line) or (_OPEN.search(line) and not _ARM_ASKED_FOR.search(line))
        if named and not parts and opens and not no and not question:
            return m.edit({
                "en": f"Building {d.what[0]} for the engineering studio",
                "ar": f"بناء {d.what[1]} لاستوديو الهندسة",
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
        have = ", ".join(_label(d, k) for k in d.params)
        return Edit({
            "en": f"Nothing was changed: this design has no setting for “{rest}” here. "
            f"What can be set: {have}. Joints are turned with the joint sliders.",
            "ar": f"لم يتغير شيء: لا يوجد في هذا التصميم إعداد لـ«{rest}» هنا. "
            f"ما يمكن ضبطه: {'، '.join(d.arabic[k] for k in d.params)}. "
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
        now = f"{_fmt(d, name, m.params[name])}"
        return Edit({
            "en": f"{_label(d, name)} is {now} now; it can be {_range(d, name)}."
            + ("" if question else " Which value do you want?"),
            "ar": f"{d.arabic[name]} الآن {now}؛ المدى الممكن {_range(d, name)}."
            + ("" if question else " ما القيمة التي تريدها؟"),
        })  # fmt: skip
    if missing:
        return Edit({
            "en": f"I read a value for {_label(d, next(iter(new)))} but none for "
            f"{_label(d, missing[0])}, so nothing was changed. Please give both.",
            "ar": f"وجدت قيمة لـ{d.arabic[next(iter(new))]} ولم أجد قيمة لـ{d.arabic[missing[0]]}، "
            "لذلك لم يتغير شيء. اذكر القيمتين.",
        })  # fmt: skip
    for name, v in new.items():
        lo, hi = d.params[name][1:3]
        if not lo <= v <= hi:
            return Edit({
                "en": f"{_label(d, name)} can be {_range(d, name)}; {_fmt(d, name, v)} is "
                f"outside that, so nothing was changed (it is "
                f"{_fmt(d, name, m.params[name])} now).",
                "ar": f"{d.arabic[name]}: المدى الممكن {_range(d, name)}، والقيمة "
                f"{_fmt(d, name, v)} خارجه، لذلك لم يتغير شيء "
                f"(القيمة الآن {_fmt(d, name, m.params[name])}).",
            })  # fmt: skip
    en, ar = [], []
    for name, v in new.items():
        old = m.params[name]
        if name == "finish":
            (a, b), (c, e) = d.finishes[old >= 0.5], d.finishes[v >= 0.5]
            en.append(f"Finish {a} → {c}")
            ar.append(f"اللون {b} → {e}")
        else:
            en.append(f"{_label(d, name)} {_fmt(d, name, old)} → {_fmt(d, name, v)}")
            ar.append(f"{d.arabic[name]} {_fmt(d, name, old)} → {_fmt(d, name, v)}")
    return m.edit({"en": "; ".join(en), "ar": "؛ ".join(ar)}, params=m.params | new)
