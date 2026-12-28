"""Model-planned tool missions: a natural-language mission (English or Arabic) becomes a
structured, schema-validated plan of engine tool calls, which the Core checks against the tool
registry, executes through the tool service (Guardian decides every call) and verifies.

The model proposes; nothing it says is trusted:

* the reply must parse as JSON and match :data:`PLAN_SCHEMA` (pydantic, ``extra="forbid"``);
* every ``tool_id`` must be in the planner's allowlist **and** registered and enabled (no
  invented tools); arguments without references are validated against the tool's own input
  model before anything runs;
* dependencies must name earlier steps and form no cycle; a reference to another step's
  output (``{"$ref": "s1.result.solutions[0]"}``) must name a declared dependency;
* at least one verification is required: a ``verify`` step (a tool call that checks a result,
  e.g. substituting a solution back) and/or explicit ``checks`` on step outputs, evaluated here
  deterministically.

The rule-based recognisers in :mod:`vector.core.engines` stay the fast path: this module is
used only when none of them matched. This module is pure (no I/O); the orchestrator and the
API's planner service supply the model call and the tool port.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable, Container, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from vector.core import safety as SAFETY
from vector.core.result_shapes import shape_text
from vector.kernel import persona

SCHEMA_ID: Literal["core.toolplan.v1"] = "core.toolplan.v1"
MAX_STEPS = 8
MAX_CHECKS = 8

# The engine tools a model plan may use. Everything else (file writes, git, device commands,
# user-only tools, project-lifecycle tools) stays with the dedicated workspaces and the rule
# recognisers. Guardian still decides each call; this list only narrows what may be proposed.
PLANNER_TOOLS: tuple[str, ...] = (
    "math.solve",
    "math.simplify",
    "math.differentiate",
    "math.integrate",
    "math.limit",
    "math.series",
    "math.matrix",
    "math.substitute",
    "math.equivalent",
    "science.numerical",
    "science.statistics",
    "science.quantity",
    "science.unit_convert",
    "science.evaluate_model",
    "science.dimensional_check",
    "science.simulate_ode",
    "science.simulate_structural",
    "science.simulate_thermal",
    "geometry.cad_plate",
    "forge.materials",
    "forge.cad_part",
    "forge.cad_assembly",
    "forge.drawing",
    "forge.make",
    "forge.slice",
    "forge.mill",
    "forge.circuit",
    "forge.board",
    "forge.firmware",
    "forge.fea",
    "forge.optimize",
    "forge.body",
    "forge.multibody",
    "forge.design",
    # R1: Guardian asks the owner before a render starts (a long CPU job)
    "forge.render",
    # propulsion, flight simulation and concept feasibility (R0, pure models)
    "flight.propeller",
    "flight.hover",
    "flight.turbojet",
    "flight.brayton",
    "flight.design",
    "flight.simulate",
    "flight.vtol",
    "feasibility.analyze",
    # actuators and machine elements (R0, pure models)
    "actuator.motor",
    "actuator.servo",
    "actuator.gear_pair",
    "actuator.planetary",
    "actuator.cycloidal",
    "actuator.harmonic",
    "actuator.ball_screw",
    "actuator.lead_screw",
    "actuator.belt",
    "actuator.series_elastic",
    "actuator.shaft",
    "actuator.bearing",
    "actuator.element",
    # robots (R0, pure models; nothing is connected)
    "robot.kinematics",
    "robot.workspace",
    "robot.trajectory",
    "robot.plan",
    "robot.cell",
    # sensors (R0, pure models; no device is read)
    "sensor.library",
    "sensor.camera",
    "sensor.thermal",
    "sensor.range",
    "sensor.environment",
    "sensor.imu",
    "sensor.fuse",
    "sensor.calibrate",
    "sensor.diagnostics",
    "sensor.coverage",
    "sensor.choose",
    "sensor.budget",
    "sensor.filter",
    # headsets (R0: pure models; optics traces rays in the forge worker)
    "headset.optics",
    "headset.display",
    "headset.overlay",
    "headset.track",
    "headset.speaker",
    "headset.microphones",
    "headset.radio",
    "headset.fit",
    "headset.surroundings",
    # lighting (R0: pure models)
    "light.led",
    "light.driver",
    "light.cooling",
    "light.diffuser",
    "light.plate",
    "light.pipe",
    "light.room",
    "light.lamp",
    # protection (R0: pure models)
    "protect.cushion",
    "protect.strike",
    "protect.crush",
    "protect.laminate",
    "protect.wall",
    "protect.blanket",
    "protect.spacing",
    "protect.seal",
    "protect.enclosure",
    "protect.gasket",
    # materials test lab (R0: pure models)
    "testlab.tensile",
    "testlab.rheology",
    "testlab.process",
    "testlab.melt_spin",
    "testlab.dry_spin",
    "testlab.peel",
    "testlab.lap",
    "testlab.ageing",
    "testlab.relax",
    "testlab.plan",
    "testlab.compare",
    "testlab.effects",
    # a whole robot arm in one go (docs/machine.md)
    "machine.arm",
    # the detailed six-axis arm through the whole studio chain
    "machine.studio",
    # systems of a machine (R0: pure models)
    "system.control",
    "system.feedback",
    "system.power",
    "system.heat",
    "system.failures",
    "system.faults",
    "system.reliability",
    "system.stop",
    # data link of a device, tag on a wearable display (docs/telemetry.md)
    "telemetry.link",
    "telemetry.display",
    # virtual laboratory (docs/lab.md): any model as equations, experiments, reference cases
    "lab.model",
    "lab.study",
    "lab.compare",
    "lab.benchmarks",
    "lab.fields",
    "lab.investigate",
    "lab.records",
    # long projects (docs/projects.md)
    "project.board",
    "project.edit",
    # deep research (docs/research.md)
    "research.start",
    "research.answer",
    "discovery.analyze_dataset",
    "web.search_scholarly",
    "home.list",
    "home.status",
    # a device command in a plan is decided by Guardian like any other: sensitive classes and
    # real devices always wait for the owner's approval, and the plan pauses at that step
    "home.command",
    # Earth twin (docs/earth-twin.md): public open data (R2, read-only) and pure models (R0)
    "earth.layers",
    "earth.terrain",
    "earth.elevation",
    "earth.earthquakes",
    "earth.weather_archive",
    "earth.station_daily",
    "earth.station_trend",
    "earth.energy_balance",
    "earth.gutenberg_richter",
    "earth.global_temperature",
    "earth.climate_hindcast",
    "earth.reanalysis_anomaly",
    "earth.regional_catalogue",
)

# tools whose results are lists of records, where presence checks are the meaningful ones
LOOKUP_TOOLS = frozenset(
    {
        "web.search_scholarly",
        "home.list",
        "home.status",
        "earth.layers",
        "earth.earthquakes",
        "earth.elevation",
        "earth.weather_archive",
        "earth.station_daily",
    }
)
#: findings a plan cannot know beforehand: guessing the class of a concept verifies nothing, and a
#: wrong guess marked a good analysis as failed. Such a check asks only whether a finding came out.
FINDINGS = {"feasibility.analyze": "classification.class"}
#: plans of these tools alone may rest on presence checks
PRESENCE_TOOLS = LOOKUP_TOOLS | frozenset(FINDINGS)
MAX_REL_TOLERANCE = 0.05
VALUE_OPS = frozenset({"equals", "approx", "between", "gt", "lt"})

ENGINE_OF = {
    "math": "scientific",
    "science": "scientific",
    "geometry": "cad",
    "forge": "cad",
    "flight": "flight",
    "actuator": "actuator",
    "robot": "robot",
    "sensor": "sensor",
    "headset": "headset",
    "light": "lighting",
    "protect": "protection",
    "testlab": "materials test lab",
    "system": "machine systems",
    "machine": "machine design",
    "lab": "virtual laboratory",
    "project": "long projects",
    "feasibility": "feasibility",
    "discovery": "discovery",
    "web": "research",
    "research": "deep research",
    "home": "smart_home",
    "earth": "earth_twin",
}


# ---- plan schema --------------------------------------------------------------------------


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PlanStep(_M):
    id: str = Field(pattern=r"^s[0-9]{1,2}$")
    tool_id: str = Field(min_length=3, max_length=64)
    purpose: str = Field(min_length=1, max_length=300)
    arguments: dict[str, Any]
    depends_on: list[str] = Field(default_factory=list, max_length=MAX_STEPS)
    role: Literal["compute", "verify"] = "compute"
    # the specialist agent that runs this step (Guardian decides the call as that agent);
    # None: no agent is defined for the tool and the Core runs it for the requester
    agent: str | None = Field(default=None, max_length=40)


class PlanCheck(_M):
    step: str = Field(pattern=r"^s[0-9]{1,2}$")
    path: str = Field(min_length=1, max_length=200)
    op: Literal["exists", "nonempty", "equals", "approx", "gt", "lt", "between"]
    value: Any = None
    upper: float | None = None
    tolerance: float | None = Field(default=None, ge=0)
    absolute: bool = False  # compare magnitudes (a signed result against a magnitude formula)
    why: str = Field(default="", max_length=300)


class ToolPlan(_M):
    schema_id: Literal["core.toolplan.v1"] = SCHEMA_ID
    needs_tools: bool
    language: Literal["en", "ar"] = "en"
    summary: str = Field(default="", max_length=500)
    steps: list[PlanStep] = Field(default_factory=list, max_length=MAX_STEPS)
    checks: list[PlanCheck] = Field(default_factory=list, max_length=MAX_CHECKS)
    answer_template: str = Field(default="", max_length=600)


# A hand-written JSON Schema for constrained decoding (sent as ``response_schema``; strict
# OpenAI-style schemas cannot express free-form ``arguments`` objects, so arguments stay open
# and are validated against each tool's own model instead).
PLAN_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "schema_id": {"type": "string", "enum": [SCHEMA_ID]},
        "needs_tools": {"type": "boolean"},
        "language": {"type": "string", "enum": ["en", "ar"]},
        "summary": {"type": "string"},
        "steps": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "tool_id": {"type": "string"},
                    "purpose": {"type": "string"},
                    "arguments": {"type": "object"},
                    "depends_on": {"type": "array", "items": {"type": "string"}},
                    "role": {"type": "string", "enum": ["compute", "verify"]},
                    "agent": {"type": "string"},
                },
                "required": ["id", "tool_id", "purpose", "arguments"],
            },
        },
        "checks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "step": {"type": "string"},
                    "path": {"type": "string"},
                    "op": {
                        "type": "string",
                        "enum": ["exists", "nonempty", "equals", "approx", "gt", "lt", "between"],
                    },
                    "value": {},
                    "upper": {"type": "number"},
                    "tolerance": {"type": "number"},
                    "absolute": {"type": "boolean"},
                    "why": {"type": "string"},
                },
                "required": ["step", "path", "op"],
            },
        },
        "answer_template": {"type": "string"},
    },
    "required": ["schema_id", "needs_tools", "steps"],
}


# ---- tool catalogue for the prompt --------------------------------------------------------


@dataclass(frozen=True)
class ToolSpec:
    """What the planner may know about a tool: plain data supplied by the tool port."""

    id: str
    description: str
    input_schema: Mapping[str, Any]
    output_schema: Mapping[str, Any]
    risk: int = 0
    # facts the planner needs verbatim (e.g. registered device ids): never truncated
    notes: str = ""


def _ref_target(schema: Mapping[str, Any], root: Mapping[str, Any]) -> Mapping[str, Any]:
    ref = schema.get("$ref")
    if isinstance(ref, str) and ref.startswith("#/$defs/"):
        target = (root.get("$defs") or {}).get(ref.rsplit("/", 1)[-1])
        if isinstance(target, Mapping):
            return target
    for key in ("anyOf", "oneOf", "allOf"):
        options = schema.get(key)
        if isinstance(options, list):
            concrete = [o for o in options if isinstance(o, Mapping) and o.get("type") != "null"]
            if len(concrete) == 1:
                return _ref_target(concrete[0], root)
    return schema


def signature(
    schema: Mapping[str, Any], root: Mapping[str, Any] | None = None, depth: int = 0
) -> str:
    """A compact, human-readable shape of a JSON Schema: ``{a: number, b?: [str], c: x|y}``.

    Required fields have no ``?``; enums are listed; nesting stops at depth 4."""
    root = root if root is not None else schema
    s = _ref_target(schema, root)
    if depth > 4:
        return "…"
    if "enum" in s and isinstance(s["enum"], list):
        return "|".join(json.dumps(v, ensure_ascii=False) for v in s["enum"][:8])
    if "const" in s:
        return json.dumps(s["const"], ensure_ascii=False)
    for key in ("anyOf", "oneOf"):
        if isinstance(s.get(key), list):
            parts = [
                signature(o, root, depth + 1)
                for o in s[key]
                if isinstance(o, Mapping) and o.get("type") != "null"
            ]
            return " | ".join(dict.fromkeys(parts))
    t = s.get("type")
    if t == "object" or "properties" in s:
        props = s.get("properties") or {}
        req = set(s.get("required") or [])
        items = [
            f"{k}{'' if k in req else '?'}: {signature(v, root, depth + 1)}{_note(v)}"
            for k, v in props.items()
            if isinstance(v, Mapping)
        ]
        extra = s.get("additionalProperties")
        if isinstance(extra, Mapping) and extra:
            # a map keyed by names the caller chooses, e.g. quantities: {<name>: {value, unit}}
            items.append(f"<name>: {signature(extra, root, depth + 1)}")
        if not items:
            return "object"
        doc = s.get("description")
        head = f"/* {_short(doc, 220)} */ " if isinstance(doc, str) and depth > 0 else ""
        return head + "{" + ", ".join(items) + "}"
    if t == "array":
        inner = s.get("items")
        return "[" + (signature(inner, root, depth + 1) if isinstance(inner, Mapping) else "") + "]"
    if isinstance(t, list):
        return "|".join(str(x) for x in t if x != "null")
    return str(t or "any")


def _short(text: str, n: int) -> str:
    t = " ".join(text.split())
    return t if len(t) <= n else t[: n - 1] + "…"


def _note(prop: Mapping[str, Any]) -> str:
    doc = prop.get("description")
    return f" /* {_short(doc, 90)} */" if isinstance(doc, str) and doc.strip() else ""


def catalogue_text(tools: Sequence[ToolSpec], *, max_chars: int = 2400) -> str:
    """The tool list for the planning prompt: id, purpose, input and output shapes."""
    out = []
    for t in tools:
        inp = signature(t.input_schema)
        outp = signature(t.output_schema)
        if len(inp) > max_chars:
            inp = inp[:max_chars] + "…"
        if len(outp) > 900:
            outp = outp[:900] + "…"
        line = f"- {t.id}: {t.description.strip()[:300]}\n  input: {inp}\n  output: {outp}"
        if t.notes:
            line += f"\n  {t.notes[:1500]}"
        where = shape_text(t.id)
        if where:
            line += f"\n  values are at (example paths from a real run): {where}"
        out.append(line)
    return "\n".join(out)


def agents_text(agents: Mapping[str, Sequence[str]], tools: Sequence[ToolSpec]) -> str:
    """The specialists the Coordinator may assign, each with the listed tools it may run."""
    ids = {t.id for t in tools}
    lines = [
        f"- {a}: {', '.join(t for t in ts if t in ids)}"
        for a, ts in agents.items()
        if any(t in ids for t in ts)
    ]
    if not lines:
        return ""
    return (
        "\n\nAgents: you are also the Coordinator. Set each step's agent to the specialist "
        "listed for its tool (prefer the one whose name matches the work); leave agent null when "
        "no agent lists the tool. Guardian checks every call as that agent.\n" + "\n".join(lines)
    )


def system_prompt(
    tools: Sequence[ToolSpec], agents: Mapping[str, Sequence[str]] | None = None
) -> str:
    return (
        "You are the planning component of V.E.C.T.O.R. Turn the user's mission (English or "
        "Arabic) into a JSON plan of tool calls. Use ONLY the tools listed below, with arguments "
        "that match their input shapes exactly (field names, types, required fields). Never "
        "invent a tool or a field. Never answer the mission yourself: tools compute, you plan.\n"
        f"{persona.clause('planner')}\n"
        "Rules:\n"
        f"- {SAFETY.PROMPT_CLAUSE} (needs_tools=false and no steps)\n"
        f"- schema_id must be {SCHEMA_ID!r}. If the mission needs none of these tools (chat, "
        "opinion, greeting), return needs_tools=false and no steps. A mission that asks for a "
        "computation is a tool mission even when it refers to an earlier result ('the root we "
        "found earlier'): recompute or reuse that value in a step, never return no steps.\n"
        f"- At most {MAX_STEPS} steps with ids s1, s2, ... in execution order. depends_on lists "
        "earlier steps whose output this step uses.\n"
        '- To pass an earlier result, use {"$ref": "<step>.<path>"} as an argument value, '
        "where <path> follows that tool's output shape (dots for keys, [i] for list items), "
        'e.g. {"$ref": "s1.result.value"}. A step may only reference steps in its depends_on. '
        "Never type in a value that an earlier step computes: reference it.\n"
        "- Verification is required. Prefer an independent 'verify' step (e.g. substitute a "
        "solution back, integrate numerically, check dimensions) AND add checks on outputs: "
        "op exists | nonempty | equals | approx (with tolerance) | gt | lt | between (value "
        'and upper). value may be a number or {"$ref": "<step>.<path>"} to compare two steps '
        "(e.g. a symbolic result approx a numerical one). Set absolute=true when a signed "
        "result (e.g. a downward displacement) is compared with a magnitude formula. Use a "
        "relative tolerance of about 1% for engineering results. At least one check is "
        "required.\n"
        "- Units: a value compared in a check must be in the same unit as what it is compared "
        "with; when a tool takes units (quantities, conversions), ask for the result in that "
        "unit (e.g. to_unit) or give inputs in base SI units.\n"
        "- Use SI units unless the mission gives others; take numbers from the mission and do "
        "not make up data the mission does not give (for datasets, use only the data given).\n"
        "- language is the mission's language. summary: one sentence, in that language.\n"
        "- answer_template: one or two sentences in the mission's language that state the "
        "outcome, with placeholders {s1.path} pointing at single values (numbers or short "
        "strings) in outputs, never at whole objects. It must state every value the mission "
        "asks for (e.g. each root, the mean and the deviation), each as a placeholder of the "
        "step that computed it; a verification result alone is not an answer.\n"
        "Return only the JSON object, with exactly this shape:\n"
        + signature(PLAN_SCHEMA)
        + "\nExample (shape only):\n"
        + json.dumps(_EXAMPLE, ensure_ascii=False)
        + "\n\nTools:\n"
        + catalogue_text(tools)
        + agents_text(agents or {}, tools)
    )


CONTEXT_HEADER = (
    "CONTEXT FROM PROJECT MEMORY (background only, NOT evidence). Use it only to understand "
    "what the mission refers to (e.g. 'the value we found earlier'). You may take a number "
    "from it as a step argument when the mission refers to it; never skip a computation "
    "because the context already states a result, and never put a context value in "
    "answer_template: every value in the answer comes from a tool step of this plan."
)


def with_context(mission: str, context: Sequence[Mapping[str, Any]]) -> str:
    """The planner's user message: the mission, then any remembered context, labelled."""
    if not context:
        return mission
    lines = [f"- [{c.get('id')}] {str(c.get('content') or '')[:400]}" for c in context]
    return f"MISSION:\n{mission}\n\n{CONTEXT_HEADER}\n" + "\n".join(lines)


