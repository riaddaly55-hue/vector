"""Mission document (``mission.v0``): an objective compiled into bound, verifiable steps.

A mission is the unit of coordinated execution. Each step binds one task to one registered tool
with concrete arguments, names the specialist agent that owns it (Guardian decides the call as
that agent), lists the steps it depends on, and carries acceptance checks evaluated against the
tool's real output. Cross-checks compare outputs of different engines with each other.

The mission stores references to tool executions, never copies of their outputs: the tool
service's execution records (Guardian decision, arguments digest, output, provenance) are the
single source of truth, and the mission's report cites them by execution id.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

SCHEMA: Literal["mission.v0"] = "mission.v0"
MAX_STEPS = 20

StepStatus = Literal[
    "pending",  # waiting for its dependencies
    "running",
    "awaiting_approval",  # Guardian asked the user; the mission pauses here
    "completed",  # the tool completed and every acceptance check passed
    "check_failed",  # the tool completed, but an acceptance check failed
    "refused",  # Guardian or the tool service refused the call (or the user denied it)
    "failed",  # the tool ran and failed, or an argument reference could not be resolved
    "skipped",  # a dependency did not complete
    "cancelled",
]
MissionStatus = Literal[
    "draft",
    "running",
    "awaiting_approval",
    "completed",  # every step completed, every check and cross-check passed
    "completed_with_issues",  # it ran to the end, but something failed, was refused or skipped
    "failed",  # a required step failed: the objective was not achieved
    "cancelled",
    "interrupted",  # the gateway stopped mid-run; waits for the owner to resume or cancel it
]
TERMINAL_STEP = frozenset(
    {"completed", "check_failed", "refused", "failed", "skipped", "cancelled"}
)
TERMINAL_MISSION = frozenset({"completed", "completed_with_issues", "failed", "cancelled"})

# What kind of knowledge a step produces (supplement §37). It labels the step's contribution in
# the report; it does not make the output any more or less true.
Epistemic = Literal[
    "computed_by_solver",  # a registered solver's result under its stated assumptions
    "calculated",  # an independent mathematical calculation
    "retrieved",  # retrieved from an external source (untrusted content)
    "structured",  # a structured representation built from the user's statements
    "assessed",  # a rule-based assessment or classification
    "generated",  # generated candidates or plans (proposals, not findings)
]

CheckOp = Literal["exists", "eq", "ne", "gte", "lte", "approx", "len_gte", "truthy"]


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Check(_M):
    """An acceptance check on a step's tool output. ``path`` is dotted into the output;
    ``*`` maps over a list and the check must hold for every element."""

    id: str = Field(min_length=1, max_length=40)
    description: str = Field(min_length=1, max_length=300)
    path: str = Field(min_length=1, max_length=200)
    op: CheckOp
    value: Any = None
    rel_tol: float = Field(default=1e-9, ge=0, le=1)


class CheckResult(_M):
    id: str
    description: str
    status: Literal["passed", "failed", "not_evaluable"]
    observed: Any = None
    expected: Any = None
    detail: str = ""


class CrossCheck(_M):
    """Compare a value produced by one step with a value produced by another (for example a
    solver's output speed with an independent calculation). Both sides are references
    ``S<n>.<path>`` into tool outputs; ``scale`` multiplies the left side (unit conversion)."""

    id: str = Field(min_length=1, max_length=40)
    description: str = Field(min_length=1, max_length=300)
    left: str = Field(min_length=3, max_length=200)
    right: str = Field(min_length=3, max_length=200)
    scale: float = 1.0
    rel_tol: float = Field(default=1e-9, ge=0, le=1)
    abs_tol: float = Field(default=0.0, ge=0)
    # the agent accountable for the comparison (it is evaluated by deterministic rules; the
    # owner is who answers for it in the per-agent record)
    owner: str = Field(default="verification", min_length=1, max_length=40)


class Handoff(_M):
    """One value passed from a producing step to a consuming step (a resolved ``$ref``).
    Recorded when the consumer starts; validated before the consumer's tool is called."""

    from_step: str
    from_agent: str
    to_step: str
    to_agent: str
    ref: str
    kind: Literal["number", "text", "list", "object", "bool", "null"]
    preview: str = Field(default="", max_length=160)
    size: int = 0  # list length or text length
    status: Literal["valid", "invalid"]
    detail: str = ""
    at: datetime | None = None


class GateResult(_M):
    """A verification gate: a cross-check evaluated mid-mission, before the steps that need
    it may run. The same comparison is evaluated again at the end with every output."""

    id: str
    owner: str
    status: Literal["passed", "failed", "not_evaluable"]
    observed: Any = None
    expected: Any = None
    detail: str = ""
    blocks: list[str] = Field(default_factory=list)  # step ids waiting on this gate
    at: datetime | None = None


class Decision(_M):
    verdict: str = ""
    rule: str = ""
    reason: str = ""
    effective_risk: int | None = None


class Step(_M):
    id: str = Field(pattern=r"^S[0-9]{1,2}$")
    title: str = Field(min_length=1, max_length=160)
    purpose: str = Field(default="", max_length=600)
    owner: str = Field(min_length=1, max_length=40)  # agent id; Guardian actor is agent:<owner>
    tool_id: str = Field(min_length=1, max_length=64)
    arguments: dict[str, Any] = Field(default_factory=dict)
    depends_on: list[str] = Field(default_factory=list, max_length=MAX_STEPS)
    checks: list[Check] = Field(default_factory=list, max_length=20)
    epistemic: Epistemic
    required: bool = True  # a failed required step means the objective was not achieved
    # verification gates: ids of cross-checks that must pass before this step may run. Their
    # steps must be ancestors of this step; a failed gate skips it (and its dependants).
    gates: list[str] = Field(default_factory=list, max_length=10)
    # runtime
    status: StepStatus = "pending"
    execution_id: str | None = None
    approval_id: str | None = None
    decision: Decision = Field(default_factory=Decision)
    resolved_arguments_digest: str | None = None
    attempts: int = 0  # tool submissions made (retries of transient failures included)
    summary: str = ""
    artifacts: dict[str, str] = Field(default_factory=dict)  # ids the step created (scene_id...)
    check_results: list[CheckResult] = Field(default_factory=list)
    error: dict[str, Any] = Field(default_factory=dict)
    started_at: datetime | None = None
    finished_at: datetime | None = None
    duration_ms: float | None = None


class Mission(_M):
    schema_version: Literal["mission.v0"] = SCHEMA
    id: str
    title: str = Field(min_length=1, max_length=200)
    objective: str = Field(min_length=1, max_length=4000)  # the user's text, byte for byte
    template: str
    interpretation: dict[str, Any] = Field(default_factory=dict)  # what was read, with sources
    assumptions: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    steps: list[Step] = Field(min_length=1, max_length=MAX_STEPS)
    cross_checks: list[CrossCheck] = Field(default_factory=list, max_length=20)
    created_by: str = "user:owner"
    # "template": compiled by a deterministic template; "dynamic": planned by a model through the
    # Router and validated before it may run (dynamic.py)
    origin: Literal["template", "dynamic"] = "template"
    # every user value the plan uses, each with the source text it was read from
    values: list[dict[str, Any]] = Field(default_factory=list, max_length=60)
    # how the plan was made: model calls (provider, model, latency, tokens), attempts, errors
    planning: dict[str, Any] = Field(default_factory=dict)
    # memories offered to the planner (id, text, why); values may cite them as their source
    memory_used: list[dict[str, Any]] = Field(default_factory=list, max_length=12)
    # the Coordinator's consolidated outcome and its grounding check
    outcome: dict[str, Any] = Field(default_factory=dict)
    status: MissionStatus = "draft"
    cross_check_results: list[CheckResult] = Field(default_factory=list)
    # collaboration trace: every value handed from one agent's step to another's, and every
    # verification gate evaluated mid-mission
    handoffs: list[Handoff] = Field(default_factory=list, max_length=400)
    gate_results: list[GateResult] = Field(default_factory=list, max_length=40)
    verification: dict[str, Any] = Field(default_factory=dict)
    report: str = ""
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None

    def step(self, step_id: str) -> Step:
        for s in self.steps:
            if s.id == step_id:
                return s
        raise KeyError(step_id)

    def definition_digest(self) -> str:
        """SHA-256 over what the user approves when starting the mission: the objective and
        every step's binding (tool, owner, arguments, dependencies, checks)."""
        steps = []
        for s in self.steps:
            d = s.model_dump(
                mode="json",
                include={"id", "owner", "tool_id", "arguments", "depends_on", "checks"},
            )
            if s.gates:  # bound only when used, so earlier missions keep their digest
                d["gates"] = list(s.gates)
            steps.append(d)
        cross = []
        for c in self.cross_checks:
            d = c.model_dump(mode="json", exclude={"owner"})
            if c.owner != "verification":
                d["owner"] = c.owner
            cross.append(d)
        body: dict[str, Any] = {
            "objective": self.objective,
            "template": self.template,
            "steps": steps,
            "cross_checks": cross,
        }
        if self.values:  # dynamic missions also bind the values and where each came from
            body["values"] = self.values
        raw = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(raw.encode()).hexdigest()


class MissionError(Exception):
    def __init__(self, code: str, message: str, *, status: int = 422, **detail: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.detail = detail

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, **self.detail}
