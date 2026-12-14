"""Deterministic binding: from a model's step sketch to validated tool arguments.

Hybrid planning splits the work. The language model says WHAT to do - which capability, which
stated value feeds which input, which earlier step a step reads, which formula an independent
check should evaluate. This module turns that sketch into concrete arguments using each tool's
contract (``contracts.Slot``), so the model never writes argument structures or numbers:

* a value slot takes a stated value by name; its unit must already be one the slot accepts
  (``mm`` for a module, ``rpm`` for a speed) - nothing is converted, nothing is assumed;
* a reference slot takes an earlier step of the right tool and becomes a ``$ref``;
* formulas may use only stated value names, earlier formula names, a few functions and small
  structural constants (``2``, ``1000``...), never a physical number of their own;
* cross-check scales are derived from the units of both sides, not taken from the model.

Everything returned here still goes through the tool's own input model and the mission
validator before it can run, and Guardian still decides every call at run time.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from vector.missions.contracts import CONTRACTS, OutputContract, Slot

IDENT = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,23}$")  # the evaluator's name limit
_TOKEN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_NUMBER = re.compile(r"(?<![A-Za-z0-9_.])\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")

# functions and constants a formula may use (the scientific evaluator's own vocabulary)
FUNCTIONS = frozenset(
    {"sqrt", "abs", "exp", "log", "ln", "sin", "cos", "tan", "asin", "acos", "atan", "pi", "e"}
)
# structural constants a formula may contain: halves, signs, powers, unit factors
CONSTANTS = frozenset({0.0, 0.5, 1.0, 2.0, 3.0, 4.0, 10.0, 60.0, 100.0, 1000.0})

# ------------------------------------------------------------------------------- units

_ALIASES = {
    "": "count",
    "count": "count",
    "teeth": "count",
    "tooth": "count",
    "t": "count",
    "1": "1",
    "ratio": "1",
    "-": "1",
    "mm": "mm",
    "millimetre": "mm",
    "millimetres": "mm",
    "millimeter": "mm",
    "millimeters": "mm",
    "cm": "cm",
    "m": "m",
    "metre": "m",
    "metres": "m",
    "meter": "m",
    "meters": "m",
    "rpm": "rpm",
    "r/min": "rpm",
    "rev/min": "rpm",
    "revolutions per minute": "rpm",
}
# unit -> (dimension, factor to the dimension's base unit)
_BASE: dict[str, tuple[str, float]] = {
    "m": ("length", 1.0),
    "cm": ("length", 0.01),
    "mm": ("length", 0.001),
    "rpm": ("speed", 1.0),
    "count": ("count", 1.0),
    "1": ("ratio", 1.0),
}


def norm_unit(unit: str) -> str:
    u = unit.strip().lower().rstrip(".")
    return _ALIASES.get(u, u)


def unit_factor(src: str, dst: str) -> float | None:
    """Factor that turns a value in ``src`` into ``dst``; None when they are not comparable."""
    a, b = _BASE.get(norm_unit(src)), _BASE.get(norm_unit(dst))
    if a is None or b is None:
        return None
    if a[0] != b[0]:
        # counts and ratios are both dimensionless
        if {a[0], b[0]} <= {"count", "ratio"}:
            return 1.0
        return None
    return a[1] / b[1]


def ident(name: str) -> str:
    """A stated value's name as a formula identifier ("driver teeth" -> "driver_teeth")."""
    s = re.sub(r"[^A-Za-z0-9_]+", "_", name.strip()).strip("_")
    if not s or not s[0].isalpha():
        s = "v_" + s
    return s[:24]


# ------------------------------------------------------------------------------- binding


