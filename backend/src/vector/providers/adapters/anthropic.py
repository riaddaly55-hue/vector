"""Anthropic Messages API adapter (raw HTTPS; no vendor SDK - see ADR-0016)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from vector.providers.base import HEALTH_TIMEOUT_S, HTTPProvider
from vector.providers.errors import ErrorKind, ProviderError
from vector.providers.types import (
    GenerationRequest,
    GenerationResult,
    HealthStatus,
    ModelInfo,
    StopReason,
    StreamEnd,
    StreamEvent,
    TextDelta,
    TokenUsage,
)

API_VERSION = "2026-10-21"
_STOP: dict[str, StopReason] = {
    "end_turn": "end_turn",
    "max_tokens": "max_tokens",
    "stop_sequence": "stop_sequence",
    "tool_use": "tool_use",
    "refusal": "refusal",
}
_ERROR_KINDS = {
    "authentication_error": ErrorKind.AUTHENTICATION,
    "permission_error": ErrorKind.PERMISSION,
    "billing_error": ErrorKind.PERMISSION,
    "not_found_error": ErrorKind.NOT_FOUND,
    "invalid_request_error": ErrorKind.INVALID_REQUEST,
    "request_too_large": ErrorKind.INVALID_REQUEST,
    "rate_limit_error": ErrorKind.RATE_LIMITED,
    "overloaded_error": ErrorKind.OVERLOADED,
    "api_error": ErrorKind.SERVER,
    "timeout_error": ErrorKind.TIMEOUT,
}
_SILENT_BLOCKS = {"text", "thinking", "redacted_thinking"}  # thinking is not output


class AnthropicProvider(HTTPProvider):
    kind = "anthropic"

    def __init__(self, **kwargs: Any) -> None:
        kwargs.setdefault("provider_id", "anthropic")
        super().__init__(**kwargs)

    def _auth_headers(self) -> dict[str, str]:
        headers = {"anthropic-version": API_VERSION}
        if self._secret is not None:
            headers["x-api-key"] = self._secret.get_secret_value()
        return headers

    def _parse_error(self, status: int, body: Any) -> tuple[ErrorKind | None, str, str | None]:
        if isinstance(body, dict) and isinstance(body.get("error"), dict):
            err = body["error"]
            details = err.get("details") if isinstance(err.get("details"), dict) else {}
            return (
                _ERROR_KINDS.get(str(err.get("type"))),
                str(err.get("message") or err.get("type") or f"HTTP {status}"),
                str(details["error_code"]) if details.get("error_code") else None,
            )
        return super()._parse_error(status, body)

    def _body(self, request: GenerationRequest, *, stream: bool) -> dict[str, Any]:
        # Sampling parameters are deliberately absent: API version 2026-10-21 rejects them.
        body: dict[str, Any] = {
            "model": request.model,
            "max_tokens": request.max_tokens,
            "messages": [{"role": m.role, "content": m.content} for m in request.messages],
        }
        if request.system:
            body["system"] = request.system
        if request.stop_sequences:
            body["stop_sequences"] = list(request.stop_sequences)
        if stream:
            body["stream"] = True
        return body

    @staticmethod
    def _usage(raw: Any, prior: TokenUsage | None = None) -> TokenUsage:
        if not isinstance(raw, dict):
            return prior or TokenUsage()
        base = prior or TokenUsage()
        details = dict(base.details)
        for key in ("cache_creation_input_tokens", "cache_read_input_tokens"):
            if isinstance(raw.get(key), int):
                details[key] = raw[key]
        return TokenUsage(
            input_tokens=raw.get("input_tokens", base.input_tokens),
            output_tokens=raw.get("output_tokens", base.output_tokens),
            details=details,
        )

    async def generate(self, request: GenerationRequest) -> GenerationResult:
        data, response = await self._json(
            "POST",
            "/v1/messages",
            json_body=self._body(request, stream=False),
            read_timeout_s=request.timeout_s,
        )
        if not isinstance(data, dict) or not isinstance(data.get("content"), list):
            raise self.error(ErrorKind.PROTOCOL, "response has no content list")
        text = "".join(
            b.get("text", "")
            for b in data["content"]
            if isinstance(b, dict) and b.get("type") == "text"
        )
        ignored = tuple(
            str(b.get("type"))
            for b in data["content"]
            if isinstance(b, dict) and b.get("type") not in _SILENT_BLOCKS
        )
        raw_stop = data.get("stop_reason")
        return GenerationResult(
            provider=self.id,
            model=str(data.get("model") or request.model),
            text=text,
            stop_reason=_STOP.get(str(raw_stop), "other"),
            raw_stop_reason=raw_stop,
            usage=self._usage(data.get("usage")),
            request_id=response.headers.get("request-id") or data.get("id"),
            ignored_blocks=ignored,
        )

    async def stream(self, request: GenerationRequest) -> AsyncIterator[StreamEvent]:
        response = await self._send(
            "POST",
            "/v1/messages",
            json_body=self._body(request, stream=True),
            read_timeout_s=request.timeout_s,
            stream=True,
        )
        text: list[str] = []
        usage = TokenUsage()
        model, raw_stop, message_id = request.model, None, None
        ignored: list[str] = []
        finished = False
        try:
            try:
                async for event, data in self._sse(response):
                    payload = self._decode(data)
                    kind = payload.get("type", event)
                    if kind == "message_start":
                        message = payload.get("message") or {}
                        model = str(message.get("model") or model)
                        message_id = message.get("id")
                        usage = self._usage(message.get("usage"), usage)
                    elif kind == "content_block_start":
                        block = payload.get("content_block") or {}
                        if block.get("type") not in _SILENT_BLOCKS:
                            ignored.append(str(block.get("type")))
                    elif kind == "content_block_delta":
                        delta = payload.get("delta") or {}
                        if delta.get("type") == "text_delta" and delta.get("text"):
                            text.append(delta["text"])
                            yield TextDelta(text=delta["text"])
                    elif kind == "message_delta":
                        raw_stop = (payload.get("delta") or {}).get("stop_reason", raw_stop)
                        usage = self._usage(payload.get("usage"), usage)
                    elif kind == "message_stop":
                        finished = True
                        break
                    elif kind == "error":
                        err = payload.get("error") or {}
                        raise self._error_from_payload(err)
                    # ping and unknown future event types are ignored
            except ProviderError as exc:
                if exc.partial_text is None:
                    exc.partial_text = "".join(text)
                raise
            if not finished:
                raise self.error(
                    ErrorKind.PROTOCOL,
                    "stream ended before message_stop",
                    partial_text="".join(text),
                )
        finally:
            await response.aclose()
        yield StreamEnd(
            result=GenerationResult(
                provider=self.id,
                model=model,
                text="".join(text),
                stop_reason=_STOP.get(str(raw_stop), "other"),
                raw_stop_reason=raw_stop,
                usage=usage,
                request_id=response.headers.get("request-id") or message_id,
                ignored_blocks=tuple(ignored),
            )
        )

    def _error_from_payload(self, err: dict[str, Any]) -> ProviderError:
        kind = _ERROR_KINDS.get(str(err.get("type")), ErrorKind.SERVER)
        return self.error(kind, str(err.get("message") or err.get("type") or "stream error"))

    async def list_models(self) -> list[ModelInfo]:
        models: list[ModelInfo] = []
        params: dict[str, Any] = {"limit": 100}
        for _ in range(10):  # bounded pagination
            data, _ = await self._json(
                "GET", "/v1/models", params=params, read_timeout_s=HEALTH_TIMEOUT_S
            )
            for item in data.get("data", []) if isinstance(data, dict) else []:
                if not isinstance(item, dict) or not item.get("id"):
                    continue
                models.append(
                    ModelInfo(
                        provider=self.id,
                        id=str(item["id"]),
                        display_name=item.get("display_name"),
                        context_window=_int(item.get("max_input_tokens")),
                        max_output_tokens=_int(item.get("max_tokens")),
                        source="discovered",
                    )
                )
            if not (isinstance(data, dict) and data.get("has_more") and data.get("last_id")):
                break
            params = {"limit": 100, "after_id": data["last_id"]}
        return models

    async def health(self) -> HealthStatus:
        async def probe() -> str:
            # The Models API is not billed; it verifies reachability and the credential.
            await self._json(
                "GET", "/v1/models", params={"limit": 1}, read_timeout_s=HEALTH_TIMEOUT_S
            )
            return "credential accepted"

        return await self._timed_health(probe)

    def describe(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "local": False,
            "base_url": self._public_url(),
            "credential": "set" if self._secret else "missing",
        }


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None
