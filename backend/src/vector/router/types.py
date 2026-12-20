"""Router inputs and outputs. All are plain, serialisable values (no secrets, no clients)."""

from __future__ import annotations

from decimal import Decimal
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from vector.providers.capabilities import Level, Role


class TaskCategory(StrEnum):
    GENERAL = "general"
    REASONING = "reasoning"
    PROGRAMMING = "programming"
    MATH_SCIENCE = "math_science"
    QUICK = "quick"  # short, latency-sensitive work (classification, extraction)
    VISION = "vision"
    EMBEDDINGS = "embeddings"
    SPEECH = "speech"


# The role a task needs. One role per task keeps decisions explainable.
TASK_ROLES: dict[TaskCategory, Role] = {
    TaskCategory.GENERAL: Role.GENERAL,
    TaskCategory.REASONING: Role.REASONING_ADVANCED,
    TaskCategory.PROGRAMMING: Role.PROGRAMMING,
    TaskCategory.MATH_SCIENCE: Role.MATH_SCIENCE,
    TaskCategory.QUICK: Role.FAST,
    TaskCategory.VISION: Role.VISION,
    TaskCategory.EMBEDDINGS: Role.EMBEDDINGS,
    TaskCategory.SPEECH: Role.SPEECH,
}

Complexity = Literal["low", "medium", "high", "critical"]
Privacy = Literal["public", "personal", "confidential"]
Latency = Literal["any", "prefer_fast", "require_fast"]
CostEligibility = Literal["free_local", "priced", "unknown_price", "owner_free_tier"]

COMPLEXITY_LEVEL: dict[str, Level] = {
    "low": Level.BASIC,
    "medium": Level.STANDARD,
    "high": Level.ADVANCED,
    "critical": Level.ADVANCED,
}


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class RouteRequest(_Frozen):
    """What a task needs. The caller classifies the task; the router never guesses it."""

    task: TaskCategory
    complexity: Complexity = "medium"
    accuracy: Literal["standard", "high"] = "standard"  # "high" requires an advanced model
    extra_roles: tuple[Role, ...] = Field(default=(), max_length=8)
    # Default is "personal": data stays local unless the owner trusts a provider with it.
    privacy: Privacy = "personal"
    input_tokens: int = Field(default=0, ge=0, le=10_000_000)
    max_output_tokens: int = Field(default=1024, ge=1, le=200_000)
    latency: Latency = "any"
    max_cost_usd: Decimal | None = Field(default=None, ge=0)
    preferred_providers: tuple[str, ...] = Field(default=(), max_length=16)
    excluded_providers: tuple[str, ...] = Field(default=(), max_length=16)
    excluded_models: tuple[str, ...] = Field(default=(), max_length=64)  # "provider/model"
    prefer_local: bool = False
    # Non-public data never moves to a *different* provider on fallback unless this is set.
    allow_cross_provider_fallback: bool = False
    # Ask models that can switch hidden reasoning off (``thinking_switch``) to answer directly.
    # None keeps each model's default; never a selection criterion.
    thinking: bool | None = None

    @property
    def role(self) -> Role:
        return TASK_ROLES[self.task]

    @property
    def min_level(self) -> Level:
        level = COMPLEXITY_LEVEL[self.complexity]
        return Level.ADVANCED if self.accuracy == "high" else level


class BudgetView(_Frozen):
    """Remaining budget at evaluation time (informational; reservation is authoritative)."""

    remaining_day_micros: int
    remaining_month_micros: int
    unknown_price_requests_left_today: int


class RejectReason(_Frozen):
    code: str
    detail: str


class Rejection(_Frozen):
    provider: str
    model: str
    reasons: tuple[RejectReason, ...]


class CandidateView(_Frozen):
    provider: str
    model: str
    local: bool
    locality_basis: str
    role: Role
    level: Level
    evidence_kind: str
    evidence_source: str
    cost_eligibility: CostEligibility
    worst_case_usd: str | None = None  # decimal string; None when free or unknown
    pricing_source: str | None = None
    pricing_as_of: str | None = None


class Evaluation(_Frozen):
    status: Literal["selected", "no_eligible_model"]
    task: TaskCategory
    required_role: Role
    required_level: Level
    extra_roles: tuple[Role, ...]
    selected: CandidateView | None
    fallbacks: tuple[CandidateView, ...]
    rejected: tuple[Rejection, ...]
    reason: str
    constraints: dict[str, int | str | bool | None]
    ranking: tuple[str, ...]
