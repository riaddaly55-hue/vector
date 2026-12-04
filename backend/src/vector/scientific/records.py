"""The computation record: what was computed, how, with what result and how it was checked.

A record is written for every computation, including failed, cancelled and refused ones. It
is enough to reproduce the computation: the original input, the normalised representation,
the parameters and limits, the libraries and their versions, and a digest of the request.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from vector.scientific.verify import Verification

RecordStatus = Literal["completed", "failed", "timed_out", "cancelled"]
Convergence = Literal["exact", "converged", "not_converged", "not_applicable", "unknown"]


class Reproducibility(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_digest: str  # sha256 of the canonical (operation, parameters, limits)
    python: str = ""
    platform: str = ""
    deterministic: bool = True
    seed: int | None = None  # seed for any sampled verification points
    environment: dict[str, str] = Field(default_factory=dict)  # thread settings, hash seed


class ComputationRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["computation.v0"] = "computation.v0"
    id: str
    operation: str
    status: RecordStatus
    original_input: dict[str, Any]
    normalized: dict[str, Any] = Field(default_factory=dict)
    parameters: dict[str, Any] = Field(default_factory=dict)
    assumptions: list[str] = Field(default_factory=list)
    input_units: dict[str, str] = Field(default_factory=dict)
    output: Any = None
    output_units: str | None = None
    method: str = ""
    precision: str = ""
    convergence: Convergence = "not_applicable"
    verification: Verification
    warnings: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    errors: list[dict[str, Any]] = Field(default_factory=list)
    duration_ms: int = 0
    libraries: dict[str, str] = Field(default_factory=dict)
    limits: dict[str, Any] = Field(default_factory=dict)
    isolation: dict[str, str] = Field(default_factory=dict)
    reproducibility: Reproducibility
    origin: dict[str, str] = Field(default_factory=dict)  # actor, tool execution, run...
    created_at: datetime
