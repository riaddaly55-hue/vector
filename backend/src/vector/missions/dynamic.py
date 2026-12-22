"""Dynamic missions: a model plans, the engine validates, nothing unvalidated runs.

The Planning agent (a real model reached through the Model Router, via ``ModelPort``) reads an
objective it has never seen and answers in two structured stages:

1. **Understanding** - a one-line summary, the capability domains involved, every value the user
   stated (with its source), the information that is missing, constraints and deliverables.
2. **Plan** - steps (one tool each, an owner, arguments, dependencies) and cross-checks between
   steps, built only from tool cards generated from the live tool registry and agent registry.

The model decides what to do; it never decides what is true or what is allowed:

* every value must literally appear in its source (the objective or a listed memory), so no
  number is invented, converted or assumed;
* missing information stops the mission with the model's question (``needs_input``);
* every numeric argument that is not an execution setting must be one of those values or a
  reference to an earlier step's output - computations are done by tools, never by the model;
* arguments are checked against each tool's own input model before anything runs;
* owners, tools, references and dependencies go through the same validator as templates
  (``engine.validate``), and Guardian still decides every call at run time;
* invalid plans are returned to the model with the exact errors, a bounded number of times.

After execution the Coordinator (the same port, as ``agent:coordinator``) may write a
consolidated outcome; every number in it must be found in the recorded results, otherwise the
outcome is marked ungrounded and the deterministic verification stays authoritative.
"""

from __future__ import annotations

import json
import math
import re
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol
from uuid import uuid4

from vector.kernel import persona
from vector.missions.binding import (
    bind_formulas,
    bind_slots,
    derived_scale,
    expand_formula_ref,
    ident,
    quantity_help,
    resolve_output,
    resolve_quantity,
    slot_help,
    stated_names,
)
from vector.missions.contracts import AREAS, CONTRACTS, settings_for
from vector.missions.engine import USER_OWNER, AgentDirectory, ToolPort, validate
from vector.missions.refs import refs_in
from vector.missions.schema import (
    MAX_STEPS,
    CrossCheck,
    Mission,
    MissionError,
    Step,
)

MAX_REPAIRS = 2
PLAN_MAX_TOKENS = 1200  # a sketch, not argument structures: keeps a CPU model's plan short
ORIGIN = "dynamic"

# ------------------------------------------------------------------------------- ports


@dataclass
class ModelReply:
    text: str
    provider: str = ""
    model: str = ""
    latency_ms: float = 0.0
    input_tokens: int | None = None
    output_tokens: int | None = None
    decision_id: str = ""
    cost_usd: float | None = None


class ModelPort(Protocol):
    async def complete(
        self,
        *,
        actor: str,
        system: str,
        prompt: str,
        schema: dict[str, Any],
        max_tokens: int,
    ) -> ModelReply: ...


class ArgsChecker(Protocol):
    def check_args(self, tool_id: str, arguments: dict[str, Any]) -> list[str]: ...


# ------------------------------------------------------------------------------- tool cards


@dataclass(frozen=True)
class ToolCard:
    id: str
    description: str
    owners: tuple[str, ...]
    user_only: bool
    args: str
    outputs: dict[str, str]
    note: str = ""
    checkable: bool = False  # its output paths and acceptance checks are documented (a contract)
    inputs: str = ""  # bindable tools: the slots the binder fills (the model never writes args)
    measures: str = ""  # quantities a cross-check can name (contract)

    @property
    def domain(self) -> str:
        return self.id.split(".", 1)[0]

    def render(self) -> str:
        who = "user-only (owner: user)" if self.user_only else "owners: " + ", ".join(self.owners)
        out = "; ".join(f"{k} = {v}" for k, v in self.outputs.items()) or "see tool output"
        lines = [f"- {self.id} [{who}] - {self.description}"]
        lines.append(f"  inputs: {self.inputs}" if self.inputs else f"  args: {self.args}")
        if self.measures:
            lines.append(f"  checkable quantities: {self.measures}")
        else:
            lines.append(f"  outputs: {out}")
        if self.note:
            lines.append(f"  note: {self.note}")
        return "\n".join(lines)


def _first_sentence(text: str, limit: int = 160) -> str:
    s = re.split(r"(?<=[.;])\s", text.strip(), maxsplit=1)[0]
    return s[:limit]


def compact_schema(schema: Mapping[str, Any], depth: int = 0) -> str:
    """A short, readable rendering of a JSON Schema object for a planner prompt."""
    defs = schema.get("$defs", {})

    def walk(node: Mapping[str, Any], d: int) -> str:
        if "$ref" in node:
            node = defs.get(str(node["$ref"]).rsplit("/", 1)[-1], {})
        if "anyOf" in node:
            kinds = [walk(x, d) for x in node["anyOf"] if x.get("type") != "null"]
            return kinds[0] if len(kinds) == 1 else "|".join(kinds)
        t = node.get("type")
        if t == "object" and "properties" in node and d < 3:
            req = set(node.get("required", []))
            parts = []
            for k, v in node["properties"].items():
                if k in {"conversation_id", "reason", "sources"}:
                    continue
                parts.append(f"{k}{'' if k in req else '?'}: {walk(v, d + 1)}")
            return "{" + ", ".join(parts) + "}"
        if t == "array":
            return walk(node.get("items", {}), d + 1) + "[]"
        if "enum" in node:
            return "|".join(json.dumps(x) for x in node["enum"][:6])
        return str(t or "any")

    return walk({**schema, "$defs": defs}, depth)


