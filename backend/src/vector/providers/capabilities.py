"""Model capability declarations (part of the model catalog, consumed by the router).

A model has a capability only if it *declares* it with evidence. Nothing is ever inferred
from a model's name. Levels are coarse (1 basic, 2 standard, 3 advanced) and say who set
them; the router decides what level a task needs.
"""

from __future__ import annotations

from datetime import date
from enum import IntEnum, StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Role(StrEnum):
    REASONING_ADVANCED = "reasoning_advanced"
    GENERAL = "general"
    PROGRAMMING = "programming"
    MATH_SCIENCE = "math_science"
    FAST = "fast"
    LOCAL_LIGHT = "local_light"
    VISION = "vision"
    EMBEDDINGS = "embeddings"
    SPEECH = "speech"


class Level(IntEnum):
    BASIC = 1
    STANDARD = 2
    ADVANCED = 3


class EvidenceKind(StrEnum):
    VENDOR_DOCUMENTED = "vendor_documented"  # the provider's own documentation
    USER_DECLARED = "user_declared"  # the owner asserted it in models.local.yaml
    EVALUATED = "evaluated"  # measured by a V.E.C.T.O.R. eval run (future)


class Evidence(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: EvidenceKind
    source: str = Field(min_length=3, max_length=500)  # URL, file, or eval run id
    verified_on: date
    quote: str | None = Field(default=None, max_length=500)  # supporting text, verbatim
    note: str | None = Field(default=None, max_length=500)  # e.g. how the level was set

    @model_validator(mode="after")
    def _sourced(self) -> Evidence:
        if self.kind is EvidenceKind.VENDOR_DOCUMENTED and not self.source.startswith("https://"):
            raise ValueError("vendor_documented evidence needs an https source URL")
        return self


class CapabilityClaim(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    role: Role
    level: Level
    evidence: Evidence
