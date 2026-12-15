"""Ollama adapter (optional, local, free).

Only talks to an Ollama server that is already running. It never starts the server and never
pulls models; a model is loaded into memory only when the user sends it a request.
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

_STOP: dict[str, StopReason] = {"stop": "end_turn", "length": "max_tokens"}


class OllamaProvider(HTTPProvider):
    kind = "ollama"
    local = True

    def __init__(self, **kwargs: Any) -> None:
        kwargs.setdefault("provider_id", "ollama")
        super().__init__(**kwargs)

    def _auth_headers(self) -> dict[str, str]:
        return {}

    def _parse_error(self, status: int, body: Any) -> tuple[ErrorKind | None, str, str | None]:
        if isinstance(body, dict) and isinstance(body.get("error"), str):
            message = body["error"]
            kind = ErrorKind.NOT_FOUND if "not found" in message.lower() else None
            return kind, message, None
        return super()._parse_error(status, body)

    def _body(self, request: GenerationRequest, *, stream: bool) -> dict[str, Any]:
        messages: list[dict[str, str]] = []
        if request.system:
            messages.append({"role": "system", "content": request.system})
        messages += [{"role": m.role, "content": m.content} for m in request.messages]
        options: dict[str, Any] = {"num_predict": request.max_tokens}
        if request.stop_sequences:
            options["stop"] = list(request.stop_sequences)
        if request.deterministic:
            options["temperature"] = 0
            options["seed"] = 0
        body: dict[str, Any] = {
            "model": request.model,
            "messages": messages,
            "stream": stream,
            "options": options,
        }
        if request.response_schema is not None:
            body["format"] = request.response_schema
        if request.thinking is not None:
            body["think"] = request.thinking
        return body

    @staticmethod
    def _usage(raw: dict[str, Any]) -> TokenUsage:
        return TokenUsage(
            input_tokens=raw.get("prompt_eval_count"), output_tokens=raw.get("eval_count")
        )

    def _result(
        self, final: dict[str, Any], text: str, request: GenerationRequest
    ) -> GenerationResult:
        raw_stop = final.get("done_reason")
        return GenerationResult(
            provider=self.id,
            model=str(final.get("model") or request.model),
            text=text,
            stop_reason=_STOP.get(str(raw_stop), "other"),
            raw_stop_reason=raw_stop,
            usage=self._usage(final),
        )

    async def generate(self, request: GenerationRequest) -> GenerationResult:
        data, _ = await self._json(
            "POST",
            "/api/chat",
            json_body=self._body(request, stream=False),
            read_timeout_s=request.timeout_s,
        )
        if not isinstance(data, dict):
            raise self.error(ErrorKind.PROTOCOL, "unexpected response shape")
        if isinstance(data.get("error"), str):
            raise self.error(ErrorKind.SERVER, data["error"])
        return self._result(data, str((data.get("message") or {}).get("content") or ""), request)

    async def stream(self, request: GenerationRequest) -> AsyncIterator[StreamEvent]:
        response = await self._send(
            "POST",
            "/api/chat",
            json_body=self._body(request, stream=True),
            read_timeout_s=request.timeout_s,
            stream=True,
        )
        text: list[str] = []
        final: dict[str, Any] | None = None
        try:
            try:
                async for line in self._lines(response):
                    if not line.strip():
                        continue
                    chunk = self._decode(line)
                    if isinstance(chunk.get("error"), str):
                        raise self.error(ErrorKind.SERVER, chunk["error"])
                    piece = (chunk.get("message") or {}).get("content")
                    if piece:
                        text.append(piece)
                        yield TextDelta(text=piece)
                    if chunk.get("done"):
                        final = chunk
                        break
            except ProviderError as exc:
                if exc.partial_text is None:
                    exc.partial_text = "".join(text)
                raise
            if final is None:
                raise self.error(
                    ErrorKind.PROTOCOL, "stream ended before done", partial_text="".join(text)
                )
        finally:
            await response.aclose()
        yield StreamEnd(result=self._result(final, "".join(text), request))

    async def list_models(self) -> list[ModelInfo]:
        data, _ = await self._json("GET", "/api/tags", read_timeout_s=HEALTH_TIMEOUT_S)
        models = []
        for item in data.get("models", []) if isinstance(data, dict) else []:
            if not isinstance(item, dict) or not item.get("name"):
                continue
            raw_details = item.get("details")
            details: dict[str, Any] = raw_details if isinstance(raw_details, dict) else {}
            info = {
                k: str(details[k])
                for k in ("family", "parameter_size", "quantization_level")
                if details.get(k)
            }
            # Ollama can proxy hosted ("cloud") models; those are not local inference.
            remote = item.get("remote_host") or item.get("remote_model")
            if remote:
                info["remote"] = str(remote)[:200]
            models.append(
                ModelInfo(
                    provider=self.id,
                    id=str(item["name"]),
                    local=not remote,
                    source="discovered",
                    details=info,
                )
            )
        return models

    async def health(self) -> HealthStatus:
        async def probe() -> str:
            data, _ = await self._json("GET", "/api/version", read_timeout_s=HEALTH_TIMEOUT_S)
            version = data.get("version") if isinstance(data, dict) else None
            return f"ollama {version}" if version else "reachable"

        return await self._timed_health(probe)

    def describe(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "local": True,
            "base_url": self._public_url(),
            "credential": "not_required",
        }
