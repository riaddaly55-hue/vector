"""Provider port and the shared HTTP machinery every adapter uses.

``Provider`` is the interface the rest of V.E.C.T.O.R. sees. ``HTTPProvider`` adds bounded
retries, timeouts, error normalisation and secret scrubbing so adapters only translate
wire formats.
"""

from __future__ import annotations

import abc
import asyncio
import email.utils
import json
import logging
import random
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

import httpx
from pydantic import SecretStr

from vector.kernel.config import is_loopback_host
from vector.kernel.redaction import REDACTED
from vector.providers.errors import RETRYABLE, ErrorKind, ProviderError, kind_for_status
from vector.providers.types import (
    GenerationRequest,
    GenerationResult,
    HealthStatus,
    ModelInfo,
    StreamEvent,
)

log = logging.getLogger(__name__)

MAX_RETRY_WAIT_S = 20.0
CONNECT_TIMEOUT_S = 5.0
HEALTH_TIMEOUT_S = 10.0
MAX_ERROR_BODY = 16_384
MAX_LINE = 4 * 1024 * 1024  # longest SSE/NDJSON line accepted (defends against runaway bodies)

Sleep = Callable[[float], Awaitable[None]]


class Provider(abc.ABC):
    """A source of model completions. Implementations must be independently replaceable."""

    id: str
    kind: str
    local: bool = False

    @abc.abstractmethod
    async def list_models(self) -> list[ModelInfo]: ...

    @abc.abstractmethod
    async def health(self) -> HealthStatus: ...

    @abc.abstractmethod
    async def generate(self, request: GenerationRequest) -> GenerationResult: ...

    @abc.abstractmethod
    def stream(self, request: GenerationRequest) -> AsyncIterator[StreamEvent]: ...

    @abc.abstractmethod
    def describe(self) -> dict[str, Any]:
        """Public, secret-free description (shown in the API and HUD)."""

    async def aclose(self) -> None:  # noqa: B027 - optional hook
        pass


