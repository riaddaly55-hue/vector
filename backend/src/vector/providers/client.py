"""ModelClient: the single entry point the Core uses to talk to models.

It adds what no adapter should own: authorization before any network call, deadlines,
cancellation semantics and usage accounting. It does not choose models (that is the Router).
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import AsyncIterator, Callable

from vector.providers.catalog import ModelCatalog
from vector.providers.errors import ErrorKind, ProviderError
from vector.providers.registry import ProviderRegistry
from vector.providers.types import (
    GenerationRequest,
    GenerationResult,
    StreamEnd,
    StreamEvent,
    TokenUsage,
)
from vector.providers.usage import UsageSink, build_record

# (actor, provider_id, model) -> None; raises to refuse. Wired to Guardian by the gateway.
# An authorizer may also accept ``approval_id=``: the id of a user-approved, single-use Guardian
# approval for exactly this call (it is consumed; a different call cannot use it).
Authorizer = Callable[..., None]


class ModelClient:
    def __init__(
        self,
        registry: ProviderRegistry,
        catalog: ModelCatalog,
        *,
        authorize: Authorizer,
        usage_sink: UsageSink | None = None,
    ) -> None:
        self.registry = registry
        self.catalog = catalog
        self._authorize = authorize
        self._sink = usage_sink

    def _check(
        self,
        actor: str,
        provider_id: str,
        request: GenerationRequest,
        approval_id: str | None = None,
    ) -> None:
        self.registry.get(provider_id)  # NOT_CONFIGURED before asking Guardian
        try:
            if approval_id is None:
                self._authorize(actor, provider_id, request.model)
            else:
                self._authorize(actor, provider_id, request.model, approval_id=approval_id)
        except ProviderError:
            raise
        except Exception as exc:
            raise ProviderError(ErrorKind.FORBIDDEN, str(exc), provider=provider_id) from exc

    def _record(
        self,
        provider_id: str,
        request: GenerationRequest,
        operation: str,
        status: str,
        started: float,
        usage: TokenUsage,
        *,
        error_kind: str | None = None,
        request_id: str | None = None,
        conversation_id: str | None = None,
        model: str | None = None,
        routing_decision_id: str | None = None,
    ) -> None:
        if self._sink is None:
            return
        info = self.catalog.get(provider_id, request.model)
        self._sink(
            build_record(
                provider=provider_id,
                model=model or request.model,
                operation=operation,
                status=status,
                usage=usage,
                duration_ms=int((time.monotonic() - started) * 1000),
                pricing=info.pricing if info else None,
                error_kind=error_kind,
                request_id=request_id,
                conversation_id=conversation_id,
                routing_decision_id=routing_decision_id,
            )
        )

    async def generate(
        self,
        provider_id: str,
        request: GenerationRequest,
        *,
        actor: str = "user:owner",
        conversation_id: str | None = None,
        routing_decision_id: str | None = None,
        approval_id: str | None = None,
    ) -> GenerationResult:
        self._check(actor, provider_id, request, approval_id)
        provider = self.registry.get(provider_id)
        deadline = request.timeout_s or getattr(provider, "timeout_s", 120.0)
        started = time.monotonic()
        try:
            async with asyncio.timeout(deadline):
                result = await provider.generate(request)
        except TimeoutError as exc:
            self._record(
                provider_id,
                request,
                "generate",
                "error",
                started,
                TokenUsage(),
                error_kind=ErrorKind.TIMEOUT.value,
                conversation_id=conversation_id,
                routing_decision_id=routing_decision_id,
            )
            raise ProviderError(
                ErrorKind.TIMEOUT, f"no response within {deadline:.0f}s", provider=provider_id
            ) from exc
        except ProviderError as exc:
            self._record(
                provider_id,
                request,
                "generate",
                "error",
                started,
                TokenUsage(),
                error_kind=exc.kind.value,
                conversation_id=conversation_id,
                routing_decision_id=routing_decision_id,
            )
            raise
        except asyncio.CancelledError:
            self._record(
                provider_id,
                request,
                "generate",
                "cancelled",
                started,
                TokenUsage(),
                error_kind=ErrorKind.CANCELLED.value,
                conversation_id=conversation_id,
                routing_decision_id=routing_decision_id,
            )
            raise
        self._record(
            provider_id,
            request,
            "generate",
            "ok",
            started,
            result.usage,
            request_id=result.request_id,
            conversation_id=conversation_id,
            model=result.model,
            routing_decision_id=routing_decision_id,
        )
        return result

    async def stream(
        self,
        provider_id: str,
        request: GenerationRequest,
        *,
        actor: str = "user:owner",
        conversation_id: str | None = None,
        routing_decision_id: str | None = None,
    ) -> AsyncIterator[StreamEvent]:
        """Stream text deltas then one ``StreamEnd``.

        Authorization happens before the first event is produced. Stopping iteration early
        (``aclose()``) or cancelling the consuming task closes the HTTP stream and records
        the request as cancelled.
        """
        self._check(actor, provider_id, request)
        provider = self.registry.get(provider_id)
        started = time.monotonic()
        status: str = "cancelled"
        error_kind: str | None = ErrorKind.CANCELLED.value
        end: GenerationResult | None = None
        upstream = provider.stream(request)
        try:
            async for event in upstream:
                if isinstance(event, StreamEnd):
                    end = event.result
                    status, error_kind = "ok", None
                yield event
        except ProviderError as exc:
            status, error_kind = "error", exc.kind.value
            raise
        finally:
            with contextlib.suppress(Exception):
                await upstream.aclose()  # type: ignore[attr-defined]
            self._record(
                provider_id,
                request,
                "stream",
                status,
                started,
                end.usage if end else TokenUsage(),
                error_kind=error_kind,
                request_id=end.request_id if end else None,
                conversation_id=conversation_id,
                model=end.model if end else None,
                routing_decision_id=routing_decision_id,
            )

    async def refresh_models(self, provider_id: str) -> int:
        """Discover a provider's models (free listing calls only) into the catalog."""
        models = await self.registry.get(provider_id).list_models()
        self.catalog.merge_discovered(provider_id, models)
        return len(models)