_NUM = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")


def _numbers(text: str) -> set[str]:
    out: set[str] = set()
    for m in _NUM.findall(text):
        try:
            out.add(repr(float(m)))
        except ValueError:
            continue
    return out


def memory_inputs(
    plan: Mapping[str, Any] | None, mission: str, context: Sequence[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """Step arguments whose number is not in the mission text but is in a remembered item:
    those inputs came from memory, and the plan card says so (provenance, not evidence)."""
    if not plan or not context:
        return []
    said = _numbers(mission)
    found: list[dict[str, Any]] = []

    def walk(step: str, path: str, v: Any) -> None:
        if isinstance(v, Mapping):
            if "$ref" in v:
                return
            for k, x in v.items():
                walk(step, f"{path}.{k}" if path else str(k), x)
        elif isinstance(v, list):
            for i, x in enumerate(v):
                walk(step, f"{path}[{i}]", x)
        elif isinstance(v, (int, float, str)) and not isinstance(v, bool):
            for n in _numbers(str(v)) - said:
                for c in context:
                    if n in _numbers(str(c.get("content") or "")):
                        found.append(
                            {"step": step, "path": path, "value": v, "memory_id": c.get("id")}
                        )
                        return

    for s in plan.get("steps") or []:
        walk(str(s.get("id")), "", s.get("arguments") or {})
    return found


_EXAMPLE = {
    "schema_id": SCHEMA_ID,
    "needs_tools": True,
    "language": "en",
    "summary": "Convert 5 km to miles.",
    "steps": [
        {
            "id": "s1",
            "tool_id": "science.unit_convert",
            "purpose": "convert the distance",
            "arguments": {"value": 5, "from_unit": "km", "to_unit": "mile"},
            "depends_on": [],
            "role": "compute",
        }
    ],
    "checks": [{"step": "s1", "path": "result.value", "op": "between", "value": 3, "upper": 3.2}],
    "answer_template": "5 km is {s1.result.value} miles.",
}


def repair_prompt(errors: Sequence[str]) -> str:
    return (
        "Your plan was rejected by the validator. Fix every problem and return the whole "
        "corrected JSON plan only.\nProblems:\n" + "\n".join(f"- {e}" for e in errors[:20])
    )


# ---- parsing and validation ---------------------------------------------------------------

_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.M)


def parse(text: str) -> tuple[ToolPlan | None, list[str]]:
    """Parse a model reply into a :class:`ToolPlan`; on failure return the reasons."""
    raw = _FENCE.sub("", text.strip())
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        return None, ["the reply is not a JSON object"]
    try:
        data = json.loads(raw[start : end + 1])
    except ValueError as exc:
        return None, [f"invalid JSON: {exc}"[:300]]
    if not isinstance(data, dict):
        return None, ["the reply is not a JSON object"]
    try:
        return _open_findings(ToolPlan.model_validate(data)), []
    except ValidationError as exc:
        return None, [
            f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}"[:300] for e in exc.errors()[:20]
        ]