def build_cards(
    tools: Sequence[tuple[str, str, Mapping[str, Any], Mapping[str, Any]]],
    agent_tools: Mapping[str, Sequence[str]],
) -> list[ToolCard]:
    """Cards for every tool some enabled agent may run, plus user-only tools with a contract.

    ``tools``: (tool_id, description, input_schema, output_schema) from the live registry.
    ``agent_tools``: enabled agent id -> its tool ids (the agent registry)."""
    owners: dict[str, list[str]] = {}
    for agent, ids in agent_tools.items():
        for t in ids:
            owners.setdefault(t, []).append(agent)
    cards: list[ToolCard] = []
    for tid, desc, ins, outs in tools:
        c = CONTRACTS.get(tid)
        user_only = bool(c and c.user_only)
        who = tuple(sorted(owners.get(tid, ())))
        if not who and not user_only:
            continue  # nobody may run it
        outputs = dict(c.outputs) if c else {k: "" for k in list(outs.get("properties", {}))[:6]}
        cards.append(
            ToolCard(
                id=tid,
                description=(c.summary if c and c.summary else _first_sentence(desc)),
                owners=() if user_only else who,
                user_only=user_only,
                args=compact_schema(ins),
                outputs=outputs,
                note=(c.note if c and not c.bindable else (c.convention if c else "")),
                checkable=c is not None,
                inputs=_inputs_text(c) if c and c.bindable else "",
                measures=quantity_help(c) if c and c.quantities else "",
            )
        )
    return sorted(cards, key=lambda k: k.id)


def _inputs_text(c: Any) -> str:
    if c.formulas:
        return (
            "formulas: [{name, expression, unit}] written over the stated value names "
            "(+ - * / ^ parentheses sqrt pi); no numbers of your own"
        )
    return slot_help(c)


def domains(cards: Sequence[ToolCard]) -> dict[str, list[ToolCard]]:
    out: dict[str, list[ToolCard]] = {}
    for c in cards:
        out.setdefault(c.domain, []).append(c)
    return out


# ------------------------------------------------------------------------------- schemas

_STR = {"type": "string"}
_STRS = {"type": "array", "items": _STR}
_SHORT = {"type": "string", "maxLength": 120}
_SHORTS = {"type": "array", "items": _SHORT, "maxItems": 5}


def understanding_schema(domain_ids: Sequence[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": [
            "summary",
            "domains",
            "values",
            "to_compute",
            "missing",
            "constraints",
            "deliverables",
        ],
        "properties": {
            "summary": _STR,
            "domains": {"type": "array", "items": {"type": "string", "enum": list(domain_ids)}},
            "to_compute": _STRS,
            "values": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["name", "value", "unit", "source"],
                    "properties": {
                        "name": _STR,
                        "value": {"type": ["number", "string"]},
                        "unit": _STR,
                        "source": _STR,
                    },
                },
            },
            "missing": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["name", "question"],
                    "properties": {"name": _STR, "question": _STR},
                },
            },
            "constraints": _STRS,
            "deliverables": _STRS,
        },
    }


_INPUTS = {
    "type": "array",
    "minItems": 1,
    "maxItems": 8,
    "items": {
        "type": "object",
        "additionalProperties": False,
        "required": ["slot", "use"],
        "properties": {
            "slot": _SHORT,
            "use": {"type": "array", "items": _SHORT, "minItems": 1, "maxItems": 12},
        },
    },
}
_FORMULAS = {
    "type": "array",
    "minItems": 1,
    "maxItems": 8,
    "items": {
        "type": "object",
        "additionalProperties": False,
        "required": ["name", "expression", "unit"],
        "properties": {
            "name": _SHORT,
            "expression": {"type": "string", "maxLength": 300},
            "unit": _SHORT,
        },
    },
}


_STEP_ID = {"type": "string", "pattern": "^S[1-9][0-9]?$"}


def _inputs_for(tool_id: str, stated: Sequence[str]) -> dict[str, Any]:
    """A slot tool's ``inputs`` with each slot's ``use`` limited to what can bind to it: stated
    value names for values, an earlier step id for references, short text for text. The binder
    still checks units, counts and step order; the decoder just cannot write a path or a name
    that was never stated."""
    contract = CONTRACTS.get(tool_id)
    if contract is None or not contract.slots or not stated:
        return _INPUTS
    shapes = []
    for slot in contract.slots:
        if slot.kind == "ref":
            use: dict[str, Any] = _STEP_ID
        elif slot.kind == "text":
            use = {"type": "string", "maxLength": 40}
        else:
            use = {"type": "string", "enum": list(stated)}
        shapes.append(
            {
                "type": "object",
                "additionalProperties": False,
                "required": ["slot", "use"],
                "properties": {
                    "slot": {"type": "string", "enum": [slot.name]},
                    "use": {
                        "type": "array",
                        "items": use,
                        "minItems": 1,
                        "maxItems": 12 if slot.kind == "values" else 1,
                    },
                },
            }
        )
    items = shapes[0] if len(shapes) == 1 else {"anyOf": shapes}
    return {"type": "array", "minItems": 1, "maxItems": len(shapes), "items": items}


def _step_variant(
    tools: Sequence[str], owners: Sequence[str], body: str, stated: Sequence[str] = ()
) -> dict[str, Any]:
    field = {
        "inputs": _inputs_for(tools[0], stated) if len(tools) == 1 else _INPUTS,
        "formulas": _FORMULAS,
        "arguments": {"type": "object"},
    }[body]
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["id", "title", "owner", "tool_id", body],
        "properties": {
            "id": _STR,
            "title": _SHORT,
            "owner": {"type": "string", "enum": list(owners)},
            "tool_id": {"type": "string", "enum": list(tools)},
            body: field,
            "depends_on": _STRS,
        },
    }


