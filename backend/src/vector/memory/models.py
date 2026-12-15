"""Memory domain model (Day 9): categories, epistemic status, candidates and queries.

A memory is a small, typed statement with provenance. It is never a copy of the whole
conversation. Five categories are kept logically separate (``category`` column, separate
scoping rules) and retrieval across them is explicit (``MemoryQuery.categories``).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Category = Literal["short_term", "long_term", "project", "semantic", "episodic"]
CATEGORIES: tuple[Category, ...] = ("short_term", "long_term", "project", "semantic", "episodic")

# How much we know about the truth of a memory. Only the first two are ever treated as the
# user's own information; everything a model said stays a claim until the user confirms it.
Epistemic = Literal[
    "user_confirmed",  # the user explicitly asked to remember it, or confirmed a candidate
    "user_stated",  # the user said it in passing
    "model_claim",  # a model asserted it (never an established fact)
    "inference",  # derived by rules or a model from other information
    "hypothesis",  # explicitly uncertain
    "temporary_context",  # only relevant to the current conversation
    "system_record",  # a factual record of what the system did (task outcome)
]
USER_EPISTEMIC = frozenset({"user_confirmed", "user_stated"})

Status = Literal["active", "candidate", "archived", "superseded", "expired", "rejected", "deleted"]
RETRIEVABLE: frozenset[str] = frozenset({"active"})

Expiration = Literal["none", "ttl", "conversation_end", "until_superseded"]
Privacy = Literal["public", "personal", "confidential"]
PRIVACY_ORDER: dict[str, int] = {"public": 0, "personal": 1, "confidential": 2}

Kind = Literal[
    # long-term
    "explicit_memory",
    "preference",
    "identity",
    "personal_fact",
    "long_term_objective",
    # project
    "decision",
    "specification",
    "constraint",
    "file",
    "dependency",
    "issue",
    "resolution",
    "completed_work",
    "pending_task",
    "milestone",
    "project_objective",
    # semantic
    "definition",
    "relation",
    # episodic
    "task_outcome",
    "lesson",
    "event",
    # short-term
    "current_objective",
    "temporary",
]

SourceKind = Literal[
    "user_message",
    "task_result",
    "reasoning",
    "plan",
    "user_api",
    "research",
    "engineering",
    "programming",
    "discovery",
    "computation",  # a scientific computation or simulation the user chose to remember
    "concept",  # a concept investigation the user chose to remember
]


def strictest(*levels: str) -> str:
    return max(levels, key=lambda p: PRIVACY_ORDER.get(p, 1))


class Candidate(BaseModel):
    """Something worth considering as a memory, before classification decides."""

    model_config = ConfigDict(extra="forbid")

    kind: Kind
    content: str
    subject: str | None = None  # stable key for conflict detection, e.g. "pref:answer_language"
    value: str | None = None
    epistemic: Epistemic
    importance: int = Field(default=3, ge=1, le=5)
    privacy: Privacy = "personal"
    rule: str  # the extraction rule that produced it (provenance)
    quote: str  # the exact text it came from
    update_cue: bool = False  # "from now on", "changed to", "بدلًا من" ...
    link_to: list[str] = Field(default_factory=list)  # concept names for semantic links
    language: str = "unknown"
    # ids of the records it refers to (e.g. engineering_analysis, execution_id), kept in
    # provenance so the memory can be traced back and looked up by reference
    refs: dict[str, str] = Field(default_factory=dict)


class Classification(BaseModel):
    model_config = ConfigDict(extra="forbid")

    remember: bool
    category: Category | None = None
    status: Status = "active"
    persistence: Literal["temporary", "persistent"] = "persistent"
    expiration: Expiration = "none"
    ttl_hours: int | None = None
    project_scoped: bool = False
    confidence: Literal["high", "medium", "low"] = "medium"
    reasons: list[str] = Field(default_factory=list)


class SourceRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_kind: SourceKind
    conversation_id: str | None = None
    message_id: str | None = None
    task_id: str | None = None
    project_id: str | None = None
    privacy: Privacy = "personal"


class MemoryQuery(BaseModel):
    """Unified retrieval interface. Every filter is optional; scope rules always apply."""

    model_config = ConfigDict(extra="forbid")

    text: str | None = None
    mode: Literal["auto", "exact", "keyword", "recent", "important"] = "auto"
    ids: list[str] | None = None
    categories: list[Category] | None = None
    kinds: list[str] | None = None
    epistemic: list[str] | None = None
    statuses: list[str] = Field(default_factory=lambda: ["active"])
    # Scope: memories of exactly this project (plus global ones unless project_only).
    # ``None`` means "no project": other projects' memories are never visible.
    project_id: str | None = None
    project_only: bool = False
    conversation_id: str | None = None  # short-term memories are visible only here
    source_kind: str | None = None
    source_message_id: str | None = None
    max_privacy: Privacy = "confidential"
    min_importance: int = 1
    created_after: datetime | None = None
    limit: int = Field(default=10, ge=1, le=200)
    require_match: bool = True  # text queries: drop items with no lexical match


class Retrieved(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    category: str
    kind: str
    content: str
    epistemic: str
    privacy: str
    importance: int
    project_id: str | None
    score: float
    reasons: list[str]
    conflicted: bool = False
    updated_at: datetime
    record: dict[str, Any] = Field(default_factory=dict, exclude=True)
