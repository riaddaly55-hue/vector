"""Optional model assistance for concept investigations (Day 19.1), library side.

The library never calls a model. The service sends :func:`prompt` through the Model Router
(routing policy, privacy, spending budget and Guardian all apply) and passes the raw answer to
:func:`parse`, which accepts only JSON matching the strict, versioned schema
``concept.model.v1`` for one of two tasks:

* ``interpretation``: functions, requirements (with optional targets), scientific domains,
  missing parameters, assumptions and ambiguities of the idea;
* ``architectures``: alternative engineering architectures (subsystems, components, functions,
  principles, assumptions).

Validation happens at two levels. A schema violation (wrong shape, unknown field, wrong
version or task) rejects the whole answer, so the service can ask once for a repair. Then each
item is checked on its own and rejected with reasons when it

* states a function or requirement whose ``quote`` is not in the idea text (user statements
  must be grounded in what the user wrote);
* contains a number that the idea text does not contain (unsupported numerical claim), or a
  target whose value, unit or quantity is not supported;
* uses certainty, novelty or feasibility wording ("proven", "will work", "novel", "is
  feasible"…), or claims a principle conflict is resolved or does not apply (the model may not
  override the rule-based scientific assessment);
* names an unknown domain, an invalid parameter name, or a parameter that already has a value.

Everything accepted is ``origin: inferred``, ``confirmed: false``, with ``source.kind: model``
and the router decision id as reference: a proposal for the user, never a user statement.
Missing parameters never carry values or units. The rule-based conflicts, classification and
feasibility levels are recomputed by the rules after any merge; the model cannot set them.
"""

from __future__ import annotations

import json
import re
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from vector.concepts import catalogue as cat
from vector.concepts import units

SCHEMA = "concept.model.v1"
TASKS = ("interpretation", "architectures")
MAX_RAW = 40_000
MAX_ARCHS = 4

SYSTEM = (
    "You assist an engineering concept-investigation system. You propose; you never conclude. "
    "Everything you return is recorded as an unverified proposal and checked by rules. Quote "
    "the user's idea exactly when you say the user stated something. Never add numbers that "
    "are not in the idea; never give values for missing parameters; never state that anything "
    "is proven, feasible, novel or guaranteed; never claim that a conflict with a physical law "
    "is resolved. Answer with a single JSON object and nothing else."
)

_CERTAIN = re.compile(
    r"\b(proven|prove[sd]?|guarantee\w*|certainly|definitely|undoubtedly|will (definitely )?"
    r"work|is (physically |technically )?(feasible|possible|achievable)|100 ?%|breakthrough|"
    r"revolutionary|novel|unprecedented|never before|first[- ]ever|world'?s first|patentable)\b"
    r"|مثبت|مضمون|بالتأكيد|ثوري|غير مسبوق|لأول مرة|ممكن فيزيائيا",
    re.I,
)
_OVERRIDE = re.compile(
    r"(does not|doesn't|no longer) (violate|conflict|contradict)|circumvent\w*|"
    r"bypass\w* (the )?(law|limit|thermodynamic)|beat\w* (the )?(carnot|betz)|"
    r"exceed\w* (the )?(carnot|betz)|overcom\w* (the )?(first|second) law|"
    r"no (conflict|violation)|لا يخالف|يتجاوز حد",
    re.I,
)
_NUM = re.compile(r"\d+(?:[.,]\d+)?")
_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫", "0123456789.")
_IDENT = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,39}$")

Short = Annotated[str, Field(min_length=1, max_length=300)]
Long = Annotated[str, Field(min_length=1, max_length=1000)]


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MTarget(_M):
    quantity: Annotated[str, Field(max_length=40)]
    operator: Literal["<=", ">=", "<", ">", "=="]
    value: float
    unit: Annotated[str, Field(max_length=40)] | None = None


class MFunction(_M):
    text: Long
    quote: Long


class MRequirement(_M):
    text: Long
    kind: Literal["function", "performance", "constraint", "interface", "environment"]
    quote: Long
    target: MTarget | None = None


class MParameter(_M):
    name: Annotated[str, Field(max_length=40)]
    why: Long


class MAssumption(_M):
    text: Long
    basis: Long


class MAmbiguity(_M):
    text: Long


