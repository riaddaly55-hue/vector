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
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Annotated, Any, Literal, Protocol, cast

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from vector.agents import CATALOGUE, AgentRegistry, Coordinator, RuleExecutor
from vector.core import engines as ENGINES
from vector.core import missions as MISSIONS
from vector.core import modeling as MODELING
from vector.core import perception as PERCEPTION
from vector.core import revise as REVISE
from vector.core import safety as SAFETY
from vector.core import toolplan as TOOLPLAN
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
from vector.core.planruns import PlanRun, PlanRuns, report_data, report_from
from vector.core.plans import PlanService
from vector.core.understanding import (
    PRIVACY_ORDER,
    OutputFormat,
    Understanding,
    strictest,
    understand,
)
from vector.core.verification import Check, Verification, digest, summarize, verify_output
from vector.forge.added import MAX_ADDED, AddedSpec
from vector.kernel import content as content_marks
from vector.kernel.events import EventBus
from vector.memory import MemoryService, SourceRef
from vector.persistence.models import (
    MAX_MESSAGE_CHARS,
    ConversationCreate,
    CoreTaskEvent,
    CoreTaskRecord,
    Message,
    MessageCreate,
    ReasoningRecord,
    ReasoningStageRow,
)
from vector.persistence.ports import Store
from vector.persistence.service import ConversationService, insert_conversation, insert_message
from vector.planning import InvalidPlanOutput, PlanDone, PlanningEngine, ToolInfo
from vector.planning import render as render_plan
from vector.providers.errors import ErrorKind, ProviderError
from vector.providers.types import ChatMessage, GenerationResult, TextDelta
from vector.reasoning import (
    ANALYTIC_CLASSES,
    AnalysisDone,
    InvalidModelOutput,
    Prepared,
    ProblemInput,
    ReasoningEngine,
    ReasoningResult,
    render,
)
from vector.router import (
    LocalityConfig,
    ModelRouter,
    RouteAttempt,
    RoutedStreamEnd,
    RouteRequest,
    RoutingError,
    StreamIncomplete,
)
from vector.router.types import Privacy, TaskCategory

log = logging.getLogger(__name__)

Emit = Callable[[dict[str, Any]], Awaitable[None]]
RULES = "vector.core rules (not a model)"
REQUEST_ID = r"^[A-Za-z0-9_-]{8,64}$"
# auto: the Core decides (analysis-type problems go to the Reasoning Engine); chat: always a
# plain answer; reason: always the Reasoning Engine; plan: Reasoning then the Planning Engine
# (a reviewable plan is stored; nothing is executed).
Mode = Literal["auto", "chat", "reason", "plan"]


def chat_thinking(complexity: str, accuracy: str) -> bool | None:
    """Hidden reasoning for a chat answer: off for ordinary questions (on a CPU it was most of
    the latency and none of the visible answer), the model's default when the request is
    complex or asks for high accuracy. Only models declaring ``thinking_switch`` see it."""
    return None if complexity == "high" or accuracy == "high" else False


def reasoning_refs(reasoning: Any) -> dict[str, str] | None:
    """Provenance of a Reasoning Engine result: the record id (full analysis, stages and
    verification), its strategy and the routing decision of the model call."""
    if reasoning is None:
        return None
    refs = {"reasoning": str(reasoning.id), "strategy": str(reasoning.strategy)}
    if reasoning.routing_decision_id:
        refs["routing_decision"] = str(reasoning.routing_decision_id)
    return refs