@dataclass
class Bound:
    arguments: dict[str, Any] = field(default_factory=dict)
    depends_on: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    formula_units: dict[str, str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    aliases: dict[str, str] = field(default_factory=dict)  # slot name -> the stated value bound


def _set(args: dict[str, Any], path: str, value: Any) -> None:
    node = args
    parts = path.split(".")
    for p in parts[:-1]:
        node = node.setdefault(p, {})
    node[parts[-1]] = value


def _uses(raw: Mapping[str, Any]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for item in raw.get("inputs") or []:
        if not isinstance(item, Mapping):
            continue
        slot = str(item.get("slot", "")).strip()
        use = item.get("use")
        names = [use] if isinstance(use, str) else list(use or [])
        out.setdefault(slot, []).extend(str(n).strip() for n in names if str(n).strip())
    return out


def _value(
    sid: str, slot: Slot, name: str, values: Mapping[str, Mapping[str, Any]], errors: list[str]
) -> float | None:
    v = values.get(name)
    if v is None:
        errors.append(
            f"{sid}: input {slot.name} uses {name!r}, which is not a stated value "
            f"(stated: {', '.join(values) or 'none'})"
        )
        return None
    if not isinstance(v["value"], int | float) or isinstance(v["value"], bool):
        errors.append(f"{sid}: input {slot.name} needs a number; {name} is {v['value']!r}")
        return None
    unit = norm_unit(str(v.get("unit", "")))
    if slot.units and unit not in slot.units:
        errors.append(
            f"{sid}: input {slot.name} needs a value in {'/'.join(sorted(slot.units))}; "
            f"{name} is in {v.get('unit') or 'no unit'} and is not converted"
        )
        return None
    num = float(v["value"])
    if slot.integer:
        if not num.is_integer():
            errors.append(f"{sid}: input {slot.name} needs whole numbers; {name} = {num:g}")
            return None
        return int(num)
    return num


def bind_slots(
    sid: str,
    raw: Mapping[str, Any],
    contract: OutputContract,
    values: Mapping[str, Mapping[str, Any]],
    earlier: Mapping[str, str],
) -> Bound:
    """Fill a tool's slots from the model's ``inputs`` (stated value names / earlier steps)."""
    b = Bound(arguments=dict(contract.fixed))
    uses = _uses(raw)
    known = {s.name for s in contract.slots}
    for name in uses:
        if name not in known:
            b.errors.append(
                f"{sid}: unknown input {name!r}; this tool's inputs are " + ", ".join(sorted(known))
            )
    for slot in contract.slots:
        names = uses.get(slot.name, [])
        if not names:
            if slot.required:
                b.errors.append(f"{sid}: input {slot.name} is required ({slot.help or slot.kind})")
            continue
        if slot.kind == "ref":
            target = names[0].split(".", 1)[0]
            tool = earlier.get(target)
            if tool is None:
                b.errors.append(f"{sid}: input {slot.name} must name an earlier step")
                continue
            if slot.ref_tool and tool != slot.ref_tool:
                b.errors.append(
                    f"{sid}: input {slot.name} must name an earlier {slot.ref_tool} step; "
                    f"{target} runs {tool}"
                )
                continue
            _set(b.arguments, slot.target, {"$ref": f"{target}.{slot.ref_output}"})
            if target not in b.depends_on:
                b.depends_on.append(target)
            continue
        if slot.kind == "text":
            text = names[0][:40]
            if not text or any(ch in text for ch in "{}$"):
                b.errors.append(f"{sid}: input {slot.name} needs a short text such as a unit")
                continue
            _set(b.arguments, slot.target, text)
            continue
        if slot.kind == "value" and len(names) != 1:
            b.errors.append(f"{sid}: input {slot.name} takes exactly one stated value")
            continue
        nums = [_value(sid, slot, n, values, b.errors) for n in names]
        if any(n is None for n in nums):
            continue
        _set(b.arguments, slot.target, nums if slot.kind == "values" else nums[0])
        if slot.kind == "value":
            b.aliases[slot.name] = names[0]
        if slot.unit_target and slot.kind == "value":
            unit = str(values[names[0]].get("unit", "")).strip()
            if not unit:
                b.errors.append(f"{sid}: {names[0]} has no stated unit to convert from")
                continue
            _set(b.arguments, slot.unit_target, unit)
    return b


def bind_formulas(
    sid: str,
    raw: Mapping[str, Any],
    values: Mapping[str, Mapping[str, Any]],
    aliases: Mapping[str, str] | None = None,
) -> Bound:
    """Model-written formulas over stated values -> ``science.evaluate_model`` arguments.

    ``aliases`` maps a tool input name to the one stated value this plan already bound to it
    (``driver_rpm`` -> ``motor_speed``). A formula that writes the input name is rewritten to
    the stated name and the rewrite is recorded; nothing else is ever substituted."""
    b = Bound()
    aliases = dict(aliases or {})
    numeric = {
        n: v for n, v in values.items()
        if isinstance(v["value"], int | float) and not isinstance(v["value"], bool)
    }  # fmt: skip
    stated = [float(v["value"]) for v in numeric.values()]
    defined: list[str] = []
    definitions: list[dict[str, str]] = []
    used: set[str] = set()
    for f in raw.get("formulas") or []:
        if not isinstance(f, Mapping):
            continue
        name = str(f.get("name", "")).strip()
        expr = str(f.get("expression", "")).strip()
        if not IDENT.match(name) or name in numeric or name in defined:
            b.errors.append(f"{sid}: formula name {name!r} must be a new identifier")
            continue
        for tok in sorted(set(_TOKEN.findall(_NUMBER.sub(" ", expr)))):
            target = aliases.get(tok)
            if target and tok not in values and tok not in defined and target in values:
                expr = re.sub(rf"(?<![A-Za-z0-9_]){re.escape(tok)}(?![A-Za-z0-9_])", target, expr)
                b.notes.append(
                    f"{sid}: formula {name} wrote the input name {tok}; it is the stated value "
                    f"{target} bound to that input earlier in this plan"
                )
        if not expr or len(expr) > 300:
            b.errors.append(f"{sid}: formula {name} needs an expression (at most 300 characters)")
            continue
        for tok in _TOKEN.findall(_NUMBER.sub(" ", expr)):
            if tok in numeric:
                used.add(tok)
            elif tok not in defined and tok not in FUNCTIONS:
                b.errors.append(
                    f"{sid}: formula {name} uses {tok!r}, which is not a stated value or an "
                    f"earlier formula (stated: {', '.join(numeric) or 'none'})"
                )
        for m in _NUMBER.finditer(expr):
            x = float(m.group(0))
            if x in CONSTANTS or any(math.isclose(x, s, rel_tol=1e-9) for s in stated):
                continue
            b.errors.append(
                f"{sid}: formula {name} contains the number {m.group(0)}, which is not stated; "
                "use the stated value's name"
            )
        definitions.append({"name": name, "expression": expr})
        b.formula_units[name] = norm_unit(str(f.get("unit", "")))
        defined.append(name)
    if not definitions:
        b.errors.append(f"{sid}: give at least one formula (name, expression, unit)")
    case = {n: numeric[n]["value"] for n in sorted(used)}
    b.arguments = {"definitions": definitions, "cases": [{"id": "stated", "values": case}]}
    return b


# ------------------------------------------------------------------------------- cross-checks


def _pattern(path: str) -> re.Pattern[str]:
    parts = re.split(r"(\{[a-z]+\})", path)
    rx = "".join("[^.]+" if p.startswith("{") else re.escape(p) for p in parts)
    return re.compile("^" + rx + "$")


def output_unit(tool_id: str, path: str, formula_units: Mapping[str, str]) -> str | None:
    """The unit of ``path`` in the output of ``tool_id``, when the contract or formula says."""
    c = CONTRACTS.get(tool_id)
    if c is None:
        return None
    if c.formulas:
        name = path.rsplit(".", 1)[-1]
        u = formula_units.get(name)
        return u if u else None
    for pat, unit in c.units.items():
        if _pattern(pat).match(path):
            return unit
    return None


def expand_formula_ref(ref: str, steps: Mapping[str, str]) -> str:
    """``S3.n_out`` on a formula step -> ``S3.result.cases.0.values.n_out``."""
    sid, _, tail = ref.partition(".")
    tool = steps.get(sid)
    c = CONTRACTS.get(tool or "")
    if c is not None and c.formulas and IDENT.match(tail):
        return f"{sid}.result.cases.0.values.{tail}"
    return ref


def derived_scale(
    left: str,
    right: str,
    steps: Mapping[str, str],
    formula_units: Mapping[str, Mapping[str, str]],
) -> tuple[float | None, str]:
    """Scale (left * scale ~ right) from the units of both sides. (None, why) if unknown."""
    lu = output_unit(
        steps.get(left.split(".", 1)[0], ""), left.split(".", 1)[1],
        formula_units.get(left.split(".", 1)[0], {}),
    )  # fmt: skip
    ru = output_unit(
        steps.get(right.split(".", 1)[0], ""), right.split(".", 1)[1],
        formula_units.get(right.split(".", 1)[0], {}),
    )  # fmt: skip
    if lu is None or ru is None:
        return None, f"unit unknown ({left}: {lu or '?'}, {right}: {ru or '?'})"
    f = unit_factor(lu, ru)
    if f is None:
        return None, f"units {lu} and {ru} are not comparable"
    return f, f"{lu} -> {ru}"


def resolve_output(
    ref: str, steps: Mapping[str, str], formulas: Mapping[str, Sequence[str]]
) -> tuple[str | None, str]:
    """Check a cross-check side ``<step>.<path>`` against what that step's tool declares.

    Returns (resolved, message). A path that matches a declared output is kept; a path that
    ends with exactly one declared output (missing a prefix such as ``data.``) is completed and
    the message says so; anything else is rejected with the outputs the tool does declare.
    Tools without a contract are not checked here (their output schema is not documented)."""
    sid, _, path = ref.partition(".")
    tool = steps.get(sid, "")
    c = CONTRACTS.get(tool)
    if c is None or not path:
        return ref, ""
    if c.formulas:
        names = list(formulas.get(sid, ()))
        tail = path.rsplit(".", 1)[-1]
        if path == f"result.cases.0.values.{tail}" and tail in names:
            return ref, ""
        return None, (
            f"{ref}: {sid} defines the formulas {', '.join(names) or 'none'}; "
            f"write {sid}.<formula name>"
        )
    pats = [(p, _pattern(p)) for p in c.outputs]
    if any(rx.match(path) for _, rx in pats):
        return ref, ""
    full = None
    for cand in ("data." + path, "data.outputs." + path.removeprefix("outputs."), "result." + path):
        if any(rx.match(cand) for _, rx in pats):
            full = cand
            break
    if full is not None:
        return f"{sid}.{full}", f"{ref} completed to {sid}.{full}"
    return None, (
        f"{ref}: {tool} ({sid}) has no such output; its outputs are " + ", ".join(c.outputs)
    )


def _items_count(sid: str, arguments: Mapping[str, Any], seen: frozenset[str] = frozenset()) -> int:
    """Length of the first list in a step's arguments, following ``$ref``s to earlier steps
    (a simulation reads its scene; the scene's request lists the gears)."""
    args = arguments.get(sid)
    if sid in seen or not isinstance(args, Mapping):
        return 0
    stack: list[Any] = [args]
    refs: list[str] = []
    while stack:
        node = stack.pop(0)
        if isinstance(node, Mapping):
            if set(node) == {"$ref"}:
                refs.append(str(node["$ref"]).split(".", 1)[0])
                continue
            stack.extend(node.values())
        elif isinstance(node, list):
            if node and all(isinstance(x, int | float) for x in node):
                return len(node)
            stack.extend(node)
    for r in refs:
        n = _items_count(r, arguments, seen | {sid})
        if n:
            return n
    return 0


def resolve_quantity(
    check: Mapping[str, Any],
    steps: Mapping[str, str],
    arguments: Mapping[str, Any],
    formulas: Mapping[str, Mapping[str, str]],
) -> tuple[str, str, str]:
    """A named cross-check -> (left path, right path, error).

    The plan names a formula and a measured quantity (``shaft_speed``, ``centre_distance``...)
    and optionally a 1-based number (shaft 2, pair 1). The step that produces the quantity, its
    declared output path and the index are found here, so the model never writes paths."""
    name = str(check.get("formula", "")).strip().split(".")[-1]
    measures = str(check.get("measures", "")).strip()
    fsteps = [sid for sid, names in formulas.items() if name in names]
    if len(fsteps) != 1:
        known = sorted({n for names in formulas.values() for n in names})
        return (
            "",
            "",
            (
                f"formula {name!r} must be defined by exactly one formula step "
                f"(defined: {', '.join(known) or 'none'})"
            ),
        )
    producers = [
        (sid, CONTRACTS[t].quantities[measures])
        for sid, t in steps.items()
        if t in CONTRACTS and measures in CONTRACTS[t].quantities
    ]
    if len(producers) != 1:
        avail = sorted(
            {q for t in steps.values() if t in CONTRACTS for q in CONTRACTS[t].quantities}
        )
        return (
            "",
            "",
            (
                f"{measures!r} must be measured by exactly one step of the plan "
                f"(measurable here: {', '.join(avail) or 'none'})"
            ),
        )
    qsid, q = producers[0]
    number = check.get("index")
    if isinstance(number, bool) or (number is not None and not isinstance(number, int)):
        return "", "", f"index must be a whole number (got {number!r})"
    if number is None:
        number = _items_count(qsid, arguments) if q.default == "last" else 1
        if number < 1:
            return "", "", f"cannot tell which {measures} to use; give an index"
    left = f"{qsid}.{q.path.replace('{index}', str(number + q.base))}"
    return left, f"{fsteps[0]}.result.cases.0.values.{name}", ""


def quantity_help(contract: OutputContract) -> str:
    return "; ".join(f"{k} ({q.unit}): {q.description}" for k, q in contract.quantities.items())


def slot_help(contract: OutputContract) -> str:
    parts = []
    for s in contract.slots:
        what = {
            "text": "a short text",
            "value": "one stated value",
            "values": "stated values, in order",
            "ref": f"an earlier {s.ref_tool or 'step'} step id",
        }[s.kind]
        unit = f" in {'/'.join(sorted(s.units))}" if s.units and s.units != {"count"} else ""
        opt = "" if s.required else " (optional)"
        extra = f"; {s.help}" if s.help else ""
        parts.append(f"{s.name}: {what}{unit}{opt}{extra}")
    return "; ".join(parts)


def stated_names(values: Sequence[Mapping[str, Any]]) -> dict[str, Mapping[str, Any]]:
    return {str(v["name"]): v for v in values}


__all__ = [
    "Bound",
    "bind_formulas",
    "bind_slots",
    "derived_scale",
    "expand_formula_ref",
    "ident",
    "norm_unit",
    "output_unit",
    "quantity_help",
    "resolve_quantity",
    "slot_help",
    "stated_names",
    "unit_factor",
]
