"""Concept intake: ordinary language (English or Arabic) -> a draft ``ConceptSpec``.

What the user *wrote* becomes ``origin: user`` (the sentence is kept verbatim): intended
functions, quantitative targets and limits ("at least 100 W", "لا تزيد عن 200 كغ"), stated
operating conditions, known inputs. What the rules *propose* is ``origin: inferred`` and
``confirmed: false``: scientific domains, candidate technology classes, acceptance criteria
derived from targets, and a few framing assumptions. Nothing missing is filled in: missing
targets, environment, energy source, size/mass limits and acceptance criteria are listed as
``unknowns``. The user inspects and corrects the draft before (or after) it is stored.
"""

from __future__ import annotations

import re
from typing import Any

from vector.concepts import catalogue as cat
from vector.concepts import units
from vector.concepts.spec import ConceptSpec
from vector.memory.text import language as detect_language

_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫", "0123456789.")
_SENT = re.compile(r"(?<=[.!?؟؛])\s+|\n+")
_UNIT_WORDS = sorted(
    {
        *units.ALIASES,
        *[
            "kWh",
            "MWh",
            "Wh",
            "kW",
            "MW",
            "GW",
            "mW",
            "W",
            "kg",
            "g",
            "t",
            "km/h",
            "m/s",
            "km",
            "cm",
            "mm",
            "m",
            "h",
            "hr",
            "hrs",
            "hours",
            "hour",
            "min",
            "minutes",
            "s",
            "seconds",
            "days",
            "day",
            "years",
            "year",
            "months",
            "month",
            "weeks",
            "week",
            "mWh",
            "mAh",
            "Ah",
            "µW",
            "uW",
            "°C",
            "°F",
            "K",
            "kV",
            "V",
            "mA",
            "A",
            "kPa",
            "MPa",
            "Pa",
            "bar",
            "L",
            "kN",
            "N",
            "kJ",
            "MJ",
            "J",
            "%",
            "percent",
            "m^2",
            "m2",
            "m^3",
            "rpm",
            "Hz",
            "kHz",
        ],
    },
    key=len,
    reverse=True,
)
_NUM = re.compile(
    r"(?P<num>-?\d+(?:[.,]\d+)?)\s?(?P<unit>"
    + "|".join(re.escape(u) for u in _UNIT_WORDS)
    + r")(?![A-Za-zء-ي])"
)
_GE = re.compile(
    r"at least|no less than|not less than|minimum(?: of)?|\bmin\.?|more than|greater than|"
    r"above|over|exceed\w*|≥|>=|لا تقل عن|لا يقل عن|ألا تقل|ألا يقل|على الأقل|بحد أدنى|"
    r"أكثر من|يتجاوز",
    re.I,
)
_LE = re.compile(
    r"at most|no more than|not more than|maximum(?: of)?|\bmax\.?|less than|under|below|"
    r"up to|within|not exceed\w*|≤|<=|لا تزيد|لا يزيد|ألا تزيد|ألا يزيد|لا تتجاوز|لا يتجاوز|"
    r"على الأكثر|بحد أقصى|أقل من",
    re.I,
)
_FOR = re.compile(r"\bfor\s*$|\bلمدة\s*$", re.I)
_ENV = re.compile(
    r"desert|underwater|under water|deep sea|ocean|at sea|offshore|in space|orbit|vacuum|"
    r"on mars|on the moon|arctic|antarctic|polar|outdoor\w*|indoor\w*|in (a |the )?(city|"
    r"home|house|car|vehicle|factory|hospital)|worn on|wearable|on the body|humid\w*|"
    r"ambient|weather|rain|dust|صحراء|تحت الماء|في البحر|البحر|المحيط|في الفضاء|مدار|"
    r"المريخ|القمر|القطب|في الهواء الطلق|داخل المنزل|في المدينة|يرتدي|رطوبة|غبار",
    re.I,
)
_INPUT = re.compile(
    r"\b(runs? on|powered by|using|uses|from|fed by|fuelled by|fueled by)\b|يعمل (على|ب)|"
    r"باستخدام|يستخدم|من (حركة|الطاقة|الشمس|الرياح)",
    re.I,
)
_OUTCOME = re.compile(
    r"\b(so that|in order to|to allow|to enable|goal is|aim is|purpose is|so people can)\b|"
    r"لكي|بهدف|حتى يتمكن|الهدف",
    re.I,
)
_CONSUMING = {
    "cool",
    "heat",
    "propel",
    "fly",
    "lift",
    "produce_motion",
    "compute",
    "communicate",
    "sense",
    "control",
    "purify",
    "produce_chemical",
}
_SOURCE = {"generate_electricity", "harvest_energy", "store_energy"}
_ENERGY_WORDS = re.compile(r"battery|solar|fuel|power(ed)? by|mains|grid|بطارية|شمسي|وقود", re.I)

