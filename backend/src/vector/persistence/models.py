"""Domain records and validated inputs for the persistence layer."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Role = Literal["user", "assistant", "system", "tool"]
RecordStatus = Literal["active", "archived"]

MAX_METADATA_BYTES = 16 * 1024
MAX_MESSAGE_CHARS = 200_000


def _check_metadata(value: dict[str, Any]) -> dict[str, Any]:
    try:
        encoded = json.dumps(value, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"metadata must be JSON-serialisable: {exc}") from exc
    if len(encoded.encode()) > MAX_METADATA_BYTES:
        raise ValueError(f"metadata exceeds {MAX_METADATA_BYTES} bytes")
    return value


class _Record(BaseModel):
    model_config = ConfigDict(frozen=True)


class Project(_Record):
    id: str
    name: str
    description: str
    status: RecordStatus
    metadata: dict[str, Any]
    created_at: datetime
    updated_at: datetime
    version: int


class Conversation(_Record):
    id: str
    project_id: str | None
    title: str
    status: RecordStatus
    metadata: dict[str, Any]
    created_at: datetime
    updated_at: datetime
    version: int
    message_count: int = 0


class Message(_Record):
    id: str
    conversation_id: str
    seq: int
    role: Role
    content: str
    metadata: dict[str, Any]
    created_at: datetime


class Change(_Record):
    id: str
    hlc: str
    device_id: str
    entity: str
    entity_id: str
    op: Literal["insert", "update", "delete"]
    payload: dict[str, Any]
    created_at: datetime


# ---- inputs -----------------------------------------------------------------------------


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ProjectCreate(_Input):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=4000)
    metadata: dict[str, Any] = Field(default_factory=dict)

    _meta = field_validator("metadata")(_check_metadata)


class ProjectUpdate(_Input):
    expected_version: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    status: RecordStatus | None = None
    metadata: dict[str, Any] | None = None

    @field_validator("metadata")
    @classmethod
    def _meta(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        return None if value is None else _check_metadata(value)


class ConversationCreate(_Input):
    title: str = Field(default="New conversation", min_length=1, max_length=200)
    project_id: str | None = Field(default=None, max_length=64)
    metadata: dict[str, Any] = Field(default_factory=dict)

    _meta = field_validator("metadata")(_check_metadata)


class ConversationUpdate(_Input):
    expected_version: int = Field(ge=1)
    title: str | None = Field(default=None, min_length=1, max_length=200)
    status: RecordStatus | None = None
    # Explicit field set: {"project_id": null} detaches; omitting it leaves it unchanged.
    project_id: str | None = Field(default=None, max_length=64)
    metadata: dict[str, Any] | None = None

    @field_validator("metadata")
    @classmethod
    def _meta(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        return None if value is None else _check_metadata(value)


class MessageCreate(_Input):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)

    role: Role
    content: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)
    metadata: dict[str, Any] = Field(default_factory=dict)

    _meta = field_validator("metadata")(_check_metadata)

    @field_validator("content")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("content must not be blank")
        return value


class UsageRecord(_Record):
    """One model request. Token counts are provider-reported facts; cost is an estimate."""

    id: str
    provider: str
    model: str
    operation: Literal["generate", "stream"]
    status: Literal["ok", "error", "cancelled"]
    error_kind: str | None = None
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    usage_source: Literal["provider", "none"]
    duration_ms: int = Field(ge=0)
    cost_status: Literal["estimated", "unknown"] = "unknown"
    cost_estimate_usd: str | None = None  # decimal string; never a float
    pricing_source: str | None = None
    provider_request_id: str | None = None
    conversation_id: str | None = None
    routing_decision_id: str | None = None
    created_at: datetime


class BudgetReservation(_Record):
    """Money set aside before a model request; settled against reported usage afterwards.

    Amounts are integer micro-USD. ``amount_micros`` is NULL for an ``unknown_price``
    reservation (only possible when an explicit spending policy allows unknown prices).
    """

    id: str
    decision_id: str
    provider: str
    model: str
    kind: Literal["priced", "unknown_price"]
    amount_micros: int | None = Field(default=None, ge=0)
    status: Literal["held", "settled", "released"]
    settled_micros: int | None = Field(default=None, ge=0)
    overage_micros: int = Field(default=0, ge=0)
    settle_basis: str | None = None
    period_day: str
    period_month: str
    created_at: datetime
    updated_at: datetime


class RoutingDecisionRecord(_Record):
    """One routing decision and, once executed, its outcome (attempts, fallbacks, usage)."""

    id: str
    created_at: datetime
    dry_run: bool
    task_category: str
    status: str
    selected_provider: str | None = None
    selected_model: str | None = None
    reason: str
    outcome: str  # "dry_run" | "pending" | "succeeded" | "failed" | "refused"
    detail: dict[str, Any]


class CoreTaskRecord(_Record):
    """One user request handled by the Core. ``state`` follows the Core lifecycle."""

    id: str
    conversation_id: str
    request_id: str
    state: str
    user_message_id: str | None = None
    result_message_id: str | None = None
    routing_decision_id: str | None = None
    provider: str | None = None
    model: str | None = None
    understanding: dict[str, Any] = Field(default_factory=dict)
    context_manifest: dict[str, Any] = Field(default_factory=dict)
    verification: dict[str, Any] = Field(default_factory=dict)
    error: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime


class CoreTaskEvent(_Record):
    task_id: str
    seq: int
    state: str
    detail: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class ReasoningRecord(_Record):
    """One structured analysis by the Reasoning Engine, tied to the Core task that ran it."""

    id: str
    task_id: str
    conversation_id: str
    status: str  # running, completed, partial, failed, cancelled, interrupted
    problem_class: str
    strategy: str
    selected_approach: str | None = None
    confidence: str | None = None
    provider: str | None = None
    model: str | None = None
    routing_decision_id: str | None = None
    problem: dict[str, Any] = Field(default_factory=dict)
    result: dict[str, Any] = Field(default_factory=dict)
    verification: dict[str, Any] = Field(default_factory=dict)
    error: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime


class ReasoningStageRow(_Record):
    reasoning_id: str
    idx: int
    name: str
    status: str
    method: str
    summary: str = ""
    output: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class PlanRecord(_Record):
    """A plan's head: its current version and review status. ``revision`` guards concurrent
    edits (optimistic locking)."""

    id: str
    project_id: str | None = None
    conversation_id: str | None = None
    task_id: str | None = None
    reasoning_id: str | None = None
    status: str  # reviewable, needs_information, invalid, approved, rejected, revision_requested
    current_version: int
    objective: str
    strategy: str
    revision: int = 1
    created_at: datetime
    updated_at: datetime


class PlanVersionRecord(_Record):
    plan_id: str
    version: int
    digest: str
    schema_version: str
    status: str
    origin: str  # rules_template, model_refined, user_edit
    summary: str = ""
    actor: str
    content: dict[str, Any]
    validation: dict[str, Any] = Field(default_factory=dict)
    edits: list[dict[str, Any]] = Field(default_factory=list)
    created_at: datetime


class PlanTaskRow(_Record):
    plan_id: str
    version: int
    task_id: str
    idx: int
    title: str
    status: str
    permission_level: str
    risk: str
    content: dict[str, Any]


class PlanEdgeRow(_Record):
    plan_id: str
    version: int
    from_task: str  # the dependency
    to_task: str  # the task that depends on it


class PlanApprovalRecord(_Record):
    id: str
    plan_id: str
    version: int
    digest: str
    decision: str  # approved, rejected, revision_requested
    actor: str
    note: str = ""
    created_at: datetime
    invalidated_at: datetime | None = None
    invalidated_by_version: int | None = None


class PlanEventRow(_Record):
    plan_id: str
    seq: int
    kind: str
    version: int
    actor: str
    detail: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class MemoryRecord(_Record):
    """One memory item (Day 9). ``content`` is wiped when the memory is deleted; the record,
    its digest and its history stay for audit. Deleting a memory never deletes its source
    message, and deleting a source message only clears the reference."""

    id: str
    category: str  # short_term, long_term, project, semantic, episodic
    kind: str
    content: str
    terms: str = ""
    digest: str
    subject: str | None = None
    value: str | None = None
    epistemic: str  # user_confirmed, user_stated, model_claim, inference, hypothesis, ...
    confidence: str
    status: str  # active, candidate, archived, superseded, expired, rejected, deleted
    importance: int
    privacy: str
    project_id: str | None = None
    conversation_id: str | None = None
    source_message_id: str | None = None
    source_task_id: str | None = None
    source_kind: str
    provenance: dict[str, Any] = Field(default_factory=dict)
    expiration: str = "none"
    expires_at: datetime | None = None
    group_id: str | None = None
    superseded_by: str | None = None
    seen_count: int = 1
    version: int = 1
    created_at: datetime
    updated_at: datetime
    last_seen_at: datetime


class MemoryVersionRow(_Record):
    memory_id: str
    version: int
    change: str
    actor: str
    reason: str = ""
    snapshot: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class MemorySourceRow(_Record):
    memory_id: str
    seq: int
    source_kind: str
    conversation_id: str | None = None
    message_id: str | None = None
    task_id: str | None = None
    quote: str = ""
    created_at: datetime


class MemoryLinkRow(_Record):
    from_id: str
    to_id: str
    relation: str
    created_at: datetime


class MemoryConflictRecord(_Record):
    id: str
    memory_a: str
    memory_b: str
    subject: str
    status: str  # unresolved, resolved
    resolution: str | None = None  # keep_both, prefer_a, prefer_b
    note: str = ""
    created_at: datetime
    resolved_at: datetime | None = None
    resolved_by: str | None = None


class MemoryAccessRow(_Record):
    task_id: str
    memory_id: str
    rank: int
    score: str
    included: bool
    reasons: list[str] = Field(default_factory=list)
    created_at: datetime


# ---- multi-agent network (Day 10) -------------------------------------------------------


class AgentDefinitionRow(_Record):
    agent_id: str
    version: str
    digest: str
    definition: dict[str, Any]
    created_at: datetime


class AgentSettingRow(_Record):
    agent_id: str
    enabled: bool = True
    config: dict[str, Any] = Field(default_factory=dict)
    updated_at: datetime
    updated_by: str


class AgentRunRecord(_Record):
    id: str
    objective: str
    language: str
    status: (
        str  # planned, running, completed, completed_with_issues, failed, cancelled, interrupted
    )
    strategy: str
    categories: list[str] = Field(default_factory=list)
    selection: dict[str, Any] = Field(default_factory=dict)
    project_id: str | None = None
    conversation_id: str | None = None
    parent_task_id: str | None = None
    actor: str
    privacy: str
    execution: str
    max_parallel: int
    report: dict[str, Any] = Field(default_factory=dict)
    error: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime
    finished_at: datetime | None = None


class AgentAssignmentRecord(_Record):
    id: str
    run_id: str
    seq: int
    agent_id: str
    agent_version: str
    status: str  # pending, running, completed, partial, failed, timed_out, cancelled, skipped, ...
    attempt: int = 0
    body: dict[str, Any]
    error: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None


class AgentDependencyRow(_Record):
    run_id: str
    assignment_id: str
    depends_on: str


class AgentMessageRow(_Record):
    run_id: str
    seq: int
    assignment_id: str | None = None
    direction: str  # to_agent, from_agent, coordinator
    kind: str
    protocol: str
    body: dict[str, Any]
    created_at: datetime


class AgentResultRow(_Record):
    """Immutable: written once per assignment and never updated."""

    assignment_id: str
    run_id: str
    agent_id: str
    status: str
    digest: str
    body: dict[str, Any]
    created_at: datetime


class AgentEventRow(_Record):
    run_id: str
    seq: int
    assignment_id: str | None = None
    kind: str
    detail: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class AgentMemoryAccessRow(_Record):
    run_id: str
    assignment_id: str
    memory_id: str
    rank: int
    included: bool
    reasons: list[str] = Field(default_factory=list)
    created_at: datetime


# ---- tools (Day 11) ---------------------------------------------------------------------


class ToolDefinitionRow(_Record):
    tool_id: str
    version: str
    digest: str
    definition: dict[str, Any]
    created_at: datetime


class ToolSettingRow(_Record):
    tool_id: str
    enabled: bool
    updated_at: datetime
    updated_by: str


class ToolExecutionRecord(_Record):
    id: str
    tool_id: str
    tool_version: str
    actor: str
    status: str
    arguments: dict[str, Any]
    args_digest: str
    fingerprint: str
    capabilities: list[Any] = Field(default_factory=list)
    risk: int
    tainted: bool
    taint_sources: list[Any] = Field(default_factory=list)
    origin: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str | None = None
    decision: dict[str, Any] = Field(default_factory=dict)
    approval_id: str | None = None
    result: dict[str, Any] = Field(default_factory=dict)
    provenance: dict[str, Any] = Field(default_factory=dict)
    error: dict[str, Any] = Field(default_factory=dict)
    metrics: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None


class ToolEventRow(_Record):
    execution_id: str
    seq: int
    kind: str
    detail: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class ToolTaintRow(_Record):
    scope: str
    execution_id: str
    created_at: datetime


# ---- Day 12: content taint and research -------------------------------------------------


class ContentTaintRow(_Record):
    scope: str
    ref: str
    kind: str
    created_at: datetime


class ResearchProjectRow(_Record):
    id: str
    project_id: str | None = None
    title: str
    question: str
    language: str
    privacy: str
    status: str
    created_at: datetime
    updated_at: datetime


class ResearchRunRow(_Record):
    id: str
    research_id: str
    seq: int
    status: str
    mode: str
    spec: dict[str, Any] = Field(default_factory=dict)
    summary: dict[str, Any] = Field(default_factory=dict)
    error: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime
    finished_at: datetime | None = None


class ResearchStageRow(_Record):
    run_id: str
    stage: str
    seq: int
    status: str
    output: dict[str, Any] = Field(default_factory=dict)
    started_at: datetime
    finished_at: datetime | None = None


class ResearchSourceRow(_Record):
    id: str
    research_id: str
    kind: str
    ref: str
    title: str
    provider: str
    status: str
    trust: str
    execution_id: str | None = None
    content_sha256: str | None = None
    retrieved_at: datetime | None = None
    body: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime


class ResearchDocumentRow(_Record):
    source_id: str
    format: str
    status: str
    text: str
    body: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class ResearchEvidenceRow(_Record):
    id: str
    research_id: str
    run_id: str
    source_id: str
    evidence_type: str
    verification_status: str
    trust: str
    body: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime


class ResearchItemRow(_Record):
    """A claim, contradiction or hypothesis (one table each, same shape)."""

    id: str
    research_id: str
    run_id: str
    status: str
    body: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class ResearchCitationRow(_Record):
    id: str
    research_id: str
    source_id: str
    label: str
    body: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class ResearchReportRow(_Record):
    run_id: str
    status: str
    body: dict[str, Any] = Field(default_factory=dict)
    markdown: str
    created_at: datetime


# ---- Day 13: scientific computing ----------------------------------------------------------


class ComputationRow(_Record):
    id: str
    operation: str
    status: str
    verification_status: str
    request_digest: str
    execution_id: str | None = None
    actor: str
    research_id: str | None = None
    record: dict[str, Any] = Field(default_factory=dict)
    context: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


# ---- Day 15: engineering analyses ------------------------------------------------------------


class EngineeringAnalysisRow(_Record):
    id: str
    name: str
    domain: str
    status: str
    verification_status: str
    problem_digest: str
    execution_id: str | None = None
    actor: str
    research_id: str | None = None
    record: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


# ---- Day 16: programming records ---------------------------------------------------------------


class ProgrammingRecordRow(_Record):
    id: str
    kind: str  # project | analysis | diagnosis | patch | verification
    name: str
    status: str
    root: str
    snapshot_digest: str
    execution_id: str | None = None
    actor: str
    research_id: str | None = None
    parent_id: str | None = None
    record: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime


# ---- Day 17: discovery projects ----------------------------------------------------------------


class DiscoveryProjectRow(_Record):
    id: str
    name: str
    domain: str
    language: str
    status: str  # active | archived
    spec_digest: str
    execution_id: str | None = None
    actor: str
    research_id: str | None = None
    version: int = 1
    state: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime


class DiscoveryTransitionRow(_Record):
    id: str
    discovery_id: str
    hypothesis_id: str
    from_status: str
    to_status: str
    actor: str
    record: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class ConceptProjectRow(_Record):
    id: str
    name: str
    language: str
    status: str  # lifecycle state (vector.concepts.lifecycle.STATES)
    spec_digest: str
    execution_id: str | None = None
    actor: str
    version: int = 1
    state: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime


class ConceptTransitionRow(_Record):
    id: str
    concept_id: str
    from_status: str
    to_status: str
    actor: str
    record: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class DesignProjectRow(_Record):
    id: str
    name: str
    status: str  # vector.design.project.STATES
    concept_id: str | None = None
    architecture_id: str | None = None
    spec_version: int = 1
    spec_digest: str
    execution_id: str | None = None
    actor: str
    version: int = 1
    state: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime


class DesignVersionRow(_Record):
    id: str
    design_id: str
    spec_version: int
    spec_digest: str
    actor: str
    reason: str
    spec: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class RealitySceneRow(_Record):
    id: str
    name: str
    template: str
    scene_version: int = 1
    digest: str
    conversation_id: str | None = None
    actor: str
    version: int = 1
    document: dict[str, Any] = Field(default_factory=dict)
    state: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime


class RealityVersionRow(_Record):
    id: str
    scene_id: str
    scene_version: int
    digest: str
    actor: str
    reason: str
    changes: dict[str, Any] = Field(default_factory=dict)
    document: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class GeometryProjectRow(_Record):
    id: str
    name: str
    status: str  # vector.geometry.project.STATES
    design_id: str | None = None
    design_version: int | None = None
    concept_id: str | None = None
    spec_version: int = 1
    spec_digest: str
    execution_id: str | None = None
    actor: str
    version: int = 1
    state: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime


class GeometryVersionRow(_Record):
    id: str
    geometry_id: str
    spec_version: int
    spec_digest: str
    actor: str
    reason: str
    spec: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class MissionRow(_Record):
    id: str
    title: str
    template: str
    status: str
    digest: str
    actor: str
    version: int = 1
    document: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime


class MissionEventRow(_Record):
    id: str
    mission_id: str
    seq: int
    kind: str
    detail: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class JobRow(_Record):
    """A unit of durable background work (``vector.jobs``)."""

    id: str
    kind: str
    payload: dict[str, Any] = Field(default_factory=dict)
    status: str  # queued | running | succeeded | failed | cancelled | interrupted
    priority: int = 0
    attempts: int = 0
    max_attempts: int = 1
    dedup_key: str | None = None
    run_after: datetime
    lease_owner: str | None = None
    lease_until: datetime | None = None
    result: dict[str, Any] = Field(default_factory=dict)
    error: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None


class KnowledgeNodeRow(_Record):
    """A knowledge-graph node (ADR-0032): projected from a stored record, never authored."""

    id: str
    kind: str  # research | source | work | concept | evidence | claim | contradiction | hypothesis
    key: str
    label: str
    origin: str | None = None  # research id for per-record nodes; None for shared nodes
    project_id: str | None = None
    record_ref: str | None = None  # "<table>:<id>" of the record it stands for
    props: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime


class KnowledgeEdgeRow(_Record):
    id: str
    src: str
    dst: str
    kind: str
    origin: str  # the research whose records state this relation
    basis: str  # the rule that produced it
    created_at: datetime