def plan_schema(
    tool_ids: Sequence[str],
    owners: Sequence[str],
    kinds: Mapping[str, str] | None = None,
    quantities: Sequence[str] = (),
    stated: Sequence[str] = (),
) -> dict[str, Any]:
    """The plan's JSON Schema. Tool ids and owners are enumerated from the offered tools, so a
    constrained decoder cannot name a tool or an agent that does not exist (the validator
    still checks every pairing). Each step is one of three shapes chosen by its tool's
    contract: slot tools must give ``inputs``, formula tools ``formulas``, other tools
    ``arguments`` (``kinds``: tool id -> "inputs" | "formulas" | "arguments"). With ``stated``
    (the understanding's value names) each slot tool gets its own shape whose value inputs
    are enumerated from those names."""
    kinds = dict(kinds or {})
    groups: dict[str, list[str]] = {}
    for t in tool_ids:
        groups.setdefault(kinds.get(t, "arguments"), []).append(t)
    variants = []
    for body, ts in groups.items():
        if body == "inputs" and stated:
            variants += [_step_variant([t], owners, body, stated) for t in ts]
        else:
            variants.append(_step_variant(ts, owners, body))
    item: dict[str, Any] = variants[0] if len(variants) == 1 else {"anyOf": variants}
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["title", "steps", "cross_checks", "assumptions", "limitations"],
        "properties": {
            "title": _SHORT,
            "steps": {"type": "array", "minItems": 1, "maxItems": MAX_STEPS, "items": item},
            "cross_checks": {"type": "array", "maxItems": 6, "items": _cross_item(quantities)},
            "assumptions": _SHORTS,
            "limitations": _SHORTS,
        },
    }


def _cross_item(quantities: Sequence[str]) -> dict[str, Any]:
    if quantities:  # named checks: the binder resolves paths, units and indices
        return {
            "type": "object",
            "additionalProperties": False,
            "required": ["id", "description", "formula", "measures"],
            "properties": {
                "id": _SHORT,
                "description": _SHORT,
                "formula": _SHORT,
                "measures": {"type": "string", "enum": list(quantities)},
                "index": {"type": "integer", "minimum": 1, "maximum": 12},
            },
        }
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["id", "description", "left", "right"],
        "properties": {
            "id": _STR,
            "description": _SHORT,
            "left": _STR,
            "right": _STR,
            "scale": {"type": "number"},
            "rel_tol": {"type": "number"},
        },
    }


def quantities_of(cards: Sequence[ToolCard]) -> list[str]:
    out: list[str] = []
    for c in cards:
        contract = CONTRACTS.get(c.id)
        for q in contract.quantities if contract else {}:
            if q not in out:
                out.append(q)
    return out


def step_kinds(cards: Sequence[ToolCard]) -> dict[str, str]:
    out = {}
    for c in cards:
        contract = CONTRACTS.get(c.id)
        if contract is not None and contract.formulas:
            out[c.id] = "formulas"
        elif contract is not None and contract.slots:
            out[c.id] = "inputs"
        else:
            out[c.id] = "arguments"
    return out


SUMMARY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["summary"],
    "properties": {"summary": _STR},
}

# ------------------------------------------------------------------------------- prompts

UNDERSTAND_SYSTEM = """You are the Planning agent of V.E.C.T.O.R. You read a user's objective and
describe it as JSON. You never solve the task yourself.
- summary: one sentence saying what the user wants.
- domains: the capability areas (from the list) the objective needs.
- values: every number or named quantity the user STATED, exactly as written: same number, same
  unit. source is "objective", or "memory:<id>" when it comes from a listed memory. Never
  compute, convert, round or invent a value.
- to_compute: the quantities the user asks to be computed, checked, verified or simulated.
- missing: an INPUT the user must decide that the objective does not state and that no tool
  can calculate (for example a material, when the task depends on one), each with a short
  question. Never guess a missing value. A quantity the user asks you to compute, check,
  verify or simulate (an output speed, a distance, a ratio...) is a deliverable, never missing:
  the tools will calculate it. If every input is stated, missing is [].
- constraints and deliverables: short phrases."""

PLAN_SYSTEM = """You are the Planning agent of V.E.C.T.O.R. Sketch an execution plan as JSON using
ONLY the tools listed. V.E.C.T.O.R. writes the tool arguments itself from your sketch. Rules:
1. Each step runs exactly one tool. Step ids are S1, S2, S3 ... in order. Keep it short: only
   the steps the objective needs (a literature step only if it asks for one).
2. owner is one of the tool's listed owners, or "user" for user-only tools.
3. For a tool with "inputs": give inputs as [{"slot": <input name>, "use": [<stated value
   names>]}]; for an input that reads an earlier step, use: ["S1"]. Never write numbers.
4. For a tool that takes "formulas": give formulas as [{"name", "expression", "unit"}] written
   with the stated value NAMES (for example driver_rpm * driver_teeth / driven_teeth); never
   put a stated number into an expression, and never compute a result yourself.
5. For a tool with "args" only: give arguments in that format, using stated values only.
6. Independent checking: for each quantity the user wants checked, add a formulas step (owner:
   mathematics) that computes it from the stated value names, and a cross_check
   {"id", "description", "formula": <formula name>, "measures": <a checkable quantity of a
   planned tool>, "index": <shaft or pair number, only if not the default>}. V.E.C.T.O.R. finds
   the step and output it compares with and converts units; give each formula its unit and
   follow the quantity's sign convention.
7. assumptions and limitations: short honest phrases about what the plan does not establish.
Shape of one step (placeholders, not a template): {"id": "S2", "title": "...", "owner": "<owner>",
"tool_id": "<tool>", "inputs": [{"slot": "<input>", "use": ["<stated value name or S1>"]}]}"""

SELECT_SYSTEM = """You are the Planning agent of V.E.C.T.O.R. Choose the tools an execution plan
for the objective will need, from the catalogue only: at most 8, the fewest that do the job.
Prefer tools marked "results checkable". Include a tool that computes the requested quantities
by a second, independent method when the objective asks for checking. Return JSON."""

COORDINATOR_SYSTEM = """You are the Coordinator agent of V.E.C.T.O.R. Write the consolidated
outcome of a finished mission for the user in at most 6 sentences of plain text. Use ONLY the
facts given: quote numbers exactly as given, say which results were cross-checked, and state
failures, refusals and open issues plainly; never call a failed check minor (a sign difference
means opposite directions). Do not add new numbers or claims."""