_QUANT_RULES: list[tuple[str, re.Pattern[str], str]] = [
    ("power", re.compile(r"cool\w* (power|capacity)|قدرة التبريد|تبريد", re.I), "cooling_power"),
    ("power", re.compile(r"generat\w*|produc\w*|output|يولد|توليد|بقدرة", re.I), "power_output"),
    ("power", re.compile(r"consum\w*|draw\w*|use[sd]? at most|يستهلك", re.I), "power_consumption"),
    ("energy", re.compile(r"battery|بطارية", re.I), "battery_energy"),
    ("energy", re.compile(r"per (day|year)|annual|سنوي|يومي", re.I), "energy_per_period"),
    ("mass", re.compile(r"payload|حمولة", re.I), "payload_mass"),
    ("mass", re.compile(r".", re.S), "mass"),
    ("time", re.compile(r"charg\w*|شحن", re.I), "charge_time"),
    ("time", re.compile(r"respon\w*|latency|استجابة", re.I), "response_time"),
    ("time", re.compile(r".", re.S), "operating_time"),
    (
        "temperature",
        re.compile(r"desert|ambient|outside|heat\b|weather|صحراء|الجو|حرارة", re.I),
        "ambient_temperature",
    ),
    ("temperature", re.compile(r".", re.S), "temperature"),
    ("length", re.compile(r"range|distance|مدى|مسافة", re.I), "range"),
    ("length", re.compile(r"depth|عمق", re.I), "depth"),
    ("length", re.compile(r"altitude|height|ارتفاع", re.I), "altitude"),
    ("length", re.compile(r".", re.S), "size"),
    ("speed", re.compile(r".", re.S), "speed"),
    ("dimensionless", re.compile(r"efficien\w*|كفاءة", re.I), "efficiency"),
]


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENT.split(text) if s and s.strip()]


def _quantity(dim: str | None, window: str) -> str:
    for d, rx, name in _QUANT_RULES:
        if d == dim and rx.search(window):
            return name
    return re.sub(r"\W+", "_", dim or "quantity").strip("_")[:30] or "quantity"


def _unit(u: str) -> str:
    u = units.ALIASES.get(u, u)
    return {
        "hours": "h",
        "hour": "h",
        "hr": "h",
        "hrs": "h",
        "m2": "m^2",
        "percent": "%",
        "months": "month",
        "weeks": "week",
        "years": "year",
        "days": "day",
    }.get(u, u)


def targets(text: str) -> list[dict[str, Any]]:
    """Quantities stated with a number and a unit, with the comparison (if any) and the
    sentence they came from."""
    out: list[dict[str, Any]] = []
    norm = text.translate(_AR_DIGITS)
    for n, s in enumerate(_sentences(norm)):
        prev_end = 0
        for m in _NUM.finditer(s):
            unit = _unit(m.group("unit"))
            value = float(m.group("num").replace(",", "."))
            # the clause since the previous quantity (a comparison never carries across)
            before = s[max(prev_end, m.start() - 60) : m.start()]
            before = re.split(r"\band\b|,|،", before)[-1] if prev_end else before
            after = s[m.end() : m.end() + 30]
            prev_end = m.end()
            ge, le = list(_GE.finditer(before)), list(_LE.finditer(before))
            last_ge = ge[-1].end() if ge else -1
            last_le = le[-1].end() if le else -1
            if last_ge < 0 and last_le < 0:
                op = ">=" if _FOR.search(before) and units.dimension_name(unit) == "time" else None
                op_source = "read from 'for N <time>'" if op else ""
            else:
                op = ">=" if last_ge > last_le else "<="
                op_source = "stated"
            dim = units.dimension_name(unit)
            out.append(
                {
                    "sentence": n,
                    "text": s,
                    "value": value,
                    "unit": unit,
                    "operator": op,
                    "operator_source": op_source,
                    "dimension": dim,
                    "quantity": _quantity(dim, before + " " + after),
                    "environment": bool(_ENV.search(s)) and op is None,
                }
            )
    return out


def function_keys(text: str) -> list[str]:
    return [k for k, (_label, rx) in cat.FUNCTIONS.items() if rx.search(text)]


