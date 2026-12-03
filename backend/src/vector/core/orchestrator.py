"""Core orchestrator: one user request -> understood, contextualised, routed, streamed,
verified and persisted, with every lifecycle transition recorded.

The Core talks to models only through ``ModelRouter`` (which calls ``ModelClient``, which
asks Guardian before every attempt). It never imports provider adapters, never runs tools
or OS commands, and never writes an answer that a model did not produce: notices it writes
itself (clarifications, "no model available") are stored as ``system`` messages and labelled
as rule-generated.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from vector.core.context import (
    ContextBundle,
    ContextManager,
    ContextOverflow,
    Gathered,
    token_bound,
)
from vector.core.context import system_prompt as build_system_prompt
from vector.core.failures import decision_cause, no_model_cause, provider_cause
from vector.core.lifecycle import TERMINAL, TaskState, check_transition
from vector.core.understanding import (
    PRIVACY_ORDER,
    OutputFormat,
    Understanding,
    strictest,
    understand,
)
from vector.core.verification import Check, Verification, digest, summarize, verify_output
from vector.kernel.events import EventBus
from vector.persistence.models import (
    MAX_MESSAGE_CHARS,
    ConversationCreate,
    CoreTaskEvent,
    CoreTaskRecord,
    Message,
    MessageCreate,
)
from vector.persistence.ports import Store
from vector.persistence.service import ConversationService, insert_conversation, insert_message
from vector.providers.errors import ErrorKind, ProviderError
from vector.providers.types import GenerationResult, TextDelta
from vector.router import (
    LocalityConfig,
    ModelRouter,
    RouteAttempt,
    RoutedStreamEnd,
    RouteRequest,
    RoutingError,
    StreamIncomplete,
)
from vector.router.types import Privacy

log = logging.getLogger(__name__)

Emit = Callable[[dict[str, Any]], Awaitable[None]]
RULES = "vector.core rules (not a model)"
REQUEST_ID = r"^[A-Za-z0-9_-]{8,64}$"


class ChatCommand(BaseModel):
    """One user request. ``request_id`` is client-generated and makes retries idempotent."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    request_id: str = Field(pattern=REQUEST_ID)
    content: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)
    conversation_id: str | None = Field(default=None, max_length=64)
    project_id: str | None = Field(default=None, max_length=64)
    title: str | None = Field(default=None, min_length=1, max_length=200)
    context: str | None = Field(default=None, max_length=100_000)
    privacy: Privacy | None = None
    output_format: OutputFormat | None = None
    max_output_tokens: int | None = Field(default=None, ge=1, le=200_000)


@dataclass(frozen=True)
class CoreConfig:
    max_output_tokens: int = 1024
    stream_idle_timeout_s: float = 60.0
    task_timeout_s: float = 300.0
    history_messages: int = 40


@dataclass
class TaskOutcome:
    task_id: str
    request_id: str
    conversation_id: str
    state: TaskState
    result_message_id: str | None = None
    text: str = ""
    verification: dict[str, Any] = field(default_factory=dict)
    error: dict[str, Any] = field(default_factory=dict)
    duplicate: bool = False


class _Handle:
    """In-memory view of one task; every change goes through ``CoreEngine._save``."""

    def __init__(self, record: CoreTaskRecord, emit: Emit) -> None:
        self.record = record
        self.emit = emit
        self.parts: list[str] = []

    @property
    def state(self) -> TaskState:
        return TaskState(self.record.state)


