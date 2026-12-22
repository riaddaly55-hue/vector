"""OpenAI-compatible Chat Completions adapter (OpenAI, OpenRouter, Groq, vLLM, LM Studio...).

Only the widely shared subset of the protocol is used, so any server implementing
``POST {base_url}/chat/completions`` and ``GET {base_url}/models`` works.
"""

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

_STOP: dict[str, StopReason] = {
    "stop": "end_turn",
    "length": "max_tokens",
    "content_filter": "refusal",
    "tool_calls": "tool_use",
    "function_call": "tool_use",
}
_ERROR_TYPES = {
    "insufficient_quota": ErrorKind.PERMISSION,
    "invalid_api_key": ErrorKind.AUTHENTICATION,
    "model_not_found": ErrorKind.NOT_FOUND,
}


JSON_MODE: dict[str, Any] = {"type": "object"}


class OpenAICompatibleProvider(HTTPProvider):
    kind = "openai_compatible"

    def __init__(self, *, stream_usage: bool = True, **kwargs: Any) -> None:
        kwargs.setdefault("provider_id", "openai_compat")
        super().__init__(**kwargs)
        # Ask for a final usage chunk when streaming; servers that do not support the
        # option simply omit usage, which is then recorded as "not reported".
        self.stream_usage = stream_usage

    def _auth_headers(self) -> dict[str, str]:
        if self._secret is None:
            return {}  # some local servers need no key
        return {"authorization": f"Bearer {self._secret.get_secret_value()}"}

    def _parse_error(self, status: int, body: Any) -> tuple[ErrorKind | None, str, str | None]:
        if isinstance(body, dict) and isinstance(body.get("error"), dict):
            err = body["error"]
            code = err.get("code") or err.get("type")
            code_s = str(code) if code is not None else None
            return _ERROR_TYPES.get(code_s or ""), str(err.get("message") or code_s), code_s
        return super()._parse_error(status, body)

    def _body(self, request: GenerationRequest, *, stream: bool) -> dict[str, Any]:
        messages: list[dict[str, str]] = []
        if request.system:
            messages.append({"role": "system", "content": request.system})
        messages += [{"role": m.role, "content": m.content} for m in request.messages]
        body: dict[str, Any] = {
            "model": request.model,
            "messages": messages,
            "max_tokens": request.max_tokens,
        }
        if request.stop_sequences:
            body["stop"] = list(request.stop_sequences)
        if request.deterministic:
            body["temperature"] = 0
            body["seed"] = 0
        if request.thinking is not None:
            # Honoured by servers that render the chat template themselves (llama.cpp with
            # --jinja, vLLM, SGLang) for templates that read ``enable_thinking`` (Qwen3).
            body["chat_template_kwargs"] = {"enable_thinking": request.thinking}
        if request.response_schema == JSON_MODE:
            # a bare object schema asks for syntactically valid JSON only (JSON mode); a strict
            # schema without properties would force an empty object
            body["response_format"] = {"type": "json_object"}
        elif request.response_schema is not None:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "reply", "strict": True, "schema": request.response_schema},
            }
        if stream:
            body["stream"] = True
            if self.stream_usage:
                body["stream_options"] = {"include_usage": True}
        return body

    @staticmethod
    def _usage(raw: Any) -> TokenUsage:
        if not isinstance(raw, dict):
            return TokenUsage()
        details = raw.get("prompt_tokens_details")
        cached = details.get("cached_tokens") if isinstance(details, dict) else None
        return TokenUsage(
            input_tokens=raw.get("prompt_tokens"),
            output_tokens=raw.get("completion_tokens"),
            details={"cached_tokens": cached} if isinstance(cached, int) else {},
        )

    async def generate(self, request: GenerationRequest) -> GenerationResult:
        data, response = await self._json(
            "POST",
            "/chat/completions",
            json_body=self._body(request, stream=False),
            read_timeout_s=request.timeout_s,
        )
        choices = data.get("choices") if isinstance(data, dict) else None
        if not choices or not isinstance(choices[0], dict):
            raise self.error(ErrorKind.PROTOCOL, "response has no choices")
        message = choices[0].get("message") or {}
        raw_stop = choices[0].get("finish_reason")
        ignored = ("tool_calls",) if message.get("tool_calls") else ()
        return GenerationResult(
            provider=self.id,
            model=str(data.get("model") or request.model),
            text=str(message.get("content") or ""),
            stop_reason=_STOP.get(str(raw_stop), "other"),
            raw_stop_reason=raw_stop,
            usage=self._usage(data.get("usage")),
            request_id=response.headers.get("x-request-id") or data.get("id"),
            ignored_blocks=ignored,
        )

    async def stream(self, request: GenerationRequest) -> AsyncIterator[StreamEvent]:
        response = await self._send(
            "POST",
            "/chat/completions",
            json_body=self._body(request, stream=True),
            read_timeout_s=request.timeout_s,
            stream=True,
        )
        text: list[str] = []
        usage = TokenUsage()
        model, raw_stop, chunk_id = request.model, None, None
        tool_calls = False
        finished = False
        try:
            try:
                async for _event, data in self._sse(response):
                    if data.strip() == "[DONE]":
                        finished = True
                        break
                    chunk = self._decode(data)
                    if isinstance(chunk.get("error"), dict):
                        err = chunk["error"]
                        raise self.error(ErrorKind.SERVER, str(err.get("message") or err))
                    model = str(chunk.get("model") or model)
                    chunk_id = chunk.get("id") or chunk_id
                    if chunk.get("usage"):
                        usage = self._usage(chunk["usage"])
                    for choice in chunk.get("choices") or []:
                        delta = choice.get("delta") or {}
                        if delta.get("content"):
                            text.append(delta["content"])
                            yield TextDelta(text=delta["content"])
                        if delta.get("tool_calls"):
                            tool_calls = True
                        if choice.get("finish_reason"):
                            raw_stop = choice["finish_reason"]
            except ProviderError as exc:
                if exc.partial_text is None:
                    exc.partial_text = "".join(text)
                raise
            # a choice that reported finish_reason is complete even when the server closes the
            # stream without the [DONE] sentinel (Gemini's OpenAI-compatible endpoint does this);
            # only a stream with neither is cut off
            if not finished and raw_stop is None:
                raise self.error(
                    ErrorKind.PROTOCOL, "stream ended before [DONE]", partial_text="".join(text)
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
                request_id=response.headers.get("x-request-id") or chunk_id,
                ignored_blocks=("tool_calls",) if tool_calls else (),
            )
        )

    async def list_models(self) -> list[ModelInfo]:
        data, _ = await self._json("GET", "/models", read_timeout_s=HEALTH_TIMEOUT_S)
        items = data.get("data", []) if isinstance(data, dict) else []
        return [
            ModelInfo(provider=self.id, id=str(i["id"]), source="discovered")
            for i in items
            if isinstance(i, dict) and i.get("id")
        ]

    async def health(self) -> HealthStatus:
        async def probe() -> str:
            data, _ = await self._json("GET", "/models", read_timeout_s=HEALTH_TIMEOUT_S)
            count = len(data.get("data", [])) if isinstance(data, dict) else 0
            return f"{count} models listed"

        return await self._timed_health(probe)

    def describe(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "local": False,
            "base_url": self._public_url(),
            "credential": "set" if self._secret else "not_set",
        }
