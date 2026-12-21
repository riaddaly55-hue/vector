"""ModelRouter: evaluate -> reserve budget -> call through ModelClient -> controlled fallback.

Fallback chain on a failed attempt:
  1. classify the failure; Guardian refusals, invalid requests and cancellations stop here;
  2.-5. re-evaluate the SAME request (same role, same minimum level, same privacy, cost
     and context rules) with the failed model excluded and, for non-public data, the
     original provider pinned unless cross-provider fallback was explicitly allowed;
  6. use the next eligible model, or fail with the full explanation.
Quality is never downgraded: a fallback must meet exactly the original requirements.
"""

from __future__ import annotations

import asyncio
import threading
import uuid
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import ROUND_CEILING
from typing import Any

from vector.persistence.models import BudgetReservation, RoutingDecisionRecord
from vector.persistence.ports import Store
from vector.providers.capabilities import Role
from vector.providers.client import ModelClient
from vector.providers.errors import ErrorKind, ProviderError
from vector.providers.types import ChatMessage, GenerationRequest, GenerationResult, TextDelta
from vector.providers.usage import estimate_cost
from vector.router.budget import BudgetExceeded, BudgetManager
from vector.router.candidates import Candidate, LocalityConfig, build_candidates
from vector.router.engine import evaluate, worst_case_micros
from vector.router.policy import RoutingPolicy, micros_to_usd
from vector.router.types import TASK_ROLES, CandidateView, Evaluation, RouteRequest

# The router must not retry around these: the request itself is not acceptable.
NO_FALLBACK = frozenset({ErrorKind.FORBIDDEN, ErrorKind.INVALID_REQUEST, ErrorKind.CANCELLED})
# The provider as a whole looks unhealthy: skip it for failure_ttl_s.
PROVIDER_DOWN = frozenset(
    {
        ErrorKind.AUTHENTICATION,
        ErrorKind.PERMISSION,
        ErrorKind.NOT_CONFIGURED,
        ErrorKind.RATE_LIMITED,
        ErrorKind.OVERLOADED,
        ErrorKind.SERVER,
        ErrorKind.UNAVAILABLE,
        ErrorKind.NETWORK,
        ErrorKind.TIMEOUT,
    }
)
# The provider provably did no billable work: release the hold. Anything else (timeouts,
# dropped connections, server errors...) may have been billed, so the full hold is charged.
NOT_BILLED = frozenset(
    {
        ErrorKind.NOT_CONFIGURED,
        ErrorKind.FORBIDDEN,
        ErrorKind.AUTHENTICATION,
        ErrorKind.PERMISSION,
        ErrorKind.RATE_LIMITED,
        ErrorKind.OVERLOADED,
        ErrorKind.INVALID_REQUEST,
        ErrorKind.NOT_FOUND,
    }
)
MAX_ATTEMPTS = 3
MESSAGE_OVERHEAD_TOKENS = 8


class RoutingError(Exception):
    def __init__(self, code: str, message: str, decision_id: str) -> None:
        super().__init__(message)
        self.code = code
        self.decision_id = decision_id

    def to_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": str(self), "decision_id": self.decision_id}


@dataclass
class RoutedResult:
    result: GenerationResult
    decision_id: str
    provider: str
    model: str
    attempts: list[dict[str, Any]] = field(default_factory=list)


class StreamIncomplete(Exception):
    """A stream failed after output was delivered. ``partial_text`` is what the user saw."""

    def __init__(
        self, partial_text: str, decision_id: str, provider: str, model: str, error_kind: str
    ) -> None:
        super().__init__(f"stream from {provider}/{model} ended early ({error_kind})")
        self.partial_text = partial_text
        self.decision_id = decision_id
        self.provider = provider
        self.model = model
        self.error_kind = error_kind


@dataclass(frozen=True)
class RouteAttempt:
    """Emitted before each attempt starts streaming (never after output began)."""

    decision_id: str
    attempt: int
    provider: str
    model: str
    reason: str
    fallback: bool
    # where the prompt goes: False when the model runs off this device (a hosted provider)
    local: bool = True
    cost_eligibility: str = ""


@dataclass(frozen=True)
class RoutedStreamEnd:
    routed: RoutedResult


