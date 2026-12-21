"""Tool definitions, execution states, errors and result envelopes (pure data)."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ToolCategory = Literal[
    "file",
    "web",
    "document",
    "math",
    "science",
    "engineering",
    "programming",
    "discovery",
    "concepts",
    "design",
    "geometry",
    "reality",
    "perception",
    "home",
    "earth",
    "forge",
]
SideEffect = Literal["none", "local_write", "network_read", "compute", "device_control"]
ImplStatus = Literal["implemented", "partial", "planned"]
Trust = Literal["untrusted"]  # V0: every tool output is untrusted data, without exception
ExecStatus = Literal[
    "proposed",  # validated, not yet decided
    "refused",  # validation or Guardian denied it
    "awaiting_approval",  # Guardian asked the user
    "running",
    "completed",
    "failed",
    "timed_out",
    "cancelled",
    "expired",  # the approval it waited for no longer exists (expired or lost on restart)
    "interrupted",  # the process stopped while it was running
]
TERMINAL = frozenset(
    {"refused", "completed", "failed", "timed_out", "cancelled", "expired", "interrupted"}
)


class _F(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Limits(_F):
    max_input_bytes: int = Field(default=64_000, ge=1)
    max_output_bytes: int = Field(default=512_000, ge=1)
    max_file_bytes: int = Field(default=1_048_576, ge=1)
    max_items: int = Field(default=500, ge=1)


class ToolDefinition(_F):
    """What a tool is and what it needs. A definition is never proof that the tool works:
    availability comes from its health check, implementation status is declared honestly."""

    schema_version: Literal["tool.definition.v0"] = "tool.definition.v0"
    id: str = Field(pattern=r"^[a-z]+\.[a-z_]+$", max_length=64)
    name: str = Field(min_length=1, max_length=80)
    version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    description: str = Field(min_length=1, max_length=1000)
    category: ToolCategory
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    required_capabilities: tuple[str, ...] = Field(min_length=1)  # Guardian capability names
    required_permissions: tuple[str, ...] = ()  # human-readable restrictions
    risk: int = Field(ge=0, le=5)  # minimum Guardian risk tier
    side_effect: SideEffect
    output_trust: Trust = "untrusted"
    timeout_s: float = Field(default=20.0, gt=0, le=300)
    limits: Limits = Limits()
    idempotent: bool = True
    implementation_status: ImplStatus
    status_note: str = ""
    documentation: str = Field(min_length=1, max_length=4000)

    def digest(self) -> str:
        body = json.dumps(self.model_dump(mode="json"), sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(body.encode()).hexdigest()


class ToolError(Exception):
    """Structured failure raised by a tool handler or the pipeline."""

    def __init__(self, code: str, message: str, *, status: int = 400, **detail: Any) -> None:
        super().__init__(message)
        self.code, self.message, self.status, self.detail = code, message, status, detail

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, **self.detail}


class Provenance(_F):
    """Where untrusted content came from. Travels with the content to every consumer."""

    source_kind: Literal["web", "document", "file", "tool"]
    ref: str  # URL, workspace path, execution id
    retrieved_at: datetime
    tool_id: str
    execution_id: str
    digest: str | None = None  # sha256 of the raw content, when known
    trust: Trust = "untrusted"


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def args_digest(tool_id: str, version: str, arguments: dict[str, Any]) -> str:
    return hashlib.sha256(canonical([tool_id, version, arguments]).encode()).hexdigest()