def _memory_block(memories: Sequence[Mapping[str, Any]]) -> str:
    if not memories:
        return "Memories: none."
    lines = [f"- memory:{m['id']} : {m['text']}" for m in memories]
    return (
        "Memories that may be relevant (use only if the objective refers to them):\n"
        + "\n".join(lines)
    )


def understanding_prompt(
    objective: str, cards: Sequence[ToolCard], memories: Sequence[Mapping[str, Any]]
) -> str:
    dom = domains(cards)
    lines = [f"- {d}: {area_text(d, cs)}" for d, cs in rank_areas(objective, dom)]
    return (
        "Capability areas:\n"
        + "\n".join(lines)
        + "\n\n"
        + _memory_block(memories)
        + f"\n\nObjective:\n{objective}\n/no_think"
    )


MAX_PLAN_TOOLS = 8


def area_text(area: str, cards: Sequence[ToolCard]) -> str:
    return AREAS.get(area) or "; ".join(c.description for c in cards[:3])[:240]


def _relevance(objective: str, text: str) -> int:
    stop = {"the", "and", "with", "from", "for", "a", "an", "of", "to", "in", "on", "at", "by"}
    want = {w for w in _words(objective) if len(w) > 2 and w not in stop}
    have = set()
    for w in _words(text):
        have.add(w)
        have.add(w.rstrip("s"))
    return sum(1 for w in want if w in have or w.rstrip("s") in have)


def rank_areas(
    objective: str, dom: Mapping[str, Sequence[ToolCard]]
) -> list[tuple[str, Sequence[ToolCard]]]:
    """Capability areas ordered by word overlap with the objective (stable for ties). Ordering
    only: every area is still listed and the model still chooses."""

    def score(item: tuple[str, Sequence[ToolCard]]) -> int:
        d, cs = item
        return -_relevance(
            objective, d + " " + area_text(d, cs) + " " + " ".join(c.description for c in cs)
        )

    return sorted(dom.items(), key=score)


def selection_schema(tool_ids: Sequence[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["tools"],
        "properties": {
            "tools": {
                "type": "array",
                "items": {"type": "string", "enum": list(tool_ids)},
                "maxItems": MAX_PLAN_TOOLS,
            }
        },
    }


def selection_prompt(
    objective: str, understanding: Mapping[str, Any], cards: Sequence[ToolCard]
) -> str:
    chosen = set(understanding.get("domains") or [])
    if chosen:  # also the two areas whose descriptions best match the objective
        chosen |= {d for d, _ in rank_areas(objective, domains(cards))[:2]}
    full = [c for c in cards if not chosen or c.domain in chosen]
    rest = [c for c in cards if chosen and c.domain not in chosen]
    lines = [
        f"- {c.id} [{'user-only' if c.user_only else ', '.join(c.owners)}]"
        f"{' (results checkable)' if c.checkable else ''}: {c.description}"
        for c in full
    ]
    if rest:  # the whole catalogue stays selectable; outside the chosen areas, by id only
        lines.append("Other tools (outside the areas you chose): " + ", ".join(c.id for c in rest))
    wanted = ", ".join(str(x) for x in understanding.get("to_compute") or []) or "-"
    return (
        "Catalogue:\n" + "\n".join(lines)
        + f"\n\nObjective:\n{objective}\n\nDeliverables: "
        + ", ".join(str(x) for x in understanding.get("deliverables") or [])
        + f"\nTo compute: {wanted}\n/no_think"
    )  # fmt: skip


def _compact(raw: str) -> str:
    try:
        return json.dumps(json.loads(raw), separators=(",", ":"), ensure_ascii=False)
    except (json.JSONDecodeError, TypeError):
        return raw


def plan_prompt(
    objective: str,
    understanding: Mapping[str, Any],
    cards: Sequence[ToolCard],
    errors: Sequence[str] = (),
    previous: str = "",
) -> str:
    values = "\n".join(
        f"- {v['name']} = {json.dumps(v['value'])} {v.get('unit', '')} (from {v['source']})"
        for v in understanding.get("values", [])
    )
    parts = [
        "Tools:\n" + "\n".join(c.render() for c in cards),
        f"Objective:\n{objective}",
        f"Understanding: {understanding.get('summary', '')}",
        "Stated values:\n" + (values or "- none"),
    ]
    if errors:
        shown = list(dict.fromkeys(errors))[:15]
        more = f"\n- ... and {len(errors) - len(shown)} more" if len(errors) > len(shown) else ""
        parts.append(
            "Your previous plan was rejected. Fix ALL of these errors and return the whole "
            "corrected plan:\n" + "\n".join(f"- {e[:220]}" for e in shown) + more
        )
        if previous:
            parts.append("Previous plan:\n" + _compact(previous)[:3500])
    return "\n\n".join(parts) + "\n/no_think"


# ------------------------------------------------------------------------------- provenance

_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫", "0123456789.")
_NUM = re.compile(r"(?<![A-Za-z0-9_.])-?\d+(?:[.,]\d+)?(?![\d])")


def numbers_in(text: str) -> list[float]:
    out = []
    for m in _NUM.finditer(text.translate(_ARABIC_DIGITS)):
        try:
            out.append(float(m.group(0).replace(",", ".")))
        except ValueError:
            continue
    return out


def _same(a: float, b: float) -> bool:
    return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12)