def _open_findings(plan: ToolPlan) -> ToolPlan:
    """A check that predicts one of :data:`FINDINGS` becomes "a finding came out"; the check
    itself says so, and what the plan had guessed."""
    tool = {s.id: s.tool_id for s in plan.steps}
    checks = [
        c.model_copy(
            update={
                "op": "nonempty",
                "value": None,
                "why": f"open finding; the plan had guessed {str(c.value)[:80]!r}",
            }
        )
        if c.op == "equals"
        and _value_ref(c.value) is None
        and (path := FINDINGS.get(tool.get(c.step, "")))
        and c.path.removeprefix("data.") == path
        else c
        for c in plan.checks
    ]
    return plan.model_copy(update={"checks": checks})


def refs(value: Any) -> list[str]:
    """Every ``$ref`` string inside an argument value."""
    if isinstance(value, dict):
        if set(value) == {"$ref"} and isinstance(value["$ref"], str):
            return [value["$ref"]]
        return [r for v in value.values() for r in refs(v)]
    if isinstance(value, list):
        return [r for v in value for r in refs(v)]
    if isinstance(value, str):
        return [m.group(1) for m in _INLINE.finditer(value)]
    return []


_INLINE = re.compile(r"\{\{\s*(s[0-9]{1,2}\.[^{}]+?)\s*\}\}")

