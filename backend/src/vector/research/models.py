"""Research schemas (``research.*.v0``). Every stage output is one of these, stored as JSON."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

STAGES: tuple[str, ...] = (
    "receive",
    "understand",
    "scope",
    "subquestions",
    "plan",
    "source_categories",
    "discover",
    "acquire",
    "extract",
    "classify",
    "agents",
    "interpret",
    "compare",
    "contradictions",
    "gaps",
    "hypotheses",
    "report",
    "traceability",
    "memory",
)
StageStatus = Literal[
    "completed", "partial", "blocked", "unavailable", "skipped", "failed", "refused"
]

# The six evidence categories. "established_fact" is never assigned by rules or models: only
# the user can mark an evidence item as such (audited).
EvidenceType = Literal[
    "established_fact",
    "published_research_finding",
    "observational_evidence",
    "logical_inference",
    "hypothesis",
    "unverified_claim",
]
Verification = Literal[
    "unverified", "single_source", "corroborated", "contested", "user_verified", "rejected"
]
Language = Literal["ar", "en", "mixed", "unknown"]


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MissingInfo(_M):
    field: str
    blocking: bool
    question_en: str
    question_ar: str


class TimeConstraint(_M):
    text: str | None = None
    from_year: int | None = None
    to_year: int | None = None
    recency: str | None = None


class Subquestion(_M):
    id: str
    text: str
    kind: str
    terms: list[str]
    method: Literal["rules", "user"] = "rules"


class Scope(_M):
    included: list[str]
    excluded: list[str]
    depth: Literal["overview", "standard", "in_depth"]
    max_sources: int
    notes: list[str] = Field(default_factory=list)


class ResearchSpec(_M):
    schema_version: Literal["research.spec.v0"] = "research.spec.v0"
    method: Literal["deterministic_rules"] = "deterministic_rules"
    original_question: str  # verbatim, never changed
    question: str  # the user's own words (quoted/pasted material excluded)
    english: str | None = None  # an Arabic question in English, for searching papers
    language: Language
    question_type: str
    objectives: list[str]
    domain: dict[str, Any]
    concepts: list[str]
    subquestions: list[Subquestion] = Field(default_factory=list)
    scope: Scope | None = None
    time: TimeConstraint
    geography: list[str]
    evidence_types_required: list[str]
    source_quality_required: str
    assumptions: list[str]
    missing_information: list[MissingInfo]
    report_format: str
    content_trust: dict[str, Any] = Field(default_factory=dict)
    signals: list[dict[str, str]] = Field(default_factory=list)


class Location(_M):
    char_start: int
    char_end: int
    section: str | None = None
    page: int | None = None  # only when the extractor recorded page offsets


class Evidence(_M):
    schema_version: Literal["research.evidence.v0"] = "research.evidence.v0"
    id: str
    claim: str
    excerpt: str  # exact substring of the stored document text at ``location``
    source_id: str
    location: Location
    subquestion_id: str
    evidence_type: EvidenceType
    type_basis: list[str]
    publication_date: str | None = None
    publication_date_basis: str | None = None
    retrieved_at: str | None = None
    trust: Literal["untrusted"] = "untrusted"
    extraction_status: str
    verification_status: Verification = "unverified"
    limitations: list[str] = Field(default_factory=list)
    related: dict[str, list[str]] = Field(default_factory=dict)
    terms: list[str] = Field(default_factory=list)
    polarity: Literal["increase", "decrease", "null", "neutral"] = "neutral"
    quantities: list[dict[str, Any]] = Field(default_factory=list)
    methods: list[str] = Field(default_factory=list)
    conditions: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    # Day 12.6: excerpt quality and provenance of the normalised claim
    excerpt_quality: Literal["complete", "limited"] = "complete"
    quality_notes: list[str] = Field(default_factory=list)
    normalization: list[str] = Field(default_factory=list)
    context: str | None = None  # neighbouring sentences (normalised), not part of the quote
    source_relevance: str | None = None


class Report(_M):
    schema_version: Literal["research.report.v0"] = "research.report.v0"
    title: str
    research_question: str
    objectives: list[str]
    scope: dict[str, Any]
    methodology: dict[str, Any]
    sources: list[dict[str, Any]]
    findings: list[dict[str, Any]]
    evidence_comparison: list[dict[str, Any]]
    contradictions: list[dict[str, Any]]
    research_gaps: list[dict[str, Any]]
    hypotheses: list[dict[str, Any]]
    limitations: list[str]
    conclusions: list[dict[str, Any]]
    references: list[dict[str, Any]]
    completeness: dict[str, Any]
    model_interpretation: dict[str, Any] | None = None
    agent_review: dict[str, Any] | None = None
    # Day 13: linked computations, kept apart from evidence, findings and hypotheses
    calculations: list[dict[str, Any]] = Field(default_factory=list)
    # Day 14: linked simulations, kept apart from evidence, findings, hypotheses and calculations
    simulations: list[dict[str, Any]] = Field(default_factory=list)
    # Day 15.1: linked engineering analyses, a section of their own; never evidence or findings
    engineering: list[dict[str, Any]] = Field(default_factory=list)
    # Day 16: linked programming analyses (static code analysis); never evidence or findings
    programming: list[dict[str, Any]] = Field(default_factory=list)
    discovery: list[dict[str, Any]] = Field(default_factory=list)
    # values and statements of the sources with page, link and confidence (research.synthesis)
    answer: dict[str, Any] | None = None
    notice: str