_LEADING_NUMBER = re.compile(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?(?=\s*[^\d\s.,]*\s*$)")


def check_values(
    values: Sequence[Mapping[str, Any]], objective: str, memories: Mapping[str, str]
) -> tuple[list[dict[str, Any]], list[str]]:
    """Every value must literally appear in its source. Returns (accepted, errors)."""
    accepted: list[dict[str, Any]] = []
    errors: list[str] = []
    seen: set[str] = set()
    for v in values:
        name = ident(str(v.get("name", "")))
        if name in seen and str(v.get("name", "")).strip() != name:  # distinct after shortening
            k = 2
            while f"{name[:21]}_{k}" in seen:
                k += 1
            name = f"{name[:21]}_{k}"
        src = str(v.get("source", "objective")).strip()
        if not name or name in seen:
            errors.append(f"value {name!r}: missing or duplicate name")
            continue
        seen.add(name)
        if src == "objective":
            text = objective
        elif src.startswith("memory:") and src[7:] in memories:
            text = memories[src[7:]]
        else:
            errors.append(f"value {name!r}: unknown source {src!r}")
            continue
        val = v.get("value")
        if isinstance(val, bool) or val is None:
            errors.append(f"value {name!r}: must be a number or text")
            continue
        if isinstance(val, str):  # "2 mm", "1500": the number is the value, the rest its unit
            lead = _LEADING_NUMBER.match(val.strip())
            if lead:
                f = float(lead.group(0))
                val = int(f) if f.is_integer() else f
        if isinstance(val, int | float):
            if not any(_same(float(val), n) for n in numbers_in(text)):
                errors.append(
                    f"value {name!r} = {val} does not appear in its source ({src}); "
                    "list only values exactly as the user wrote them"
                )
                continue
        elif str(val).strip().lower() not in text.lower():
            errors.append(f"value {name!r} = {val!r} does not appear in its source ({src})")
            continue
        accepted.append(
            {"name": name, "value": val, "unit": str(v.get("unit", ""))[:20], "source": src}
        )
    return accepted, errors


def _numeric_leaves(node: Any, path: str = "") -> list[tuple[str, float]]:
    if isinstance(node, Mapping):
        if "$ref" in node:
            return []
        out: list[tuple[str, float]] = []
        for k, v in node.items():
            out += _numeric_leaves(v, f"{path}.{k}" if path else str(k))
        return out
    if isinstance(node, list):
        out = []
        for i, v in enumerate(node):
            out += _numeric_leaves(v, f"{path}.{i}")
        return out
    if isinstance(node, bool):
        return []
    if isinstance(node, int | float):
        return [(path, float(node))]
    return []


def _placeholder(node: Any) -> Any:
    """Arguments with references replaced, for a schema dry-run before the outputs exist."""
    if isinstance(node, Mapping):
        if set(node) == {"$ref"}:
            return "ref-placeholder"
        return {k: _placeholder(v) for k, v in node.items()}
    if isinstance(node, list):
        return [_placeholder(v) for v in node]
    return node


# ------------------------------------------------------------------------------- plan -> mission


def _norm_ref(text: str) -> str:
    return text.strip().replace("[", ".").replace("]", "").lstrip("$")


def mission_from_plan(
    plan: Mapping[str, Any],
    *,
    objective: str,
    understanding: Mapping[str, Any],
    values: list[dict[str, Any]],
    cards: Mapping[str, ToolCard],
    tools: ToolPort,
    agents: AgentDirectory,
    checker: ArgsChecker | None,
    now: datetime,
    mission_id: str | None = None,
    notes: list[str] | None = None,
) -> tuple[Mission | None, list[str]]:
    """Validate a model plan and build the mission. Returns (mission, errors).

    Steps on tools with a bindable contract are written by the deterministic binder from the
    model's sketch (stated value names, earlier steps, formulas); other tools take the model's
    arguments. Either way every argument is checked before anything runs."""
    errors: list[str] = []
    notes = notes if notes is not None else []
    named = stated_names(values)
    step_tools: dict[str, str] = {}
    step_args: dict[str, Any] = {}
    formula_units: dict[str, dict[str, str]] = {}
    aliases: dict[str, str] = {}
    raw_steps = list(plan.get("steps") or [])
    if not raw_steps:
        return None, ["the plan has no steps"]
    if len(raw_steps) > MAX_STEPS:
        return None, [f"the plan has {len(raw_steps)} steps; at most {MAX_STEPS}"]
    allowed = [float(v["value"]) for v in values if isinstance(v["value"], int | float)]
    steps: list[Step] = []
    for i, s in enumerate(raw_steps, start=1):
        sid = str(s.get("id", "")).strip()
        tid = str(s.get("tool_id", "")).strip()
        owner = str(s.get("owner", "")).strip().removeprefix("agent:")
        if sid != f"S{i}":
            errors.append(f"step {i}: id must be S{i} (got {sid!r})")
            sid = f"S{i}"
        card = cards.get(tid)
        if card is None:
            errors.append(f"{sid}: tool {tid!r} is not one of the listed tools")
            continue
        # an owner is fixed by the registry when only one party may run the tool: assign it
        # (recorded) rather than spend a repair round on it; a real choice stays the model's
        if card.user_only and owner != USER_OWNER:
            notes.append(f"{sid}: {tid} is user-only; owner set to user (model said {owner!r})")
            owner = USER_OWNER
        elif not card.user_only and owner not in card.owners and len(card.owners) == 1:
            notes.append(
                f"{sid}: only {card.owners[0]} may run {tid}; owner set (model said {owner!r})"
            )
            owner = card.owners[0]
        if not card.user_only and owner not in card.owners:
            errors.append(f"{sid}: owner {owner!r} may not run {tid}; allowed: {list(card.owners)}")
        contract = CONTRACTS.get(tid)
        bound_deps: list[str] = []
        if contract is not None and contract.bindable and (s.get("inputs") or s.get("formulas")):
            if contract.formulas:
                b = bind_formulas(sid, s, named, aliases)
                formula_units[sid] = b.formula_units
            else:
                b = bind_slots(sid, s, contract, named, step_tools)
                for k, v in b.aliases.items():  # an input bound to two values is ambiguous
                    aliases[k] = v if aliases.get(k, v) == v else ""
            errors += b.errors
            notes += b.notes
            args = b.arguments
            bound_deps = b.depends_on
        else:
            args = s.get("arguments")
            if not isinstance(args, dict):
                errors.append(
                    f"{sid}: give inputs/formulas as the tool card says"
                    if contract is not None and contract.bindable
                    else f"{sid}: arguments must be an object"
                )
                args = {}
            if contract is not None and contract.formulas:  # names defined in raw arguments
                formula_units[sid] = {
                    str(d.get("name")): ""
                    for d in args.get("definitions") or []
                    if isinstance(d, dict) and d.get("name")
                }
        step_tools[sid] = tid
        step_args[sid] = args
        # references written as strings "S1.scene_id" -> {"$ref": ...} is NOT guessed: say so
        settings = settings_for(tid)
        for path, num in _numeric_leaves(args):
            key = path.split(".")[-1]
            if key in settings or any(p in settings for p in path.split(".")):
                continue
            if not any(_same(num, a) for a in allowed):
                errors.append(
                    f"{sid}: argument {path} = {num:g} is not a stated value; use a stated value "
                    "or a $ref to an earlier step's output (never compute numbers yourself)"
                )
        if checker is not None:
            for e in checker.check_args(tid, _placeholder(args)):
                errors.append(f"{sid} ({tid}) arguments: {e}")
        deps = [str(d).strip() for d in (s.get("depends_on") or []) if str(d).strip()]
        deps = [d for d in deps if d in step_tools and d != sid]
        for d in bound_deps:
            if d not in deps:
                deps.append(d)
        for ref in refs_in(args):
            dep = ref.split(".", 1)[0]
            if dep not in deps:
                deps.append(dep)  # a reference implies the dependency; recorded, not guessed
        try:
            steps.append(
                Step(
                    id=sid,
                    title=str(s.get("title") or tid)[:160],
                    purpose=str(s.get("purpose") or "")[:600],
                    owner=owner or "unknown",
                    tool_id=tid,
                    arguments=args,
                    depends_on=deps,
                    checks=list(contract.checks) if contract else [],
                    epistemic=contract.epistemic if contract else "structured",
                    required=bool(s.get("required", True)),
                )
            )
        except ValueError as exc:
            errors.append(f"{sid}: {str(exc)[:200]}")
    ids = {s.id for s in steps}
    cross: list[CrossCheck] = []
    for j, c in enumerate(plan.get("cross_checks") or [], start=1):
        if "measures" in c or "formula" in c:  # named check: the binder finds the paths
            left, right, err = resolve_quantity(c, step_tools, step_args, formula_units)
            if err:
                errors.append(f"cross_check {j}: {err}")
                continue
        else:
            left = _norm_ref(str(c.get("left", "")))
            right = _norm_ref(str(c.get("right", "")))
        left = expand_formula_ref(left, step_tools)
        right = expand_formula_ref(right, step_tools)
        bad = [x for x in (left, right) if "." not in x or x.split(".", 1)[0] not in ids]
        if bad:
            errors.append(f"cross_check {j}: {bad} must be '<step id>.<output path>' of a step")
            continue
        names = {k: list(v) for k, v in formula_units.items()}
        sides = []
        for x in (left, right):
            got, msg = resolve_output(x, step_tools, names)
            if got is None:
                errors.append(f"cross_check {j}: {msg}")
            elif msg:
                notes.append(f"cross_check {j}: {msg}")
            sides.append(got)
        if None in sides:
            continue
        left, right = str(sides[0]), str(sides[1])
        derived, why = derived_scale(left, right, step_tools, formula_units)
        scale = c.get("scale", 1.0)
        if derived is not None:
            if isinstance(scale, int | float) and not _same(float(scale), derived) and scale != 1:
                notes.append(f"cross_check {j}: scale {scale} replaced by {derived:g} ({why})")
            scale = derived
        elif "not comparable" in why:
            errors.append(f"cross_check {j}: cannot compare {left} with {right}: {why}")
            continue
        rel = c.get("rel_tol", 1e-6)
        if not isinstance(scale, int | float) or not math.isfinite(scale) or scale == 0:
            errors.append(f"cross_check {j}: scale must be a non-zero number")
            continue
        if not isinstance(rel, int | float) or not 0 < rel <= 0.1:
            rel = 1e-6
        try:
            cross.append(
                CrossCheck(
                    id=re.sub(r"[^a-z0-9_]", "_", str(c.get("id") or f"x{j}").lower())[:40]
                    or f"x{j}",
                    description=str(c.get("description") or "")[:300] or f"{left} = {right}",
                    left=left,
                    right=right,
                    scale=float(scale),
                    rel_tol=float(rel),
                )
            )
        except ValueError as exc:
            errors.append(f"cross_check {j}: {str(exc)[:200]}")
    if errors:
        return None, errors
    mission = Mission(
        id=mission_id or str(uuid4()),
        title=str(plan.get("title") or understanding.get("summary") or "Mission")[:200],
        objective=objective,
        template=ORIGIN,
        origin="dynamic",
        interpretation={
            "summary": understanding.get("summary", ""),
            "domains": list(understanding.get("domains", [])),
            "constraints": list(understanding.get("constraints", []))[:10],
            "deliverables": list(understanding.get("deliverables", []))[:10],
        },
        values=values,
        assumptions=[str(a)[:300] for a in plan.get("assumptions") or []][:10],
        limitations=[
            *[str(a)[:300] for a in plan.get("limitations") or []][:10],
            "planned by a language model and validated by V.E.C.T.O.R.; every number in the "
            "results comes from a tool, not from the model",
        ],
        steps=steps,
        cross_checks=cross,
        created_at=now,
        updated_at=now,
    )
    try:
        validate(mission, tools, agents)
    except MissionError as exc:
        return None, [exc.message]
    return mission, []


# ------------------------------------------------------------------------------- planner


def _words(text: str) -> set[str]:
    return {w for w in re.split(r"[^a-z0-9]+", text.lower().replace("center", "centre")) if w}


def split_missing(und: Mapping[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    """Missing inputs, minus items that name a quantity the model itself lists in to_compute
    (an output the user asked for is not an input the user must supply)."""
    targets = [_words(str(t)) for t in und.get("to_compute") or []]
    missing: list[dict[str, Any]] = []
    moved: list[str] = []
    for m in und.get("missing") or []:
        name = str(m.get("name", "")).strip()
        if not name:
            continue
        w = _words(name)
        if any(w and (w <= t or t <= w) for t in targets if t):
            moved.append(name)
        else:
            missing.append(dict(m))
    return missing, moved


@dataclass
class PlanTrace:
    calls: list[dict[str, Any]] = field(default_factory=list)
    errors: list[list[str]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    replies: list[str] = field(default_factory=list)  # rejected plan replies, for inspection

    def record(self, stage: str, actor: str, reply: ModelReply, ok: bool) -> None:
        self.calls.append(
            {
                "stage": stage,
                "actor": actor,
                "provider": reply.provider,
                "model": reply.model,
                "latency_ms": round(reply.latency_ms, 1),
                "input_tokens": reply.input_tokens,
                "output_tokens": reply.output_tokens,
                "decision_id": reply.decision_id,
                "cost_usd": reply.cost_usd,
                "parsed": ok,
            }
        )

    def as_dict(self) -> dict[str, Any]:
        lat = sum(c["latency_ms"] for c in self.calls)
        tin = sum(c["input_tokens"] or 0 for c in self.calls)
        tout = sum(c["output_tokens"] or 0 for c in self.calls)
        return {
            "calls": self.calls,
            "rejected_attempts": self.errors,
            "notes": self.notes,
            "rejected_replies": self.replies,
            "model_latency_ms": round(lat, 1),
            "input_tokens": tin,
            "output_tokens": tout,
            "cost_usd": sum(c["cost_usd"] or 0 for c in self.calls),
        }


def _parse(text: str) -> dict[str, Any] | None:
    t = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    t = re.sub(r"^```(?:json)?|```$", "", t.strip(), flags=re.M).strip()
    try:
        out = json.loads(t)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", t, flags=re.S)
        if not m:
            return None
        try:
            out = json.loads(m.group(0))
        except json.JSONDecodeError:
            return None
    return out if isinstance(out, dict) else None


class Planner:
    def __init__(
        self,
        model: ModelPort,
        tools: ToolPort,
        agents: AgentDirectory,
        cards: Sequence[ToolCard],
        *,
        checker: ArgsChecker | None = None,
        max_repairs: int = MAX_REPAIRS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.model = model
        self.tools = tools
        self.agents = agents
        self.cards = list(cards)
        self.by_id = {c.id: c for c in self.cards}
        self.checker = checker
        self.max_repairs = max_repairs
        self.clock = clock

    async def _ask(
        self, trace: PlanTrace, stage: str, system: str, prompt: str, schema: dict[str, Any],
        max_tokens: int, actor: str = "agent:planning",
    ) -> tuple[dict[str, Any] | None, str]:  # fmt: skip
        t0 = self.clock()
        reply = await self.model.complete(
            actor=actor, system=system, prompt=prompt, schema=schema, max_tokens=max_tokens
        )
        if not reply.latency_ms:
            reply.latency_ms = (self.clock() - t0) * 1000
        out = _parse(reply.text)
        trace.record(stage, actor, reply, out is not None)
        return out, reply.text

    def _plannable(
        self,
        trace: PlanTrace,
        objective: str,
        dom: Mapping[str, Sequence[ToolCard]],
        cards: list[ToolCard],
    ) -> list[ToolCard]:
        """Capability matching, deterministic part: when the area that best matches the objective
        has tools with contracts (arguments the binder writes, outputs the verifier can check),
        offer only contracted tools. Measured with a 4B CPU model: offered tools without contracts
        it picked them and could not write their arguments (runs 5-8). The other tools are named in
        the trace; they are not hidden from discovery, only from this planner."""
        ranked = [d for d, _ in rank_areas(objective, dom)]
        top = ranked[0] if ranked else ""
        if not any(c.checkable and c.domain == top for c in cards):
            return cards
        kept = [c for c in cards if c.checkable]
        left = sorted(c.id for c in cards if not c.checkable)
        trace.notes.append(
            f"offered {len(kept)} tools with contracts (best-matching area: {top}); "
            f"{len(left)} tools without contracts were not offered to this planner"
        )
        return kept

    async def _select(
        self,
        trace: PlanTrace,
        objective: str,
        und: Mapping[str, Any],
        cards: list[ToolCard],
    ) -> list[ToolCard]:
        """Structured tool selection: the model picks the tools from a one-line catalogue, so
        the plan prompt carries full argument formats only for those."""
        by_id = {c.id: c for c in cards}
        out, _ = await self._ask(
            trace,
            "select_tools",
            SELECT_SYSTEM,
            selection_prompt(objective, und, cards),
            selection_schema(list(by_id)),
            300,
        )
        picked = [t for t in (out or {}).get("tools") or [] if t in by_id]
        picked = list(dict.fromkeys(picked))[:MAX_PLAN_TOOLS]
        if not picked:
            trace.notes.append("tool selection returned nothing usable; all tools were offered")
            return cards
        if "science.evaluate_model" in by_id and "science.evaluate_model" not in picked:
            picked.append("science.evaluate_model")  # an independent calculation stays available
        trace.notes.append("tools selected by the model: " + ", ".join(picked))
        return [by_id[t] for t in picked]

    async def plan(
        self,
        objective: str,
        *,
        now: datetime,
        memories: Sequence[Mapping[str, Any]] = (),
        mission_id: str | None = None,
        trace: PlanTrace | None = None,
    ) -> Mission:
        trace = trace if trace is not None else PlanTrace()
        mem_text = {str(m["id"]): str(m["text"]) for m in memories}
        dom = domains(self.cards)
        und: dict[str, Any] | None = None
        values: list[dict[str, Any]] = []
        prompt = understanding_prompt(objective, self.cards, memories)
        for _ in range(1 + self.max_repairs):
            und, raw = await self._ask(
                trace, "understand", UNDERSTAND_SYSTEM, prompt, understanding_schema(list(dom)), 900
            )
            if und is None:
                trace.errors.append(["the reply was not valid JSON"])
                continue
            values, errs = check_values(und.get("values") or [], objective, mem_text)
            if not errs:
                break
            trace.errors.append(errs)
            prompt = (
                understanding_prompt(objective, self.cards, memories)
                + "\nYour previous answer was rejected:\n"
                + "\n".join(f"- {e}" for e in errs)
                + "\nPrevious answer:\n"
                + raw[:3000]
                + "\n/no_think"
            )
        else:
            raise MissionError(
                "understanding_failed",
                "the planning model did not produce a valid reading of the objective",
                planning=trace.as_dict(),
            )
        assert und is not None
        missing, moved = split_missing(und)
        if moved:
            trace.notes.append(
                "requested outputs listed as missing were treated as quantities to compute: "
                + ", ".join(moved)
            )
        if missing:
            raise MissionError(
                "needs_input",
                "the objective does not state everything the plan needs; nothing is assumed",
                missing=[str(m["name"]) for m in missing],
                question=" ".join(str(m.get("question", "")) for m in missing).strip(),
                understood={"summary": und.get("summary", ""), "values": values},
                planning=trace.as_dict(),
            )
        und = {**und, "values": values}  # the plan sees only provenance-checked values
        chosen = [d for d in und.get("domains") or [] if d in dom]
        # the model's chosen areas first, then the rest; within each, tools whose results can
        # be checked (documented outputs) first. The model still chooses.
        order = chosen + [d for d in dom if d not in chosen]
        cards = [c for d in order for c in sorted(dom[d], key=lambda k: (not k.checkable, k.id))]
        cards = self._plannable(trace, objective, dom, cards)
        if len(cards) > MAX_PLAN_TOOLS:
            cards = await self._select(trace, objective, und, cards)
        if "science" in dom and not any(c.domain == "science" for c in cards):
            cards += dom["science"]  # an independent calculation is always available
        by_id = {c.id: c for c in cards}
        errors: list[str] = []
        previous = ""
        for _ in range(1 + self.max_repairs):
            plan, previous = await self._ask(
                trace,
                "plan",
                PLAN_SYSTEM + "\n" + persona.clause("missions"),
                plan_prompt(objective, und, cards, errors, previous),
                plan_schema(
                    [c.id for c in cards],
                    sorted({o for c in cards for o in c.owners} | {USER_OWNER}),
                    step_kinds(cards),
                    quantities_of(cards),
                    [str(v["name"]) for v in und.get("values") or []],
                ),
                PLAN_MAX_TOKENS,
            )
            if plan is None:
                errors = ["the reply was not valid JSON"]
                trace.errors.append(errors)
                continue
            mission, errors = mission_from_plan(
                plan,
                objective=objective,
                understanding=und,
                values=values,
                cards=by_id,
                tools=self.tools,
                agents=self.agents,
                checker=self.checker,
                now=now,
                mission_id=mission_id,
                notes=trace.notes,
            )
            if mission is not None:
                mission.memory_used = [
                    {"id": str(m["id"]), "text": str(m["text"])[:300], "why": m.get("why", "")}
                    for m in memories
                ][:12]
                mission.planning = {**trace.as_dict(), "tools_offered": sorted(by_id)}
                return mission
            trace.errors.append(errors)
            trace.replies.append(_compact(previous)[:3000])
        raise MissionError(
            "plan_invalid",
            "the planning model did not produce a valid plan within the repair limit",
            errors=errors[:20],
            planning=trace.as_dict(),
        )


# ------------------------------------------------------------------------------- coordinator


def outcome_facts(m: Mission) -> str:
    lines = [f"Objective: {m.objective}", f"Mission status: {m.status}"]
    for s in m.steps:
        line = f"{s.id} {s.title} [{s.owner}, {s.tool_id}]: {s.status}"
        if s.summary:
            line += f" - {s.summary}"
        if s.error.get("message"):
            line += f" - error: {s.error['message']}"
        lines.append(line)
    for c in m.cross_check_results:
        lines.append(
            f"Cross-check {c.description}: {c.status} "
            f"(observed {c.observed}, expected {c.expected})"
        )
    v = m.verification
    if v.get("statement"):
        lines.append(f"Verification: {v['statement']}")
    for i in v.get("issues", [])[:8]:
        lines.append(f"Issue: {i}")
    return "\n".join(lines)


def grounding(summary: str, facts: str) -> list[str]:
    """Numbers in the summary that do not appear in the facts (allowing rounding)."""
    known = numbers_in(facts)
    bad = []
    for n in numbers_in(summary):
        if any(_same(n, k) or (k != 0 and abs(n - k) <= max(abs(k) * 5e-3, 0.051)) for k in known):
            continue
        bad.append(f"{n:g}")
    return bad


async def consolidate(m: Mission, model: ModelPort) -> dict[str, Any]:
    facts = outcome_facts(m)
    t0 = time.monotonic()
    reply = await model.complete(
        actor="agent:coordinator",
        system=COORDINATOR_SYSTEM,
        prompt=f"Facts:\n{facts}\n/no_think",
        schema=SUMMARY_SCHEMA,
        max_tokens=500,
    )
    out = _parse(reply.text) or {}
    text = str(out.get("summary", "")).strip()[:2000]
    bad = grounding(text, facts) if text else []
    return {
        "text": text,
        "by": "agent:coordinator",
        "grounded": bool(text) and not bad,
        "ungrounded_numbers": bad,
        "provider": reply.provider,
        "model": reply.model,
        "latency_ms": round(reply.latency_ms or (time.monotonic() - t0) * 1000, 1),
        "input_tokens": reply.input_tokens,
        "output_tokens": reply.output_tokens,
        "note": "every number must appear in the recorded results; the verification above is "
        "authoritative",
    }


__all__ = [
    "MAX_REPAIRS",
    "ModelPort",
    "ModelReply",
    "Planner",
    "ToolCard",
    "build_cards",
    "check_values",
    "consolidate",
    "grounding",
    "mission_from_plan",
    "numbers_in",
]