Validator = Callable[[str, dict[str, Any]], list[str]]


@dataclass
class Validation:
    ok: bool
    errors: list[str] = field(default_factory=list)
    order: list[str] = field(default_factory=list)


def validate(
    plan: ToolPlan,
    available: Callable[[str], bool],
    check_arguments: Validator,
    *,
    allowlist: Sequence[str] = PLANNER_TOOLS,
    agents: Mapping[str, Sequence[str]] | None = None,
) -> Validation:
    """Check a parsed plan against the registry and the plan rules (nothing runs)."""
    errors: list[str] = []
    if agents is not None:
        for s in plan.steps:
            if s.agent is None:
                continue
            may = [a for a, ts in agents.items() if s.tool_id in ts]
            if s.agent not in agents or s.tool_id not in agents[s.agent]:
                errors.append(
                    f"{s.id}: agent {s.agent!r} may not run {s.tool_id}; "
                    + (f"agents that may: {', '.join(may)}" if may else "use agent null")
                )
    if not plan.needs_tools:
        if plan.steps:
            errors.append("needs_tools is false but steps were given")
        return Validation(not errors, errors)
    if not plan.steps:
        return Validation(False, ["needs_tools is true but there are no steps"])
    ids = [s.id for s in plan.steps]
    if len(set(ids)) != len(ids):
        errors.append("step ids must be unique")
    seen: set[str] = set()
    for s in plan.steps:
        if s.tool_id not in allowlist:
            errors.append(f"{s.id}: tool {s.tool_id!r} is not one of the listed tools")
        elif not available(s.tool_id):
            errors.append(f"{s.id}: tool {s.tool_id!r} is not registered or not enabled here")
        for d in s.depends_on:
            if d == s.id:
                errors.append(f"{s.id}: a step cannot depend on itself")
            elif d not in seen:
                errors.append(f"{s.id}: depends_on {d!r} must name an earlier step")
        for r in refs(s.arguments):
            target = r.split(".", 1)[0].split("[", 1)[0]
            if target not in s.depends_on:
                errors.append(f"{s.id}: reference {r!r} names a step not in depends_on")
            elif "." not in r:
                errors.append(f"{s.id}: reference {r!r} needs a path into the step's output")
        if s.tool_id in allowlist and available(s.tool_id) and not refs(s.arguments):
            errors += [
                f"{s.id} ({s.tool_id}): {e}" for e in check_arguments(s.tool_id, s.arguments)
            ]
        seen.add(s.id)
    for c in plan.checks:
        if c.step not in seen:
            errors.append(f"check on unknown step {c.step!r}")
        vref = _value_ref(c.value)
        if vref is not None:
            target = vref.split(".", 1)[0]
            if target not in seen:
                errors.append(f"check {c.step}.{c.path}: value references unknown step {target!r}")
        elif isinstance(c.value, str) and _BARE_REF.match(c.value.strip()):
            errors.append(
                f"check {c.step}.{c.path}: value {c.value!r} is plain text; to compare with "
                f'another step write {{"$ref": "{c.value.strip()}"}}'
            )
        elif c.op in ("approx", "gt", "lt", "between") and not _is_number(c.value):
            errors.append(f"check {c.step}.{c.path}: op {c.op!r} needs a numeric value")
        if c.op == "between" and c.upper is None:
            errors.append(f"check {c.step}.{c.path}: 'between' needs upper")
    lookup_only = all(s.tool_id in PRESENCE_TOOLS for s in plan.steps)
    if plan.checks and not lookup_only and not any(c.op in VALUE_OPS for c in plan.checks):
        errors.append(
            "checks only test presence: add at least one check that compares a computed value "
            "(op equals, approx, between, gt or lt) with an expected value or another step"
        )
    for s in plan.steps:
        path = FINDINGS.get(s.tool_id)
        if (
            lookup_only
            and path
            and not any(
                c.step == s.id and c.path.removeprefix("data.") == path for c in plan.checks
            )
        ):
            errors.append(f"{s.id}: add a check with op nonempty on data.{path}")
    if not plan.checks:
        errors.append(
            "no checks: add at least one check on an output (compare a computed value with "
            "an expected value or with another step's result where the result is numeric)"
        )
    return Validation(not errors, errors, ids if not errors else [])