class Interpretation(_M):
    schema_: Literal["concept.model.v1"] = Field(alias="schema")
    task: Literal["interpretation"]
    functions: list[MFunction] = Field(default_factory=list, max_length=12)
    requirements: list[MRequirement] = Field(default_factory=list, max_length=20)
    domains: list[Annotated[str, Field(max_length=40)]] = Field(default_factory=list, max_length=10)
    missing_parameters: list[MParameter] = Field(default_factory=list, max_length=20)
    assumptions: list[MAssumption] = Field(default_factory=list, max_length=12)
    ambiguities: list[MAmbiguity] = Field(default_factory=list, max_length=12)


class MComponent(_M):
    name: Annotated[str, Field(min_length=1, max_length=80)]
    function: Annotated[str, Field(max_length=40)] | None = None
    principle: Annotated[str, Field(max_length=200)] = ""


class MSubsystem(_M):
    name: Annotated[str, Field(min_length=1, max_length=80)]
    components: list[MComponent] = Field(min_length=1, max_length=8)


class MArchitecture(_M):
    name: Annotated[str, Field(min_length=1, max_length=120)]
    description: Long
    rationale: Long
    subsystems: list[MSubsystem] = Field(min_length=1, max_length=6)
    principles: list[Short] = Field(default_factory=list, max_length=8)
    assumptions: list[Short] = Field(default_factory=list, max_length=8)
    removes_assumption: Short | None = None


class Architectures(_M):
    schema_: Literal["concept.model.v1"] = Field(alias="schema")
    task: Literal["architectures"]
    architectures: list[MArchitecture] = Field(min_length=1, max_length=8)


class ModelOutputError(Exception):
    def __init__(self, errors: list[str]) -> None:
        super().__init__("; ".join(errors[:4]))
        self.errors = errors


_FORMATS = {
    "interpretation": (
        '{"schema": "concept.model.v1", "task": "interpretation", '
        '"functions": [{"text": str, "quote": "exact words from the idea"}], '
        '"requirements": [{"text": str, "kind": "function|performance|constraint|interface|'
        'environment", "quote": "exact words from the idea", "target": null or {"quantity": '
        'identifier, "operator": "<=|>=|<|>|==", "value": number written in the idea, "unit": '
        'unit written in the idea}}], "domains": [one of DOMAINS], "missing_parameters": '
        '[{"name": identifier, "why": str}], "assumptions": [{"text": str, "basis": str}], '
        '"ambiguities": [{"text": str}]}'
    ),
    "architectures": (
        '{"schema": "concept.model.v1", "task": "architectures", "architectures": [{"name": str, '
        '"description": str, "rationale": str, "subsystems": [{"name": str, "components": '
        '[{"name": str, "function": one of FUNCTIONS or null, "principle": str}]}], '
        '"principles": [str], "assumptions": [str], "removes_assumption": null or str}]}'
    ),
}
_ASK = {
    "interpretation": (
        "Interpret the concept below. Separate what the user stated (quote it exactly) from "
        "what you infer (assumptions, ambiguities). List parameters an engineer would need "
        "that are not given (names only, never values). Use only domains from DOMAINS."
    ),
    "architectures": (
        "Propose up to {n} alternative engineering architectures for the concept below that "
        "differ in principle or structure from the listed rule-based candidates. Use technology "
        "classes from TECHNOLOGIES where they fit; name anything else plainly (it will be "
        "marked hypothetical). If the concept has a principle conflict, an architecture may "
        "only avoid it by changing an assumption: name that assumption in removes_assumption."
    ),
}


def prompt(
    task: str,
    spec: dict[str, Any],
    *,
    assessment: dict[str, Any] | None = None,
    archs: list[dict[str, Any]] | None = None,
) -> str:
    ctx: dict[str, Any] = {
        "idea": spec["original_idea"][:6000],
        "language": spec.get("language", "en"),
        "rule_based": {
            "functions": [f["text"][:200] for f in spec.get("functions", [])][:12],
            "requirements": [
                {"id": r["id"], "text": r["text"][:200], "target": r.get("target")}
                for r in spec.get("requirements", [])
            ][:20],
            "domains": spec.get("domains", []),
            "unknowns": [u["text"][:160] for u in spec.get("unknowns", [])][:15],
        },
        "DOMAINS": sorted(cat.DOMAINS),
        "FUNCTIONS": sorted(cat.FUNCTIONS),
    }
    if task == "architectures":
        ctx["TECHNOLOGIES"] = [t.name for t in cat.TECHNOLOGIES]
        ctx["conflicts"] = [
            {"principle": c["principle_name"], "assumption": c["conflicting_assumption"]}
            for c in (assessment or {}).get("conflicts", [])
        ][:5]
        ctx["rule_based_architectures"] = [
            {"name": a["name"], "components": [c["name"] for c in a["components"]]}
            for a in (archs or [])
        ][:8]
    head = _ASK[task].format(n=MAX_ARCHS)
    return f"{head}\nReturn exactly: {_FORMATS[task]}\n\n" + json.dumps(ctx, ensure_ascii=False)