def draft(text: str, *, title: str | None = None) -> dict[str, Any]:
    """A draft concept specification (a dict that validates as ``ConceptSpec``)."""
    lang = "ar" if detect_language(text) == "ar" else "en"
    sents = _sentences(text)
    first = sents[0] if sents else text
    spec: dict[str, Any] = {
        "title": (title or first)[:200],
        "original_idea": text[:20_000],
        "language": lang,
        "functions": [],
        "desired_outcomes": [],
        "environment": [],
        "requirements": [],
        "parameters": [],
        "constraints": [],
        "inputs": [],
        "assumptions": [],
        "unknowns": [],
        "domains": [],
        "technologies": [],
        "acceptance_criteria": [],
        "flags": [],
    }
    keys_seen: list[str] = []
    fn_req: dict[str, str] = {}
    for s in sents:
        ks = [k for k in function_keys(s) if k not in keys_seen]
        if not ks:
            continue
        keys_seen += ks
        fid = f"F{len(spec['functions']) + 1}"
        spec["functions"].append(
            {
                "id": fid,
                "text": s[:1000],
                "origin": "user",
                "source": {
                    "kind": "user",
                    "note": "function classes (intake rule): " + ", ".join(ks),
                },
            }
        )
        rid = f"R{len(spec['requirements']) + 1}"
        spec["requirements"].append(
            {"id": rid, "text": s[:1000], "kind": "function", "origin": "user"}
        )
        for k in ks:
            fn_req.setdefault(k, rid)
    names: set[str] = set()
    tgt = targets(text)
    for t in tgt:
        q = t["quantity"]
        base, i = q, 2
        while q in names:
            q, i = f"{base}_{i}", i + 1
        names.add(q)
        if t["environment"] or t["operator"] is None:
            spec["parameters"].append(
                {
                    "name": q,
                    "description": t["text"][:1000],
                    "value": t["value"],
                    "unit": t["unit"],
                    "kind": "supplied",
                    "confidence": "medium",
                    "origin": "user",
                    "source": {"kind": "user", "note": "stated in the idea"},
                }
            )
            if t["environment"]:
                spec["environment"].append(
                    {"id": f"EN{len(spec['environment']) + 1}", "text": t["text"][:1000]}
                )
            continue
        target = {"quantity": q, "operator": t["operator"], "value": t["value"], "unit": t["unit"]}
        limit = (
            t["operator"] == "<="
            and t["dimension"] in ("mass", "energy", "length", "volume", "power", "area")
            and q not in ("power_output", "cooling_power", "range")
        )
        note = "comparison " + t["operator_source"]
        if limit:
            spec["constraints"].append(
                {
                    "id": f"C{len(spec['constraints']) + 1}",
                    "text": t["text"][:1000],
                    "target": target,
                    "origin": "user",
                    "source": {"kind": "user", "note": note},
                }
            )
        else:
            parent = None
            for k, rid in fn_req.items():
                if cat.FUNCTIONS[k][1].search(t["text"]):
                    parent = rid
                    break
            spec["requirements"].append(
                {
                    "id": f"R{len(spec['requirements']) + 1}",
                    "text": t["text"][:1000],
                    "kind": "performance",
                    "target": target,
                    "function": parent,
                    "origin": "user",
                    "source": {"kind": "user", "note": note},
                }
            )
        spec["acceptance_criteria"].append(
            {
                "id": f"AC{len(spec['acceptance_criteria']) + 1}",
                "text": f"measured {q} {t['operator']} {t['value']:g} {t['unit']} under the "
                "stated operating conditions",
                "kind": "performance",
                "target": target,
                "origin": "inferred",
                "confirmed": False,
                "source": {"kind": "intake_rule", "note": "derived from a stated target"},
            }
        )
    for s in sents:
        if _ENV.search(s) and not any(e["text"] == s[:1000] for e in spec["environment"]):
            spec["environment"].append(
                {"id": f"EN{len(spec['environment']) + 1}", "text": s[:1000]}
            )
        if _INPUT.search(s):
            spec["inputs"].append({"id": f"I{len(spec['inputs']) + 1}", "text": s[:1000]})
        if _OUTCOME.search(s):
            spec["desired_outcomes"].append(
                {"id": f"O{len(spec['desired_outcomes']) + 1}", "text": s[:1000]}
            )
    spec["domains"] = [d for d, rx in cat.DOMAINS.items() if rx.search(text)]
    for k in keys_seen:
        for tech in cat.technologies_for(k)[:3]:
            if any(x["text"].startswith(tech.name + " ") for x in spec["technologies"]):
                continue
            spec["technologies"].append(
                {
                    "id": f"T{len(spec['technologies']) + 1}",
                    "text": f"{tech.name} (candidate for '{cat.FUNCTIONS[k][0]}')",
                    "origin": "inferred",
                    "confirmed": False,
                    "source": {"kind": "catalogue", "ref": cat.CATALOGUE_REF},
                }
            )

    def unknown(t: str) -> None:
        spec["unknowns"].append({"id": f"U{len(spec['unknowns']) + 1}", "text": t})

    def assume(t: str) -> None:
        spec["assumptions"].append(
            {
                "id": f"AS{len(spec['assumptions']) + 1}",
                "text": t,
                "origin": "inferred",
                "confirmed": False,
            }
        )

    if not spec["functions"]:
        unknown("No intended function could be identified; state what the concept must do.")
    for f in spec["requirements"]:
        if f["kind"] != "function":
            continue
        if not any(r.get("function") == f["id"] for r in spec["requirements"]):
            unknown(f"No quantitative performance target for {f['id']} ('{f['text'][:80]}').")
    if not spec["environment"]:
        unknown("The operating environment (where, conditions, ranges) is not stated.")
    consuming = [k for k in keys_seen if k in _CONSUMING]
    if consuming and not (set(keys_seen) & _SOURCE) and not _ENERGY_WORDS.search(text):
        unknown(
            "The energy source for "
            + ", ".join(cat.FUNCTIONS[k][0] for k in consuming)
            + " is not stated."
        )
    if not any(
        (c.get("target") or {}).get("quantity", "").endswith("mass")
        or (c.get("target") or {}).get("quantity") == "size"
        for c in spec["constraints"]
    ):
        unknown("No size or mass limit is stated.")
    if not tgt or all(t["operator"] is None for t in tgt):
        unknown("No measurable acceptance criterion is stated.")
    unknown("Required lifetime, duty cycle and maintenance interval are not stated.")
    if spec["parameters"] and spec["requirements"]:
        assume("The targets must hold at the stated environmental conditions.")
    if any(r.get("target") for r in spec["requirements"]):
        assume("Targets are continuous-operation values unless stated otherwise.")
    if cat.HAZARD.search(text):
        spec["flags"].append("hazardous_application")
    if cat.ELEVATED.search(text):
        spec["flags"].append("elevated_risk")
    ConceptSpec.model_validate(spec)  # the draft must validate
    return spec