_BARE_REF = re.compile(r"^s[0-9]{1,2}\.[A-Za-z_][\w.\[\]]*$")


# ---- execution helpers --------------------------------------------------------------------

_SEG = re.compile(r"([^.\[\]]+)|\[(-?\d+)\]")


_FAMILY = (("math.", "mathematics"), ("science.statistics", "data_analysis"),
           ("science.", "scientific"), ("web.", "research"))  # fmt: skip


def default_agent(tool_id: str, agents: Mapping[str, Sequence[str]]) -> str | None:
    """The specialist that runs a step the Coordinator left unassigned: the agent named for
    the tool's family when it may run the tool, else the first agent that may, else None."""
    may = [a for a, ts in agents.items() if tool_id in ts]
    for prefix, agent in _FAMILY:
        if tool_id.startswith(prefix) and agent in may:
            return agent
    return may[0] if may else None


#: tools whose results hold what others wrote: pages, papers, files, titles of the literature
OUTSIDE = ("web.", "research.", "documents.", "files.", "lab.investigate", "lab.records",
           "project.board", "earth.")  # fmt: skip
#: the same, and what quotes it again
QUOTING = (*OUTSIDE, "project.")


def from_outside(plan: ToolPlan, *, seen: Container[str] = ()) -> set[str]:
    """The steps whose arguments come from outside text, also through other steps. ``seen``: the
    completed steps, once the model has read their results to repair the plan; when one of them
    brought outside text, every other step counts, wherever the model put it."""
    told = any(s.id in seen and s.tool_id.startswith(OUTSIDE) for s in plan.steps)
    got: set[str] = set()
    sources: set[str] = set()
    for s in plan.steps:
        used = {r.split(".", 1)[0] for r in refs(s.arguments)}
        if used & (got | sources) or (told and s.id not in seen):
            got.add(s.id)
        if s.tool_id.startswith(OUTSIDE):
            sources.add(s.id)
    return got


def assign_agents(plan: ToolPlan, agents: Mapping[str, Sequence[str]]) -> ToolPlan:
    if not agents:
        # no specialists are configured: an agent the model named is never trusted (it would
        # become the Guardian actor of the step); the Core runs every step for the requester
        if any(s.agent for s in plan.steps):
            steps = [s.model_copy(update={"agent": None}) for s in plan.steps]
            return plan.model_copy(update={"steps": steps})
        return plan
    steps = [
        s if s.agent else s.model_copy(update={"agent": default_agent(s.tool_id, agents)})
        for s in plan.steps
    ]
    return plan.model_copy(update={"steps": steps})


def team(plan: Mapping[str, Any] | None) -> list[str]:
    """The distinct specialist agents of a plan, in step order."""
    out: list[str] = []
    for s in (plan or {}).get("steps") or []:
        a = s.get("agent")
        if a and a not in out:
            out.append(a)
    return out


class RefError(LookupError):
    pass


def lookup(outputs: Mapping[str, Any], ref: str) -> Any:
    """Resolve ``s1.a.b[0]`` against step outputs; raises :class:`RefError` with the reason."""
    step, _, path = ref.partition(".")
    step = step.strip()
    if step not in outputs:
        raise RefError(f"{ref}: step {step!r} has no output")
    cur: Any = outputs[step]
    walked = step
    for m in _SEG.finditer(path):
        key, idx = m.group(1), m.group(2)
        if key is not None:
            if isinstance(cur, Mapping) and key in cur:
                cur = cur[key]
            elif isinstance(cur, list) and key.isdigit() and int(key) < len(cur):
                cur = cur[int(key)]
            else:
                keys = list(cur)[:12] if isinstance(cur, Mapping) else type(cur).__name__
                raise RefError(f"{ref}: no key {key!r} after {walked} (has {keys})")
            walked += "." + key
        else:
            i = int(idx)
            if not isinstance(cur, list) or not -len(cur) <= i < len(cur):
                if isinstance(cur, Mapping):
                    # keyed, not a list (observed live: displacements[1] for nodes n1, n2)
                    keys = list(cur)[:12]
                    raise RefError(
                        f"{ref}: index [{i}] out of range after {walked} (a dict keyed by "
                        f"name, not a list: write {walked}.<key> with a key from {keys})"
                    )
                size = len(cur) if isinstance(cur, list) else type(cur).__name__
                raise RefError(f"{ref}: index [{i}] out of range after {walked} ({size})")
            cur = cur[i]
            walked += f"[{i}]"
    return cur


def _render(step: str, toks: Sequence[tuple[str | None, int | None]]) -> str:
    return step + "".join(f".{k}" if k is not None else f"[{i}]" for k, i in toks)


def relocate(outputs: Mapping[str, Any], ref: str) -> str | None:
    """A corrected reference when ``ref`` misses a key that exists exactly once one or two
    levels below the point of the miss (observed live, repeatedly: ``s1.result.numeric`` for
    ``s1.result.value.numeric``). None when ``ref`` resolves, or the fix is not unique.

    Deterministic and narrow: only a missing *key* (never an index), only the same key name
    (or that name with a short unit suffix, ``setpoint`` → ``setpoint_c``, when it is the only
    such key), and the rest of the path must then resolve. The value still comes from the
    tool's output."""
    try:
        lookup(outputs, ref)
        return None
    except RefError:
        pass
    step, _, path = ref.partition(".")
    step = step.strip()
    if step not in outputs:
        return None
    toks = [
        (m.group(1), None) if m.group(1) is not None else (None, int(m.group(2)))
        for m in _SEG.finditer(path)
    ]
    cur: Any = outputs[step]
    for n, (key, idx) in enumerate(toks):
        if key is not None and isinstance(cur, Mapping) and key in cur:
            cur = cur[key]
            continue
        if idx is not None and isinstance(cur, list) and -len(cur) <= idx < len(cur):
            cur = cur[idx]
            continue
        if key is None or not isinstance(cur, Mapping):
            return None
        # the same name with a unit suffix (observed live: ``setpoint`` for ``setpoint_c``)
        suffixed = [a for a in cur if re.fullmatch(rf"{re.escape(key)}_[a-z0-9]{{1,6}}", str(a))]
        if len(suffixed) == 1:
            cand = [*toks[:n], (suffixed[0], None), *toks[n + 1 :]]
            text = _render(step, cand)
            try:
                lookup(outputs, text)
            except RefError:
                return None
            return text
        found: list[str] = []
        for a, va in cur.items():
            if not isinstance(va, Mapping):
                continue
            prefixes = [[a]] + [[a, b] for b, vb in va.items() if isinstance(vb, Mapping)]
            for pre in prefixes:
                cand = toks[:n] + [(x, None) for x in pre] + toks[n:]
                text = _render(step, cand)
                try:
                    lookup(outputs, text)
                except RefError:
                    continue
                found.append(text)
        return found[0] if len(found) == 1 else None
    return None