def repair_prompt(errors: list[str]) -> str:
    return (
        "Your answer was rejected for these reasons:\n- "
        + "\n- ".join(errors[:10])
        + "\nReturn the corrected single JSON object only, following the schema exactly."
    )


def _json(raw: str) -> dict[str, Any]:
    t = raw.strip()[:MAX_RAW]
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", t, re.S)
    if fence:
        t = fence.group(1)
    start, end = t.find("{"), t.rfind("}")
    if start < 0 or end <= start:
        raise ModelOutputError(["no JSON object found"])
    try:
        data = json.loads(t[start : end + 1])
    except json.JSONDecodeError as exc:
        raise ModelOutputError([f"invalid JSON: {exc.msg}"]) from exc
    if not isinstance(data, dict):
        raise ModelOutputError(["the answer must be a JSON object"])
    return data


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.translate(_AR_DIGITS)).strip().lower()


def numbers(text: str) -> set[float]:
    return {float(x.replace(",", ".")) for x in _NUM.findall(text.translate(_AR_DIGITS))}


def _unsupported_numbers(text: str, allowed: set[float]) -> list[str]:
    return sorted(
        {
            x
            for x in _NUM.findall(text.translate(_AR_DIGITS))
            if float(x.replace(",", ".")) not in allowed
        }
    )


def _wording(*texts: str) -> list[str]:
    why = []
    for t in texts:
        m = _CERTAIN.search(t)
        if m:
            why.append(f"certainty, novelty or feasibility wording ('{m.group(0)}')")
        m = _OVERRIDE.search(t)
        if m:
            why.append(f"claims to override an established principle ('{m.group(0)}')")
    return why


def _key(text: str) -> str:
    return re.sub(r"\W+", " ", text.lower()).strip()


def parse(task: str, raw: str, spec: dict[str, Any]) -> dict[str, Any]:
    """Validate a model answer. Returns ``{"accepted": {...}, "rejected": [...]}``; raises
    :class:`ModelOutputError` when the answer does not follow the schema or nothing in it is
    usable."""
    if task not in TASKS:
        raise ModelOutputError([f"unknown task {task!r}"])
    data = _json(raw)
    model = Interpretation if task == "interpretation" else Architectures
    try:
        parsed = model.model_validate(data)
    except ValidationError as exc:
        errs = [f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()[:10]]
        raise ModelOutputError(errs) from exc
    if isinstance(parsed, Interpretation):
        return _interpretation(parsed, spec)
    assert isinstance(parsed, Architectures)
    return _architectures(parsed, spec)


