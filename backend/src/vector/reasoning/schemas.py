"""Structured, inspectable reasoning records (``reasoning.v0``).

Every item says where it came from (``basis``) so a reader can tell what the user stated,
what the rules derived, and what a model proposed. Hypotheses always carry
``status="hypothesis"``: nothing in this schema can mark one as established.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

SCHEMA = "reasoning.v0"

ProblemClass = Literal[
    "decision",
    "comparison",
    "causal",
    "mathematical",
    "scientific_hypothesis",
    "design_constraint",
    "explanation",
    "planning",
    "general_analysis",
]
Basis = Literal[
    "user_statement",  # quoted from the user's request
    "supplied_context",  # quoted from context the user supplied
    "rule_derived",  # derived deterministically from the text
    "model_inference",  # proposed by a model, not checked against a source
    "model_claim_unverified",  # a model said it was given; no matching quote was found
]
Level = Literal["low", "medium", "high"]
StageStatus = Literal["completed", "skipped", "not_run", "failed"]
Method = Literal["deterministic_rules", "model", "model_checked_by_rules"]
ReasoningStatus = Literal["running", "completed", "partial", "failed", "cancelled", "interrupted"]
StrategyStatus = Literal["implemented", "partial", "planned"]


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Item(_M):
    """A statement with its provenance. ``quote`` is the exact source text when one exists."""

    text: str
    basis: Basis
    quote: str | None = None


class Constraint(_M):
    id: str
    text: str  # the exact sentence fragment it was read from
    kind: Literal["upper_bound", "lower_bound", "exact", "must", "must_not", "preference"]
    subject: str | None = None
    value: float | None = None
    unit: str | None = None
    dimension: str | None = None  # time, money:<cur>, data, mass, length, percent, count
    canonical_value: float | None = None  # value in the dimension's base unit
    hard: bool = True


class Contradiction(_M):
    constraints: list[str]
    explanation: str


class Subproblem(_M):
    id: str
    text: str
    depends_on: list[str] = Field(default_factory=list)
    basis: Basis = "rule_derived"


class Classification(_M):
    primary: ProblemClass
    secondary: list[ProblemClass] = Field(default_factory=list)
    scores: dict[str, float] = Field(default_factory=dict)
    signals: list[str] = Field(default_factory=list)
    confidence: Level
    note: str | None = None


class ProblemRepresentation(_M):
    """The structured problem. ``original_request`` is the user's text, byte for byte."""

    schema_version: str = SCHEMA
    original_request: str
    language: str
    problem_statement: str
    user_objective: str
    known_information: list[Item] = Field(default_factory=list)
    unknown_information: list[Item] = Field(default_factory=list)
    assumptions: list[Item] = Field(default_factory=list)
    constraints: list[Constraint] = Field(default_factory=list)
    contradictions: list[Contradiction] = Field(default_factory=list)
    relevant_context: list[str] = Field(default_factory=list)
    required_capabilities: list[str] = Field(default_factory=list)
    options: list[str] = Field(default_factory=list)
    potential_approaches: list[str] = Field(default_factory=list)
    expected_result: str
    verification_requirements: list[str] = Field(default_factory=list)
    expressions: list[str] = Field(default_factory=list)  # math kept verbatim
    classification: Classification
    subproblems: list[Subproblem] = Field(default_factory=list)
    order: list[str] = Field(default_factory=list)  # dependency (topological) order


class StageRecord(_M):
    index: int
    name: str
    status: StageStatus
    method: Method
    summary: str
    output: dict[str, Any] = Field(default_factory=dict)


class Hypothesis(_M):
    id: str
    statement: str
    status: Literal["hypothesis"] = "hypothesis"  # never "established"
    prediction: str | None = None
    test: str | None = None
    basis: Basis = "model_inference"


class Approach(_M):
    id: str
    name: str
    description: str = ""
    strategy: str | None = None
    pros: list[str] = Field(default_factory=list)
    cons: list[str] = Field(default_factory=list)
    satisfies: list[str] = Field(default_factory=list)
    violates: list[str] = Field(default_factory=list)
    evidence_needed: list[str] = Field(default_factory=list)


class Uncertainty(_M):
    text: str
    impact: Level = "medium"
    basis: Basis


class Confidence(_M):
    level: Level
    model_level: Level | None
    rule_level: Level
    factors: list[str]
    explanation: str


class RecommendedAction(_M):
    """A suggestion only. The Reasoning Engine never executes anything."""

    action: str
    kind: Literal["tool", "experiment", "information", "decision", "other"] = "other"
    executed: Literal[False] = False
    requires_authorization: Literal[True] = True


class Finding(_M):
    """A deterministic check on the analysis (strategy checks, post-processing)."""

    check: str
    status: Literal["passed", "warning", "failed"]
    detail: str


class ModelUse(_M):
    provider: str
    model: str
    decision_id: str | None
    attempts: int
    repaired: bool
    errors: list[str] = Field(default_factory=list)


class ReasoningResult(_M):
    schema_version: str = SCHEMA
    status: ReasoningStatus
    problem: ProblemRepresentation
    strategy: dict[str, Any]
    stages: list[StageRecord]
    problem_summary: str
    analysis_summary: str | None = None
    facts: list[Item] = Field(default_factory=list)
    assumptions: list[Item] = Field(default_factory=list)
    inferences: list[Item] = Field(default_factory=list)
    unverified_claims: list[Item] = Field(default_factory=list)
    hypotheses: list[Hypothesis] = Field(default_factory=list)
    subproblems: list[Subproblem] = Field(default_factory=list)
    approaches: list[Approach] = Field(default_factory=list)
    selected_approach: str | None = None
    rationale: str | None = None
    conclusion: str | None = None
    uncertainties: list[Uncertainty] = Field(default_factory=list)
    verification_requirements: list[str] = Field(default_factory=list)
    confidence: Confidence | None = None
    recommended_actions: list[RecommendedAction] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    model: ModelUse | None = None