def relocate_plan(plan: ToolPlan, outputs: Mapping[str, Any]) -> tuple[ToolPlan, list[str]]:
    """``plan`` with unresolved check paths, check value references and answer placeholders
    re-pointed by :func:`relocate`; the notes say what changed (shown with the result)."""
    notes: list[str] = []

    def fix(ref: str) -> str:
        new = relocate(outputs, ref)
        if new is None:
            return ref
        notes.append(f"{ref} → {new}")
        return new

    checks = []
    for c in plan.checks:
        full = fix(f"{c.step}.{c.path}")
        step, _, cpath = full.partition(".")
        value = c.value
        vref = _value_ref(value)
        if vref is not None:
            value = {"$ref": fix(vref)}
        checks.append(c.model_copy(update={"step": step, "path": cpath, "value": value}))
    template = re.sub(
        r"\{(s[0-9]{1,2}\.[^{}]+?)\}", lambda m: "{" + fix(m.group(1)) + "}", plan.answer_template
    )
    if not notes:
        return plan, []
    return plan.model_copy(update={"checks": checks, "answer_template": template}), notes


def _map_refs(value: Any, fn: Any) -> Any:
    """``value`` with every ``{"$ref": r}`` replaced by ``fn(r)`` (a new ref string)."""
    if isinstance(value, dict):
        if set(value) == {"$ref"} and isinstance(value["$ref"], str):
            return {"$ref": fn(value["$ref"])}
        return {k: _map_refs(v, fn) for k, v in value.items()}
    if isinstance(value, list):
        return [_map_refs(v, fn) for v in value]
    return value


def repoint_args(arguments: Any, outputs: Mapping[str, Any]) -> tuple[Any, list[str]]:
    """Argument references that miss a key, re-pointed by :func:`relocate` (the same narrow,
    unique, deterministic rule as for checks). Returns the arguments and the notes."""
    notes: list[str] = []

    def fn(ref: str) -> str:
        new = relocate(outputs, ref)
        if new is None:
            return ref
        notes.append(f"{ref} → {new}")
        return new

    return _map_refs(arguments, fn), notes


_SCALAR_KEYS = ("value", "numeric", "result")


def unwrap_args(arguments: Any, outputs: Mapping[str, Any]) -> tuple[Any, list[str]]:
    """Argument references that land on a result *object* (``s2.result`` = ``{"value": 9.0}``)
    re-pointed to its number through ``value`` / ``numeric`` / ``result`` (observed live,
    repeatedly). Used only when the tool's own input model rejects the arguments, and kept
    only if it then accepts them; the value still comes from the tool's output."""
    notes: list[str] = []

    def fn(ref: str) -> str:
        try:
            cur = lookup(outputs, ref)
        except RefError:
            return ref
        path = ref
        for _ in range(3):
            if not isinstance(cur, Mapping):
                break
            key = next((k for k in _SCALAR_KEYS if k in cur), None)
            if key is None:
                return ref
            cur, path = cur[key], f"{path}.{key}"
        if path == ref or isinstance(cur, Mapping) or _num(cur) is None:
            return ref
        notes.append(f"{ref} → {path}")
        return path

    return _map_refs(arguments, fn), notes


_BARE_REF = re.compile(r"(?<![\w.{$])(s[0-9]{1,2}(?:\.[A-Za-z_]\w*|\[[0-9]+\])+)")
# a {"$ref": "s1...."} object written as text inside a longer expression (observed live:
# ``({$ref: "s1.result.eigen[0].eigenvalue.exact"}) * (...)``)
_EMBED_REF = re.compile(
    r"""\{\s*["']?\$ref["']?\s*:\s*["']?(?:\{\{\s*)?"""
    r"(s[0-9]{1,2}(?:\.[A-Za-z_]\w*|\[[0-9]+\])+)"
    r"""(?:\s*\}\})?["']?\s*\}"""
)


_REF_STRING = re.compile(
    r"""\s*(?:\{\s*["']?\$ref["']?\s*:\s*["']?)?"""
    r"(s[0-9]{1,2}(?:\.[A-Za-z_]\w*|\[[0-9]+\])+)"
    r"""(?:["']?\s*\})?\s*"""
)


def inline_bare_refs(arguments: Any, outputs: Mapping[str, Any]) -> tuple[Any, list[str]]:
    """A reference written as plain text inside an expression (observed live:
    ``"x^2 = s1.result.descriptive.mean"``) becomes the inline form ``{{s1....}}`` when it
    resolves to a number in the real outputs, so :func:`resolve` reads the value from the tool
    output (nothing is guessed; a token that does not resolve is left as it was)."""
    notes: list[str] = []

    def text(v: str) -> str:
        def sub(m: re.Match[str]) -> str:
            ref = m.group(1)
            try:
                found = lookup(outputs, ref)
            except RefError:
                return ref
            if _num(found) is None and _num(_text(found)) is None:
                return ref
            notes.append(f"{ref} (written as text) → {{{{{ref}}}}}")
            return "{{" + ref + "}}"

        def unwrap(m: re.Match[str]) -> str:
            return sub(m) if sub_ok(m.group(1)) else m.group(0)

        v = _EMBED_REF.sub(unwrap, v)
        return _BARE_REF.sub(sub, v)

    def sub_ok(ref: str) -> bool:
        try:
            found = lookup(outputs, ref)
        except RefError:
            return False
        return _num(found) is not None or _num(_text(found)) is not None

    def walk(v: Any) -> Any:
        if isinstance(v, dict):
            if set(v) == {"$ref"}:
                return v
            return {k: walk(x) for k, x in v.items()}
        if isinstance(v, list):
            return [walk(x) for x in v]
        if isinstance(v, str) and (m := _REF_STRING.fullmatch(v)):
            # a whole reference written as a string ('{$ref: "s1.x"}' or just 's1.x'): a real
            # reference, so the value keeps its type (observed live)
            try:
                lookup(outputs, m.group(1))
            except RefError:
                return v
            notes.append(f"{v.strip()} (written as text) → $ref {m.group(1)}")
            return {"$ref": m.group(1)}
        if isinstance(v, str) and _BARE_REF.search(v):
            return text(v)
        return v

    return walk(arguments), notes


