"""Google Gemini through its OpenAI-compatible endpoint (owner-authorized free tier).

Gemini serves ``POST {base}/chat/completions`` and ``GET {base}/models`` with OpenAI shapes, so
this adapter only adds what differs:

* thinking control: Gemini reads ``reasoning_effort`` (not llama.cpp's ``chat_template_kwargs``);
* quota handling: a 429 ``RESOURCE_EXHAUSTED`` is a per-minute rate limit (retryable after the
  server's ``RetryInfo`` delay) or an exhausted daily quota (not retryable: the Router marks the
  provider down and falls back under the same requirements, e.g. to the local model);
* error bodies may be a one-element JSON list;
* model ids are listed as ``models/<id>``.

Nothing here decides whether Gemini may be used: the Router's policy (owner-authorized free tier)
and Guardian (``model.invoke`` + ``model.invoke_external``, audited) do.
"""

from __future__ import annotations

import re
from typing import Any

import httpx

from vector.providers.adapters.openai_compat import OpenAICompatibleProvider
from vector.providers.base import HEALTH_TIMEOUT_S
from vector.providers.errors import ErrorKind, ProviderError
from vector.providers.types import GenerationRequest, ModelInfo

DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai"
_DELAY = re.compile(r"^\s*(\d+(?:\.\d+)?)s\s*$")
# Bounds Gemini's constrained decoder compiles into states: with several bounded strings and
# arrays a schema is refused ("too many states for serving"; measured live with the mission
# planner's schema). They are dropped from what is sent; callers still validate the reply.
_BOUNDS = frozenset({"maxLength", "minLength", "maxItems", "minItems", "pattern"})


def serving_schema(schema: Any) -> Any:
    """``schema`` without length/count/pattern bounds, recursively (structure and enums kept)."""
    if isinstance(schema, dict):
        return {k: serving_schema(v) for k, v in schema.items() if k not in _BOUNDS}
    if isinstance(schema, list):
        return [serving_schema(v) for v in schema]
    return schema


def _first(body: Any) -> Any:
    return body[0] if isinstance(body, list) and body else body


def quota_detail(body: Any) -> tuple[str | None, float | None]:
    """(quota scope, retry delay in seconds) from a Gemini RESOURCE_EXHAUSTED error body.

    The scope is ``"daily"`` when any violated quota id names a per-day limit, ``"minute"`` when
    one names a per-minute limit, else None. The delay comes from ``google.rpc.RetryInfo``."""
    err = _first(body)
    err = err.get("error") if isinstance(err, dict) else None
    if not isinstance(err, dict):
        return None, None
    scope: str | None = None
    delay: float | None = None
    for d in err.get("details") or []:
        if not isinstance(d, dict):
            continue
        for v in d.get("violations") or []:
            qid = str(v.get("quotaId") or "") if isinstance(v, dict) else ""
            if "PerDay" in qid:
                scope = "daily"
            elif "PerMinute" in qid and scope is None:
                scope = "minute"
        m = _DELAY.match(str(d.get("retryDelay") or ""))
        if m:
            delay = float(m.group(1))
    return scope, delay


class GeminiProvider(OpenAICompatibleProvider):
    kind = "gemini"

    def __init__(self, **kwargs: Any) -> None:
        kwargs.setdefault("provider_id", "gemini")
        kwargs.setdefault("base_url", DEFAULT_BASE_URL)
        super().__init__(**kwargs)

    def _parse_error(self, status: int, body: Any) -> tuple[ErrorKind | None, str, str | None]:
        err = _first(body)
        if isinstance(err, dict) and isinstance(err.get("error"), dict):
            e = err["error"]
            code = e.get("status") or e.get("code")
            kind = None
            if code == "RESOURCE_EXHAUSTED" or status == 429:
                kind = ErrorKind.RATE_LIMITED
            elif code in ("UNAUTHENTICATED",) or status == 401:
                kind = ErrorKind.AUTHENTICATION
            elif code == "PERMISSION_DENIED":
                kind = ErrorKind.PERMISSION
            elif status == 404:
                kind = ErrorKind.NOT_FOUND
            return kind, str(e.get("message") or code), str(code) if code is not None else None
        return super()._parse_error(status, body)

    def _error_from_response(self, response: httpx.Response, raw: bytes) -> ProviderError:
        exc = super()._error_from_response(response, raw)
        if exc.kind is not ErrorKind.RATE_LIMITED:
            return exc
        try:
            import json

            body: Any = json.loads(raw) if raw else None
        except ValueError:
            body = None
        scope, delay = quota_detail(body)
        if scope == "daily":
            # waiting will not help today: let the Router fall back at once
            exc.code, exc.retryable, exc.retry_after = "quota_exhausted_daily", False, None
        else:
            exc.code = "rate_limited_minute" if scope == "minute" else (exc.code or "rate_limited")
            if delay is not None:
                exc.retry_after = delay
        return exc

    def _body(self, request: GenerationRequest, *, stream: bool) -> dict[str, Any]:
        body = super()._body(request, stream=stream)
        body.pop("chat_template_kwargs", None)
        body.pop("seed", None)  # not part of Gemini's compatible subset
        fmt = body.get("response_format")
        if isinstance(fmt, dict) and isinstance(fmt.get("json_schema"), dict):
            js = fmt["json_schema"]
            js["schema"] = serving_schema(js.get("schema"))
        if request.thinking is not None:
            # False: answer directly (lowest effort); True: let the model think
            body["reasoning_effort"] = "medium" if request.thinking else "low"
        return body

    async def list_models(self) -> list[ModelInfo]:
        data, _ = await self._json("GET", "/models", read_timeout_s=HEALTH_TIMEOUT_S)
        items = data.get("data", []) if isinstance(data, dict) else []
        return [
            ModelInfo(
                provider=self.id, id=str(i["id"]).removeprefix("models/"), source="discovered"
            )
            for i in items
            if isinstance(i, dict) and i.get("id")
        ]

    def describe(self) -> dict[str, Any]:
        return {
            **super().describe(),
            "kind": self.kind,
            "tier": "free (owner-authorized; Google may use free-tier data)",
        }
