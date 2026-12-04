"""Rule-based reading of engineering requests (English and Arabic) into a problem
specification for one of the built-in templates.

Recognised only when the request asks for engineering work ("design", "compare", "analyse",
"evaluate", "select", "صمم", "قارن", "حلل", "قيم", "اختر") about a system a template covers
(mass-spring-damper / "كتلة ونابض ومخمد", lumped thermal / "تبريد", "تسخين", axial member /
"قضيب", energy use / "كفاءة الطاقة"). It reads:

* parameters as ``name = number [unit]``;
* candidate values as ``c in {2, 5, 10}`` / ``c = 2, 5 or 10`` / ``c في {2، 5}``, or a range
  ``c between 1 and 15`` / ``c بين 1 و 15`` (candidates are then generated from the bounds);
* conditions as ``<quantity> below/at most/at least ... <number> [unit]`` (and the Arabic
  forms "أقل من", "لا يتجاوز", "على الأقل");
* objectives as ``minimise/maximise <quantity>`` / "قلل"/"عظم";
* the simulated span as ``from t=0 to 10`` / ``over 10 s`` / ``من 0 إلى 10`` / ``خلال 10``.

A template input that the request does not give is left missing, and the analysis reports it;
nothing is filled in. The result is a validated ``EngineeringProblem`` or ``None``.
"""

from __future__ import annotations

import re
from itertools import product
from typing import Any

from pydantic import ValidationError

from vector.engineering import ANALYZE
from vector.engineering.model import resolve
from vector.engineering.requirements import _NUM, _UNIT, _criterion, _quantity
from vector.engineering.spec import EngineeringProblem
from vector.engineering.templates import TEMPLATES
from vector.scientific.understand import Interpretation

_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫", "01234567890123456789.")
_ARABIC = re.compile("[؀-ۿ]")
_TRIGGER = re.compile(
    r"\b(design|compare|analy[sz]e|evaluate|assess|select|choose|size|engineering)\b"
    r"|صمم|صمّم|قارن|حلل|حلّل|قيّم|قيم|اختر|هندسي",
    re.IGNORECASE,
)
_TEMPLATE = {
    "mass_spring_damper": re.compile(
        r"mass[- ]spring[- ]damper|spring[- ]mass[- ]damper|damped (?:spring|oscillator)"
        r"|كتلة.{0,12}نابض|نابض.{0,15}مخمد|مخمد",
        re.IGNORECASE,
    ),
    "lumped_thermal": re.compile(
        r"lumped[- ](?:thermal|capacitance)|thermal model|cool(?:s|ing)? down|heat(?:s|ing)? up"
        r"|تبريد|تسخين|حراري",
        re.IGNORECASE,
    ),
    "axial_member": re.compile(
        r"axial(?:ly)? (?:loaded )?(?:bar|rod|member)|tension (?:rod|bar|member)|قضيب",
        re.IGNORECASE,
    ),
    "energy_use": re.compile(
        r"energy (?:use|efficiency|consumption)|efficiency comparison|كفاءة الطاقة|استهلاك الطاقة",
        re.IGNORECASE,
    ),
}
_NAME = r"([A-Za-z][A-Za-z0-9_]{0,23})"
_SEP = r"\s*(?:,|،|\bor\b|أو|\band\b|و)\s*"
_LIST = re.compile(
    rf"\b{_NAME}\s*(?:in|∈|في|=)\s*[{{\[(]\s*({_NUM[1:-1]}(?:{_SEP}{_NUM[1:-1]})+)\s*[}}\])]",
    re.IGNORECASE,
)
_LIST_BARE = re.compile(
    rf"\b{_NAME}\s*=\s*({_NUM[1:-1]}(?:\s*(?:,|،)\s*{_NUM[1:-1]})*{_SEP}{_NUM[1:-1]})(?![\d.])",
    re.IGNORECASE,
)
_RANGE = re.compile(
    rf"\b{_NAME}\s+(?:between|from|بين|من)\s+{_NUM}\s*(?:and|to|و|إلى|الى)\s*{_NUM}", re.IGNORECASE
)
_ASSIGN = re.compile(rf"(?<![\w.])\b{_NAME}\s*=\s*{_NUM}{_UNIT}(?![\d.]|\s*(?:,|،)\s*\d)")
_OBJ = re.compile(
    rf"\b(minimi[sz]e|reduce|lower|maximi[sz]e|increase)\s+(?:the\s+)?{_NAME}"
    rf"|(قلل|تقليل|خفض|عظم|تعظيم|زيادة)\s+(?:ال)?{_NAME}",
    re.IGNORECASE,
)
_HORIZON = [
    re.compile(
        rf"\b(?:from|over|for)\s+t\s*=\s*{_NUM}\s*(?:to|until)\s*(?:t\s*=\s*)?{_NUM}", re.IGNORECASE
    ),
    re.compile(rf"من\s+(?:t\s*=\s*)?{_NUM}\s*(?:إلى|الى|حتى)\s*{_NUM}"),
]
_HORIZON_LEN = [
    re.compile(rf"\b(?:over|for|during)\s+{_NUM}\s*(?:s|sec|seconds)\b", re.IGNORECASE),
    re.compile(rf"خلال\s+{_NUM}"),
]
_CLAUSE = re.compile(r"(?<!\d)[.](?!\d)|[;\n؛]|,(?!\s*\d)|،(?!\s*\d)|\band\b|\bbut\b")