def _interpretation(p: Interpretation, spec: dict[str, Any]) -> dict[str, Any]:
    idea = spec["original_idea"]
    nidea = _norm(idea)
    allowed = numbers(idea)
    rejected: list[dict[str, Any]] = []
    acc: dict[str, list[Any]] = {
        k: []
        for k in (
            "functions",
            "requirements",
            "domains",
            "missing_parameters",
            "assumptions",
            "ambiguities",
        )
    }
    existing = {
        _key(x["text"])
        for g in ("functions", "requirements", "constraints", "assumptions", "unknowns")
        for x in spec.get(g, [])
    }

    def tkey(q: str, op: str, v: float, u: str | None) -> tuple[str, str, float]:
        si = units.to_si(v, u) if u else None
        return (q, op, round(si if si is not None else v, 9))

    have_targets = {
        tkey(t["quantity"], t["operator"], float(t["value"]), t.get("unit"))
        for g in ("requirements", "constraints")
        for x in spec.get(g, [])
        if (t := x.get("target"))
    }

    def reject(group: str, n: int, text: str, why: list[str]) -> None:
        rejected.append({"group": group, "index": n, "text": text[:200], "reasons": why})

    for n, f in enumerate(p.functions, 1):
        why = _wording(f.text)
        if _norm(f.quote) not in nidea:
            why.append("quote is not in the idea text (not grounded)")
        bad = _unsupported_numbers(f.text + " " + f.quote, allowed)
        if bad:
            why.append(f"unsupported numerical claim {bad}")
        if _key(f.text) in existing:
            why.append("duplicates an existing element")
        if why:
            reject("functions", n, f.text, why)
        else:
            acc["functions"].append(f.model_dump())
            existing.add(_key(f.text))
    for n, r in enumerate(p.requirements, 1):
        why = _wording(r.text)
        if _norm(r.quote) not in nidea:
            why.append("quote is not in the idea text (not grounded)")
        bad = _unsupported_numbers(r.text + " " + r.quote, allowed)
        if bad:
            why.append(f"unsupported numerical claim {bad}")
        if r.target is not None:
            t = r.target
            if not _IDENT.match(t.quantity):
                why.append("target quantity must be an identifier")
            if t.value not in allowed:
                why.append(f"target value {t.value:g} is not in the idea text")
            if t.unit is not None and units.parse(t.unit) is None:
                why.append(f"target unit {t.unit!r} is not recognised")
            if t.unit is not None and _norm(t.unit) not in nidea and t.unit not in idea:
                why.append(f"target unit {t.unit!r} is not written in the idea")
            if f"{t.value:g}" not in _norm(r.quote):
                why.append("the target value is not in the quoted words")
            if tkey(t.quantity, t.operator, float(t.value), t.unit) in have_targets:
                why.append("duplicates an existing target")
        if _key(r.text) in existing:
            why.append("duplicates an existing element")
        if why:
            reject("requirements", n, r.text, why)
        else:
            acc["requirements"].append(r.model_dump())
            existing.add(_key(r.text))
    for n, d in enumerate(p.domains, 1):
        if d not in cat.DOMAINS:
            reject("domains", n, d, [f"unknown domain (allowed: {', '.join(sorted(cat.DOMAINS))})"])
        elif d not in spec.get("domains", []) and d not in acc["domains"]:
            acc["domains"].append(d)
    have = {x["name"]: x for x in spec.get("parameters", [])}
    for n, m in enumerate(p.missing_parameters, 1):
        why = _wording(m.why)
        if not _IDENT.match(m.name):
            why.append("invalid parameter name")
        if m.name in have and (
            have[m.name].get("value") is not None or have[m.name].get("expression")
        ):
            why.append("the parameter already has a value")
        bad = _unsupported_numbers(m.why, allowed)
        if bad:
            why.append(f"unsupported numerical claim {bad}")
        if why:
            reject("missing_parameters", n, m.name, why)
        elif m.name not in have and m.name not in [x["name"] for x in acc["missing_parameters"]]:
            acc["missing_parameters"].append(m.model_dump())
    groups: list[tuple[str, list[tuple[str, str, dict[str, Any]]]]] = [
        ("assumptions", [(a.text, a.basis, a.model_dump()) for a in p.assumptions]),
        ("ambiguities", [(a.text, "", a.model_dump()) for a in p.ambiguities]),
    ]
    for group, items in groups:
        for n, (atext, basis, dumped) in enumerate(items, 1):
            text = (atext + " " + basis).strip()
            why = _wording(text)
            bad = _unsupported_numbers(text, allowed)
            if bad:
                why.append(f"unsupported numerical claim {bad}")
            if _key(atext) in existing:
                why.append("duplicates an existing element")
            if why:
                reject(group, n, atext, why)
            else:
                acc[group].append(dumped)
                existing.add(_key(atext))
    if not any(acc.values()):
        raise ModelOutputError(
            [
                "nothing usable: "
                + "; ".join(f"{r['group']}#{r['index']}: {r['reasons'][0]}" for r in rejected[:6])
            ]
        )
    return {"accepted": acc, "rejected": rejected}