class CoreEngine:
    def __init__(
        self,
        *,
        store: Store,
        conversations: ConversationService,
        router: ModelRouter,
        locality: LocalityConfig | None = None,
        config: CoreConfig | None = None,
        bus: EventBus | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.store = store
        self.conversations = conversations
        self.router = router
        self.locality = locality
        self.config = config or CoreConfig()
        self.bus = bus
        self._clock = clock or (lambda: datetime.now(UTC))
        self.context = ContextManager(store, history_limit=self.config.history_messages)
        # request_id -> set when that request reaches a terminal state (reconnect replay)
        self._active: dict[str, asyncio.Event] = {}

    # ---- public API -------------------------------------------------------------------

    def understand(
        self,
        text: str,
        *,
        has_history: bool = False,
        privacy: Privacy | None = None,
        output_format: OutputFormat | None = None,
    ) -> Understanding:
        return understand(
            text,
            has_history=has_history,
            requested_privacy=privacy,
            requested_format=output_format,
            resources=self.resources(),
        )

    def resources(self) -> dict[str, object]:
        client = self.router.client
        models = client.catalog.list()
        configured = set(client.registry.ids())
        local = [m for m in models if self.locality and self.locality.classify(m)[0]]
        return {
            "configured_providers": sorted(configured),
            "catalog_models": len(models),
            "models_with_declared_roles": sum(1 for m in models if m.capabilities),
            "local_models_known": len(local),
            "tools": [],  # no tools are available to the Core in V0
            "long_term_memory": False,
        }

    async def handle(
        self, cmd: ChatCommand, emit: Emit, *, actor: str = "user:owner"
    ) -> TaskOutcome:
        with self.store.read() as uow:
            existing = uow.tasks.by_request(cmd.request_id)
        if existing is not None or cmd.request_id in self._active:
            return await self._replay(cmd, existing, emit)
        done = self._active[cmd.request_id] = asyncio.Event()
        try:
            return await self._run(cmd, emit, actor)
        finally:
            done.set()
            self._active.pop(cmd.request_id, None)

    def task(self, task_id: str) -> tuple[CoreTaskRecord, list[CoreTaskEvent]] | None:
        with self.store.read() as uow:
            record = uow.tasks.get(task_id)
            events = list(uow.tasks.events(task_id)) if record else []
        return (record, events) if record else None

    def tasks(
        self, *, conversation_id: str | None, limit: int, offset: int
    ) -> list[CoreTaskRecord]:
        with self.store.read() as uow:
            return list(uow.tasks.list(conversation_id=conversation_id, limit=limit, offset=offset))

    def recover_interrupted(self) -> int:
        """At startup: tasks left mid-flight by a stopped server are marked FAILED (never
        completed), and their budget holds are charged in full (the call may have been
        billed)."""
        unfinished = [s.value for s in TaskState if s not in TERMINAL]
        with self.store.read() as uow:
            stale = list(uow.tasks.unfinished(unfinished))
        for record in stale:
            now = self._clock()
            with self.store.transaction() as uow:
                error = {
                    "code": "interrupted",
                    "cause": "interrupted",
                    "message": "the server stopped before this "
                    "request finished; it was not completed",
                }
                updated = record.model_copy(
                    update={"state": TaskState.FAILED.value, "error": error, "updated_at": now}
                )
                uow.tasks.update(updated)
                uow.tasks.add_event(
                    CoreTaskEvent(
                        task_id=record.id,
                        seq=uow.tasks.next_event_seq(record.id),
                        state=TaskState.FAILED.value,
                        detail={"from": record.state, **error},
                        created_at=now,
                    )
                )
                if record.routing_decision_id:
                    decision = uow.routing.get(record.routing_decision_id)
                    if decision is not None and decision.outcome == "pending":
                        uow.routing.update(decision.model_copy(update={"outcome": "interrupted"}))
            if record.routing_decision_id:
                with self.store.read() as uow:
                    holds = list(uow.budget.held_for_decision(record.routing_decision_id))
                for hold in holds:
                    self.router.budget.settle(
                        hold, actual_micros=None, basis="interrupted by restart"
                    )
        return len(stale)

    # ---- pipeline ---------------------------------------------------------------------

    async def _run(self, cmd: ChatCommand, emit: Emit, actor: str) -> TaskOutcome:
        started = time.monotonic()
        h = await self._receive(cmd, emit)
        if h is None:  # lost a race with a concurrent duplicate
            with self.store.read() as uow:
                return await self._replay(cmd, uow.tasks.by_request(cmd.request_id), emit)
        user_msg = self._objective(h)
        try:
            # 1-2. understand
            await self._transition(h, TaskState.UNDERSTANDING)
            u = self.understand(
                cmd.content,
                has_history=user_msg.seq > 1,
                privacy=cmd.privacy,
                output_format=cmd.output_format,
            )
            self._save(h, understanding=u.model_dump(mode="json"))
            await self._send(
                h, {"type": "task.understanding", "understanding": u.model_dump(mode="json")}
            )
            question = u.clarification()
            if question is not None:
                return await self._notice(
                    h,
                    TaskState.WAITING_FOR_CLARIFICATION,
                    "clarification",
                    question,
                    {
                        "code": "needs_clarification",
                        "fields": [m.field for m in u.missing_information],
                    },
                )

            # 3. load context
            await self._transition(h, TaskState.CONTEXT_LOADING)
            g = self.context.gather(user_msg, cmd.context)
            privacy = strictest(u.privacy, g.context_privacy)  # type: ignore[arg-type]
            raised = PRIVACY_ORDER[privacy] > PRIVACY_ORDER[u.privacy]
            max_out = cmd.max_output_tokens or self.config.max_output_tokens
            now = self._clock()
            required = token_bound(build_system_prompt(u, g, now)) + token_bound(user_msg.content)
            await self._transition(
                h,
                TaskState.MODEL_SELECTION,
                {
                    "history_candidates": len(g.history),
                    "required_tokens": required,
                    "privacy": privacy,
                    "privacy_raised_by_context": raised,
                },
            )

            # 4-5. required capabilities -> RouteRequest -> preview selection for limits
            route = RouteRequest(
                task=u.task,
                complexity=u.complexity,
                accuracy=u.constraints.accuracy,
                privacy=privacy,
                input_tokens=required,
                max_output_tokens=max_out,
            )
            preview = self.router.evaluate(route)
            if preview.selected is None:
                return await self._no_model(
                    h,
                    u,
                    preview.reason,
                    None,
                    [r.model_dump(mode="json") for r in preview.rejected],
                )
            info = self.router.client.catalog.get(preview.selected.provider, preview.selected.model)
            window = info.context_window if info and info.context_window else 0
            try:
                bundle = self.context.fit(
                    g,
                    u,
                    context_window=window,
                    max_output_tokens=max_out,
                    model_label=f"{preview.selected.provider}/{preview.selected.model}",
                    now=now,
                )
            except ContextOverflow as exc:
                return await self._notice(
                    h,
                    TaskState.BLOCKED,
                    "notice",
                    _msg(u, str(exc), str(exc)),
                    {"code": "context_overflow", "cause": "context_exceeded", "message": str(exc)},
                )
            self._save(h, context_manifest=bundle.manifest)
            await self._send(h, {"type": "task.context", "manifest": bundle.manifest})

            # 6-7. execute through the router (Guardian authorizes inside ModelClient)
            await self._transition(h, TaskState.EXECUTING)
            route = route.model_copy(update={"input_tokens": bundle.input_tokens})
            result = await self._execute(h, u, route, bundle, actor, g)
            if result is None:
                return self._outcome(h)

            # 8-10. verify, persist, finish
            return await self._verify_and_store(h, u, result, started)
        except asyncio.CancelledError:
            await self._cancelled(h)
            raise
        except Exception as exc:  # never leave a task looking unfinished or completed
            log.exception("core task %s failed", h.record.id)
            if h.state not in TERMINAL:
                await self._fail(h, "internal_error", f"{type(exc).__name__}: {exc}"[:300])
            return self._outcome(h)

    async def _receive(self, cmd: ChatCommand, emit: Emit) -> _Handle | None:
        now = self._clock()
        task_id = str(uuid.uuid4())
        try:
            with self.store.transaction() as uow:
                if cmd.conversation_id is None:
                    title = cmd.title or _title(cmd.content)
                    conv_id = insert_conversation(
                        uow, ConversationCreate(title=title, project_id=cmd.project_id)
                    ).id
                else:
                    conv_id = cmd.conversation_id
                message = insert_message(
                    uow,
                    conv_id,
                    MessageCreate(
                        role="user",
                        content=cmd.content,
                        metadata={"request_id": cmd.request_id, "task_id": task_id},
                    ),
                )
                record = CoreTaskRecord(
                    id=task_id,
                    conversation_id=conv_id,
                    request_id=cmd.request_id,
                    state=TaskState.RECEIVED.value,
                    user_message_id=message.id,
                    created_at=now,
                    updated_at=now,
                )
                uow.tasks.insert(record)
                uow.tasks.add_event(
                    CoreTaskEvent(
                        task_id=task_id,
                        seq=1,
                        state=TaskState.RECEIVED.value,
                        detail={"user_message_id": message.id, "seq": message.seq},
                        created_at=now,
                    )
                )
        except Exception:
            with self.store.read() as uow:
                if uow.tasks.by_request(cmd.request_id) is not None:
                    return None
            raise
        self.conversations.announce(message)
        h = _Handle(record, emit)
        h.user_message = message  # type: ignore[attr-defined]
        await self._send(
            h,
            {
                "type": "task.state",
                "state": TaskState.RECEIVED.value,
                "user_message_id": message.id,
                "seq": message.seq,
            },
        )
        self._bus(h)
        return h

    @staticmethod
    def _objective(h: _Handle) -> Message:
        return h.user_message  # type: ignore[attr-defined,no-any-return]

    async def _execute(
        self,
        h: _Handle,
        u: Understanding,
        route: RouteRequest,
        bundle: ContextBundle,
        actor: str,
        g: Gathered,
    ) -> GenerationResult | None:
        index = 0
        try:
            async with asyncio.timeout(self.config.task_timeout_s):
                async for ev in self.router.stream(
                    route,
                    bundle.messages,
                    system=bundle.system,
                    actor=actor,
                    conversation_id=h.record.conversation_id,
                    timeout_s=self.config.stream_idle_timeout_s,
                ):
                    if isinstance(ev, RouteAttempt):
                        self._save(
                            h,
                            routing_decision_id=ev.decision_id,
                            provider=ev.provider,
                            model=ev.model,
                        )
                        await self._event(
                            h,
                            {
                                "route_attempt": ev.attempt,
                                "provider": ev.provider,
                                "model": ev.model,
                                "fallback": ev.fallback,
                                "decision_id": ev.decision_id,
                            },
                        )
                        await self._send(
                            h,
                            {
                                "type": "task.route",
                                "decision_id": ev.decision_id,
                                "attempt": ev.attempt,
                                "provider": ev.provider,
                                "model": ev.model,
                                "fallback": ev.fallback,
                                "reason": ev.reason,
                            },
                        )
                    elif isinstance(ev, TextDelta):
                        h.parts.append(ev.text)
                        await self._send(h, {"type": "chat.delta", "index": index, "text": ev.text})
                        index += 1
                    elif isinstance(ev, RoutedStreamEnd):
                        self._save(h, routing_decision_id=ev.routed.decision_id)
                        return ev.routed.result
        except RoutingError as exc:
            self._save(h, routing_decision_id=exc.decision_id)
            if exc.code == "no_eligible_model":
                await self._no_model(h, u, str(exc), exc.decision_id, None)
            else:
                await self._notice(
                    h,
                    TaskState.FAILED,
                    "notice",
                    _msg(
                        u,
                        f"The request failed: every eligible model failed ({exc}). "
                        "No answer was generated.",
                        f"فشل الطلب: فشلت كل النماذج المؤهلة ({exc}). لم يتم توليد أي إجابة.",
                    ),
                    {
                        "code": exc.code,
                        "cause": self._decision_cause(exc.decision_id),
                        "message": str(exc),
                        "decision_id": exc.decision_id,
                    },
                )
            return None
        except ProviderError as exc:  # raised before any output was delivered
            if exc.kind is ErrorKind.FORBIDDEN:
                await self._notice(
                    h,
                    TaskState.BLOCKED,
                    "notice",
                    _msg(
                        u,
                        f"Guardian did not authorize this model call: {exc.message}",
                        f"لم يسمح Guardian باستدعاء النموذج: {exc.message}",
                    ),
                    {
                        "code": "guardian_refused",
                        "cause": "guardian_refused",
                        "message": exc.message,
                    },
                )
            else:
                await self._notice(
                    h,
                    TaskState.FAILED,
                    "notice",
                    _msg(
                        u,
                        f"The model request failed ({exc.kind.value}): {exc.message}",
                        f"فشل طلب النموذج ({exc.kind.value}): {exc.message}",
                    ),
                    {
                        "code": exc.kind.value,
                        "cause": provider_cause(exc.kind.value),
                        "message": exc.message,
                    },
                )
            return None
        except StreamIncomplete as exc:
            await self._partial(h, "incomplete", f"stream ended early ({exc.error_kind})")
            await self._fail(
                h,
                "stream_incomplete",
                f"{exc.provider}/{exc.model} stopped after partial output ({exc.error_kind}); "
                "the partial answer is stored and marked incomplete",
            )
            await self._send(h, {"type": "chat.incomplete", **self._result_refs(h)})
            return None
        except TimeoutError:
            await self._partial(h, "incomplete", "task timeout")
            await self._fail(
                h, "timeout", f"no complete answer within {self.config.task_timeout_s:.0f}s"
            )
            return None
        await self._fail(h, "no_result", "the router finished without a result")
        return None

    async def _verify_and_store(
        self, h: _Handle, u: Understanding, result: GenerationResult, started: float
    ) -> TaskOutcome:
        await self._transition(h, TaskState.VERIFYING)
        text = "".join(h.parts)
        checks = verify_output(result, text, u)
        output_ok = summarize(checks) != "failed"
        message: Message | None = None
        if text.strip():
            metadata = {
                "kind": "answer",
                "status": "completed" if output_ok else "failed_verification",
                "task_id": h.record.id,
                "request_id": h.record.request_id,
                "routing_decision_id": h.record.routing_decision_id,
                "provider": result.provider,
                "model": result.model,
                "stop_reason": result.stop_reason,
                "usage": result.usage.model_dump(mode="json"),
                "generated_by": "model",
            }
            message = self._store_message(h, "assistant", text, metadata)
        if message is None:
            checks.append(Check(name="persistence", status="failed", detail="nothing to store"))
        else:
            with self.store.read() as uow:
                stored = list(
                    uow.messages.list(h.record.conversation_id, after_seq=message.seq - 1, limit=1)
                )
            same = (
                bool(stored)
                and stored[0].id == message.id
                and digest(stored[0].content) == digest(text)
            )
            checks.append(
                Check(
                    name="persistence",
                    status="passed" if same else "failed",
                    detail=f"message {message.id} read back intact (sha256 {digest(text)[:12]})"
                    if same
                    else "message could not be read back intact",
                )
            )
        decision = h.record.routing_decision_id
        with self.store.read() as uow:
            usage = list(uow.usage.by_decision(decision)) if decision else []
        ok_usage = [r for r in usage if r.status == "ok"]
        checks.append(
            Check(
                name="usage_recorded",
                status="passed" if ok_usage else "warning",
                detail=(
                    f"{len(usage)} usage record(s) for decision {decision}; tokens "
                    f"{ok_usage[-1].input_tokens}/{ok_usage[-1].output_tokens}"
                    if ok_usage
                    else f"no successful usage record found for decision {decision}"
                ),
            )
        )
        verification = Verification(status=summarize(checks), checks=checks)
        final = TaskState.FAILED if verification.status == "failed" else TaskState.COMPLETED
        self._save(
            h,
            result_message_id=message.id if message else None,
            verification=verification.to_dict(),
        )
        if final is TaskState.FAILED:
            await self._fail(h, "verification_failed", "execution-integrity checks failed")
        else:
            await self._transition(
                h, TaskState.COMPLETED, {"elapsed_ms": int((time.monotonic() - started) * 1000)}
            )
        with self.store.read() as uow:
            persisted = uow.tasks.get(h.record.id)
        verification.add(
            Check(
                name="final_state",
                status="passed" if persisted and persisted.state == final.value else "failed",
                detail=f"task stored as {persisted.state if persisted else 'missing'}",
            )
        )
        self._save(h, verification=verification.to_dict())
        if final is TaskState.COMPLETED:
            await self._send(
                h,
                {
                    "type": "chat.complete",
                    **self._result_refs(h),
                    "stop_reason": result.stop_reason,
                    "usage": result.usage.model_dump(mode="json"),
                    "verification": verification.to_dict(),
                },
            )
        return self._outcome(h, text)

    # ---- terminal helpers -------------------------------------------------------------

    async def _no_model(
        self,
        h: _Handle,
        u: Understanding,
        reason: str,
        decision_id: str | None,
        rejected: list[dict[str, Any]] | None,
    ) -> TaskOutcome:
        en = (
            "No AI model is available for this request, so no answer was generated.\n"
            f"Reason: {reason}\n"
            "To enable one, configure a provider (with a sourced price and paid spending "
            "allowed) or declare an installed local model in models.local.yaml."
        )
        ar = (
            "لا يوجد نموذج ذكاء اصطناعي متاح لهذا الطلب، لذلك لم يتم توليد أي إجابة.\n"
            f"السبب: {reason}\n"
            "للتفعيل: اضبط مزودًا (بسعر موثق مع السماح بالإنفاق) "
            "أو صرّح بنموذج محلي مثبت في models.local.yaml."
        )
        return await self._notice(
            h,
            TaskState.BLOCKED,
            "notice",
            _msg(u, en, ar),
            {
                "code": "no_eligible_model",
                "cause": no_model_cause(rejected)
                if rejected is not None
                else self._decision_cause(decision_id),
                "message": reason,
                "decision_id": decision_id,
                "rejected": (rejected or [])[:20],
            },
        )

    async def _notice(
        self,
        h: _Handle,
        state: TaskState,
        kind: str,
        text: str,
        error: dict[str, Any],
    ) -> TaskOutcome:
        message = self._store_message(
            h,
            "system",
            text,
            {
                "kind": kind,
                "task_id": h.record.id,
                "request_id": h.record.request_id,
                "generated_by": RULES,
                "code": error.get("code"),
            },
        )
        self._save(
            h,
            result_message_id=message.id,
            error=error if state is not TaskState.WAITING_FOR_CLARIFICATION else {},
        )
        await self._transition(h, state, {k: v for k, v in error.items() if k != "rejected"})
        event_type = {
            TaskState.WAITING_FOR_CLARIFICATION: "chat.clarification",
            TaskState.BLOCKED: "chat.blocked",
        }.get(state, "chat.failed")
        await self._send(
            h,
            {"type": event_type, **self._result_refs(h), "text": text, "error": error},
        )
        return self._outcome(h, text)

    async def _partial(self, h: _Handle, status: str, why: str) -> None:
        text = "".join(h.parts)
        if not text.strip():
            return
        message = self._store_message(
            h,
            "assistant",
            text,
            {
                "kind": "answer",
                "status": status,
                "reason": why,
                "task_id": h.record.id,
                "request_id": h.record.request_id,
                "routing_decision_id": h.record.routing_decision_id,
                "provider": h.record.provider,
                "model": h.record.model,
                "generated_by": "model",
            },
        )
        self._save(h, result_message_id=message.id)

    async def _fail(self, h: _Handle, code: str, message: str) -> None:
        cause = (
            code
            if code in ("stream_incomplete", "timeout", "verification_failed")
            else "internal_error"
        )
        self._save(h, error={"code": code, "cause": cause, "message": message})
        await self._transition(h, TaskState.FAILED, {"code": code, "message": message})
        if code not in ("stream_incomplete",):
            await self._send(
                h, {"type": "chat.failed", **self._result_refs(h), "error": h.record.error}
            )

    async def _cancelled(self, h: _Handle) -> None:
        if h.state in TERMINAL:
            return
        with contextlib.suppress(Exception):
            await self._partial(h, "cancelled", "cancelled by the user or a closed connection")
        self._save(
            h,
            error={
                "code": "cancelled",
                "cause": "cancelled",
                "message": "cancelled before completion",
            },
        )
        await self._transition(h, TaskState.CANCELLED, {"code": "cancelled"})
        await self._send(h, {"type": "chat.cancelled", **self._result_refs(h)})

    async def _replay(
        self, cmd: ChatCommand, record: CoreTaskRecord | None, emit: Emit
    ) -> TaskOutcome:
        """Same request_id again (reconnect/retry): report, never re-run or duplicate.

        If the original is still in flight (e.g. a client reconnected while the server was
        still cancelling or finishing it), wait for its terminal state, bounded by the task
        timeout, so the client receives the real outcome rather than a stale snapshot.
        """
        done = self._active.get(cmd.request_id)
        if done is not None and (record is None or record.state not in TERMINAL):
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(self.config.task_timeout_s + 5):
                    await done.wait()
            with self.store.read() as uow:
                record = uow.tasks.by_request(cmd.request_id)
        if record is None:
            await _safe(
                emit, {"type": "chat.duplicate", "request_id": cmd.request_id, "state": "running"}
            )
            return TaskOutcome(
                "", cmd.request_id, cmd.conversation_id or "", TaskState.RECEIVED, duplicate=True
            )
        text = ""
        if record.result_message_id:
            with self.store.read() as uow:
                for m in uow.messages.list(record.conversation_id, after_seq=0, limit=10_000):
                    if m.id == record.result_message_id:
                        text = m.content
        await _safe(
            emit,
            {
                "type": "chat.duplicate",
                "request_id": record.request_id,
                "task_id": record.id,
                "conversation_id": record.conversation_id,
                "state": record.state,
                "result_message_id": record.result_message_id,
                "text": text,
                "error": record.error,
            },
        )
        return TaskOutcome(
            record.id,
            record.request_id,
            record.conversation_id,
            TaskState(record.state),
            record.result_message_id,
            text,
            record.verification,
            record.error,
            duplicate=True,
        )

    # ---- persistence plumbing ---------------------------------------------------------

    def _store_message(self, h: _Handle, role: str, text: str, metadata: dict[str, Any]) -> Message:
        with self.store.transaction() as uow:
            message = insert_message(
                uow,
                h.record.conversation_id,
                MessageCreate(role=role, content=text[:MAX_MESSAGE_CHARS], metadata=metadata),
            )
        self.conversations.announce(message)
        return message

    def _decision_cause(self, decision_id: str | None) -> str:
        record = self.router.decision(decision_id) if decision_id else None
        return decision_cause(record.detail) if record else "no_eligible_model"

    def _save(self, h: _Handle, **changes: Any) -> None:
        h.record = h.record.model_copy(update={**changes, "updated_at": self._clock()})
        with self.store.transaction() as uow:
            uow.tasks.update(h.record)

    async def _transition(
        self, h: _Handle, state: TaskState, detail: dict[str, Any] | None = None
    ) -> None:
        check_transition(h.state, state)
        now = self._clock()
        h.record = h.record.model_copy(update={"state": state.value, "updated_at": now})
        with self.store.transaction() as uow:
            uow.tasks.update(h.record)
            uow.tasks.add_event(
                CoreTaskEvent(
                    task_id=h.record.id,
                    seq=uow.tasks.next_event_seq(h.record.id),
                    state=state.value,
                    detail=detail or {},
                    created_at=now,
                )
            )
        self._bus(h)
        await self._send(h, {"type": "task.state", "state": state.value, "detail": detail or {}})

    async def _event(self, h: _Handle, detail: dict[str, Any]) -> None:
        """A traceable step inside the current state (e.g. a route attempt)."""
        with self.store.transaction() as uow:
            uow.tasks.add_event(
                CoreTaskEvent(
                    task_id=h.record.id,
                    seq=uow.tasks.next_event_seq(h.record.id),
                    state=h.record.state,
                    detail=detail,
                    created_at=self._clock(),
                )
            )

    def _bus(self, h: _Handle) -> None:
        if self.bus is not None:
            self.bus.emit(
                "core.task",
                {
                    "task_id": h.record.id,
                    "conversation_id": h.record.conversation_id,
                    "state": h.record.state,
                },
                "core",
            )

    async def _send(self, h: _Handle, event: dict[str, Any]) -> None:
        await _safe(
            h.emit,
            {
                **event,
                "request_id": h.record.request_id,
                "task_id": h.record.id,
                "conversation_id": h.record.conversation_id,
            },
        )

    def _result_refs(self, h: _Handle) -> dict[str, Any]:
        r = h.record
        return {
            "result_message_id": r.result_message_id,
            "decision_id": r.routing_decision_id,
            "provider": r.provider,
            "model": r.model,
            "state": r.state,
        }

    def _outcome(self, h: _Handle, text: str = "") -> TaskOutcome:
        r = h.record
        return TaskOutcome(
            r.id,
            r.request_id,
            r.conversation_id,
            TaskState(r.state),
            r.result_message_id,
            text or "".join(h.parts),
            r.verification,
            r.error,
        )


async def _safe(emit: Emit, event: dict[str, Any]) -> None:
    """A vanished client must never break task bookkeeping."""
    try:
        await emit(event)
    except Exception:
        log.debug("event %s not delivered", event.get("type"))


def _title(content: str) -> str:
    line = re.sub(r"\s+", " ", content.strip())[:60]
    return line or "New conversation"


def _msg(u: Understanding, en: str, ar: str) -> str:
    want = u.constraints.answer_language or (u.language if u.language in ("ar", "en") else "en")
    return ar if want == "ar" else en
