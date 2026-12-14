"""Structured contracts of the tools a mission can bind.

A contract says what a tool's output means to a planner: the paths that other steps or
cross-checks may read, which arguments are execution settings rather than physical values, the
acceptance checks every use of the tool gets regardless of the plan, and what kind of knowledge
the result is. Contracts describe interfaces; they are not mission templates and they never
decide what a mission does.

Tools without a contract can still be planned; their outputs are then described only by the
top-level fields of the tool's own output schema, and they get no default checks.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from vector.missions.schema import Check, Epistemic


@dataclass(frozen=True)
class Slot:
    """One input of a tool that the deterministic binder fills.

    The model only says WHICH stated value (or which earlier step) feeds a slot; the binder
    writes the argument, checks the unit and never converts or invents a number."""

    name: str
    kind: Literal["value", "values", "ref", "text"]
    target: str  # argument path, dot-separated ("request.module_mm")
    units: frozenset[str] = frozenset()  # accepted normalised units; empty = any
    required: bool = True
    ref_tool: str = ""  # kind "ref": the tool whose output is read
    ref_output: str = ""  # kind "ref": that tool's output path
    integer: bool = False
    help: str = ""
    unit_target: str = ""  # kind "value": also write the stated value's own unit here


@dataclass(frozen=True)
class Quantity:
    """A measured output a cross-check can compare with a formula, by name.

    ``path`` may hold one index placeholder ``{index}``; ``base`` is what a user's 1-based number
    (shaft 2, pair 1) is shifted by to reach the path's index; ``default`` picks the index when
    the plan names none ("last": the output shaft, "first": the first gear pair)."""

    path: str
    unit: str
    description: str
    base: int = 0
    default: Literal["first", "last"] = "first"


@dataclass(frozen=True)
class OutputContract:
    outputs: dict[str, str]  # path (may contain {i}/{name} placeholders) -> meaning
    settings: frozenset[str] = frozenset()  # argument keys that are execution settings
    checks: tuple[Check, ...] = ()
    epistemic: Epistemic = "structured"
    user_only: bool = False  # only the user may run it (an agent is refused by the engine)
    note: str = ""
    example: dict[str, Any] = field(default_factory=dict)
    slots: tuple[Slot, ...] = ()  # inputs the binder fills from stated values / earlier steps
    units: dict[str, str] = field(default_factory=dict)  # output path pattern -> unit
    formulas: bool = False  # takes model-written formulas over stated values (no numbers)
    fixed: dict[str, Any] = field(default_factory=dict)  # constant non-physical arguments
    summary: str = ""  # what the tool does, for planners (overrides the registry's first sentence)
    convention: str = ""  # sign or unit conventions of the outputs, shown on bindable cards
    quantities: dict[str, Quantity] = field(default_factory=dict)  # checkable, by name

    @property
    def bindable(self) -> bool:
        return bool(self.slots) or self.formulas


def _c(cid: str, desc: str, path: str, op: str, value: Any = None) -> Check:
    return Check.model_validate(
        {"id": cid, "description": desc, "path": path, "op": op, "value": value}
    )


CONTRACTS: dict[str, OutputContract] = {
    "reality.create": OutputContract(
        outputs={
            "scene_id": "id of the created scene (pass it to reality.simulate)",
            "data.analyses.{i}.centre_distance_m": "centre distance of gear pair i+1 in METRES",
            "data.analyses.{i}.contact_ratio": "transverse contact ratio of pair i+1",
            "data.analyses.{i}.meshed": "true when pair i+1 meshes at its centre distance",
        },
        checks=(
            _c("scene", "a scene was created", "scene_id", "exists"),
            _c("meshed", "every gear pair meshes", "data.analyses.*.meshed", "eq", True),
            _c(
                "no_interference",
                "no tooth interference in the sampled positions",
                "data.analyses.*.interference_positions",
                "eq",
                0,
            ),
        ),
        epistemic="computed_by_solver",
        user_only=True,
        summary="Reality Engine: build a 3D spur-gear assembly (a gear train) from stated tooth "
        "counts, module and driver speed; reports centre distances, contact ratio and meshing.",
        slots=(
            Slot(
                "teeth",
                "values",
                "request.teeth",
                frozenset({"count"}),
                integer=True,
                help="tooth counts in train order, driver first",
            ),
            Slot("module_mm", "value", "request.module_mm", frozenset({"mm"})),
            Slot("driver_rpm", "value", "request.driver_rpm", frozenset({"rpm"}), required=False),
            Slot(
                "centre_distance_mm",
                "value",
                "request.centre_distance_mm",
                frozenset({"mm"}),
                required=False,
                help="only when the user stated one",
            ),
        ),
        quantities={
            "centre_distance": Quantity(
                "data.analyses.{index}.centre_distance_m",
                "m",
                "centre distance of a gear pair (number: pair, default the first)",
                base=-1,
            ),
            "contact_ratio": Quantity(
                "data.analyses.{index}.contact_ratio",
                "1",
                "contact ratio of a gear pair (number: pair, default the first)",
                base=-1,
            ),
        },
        units={
            "data.analyses.{i}.centre_distance_m": "m",
            "data.analyses.{i}.contact_ratio": "1",
        },
        note="Runs with the user's authority: every value must be one the user stated. "
        'Arguments: {"request": {"teeth": [z1, z2, ...], "module_mm": m, '
        '"driver_rpm": n}}.',
    ),
    "reality.simulate": OutputContract(
        outputs={
            "data.ok": "true when the solver ran",
            "data.solver.status": "'implemented' for a real solver",
            "data.outputs.joint_speeds_rpm.j_shaft_{n}": "speed of shaft n (1 = driver) in rpm; "
            "the sign gives the direction",
        },
        settings=frozenset({"duration_s", "steps", "solver"}),
        checks=(
            _c("solver_ok", "the solver reports success", "data.ok", "eq", True),
            _c(
                "implemented",
                "the solver is implemented, not a placeholder",
                "data.solver.status",
                "eq",
                "implemented",
            ),
        ),
        epistemic="computed_by_solver",
        slots=(
            Slot(
                "scene",
                "ref",
                "scene_id",
                ref_tool="reality.create",
                ref_output="scene_id",
                help="the step that created the scene",
            ),
        ),
        units={"data.outputs.joint_speeds_rpm.j_shaft_{n}": "rpm"},
        quantities={
            "shaft_speed": Quantity(
                "data.outputs.joint_speeds_rpm.j_shaft_{index}",
                "rpm",
                "signed speed of a shaft (number: shaft, 1 = driver; default the output shaft)",
                default="last",
            ),
        },
        convention="speeds are signed: each external mesh reverses the direction, so shaft 2 "
        "of a gear pair turns at a negative speed when the driver's is positive",
        note='Arguments: {"scene_id": {"$ref": "S1.scene_id"}}. Speeds are signed: each '
        "external mesh reverses the direction, so shaft 2 of a pair turns negative.",
    ),
    "science.evaluate_model": OutputContract(
        outputs={
            "result.cases.0.values.{name}": "value of the definition called {name}",
            "verification.status": "'numerically_verified' when an independent method agreed",
        },
        checks=(_c("no_failures", "every definition evaluated", "result.failed", "eq", 0),),
        epistemic="calculated",
        formulas=True,
        summary="Evaluate named formulas over stated values: an independent calculation to "
        "check another tool's result.",
        note='Arguments: {"definitions": [{"name": "ratio", "expression": '
        '"z1/z2"}], "cases": [{"id": "c1", "values": {"z1": 20}}]}. '
        "Expressions use + - * / ^ and parentheses over the case values and earlier names.",
    ),
    "web.search_scholarly": OutputContract(
        outputs={"results": "list of retrieved works", "provider": "the provider used"},
        settings=frozenset({"max_results", "provider"}),
        checks=(_c("retrieved", "at least one work was retrieved", "results", "len_gte", 1),),
        epistemic="retrieved",
        note='Arguments: {"query": "...", "provider": "openalex", '
        '"max_results": 5}. Network access: Guardian asks the user first.',
    ),
    "science.unit_convert": OutputContract(
        outputs={"result": "the converted quantity"},
        epistemic="calculated",
        summary="Convert one stated value from its stated unit to another unit.",
        slots=(
            Slot(
                "value",
                "value",
                "value",
                unit_target="from_unit",
                help="its stated unit is the unit converted from",
            ),
            Slot("to_unit", "text", "to_unit", help="the unit to convert to, e.g. m"),
        ),
    ),
}

# What each capability area does, for planners. Accurate descriptions of the tools, including
# what they need first; not mission recipes. Areas without an entry are described from their
# tools' own descriptions.
AREAS: dict[str, str] = {
    "reality": "Reality Engine: 3D assemblies of spur-gear trains built from stated tooth counts "
    "and module, kinematic simulation (shaft speeds and directions), meshing and interference "
    "checks.",
    "science": "Calculations: evaluate formulas over stated values, units, numerical methods, "
    "ODE simulation, statistics.",
    "design": "Parametric design studies that start from an existing concept architecture "
    "(needs a concept first): configurations, trade-offs, sensitivity.",
    "geometry": "Geometry models drawn from an existing parametric design (needs a design "
    "first); glTF export.",
    "concepts": "Early concept assessment: principles, conflicts, architectures for a new idea.",
    "web": "Fetch web pages and search scholarly literature: papers, articles, recent research "
    "(network; asks the user first).",
}

# argument keys that are execution settings for any tool (never physical values)
COMMON_SETTINGS = frozenset({"max_results", "limit", "steps", "duration_s", "timeout_s", "seed"})


def settings_for(tool_id: str) -> frozenset[str]:
    c = CONTRACTS.get(tool_id)
    return COMMON_SETTINGS | (c.settings if c else frozenset())
