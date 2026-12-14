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
from typing import Any

from vector.missions.schema import Check, Epistemic


@dataclass(frozen=True)
class OutputContract:
    outputs: dict[str, str]  # path (may contain {i}/{name} placeholders) -> meaning
    settings: frozenset[str] = frozenset()  # argument keys that are execution settings
    checks: tuple[Check, ...] = ()
    epistemic: Epistemic = "structured"
    user_only: bool = False  # only the user may run it (an agent is refused by the engine)
    note: str = ""
    example: dict[str, Any] = field(default_factory=dict)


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
        note='Arguments: {"scene_id": {"$ref": "S1.scene_id"}}.',
    ),
    "science.evaluate_model": OutputContract(
        outputs={
            "result.cases.0.values.{name}": "value of the definition called {name}",
            "verification.status": "'numerically_verified' when an independent method agreed",
        },
        checks=(_c("no_failures", "every definition evaluated", "result.failed", "eq", 0),),
        epistemic="calculated",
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
    ),
}

# argument keys that are execution settings for any tool (never physical values)
COMMON_SETTINGS = frozenset({"max_results", "limit", "steps", "duration_s", "timeout_s", "seed"})


def settings_for(tool_id: str) -> frozenset[str]:
    c = CONTRACTS.get(tool_id)
    return COMMON_SETTINGS | (c.settings if c else frozenset())
