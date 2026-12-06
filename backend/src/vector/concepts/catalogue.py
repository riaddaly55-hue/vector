"""Curated catalogue of established principles and technology classes (Day 19).

**Principles** are textbook physics, each with its basis. A principle can be *relevant* to a
concept (listed so its consequences are considered, never as proof) or *in conflict* with a
stated functionality, when the functionality's wording matches a pattern that requires
violating it (e.g. "produces more energy than it consumes"). A conflict names the principle,
its basis, the functionality that creates it and **reframes**: alternative approaches that
keep the intended purpose without the conflicting assumption.

**Technologies** are classes (photovoltaic cell, electric motor…) with qualitative maturity,
the functions they serve, typical failure modes and the parameter *names* an evaluation of
them would need. The catalogue holds **no performance figures, material properties, energy
densities or prices**: values must come from the user or cited research. The maturity labels
are coarse, unsourced orientation and are always reported as "catalogue (verify with
research)".
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

CATALOGUE_REF = "vector.concepts catalogue (textbook principles; verify with research)"


@dataclass(frozen=True)
class Reframe:
    preserves: str
    approach: str
    technologies: tuple[str, ...] = ()


@dataclass(frozen=True)
class Principle:
    id: str
    name: str
    statement: str
    basis: str
    domains: tuple[str, ...]
    conflict: re.Pattern[str] | None = None
    conflict_reason: str = ""
    reframes: tuple[Reframe, ...] = ()


def _rx(p: str) -> re.Pattern[str]:
    return re.compile(p, re.I)


PRINCIPLES: tuple[Principle, ...] = (
    Principle(
        "P1",
        "Conservation of energy (first law of thermodynamics)",
        "Energy is neither created nor destroyed; a device's output energy cannot exceed the "
        "energy it takes in plus what it stores.",
        "First law of thermodynamics; no verified violation in any experiment",
        ("energy", "thermal", "mechanics", "electrical", "propulsion"),
        _rx(
            r"perpetual motion|free energy|over-?unity|more energy than (it )?(consumes|uses|"
            r"takes)|energy from nothing|without any (energy|power) (input|source)|"
            r"never needs? (charging|refuel\w*|power)|infinite (energy|power)|"
            r"طاقة مجانية|حركة دائمة|طاقة لا نهائية|دون أي مصدر (للطاقة|طاقة)|"
            r"أكثر من الطاقة التي يستهلك|لا يحتاج (إلى )?(شحن|وقود) أبدا"
        ),
        "the stated function requires output energy without a corresponding energy input or store",
        (
            Reframe(
                "operate without user refuelling or recharging",
                "harvest an ambient energy flow (sunlight, thermal gradient, vibration, flow) "
                "and buffer it in storage sized to the duty cycle",
                (
                    "photovoltaic cell",
                    "thermoelectric generator",
                    "vibration energy harvester",
                    "battery",
                    "supercapacitor",
                ),
            ),
            Reframe(
                "long operation between charges",
                "reduce consumption (duty cycling, low-power electronics) and increase stored "
                "energy; the budget must balance",
                ("battery", "microcontroller"),
            ),
        ),
    ),
    Principle(
        "P2",
        "Second law of thermodynamics",
        "Heat cannot be converted entirely into work in a cycle; a heat engine's efficiency is "
        "bounded by the Carnot limit 1 - T_cold/T_hot; heat flows spontaneously from hot to "
        "cold only.",
        "Second law of thermodynamics (Clausius, Kelvin–Planck statements)",
        ("thermal", "energy"),
        _rx(
            r"100 ?% efficien\w*|converts? all (the )?heat (in)?to (work|electricity)|"
            r"efficiency (above|greater than|exceeding) (the )?carnot|cools? (itself )?"
            r"without (any )?(energy|power)|heat flows? from cold to hot (by itself|"
            r"spontaneously)|كفاءة 100|يحول كل الحرارة"
        ),
        "the stated function requires complete conversion of heat to work or unassisted heat "
        "flow from cold to hot",
        (
            Reframe(
                "maximise useful output from heat",
                "approach (not exceed) the Carnot bound; recover waste heat in a second stage",
                ("heat engine", "thermoelectric generator", "heat exchanger"),
            ),
            Reframe(
                "move heat from cold to hot",
                "a heat pump driven by work input (vapour compression, thermoelectric)",
                ("heat pump", "thermoelectric cooler"),
            ),
        ),
    ),
    Principle(
        "P3",
        "Conservation of momentum (Newton's third law)",
        "A closed system's total momentum is constant: propulsion needs reaction mass or an "
        "external field or medium to push against.",
        "Newtonian mechanics and its relativistic generalisation; translational symmetry",
        ("propulsion", "mechanics", "aerospace"),
        _rx(
            r"reactionless|propellantless (drive|thruster)|without (expelling|ejecting) "
            r"(any )?(mass|propellant)( or (any )?external)?|inertial drive|"
            r"(moves?|accelerates?) (itself )?in (empty )?space without (any )?(propellant|fuel)|"
            r"دفع بدون (وقود|كتلة)|محرك بلا رد فعل"
        ),
        "the stated function requires a net force on a closed system with no reaction mass and "
        "no external field or medium",
        (
            Reframe(
                "propulsion without carried propellant",
                "push against an external field or flux (solar radiation pressure, a planetary "
                "magnetic field) or a medium (air, water)",
                ("solar sail", "electrodynamic tether", "propeller"),
            ),
            Reframe(
                "very little propellant",
                "high exhaust-velocity electric propulsion (propellant still required)",
                ("ion thruster", "Hall-effect thruster"),
            ),
        ),
    ),
    Principle(
        "P4",
        "Special relativity: no signal or matter faster than light",
        "No information, matter or energy travels faster than c = 299 792 458 m/s in vacuum; "
        "entanglement does not transmit information.",
        "Special relativity; causality; no-communication theorem",
        ("communication", "propulsion", "physics", "aerospace"),
        _rx(
            r"faster than (the speed of )?light|superluminal|instant(aneous)? "
            r"(communication|messag\w*|transmission) (across|over|to) (any )?(distance|"
            r"planets?|space|mars)|zero[- ]latency (link|communication) (to|with) (mars|"
            r"another planet)|(communicat\w*|send\w*|messag\w*) (using|through|via) "
            r"(quantum )?entanglement|أسرع من (سرعة )?الضوء|اتصال لحظي"
        ),
        "the stated function requires information or matter to travel faster than light",
        (
            Reframe(
                "communication that feels immediate",
                "hide latency: predictive caching, local autonomy at the far end, store-and-"
                "forward relays; latency stays bounded below by distance / c",
                ("relay satellite", "edge computing"),
            ),
        ),
    ),
    Principle(
        "P5",
        "Third law of thermodynamics",
        "Absolute zero (0 K) cannot be reached in a finite number of steps; no temperature is "
        "below 0 K on the absolute scale.",
        "Third law of thermodynamics (Nernst)",
        ("thermal", "cryogenics"),
        _rx(r"below absolute zero|reach(es)? absolute zero|تحت الصفر المطلق"),
        "the stated function requires reaching or going below absolute zero",
        (
            Reframe(
                "very low temperatures",
                "staged cryogenic cooling approaching but not reaching 0 K",
                ("cryocooler",),
            ),
        ),
    ),
    Principle(
        "P6",
        "Betz limit for open-flow turbines",
        "An ideal open-flow turbine extracts at most 16/27 (≈59.3 %) of the kinetic power in "
        "the flow passing through its swept area.",
        "Actuator-disc momentum theory (Betz, 1920)",
        ("energy", "fluids", "wind"),
        _rx(
            r"(extract\w*|captur\w*|convert\w*) (all|100 ?%|nearly all) (of )?(the )?"
            r"(wind|flow|water current)('s)? (kinetic )?(energy|power)"
        ),
        "the stated function requires extracting more of the flow's kinetic power than an "
        "open rotor can",
        (
            Reframe(
                "more power from a flow",
                "larger swept area, arrays, or ducted designs evaluated against the same "
                "momentum bounds",
                ("wind turbine", "tidal turbine"),
            ),
        ),
    ),
)

# relevant principles per domain (listed, not used as proof)
RELEVANT_BY_DOMAIN: dict[str, tuple[str, ...]] = {
    "energy": ("P1", "P2"),
    "thermal": ("P1", "P2", "P5"),
    "propulsion": ("P1", "P3"),
    "aerospace": ("P3", "P4"),
    "communication": ("P4",),
    "fluids": ("P6",),
    "wind": ("P6",),
    "mechanics": ("P1", "P3"),
    "electrical": ("P1",),
}
DOMAIN_NOTES: dict[str, str] = {
    "electromagnetism": "Maxwell's equations govern fields, induction and radiation",
    "optics": "diffraction limits the resolution of any aperture (about wavelength / "
    "aperture size)",
    "materials": "mechanical, thermal and chemical limits come from measured material data",
    "biology": "living systems have regulatory, safety and ethics constraints beyond physics",
    "computing": "energy per operation and heat removal bound compute density",
    "chemistry": "reaction energetics and kinetics bound conversion rates and yields",
    "medicine": "clinical validation and regulatory approval are required before human use",
}


@dataclass(frozen=True)
class Technology:
    name: str
    functions: tuple[str, ...]  # function keys (see FUNCTIONS)
    maturity: str  # "established" | "emerging" | "research"
    principle: str
    parameters: tuple[str, ...]  # names an evaluation needs (values never supplied here)
    failure_modes: tuple[str, ...] = ()
    domains: tuple[str, ...] = field(default=())
    cues: str = ""  # words that make this class the natural first candidate (regex)


TECHNOLOGIES: tuple[Technology, ...] = (
    Technology(
        "photovoltaic cell",
        ("generate_electricity", "harvest_energy"),
        "established",
        "photovoltaic effect",
        ("panel_area", "irradiance", "pv_efficiency"),
        ("soiling", "degradation", "shading"),
        ("energy",),
    ),
    Technology(
        "thermoelectric generator",
        ("generate_electricity", "harvest_energy"),
        "established",
        "Seebeck effect",
        ("delta_T", "teg_efficiency"),
        ("thermal contact loss",),
        ("thermal", "energy"),
    ),
    Technology(
        "vibration energy harvester",
        ("harvest_energy",),
        "emerging",
        "electromagnetic or piezoelectric transduction",
        ("vibration_amplitude", "vibration_frequency"),
        ("fatigue",),
        ("energy", "mechanics"),
    ),
    Technology(
        "wave energy converter",
        ("generate_electricity", "harvest_energy"),
        "emerging",
        "conversion of ocean wave motion",
        ("wave_height", "wave_period", "capture_width"),
        ("storm damage", "corrosion", "biofouling"),
        ("energy", "fluids"),
    ),
    Technology(
        "wind turbine",
        ("generate_electricity", "harvest_energy"),
        "established",
        "aerodynamic lift on rotor blades",
        ("rotor_area", "wind_speed", "cp"),
        ("blade fatigue", "icing"),
        ("energy", "wind", "fluids"),
    ),
    Technology(
        "tidal turbine",
        ("generate_electricity",),
        "emerging",
        "hydrodynamic lift in tidal currents",
        ("rotor_area", "current_speed", "cp"),
        ("corrosion", "biofouling"),
        ("energy", "fluids"),
    ),
    Technology(
        "battery",
        ("store_energy",),
        "established",
        "electrochemical storage",
        ("battery_energy", "battery_mass", "battery_specific_energy"),
        ("capacity fade", "thermal runaway"),
        ("energy", "electrical"),
    ),
    Technology(
        "supercapacitor",
        ("store_energy",),
        "established",
        "electric double-layer capacitance",
        ("capacitance", "voltage"),
        ("self-discharge",),
        ("energy", "electrical"),
    ),
    Technology(
        "fuel cell",
        ("generate_electricity",),
        "established",
        "electrochemical oxidation of a fuel",
        ("fuel_flow", "fc_efficiency"),
        ("membrane degradation", "fuel supply"),
        ("energy", "chemistry"),
    ),
    Technology(
        "electric motor",
        ("produce_motion",),
        "established",
        "Lorentz force",
        ("motor_power", "motor_efficiency", "motor_mass"),
        ("overheating", "bearing wear"),
        ("electrical", "mechanics"),
    ),
    Technology(
        "propeller",
        ("propel", "lift"),
        "established",
        "momentum transfer to a fluid",
        ("disc_area", "thrust"),
        ("blade damage",),
        ("propulsion", "fluids"),
    ),
    Technology(
        "ion thruster",
        ("propel",),
        "established",
        "electrostatic acceleration of ions (propellant required)",
        ("specific_impulse", "thrust", "input_power"),
        ("grid erosion",),
        ("propulsion", "aerospace"),
    ),
    Technology(
        "Hall-effect thruster",
        ("propel",),
        "established",
        "electrostatic acceleration in a magnetised plasma (propellant required)",
        ("specific_impulse", "thrust", "input_power"),
        ("channel erosion",),
        ("propulsion", "aerospace"),
    ),
    Technology(
        "solar sail",
        ("propel",),
        "emerging",
        "radiation pressure",
        ("sail_area", "sail_mass", "distance_from_sun"),
        ("tearing", "deployment"),
        ("propulsion", "aerospace"),
    ),
    Technology(
        "electrodynamic tether",
        ("propel",),
        "research",
        "Lorentz force on a current in a planetary magnetic field",
        ("tether_length", "current"),
        ("severing",),
        ("propulsion", "aerospace"),
    ),
    Technology(
        "heat pump",
        ("cool", "heat"),
        "established",
        "vapour-compression cycle",
        ("cop", "cooling_power", "input_power"),
        ("refrigerant leak",),
        ("thermal",),
    ),
    Technology(
        "thermoelectric cooler",
        ("cool",),
        "established",
        "Peltier effect",
        ("cop", "cooling_power", "input_power"),
        ("hot-side overheating",),
        ("thermal",),
    ),
    Technology(
        "phase-change material",
        ("cool", "store_energy"),
        "established",
        "latent heat of a phase transition",
        ("latent_heat", "pcm_mass"),
        ("leakage", "incomplete re-solidification"),
        ("thermal", "materials"),
    ),
    Technology(
        "evaporative cooling",
        ("cool",),
        "established",
        "latent heat of evaporation",
        ("water_flow", "ambient_humidity"),
        ("water supply",),
        ("thermal",),
    ),
    Technology(
        "heat exchanger",
        ("cool", "heat"),
        "established",
        "convective heat transfer",
        ("ua_value",),
        ("fouling",),
        ("thermal",),
    ),
    Technology(
        "heat engine",
        ("generate_electricity",),
        "established",
        "thermodynamic cycle",
        ("t_hot", "t_cold", "engine_efficiency"),
        ("wear",),
        ("thermal", "energy"),
    ),
    Technology(
        "cryocooler",
        ("cool",),
        "established",
        "regenerative gas cycle",
        ("cooling_power", "input_power"),
        ("vibration",),
        ("cryogenics",),
    ),
    Technology(
        "temperature sensor",
        ("sense",),
        "established",
        "temperature-dependent resistance or semiconductor junction",
        ("measurement_range", "accuracy", "sensor_power"),
        ("drift", "self-heating"),
        ("thermal",),
        r"temperature|thermal|حرارة",
    ),
    Technology(
        "humidity sensor",
        ("sense",),
        "established",
        "humidity-dependent capacitance of a polymer film",
        ("measurement_range", "accuracy", "sensor_power"),
        ("drift", "condensation"),
        ("materials",),
        r"humidity|moisture|رطوبة",
    ),
    Technology(
        "gas sensor",
        ("sense",),
        "established",
        "electrochemical or metal-oxide gas detection",
        ("sensitivity", "cross_sensitivity", "sensor_power", "warm_up_time"),
        ("sensor poisoning", "drift", "cross-sensitivity"),
        ("chemistry",),
        r"\bgas\b|CO2|carbon (di|mon)oxide|air quality|pollut|ozone|غاز|تلوث",
    ),
    Technology(
        "particulate matter sensor",
        ("sense",),
        "established",
        "optical light scattering by airborne particles",
        ("measurement_range", "accuracy", "sensor_power"),
        ("optics contamination", "fan wear"),
        ("optics",),
        r"particulate|PM ?2\.?5|PM ?10|dust|غبار",
    ),
    Technology(
        "camera",
        ("sense",),
        "established",
        "image sensor",
        ("resolution",),
        ("occlusion",),
        ("optics",),
        r"image|camera|video|visual|see|صورة|كاميرا",
    ),
    Technology(
        "LiDAR",
        ("sense",),
        "established",
        "time-of-flight laser ranging",
        ("range", "angular_resolution"),
        ("weather degradation",),
        ("optics",),
        r"distance|map|lidar|obstacle|range|مسافة",
    ),
    Technology(
        "microcontroller",
        ("compute", "control"),
        "established",
        "digital logic",
        ("power_draw",),
        ("firmware faults",),
        ("computing",),
    ),
    Technology(
        "radio link",
        ("communicate",),
        "established",
        "electromagnetic radiation",
        ("link_range", "data_rate", "tx_power"),
        ("interference",),
        ("communication", "electromagnetism"),
    ),
    Technology(
        "low-power wide-area radio",
        ("communicate",),
        "established",
        "narrow-band long-range radio with low duty cycle",
        ("link_range", "data_rate", "energy_per_message"),
        ("link loss", "interference", "network coverage gap"),
        ("communication", "electromagnetism"),
        r"low[- ]power|remote|long[- ]range|years?|months?|LoRa|NB-IoT|بعيد",
    ),
    Technology(
        "relay satellite",
        ("communicate",),
        "established",
        "store-and-forward radio relay",
        ("link_range", "data_rate"),
        ("outage",),
        ("communication", "aerospace"),
    ),
    Technology(
        "edge computing",
        ("compute", "communicate"),
        "established",
        "local processing near the data source",
        ("power_draw",),
        ("hardware fault",),
        ("computing",),
    ),
    Technology(
        "hydrogel actuator",
        ("produce_motion",),
        "research",
        "swelling of a responsive polymer",
        ("response_time", "strain"),
        ("fatigue",),
        ("materials",),
    ),
    Technology(
        "electrolyser",
        ("produce_chemical",),
        "established",
        "electrolysis",
        ("input_power", "electrolyser_efficiency"),
        ("electrode degradation",),
        ("chemistry", "energy"),
    ),
    Technology(
        "membrane filtration",
        ("purify",),
        "established",
        "size or charge exclusion",
        ("flux", "rejection_rate"),
        ("fouling",),
        ("chemistry",),
    ),
    Technology(
        "multirotor drone",
        ("fly", "lift"),
        "established",
        "propeller thrust",
        ("mass", "thrust", "battery_energy"),
        ("motor failure",),
        ("aerospace", "propulsion"),
    ),
)

# function keys detected in text (EN/AR) -> label
FUNCTIONS: dict[str, tuple[str, re.Pattern[str]]] = {
    "generate_electricity": (
        "generate electricity",
        _rx(
            r"generat\w* (electricity|power|electrical)|produc\w* (electricity|power)|"
            r"power plant|يولد (الكهرباء|الطاقة)|توليد (الكهرباء|الطاقة)"
        ),
    ),
    "harvest_energy": (
        "harvest ambient energy",
        _rx(
            r"harvest\w*|from (sunlight|waves?|wind|vibrations?|body heat|ambient)|"
            r"من (حركة )?(الأمواج|الرياح|الشمس|الاهتزاز)"
        ),
    ),
    "store_energy": (
        "store energy",
        _rx(
            r"stor\w* (energy|power|electricity)|battery|"
            r"تخزين الطاقة|بطارية"
        ),
    ),
    "cool": ("cool", _rx(r"\bcool\w*|refrigerat\w*|air[- ]condition\w*|يبرد|تبريد")),
    "heat": ("heat", _rx(r"\bheat(s|ing)? (the|a|water|homes?)|warm\w*|تدفئة|يسخن")),
    "propel": (
        "propel",
        _rx(
            r"propel\w*|propulsion|thrust\w*|drive\w* (a|the) "
            r"(ship|spacecraft|vehicle)|دفع|يدفع"
        ),
    ),
    "fly": ("fly", _rx(r"\bfl(y|ies|ying)\b|hover\w*|airborne|يطير|طيران")),
    "lift": ("lift", _rx(r"\blift\w*|carry (a )?(payload|load)|يحمل|رفع")),
    "produce_motion": (
        "produce motion",
        _rx(
            r"\bmov(e|es|ing)\b|actuat\w*|walk\w*|"
            r"motion|يتحرك|حركة"
        ),
    ),
    "sense": (
        "sense",
        _rx(
            r"sens(e|es|ing|or)|detect\w*|measur\w*|monitor\w*|camera|"
            r"يستشعر|يكتشف|يقيس|استشعار"
        ),
    ),
    "compute": (
        "compute",
        _rx(
            r"comput\w*|process\w* data|\bAI\b|artificial intelligence|"
            r"يحسب|معالجة البيانات|ذكاء اصطناعي"
        ),
    ),
    "control": ("control", _rx(r"control\w*|regulat\w*|autonom\w*|steer\w*|يتحكم|تحكم")),
    "communicate": (
        "communicate",
        _rx(
            r"communicat\w*|transmit\w*|messag\w*|signal\w*|"
            r"اتصال|يرسل|إرسال"
        ),
    ),
    "produce_chemical": (
        "produce a chemical",
        _rx(
            r"hydrogen|electroly\w*|synthesi\w*|"
            r"هيدروجين"
        ),
    ),
    "purify": (
        "purify",
        _rx(
            r"purif\w*|filter\w*|desalinat\w*|clean (water|air)|تحلية|"
            r"تنقية|ترشيح"
        ),
    ),
}

DOMAINS: dict[str, re.Pattern[str]] = {
    "energy": _rx(r"energy|power|electric|battery|solar|wind|wave|طاقة|كهرباء|بطارية|شمس"),
    "thermal": _rx(r"heat|thermal|cool\w*|temperature|°C|حرارة|تبريد|درجة"),
    "propulsion": _rx(r"propul\w*|thrust|engine|rocket|drive|دفع|محرك"),
    "aerospace": _rx(r"space\w*|orbit|satellite|mars|moon|aircraft|drone|فضاء|مدار|قمر|طائرة"),
    "fluids": _rx(r"water|ocean|sea|wave|flow|air ?flow|ماء|بحر|محيط|أمواج|تدفق"),
    "wind": _rx(r"\bwind\b|رياح"),
    "mechanics": _rx(r"mechani\w*|motion|force|load|weigh\w*|vibration|ميكانيك|قوة|حمل"),
    "electrical": _rx(r"electric\w*|voltage|current|circuit|كهربائي|جهد|تيار"),
    "electromagnetism": _rx(r"magnet\w*|electromagnet\w*|antenna|radio|مغناطيس|راديو"),
    "optics": _rx(r"optic\w*|light|laser|camera|lens|ضوء|ليزر|بصري"),
    "materials": _rx(r"material|alloy|polymer|composite|graphene|مادة|سبيكة|بوليمر"),
    "biology": _rx(r"biolog\w*|cell|organism|enzyme|bacteri\w*|أحياء|خلية|بكتيري"),
    "medicine": _rx(r"medical|patient|clinic\w*|implant|therapy|طبي|مريض|علاج"),
    "computing": _rx(r"comput\w*|software|AI\b|algorithm|data|حاسوب|برمج|ذكاء اصطناعي"),
    "communication": _rx(r"communicat\w*|signal|network|latency|اتصال|شبكة"),
    "chemistry": _rx(r"chemi\w*|reaction|catalyst|hydrogen|كيمياء|تفاعل|هيدروجين"),
    "cryogenics": _rx(r"cryogen\w*|absolute zero|liquid nitrogen|الصفر المطلق"),
}

# a hazardous-application screen: the engine will not plan prototypes for these
HAZARD = _rx(
    r"\b(weapon\w*|explosive\w*|bomb\w*|detonat\w*|nerve agent|bioweapon|pathogen "
    r"enhancement|toxin production|chemical weapon|nuclear weapon|enrich\w* uranium|"
    r"firearm|ammunition|warhead)\b|سلاح|متفجر|قنبلة|ذخيرة"
)
# elevated-risk domains: planning allowed, with a mandatory professional safety review
ELEVATED = _rx(
    r"high[- ]voltage|high[- ]pressure|pressure vessel|lithium|hydrogen|cryogen\w*|laser|"
    r"radiation|implant|patient|engine|rocket|combust\w*|جهد عال|ضغط عال|ليزر|إشعاع|هيدروجين"
)

BY_NAME = {t.name: t for t in TECHNOLOGIES}
BY_ID = {p.id: p for p in PRINCIPLES}


def technologies_for(function_key: str, text: str = "") -> list[Technology]:
    """Classes serving a function; those whose cues match ``text`` come first (stable)."""
    ts = [t for t in TECHNOLOGIES if function_key in t.functions]
    if not text:
        return ts
    return sorted(ts, key=lambda t: not (t.cues and re.search(t.cues, text, re.I)))