def resolve(value: Any, outputs: Mapping[str, Any]) -> Any:
    """Replace every reference in an argument value by the referenced output."""
    if isinstance(value, dict):
        if set(value) == {"$ref"} and isinstance(value["$ref"], str):
            return lookup(outputs, value["$ref"])
        return {k: resolve(v, outputs) for k, v in value.items()}
    if isinstance(value, list):
        return [resolve(v, outputs) for v in value]
    if isinstance(value, str) and _INLINE.search(value):
        whole = _INLINE.fullmatch(value.strip())
        if whole:
            return lookup(outputs, whole.group(1))
        return _INLINE.sub(lambda m: _grouped(_text(lookup(outputs, m.group(1)))), value)
    return value


_COMPOUND = re.compile(r"^-|[-+*/^\s]")


def _grouped(t: str) -> str:
    """Parenthesise a substituted value that is not a single unsigned token.

    Pasted bare into an expression, "-sqrt(5)" before "^2" or "1/2" after "2 /" would change
    the operator precedence and give wrong math that the next tool then reports as computed.
    """
    t = t.strip()
    if t and _COMPOUND.search(t) and not _one_group(t):
        return f"({t})"
    return t


def _one_group(t: str) -> bool:
    """True when the whole text is a single parenthesised group, e.g. "(1/2)" but not "(a)+(b)"."""
    if not (t.startswith("(") and t.endswith(")")):
        return False
    depth = 0
    for i, c in enumerate(t):
        depth += c == "("
        depth -= c == ")"
        if depth == 0 and i < len(t) - 1:
            return False
    return depth == 0


def _text(v: Any) -> str:
    if isinstance(v, str):
        return v
    if isinstance(v, float):
        return f"{v:.6g}"
    if isinstance(v, Mapping):  # result objects: show their value, not their JSON
        for k in ("exact", "value", "numeric", "text"):
            if k in v and not isinstance(v[k], Mapping | list):
                return _text(v[k])
        for k in ("result", "value"):
            if k in v:
                return _text(v[k])
    return json.dumps(v, ensure_ascii=False, default=str)[:200]


def _same_number(a: Any, b: Any) -> bool:
    """Equal numbers up to floating-point rounding (a unit conversion of 9 m² gives
    90000.00000000001 cm², which is 90000): relative 1e-9, nothing looser."""
    x, y = _num(a), _num(b)
    if x is None or y is None:
        return False
    return x == y or abs(x - y) <= 1e-9 * max(abs(x), abs(y))


def _same_text(a: Any, b: Any) -> bool:
    """The same expression in two spellings of the power operator and spacing
    (``3*x^2 - 3`` and ``3*x**2 - 3``); no algebra, so different forms still differ."""
    if not (isinstance(a, str) and isinstance(b, str)):
        return False

    def norm(t: str) -> str:
        # spaces only next to an operator: "x y" (a product) and "1 2" (a list) stay distinct
        t = re.sub(r"\s*([-+*/^=(),])\s*", r"\1", t.replace("**", "^"))
        return re.sub(r"\s+", " ", t.strip())

    return norm(a) == norm(b)


def _value_ref(v: Any) -> str | None:
    if isinstance(v, Mapping) and set(v) == {"$ref"} and isinstance(v["$ref"], str):
        return str(v["$ref"])
    return None


def _is_number(v: Any) -> bool:
    return isinstance(v, int | float) and not isinstance(v, bool) and math.isfinite(v)


def _num(v: Any) -> float | None:
    if _is_number(v):
        return float(v)
    if isinstance(v, str):
        try:
            f = float(v)
        except ValueError:
            return None
        return f if math.isfinite(f) else None
    if isinstance(v, Mapping):  # {value: x, unit: ...} and similar result shapes
        for k in ("value", "numeric", "approx", "decimal", "exact", "result"):
            if k in v:
                n = _num(v[k])
                if n is not None:
                    return n
    return None


@dataclass(frozen=True)
class CheckResult:
    step: str
    path: str
    op: str
    passed: bool
    detail: str


def run_check(c: PlanCheck, outputs: Mapping[str, Any]) -> CheckResult:
    def res(ok: bool, detail: str) -> CheckResult:
        return CheckResult(c.step, c.path, c.op, ok, detail[:300])

    try:
        got = lookup(outputs, f"{c.step}.{c.path}")
        vref = _value_ref(c.value)
        expected = lookup(outputs, vref) if vref is not None else c.value
    except RefError as exc:
        return res(False, str(exc))
    if c.op == "exists":
        return res(got is not None, f"value {_text(got)}")
    if c.op == "nonempty":
        return res(bool(got), f"value {_text(got)}")
    if c.op == "equals":
        same = got == expected or _same_number(got, expected) or _same_text(got, expected)
        if (
            not same
            and isinstance(got, Mapping | list)
            and not isinstance(expected, Mapping | list)
        ):
            # a scalar expected against a whole object: the path stops too early
            return res(False, f"value {_text(got)} is an object, not a single value")
        return res(bool(same), f"{_text(got)} vs expected {_text(expected)}")
    x = _num(got)
    if x is None:
        return res(False, f"value {_text(got)} is not a number")
    ev = _num(expected)
    if ev is None:
        return res(False, f"expected value {_text(expected)} is not a number")
    v = ev
    if c.absolute:
        x, v = abs(x), abs(v)
    if c.op == "approx":
        tol = c.tolerance if c.tolerance is not None else max(1e-9, 1e-6 * abs(v))
        note = ""
        if v != 0 and tol > MAX_REL_TOLERANCE * abs(v):
            # a tolerance wider than the claim makes the check meaningless: cap it, say so
            tol, note = MAX_REL_TOLERANCE * abs(v), " (tolerance capped at 5%)"
        return res(abs(x - v) <= tol, f"{x:.6g} vs {v:.6g} ± {tol:.3g}{note}")
    if c.op == "gt":
        return res(x > v, f"{x:.6g} > {v:.6g}")
    if c.op == "lt":
        return res(x < v, f"{x:.6g} < {v:.6g}")
    upper = float(c.upper) if c.upper is not None else v
    return res(v <= x <= upper, f"{v:.6g} <= {x:.6g} <= {upper:.6g}")


def tool_verification(output: Mapping[str, Any]) -> str | None:
    """The verification status a tool reported for its own result, if any."""
    ver = output.get("verification")
    if isinstance(ver, Mapping) and isinstance(ver.get("status"), str):
        return str(ver["status"])
    if isinstance(ver, str):
        return ver
    if isinstance(output.get("verdict"), str):
        return str(output["verdict"])
    return None