@dataclass
class _Run:
    request: RouteRequest
    record: RoutingDecisionRecord
    first: Evaluation
    exclude: set[str] = field(default_factory=set)
    origin: str | None = None

    @property
    def detail(self) -> dict[str, Any]:
        return self.record.detail

    @property
    def attempts(self) -> list[dict[str, Any]]:
        return self.detail["attempts"]  # type: ignore[no-any-return]

    @property
    def fallbacks(self) -> list[dict[str, Any]]:
        return self.detail["fallbacks"]  # type: ignore[no-any-return]


def _generation(
    model: str,
    messages: Sequence[ChatMessage],
    system: str | None,
    request: RouteRequest,
    timeout_s: float | None,
    response_schema: dict[str, Any] | None = None,
    deterministic: bool = False,
    thinking: bool | None = None,
) -> GenerationRequest:
    return GenerationRequest(
        model=model,
        messages=tuple(messages),
        system=system,
        max_tokens=request.max_output_tokens,
        timeout_s=timeout_s,
        response_schema=response_schema,
        deterministic=deterministic,
        thinking=thinking,
    )


def input_token_bound(messages: Sequence[ChatMessage], system: str | None) -> int:
    """An upper bound on input tokens without a tokenizer: one token never spans less than
    one byte of UTF-8, plus a fixed per-message allowance for role/format tokens."""
    total = len((system or "").encode()) + MESSAGE_OVERHEAD_TOKENS
    for m in messages:
        total += len(m.content.encode()) + MESSAGE_OVERHEAD_TOKENS
    return total


def _now() -> datetime:
    return datetime.now(UTC)