def explicit_vs_inferred(spec: dict[str, Any]) -> dict[str, list[dict[str, str]]]:
    """Every element sorted by origin, for the user to inspect and correct."""
    out: dict[str, list[dict[str, str]]] = {"user": [], "inferred": [], "research": []}
    for group in (
        "functions",
        "desired_outcomes",
        "environment",
        "requirements",
        "constraints",
        "inputs",
        "assumptions",
        "unknowns",
        "technologies",
        "acceptance_criteria",
    ):
        for x in spec.get(group, []):
            origin = x.get("origin", "user")
            if group == "unknowns":
                origin = "inferred"
            out.setdefault(origin, []).append(
                {
                    "group": group,
                    "id": x["id"],
                    "text": x["text"][:200],
                    "confirmed": str(x.get("confirmed", True)).lower(),
                }
            )
    for p in spec.get("parameters", []):
        out.setdefault(p.get("origin", "user"), []).append(
            {
                "group": "parameters",
                "id": p["name"],
                "text": p.get("description", "")[:200],
                "confirmed": "true",
            }
        )
    out["inferred"] += [
        {"group": "domains", "id": d, "text": f"domain '{d}' (intake rule)", "confirmed": "false"}
        for d in spec.get("domains", [])
    ]
    return out


_CONCEPT = re.compile(
    r"\b(invent\w*|invention|new (device|machine|system|kind of)|a (device|machine|gadget|"
    r"system|vehicle) (that|which|to)|design (a|an) (device|machine|system|vehicle)|"
    r"could (we|i|someone) build|imagine a|concept for|idea for)\b|"
    r"اختراع|أخترع|جهاز (يولد|يقوم|يستطيع|قادر)|آلة (تولد|تقوم)|فكرة (جهاز|آلة|اختراع)|"
    r"تصميم (جهاز|آلة|نظام)",
    re.I,
)


def is_concept_request(text: str) -> bool:
    """A request to structure an idea for a device, machine or system (EN/AR rules)."""
    return bool(_CONCEPT.search(text))