def _architectures(p: Architectures, spec: dict[str, Any]) -> dict[str, Any]:
    allowed = numbers(spec["original_idea"])
    by_lower = {t.name.lower(): t for t in cat.TECHNOLOGIES}
    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    names: set[str] = set()
    for n, a in enumerate(p.architectures[: MAX_ARCHS * 2], 1):
        texts = [
            a.name,
            a.description,
            a.rationale,
            *a.principles,
            *a.assumptions,
            a.removes_assumption or "",
        ]
        texts += [c.name + " " + c.principle for s in a.subsystems for c in s.components]
        why = _wording(*texts)
        bad = sorted({x for t in texts for x in _unsupported_numbers(t, allowed)})
        if bad:
            why.append(f"unsupported numerical claim {bad}")
        if _key(a.name) in names:
            why.append("duplicate architecture name")
        comps = []
        for s in a.subsystems:
            for c in s.components:
                if c.function is not None and c.function not in cat.FUNCTIONS:
                    why.append(f"unknown function {c.function!r} for {c.name}")
                t = by_lower.get(c.name.lower())
                comps.append(
                    {
                        "name": t.name if t else c.name,
                        "subsystem": s.name,
                        "function": c.function
                        if c.function in cat.FUNCTIONS
                        else (t.functions[0] if t else None),
                        "principle": t.principle if t else (c.principle or "as proposed"),
                        "catalogue": t is not None,
                    }
                )
        if len(accepted) >= MAX_ARCHS:
            why.append(f"more than {MAX_ARCHS} architectures")
        if why:
            rejected.append({"group": "architectures", "index": n, "text": a.name, "reasons": why})
            continue
        names.add(_key(a.name))
        accepted.append(
            {
                "name": a.name,
                "description": a.description,
                "rationale": a.rationale,
                "components": comps[:24],
                "principles": list(a.principles),
                "assumptions": list(a.assumptions),
                "removes_assumption": a.removes_assumption,
            }
        )
    if not accepted:
        raise ModelOutputError(
            [
                "no usable architecture: "
                + "; ".join(f"#{r['index']}: {r['reasons'][0]}" for r in rejected[:6])
            ]
        )
    return {"accepted": accepted, "rejected": rejected}


def merge(
    spec: dict[str, Any], accepted: dict[str, Any], provenance: dict[str, Any]
) -> dict[str, Any]:
    """Corrections (``add``) that put accepted interpretation items into the specification as
    inferred, unconfirmed elements with model provenance."""
    ref = str(provenance.get("decision_id") or "model")[:200]
    note = (
        f"model-proposed via the Model Router ({provenance.get('provider')}/"
        f"{provenance.get('model')}); unconfirmed"
    )
    taken = {
        x["id"]
        for g in ("functions", "requirements", "assumptions", "unknowns")
        for x in spec.get(g, [])
    }

    def nid(prefix: str) -> str:
        n = 1
        while f"{prefix}{n}" in taken:
            n += 1
        taken.add(f"{prefix}{n}")
        return f"{prefix}{n}"

    def src(extra: str = "") -> dict[str, str]:
        return {"kind": "model", "ref": ref, "note": (note + extra)[:1000]}

    add: dict[str, list[Any]] = {}
    for f in accepted.get("functions", []):
        add.setdefault("functions", []).append(
            {
                "id": nid("MF"),
                "text": f["text"],
                "origin": "inferred",
                "confirmed": False,
                "source": src(f"; quote: {f['quote'][:300]}"),
            }
        )
    for r in accepted.get("requirements", []):
        item: dict[str, Any] = {
            "id": nid("MR"),
            "text": r["text"],
            "kind": r["kind"],
            "origin": "inferred",
            "confirmed": False,
            "source": src(f"; quote: {r['quote'][:300]}"),
        }
        if r.get("target"):
            item["target"] = {k: v for k, v in r["target"].items() if v is not None}
        add.setdefault("requirements", []).append(item)
    for m in accepted.get("missing_parameters", []):
        add.setdefault("parameters", []).append(
            {
                "name": m["name"],
                "description": f"needed (model): {m['why']}"[:1000],
                "kind": "unknown",
                "origin": "inferred",
                "source": src(),
            }
        )
    for a in accepted.get("assumptions", []):
        add.setdefault("assumptions", []).append(
            {
                "id": nid("MA"),
                "text": a["text"],
                "origin": "inferred",
                "confirmed": False,
                "source": src(f"; basis: {a['basis'][:300]}"),
            }
        )
    for u in accepted.get("ambiguities", []):
        add.setdefault("unknowns", []).append(
            {
                "id": nid("MU"),
                "text": u["text"],
                "origin": "inferred",
                "confirmed": False,
                "source": src(),
            }
        )
    if accepted.get("domains"):
        add["domains"] = list(accepted["domains"])
    return add