class ModelRouter:
    def __init__(
        self,
        *,
        client: ModelClient,
        store: Store,
        policy: RoutingPolicy,
        locality: LocalityConfig,
        clock: Callable[[], datetime] = _now,
    ) -> None:
        self.client = client
        self.store = store
        self.policy = policy
        self.locality = locality
        self.budget = BudgetManager(store, policy, clock=clock)
        self._clock = clock
        self._failures: dict[str, tuple[datetime, str]] = {}
        self._lock = threading.Lock()

    # ---- evaluation -------------------------------------------------------------------

    def candidates(self) -> list[Candidate]:
        with self._lock:
            failures = dict(self._failures)
        return build_candidates(
            self.client.catalog,
            self.client.registry,
            self.locality,
            failures=failures,
            failure_ttl_s=self.policy.failure_ttl_s,
            now=self._clock(),
        )

    def evaluate(
        self,
        request: RouteRequest,
        *,
        origin_provider: str | None = None,
        exclude: frozenset[str] = frozenset(),
    ) -> Evaluation:
        return evaluate(
            request,
            self.candidates(),
            self.policy,
            self.budget.view(),
            origin_provider=origin_provider,
            exclude=exclude,
        )

    def route(self, request: RouteRequest) -> RoutingDecisionRecord:
        """Dry run: decide and record, call nothing."""
        ev = self.evaluate(request)
        record = self._record(request, ev, dry_run=True, outcome="dry_run")
        with self.store.transaction() as uow:
            uow.routing.insert(record)
        return record

    def _record(
        self, request: RouteRequest, ev: Evaluation, *, dry_run: bool, outcome: str
    ) -> RoutingDecisionRecord:
        sel = ev.selected
        return RoutingDecisionRecord(
            id=str(uuid.uuid4()),
            created_at=self._clock(),
            dry_run=dry_run,
            task_category=request.task.value,
            status=ev.status,
            selected_provider=sel.provider if sel else None,
            selected_model=sel.model if sel else None,
            reason=ev.reason,
            outcome=outcome,
            detail={
                "request": request.model_dump(mode="json"),
                "evaluation": ev.model_dump(mode="json"),
                "budget": self.budget.view().model_dump(mode="json"),
                "policy": self.policy.public_view(),
                "attempts": [],
                "fallbacks": [],
            },
        )

    # ---- execution --------------------------------------------------------------------

    def _mark_failed(self, key: str, kind: ErrorKind, label: str | None = None) -> None:
        """``key`` is a provider id, or ``provider/model`` for a failure of one model;
        ``label`` overrides the recorded kind (``quota_daily``: cooled down until the reset)."""
        with self._lock:
            self._failures[key] = (self._clock(), label or kind.value)

    def _save(self, record: RoutingDecisionRecord, **changes: Any) -> RoutingDecisionRecord:
        updated = record.model_copy(update=changes)
        with self.store.transaction() as uow:
            uow.routing.update(updated)
        return updated

    def _start(
        self, request: RouteRequest, messages: Sequence[ChatMessage], system: str | None
    ) -> _Run:
        # Size limits come from the actual content, never from an optimistic caller estimate.
        bound = input_token_bound(messages, system)
        request = request.model_copy(update={"input_tokens": max(request.input_tokens, bound)})
        ev = self.evaluate(request)
        record = self._record(request, ev, dry_run=False, outcome="pending")
        with self.store.transaction() as uow:
            uow.routing.insert(record)
        return _Run(request=request, record=record, first=ev)

    def _thinking(
        self, request: RouteRequest, sel: CandidateView, entry: dict[str, Any]
    ) -> bool | None:
        """The hidden-reasoning setting to send: only to models that declare the switch."""
        if request.thinking is None:
            return None
        info = self.client.catalog.get(sel.provider, sel.model)
        if info is None or not info.thinking_switch:
            return None
        entry["thinking"] = request.thinking
        return request.thinking

    def _select(self, run: _Run, attempt: int) -> tuple[CandidateView, Candidate, dict[str, Any]]:
        """Steps 2-6 of the fallback chain: re-evaluate under the original requirements."""
        if attempt == 0:
            ev = run.first
        else:
            ev = self.evaluate(
                run.request, origin_provider=run.origin, exclude=frozenset(run.exclude)
            )
            run.fallbacks.append(
                {
                    "after": run.attempts[-1],
                    "status": ev.status,
                    "selected": ev.selected.model_dump(mode="json") if ev.selected else None,
                    "reason": ev.reason,
                    "rejected": [r.model_dump(mode="json") for r in ev.rejected],
                }
            )
        sel = ev.selected
        if sel is None:
            run.record = self._save(
                run.record, outcome="failed", reason=ev.reason, detail=run.detail
            )
            code = "no_eligible_model" if not run.attempts else "fallback_exhausted"
            raise RoutingError(code, ev.reason, run.record.id)
        key = f"{sel.provider}/{sel.model}"
        candidate = next(c for c in self.candidates() if c.key == key)
        entry: dict[str, Any] = {"provider": sel.provider, "model": sel.model}
        run.attempts.append(entry)
        return sel, candidate, entry

    def _reserve(
        self, run: _Run, sel: CandidateView, candidate: Candidate, entry: dict[str, Any]
    ) -> tuple[bool, BudgetReservation | None]:
        try:
            hold = self.budget.reserve(
                decision_id=run.record.id,
                provider=sel.provider,
                model=sel.model,
                eligibility=sel.cost_eligibility,
                amount_micros=worst_case_micros(candidate, run.request),
            )
        except BudgetExceeded as exc:
            entry.update(status="budget_refused", code=exc.code, detail=exc.detail)
            run.exclude.add(candidate.key)
            return False, None
        entry["reservation"] = hold.id if hold else None
        entry["reserved_usd"] = (
            micros_to_usd(hold.amount_micros) if hold and hold.amount_micros else None
        )
        return True, hold

    def _failed_before_output(
        self,
        run: _Run,
        sel: CandidateView,
        candidate: Candidate,
        entry: dict[str, Any],
        hold: BudgetReservation | None,
        exc: ProviderError,
    ) -> None:
        """Step 1: classify. Raises when the request must not fall back."""
        entry.update(status="error", error_kind=exc.kind.value, detail=str(exc)[:300])
        if hold is not None:
            s = (
                self.budget.release(hold, basis=exc.kind.value)
                if exc.kind in NOT_BILLED
                else self.budget.settle(hold, actual_micros=None, basis=exc.kind.value)
            )
            entry["budget"] = s.reservation.status
        if exc.kind in NO_FALLBACK:
            outcome = "refused" if exc.kind is ErrorKind.FORBIDDEN else "failed"
            run.record = self._save(run.record, outcome=outcome, detail=run.detail)
            raise exc
        if exc.kind is ErrorKind.RATE_LIMITED:
            # rate limits are per model (Gemini's free tier gives each model its own per-minute
            # and per-day quota): cool down this model only, the provider's others stay usable
            # a used-up daily quota stays cooled down until the quota resets
            daily = getattr(exc, "code", None) == "quota_exhausted_daily"
            self._mark_failed(
                f"{sel.provider}/{sel.model}", exc.kind, "quota_daily" if daily else None
            )
        elif exc.kind in PROVIDER_DOWN:
            self._mark_failed(sel.provider, exc.kind)
        run.exclude.add(candidate.key)

    def _interrupted(
        self,
        run: _Run,
        entry: dict[str, Any],
        hold: BudgetReservation | None,
        *,
        status: str,
        outcome: str,
        detail: str,
    ) -> None:
        """The request may have been processed (and billed): charge the full hold."""
        entry.update(status=status, detail=detail[:300])
        if hold is not None:
            s = self.budget.settle(hold, actual_micros=None, basis=f"{status}: {detail}"[:200])
            entry["budget"] = s.reservation.status
        run.record = self._save(run.record, outcome=outcome, detail=run.detail)

    def _succeeded(
        self,
        run: _Run,
        sel: CandidateView,
        candidate: Candidate,
        entry: dict[str, Any],
        hold: BudgetReservation | None,
        result: GenerationResult,
    ) -> RoutedResult:
        status, amount = estimate_cost(result.usage, candidate.model.pricing)
        actual = (
            int((amount * 1_000_000).to_integral_value(rounding=ROUND_CEILING))
            if amount is not None
            else (0 if sel.cost_eligibility in ("free_local", "owner_free_tier") else None)
        )
        entry.update(
            status="ok",
            usage=result.usage.model_dump(mode="json"),
            stop_reason=result.stop_reason,
            cost_status=sel.cost_eligibility
            if sel.cost_eligibility in ("free_local", "owner_free_tier")
            else status,
            cost_usd=micros_to_usd(actual) if actual is not None else None,
        )
        if hold is not None:
            s = self.budget.settle(
                hold,
                actual_micros=actual,
                basis="provider-reported tokens x sourced price"
                if actual is not None
                else "usage or price unknown",
            )
            entry["budget"] = s.reservation.status
            entry["overage_usd"] = micros_to_usd(s.overage_micros) if s.overage_micros else None
        run.record = self._save(
            run.record,
            outcome="succeeded",
            selected_provider=sel.provider,
            selected_model=sel.model,
            detail=run.detail,
        )
        return RoutedResult(result, run.record.id, sel.provider, sel.model, run.attempts)

    def _exhausted(self, run: _Run) -> RoutingError:
        run.record = self._save(run.record, outcome="failed", detail=run.detail)
        return RoutingError(
            "attempts_exhausted", f"gave up after {MAX_ATTEMPTS} attempts", run.record.id
        )

    async def generate(
        self,
        request: RouteRequest,
        messages: Sequence[ChatMessage],
        *,
        system: str | None = None,
        actor: str = "user:owner",
        conversation_id: str | None = None,
        timeout_s: float | None = None,
        response_schema: dict[str, Any] | None = None,
        approval_id: str | None = None,
        deterministic: bool = False,
    ) -> RoutedResult:
        """``approval_id``: a user-approved Guardian approval for this exact call (actor,
        provider, model); it is consumed by the first attempt that reaches the provider."""
        run = self._start(request, messages, system)
        for attempt in range(MAX_ATTEMPTS):
            sel, candidate, entry = self._select(run, attempt)
            reserved, hold = self._reserve(run, sel, candidate, entry)
            if not reserved:
                continue
            gen = _generation(
                sel.model,
                messages,
                system,
                run.request,
                timeout_s,
                response_schema,
                deterministic,
                self._thinking(run.request, sel, entry),
            )
            run.origin = run.origin or sel.provider  # data is about to be sent to it
            try:
                result = await self.client.generate(
                    sel.provider,
                    gen,
                    actor=actor,
                    conversation_id=conversation_id,
                    routing_decision_id=run.record.id,
                    approval_id=approval_id,
                )
            except ProviderError as exc:
                self._failed_before_output(run, sel, candidate, entry, hold, exc)
                continue
            except (asyncio.CancelledError, Exception) as exc:
                self._interrupted(
                    run,
                    entry,
                    hold,
                    status="cancelled",
                    outcome="failed",
                    detail=type(exc).__name__,
                )
                raise
            return self._succeeded(run, sel, candidate, entry, hold, result)
        raise self._exhausted(run)

    async def stream(
        self,
        request: RouteRequest,
        messages: Sequence[ChatMessage],
        *,
        system: str | None = None,
        actor: str = "user:owner",
        conversation_id: str | None = None,
        timeout_s: float | None = None,
    ) -> AsyncIterator[RouteAttempt | TextDelta | RoutedStreamEnd]:
        """Stream a routed request.

        Fallback is allowed only until the first non-empty text delta has been yielded.
        After that, a failure ends the stream with ``StreamIncomplete`` (carrying the partial
        text); the router never switches models and appends a second model's answer.
        """
        run = self._start(request, messages, system)
        for attempt in range(MAX_ATTEMPTS):
            sel, candidate, entry = self._select(run, attempt)
            reserved, hold = self._reserve(run, sel, candidate, entry)
            if not reserved:
                continue
            yield RouteAttempt(
                decision_id=run.record.id,
                attempt=attempt + 1,
                provider=sel.provider,
                model=sel.model,
                reason=run.first.reason if attempt == 0 else run.fallbacks[-1]["reason"],
                fallback=attempt > 0,
                local=sel.local,
                cost_eligibility=sel.cost_eligibility,
            )
            gen = _generation(
                sel.model,
                messages,
                system,
                run.request,
                timeout_s,
                thinking=self._thinking(run.request, sel, entry),
            )
            run.origin = run.origin or sel.provider
            parts: list[str] = []
            end: GenerationResult | None = None
            upstream = self.client.stream(
                sel.provider,
                gen,
                actor=actor,
                conversation_id=conversation_id,
                routing_decision_id=run.record.id,
            )
            try:
                async for event in upstream:
                    if isinstance(event, TextDelta):
                        if event.text:
                            parts.append(event.text)
                            yield event
                    else:
                        end = event.result
                if end is None:
                    raise ProviderError(
                        ErrorKind.PROTOCOL,
                        "stream ended without a final event",
                        provider=sel.provider,
                    )
            except ProviderError as exc:
                if parts:
                    entry["delivered_chars"] = sum(len(p) for p in parts)
                    self._interrupted(
                        run,
                        entry,
                        hold,
                        status="incomplete",
                        outcome="incomplete",
                        detail=f"{exc.kind.value}: {exc}",
                    )
                    raise StreamIncomplete(
                        "".join(parts), run.record.id, sel.provider, sel.model, exc.kind.value
                    ) from exc
                self._failed_before_output(run, sel, candidate, entry, hold, exc)
                continue
            except (asyncio.CancelledError, GeneratorExit) as exc:
                entry["delivered_chars"] = sum(len(p) for p in parts)
                self._interrupted(
                    run,
                    entry,
                    hold,
                    status="cancelled",
                    outcome="cancelled",
                    detail=type(exc).__name__,
                )
                raise
            except Exception as exc:
                self._interrupted(
                    run,
                    entry,
                    hold,
                    status="crashed",
                    outcome="failed",
                    detail=type(exc).__name__,
                )
                raise
            finally:
                await upstream.aclose()  # type: ignore[attr-defined]
            routed = self._succeeded(run, sel, candidate, entry, hold, end)
            yield RoutedStreamEnd(routed)
            return
        raise self._exhausted(run)

    # ---- transparency -----------------------------------------------------------------

    def decisions(self, *, limit: int = 50, offset: int = 0) -> list[RoutingDecisionRecord]:
        with self.store.read() as uow:
            return list(uow.routing.list(limit=limit, offset=offset))

    def decision(self, decision_id: str) -> RoutingDecisionRecord | None:
        with self.store.read() as uow:
            return uow.routing.get(decision_id)

    def roles(self) -> dict[str, Any]:
        models = self.client.catalog.list()
        configured = set(self.client.registry.ids())
        tasks = {t.value: r.value for t, r in TASK_ROLES.items()}
        out = []
        for role in Role:
            claims = []
            for m in models:
                c = m.claim(role)
                if c is not None:
                    claims.append(
                        {
                            "provider": m.provider,
                            "model": m.id,
                            "provider_configured": m.provider in configured,
                            "level": int(c.level),
                            "evidence": c.evidence.model_dump(mode="json"),
                        }
                    )
            out.append(
                {
                    "role": role.value,
                    "tasks": [t for t, r in tasks.items() if r == role.value],
                    "declared_by": claims,
                }
            )
        return {
            "levels": {"1": "basic", "2": "standard", "3": "advanced"},
            "note": "a model has a role only if it declares it with evidence; nothing is "
            "inferred from model names",
            "items": out,
        }


__all__ = [
    "ModelRouter",
    "RouteAttempt",
    "RoutedResult",
    "RoutedStreamEnd",
    "RoutingError",
    "StreamIncomplete",
    "input_token_bound",
]
