"""Provider-neutral request, response, stream and metadata types.

These are the only model-communication types the Core may depend on. No vendor field names
leak through: every adapter maps its wire format onto these.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from vector.providers.capabilities import CapabilityClaim, Role

StopReason = Literal["end_turn", "max_tokens", "stop_sequence", "refusal", "tool_use", "other"]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ChatMessage(_Frozen):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=2_000_000)


class GenerationRequest(_Frozen):
    model: str = Field(min_length=1, max_length=200)
    messages: tuple[ChatMessage, ...] = Field(min_length=1, max_length=5_000)
    system: str | None = Field(default=None, max_length=2_000_000)
    max_tokens: int = Field(default=1024, ge=1, le=200_000)
    stop_sequences: tuple[str, ...] = Field(default=(), max_length=16)
    # Per-request timeout: the overall deadline for generate(); the idle timeout for streams.
    timeout_s: float | None = Field(default=None, ge=1.0, le=900.0)
    # Optional JSON Schema the reply must follow. Adapters that support constrained decoding
    # (OpenAI-compatible ``response_format``, Ollama ``format``) send it; others ignore it.
    # Callers must still validate the reply: a schema is a request, never a guarantee.
    response_schema: dict[str, Any] | None = None
    # Ask for reproducible decoding (temperature 0 and a fixed seed where the provider accepts
    # one). Used for plans, which must be repeatable; free text keeps the provider defaults.
    deterministic: bool = False
    # Hidden reasoning ("thinking") for models that can switch it per request. None keeps the
    # model's default. The router sets it only for models whose catalog entry declares
    # ``thinking_switch``, so servers that do not know the option never receive it.
    thinking: bool | None = None


class TokenUsage(_Frozen):
    """Exactly what the provider reported. ``None`` means "not reported", never zero."""

    input_tokens: int | None = None
    output_tokens: int | None = None
    details: dict[str, int] = Field(default_factory=dict)  # e.g. cache read/write counts

    @property
    def reported(self) -> bool:
        return self.input_tokens is not None or self.output_tokens is not None


class GenerationResult(_Frozen):
    provider: str
    model: str
    text: str
    stop_reason: StopReason
    raw_stop_reason: str | None = None
    usage: TokenUsage = Field(default_factory=TokenUsage)
    request_id: str | None = None
    # Non-text blocks the model produced (e.g. "tool_use"). They are reported, never executed:
    # tools run only through the tool registry under Guardian (Phase 07).
    ignored_blocks: tuple[str, ...] = ()


class TextDelta(_Frozen):
    type: Literal["text"] = "text"
    text: str


class StreamEnd(_Frozen):
    type: Literal["end"] = "end"
    result: GenerationResult


StreamEvent = TextDelta | StreamEnd


class Pricing(_Frozen):
    """A price is only accepted with the official source it was copied from and its date."""

    input_per_mtok: Decimal = Field(ge=0)
    output_per_mtok: Decimal = Field(ge=0)
    currency: Literal["USD"] = "USD"
    source: str = Field(min_length=8)
    as_of: date
    conditions: str | None = Field(default=None, max_length=500)  # e.g. "prompts <= 200K"


class ModelInfo(_Frozen):
    provider: str
    id: str
    display_name: str | None = None
    context_window: int | None = None
    max_output_tokens: int | None = None
    streaming: bool = True
    vision: bool | None = None  # None = unknown
    tools: bool | None = None
    local: bool = False
    source: Literal["catalog", "discovered"] = "catalog"
    details: dict[str, str] = Field(default_factory=dict)
    pricing: Pricing | None = None
    capabilities: tuple[CapabilityClaim, ...] = ()
    # The model's hidden reasoning can be turned on/off per request (e.g. Qwen3 through the
    # chat template's ``enable_thinking``, or Ollama's ``think``). Declared by the owner.
    thinking_switch: bool = False

    @field_validator("capabilities")
    @classmethod
    def _one_claim_per_role(cls, value: tuple[CapabilityClaim, ...]) -> tuple[CapabilityClaim, ...]:
        roles = [c.role for c in value]
        if len(roles) != len(set(roles)):
            raise ValueError("a model may declare each role once")
        return value

    def claim(self, role: Role) -> CapabilityClaim | None:
        return next((c for c in self.capabilities if c.role is role), None)


HealthState = Literal["available", "unavailable", "error", "unconfigured", "unknown"]


class HealthStatus(_Frozen):
    provider: str
    state: HealthState
    detail: str = ""
    latency_ms: int | None = None
    checked_at: datetime | None = None