class HTTPProvider(Provider):
    def __init__(
        self,
        *,
        provider_id: str,
        base_url: str,
        secret: SecretStr | None = None,
        timeout_s: float = 120.0,
        max_retries: int = 2,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self.id = provider_id
        self.base_url = base_url.rstrip("/")
        self._secret = secret
        self.timeout_s = timeout_s
        self.max_retries = max_retries
        self._sleep = sleep
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            transport=transport,
            timeout=self._timeout(timeout_s),
            follow_redirects=False,  # never forward credentials to another host
            # Local servers (Ollama, vLLM on this machine) must not be sent through a proxy.
            trust_env=not is_loopback_host(httpx.URL(self.base_url).host),
            headers={"user-agent": "vector-platform"},
        )

    # ---- hooks for adapters ----------------------------------------------------------

    @abc.abstractmethod
    def _auth_headers(self) -> dict[str, str]: ...

    def _parse_error(self, status: int, body: Any) -> tuple[ErrorKind | None, str, str | None]:
        """Return (kind override, message, provider error code) from an error body."""
        if isinstance(body, dict):
            err = body.get("error", body)
            if isinstance(err, dict):
                return None, str(err.get("message") or err), _str_or_none(err.get("code"))
            if isinstance(err, str):
                return None, err, None
        return None, f"HTTP {status}", None

    # ---- shared machinery ------------------------------------------------------------

    @staticmethod
    def _timeout(read_s: float) -> httpx.Timeout:
        return httpx.Timeout(connect=CONNECT_TIMEOUT_S, read=read_s, write=30.0, pool=5.0)

    def scrub(self, text: str) -> str:
        if self._secret is not None:
            value = self._secret.get_secret_value()
            if value:
                text = text.replace(value, REDACTED)
        return text

    def error(self, kind: ErrorKind, message: str, **extra: Any) -> ProviderError:
        return ProviderError(kind, self.scrub(message), provider=self.id, **extra)

    def _error_from_response(self, response: httpx.Response, raw: bytes) -> ProviderError:
        try:
            body: Any = json.loads(raw[:MAX_ERROR_BODY]) if raw else None
        except ValueError:
            body = raw[:500].decode("utf-8", "replace")
        override, message, code = self._parse_error(response.status_code, body)
        kind = override or kind_for_status(response.status_code)
        retryable = kind in RETRYABLE
        if code == "enforced_spend_limit_reached":  # a spend cap, not a transient limit
            retryable = False
        return self.error(
            kind,
            message,
            status_code=response.status_code,
            retryable=retryable,
            retry_after=_retry_after(response.headers.get("retry-after")),
            code=code,
        )

    def _backoff(self, attempt: int, retry_after: float | None) -> float:
        if retry_after is not None:
            return min(max(retry_after, 0.0), MAX_RETRY_WAIT_S)
        jitter = 0.5 + random.random()  # noqa: S311 - not security sensitive
        return float(min(0.5 * (2**attempt) * jitter, 8.0))

    async def _send(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        read_timeout_s: float | None = None,
        stream: bool = False,
    ) -> httpx.Response:
        """Send with bounded retries. Only connection failures and 429/5xx are retried."""
        headers = {**self._auth_headers()}
        if json_body is not None:
            headers["content-type"] = "application/json"
        attempt = 0
        while True:
            request = self._client.build_request(
                method,
                path,
                json=json_body,
                params=params,
                headers=headers,
                timeout=self._timeout(read_timeout_s or self.timeout_s),
            )
            try:
                response = await self._client.send(request, stream=stream)
            except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as exc:
                err = self.error(
                    ErrorKind.UNAVAILABLE,
                    f"cannot connect to {self.base_url}: {type(exc).__name__}",
                    retryable=True,
                )
            except httpx.TimeoutException as exc:
                # Read/write timeout: the request may have been processed; never retried.
                raise self.error(ErrorKind.TIMEOUT, f"timed out ({type(exc).__name__})") from exc
            except httpx.TransportError as exc:
                raise self.error(ErrorKind.NETWORK, f"{type(exc).__name__}: {exc}") from exc
            else:
                if response.status_code < 400:
                    return response
                raw = await response.aread()
                await response.aclose()
                err = self._error_from_response(response, raw)
            if not err.retryable or attempt >= self.max_retries:
                raise err
            delay = self._backoff(attempt, err.retry_after)
            log.info(
                "provider %s: %s, retry %d/%d in %.1fs",
                self.id,
                err.kind.value,
                attempt + 1,
                self.max_retries,
                delay,
            )
            attempt += 1
            await self._sleep(delay)

    async def _json(self, method: str, path: str, **kwargs: Any) -> tuple[Any, httpx.Response]:
        response = await self._send(method, path, **kwargs)
        try:
            return response.json(), response
        except ValueError as exc:
            raise self.error(ErrorKind.PROTOCOL, "response is not valid JSON") from exc

    async def _lines(self, response: httpx.Response) -> AsyncIterator[str]:
        """Yield response lines, mapping transport failures to normalized errors."""
        try:
            async for line in response.aiter_lines():
                if len(line) > MAX_LINE:
                    raise self.error(ErrorKind.PROTOCOL, "stream line exceeds size limit")
                yield line
        except httpx.TimeoutException as exc:
            raise self.error(ErrorKind.TIMEOUT, "stream idle timeout") from exc
        except httpx.TransportError as exc:
            raise self.error(
                ErrorKind.NETWORK, f"stream interrupted: {type(exc).__name__}"
            ) from exc

    async def _sse(self, response: httpx.Response) -> AsyncIterator[tuple[str, str]]:
        """Parse Server-Sent Events into (event, data) pairs."""
        event: str = "message"
        data: list[str] = []
        async for line in self._lines(response):
            if line == "":
                if data:
                    yield event, "\n".join(data)
                event, data = "message", []
            elif line.startswith(":"):
                continue
            else:
                field, _, value = line.partition(":")
                value = value.removeprefix(" ")
                if field == "event":
                    event = value
                elif field == "data":
                    data.append(value)
        if data:
            yield event, "\n".join(data)

    def _decode(self, data: str) -> dict[str, Any]:
        try:
            obj = json.loads(data)
        except ValueError as exc:
            raise self.error(ErrorKind.PROTOCOL, "malformed event in stream") from exc
        if not isinstance(obj, dict):
            raise self.error(ErrorKind.PROTOCOL, "unexpected event shape in stream")
        return obj

    async def _timed_health(self, probe: Callable[[], Awaitable[str]]) -> HealthStatus:
        start = time.monotonic()
        now = datetime.now(UTC)
        try:
            detail = await probe()
        except ProviderError as exc:
            state = (
                "unavailable"
                if exc.kind in {ErrorKind.UNAVAILABLE, ErrorKind.TIMEOUT, ErrorKind.NETWORK}
                else "error"
            )
            return HealthStatus(provider=self.id, state=state, detail=exc.message, checked_at=now)
        latency = int((time.monotonic() - start) * 1000)
        return HealthStatus(
            provider=self.id,
            state="available",
            detail=detail,
            latency_ms=latency,
            checked_at=now,
        )

    def _public_url(self) -> str:
        # base_url is validated to contain no credentials or query; still show host only.
        url = httpx.URL(self.base_url)
        port = f":{url.port}" if url.port else ""
        return f"{url.scheme}://{url.host}{port}"

    async def aclose(self) -> None:
        await self._client.aclose()


def _str_or_none(value: Any) -> str | None:
    return None if value is None else str(value)[:100]


def _retry_after(header: str | None) -> float | None:
    if not header:
        return None
    try:
        return float(header)
    except ValueError:
        pass
    try:
        when = email.utils.parsedate_to_datetime(header)
    except (TypeError, ValueError):
        return None
    return max(0.0, (when - datetime.now(UTC)).total_seconds())