FAILED_VERIFICATION = frozenset({"failed", "refuted", "invalid", "unverified"})


def fill(template: str, outputs: Mapping[str, Any]) -> str:
    """Fill ``{s1.path}`` placeholders from outputs; unresolved ones are marked, not invented."""

    def sub(m: re.Match[str]) -> str:
        try:
            return _text(lookup(outputs, m.group(1)))
        except RefError:
            return "[n/a]"

    return re.sub(r"\{(s[0-9]{1,2}\.[^{}]+?)\}", sub, template)


def unresolved(template: str, outputs: Mapping[str, Any]) -> list[CheckResult]:
    """Answer placeholders that do not resolve, as failed checks: an answer that would show
    ``[n/a]`` in place of a value is not a verified answer."""
    out: list[CheckResult] = []
    for m in re.finditer(r"\{(s[0-9]{1,2}\.[^{}]+?)\}", template):
        ref = m.group(1)
        try:
            lookup(outputs, ref)
        except RefError as exc:
            step, _, path = ref.partition(".")
            out.append(CheckResult(step, path, "answer", False, f"answer {exc}"[:300]))
    return out


# fields that describe a result rather than state it ("found with count 3" is not an answer)
_META_KEYS = frozenset(
    {"count", "status", "classification", "variables", "degree", "complete", "operation",
     "computation_id", "shape_a", "shape_b", "units", "method", "multiplicities", "domain"}
)  # fmt: skip


def _arg_numbers(value: Any) -> list[str]:
    if isinstance(value, bool):
        return []
    if isinstance(value, int | float):
        return [f"{value:g}"]
    if isinstance(value, str) and re.fullmatch(r"\s*-?\d+(?:\.\d+)?\s*", value):
        return [f"{float(value):g}"]
    if isinstance(value, Mapping):
        return [n for v in value.values() for n in _arg_numbers(v)]
    if isinstance(value, list | tuple):
        return [n for v in value for n in _arg_numbers(v)]
    return []


def unstated_settings(plan: ToolPlan, answer: str | None = None) -> list[CheckResult]:
    """Device commands that set a number (a setpoint, a level) whose answer never states it
    (observed live: "the thermostat was set and its status is verified" for a 20 degree
    setpoint was reported verified). The number must appear in ``answer`` (the filled answer,
    where a placeholder already resolved to a tool's value); without it, in the template's
    literal text."""
    out: list[CheckResult] = []
    tpl = plan.answer_template
    for s in plan.steps:
        if s.tool_id != "home.command":
            continue
        # 0 and 1 are skipped: they are usually flags or indices, not a value to report
        nums = [n for n in _arg_numbers(s.arguments) if n not in ("0", "1")]
        if not nums:
            continue
        text = answer if answer is not None else re.sub(r"\{[^{}]*\}", " ", tpl)
        if any(re.search(rf"(?<![\d.]){re.escape(n)}(?![\d])", text) for n in nums):
            continue
        out.append(
            CheckResult(
                s.id,
                "answer",
                "answer",
                False,
                f"answer states no result of {s.id} ({s.tool_id}): state the value it set "
                f"({', '.join(nums[:3])}) in the answer",
            )
        )
    return out


# steps whose result is itself an answer even when a later step uses it: the solutions of an
# equation (observed live, D2 acceptance runs 1 and 4b: "evaluating f at the critical points
# gives 2 and -2" was verified without stating the critical points x = ±1)
ALWAYS_STATED = frozenset({"math.solve"})


def uncovered(plan: ToolPlan) -> list[CheckResult]:
    """Final compute steps whose result the answer never states, as failed checks (observed
    live: "the real roots are found with count 3" was reported verified). A final step is a
    compute step no other compute step uses, or any compute step of a tool in ALWAYS_STATED
    (an equation's solutions are the answer even when a later step uses them); lookups,
    device steps and verify-role steps are exempt (their records or verification are the
    result). Placeholders on meta fields do not count."""
    # an empty template states nothing: every final compute step is then uncovered (a plan of
    # device commands or lookups only may have none; their records are the result)
    placed: dict[str, list[str]] = {}
    for m in re.finditer(r"\{(s[0-9]{1,2})\.([^{}]+?)\}", plan.answer_template):
        last = re.split(r"[.\[]", m.group(2).replace("]", ""))
        keys = [k for k in last if k and not k.isdigit()]
        placed.setdefault(m.group(1), []).append(keys[-1] if keys else "")
    used: set[str] = set()
    for s in plan.steps:
        if s.role == "compute":
            used.update(s.depends_on)
            used.update(r.partition(".")[0] for r in refs(s.arguments))
    out: list[CheckResult] = []
    for s in plan.steps:
        if s.role != "compute" or s.tool_id in LOOKUP_TOOLS:
            continue
        if s.id in used and s.tool_id not in ALWAYS_STATED:
            continue
        if s.tool_id.startswith("home."):
            continue
        keys = placed.get(s.id, [])
        if any(k not in _META_KEYS for k in keys):
            continue
        only = (
            f", only {sorted(set(keys))}"
            if keys
            else ""
            if plan.answer_template
            else " (the plan has no answer_template)"
        )
        out.append(
            CheckResult(
                s.id,
                "answer",
                "answer",
                False,
                f"answer states no result of {s.id} ({s.tool_id}){only}: add a placeholder for "
                "the value it computed",
            )
        )
    if not plan.answer_template.strip() and not out and plan.steps:
        # lookups or device steps only: the answer must still say something to the owner
        final_id = plan.steps[-1].id
        out.append(
            CheckResult(
                final_id,
                "answer",
                "answer",
                False,
                f"answer states no result of {final_id} (the plan has no answer_template): write "
                "an answer that states what was found or done",
            )
        )
    return out


def skeleton(
    value: Any, path: str = "", *, depth: int = 0, out: list[str] | None = None
) -> list[str]:
    """Leaf paths of a real output with sample values (first two list items, bounded), so a
    model can write references and checks against the actual shape."""
    out = [] if out is None else out
    if len(out) >= 160 or depth > 7:
        return out
    if isinstance(value, Mapping):
        for k, v in list(value.items())[:40]:
            skeleton(v, f"{path}.{k}" if path else str(k), depth=depth + 1, out=out)
    elif isinstance(value, list):
        if not value:
            out.append(f"{path} = [] (empty)")
        for i, v in enumerate(value[:2]):
            skeleton(v, f"{path}[{i}]", depth=depth + 1, out=out)
        if len(value) > 2:
            out.append(f"{path} has {len(value)} items")
    else:
        out.append(f"{path} = {_text(value)[:60]}")
    return out


def engine_of(tool_id: str) -> str:
    return ENGINE_OF.get(tool_id.split(".", 1)[0], tool_id.split(".", 1)[0])