class StudioModel(BaseModel):
    """The model open in the engineering studio: chat requests about it start from these values.
    The tool validates them again before anything is built."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    design: str = Field(pattern=r"^[a-z0-9_]{1,24}$")
    params: dict[
        Annotated[str, StringConstraints(pattern=r"^[a-z0-9_]{1,24}$")],
        Annotated[float, Field(allow_inf_nan=False)],
    ] = Field(default_factory=dict, max_length=16)
    # the same check as in the tool: only plain keys and parts of the library, because these words
    # also reach the planner
    added: list[AddedSpec] = Field(default_factory=list, max_length=MAX_ADDED)


class StudioPort(Protocol):
    """Reads words about the open model (vector.forge.ask, injected by the API)."""

    def read(self, text: str, studio: dict[str, Any] | None) -> Any: ...

    def context(self, studio: dict[str, Any] | None) -> str | None: ...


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
    mode: Mode = "auto"
    studio: StudioModel | None = None
    # the run whose result is on the screen: "make the arm longer" starts from that one
    showing: str | None = Field(default=None, max_length=64)
    spoken: bool = False  # the reply will be read aloud: a model is asked for a short one


@dataclass(frozen=True)
class CoreConfig:
    max_output_tokens: int = 1024
    reasoning_max_output_tokens: int = 2048
    planning_max_output_tokens: int = 4096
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
        # where the answering model runs (set per route attempt), shown on the reply
        self.egress: dict[str, Any] = {}

    @property
    def state(self) -> TaskState:
        return TaskState(self.record.state)


def keep_added_parts(plan: dict[str, Any], studio: dict[str, Any]) -> None:
    """A planned rebuild of the open model that says nothing about the parts the owner added
    keeps them: leaving them out must not delete them."""
    for step in plan["steps"]:
        args = step["arguments"]
        if (
            step["tool_id"] == "forge.design"
            and args.get("action", "build") == "build"  # the tool's defaults
            and args.get("design", "arm6") == studio["design"]
        ):
            args.setdefault("added", studio["added"])


def _open_studio(cmd: ChatCommand) -> dict[str, Any] | None:
    return cmd.studio.model_dump() if cmd.studio is not None else None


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
        tools: Mapping[str, ToolInfo] | None = None,
        memory: MemoryService | None = None,
        modeling: MODELING.ModelingPort | None = None,
        perception: PERCEPTION.PerceptionPort | None = None,
        missions: MISSIONS.MissionPort | None = None,
        engines: ENGINES.EnginePort | None = None,
    ) -> None:
        self.store = store
        # Mission Engine (master acceleration Wave 1): injected by the API; explicit "mission:"
        # requests become missions whose steps run through the tool service and Guardian.
        self.missions = missions
        self.engines = engines
        # Model planner for engine missions (Supervisor Directive #1): injected by the API.
        # Used only when no rule recogniser matched and the request looks like an engine task.
        self.toolplanner: Any = None
        # the engineering studio's words (Directive #5 item A): injected by the API
        self.studio: StudioPort | None = None
        self.planruns = PlanRuns(store)  # durable plan runs (pause/resume, restart)
        self._resuming: set[str] = set()
        # Camera perception (Day 5, Phase C): injected by the API; observations come from the
        # user's browser after the user started the camera.
        self.perception = perception
        # Reality Engine (Day 4, Phase C): injected by the API (tool service + Guardian).
        self.modeling = modeling
        self.conversations = conversations
        self.router = router
        self.locality = locality
        self.config = config or CoreConfig()
        self.bus = bus
        self._clock = clock or (lambda: datetime.now(UTC))
        # Memory (Day 9): retrieved before context construction, updated after the task.
        self.memory = memory or MemoryService(store, clock=self._clock)
        self.context = ContextManager(
            store, history_limit=self.config.history_messages, memory=self.memory
        )
        self.reasoning = ReasoningEngine(router)
        # Guardian's capability catalogue as plain data (injected: the Core cannot import
        # Guardian). Without it the planner cannot assign permission levels, so plan mode is
        # refused rather than guessing.
        self.tools: Mapping[str, ToolInfo] | None = tools
        self.planner = PlanningEngine(router, tools or {})
        self.plans = PlanService(store, self.planner, clock=self._clock)
        # Agent network (Day 10): the registry is the only source of agent knowledge; the
        # deterministic rule executor is attached by default (model execution is opt-in per
        # run and still goes through the Router and Guardian).
        self.agents = AgentRegistry(store, clock=self._clock, model_probe=self._agent_probe)
        self.agents.register_all(CATALOGUE, RuleExecutor())
        self.coordinator = Coordinator(
            store, self.agents, router, memory=self.memory, planner=self.planner, clock=self._clock
        )
        # request_id -> set when that request reaches a terminal state (reconnect replay)
        self._active: dict[str, asyncio.Event] = {}

    def _agent_probe(self, task: TaskCategory, privacy: str) -> str | None:
        """None when a model is eligible for an agent's task (side-effect-free evaluation)."""
        level = cast(Privacy, privacy if privacy in ("public", "personal") else "confidential")
        ev = self.router.evaluate(RouteRequest(task=task, privacy=level))
        return None if ev.selected is not None else f"no eligible model: {ev.reason}"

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
            # The Core runs no tools itself; a modelling request goes through the injected port.
            "tools": ["reality.create"] if self.modeling is not None else [],
            "engines": "core-selected engine operations via the tool service"
            if self.engines is not None
            else None,
            "long_term_memory": True,
            "semantic_vector_search": False,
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
            outcome = await self._run(cmd, emit, actor)
            self._update_memory(cmd, outcome)
            return outcome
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

    def structure(self, text: str, *, context: str | None = None) -> Prepared:
        """Reasoning stages 1-5 only: deterministic, nothing stored, no model called."""
        u = self.understand(text)
        return self.reasoning.prepare(self._problem(text, u, context, None, 0))

    def reasoning_record(
        self, reasoning_id: str
    ) -> tuple[ReasoningRecord, list[ReasoningStageRow]] | None:
        with self.store.read() as uow:
            record = uow.reasoning.get(reasoning_id)
            stages = list(uow.reasoning.stages(reasoning_id)) if record else []
        return (record, stages) if record else None

    def reasoning_records(
        self, *, conversation_id: str | None, limit: int, offset: int
    ) -> list[ReasoningRecord]:
        with self.store.read() as uow:
            return list(
                uow.reasoning.list(conversation_id=conversation_id, limit=limit, offset=offset)
            )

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
        with self.store.transaction() as uow:
            for r in uow.reasoning.with_status(["running"]):
                uow.reasoning.update(
                    r.model_copy(
                        update={
                            "status": "interrupted",
                            "error": {
                                "code": "interrupted",
                                "message": "the server stopped before the analysis finished",
                            },
                            "updated_at": self._clock(),
                        }
                    )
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
            # a project marked private / local only raises every request in it before any
            # engine, planner or model sees it (missions, tool planner, engines, chat alike)
            u = self._project_floor(h, u)
            self._save(h, understanding=u.model_dump(mode="json"))
            await self._send(
                h, {"type": "task.understanding", "understanding": u.model_dump(mode="json")}
            )
            # the project's fixed safety boundary (no weapons, launchers or high-pressure
            # projectile devices): refused before any engine, planner or model sees it
            crossed = SAFETY.boundary(cmd.content, self._recent_owner_messages(h, user_msg))
            if crossed is not None:
                text = _msg(u, SAFETY.REFUSAL_EN, SAFETY.REFUSAL_AR)
                return await self._notice(
                    h,
                    TaskState.FAILED,  # ended by refusal (the state machine has no other exit)
                    "notice",
                    text,
                    {"code": "safety_boundary", "message": text, "detail": crossed},
                )
            if self.perception is not None and self.perception.enabled:
                seen = self.perception.latest(h.record.conversation_id)
                pintent = PERCEPTION.read_intent(cmd.content, has_observation=seen is not None)
                if pintent is not None and pintent.kind != "scene_question":
                    return await self._perceive(h, u, pintent, seen, started)
            # a mission is planned by a hosted model and its research steps search the web:
            # a confidential (local-only) request never takes that path
            if self.missions is not None and u.privacy != "confidential":
                objective = MISSIONS.read_intent(cmd.content)
                if objective is not None:
                    return await self._mission(h, u, objective, started)
            if self.modeling is not None:
                intent = MODELING.read(cmd.content, self._pending_model(h, user_msg))
                if intent is not None:
                    return await self._model(h, u, intent, actor, started)
            # words about the model open in the studio change that model, not a new one
            if self.studio is not None and self.engines is not None and cmd.mode == "auto":
                edit = self.studio.read(cmd.content, _open_studio(cmd))
                if edit is not None and edit.arguments is None:
                    text = _msg(u, edit.text["en"], edit.text["ar"])
                    return await self._notice(
                        h,
                        TaskState.WAITING_FOR_CLARIFICATION,
                        "clarification",
                        text,
                        {"code": "studio_question", "message": text},
                    )
                if edit is not None and self.engines.available(edit.tool):
                    intent_ = ENGINES.EngineIntent(
                        edit.tool, edit.arguments, edit.engine, edit.text
                    )
                    return await self._engine(h, u, intent_, actor, started)
            # a multi-part engine request ("... then ...") goes to the model planner first: a
            # single-operation rule would run only its own part and drop the rest
            plan_tried = False  # the planner is asked at most once per request
            if (
                self.toolplanner is not None
                and cmd.mode == "auto"
                and wants_tools(cmd.content)
                and multi_step(cmd.content)
                # a table of measurements that a rule reads is calculated here: words in its cells
                # must not send it to a hosted planner
                and ENGINES.pasted_table(cmd.content) is None
            ):
                plan_tried = True
                planned = await self._toolplan(h, u, cmd, actor, started)
                if planned is not None:
                    return planned
            if self.engines is not None:
                eng = self._revision(h, user_msg, cmd) or ENGINES.read_intent(cmd.content)
                if eng is not None and self.engines.available(eng.tool_id):
                    if eng.target is None:
                        return await self._engine(h, u, eng, actor, started)
                    resolved = await self._resolve_target(h, u, eng, actor)
                    if isinstance(resolved, ENGINES.EngineIntent):
                        return await self._engine(h, u, resolved, actor, started)
                    if resolved is not None:
                        return resolved  # asked which device was meant
                    # no device matches: not a smart-home command after all
            if (
                self.toolplanner is not None
                and not plan_tried
                and cmd.mode == "auto"
                and wants_tools(cmd.content)
            ):
                planned = await self._toolplan(h, u, cmd, actor, started)
                if planned is not None:
                    return planned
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
            g.spoken = cmd.spoken
            self._visual_context(h, g)
            privacy = self._history_privacy(cmd, u, g)
            privacy = self._memory_privacy(h, cmd, u, g, privacy)
            # the level this request's answer is produced at: its stored answer, and anything
            # remembered from it, keep that level (a confidential context stays confidential)
            if privacy != u.privacy:
                self._save(h, understanding={**h.record.understanding, "route_privacy": privacy})
            raised = PRIVACY_ORDER[privacy] > PRIVACY_ORDER[u.privacy]
            if cmd.mode != "chat":
                prepared = self.reasoning.prepare(
                    self._problem(
                        cmd.content,
                        u,
                        g.supplied,
                        g.project.name if g.project else None,
                        len(g.history),
                    )
                )
                if cmd.mode == "plan" or (
                    cmd.mode == "auto" and self.tools and _wants_plan(prepared)
                ):
                    return await self._plan(
                        h, cmd, u, user_msg, g, prepared, privacy, raised, actor, started
                    )
                if cmd.mode == "reason" or _wants_reasoning(u, prepared):
                    return await self._reason(
                        h, cmd, u, user_msg, g, prepared, privacy, raised, actor, started
                    )
            max_out = cmd.max_output_tokens or self.config.max_output_tokens
            now = self._clock()
            required = token_bound(build_system_prompt(u, g, now)) + token_bound(user_msg.content)
            await self._transition(
                h,
                TaskState.MODEL_SELECTION,
                {
                    "mode": "chat",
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
                thinking=chat_thinking(u.complexity, u.constraints.accuracy),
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

    # ---- memory -----------------------------------------------------------------------

    def _project_floor(self, h: _Handle, u: Understanding) -> Understanding:
        """Raise the request to its project's privacy (never lower it)."""
        with self.store.read() as uow:
            conversation = uow.conversations.get(h.record.conversation_id)
            project = (
                uow.projects.get(conversation.project_id)
                if conversation is not None and conversation.project_id
                else None
            )
        if project is None:
            return u
        level = str(project.metadata.get("privacy", "personal"))
        if level not in PRIVACY_ORDER or PRIVACY_ORDER[level] <= PRIVACY_ORDER[u.privacy]:
            return u
        return u.model_copy(
            update={
                "privacy": level,
                "privacy_note": f"{u.privacy_note}; raised to {level} by its project".lstrip("; "),
            }
        )

    def _history_privacy(self, cmd: ChatCommand, u: Understanding, g: Gathered) -> Privacy:
        """The route privacy from the request and its conversation. An earlier turn more
        private than this request (e.g. one marked confidential) raises the route only if
        some model is eligible at that level (a local model); otherwise that turn and its
        answer are withheld from the context, so it never leaves the device and the rest of
        the conversation can still be answered. The request's own level and the project's
        level are never lowered."""
        full: Privacy = strictest(u.privacy, g.context_privacy)  # type: ignore[arg-type]
        floor: Privacy = strictest(u.privacy, g.project_privacy)  # type: ignore[arg-type]
        if PRIVACY_ORDER[full] <= PRIVACY_ORDER[floor]:
            return full
        probe = RouteRequest(
            task=u.task,
            complexity=u.complexity,
            accuracy=u.constraints.accuracy,
            privacy=full,
            input_tokens=token_bound(g.objective.content),
            max_output_tokens=cmd.max_output_tokens or self.config.max_output_tokens,
        )
        if self.router.evaluate(probe).selected is not None:
            return full
        self.context.withhold_history(g, floor)
        return strictest(floor, g.context_privacy)  # type: ignore[arg-type]

    def _memory_privacy(
        self, h: _Handle, cmd: ChatCommand, u: Understanding, g: Gathered, privacy: Privacy
    ) -> Privacy:
        """Decide which retrieved memories may reach a model. A memory more private than
        the request is used only if some model is eligible at that stricter privacy (e.g. a
        local model for confidential memories); the route privacy is then raised so the
        Router enforces it. Otherwise the memory is withheld. Every retrieval is logged."""
        if not g.memory_candidates:
            return privacy
        wanted: Privacy = strictest(privacy, *[m.privacy for m in g.memory_candidates])  # type: ignore[arg-type]
        if PRIVACY_ORDER[wanted] > PRIVACY_ORDER[privacy]:
            probe = RouteRequest(
                task=u.task,
                complexity=u.complexity,
                accuracy=u.constraints.accuracy,
                privacy=wanted,
                input_tokens=token_bound(g.objective.content),
                max_output_tokens=cmd.max_output_tokens or self.config.max_output_tokens,
            )
            if self.router.evaluate(probe).selected is not None:
                privacy = wanted
        self.context.select_memories(g, privacy)
        try:
            self.memory.log_access(h.record.id, self.context.memory_log(g))
        except Exception:  # an access log failure must not break the request
            log.exception("memory access log failed for task %s", h.record.id)
        return privacy

    def _update_memory(self, cmd: ChatCommand, outcome: TaskOutcome) -> None:
        """Memory update after the task: extract candidates from the user's message and record
        the outcome of analyses, plans and failures. Never fails the task."""
        if outcome.duplicate or outcome.state is TaskState.CANCELLED:
            return
        try:
            with self.store.read() as uow:
                record = uow.tasks.get(outcome.task_id)
                conversation = uow.conversations.get(outcome.conversation_id)
                project = (
                    uow.projects.get(conversation.project_id)
                    if conversation is not None and conversation.project_id
                    else None
                )
                reasoning = next(
                    (
                        r
                        for r in uow.reasoning.list(
                            conversation_id=outcome.conversation_id, limit=50, offset=0
                        )
                        if r.task_id == outcome.task_id
                    ),
                    None,
                )
                plan = uow.plans.by_task(outcome.task_id)
            if record is None:
                return
            levels = [
                str(record.understanding.get("privacy", "personal")),
                str(record.understanding.get("route_privacy", "public")),
            ]
            if project is not None:
                levels.append(str(project.metadata.get("privacy", "personal")))
            src = SourceRef(
                source_kind="user_message",
                conversation_id=outcome.conversation_id,
                message_id=record.user_message_id,
                task_id=record.id,
                project_id=project.id if project is not None else None,
                privacy=strictest(*levels),  # type: ignore[arg-type]
            )
            reports: dict[str, Any] = {}
            if record.user_message_id:
                reports["message"] = self.memory.observe_message(cmd.content, src).as_dict()
            mode = "plan" if plan is not None else "reason" if reasoning is not None else "chat"
            failed = outcome.state in (TaskState.FAILED, TaskState.BLOCKED)
            if mode != "chat" or failed:
                conclusion = (reasoning.result.get("conclusion") if reasoning else None) or None
                reports["outcome"] = self.memory.observe_task(
                    src.model_copy(update={"source_kind": "task_result"}),
                    objective=cmd.content,
                    mode=mode,
                    state=outcome.state.value,
                    error_code=str(outcome.error.get("code")) if outcome.error else None,
                    conclusion=conclusion if isinstance(conclusion, str) else None,
                    conclusion_status=(
                        "uncertain"
                        if reasoning is None or reasoning.confidence in (None, "low")
                        else reasoning.confidence
                    ),
                    plan_title=plan.objective if plan else None,
                    plan_status=plan.status if plan else None,
                    refs=reasoning_refs(reasoning),
                ).as_dict()
            summary = {k: {f: len(v) for f, v in r.items() if v} for k, r in reports.items()}
            with self.store.transaction() as uow:
                uow.tasks.add_event(
                    CoreTaskEvent(
                        task_id=record.id,
                        seq=uow.tasks.next_event_seq(record.id),
                        state=record.state,
                        detail={"step": "memory_update", "summary": summary},
                        created_at=self._clock(),
                    )
                )
        except Exception:
            log.exception("memory update failed for task %s", outcome.task_id)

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
                        await self._on_attempt(h, ev)
                    elif isinstance(ev, TextDelta):
                        h.parts.append(ev.text)
                        await self._send(h, {"type": "chat.delta", "index": index, "text": ev.text})
                        index += 1
                    elif isinstance(ev, RoutedStreamEnd):
                        self._save(h, routing_decision_id=ev.routed.decision_id)
                        return ev.routed.result
        except (RoutingError, ProviderError, StreamIncomplete, TimeoutError) as exc:
            await self._route_failure(h, u, exc)
            return None
        await self._fail(h, "no_result", "the router finished without a result")
        return None

    async def _on_attempt(self, h: _Handle, ev: RouteAttempt) -> None:
        self._save(h, routing_decision_id=ev.decision_id, provider=ev.provider, model=ev.model)
        # sticky for the task: once a prompt went to a hosted provider it has left the device,
        # even when that attempt failed and a local model answered (review fix)
        if h.egress.get("leaves_device") and ev.local:
            h.egress = {**h.egress, "fallback_local": True}
        else:
            h.egress = {"leaves_device": not ev.local, "cost_status": ev.cost_eligibility or None}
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
                **h.egress,
            },
        )

    async def _route_failure(
        self,
        h: _Handle,
        u: Understanding,
        exc: RoutingError | ProviderError | StreamIncomplete | TimeoutError,
    ) -> None:
        """Report a failed model call with its cause; shared by chat and reasoning."""
        if isinstance(exc, RoutingError):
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
            return
        if isinstance(exc, ProviderError):  # raised before any output was delivered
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
            return
        if isinstance(exc, StreamIncomplete):
            await self._partial(h, "incomplete", f"stream ended early ({exc.error_kind})")
            await self._fail(
                h,
                "stream_incomplete",
                f"{exc.provider}/{exc.model} stopped after partial output ({exc.error_kind}); "
                + (
                    "the partial answer is stored and marked incomplete"
                    if "".join(h.parts).strip()
                    else "no partial output was kept"
                ),
            )
            await self._send(h, {"type": "chat.incomplete", **self._result_refs(h)})
            return
        if isinstance(exc, TimeoutError):
            await self._partial(h, "incomplete", "task timeout")
            await self._fail(
                h, "timeout", f"no complete answer within {self.config.task_timeout_s:.0f}s"
            )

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
                # where the answer was produced: the HUD labels hosted (leaves this device) answers
                **h.egress,
            }
            message = self._store_message(h, "assistant", text, metadata)
        checks.append(self._readback(h, message, text))
        checks.append(self._usage_check(h))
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

    def _readback(self, h: _Handle, message: Message | None, text: str) -> Check:
        if message is None:
            return Check(name="persistence", status="failed", detail="nothing to store")
        with self.store.read() as uow:
            stored = list(
                uow.messages.list(h.record.conversation_id, after_seq=message.seq - 1, limit=1)
            )
        same = (
            bool(stored)
            and stored[0].id == message.id
            and digest(stored[0].content) == digest(text)
        )
        return Check(
            name="persistence",
            status="passed" if same else "failed",
            detail=f"message {message.id} read back intact (sha256 {digest(text)[:12]})"
            if same
            else "message could not be read back intact",
        )

    def _usage_check(self, h: _Handle, decisions: list[str] | None = None) -> Check:
        ids = decisions or ([h.record.routing_decision_id] if h.record.routing_decision_id else [])
        with self.store.read() as uow:
            usage = [r for d in ids for r in uow.usage.by_decision(d)]
        ok_usage = [r for r in usage if r.status == "ok"]
        return Check(
            name="usage_recorded",
            status="passed" if ok_usage else "warning",
            detail=(
                f"{len(usage)} usage record(s) for decision(s) {', '.join(ids)}; tokens "
                f"{sum(r.input_tokens or 0 for r in ok_usage)}/"
                f"{sum(r.output_tokens or 0 for r in ok_usage)}"
                if ok_usage
                else f"no successful usage record found for decision(s) {', '.join(ids) or '-'}"
            ),
        )

    async def _finish_checks(
        self, h: _Handle, verification: Verification, final: TaskState, started: float
    ) -> None:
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

    # ---- reasoning --------------------------------------------------------------------

    @staticmethod
    def _problem(
        text: str,
        u: Understanding,
        context: str | None,
        project: str | None,
        history: int,
    ) -> ProblemInput:
        lang = u.language
        return ProblemInput(
            text=text,
            language=lang,
            complexity=u.complexity,
            intent=u.intent,
            missing_information=[
                m.question_ar if lang == "ar" else m.question_en for m in u.missing_information
            ],
            supplied_context=context,
            project=project,
            history_turns=history,
        )

    async def _reason(
        self,
        h: _Handle,
        cmd: ChatCommand,
        u: Understanding,
        user_msg: Message,
        g: Gathered,
        p: Prepared,
        privacy: Privacy,
        raised: bool,
        actor: str,
        started: float,
    ) -> TaskOutcome:
        """Core -> Reasoning Engine -> Router. Stages 1-5 are rules; 6-11 need a model."""
        out = await self._analysis(
            h, cmd, u, user_msg, g, p, privacy, raised, actor, started, for_plan=False
        )
        assert isinstance(out, TaskOutcome)
        return out

    async def _analysis(
        self,
        h: _Handle,
        cmd: ChatCommand,
        u: Understanding,
        user_msg: Message,
        g: Gathered,
        p: Prepared,
        privacy: Privacy,
        raised: bool,
        actor: str,
        started: float,
        *,
        for_plan: bool,
    ) -> TaskOutcome | ReasoningResult:
        """The reasoning step. For a plan, a missing model, an oversized context or invalid
        model output leave a partial result (stages 1-5) that the planner is told about,
        instead of ending the task; router and provider failures still end it."""
        rep = p.rep
        max_out = cmd.max_output_tokens or self.config.reasoning_max_output_tokens
        now = self._clock()
        base = build_system_prompt(u, g, now)
        system = self.reasoning.system_prompt(p, base)
        request_text = self.reasoning.request_message(p)
        required = token_bound(system) + token_bound(request_text)
        rid = str(uuid.uuid4())
        record = ReasoningRecord(
            id=rid,
            task_id=h.record.id,
            conversation_id=h.record.conversation_id,
            status="running",
            problem_class=rep.classification.primary,
            strategy=p.strategy.id,
            problem=rep.model_dump(mode="json"),
            created_at=now,
            updated_at=now,
        )
        with self.store.transaction() as uow:
            uow.reasoning.insert(record)
            for st in p.stages:
                uow.reasoning.add_stage(_stage_row(rid, st, now))
        h.reasoning = record  # type: ignore[attr-defined]
        await self._transition(
            h,
            TaskState.MODEL_SELECTION,
            {
                "mode": "planning" if for_plan else "reasoning",
                "reasoning_id": rid,
                "problem_class": rep.classification.primary,
                "strategy": p.strategy.id,
                "strategy_status": p.strategy.status,
                "history_candidates": len(g.history),
                "required_tokens": required,
                "privacy": privacy,
                "privacy_raised_by_context": raised,
            },
        )
        for st in p.stages:
            await self._send(
                h,
                {
                    "type": "reasoning.stage",
                    "reasoning_id": rid,
                    "stage": st.model_dump(mode="json"),
                },
            )
        route = self.reasoning.route_request(
            p,
            privacy=privacy,
            accuracy=u.constraints.accuracy,
            input_tokens=required,
            max_output_tokens=max_out,
        )
        preview = self.router.evaluate(route)
        if preview.selected is None:
            limitation = (
                f"No eligible model for this analysis (task {route.task.value}, complexity "
                f"{route.complexity}): {preview.reason}. Stages 6-11 were not performed."
            )
            result = self.reasoning.partial(p, limitation)
            await self._reasoning_done(
                h, result, error={"code": "no_eligible_model", "message": preview.reason}
            )
            if for_plan:
                return result
            return await self._no_model(
                h,
                u,
                preview.reason,
                None,
                [r.model_dump(mode="json") for r in preview.rejected],
                appendix=render(result),
            )
        info = self.router.client.catalog.get(preview.selected.provider, preview.selected.model)
        window = info.context_window if info and info.context_window else 0
        extra = max(0, token_bound(system) - token_bound(base)) + max(
            0, token_bound(request_text) - token_bound(user_msg.content)
        )
        try:
            bundle = self.context.fit(
                g,
                u,
                context_window=window,
                max_output_tokens=max_out + extra,
                model_label=f"{preview.selected.provider}/{preview.selected.model}",
                now=now,
            )
        except ContextOverflow as exc:
            result = self.reasoning.partial(p, f"Context too large for the model: {exc}")
            await self._reasoning_done(
                h, result, error={"code": "context_overflow", "message": str(exc)}
            )
            if for_plan:
                return result
            return await self._notice(
                h,
                TaskState.BLOCKED,
                "notice",
                _msg(u, str(exc), str(exc)) + "\n\n" + render(result),
                {"code": "context_overflow", "cause": "context_exceeded", "message": str(exc)},
            )
        history = _history_without_objective(bundle.messages, content_marks.mark(user_msg.content))
        manifest = {
            **bundle.manifest,
            "reasoning": {"reasoning_id": rid, "structure_tokens_bound": extra},
        }
        self._save(h, context_manifest=manifest)
        await self._send(h, {"type": "task.context", "manifest": manifest})

        await self._transition(
            h, TaskState.REASONING, {"reasoning_id": rid, "task": route.task.value}
        )
        route = route.model_copy(update={"input_tokens": bundle.input_tokens + extra})
        done: AnalysisDone | None = None
        try:
            async with asyncio.timeout(self.config.task_timeout_s):
                async for ev in self.reasoning.analyze(
                    p,
                    route,
                    system=system,
                    history=history,
                    actor=actor,
                    conversation_id=h.record.conversation_id,
                    idle_timeout_s=self.config.stream_idle_timeout_s,
                ):
                    if isinstance(ev, RouteAttempt):
                        await self._on_attempt(h, ev)
                    else:
                        done = ev
        except InvalidModelOutput as exc:
            why = (
                f"The model's output was not a valid structured analysis after {exc.attempts} "
                "attempt(s); none of it was used."
            )
            result = self.reasoning.partial(p, why, status="failed")
            await self._reasoning_done(
                h, result, error={"code": "invalid_model_output", "errors": exc.errors[:12]}
            )
            if for_plan:
                return result
            ar = "لم يكن ناتج النموذج تحليلًا منظمًا صالحًا بعد محاولة الإصلاح؛ لم يُستخدم أي جزء منه."
            return await self._notice(
                h,
                TaskState.FAILED,
                "notice",
                _msg(u, why, ar) + "\n\n" + render(result),
                {
                    "code": "invalid_model_output",
                    "cause": "invalid_model_output",
                    "message": str(exc),
                    "errors": exc.errors[:12],
                    "decision_id": exc.decision_ids[-1] if exc.decision_ids else None,
                },
            )
        except (RoutingError, ProviderError, StreamIncomplete, TimeoutError) as exc:
            no_model = isinstance(exc, RoutingError) and exc.code == "no_eligible_model"
            result = self.reasoning.partial(
                p,
                f"Model analysis did not complete ({type(exc).__name__}: {exc}).",
                status="partial" if no_model else "failed",
            )
            await self._reasoning_done(
                h, result, error={"code": type(exc).__name__, "message": str(exc)[:300]}
            )
            await self._route_failure(h, u, exc)
            return self._outcome(h)
        except asyncio.CancelledError:
            result = self.reasoning.partial(
                p, "Cancelled before the analysis finished.", status="cancelled"
            )
            with contextlib.suppress(Exception):
                await self._reasoning_done(h, result, error={"code": "cancelled"})
            raise
        if done is None:
            await self._fail(h, "no_result", "the reasoning engine finished without a result")
            return self._outcome(h)
        if for_plan:
            await self._reasoning_done(h, done.result.model_copy(update={"status": "completed"}))
            h.decisions = list(done.decision_ids)  # type: ignore[attr-defined]
            return done.result
        return await self._verify_reasoning(h, done, started)

    async def _verify_reasoning(
        self, h: _Handle, done: AnalysisDone, started: float
    ) -> TaskOutcome:
        await self._transition(h, TaskState.VERIFYING)
        result, gen = done.result, done.generation
        use = result.model
        checks = [
            Check(
                name="response_received",
                status="passed",
                detail=f"{len(done.decision_ids)} routing decision(s); output accepted on attempt "
                f"{use.attempts if use else '?'}",
            ),
            Check(
                name="structured_output",
                status="warning" if use and use.repaired else "passed",
                detail="valid reasoning.v0 JSON with every reference resolved"
                + (" (after one repair request)" if use and use.repaired else ""),
            ),
            Check(
                name="output_not_truncated",
                status="warning" if gen.stop_reason in ("max_tokens", "length") else "passed",
                detail=f"stop reason {gen.stop_reason}",
            ),
            Check(
                name="hypotheses_labelled",
                status="passed",
                detail=f"{len(result.hypotheses)} hypothesis/hypotheses, all labelled hypothesis",
            ),
            Check(
                name="facts_quoted",
                status="warning" if result.unverified_claims else "passed",
                detail=f"{len(result.facts)} fact(s) quoted from the request or context; "
                f"{len(result.unverified_claims)} model claim(s) without a matching quote kept "
                "as unverified",
            ),
            Check(
                name="rule_checks",
                status="failed"
                if any(f.status == "failed" for f in result.findings)
                else "warning"
                if any(f.status == "warning" for f in result.findings)
                else "passed",
                detail="; ".join(f"{f.check}: {f.status}" for f in result.findings) or "none",
            ),
            Check(
                name="proposed_actions_not_executed",
                status="passed",
                detail=f"{len(result.recommended_actions)} recommended action(s) recorded; none "
                "executed, each requires authorization",
            ),
        ]
        text = render(result)
        output_ok = summarize(checks) != "failed"
        message = self._store_message(
            h,
            "assistant",
            text,
            {
                "kind": "analysis",
                "status": "completed" if output_ok else "failed_verification",
                "task_id": h.record.id,
                "request_id": h.record.request_id,
                "reasoning_id": h.reasoning.id,  # type: ignore[attr-defined]
                "routing_decision_id": h.record.routing_decision_id,
                "provider": gen.provider,
                "model": gen.model,
                "stop_reason": gen.stop_reason,
                "usage": gen.usage.model_dump(mode="json"),
                "confidence": result.confidence.level if result.confidence else None,
                "generated_by": "model, structured and checked by vector.reasoning rules",
                # where the analysis was produced (hosted model or this device), as for answers
                **h.egress,
            },
        )
        checks.append(self._readback(h, message, text))
        checks.append(self._usage_check(h, done.decision_ids))
        verification = Verification(status=summarize(checks), checks=checks)
        final = TaskState.FAILED if verification.status == "failed" else TaskState.COMPLETED
        self._save(h, result_message_id=message.id, verification=verification.to_dict())
        await self._reasoning_done(
            h,
            result.model_copy(
                update={"status": "completed" if final is TaskState.COMPLETED else "failed"}
            ),
            verification=verification.to_dict(),
            error={} if final is TaskState.COMPLETED else {"code": "verification_failed"},
        )
        await self._finish_checks(h, verification, final, started)
        if final is TaskState.COMPLETED:
            await self._send(
                h,
                {
                    "type": "chat.complete",
                    **self._result_refs(h),
                    "reasoning_id": h.reasoning.id,  # type: ignore[attr-defined]
                    "stop_reason": gen.stop_reason,
                    "usage": gen.usage.model_dump(mode="json"),
                    "verification": verification.to_dict(),
                },
            )
        return self._outcome(h, text)

    async def _reasoning_done(
        self,
        h: _Handle,
        result: ReasoningResult,
        *,
        verification: dict[str, Any] | None = None,
        error: dict[str, Any] | None = None,
    ) -> None:
        """Persist the final record and stages 6-11, then forward the new stages."""
        record: ReasoningRecord = h.reasoning  # type: ignore[attr-defined]
        now = self._clock()
        use = result.model
        updated = record.model_copy(
            update={
                "status": result.status,
                "selected_approach": result.selected_approach,
                "confidence": result.confidence.level if result.confidence else None,
                "provider": use.provider if use else h.record.provider,
                "model": use.model if use else h.record.model,
                "routing_decision_id": (use.decision_id if use else None)
                or h.record.routing_decision_id,
                "result": result.model_dump(mode="json"),
                "verification": verification or {},
                "error": error or {},
                "updated_at": now,
            }
        )
        new = [st for st in result.stages if st.index > 5]
        with self.store.transaction() as uow:
            uow.reasoning.update(updated)
            have = {r.idx for r in uow.reasoning.stages(record.id)}
            for st in new:
                if st.index not in have:
                    uow.reasoning.add_stage(_stage_row(record.id, st, now))
        h.reasoning = updated  # type: ignore[attr-defined]
        for st in new:
            await self._send(
                h,
                {
                    "type": "reasoning.stage",
                    "reasoning_id": record.id,
                    "stage": st.model_dump(mode="json"),
                },
            )

    # ---- planning ---------------------------------------------------------------------

    async def _plan(
        self,
        h: _Handle,
        cmd: ChatCommand,
        u: Understanding,
        user_msg: Message,
        g: Gathered,
        p: Prepared,
        privacy: Privacy,
        raised: bool,
        actor: str,
        started: float,
    ) -> TaskOutcome:
        """Core -> Reasoning -> Planning -> Router. The plan is stored for review; nothing in
        it is executed, and approving it later grants no permission."""
        if not self.tools:
            await self._transition(h, TaskState.MODEL_SELECTION, {"mode": "planning"})
            msg = "Planning is unavailable: Guardian's capability catalogue was not provided."
            return await self._notice(
                h,
                TaskState.BLOCKED,
                "notice",
                _msg(u, msg, "التخطيط غير متاح: لم يُزوَّد فهرس قدرات Guardian."),
                {"code": "planning_unavailable", "cause": "internal_error", "message": msg},
            )
        analysed = await self._analysis(
            h, cmd, u, user_msg, g, p, privacy, raised, actor, started, for_plan=True
        )
        if isinstance(analysed, TaskOutcome):
            return analysed
        result: ReasoningResult = analysed
        rid = h.reasoning.id  # type: ignore[attr-defined]
        reasoning_decisions: list[str] = list(getattr(h, "decisions", []))
        await self._transition(
            h,
            TaskState.PLANNING,
            {"reasoning_id": rid, "reasoning_status": result.status},
        )
        roles = self.planner.roles(privacy)
        drafted = self.planner.draft(result, roles=roles, reasoning_id=rid)
        plan = drafted.plan.model_copy(
            update={"generated_by": {**drafted.plan.generated_by, "privacy": privacy}}
        )
        validation = drafted.validation
        await self._send(
            h,
            {
                "type": "plan.stage",
                "stage": "draft",
                "strategy": drafted.strategy.id,
                "strategy_status": drafted.strategy.status,
                "tasks": len(plan.tasks),
                "valid": validation.valid,
            },
        )

        # optional model refinement (only with an eligible model; never assumed)
        max_out = cmd.max_output_tokens or self.config.planning_max_output_tokens
        now = self._clock()
        system = self.planner.system_prompt(build_system_prompt(u, g, now), plan)
        request_text = self.planner.request_message(plan, result)
        required = token_bound(system) + token_bound(request_text)
        route = self.planner.route_request(
            complexity=p.complexity,
            privacy=privacy,
            input_tokens=required,
            max_output_tokens=max_out,
        )
        preview = self.router.evaluate(route)
        done: PlanDone | None = None
        refinement: dict[str, Any] = {"performed": False}
        if preview.selected is None:
            refinement["reason"] = preview.reason
            refinement["rejected"] = [r.model_dump(mode="json") for r in preview.rejected][:10]
            plan = plan.model_copy(
                update={
                    "limitations": [
                        *plan.limitations,
                        f"No eligible model to refine the plan ({preview.reason}).",
                    ]
                }
            )
        else:
            try:
                async with asyncio.timeout(self.config.task_timeout_s):
                    async for ev in self.planner.refine(
                        drafted.__class__(plan, validation, drafted.strategy),
                        result,
                        route,
                        roles=roles,
                        system=system,
                        actor=actor,
                        conversation_id=h.record.conversation_id,
                        idle_timeout_s=self.config.stream_idle_timeout_s,
                    ):
                        if isinstance(ev, RouteAttempt):
                            await self._on_attempt(h, ev)
                        else:
                            done = ev
            except InvalidPlanOutput as exc:
                why = (
                    f"The model's plan was rejected after {exc.attempts} attempt(s) "
                    "(malformed output or failed validation); none of it was used and no plan "
                    "was stored."
                )
                ar = (
                    "رُفضت خطة النموذج بعد محاولة الإصلاح (ناتج غير صالح أو فشل التحقق)؛ "
                    "لم يُستخدم شيء منها ولم تُحفظ خطة."
                )
                listed = "\n".join(f"- {e}" for e in exc.errors[:12])
                return await self._notice(
                    h,
                    TaskState.FAILED,
                    "notice",
                    _msg(u, why, ar) + "\n\n" + listed,
                    {
                        "code": "invalid_model_output",
                        "cause": "invalid_model_output",
                        "message": str(exc),
                        "errors": exc.errors[:12],
                        "decision_id": exc.decision_ids[-1] if exc.decision_ids else None,
                    },
                )
            except (RoutingError, ProviderError, StreamIncomplete, TimeoutError) as exc:
                await self._route_failure(h, u, exc)
                return self._outcome(h)
            if done is None:
                await self._fail(h, "no_result", "the planning engine finished without a plan")
                return self._outcome(h)
            plan = done.plan.model_copy(
                update={"generated_by": {**done.plan.generated_by, "privacy": privacy}}
            )
            validation = done.validation
            refinement = {
                "performed": True,
                "attempts": plan.generated_by.get("attempts"),
                "ignored_fields": done.ignored,
            }
        return await self._verify_plan(
            h, u, plan, validation, refinement, reasoning_decisions, done, actor, cmd, started
        )

    async def _verify_plan(
        self,
        h: _Handle,
        u: Understanding,
        plan: Any,
        validation: Any,
        refinement: dict[str, Any],
        reasoning_decisions: list[str],
        done: PlanDone | None,
        actor: str,
        cmd: ChatCommand,
        started: float,
    ) -> TaskOutcome:
        await self._transition(h, TaskState.VERIFYING)
        view = self.plans.create(
            plan,
            validation,
            actor=actor,
            origin="model_refined" if done else "rules_template",
            conversation_id=h.record.conversation_id,
            project_id=cmd.project_id,
            task_id=h.record.id,
            reasoning_id=h.reasoning.id,  # type: ignore[attr-defined]
        )
        stored = self.plans.get(view.record.id)
        errors = [i for i in validation.issues if i.severity == "error"]
        checks = [
            Check(
                name="plan_valid",
                status="failed" if errors else "passed",
                detail=f"{len(errors)} error(s), "
                f"{sum(1 for i in validation.issues if i.severity == 'warning')} warning(s)",
            ),
            Check(
                name="reasoning_used",
                status="passed" if plan.reasoning.get("complete") else "warning",
                detail=f"reasoning result {plan.reasoning.get('status')}"
                + ("" if plan.reasoning.get("complete") else "; stages 6-11 missing, not assumed"),
            ),
            Check(
                name="model_refinement",
                status="passed" if refinement.get("performed") else "warning",
                detail="model plan accepted after validation"
                if refinement.get("performed")
                else f"not performed: {refinement.get('reason', 'no eligible model')}",
            ),
            Check(
                name="permissions_from_guardian_catalogue",
                status="passed",
                detail="permission levels recomputed from the capability catalogue"
                + (
                    f"; ignored model fields: {', '.join(refinement['ignored_fields'][:6])}"
                    if refinement.get("ignored_fields")
                    else ""
                ),
            ),
            Check(
                name="plan_not_executed",
                status="passed",
                detail="no task was executed; approval requires the user and grants nothing",
            ),
            Check(
                name="plan_persisted",
                status="passed"
                if stored is not None and stored.version.digest == plan.digest()
                else "failed",
                detail=f"plan {view.record.id} version 1, sha256 {plan.digest()[:16]}",
            ),
        ]
        no_model = not refinement.get("performed") and not plan.reasoning.get("complete")
        header_en = (
            "No AI model was available, so no model analysed the request or refined this plan. "
            "It is a rules template built from the request's structure.\n\n"
            if no_model
            else ""
        )
        header_ar = (
            "لم يتوفر أي نموذج ذكاء اصطناعي، لذلك لم يحلل أي نموذج الطلب ولم يحسّن هذه الخطة. "
            "إنها قالب قواعد مبني على بنية الطلب.\n\n"
            if no_model
            else ""
        )
        text = _msg(u, header_en, header_ar) + render_plan(
            plan,
            validation,
            status=view.record.status,
            version=view.version.version,
            digest=view.version.digest,
        )
        gen = done.generation if done else None
        message = self._store_message(
            h,
            "assistant" if done else "system",
            text,
            {
                "kind": "plan",
                "task_id": h.record.id,
                "request_id": h.record.request_id,
                "plan_id": view.record.id,
                "plan_version": view.version.version,
                "plan_digest": view.version.digest,
                "plan_status": view.record.status,
                "reasoning_id": h.reasoning.id,  # type: ignore[attr-defined]
                "provider": gen.provider if gen else None,
                "model": gen.model if gen else None,
                "generated_by": "model, validated by vector.planning rules"
                if done
                else "vector.planning rules template (not a model)",
            },
        )
        checks.append(self._readback(h, message, text))
        decisions = [*reasoning_decisions, *(done.decision_ids if done else [])]
        if decisions:
            checks.append(self._usage_check(h, decisions))
        verification = Verification(status=summarize(checks), checks=checks)
        final = TaskState.FAILED if verification.status == "failed" else TaskState.COMPLETED
        self._save(h, result_message_id=message.id, verification=verification.to_dict())
        await self._send(
            h,
            {
                "type": "plan.created",
                "plan_id": view.record.id,
                "version": view.version.version,
                "digest": view.version.digest,
                "status": view.record.status,
                "tasks": len(plan.tasks),
                "valid": validation.valid,
            },
        )
        await self._finish_checks(h, verification, final, started)
        if final is TaskState.COMPLETED:
            await self._send(
                h,
                {
                    "type": "chat.complete",
                    **self._result_refs(h),
                    "plan_id": view.record.id,
                    "reasoning_id": h.reasoning.id,  # type: ignore[attr-defined]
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
        *,
        appendix: str | None = None,
    ) -> TaskOutcome:
        cause = (
            no_model_cause(rejected) if rejected is not None else self._decision_cause(decision_id)
        )
        if cause == "local_only":
            en = (
                "This message is private / local only (marked so by you, by its project, or "
                "because it contains key material), so it is not sent to any hosted model, and "
                "no local model is installed here. Nothing left this device.\n"
                "To answer it, install a local model (models.local.yaml), or send it without "
                "the local-only mark if it may go to the hosted model."
            )
            ar = (
                "هذه الرسالة خاصة / محلية فقط (بتحديدك أو بتحديد مشروعها أو لأنها تحوي مفاتيح)، "
                "لذلك لا تُرسَل إلى أي نموذج مستضاف، ولا يوجد نموذج محلي مثبت هنا. لم يغادر شيء "
                "هذا الجهاز.\nللإجابة عنها: ثبّت نموذجًا محليًا (models.local.yaml)، أو أرسلها "
                "دون علامة «محلي فقط» إن كان يجوز إرسالها إلى النموذج المستضاف."
            )
            return await self._notice(
                h,
                TaskState.BLOCKED,
                "notice",
                _msg(u, en, ar),
                {
                    "code": "local_only",
                    "cause": "local_only",
                    "message": reason,
                    "decision_id": decision_id,
                    "rejected": (rejected or [])[:20],
                },
            )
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
            _msg(u, en, ar) + (f"\n\n{appendix}" if appendix else ""),
            {
                "code": "no_eligible_model",
                "cause": cause,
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
        metadata: dict[str, Any] | None = None,
    ) -> TaskOutcome:
        message = self._store_message(
            h,
            "system",
            text,
            {
                **(metadata or {}),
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

    # ---- camera perception -----------------------------------------------------------

    def _visual_context(self, h: _Handle, g: Gathered) -> None:
        """Attach the latest observation of this conversation as prompt data. A camera
        observation of the user's surroundings is personal data: the context privacy is raised
        accordingly, so routing treats it like other personal context."""
        if self.perception is None or not self.perception.enabled:
            return
        seen = self.perception.latest(h.record.conversation_id)
        if seen is None:
            return
        g.visual = PERCEPTION.context_block(seen)
        g.context_privacy = strictest(g.context_privacy, "personal")  # type: ignore[arg-type]

    async def _perceive(
        self,
        h: _Handle,
        u: Understanding,
        intent: PERCEPTION.PerceptionIntent,
        seen: PERCEPTION.Seen | None,
        started: float,
    ) -> TaskOutcome:
        assert self.perception is not None
        lang = intent.language
        if intent.kind == "model_object":
            await self._transition(
                h, TaskState.EXECUTING, {"mode": "perception", "kind": intent.kind, "model": None}
            )
            return await self._rules_answer(
                h,
                PERCEPTION.model_answer(seen, lang),
                "perception.model_object",
                [
                    Check(
                        name="no_invented_geometry",
                        status="passed",
                        detail="no 3D model was created from a single camera frame",
                    )
                ],
                started,
                {"observation_age_s": None if seen is None else round(seen.age_s, 1)},
            )
        pending = self.perception.open(intent.kind, lang, h.record.conversation_id)
        rid = self.perception.request_id(pending)
        await self._transition(
            h, TaskState.EXECUTING, {"mode": "perception", "kind": intent.kind, "model": None}
        )
        await self._send(
            h,
            {
                "type": "perception.request",
                "perception_request_id": rid,
                "kind": intent.kind,
                "language": lang,
                "timeout_s": self.perception.wait_s,
            },
        )
        out = await self.perception.wait(pending)
        await self._event(h, {"perception": out.reason or "observed", "request": rid})
        if out.seen is None:
            why = {
                "declined": (
                    "You declined the camera request; nothing was captured.",
                    "رفضت طلب الكاميرا؛ لم يُلتقط شيء.",
                ),
                "timeout": (
                    "No observation arrived in time. The camera starts only when you "
                    "allow it in the workspace.",
                    "لم تصل أي ملاحظة في الوقت المحدد. لا تعمل الكاميرا إلا بإذنك.",
                ),
            }.get(out.reason, (f"No observation: {out.reason}.", f"لا توجد ملاحظة: {out.reason}."))
            return await self._notice(
                h,
                TaskState.BLOCKED,
                "notice",
                why[1] if lang == "ar" else why[0],
                {
                    "code": "perception_" + (out.reason or "none"),
                    "cause": out.reason,
                    "message": why[0],
                },
            )
        text = PERCEPTION.answer(intent.kind, out.seen, lang)
        obs = out.seen.observation
        checks = [
            Check(
                name="observation_fresh",
                status="passed" if out.seen.age_s <= 60 else "failed",
                detail=f"observation {out.seen.age_s:.1f} s old",
            ),
            Check(
                name="processed_locally",
                status="passed" if obs.processing == "local_browser" else "failed",
                detail=f"processing {obs.processing}; frames are not sent to the server",
            ),
            Check(
                name="request_matched",
                status="passed" if obs.request_id == rid else "failed",
                detail=f"observation answers request {rid}",
            ),
        ]
        await self._send(
            h,
            {
                "type": "perception.observation",
                "perception_request_id": rid,
                "summary": obs.summary(),
                "counts": obs.label_counts(),
            },
        )
        return await self._rules_answer(
            h, text, "perception." + intent.kind, checks, started, {"observation": obs.summary()}
        )

    async def _rules_answer(
        self,
        h: _Handle,
        text: str,
        kind: str,
        checks: list[Check],
        started: float,
        extra: dict[str, Any],
    ) -> TaskOutcome:
        h.parts.append(text)
        await self._send(h, {"type": "chat.delta", "text": text})
        await self._transition(h, TaskState.VERIFYING)
        message = self._store_message(
            h,
            "assistant",
            text,
            {
                **extra,
                "kind": kind,
                "status": "completed",
                "task_id": h.record.id,
                "request_id": h.record.request_id,
                "generated_by": RULES,
            },
        )
        checks = [*checks, self._readback(h, message, text)]
        verification = Verification(status=summarize(checks), checks=checks)
        final = TaskState.FAILED if verification.status == "failed" else TaskState.COMPLETED
        self._save(h, result_message_id=message.id, verification=verification.to_dict())
        await self._finish_checks(h, verification, final, started)
        if final is TaskState.COMPLETED:
            await self._send(
                h,
                {
                    "type": "chat.complete",
                    **self._result_refs(h),
                    "stop_reason": "rules",
                    "usage": None,
                    "verification": verification.to_dict(),
                },
            )
        return self._outcome(h, text)

    # ---- modelling (Reality Engine) ---------------------------------------------------

    def _recent_owner_messages(self, h: _Handle, user_msg: Message) -> list[str]:
        """The owner's last few messages before this one (oldest first), so the safety boundary
        can read a follow-up ("make it shoot faster") together with what it refers to."""
        if user_msg.seq <= 1:
            return []
        with self.store.read() as uow:
            rows = list(
                uow.messages.list(
                    h.record.conversation_id, after_seq=max(0, user_msg.seq - 9), limit=8
                )
            )
        return [m.content for m in rows if m.role == "user" and m.seq < user_msg.seq][-3:]

    def _revision(
        self, h: _Handle, user_msg: Message, cmd: ChatCommand
    ) -> ENGINES.EngineIntent | None:
        """A change to the design this conversation made last ("the upper arm 320 mm")."""
        if user_msg.seq <= 1 or cmd.mode != "auto":
            return None
        with self.store.read() as uow:
            rows = list(
                uow.messages.list(
                    h.record.conversation_id, after_seq=max(0, user_msg.seq - 21), limit=20
                )
            )
        runs = [
            meta
            for m in reversed(rows)
            if (meta := m.metadata or {}).get("kind") == "engine.result"
            and isinstance(meta.get("arguments"), dict)
        ]
        on_screen = [r for r in runs if cmd.showing and r.get("execution_id") == cmd.showing]
        for run in (on_screen or runs)[:1]:
            return REVISE.read(cmd.content, str(run.get("tool_id")), run["arguments"])
        return None

    def _pending_model(self, h: _Handle, user_msg: Message) -> dict[str, Any] | None:
        """The pending modelling request, when the message just before this one asked for it."""
        if user_msg.seq <= 1:
            return None
        with self.store.read() as uow:
            prev = list(
                uow.messages.list(h.record.conversation_id, after_seq=user_msg.seq - 2, limit=1)
            )
        if not prev or prev[0].role != "system":
            return None
        meta = prev[0].metadata or {}
        if meta.get("code") != MODELING.PENDING_CODE or not isinstance(meta.get("pending"), dict):
            return None
        pending: dict[str, Any] = meta["pending"]
        return pending

    async def _model(
        self,
        h: _Handle,
        u: Understanding,
        intent: MODELING.Intent,
        actor: str,
        started: float,
    ) -> TaskOutcome:
        assert self.modeling is not None
        lang = "ar" if _msg(u, "en", "ar") == "ar" else "en"
        await self._send(
            h,
            {
                "type": "reality.intent",
                "parsed": intent.parsed.as_dict(),
                "missing": intent.missing,
                "merged": intent.merged,
            },
        )
        if intent.missing:
            return await self._notice(
                h,
                TaskState.WAITING_FOR_CLARIFICATION,
                "clarification",
                MODELING.question(intent.parsed, lang),
                {"code": MODELING.PENDING_CODE, "fields": intent.missing},
                {"pending": intent.parsed.as_dict()},
            )
        await self._transition(
            h, TaskState.EXECUTING, {"mode": "modeling", "tool": "reality.create", "model": None}
        )
        try:
            request = intent.parsed.to_request().model_dump(mode="json")
        except ValueError as exc:
            msg = str(exc).splitlines()[0][:300]
            return await self._notice(
                h,
                TaskState.BLOCKED,
                "notice",
                _msg(u, f"I can't model that: {msg}", f"لا يمكنني نمذجة ذلك: {msg}"),
                {"code": "invalid_model_request", "cause": "invalid_request", "message": msg},
            )
        res = await self.modeling.create(
            request, actor=actor, conversation_id=h.record.conversation_id, task_id=h.record.id
        )
        await self._event(
            h,
            {"modeling": res.status, "execution_id": res.execution_id, "scene_id": res.scene_id},
        )
        if res.status != "completed" or res.scene_id is None:
            why = str(res.error.get("message") or res.status)[:300]
            return await self._notice(
                h,
                TaskState.BLOCKED,
                "notice",
                _msg(
                    u,
                    f"The model was not created ({res.status}): {why}",
                    f"لم يُنشأ النموذج ({res.status}): {why}",
                ),
                {
                    "code": "modeling_" + res.status,
                    "cause": res.status,
                    "message": why,
                    "execution_id": res.execution_id,
                },
            )
        text = res.explanation.get(lang) or res.explanation.get("en", "")
        h.parts.append(text)
        await self._send(h, {"type": "chat.delta", "text": text})
        await self._transition(h, TaskState.VERIFYING)
        message = self._store_message(
            h,
            "assistant",
            text,
            {
                "kind": "reality.scene",
                "status": "completed",
                "task_id": h.record.id,
                "request_id": h.record.request_id,
                "generated_by": RULES,
                "scene_id": res.scene_id,
                "execution_id": res.execution_id,
            },
        )
        ov = res.overview
        checks = [
            Check(
                name="scene_valid",
                status="passed" if ov.get("meshed") else "failed",
                detail=f"scene {res.scene_id}: gears meshed={ov.get('meshed')}, "
                f"contact ratios {ov.get('contact_ratios')}",
            ),
            Check(
                name="parameters_from_user",
                status="passed"
                if ov.get("teeth") == request["teeth"]
                and ov.get("module_mm") == request["module_mm"]
                else "failed",
                detail=f"teeth {ov.get('teeth')} and module {ov.get('module_mm')} mm as requested",
            ),
            self._readback(h, message, text),
        ]
        verification = Verification(status=summarize(checks), checks=checks)
        final = TaskState.FAILED if verification.status == "failed" else TaskState.COMPLETED
        self._save(h, result_message_id=message.id, verification=verification.to_dict())
        await self._send(
            h,
            {
                "type": "reality.scene",
                "scene_id": res.scene_id,
                "overview": ov,
                "execution_id": res.execution_id,
            },
        )
        await self._finish_checks(h, verification, final, started)
        if final is TaskState.COMPLETED:
            await self._send(
                h,
                {
                    "type": "chat.complete",
                    **self._result_refs(h),
                    "stop_reason": "rules",
                    "usage": None,
                    "verification": verification.to_dict(),
                },
            )
        return self._outcome(h, text)

    async def _resolve_target(
        self, h: _Handle, u: Understanding, intent: ENGINES.EngineIntent, actor: str
    ) -> ENGINES.EngineIntent | TaskOutcome | None:
        """Resolve a device named in words against the home engine's own device list (read
        through the tool service, so Guardian checks home.read). A unique match gives the
        concrete intent; several equal matches ask the user; none returns None."""
        assert self.engines is not None
        lookup = getattr(self.engines, "devices", None)
        if lookup is None:
            return None
        devices = await lookup(
            actor=actor, conversation_id=h.record.conversation_id, task_id=h.record.id
        )
        resolved, candidates = ENGINES.resolve_device(intent, devices)
        if resolved is not None:
            return resolved
        if not candidates:
            return None
        names = ", ".join(str(d.get("name") or d.get("id")) for d in candidates[:6])
        return await self._notice(
            h,
            TaskState.WAITING_FOR_CLARIFICATION,
            "clarification",
            _msg(
                u,
                f"Which device do you mean: {names}?",
                f"أي جهاز تقصد: {names}؟",
            ),
            {"code": "engine_ambiguous_target", "candidates": [d.get("id") for d in candidates]},
        )

    async def _engine(
        self,
        h: _Handle,
        u: Understanding,
        intent: ENGINES.EngineIntent,
        actor: str,
        started: float,
    ) -> TaskOutcome:
        """An engine operation the Core selected by itself, run through the tool service
        (Guardian decides and audits); the reply is the engine's own result and verification."""
        assert self.engines is not None
        lang = "ar" if _msg(u, "en", "ar") == "ar" else "en"
        await self._send(
            h,
            {
                "type": "engine.intent",
                "engine": intent.engine,
                "tool_id": intent.tool_id,
                "arguments": intent.arguments,
            },
        )
        await self._transition(
            h, TaskState.EXECUTING, {"mode": "engine", "tool": intent.tool_id, "model": None}
        )
        res = await self.engines.run(
            intent.tool_id,
            intent.arguments,
            actor=actor,
            conversation_id=h.record.conversation_id,
            task_id=h.record.id,
        )
        await self._event(
            h, {"engine": res.status, "tool": intent.tool_id, "execution_id": res.execution_id}
        )
        if res.status != "completed":
            why = str(res.error.get("message") or res.status)[:300]
            if res.status == "awaiting_approval":
                text = _msg(
                    u,
                    f"{intent.tool_id} is waiting for your approval "
                    f"(execution {res.execution_id}).",
                    f"{intent.tool_id} بانتظار موافقتك (التنفيذ {res.execution_id}).",
                )
            else:
                text = _msg(
                    u,
                    f"The {intent.engine} engine did not complete ({res.status}): {why}",
                    f"لم يكتمل محرك {intent.engine} ({res.status}): {why}",
                )
            return await self._notice(
                h,
                TaskState.BLOCKED,
                "notice",
                text,
                {
                    "code": "engine_" + res.status,
                    "cause": res.status,
                    "message": why,
                    "execution_id": res.execution_id,
                    "tool_id": intent.tool_id,
                },
            )
        text = ENGINES.reply(intent, res, lang)
        h.parts.append(text)
        job = (res.output.get("data") or {}).get("job")
        shown: dict[str, Any] = {"tool_id": intent.tool_id, "execution_id": res.execution_id}
        if isinstance(job, str):  # the HUD opens the solver job (e.g. in the studio)
            shown["job"] = job
        await self._send(h, {"type": "engine.result", **shown})
        await self._send(h, {"type": "chat.delta", "text": text})
        await self._transition(h, TaskState.VERIFYING)
        message = self._store_message(
            h,
            "assistant",
            text,
            {
                "kind": "engine.result",
                "status": "completed",
                "task_id": h.record.id,
                "request_id": h.record.request_id,
                "generated_by": RULES,
                "tool_id": intent.tool_id,
                "execution_id": res.execution_id,
                # a later "make the upper arm longer" starts from these
                **({"arguments": intent.arguments} if intent.tool_id == REVISE.ARM else {}),
                # text of papers and pages stays data when a model reads this turn later
                **({"quotes": True} if intent.tool_id.startswith(TOOLPLAN.QUOTING) else {}),
            },
        )
        ver = res.output.get("verification")
        vstatus = ver.get("status") if isinstance(ver, dict) else None
        if isinstance(ver, str):
            vstatus = ver  # smart home reports verified / unverified (state read back)
        if vstatus is None and isinstance(res.output.get("verdict"), str):
            vstatus = res.output["verdict"]  # CAD reports valid / invalid
        checks = [
            Check(
                name="engine_verification",
                status="failed"
                if vstatus in ("failed", "refuted", "invalid", "unverified")
                else "passed",
                detail=f"{intent.tool_id}: engine verification {vstatus or 'not reported'}",
            ),
            self._readback(h, message, text),
        ]
        verification = Verification(status=summarize(checks), checks=checks)
        final = TaskState.FAILED if verification.status == "failed" else TaskState.COMPLETED
        self._save(h, result_message_id=message.id, verification=verification.to_dict())
        await self._finish_checks(h, verification, final, started)
        if final is TaskState.COMPLETED:
            await self._send(
                h,
                {
                    "type": "chat.complete",
                    **self._result_refs(h),
                    "stop_reason": "rules",
                    "usage": None,
                    "verification": verification.to_dict(),
                },
            )
        return self._outcome(h, text)

    async def _toolplan(
        self, h: _Handle, u: Understanding, cmd: ChatCommand, actor: str, started: float
    ) -> TaskOutcome | None:
        """Model-planned engine mission: the planner drafts a plan of engine tool calls, the
        plan is validated against the tool registry, each step runs through the tool service
        (Guardian decides and audits every call) and the result is verified. Returns None when
        the planner finds no tool work or cannot produce a valid plan, so the request falls
        through to the ordinary chat path."""
        tp = self.toolplanner
        await self._send(h, {"type": "plan.drafting", "planner": "model"})
        privacy = u.privacy if cmd.privacy is None else strictest(u.privacy, cmd.privacy)
        report = await tp.plan(
            cmd.content,
            actor=actor,
            conversation_id=h.record.conversation_id,
            privacy=privacy,
            context=self._studio_context(cmd) + self._plan_context(h, cmd.content, privacy),
        )
        summary = report.to_dict()
        await self._event(
            h,
            {
                "toolplan": report.status,
                "planned_by": summary["planned_by"],
                "rounds": len(report.rounds),
            },
        )
        busy = _planner_busy(report)
        if busy is not None:
            # the planning model was asked and failed for a passing reason (overloaded, rate
            # limit, timeout): say so instead of falling through to a chat route that would
            # report "no model configured", which is not true and sends the owner the wrong way
            named = f" ({busy.provider})" if busy.provider else ""
            daily = _daily_quota_only(busy.error)
            text = (
                _msg(
                    u,
                    "Today's free quota of the hosted planning models is used up, so nothing was "
                    "run. It resets at midnight Pacific time (08:00 UTC).",
                    "نفدت الحصة المجانية لهذا اليوم لنماذج التخطيط المستضافة، لذلك لم يُنفَّذ شيء. "
                    "تتجدد الحصة عند منتصف الليل بتوقيت المحيط الهادئ (08:00 UTC).",
                )
                if daily
                else _msg(
                    u,
                    f"The planning model{named} is busy right now (rate limit or overload), so "
                    "nothing was run. Please try again in a minute.",
                    f"نموذج التخطيط{named} مشغول الآن (حدّ الطلبات أو ضغط)، لذلك لم يُنفَّذ شيء. "
                    "يرجى المحاولة مرة أخرى بعد دقيقة.",
                )
            )
            return await self._notice(
                h,
                TaskState.FAILED,
                "notice",
                text,
                {
                    "code": "planner_quota_daily" if daily else "planner_busy",
                    "cause": "provider_unavailable",
                    "message": text,
                    "detail": (busy.error or "")[:200],
                },
            )
        if report.status != "planned":
            await self._send(
                h,
                {
                    "type": "plan.skipped",
                    "status": report.status,
                    "errors": report.validation_errors[:5],
                    "planned_by": summary["planned_by"],
                },
            )
            return None
        studio = _open_studio(cmd)
        if studio is not None and studio["added"] and report.plan is not None:
            report.complete = lambda plan: keep_added_parts(plan, studio)
            report.complete(report.plan)
        run = PlanRun.new(h.record.conversation_id, h.record.id, h.record.request_id, cmd.content)
        run.data = {**report_data(report), "actor": actor, "privacy": privacy}
        self.planruns.save(run)
        await self._send(
            h,
            {
                "type": "plan.proposed",
                "plan": report.plan,
                "planned_by": summary["planned_by"],
                "run_id": run.id,
                "context": report.context,
                "memory_inputs": report.memory_inputs,
            },
        )
        await self._transition(
            h,
            TaskState.EXECUTING,
            {
                "mode": "toolplan",
                "model": summary["planned_by"],
                "steps": len((report.plan or {}).get("steps") or []),
            },
        )

        async def notify(event: dict[str, Any]) -> None:
            await self._send(h, event)
            if event.get("type") == "plan.step" and event.get("state") != "run":
                self._save_run(run, report)

        await tp.execute(
            report,
            actor=actor,
            conversation_id=h.record.conversation_id,
            task_id=h.record.id,
            privacy=privacy,
            notify=notify,
        )
        summary = report.to_dict()
        self._save_run(run, report)
        if report.status == "awaiting_approval":
            last = report.steps[-1]
            text = _msg(
                u,
                f"{last.tool_id} is waiting for your approval (execution {last.execution_id}).",
                f"{last.tool_id} بانتظار موافقتك (التنفيذ {last.execution_id}).",
            )
            return await self._notice(
                h,
                TaskState.BLOCKED,
                "notice",
                text,
                {
                    "code": "toolplan_awaiting_approval",
                    "cause": "awaiting_approval",
                    "message": text,
                    "execution_id": last.execution_id,
                    "tool_id": last.tool_id,
                    "run_id": run.id,
                },
                {"toolplan": {**_plan_card(report.to_dict()), "run_id": run.id}},
            )
        text = toolplan_text(report, "ar" if _msg(u, "en", "ar") == "ar" else "en")
        h.parts.append(text)
        await self._send(h, {"type": "chat.delta", "text": text})
        await self._transition(h, TaskState.VERIFYING)
        planner = summary["planned_by"] or {}
        remembered = self._remember_plan(run, report)
        message = self._store_message(
            h,
            "assistant",
            text,
            {
                "kind": "toolplan.result",
                "status": report.status,
                "task_id": h.record.id,
                "request_id": h.record.request_id,
                "generated_by": {
                    "planner": f"{planner.get('provider')}/{planner.get('model')}",
                    "results": "engine tools (through Guardian)",
                },
                "toolplan": {**_plan_card(summary), "run_id": run.id, "remembered": remembered},
                "plan": report.plan,
                "planned_by": summary["planned_by"],
                "verified": report.verified,
                "steps": summary["steps"],
                "retried": summary["retried"],
                "checks": summary["checks"],
                "model_calls": summary["model_calls"],
                **_quoted(report),
            },
        )
        checks = [
            Check(
                name=f"step_{s.id}",
                status="passed"
                if s.status == "completed"
                and (s.tool_verification or "") not in TOOLPLAN.FAILED_VERIFICATION
                else "failed",
                detail=f"{s.tool_id}: {s.status}; tool verification "
                f"{s.tool_verification or 'not reported'}"[:300],
            )
            for s in report.steps
        ]
        checks += [
            Check(
                name=f"plan_check_{i + 1}",
                status="passed" if c["passed"] else "failed",
                detail=f"{c['step']}.{c['path']} {c['op']}: {c['detail']}"[:300],
            )
            for i, c in enumerate(report.checks)
        ]
        checks.append(self._readback(h, message, text))
        verification = Verification(status=summarize(checks), checks=checks)
        final = TaskState.FAILED if verification.status == "failed" else TaskState.COMPLETED
        self._save(h, result_message_id=message.id, verification=verification.to_dict())
        run.data["result_message_id"] = message.id
        self._save_run(run, report)
        await self._finish_checks(h, verification, final, started)
        if final is TaskState.COMPLETED:
            await self._send(
                h,
                {
                    "type": "chat.complete",
                    **self._result_refs(h),
                    "stop_reason": "toolplan",
                    "usage": None,
                    "verification": verification.to_dict(),
                },
            )
        return self._outcome(h, text)

    def _studio_context(self, cmd: ChatCommand) -> list[dict[str, Any]]:
        """What is open in the studio, for the planner."""
        line = self.studio.context(_open_studio(cmd)) if self.studio is not None else None
        if line is None:
            return []
        return [{"id": "studio", "kind": "open model", "content": line, "epistemic": "fact"}]

    def _plan_context(self, h: _Handle, objective: str, privacy: str) -> list[dict[str, Any]]:
        """Project memory relevant to a planned mission, given to the planner as CONTEXT (never
        evidence: answers are still computed by tools). Only active memories; never short-term
        echoes, conflicted records or memories more private than the request (those are
        withheld, not used to raise the route). Every retrieval is logged for the task."""
        try:
            with self.store.read() as uow:
                conv = uow.conversations.get(h.record.conversation_id)
            items = self.memory.for_context(
                objective,
                project_id=conv.project_id if conv is not None else None,
                conversation_id=h.record.conversation_id,
                limit=8,
            )
        except Exception:  # memory must never break planning
            log.exception("plan context retrieval failed for task %s", h.record.id)
            return []
        out: list[dict[str, Any]] = []
        entries: list[tuple[Any, bool, str]] = []
        for it in items:
            why = (
                # a record that a request failed says nothing the planner can use (live: five
                # "Request '…' ended as failed" items crowded out verified results)
                "failed-request record"
                if _FAILED_OUTCOME.match(it.content or "")
                else "short-term"
                if it.category == "short_term"
                else "unresolved conflict"
                if it.conflicted
                else "more private than the request"
                if PRIVACY_ORDER.get(it.privacy, 1) > PRIVACY_ORDER.get(privacy, 1)
                else "limit"
                if len(out) >= PLAN_CONTEXT_MAX
                else ""
            )
            entries.append((it, not why, f"plan context: {why or 'given as context'}"))
            if not why:
                out.append(
                    {"id": it.id, "kind": it.kind, "content": it.content, "epistemic": it.epistemic}
                )
        if entries:
            try:
                self.memory.log_access(h.record.id, entries)
            except Exception:
                log.exception("memory access log failed for task %s", h.record.id)
        return out

    def _remember_plan(self, run: PlanRun, report: Any) -> list[str]:
        """Save a verified plan result to memory (system record, run id in provenance).
        Unverified or failed plans are never saved. Returns the memory ids touched."""
        if not report.verified or report.status != "completed":
            return []
        if any(s.tool_id.startswith("home.") for s in report.steps):
            return []  # a live device reading or command is not a durable fact to plan from
        if _quoted(report):
            return []  # what a page or a paper says is not VECTOR's own verified result
        try:
            with self.store.read() as uow:
                conv = uow.conversations.get(run.conversation_id)
            results = [
                f"{s.id} {s.tool_id}: {s.output_preview[:120]}"
                for s in report.steps
                if s.status == "completed"
            ]
            rep = self.memory.observe_plan_result(
                SourceRef(
                    source_kind="plan",
                    conversation_id=run.conversation_id,
                    task_id=run.task_id,
                    project_id=conv.project_id if conv is not None else None,
                    privacy=str(run.data.get("privacy") or "personal"),
                ),
                run_id=run.id,
                objective=run.objective,
                answer=report.answer,
                results=results,
            )
        except Exception:
            log.exception("remembering plan run %s failed", run.id)
            return []
        ids = [*rep.created, *rep.reinforced, *rep.superseded]
        run.data["remembered"] = ids
        return ids

    def _save_run(self, run: PlanRun, report: Any) -> None:
        """Persist a plan run after a step or at the end (status follows the report)."""
        keep: dict[str, Any] = {
            k: run.data[k]
            for k in ("actor", "privacy", "result_message_id", "remembered")
            if k in run.data
        }
        run.data = {**report_data(report), **keep}
        status = report.status
        if status == "awaiting_approval":
            paused = next((s for s in reversed(report.steps) if s.status == status), None)
            run.paused_execution_id = paused.execution_id if paused else None
        else:
            run.paused_execution_id = None
        run.status = (
            "running"
            if status in ("planned", "executed")
            else status
            if status in ("awaiting_approval", "completed", "failed", "refused")
            else "failed"
        )
        self.planruns.save(run)

    async def resume_plan(self, run_id: str, *, by: str = "user:owner") -> dict[str, Any]:
        """Continue a plan run that paused for approval (or was interrupted by a restart).

        Completed steps keep their outputs and are not run again. For a paused step the held
        tool call runs only if the owner's approval is granted (Guardian checks the grant); a
        pending approval leaves the run paused, a denied one ends it as refused. The result is
        stored in the run's conversation like any plan result."""
        run = self.planruns.get(run_id)
        if run is None:
            raise KeyError(run_id)
        if run.status not in ("awaiting_approval", "interrupted"):
            return {"resumed": False, "reason": f"run is {run.status}", "run": run.public()}
        if self.toolplanner is None or self.engines is None or run_id in self._resuming:
            return {"resumed": False, "reason": "busy_or_unavailable", "run": run.public()}
        # a run stored before the safety boundary existed (or through another route) is
        # checked again: a crossing run is never continued
        if crossed := SAFETY.boundary(str(run.data.get("mission") or "")):
            return {
                "resumed": False,
                "reason": "safety_boundary",
                "detail": crossed,
                "run": run.public(),
            }
        self._resuming.add(run_id)
        try:
            return await self._resume(run, by)
        finally:
            self._resuming.discard(run_id)

    async def _resume(self, run: PlanRun, by: str) -> dict[str, Any]:
        tp = self.toolplanner
        report = report_from(run.data)
        actor = str(run.data.get("actor") or by)
        privacy = str(run.data.get("privacy") or "personal")
        if run.status == "awaiting_approval" and run.paused_execution_id:
            eid = run.paused_execution_id
            port: Any = self.engines  # api.engines.ToolEnginePort: execution / run_approved
            ex = port.execution(eid)
            if ex.status == "awaiting_approval":
                ex = await port.run_approved(eid, by=by)
            if ex.status == "awaiting_approval":
                return {"resumed": False, "reason": "approval_pending", "run": run.public()}
            err = str((ex.error or {}).get("message") or "")[:300] or None
            if not tp.apply_held(report, eid, ex.status, ex.output, err):
                self._save_run(run, report)
                text = toolplan_text(report, report.language)
                self._resume_message(run, report, "system", text, "toolplan.refused")
                return {"resumed": True, "run": self.planruns.get(run.id).public()}  # type: ignore[union-attr]
        else:
            # interrupted: steps without an output did not finish; they run again from scratch
            report.steps = [s for s in report.steps if s.id in report.outputs]
            report.status = "planned"
        run.status = "running"
        self.planruns.save(run)

        async def notify(event: dict[str, Any]) -> None:
            if event.get("type") == "plan.step" and event.get("state") != "run":
                self._save_run(run, report)
            if self.bus is not None:
                self.bus.emit("core.plan", {"run_id": run.id, **event}, "core")

        await tp.execute(
            report,
            actor=actor,
            conversation_id=run.conversation_id,
            task_id=run.task_id,
            privacy=privacy,
            notify=notify,
        )
        self._save_run(run, report)
        text = toolplan_text(report, report.language)
        if report.status == "awaiting_approval":
            self._resume_message(run, report, "system", text, "notice")
        else:
            msg = self._resume_message(run, report, "assistant", text, "toolplan.result")
            run.data["result_message_id"] = msg.id
            self.planruns.save(run)
        return {"resumed": True, "run": run.public()}

    def _resume_message(
        self, run: PlanRun, report: Any, role: str, text: str, kind: str
    ) -> Message:
        summary = report.to_dict()
        planner = summary["planned_by"] or {}
        remembered = self._remember_plan(run, report) if kind == "toolplan.result" else []
        with self.store.transaction() as uow:
            message = insert_message(
                uow,
                run.conversation_id,
                MessageCreate(
                    role=role,
                    content=text[:MAX_MESSAGE_CHARS],
                    metadata={
                        "kind": kind,
                        "status": report.status,
                        "task_id": run.task_id,
                        "request_id": f"{run.request_id}:resumed",
                        "resumed_from": run.paused_execution_id or "interrupted",
                        "generated_by": {
                            "planner": f"{planner.get('provider')}/{planner.get('model')}",
                            "results": "engine tools (through Guardian)",
                        },
                        "toolplan": {
                            **_plan_card(summary),
                            "run_id": run.id,
                            "remembered": remembered,
                        },
                        "verified": report.verified,
                        **_quoted(report),
                    },
                ),
            )
        self.conversations.announce(message)
        return message

    async def _mission(
        self, h: _Handle, u: Understanding, objective: str, started: float
    ) -> TaskOutcome:
        assert self.missions is not None
        # compiling is deterministic and starts nothing when values are missing, so the task
        # enters EXECUTING only once a mission was actually started or refused
        res = await self.missions.launch(objective, conversation_id=h.record.conversation_id)
        await self._event(h, {"mission": res.status, "mission_id": res.mission_id})
        if res.status != "needs_input":
            await self._transition(
                h, TaskState.EXECUTING, {"mode": "mission", "tool": None, "model": None}
            )
        if res.status == "needs_input":
            missing = ", ".join(res.missing)
            return await self._notice(
                h,
                TaskState.WAITING_FOR_CLARIFICATION,
                "clarification",
                _msg(
                    u,
                    f"Before I start this mission I need: {missing}. {res.question}".strip(),
                    f"قبل بدء هذه المهمة أحتاج إلى: {missing}. {res.question}".strip(),
                ),
                {"code": "mission_needs_input", "fields": res.missing},
            )
        if res.status == "planning" and res.plan_id:
            return await self._mission_planning(h, u, res, started)
        if res.status != "started" or res.mission_id is None:
            why = str(res.error.get("message") or res.status)[:300]
            return await self._notice(
                h,
                TaskState.BLOCKED,
                "notice",
                _msg(u, f"The mission was not started: {why}", f"لم تبدأ المهمة: {why}"),
                {"code": "mission_" + res.status, "cause": res.status, "message": why},
            )
        lines = [f"{s['id']} {s['title']} — {s['owner']} · {s['tool_id']}" for s in res.steps]
        text = _msg(
            u,
            f"Mission started: {res.title}. {len(res.steps)} steps, each checked by Guardian "
            "as its owning agent:\n" + "\n".join(lines) + "\nIt is running now; open "
            "Missions to follow it and to answer any approval it asks for. I will not call it "
            "done until its checks have run.",
            f"بدأت المهمة: {res.title}. {len(res.steps)} خطوات، يتحقق Guardian من كل خطوة "
            "باسم الوكيل المسؤول عنها:\n" + "\n".join(lines) + "\nالمهمة قيد التنفيذ الآن؛ "
            "افتح المهام لمتابعتها والرد على أي طلب موافقة.",
        )
        h.parts.append(text)
        await self._send(h, {"type": "chat.delta", "text": text})
        await self._transition(h, TaskState.VERIFYING)
        message = self._store_message(
            h,
            "assistant",
            text,
            {
                "kind": "mission.started",
                "status": "completed",
                "task_id": h.record.id,
                "request_id": h.record.request_id,
                "generated_by": RULES,
                "mission_id": res.mission_id,
                "digest": res.digest,
            },
        )
        checks = [
            Check(
                name="mission_started",
                status="passed",
                detail=f"mission {res.mission_id} ({res.template}) started; its own "
                "verification runs when its steps finish",
            ),
            Check(
                name="steps_bound",
                status="passed"
                if res.steps and all(s.get("tool_id") for s in res.steps)
                else "failed",
                detail=f"{len(res.steps)} steps, each bound to a registered tool and an owner",
            ),
            self._readback(h, message, text),
        ]
        verification = Verification(status=summarize(checks), checks=checks)
        final = TaskState.FAILED if verification.status == "failed" else TaskState.COMPLETED
        self._save(h, result_message_id=message.id, verification=verification.to_dict())
        await self._send(
            h,
            {
                "type": "mission.started",
                "mission_id": res.mission_id,
                "title": res.title,
                "steps": res.steps,
            },
        )
        await self._finish_checks(h, verification, final, started)
        if final is TaskState.COMPLETED:
            await self._send(
                h,
                {
                    "type": "chat.complete",
                    **self._result_refs(h),
                    "stop_reason": "rules",
                    "usage": None,
                    "verification": verification.to_dict(),
                },
            )
        return self._outcome(h, text)

    async def _mission_planning(
        self, h: _Handle, u: Understanding, res: Any, started: float
    ) -> TaskOutcome:
        """A configured model is planning the mission: say so, and claim nothing more."""
        text = _msg(
            u,
            "The Planning agent is preparing a plan for this mission with a language model. "
            "Guardian asks for your approval before each model call; the plan is validated "
            "(tools, agents, arguments, and every number against what you stated) before it "
            "runs. Open Missions to follow it. Nothing has run yet.",
            "يُعِدّ وكيل التخطيط خطة لهذه المهمة بنموذج لغوي. يطلب Guardian موافقتك قبل كل "
            "استدعاء للنموذج، وتُتحقق الخطة (الأدوات والوكلاء والوسائط وكل رقم مقابل ما ذكرته) "
            "قبل تنفيذها. افتح المهام لمتابعتها. لم يُنفَّذ شيء بعد.",
        )
        h.parts.append(text)
        await self._send(h, {"type": "chat.delta", "text": text})
        await self._transition(h, TaskState.VERIFYING)
        message = self._store_message(
            h,
            "assistant",
            text,
            {
                "kind": "mission.planning",
                "status": "completed",
                "task_id": h.record.id,
                "request_id": h.record.request_id,
                "generated_by": RULES,
                "plan_id": res.plan_id,
            },
        )
        checks = [
            Check(
                name="mission_planning",
                status="passed",
                detail=f"planning job {res.plan_id} started; nothing runs until its plan is "
                "validated",
            ),
            self._readback(h, message, text),
        ]
        verification = Verification(status=summarize(checks), checks=checks)
        final = TaskState.FAILED if verification.status == "failed" else TaskState.COMPLETED
        self._save(h, result_message_id=message.id, verification=verification.to_dict())
        await self._send(h, {"type": "mission.planning", "plan_id": res.plan_id})
        await self._finish_checks(h, verification, final, started)
        if final is TaskState.COMPLETED:
            await self._send(
                h,
                {
                    "type": "chat.complete",
                    **self._result_refs(h),
                    "stop_reason": "rules",
                    "usage": None,
                    "verification": verification.to_dict(),
                },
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
                **h.egress,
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


def _stage_row(reasoning_id: str, st: Any, now: datetime) -> ReasoningStageRow:
    return ReasoningStageRow(
        reasoning_id=reasoning_id,
        idx=st.index,
        name=st.name,
        status=st.status,
        method=st.method,
        summary=st.summary,
        output=st.model_dump(mode="json")["output"],
        created_at=now,
    )


def _history_without_objective(messages: list[ChatMessage], objective: str) -> list[ChatMessage]:
    """The fitted turns minus the objective (the reasoning request restates it verbatim)."""
    out = list(messages)
    if out and out[-1].role == "user" and out[-1].content.endswith(objective):
        rest = out[-1].content[: -len(objective)].rstrip()
        out = out[:-1] + ([ChatMessage(role="user", content=rest)] if rest else [])
    return out


def _wants_plan(p: Prepared) -> bool:
    """``auto`` mode: an explicit request for a plan ("make a plan …", "ضع خطة …") goes to the
    Planning Engine. Its output is a proposal for review; nothing is executed."""
    return p.rep.classification.primary == "planning"


def _wants_reasoning(u: Understanding, p: Prepared) -> bool:
    """``auto`` mode: analysis-type problems go to the Reasoning Engine."""
    if u.task.value == "programming" or u.output_format in ("code", "json"):
        return False
    rep = p.rep
    cls = rep.classification.primary
    if cls not in ANALYTIC_CLASSES:
        return False
    if u.intent == "analysis" or rep.contradictions:
        return True
    if cls in ("decision", "comparison"):
        return len(rep.options) >= 2 or u.complexity != "low"
    if cls == "design_constraint":
        return len(rep.constraints) >= 2
    if cls == "scientific_hypothesis":
        return True
    return p.complexity in ("high", "critical")


_TOOL_WORDS = re.compile(
    r"\b(?:solve|comput\w*|calculat\w*|integra\w*|derivative|differentiat\w*|simplif\w*|"
    r"factor\w*|limit|series|matrix|eigen\w*|determinant|equation\w*|simulat\w*|beam|truss|"
    r"frame|deflection|stress|load|heat|thermal|temperature|conduction|plate|holes?|cad|"
    r"dataset|data|csv|correlat\w*|statistic\w*|mean|median|regression|outliers?|papers?|"
    r"literature|research|studies|publications?|convert|units?|ode|oscillat\w*|decay|"
    r"propellers?|rotors?|multirotors?|quadrotors?|quadcopters?|hexa?copters?|octocopters?|drones?|"
    r"vtol|hover\w*|turbojets?|turbines?|brayton|thrust|payload|feasib\w*|"
    r"motors?|servos?|gear\w*|planetary|cycloidal|harmonic|strain[- ]wave|bearings?|shafts?|"
    r"(?:ball|lead|power)[- ]?screws?|screws?|belts?|pulleys?|couplings?|bellows|bowden|torque|"
    r"actuators?|series[- ]elastic|"
    r"robots?|robotic|kinematics?|manipulators?|scara|gantr\w*|puma|trajector\w*|jacobian|"
    r"urdf|workspaces?|"
    r"verify|check|multipl\w*|divid\w*|roots?|evaluat\w*)\b|"
    r"احسب|حل|معادل|تكامل|اشتق|مشتق|بسط|مصفوف|محاكا|عارض|انحراف|إجهاد|اجهاد|حمل|حرار|توصيل|"
    r"روبوت|ذراع آلي|حركيات|مسار حركة|"
    r"sensors?|camera|lens|field of view|netd|thermal imager|lidar|radar|ultrasonic|"
    r"time[- ]of[- ]flight|imu|gyro\w*|accelerometer|magnetometer|calibrat\w*|thermocouple|"
    r"pt100|thermistor|dew point|humidity|bearing|vibration|shunt|coverage|"
    r"مستشعر|حساس|كاميرا|مجال الرؤية|رادار|ليدار|معايرة|رطوبة|نقطة الندى|اهتزاز|محمل|"
    r"محرك|تروس|ترس|كوكبي|محمل|عمود الدوران|سير ناقل|لولب|عزم|"
    r"مروح|مراوح|طائرة|تحويم|نفاث|توربين|الدفع|حمولة|جدوى|"
    r"صفيح|ثقوب|ثقب|بيانات|إحصا|احصا|متوسط|انحدار|ارتباط|أبحاث|ابحاث|بحث|أوراق|اوراق|دراسات|"
    r"حوّل|حول|وحد|تحقق|اضرب|اقسم|جذر",
    re.I,
)


_FAILED_OUTCOME = re.compile(r"Request '.*' ended as (?:failed|cancelled|blocked)", re.S)


def _quoted(report: Any) -> dict[str, bool]:
    """The mark of a plan's answer that holds text of others: data when a model reads it later."""
    told = any(s.tool_id.startswith(TOOLPLAN.QUOTING) for s in report.steps)
    return {"quotes": True} if told else {}


def wants_tools(text: str) -> bool:
    """Cheap gate for the model planner: the request names something an engine tool does.
    It only decides whether to *ask* the planner; the planner may still answer "no tools"."""
    return len(text) >= 12 and _TOOL_WORDS.search(text) is not None


_SEQUENCE = re.compile(
    r"\b(?:then|and then|after that|afterwards|followed by|next,?|and (?:verify|check|"
    r"compare|compute|calculate|report))\b|ثم|وبعد ذلك|بعد ذلك|وتحقق|وقارن|واحسب",
    re.I,
)


def multi_step(text: str) -> bool:
    """The request asks for more than one operation in sequence."""
    return _SEQUENCE.search(text) is not None


def toolplan_text(report: Any, lang: str) -> str:
    """The reply for a model-planned mission: the outcome, what ran, how it was verified and
    which model planned it. Values come from the tools, never from the model."""
    planner = report.planner
    who = f"{planner.provider}/{planner.model}" if planner else "?"
    ar = lang == "ar"
    lines = []
    if report.answer:
        lines.append(report.answer)
    for s in report.steps:
        mark = "✓" if s.status == "completed" else "✗"
        ver = s.tool_verification or ("غير مذكور" if ar else "not reported")
        agent = getattr(s, "agent", None)
        by = (f" — وكيل {agent}" if ar else f" — {agent} agent") if agent else ""
        lines.append(
            f"{mark} {s.id} {s.tool_id} ({s.role}){by}: {s.status}; "
            + (f"تحقق الأداة: {ver}" if ar else f"tool verification: {ver}")
            + (f" — {str(s.error)[:300]}" if s.status == "failed" and s.error else "")
        )
    for c in report.checks:
        mark = "✓" if c["passed"] else "✗"
        lines.append(f"{mark} {c['step']}.{c['path']} {c['op']}: {c['detail']}")
    for f in getattr(report, "path_fixes", []) or []:
        lines.append(f"↪ {'مسار مُصحَّح' if ar else 'path corrected'}: {f}")
    review = getattr(report, "review", None)
    if review:
        note = f" — {review['note']}" if review.get("note") else ""
        lines.append(
            (f"وكيل التحقق: {review['verdict']}{note}")
            if ar
            else f"Verification agent review: {review['verdict']}{note}"
        )
    status = (
        ("تم التحقق" if report.verified else "لم يتم التحقق")
        if ar
        else ("verified" if report.verified else "NOT verified")
    )
    lines.append(
        (f"الخطة من {who} · {len(report.steps)} خطوات · {status}")
        if ar
        else f"Planned by {who} · {len(report.steps)} steps · {status}"
    )
    return "\n".join(lines)


_BUSY_MARKERS = (
    "overload",
    "rate limit",
    "rate_limit",
    "ratelimit",
    "429",
    "503",
    "timeout",
    "timed out",
    "temporarily",
    "unavailable",
    "quota",
)


PLAN_CONTEXT_MAX = 5


def _plan_card(summary: Mapping[str, Any]) -> dict[str, Any]:
    """What the HUD's plan card shows for a stored toolplan message: the plan, who planned it,
    each step's run (status, execution, timing, tool verification) and the checks."""
    return {
        k: summary.get(k)
        for k in (
            "status",
            "planned_by",
            "plan",
            "steps",
            "retried",
            "checks",
            "path_fixes",
            "context",
            "memory_inputs",
            "remembered",
            "team",
            "review",
            "verified",
        )
    }


def _daily_quota_only(error: str | None) -> bool:
    """Every planning model was refused for a used-up daily quota (nothing to wait for)."""
    e = (error or "").lower()
    return "daily_quota_used" in e and "provider_unavailable" not in e


def _planner_busy(report: Any) -> Any:
    """The failed planning call when the planner was unavailable for a passing provider
    reason (not when no planner is configured, which keeps the ordinary fall-through)."""
    if report.status != "planner_unavailable" or not report.model_calls:
        return None
    failed = [c for c in report.model_calls if not c.ok]
    if not failed or any(c.ok for c in report.model_calls):
        return None
    last = failed[-1]
    err = (last.error or "").lower()
    if "no eligible model" in err and ("provider_unavailable" in err or "daily_quota_used" in err):
        # a configured planning provider is cooling down after an error (e.g. a 429 rate
        # limit): it is busy, not missing, so "configure a provider" would be the wrong advice
        return last
    if "no eligible model" in err or "not configured" in err or "permission" in err:
        return None
    return last if any(m in err for m in _BUSY_MARKERS) else None