def _nums(text: str) -> list[float]:
    return [float(x) for x in re.findall(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?", text)]


def interpret(text: str) -> Interpretation | None:
    t = text.translate(_DIGITS).replace("−", "-")
    if not _TRIGGER.search(t):
        return None
    hits = [name for name, rx in _TEMPLATE.items() if rx.search(t)]
    if len(hits) != 1:
        return None
    tpl = TEMPLATES[hits[0]]
    notes = [f"template {tpl.name} recognised"]
    # design variables: lists and ranges
    lists: dict[str, list[float]] = {}
    for rx in (_LIST, _LIST_BARE):
        for m in rx.finditer(t):
            lists.setdefault(m.group(1), _nums(m.group(2)))
    ranges = {m.group(1): (float(m.group(2)), float(m.group(3))) for m in _RANGE.finditer(t)}
    ranges = {k: v for k, v in ranges.items() if v[1] > v[0] and k not in lists}
    dv_names = [*lists, *ranges]
    params: dict[str, tuple[float, str | None]] = {}
    for m in _ASSIGN.finditer(t):
        if m.group(1) not in dv_names and m.group(1) != "t":
            params.setdefault(m.group(1), (float(m.group(2)), m.group(3)))
    inputs = {i.name: i for i in tpl.inputs}
    # horizon
    horizon: list[float] | None = None
    for rx in _HORIZON:
        hm = rx.search(t)
        if hm and float(hm.group(2)) > float(hm.group(1)):
            horizon = [float(hm.group(1)), float(hm.group(2))]
            break
    if horizon is None:
        for rx in _HORIZON_LEN:
            hm = rx.search(t)
            if hm and float(hm.group(1)) > 0:
                horizon = [0.0, float(hm.group(1))]
                break
    raw: dict[str, Any] = {
        "name": f"{tpl.name.replace('_', ' ')} analysis",
        "statement": text[:4000],
        "domain": tpl.domain,
        "model": {"template": tpl.name, **({"horizon": horizon} if horizon else {})},
        "parameters": [
            {"name": k, "value": v, "unit": u or (inputs[k].unit if k in inputs else None)}
            for k, (v, u) in params.items()
        ],
        "design_variables": [
            {
                "name": k,
                "unit": inputs[k].unit if k in inputs else None,
                **({"lower": ranges[k][0], "upper": ranges[k][1]} if k in ranges else {}),
            }
            for k in dv_names
        ],
    }
    if lists:
        keys = list(lists)
        lengths = {len(v) for v in lists.values()}
        rows = (
            list(zip(*lists.values(), strict=True))
            if len(lengths) == 1
            else list(product(*lists.values()))
        )[:12]
        raw["candidates"] = [
            {
                "id": f"C{i + 1}",
                "name": ", ".join(f"{k}={v:g}" for k, v in zip(keys, row, strict=True))[:80],
                "values": dict(zip(keys, row, strict=True)),
            }
            for i, row in enumerate(rows)
        ]
        if ranges:
            notes.append("ranged design variables without listed values need candidate values")
    elif ranges:
        raw["generation"] = {"levels": 3, "max_candidates": 6}
        notes.append("candidates are generated from the stated range (grid samples)")
    try:
        probe = EngineeringProblem.model_validate(raw)
    except ValidationError:
        return None
    quantities = set(resolve(probe).quantities)
    constraints: list[dict[str, Any]] = []
    seen: set[str] = set()
    for clause in _CLAUSE.split(t):
        found = _criterion(clause)
        if not found:
            continue
        q = (
            found[4]
            if found[4] in quantities
            else _quantity(clause, quantities, clause.find(found[3]))
        )
        if q is None or q in dv_names or q in params:
            continue
        op, value, unit = found[0], found[1], found[2]
        key = f"{q}{op}{value}"
        if key in seen:
            continue
        seen.add(key)
        constraints.append(
            {
                "id": f"K{len(constraints) + 1}",
                "condition": {
                    "quantity": q,
                    "operator": op,
                    "value": value,
                    "unit": unit or (resolve(probe).unit(q)),
                },
            }
        )
    objectives: list[dict[str, Any]] = []
    for m in _OBJ.finditer(t):
        verb = (m.group(1) or m.group(3) or "").lower()
        q = m.group(2) or m.group(4)
        if q in quantities and q not in {o["quantity"] for o in objectives}:
            maximize = verb.startswith(("maxim", "increase")) or verb in ("عظم", "تعظيم", "زيادة")
            objectives.append(
                {
                    "id": f"O{len(objectives) + 1}",
                    "quantity": q,
                    "direction": "maximize" if maximize else "minimize",
                }
            )
    raw["constraints"] = constraints
    raw["objectives"] = objectives
    try:
        spec = EngineeringProblem.model_validate(raw)
    except ValidationError:
        return None
    missing = [
        i.name for i in tpl.inputs if i.required and i.name not in params and i.name not in dv_names
    ]
    if missing:
        notes.append(f"not given (left missing, not assumed): {', '.join(missing)}")
    return Interpretation(
        tool_id=ANALYZE,
        arguments={"problem": spec.model_dump(mode="json", exclude_defaults=True)},
        language="ar" if _ARABIC.search(text) else "en",
        rule=f"engineering_{tpl.name}",
        notes=tuple(notes),
    )
