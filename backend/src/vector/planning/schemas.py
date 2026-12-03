"""Versioned plan records (``plan.v0``).

A plan describes work; it never performs it and never grants anything. Permission levels are
copied from Guardian's capability catalogue (injected), never taken from a model or a user
edit, and plan approval is not an authorisation: Guardian still decides every action when an
executor (a later milestone) asks.

Unknown values stay unknown: there is no duration or cost estimate without supporting data.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

SCHEMA = "plan.v0"

Level = Literal["low", "medium", "high"]
Permission = Literal["R0", "R1", "R2", "R3", "R4", "R5"]
Origin = Literal["rules_template", "model", "user", "reasoning"]
TaskStatus = Literal["proposed", "blocked"]
PlanStatus = Literal[
    "reviewable",  # valid; may be approved
    "needs_information",  # valid structure, but open information requests block approval
    "invalid",  # failed validation; cannot be approved
    "approved",  # this exact version + hash was approved by the user
    "rejected",
    "revision_requested",
]
StrategyStatus = Literal["implemented", "partial", "planned"]


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Statement(_M):
    text: str
    basis: Literal[
        "user_statement", "supplied_context", "rule_derived", "model_inference", "user_answer"
    ]


class ConstraintRef(_M):
    id: str
    text: str
    kind: str
    hard: bool = True


class InformationRequest(_M):
    """Something the planner needs from the user. Open requests block approval."""

    id: str
    question: str
    reason: str
    blocks: list[str] = Field(default_factory=list)  # task ids that cannot proceed without it
    answer: str | None = None


class CapabilityNeed(_M):
    kind: Literal["model_role", "tool"]
    name: str
    available: bool
    detail: str
    permission: Permission | None = None  # tools only, from Guardian's catalogue


class Resource(_M):
    name: str
    kind: Literal["data", "tool", "model", "human", "compute", "information", "other"]
    available: Literal["yes", "no", "unknown"]
    note: str = ""


class RiskItem(_M):
    id: str
    description: str
    severity: Level
    tasks: list[str] = Field(default_factory=list)
    mitigation: str = ""
    basis: Literal["rule_derived", "model_inference", "user_statement"] = "rule_derived"


class ApprovalRequirement(_M):
    scope: str  # "plan" or a task id
    level: Permission | None
    reason: str


class Estimate(_M):
    """Kept explicitly unknown unless supported by data (none exists in this milestone)."""

    duration: str = "unknown"
    cost: str = "unknown"
    basis: str = "no execution history or pricing data is available to estimate from"


class TaskNode(_M):
    id: str = Field(pattern=r"^T[0-9]{1,3}$")
    title: str = Field(min_length=1, max_length=300)
    description: str = Field(default="", max_length=4000)
    objective: str = Field(min_length=1, max_length=1000)
    rationale: str = Field(default="", max_length=1000)  # why this task exists
    contributes_to: str = Field(default="objective", max_length=200)
    inputs: list[str] = Field(default_factory=list, max_length=30)
    outputs: list[str] = Field(default_factory=list, max_length=30)
    depends_on: list[str] = Field(default_factory=list, max_length=30)
    required_tools: list[str] = Field(default_factory=list, max_length=20)
    required_model_capabilities: list[str] = Field(default_factory=list, max_length=10)
    permission_level: Permission = "R0"  # computed from Guardian's catalogue
    risk: Level = "low"
    acceptance_criteria: list[str] = Field(default_factory=list, max_length=20)
    verification: list[str] = Field(default_factory=list, max_length=20)
    failure_conditions: list[str] = Field(default_factory=list, max_length=20)
    priority: int = 0  # position in the user's preferred order (dependencies still rule)
    status: TaskStatus = "proposed"
    blocked_by: list[str] = Field(default_factory=list)
    origin: Origin = "rules_template"


class GraphAnalysis(_M):
    order: list[str] = Field(default_factory=list)
    levels: list[list[str]] = Field(default_factory=list)  # dependency depth groups
    parallel_groups: list[list[str]] = Field(default_factory=list)
    critical_path: list[str] = Field(default_factory=list)
    critical_basis: str = "longest dependency chain by task count (durations are unknown)"
    bottlenecks: list[str] = Field(default_factory=list)  # tasks many others wait on
    blocked: list[str] = Field(default_factory=list)


class Issue(_M):
    code: str
    severity: Literal["error", "warning"]
    message: str
    task: str | None = None


class Validation(_M):
    valid: bool
    issues: list[Issue] = Field(default_factory=list)


class Plan(_M):
    schema_version: str = SCHEMA
    original_objective: str  # the user's text, unchanged
    interpreted_objective: str
    expected_outcome: str
    scope_in: list[str] = Field(default_factory=list)
    scope_out: list[str] = Field(default_factory=list)
    assumptions: list[Statement] = Field(default_factory=list)
    known: list[Statement] = Field(default_factory=list)
    constraints: list[ConstraintRef] = Field(default_factory=list)
    contradictions: list[str] = Field(default_factory=list)
    information_requests: list[InformationRequest] = Field(default_factory=list)
    required_capabilities: list[CapabilityNeed] = Field(default_factory=list)
    required_resources: list[Resource] = Field(default_factory=list)
    tasks: list[TaskNode] = Field(default_factory=list)
    risks: list[RiskItem] = Field(default_factory=list)
    approval_requirements: list[ApprovalRequirement] = Field(default_factory=list)
    validation_criteria: list[str] = Field(default_factory=list)
    estimates: Estimate = Field(default_factory=Estimate)
    strategy: dict[str, Any] = Field(default_factory=dict)
    reasoning: dict[str, Any] = Field(default_factory=dict)  # what was used from reasoning
    generated_by: dict[str, Any] = Field(default_factory=dict)
    limitations: list[str] = Field(default_factory=list)
    graph: GraphAnalysis = Field(default_factory=GraphAnalysis)
    authorizes_execution: Literal[False] = False

    def material(self) -> dict[str, Any]:
        """The content an approval covers. Analysis output is derived, so it is excluded."""
        return self.model_dump(mode="json", exclude={"graph", "generated_by"})

    def digest(self) -> str:
        blob = json.dumps(
            self.material(), sort_keys=True, ensure_ascii=False, separators=(",", ":")
        )
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()


# ---- user edits ---------------------------------------------------------------------------


class EditTask(_M):
    op: Literal["edit_task"]
    task: str
    title: str | None = Field(default=None, min_length=1, max_length=300)
    description: str | None = Field(default=None, max_length=4000)
    objective: str | None = Field(default=None, min_length=1, max_length=1000)
    acceptance_criteria: list[str] | None = None
    verification: list[str] | None = None
    failure_conditions: list[str] | None = None
    inputs: list[str] | None = None
    outputs: list[str] | None = None


class AddTask(_M):
    op: Literal["add_task"]
    title: str = Field(min_length=1, max_length=300)
    objective: str = Field(min_length=1, max_length=1000)
    description: str = Field(default="", max_length=4000)
    rationale: str = Field(default="added by the user", max_length=1000)
    contributes_to: Literal["objective", "outcome"] = "objective"
    required_by: list[str] = Field(default_factory=list)  # tasks that will depend on it
    outputs: list[str] = Field(default_factory=list)
    inputs: list[str] = Field(default_factory=list)
    depends_on: list[str] = Field(default_factory=list)
    required_tools: list[str] = Field(default_factory=list)
    required_model_capabilities: list[str] = Field(default_factory=list)
    acceptance_criteria: list[str] = Field(default_factory=list)
    verification: list[str] = Field(default_factory=list)
    failure_conditions: list[str] = Field(default_factory=list)


class RemoveTask(_M):
    op: Literal["remove_task"]
    task: str


class Reorder(_M):
    op: Literal["reorder"]
    order: list[str]


class SetDependencies(_M):
    op: Literal["set_dependencies"]
    task: str
    depends_on: list[str]


class AnswerInformation(_M):
    op: Literal["answer_information"]
    request: str
    answer: str = Field(min_length=1, max_length=4000)


Edit = EditTask | AddTask | RemoveTask | Reorder | SetDependencies | AnswerInformation
