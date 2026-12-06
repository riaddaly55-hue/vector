"""Coordinator engine: objective -> specialists -> assignments -> bounded, dependency-ordered
execution -> verification -> consolidation. Everything is persisted as it happens.

Guarantees:
* only agents relevant to the objective are used (``strategies.detect``), and only enabled
  agents found in the registry; unmatched needs are reported, not ignored;
* an assignment runs only after its dependencies finished usably; otherwise it is skipped
  with the reason (the verifier always runs, to report what is missing);
* at most ``max_parallel`` assignments of a run (and ``GLOBAL_LIMIT`` overall) run at once;
* every assignment has a timeout and can be cancelled; a run interrupted by a restart is
  marked ``interrupted`` at startup and can be resumed;
* results are validated against the protocol and stored insert-only; a malformed result is
  rejected and replaced by a coordinator-written failure, the rejected payload is kept;
* agents get permissions ``model.invoke``/``memory.read`` at most; nothing is executed.
"""

from __future__ import annotations

import asyncio
import contextlib
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from vector.agents.behaviours import RunContext
from vector.agents.consolidation import USABLE, consolidate
from vector.agents.context import ContextProvider
from vector.agents.definitions import V0_PERMISSIONS, AgentDefinition
from vector.agents.executors import AgentExecutor, ModelExecutor, _fail
from vector.agents.protocol import (
    PROTOCOL,
    AgentResult,
    Assignment,
    ProtocolError,
    check_result,
    parse_assignment,
    parse_result,
)
from vector.agents.registry import AgentRegistry, Entry
from vector.agents.strategies import choose, detect, edges
from vector.kernel import content as content_marks
from vector.memory import MemoryService
from vector.persistence.models import (
    AgentAssignmentRecord,
    AgentDependencyRow,
    AgentEventRow,
    AgentMemoryAccessRow,
    AgentMessageRow,
    AgentResultRow,
    AgentRunRecord,
)
from vector.persistence.ports import Store
from vector.planning import PlanningEngine
from vector.reasoning import ReasoningEngine
from vector.reasoning.schemas import ReasoningResult
from vector.reasoning.structure import ProblemInput
from vector.reasoning.text import lang_of
from vector.router import ModelRouter, RouteRequest

MAX_PARALLEL = 4  # hard cap per run (Chromebook)
MAX_TOOL_PROPOSALS = 3  # per assignment
GLOBAL_LIMIT = 4  # across all runs in this process
TERMINAL_RUN = ("completed", "completed_with_issues", "failed", "cancelled")
PRIVACY = {"public": 0, "personal": 1, "confidential": 2}


class CoordinationError(Exception):
    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


@dataclass
class CoordinatorConfig:
    max_parallel: int = 2
    execution: str = "rules"  # rules | model | auto


class ToolGateway(Protocol):
    """What the Coordinator needs from the tool service (injected; agents never import it)."""

    def describe_for_agents(self, ids: list[str]) -> list[dict[str, Any]]: ...

    async def submit(
        self,
        tool_id: str,
        arguments: dict[str, Any],
        *,
        actor: str,
        origin: dict[str, Any] | None = None,
        derived_from: list[str] | None = None,
        idempotency_key: str | None = None,
    ) -> Any: ...

    def deliverable(self, execution_id: str) -> dict[str, Any]: ...

    def mark_untrusted(self, scope: str, ref: str, kind: str) -> None: ...


class Coordinator:
    def __init__(
        self,
        store: Store,
        registry: AgentRegistry,
        router: ModelRouter,
        *,
        memory: MemoryService | None = None,
        planner: PlanningEngine | None = None,
        clock: Callable[[], datetime] | None = None,
        config: CoordinatorConfig | None = None,
    ) -> None:
        self.store = store
        self.registry = registry
        self.router = router
        self.memory = memory
        self.planner = planner
        self.reasoner = ReasoningEngine(router)
        self.context = ContextProvider(store, memory)
        self.model_executor = ModelExecutor(router)
        self.config = config or CoordinatorConfig()
        self._clock = clock or (lambda: datetime.now(UTC))
        self._global = asyncio.Semaphore(GLOBAL_LIMIT)
        self._cancel: dict[str, asyncio.Event] = {}
        self._running: set[str] = set()
        self._reasoning: dict[str, ReasoningResult] = {}
        self.tools: ToolGateway | None = None  # injected by the application (Day 11)

    # ---- planning a run ------------------------------------------------------------------

    def create_run(
        self,
        objective: str,
        *,
        actor: str = "user:owner",
        project_id: str | None = None,
        conversation_id: str | None = None,
        parent_task_id: str | None = None,
        privacy: str = "personal",
        execution: str | None = None,
        strategy: str | None = None,
        agents: list[str] | None = None,
        reasoning: ReasoningResult | None = None,
        max_parallel: int | None = None,
    ) -> AgentRunRecord:
        if not actor.startswith("user:"):
            raise CoordinationError("forbidden", "only the user can start a coordination run", 403)
        objective = objective.strip()
        if not objective:
            raise CoordinationError("invalid", "objective is empty")
        execution = execution or self.config.execution
        if execution not in ("rules", "model", "auto"):
            raise CoordinationError("invalid", f"unknown execution mode {execution!r}")
        parallel = max(1, min(MAX_PARALLEL, max_parallel or self.config.max_parallel))
        levels = [privacy]
        with self.store.read() as uow:
            if project_id is not None:
                project = uow.projects.get(project_id)
                if project is None:
                    raise CoordinationError("not_found", "project not found", 404)
                levels.append(str(project.metadata.get("privacy", "personal")))
            if conversation_id is not None:
                conv = uow.conversations.get(conversation_id)
                if conv is None:
                    raise CoordinationError("not_found", "conversation not found", 404)
                if conv.project_id != project_id:
                    raise CoordinationError(
                        "invalid", "the conversation belongs to a different project"
                    )
                levels.append("personal")
        run_privacy = max(levels, key=lambda p: PRIVACY.get(p, 1))
        language = lang_of(objective)
        if reasoning is None:
            prepared = self.reasoner.prepare(ProblemInput(text=objective, language=language))
            reasoning = self.reasoner.partial(
                prepared, "Prepared for the agent network: deterministic stages 1-5 only."
            )
        rep = reasoning.problem

        # 1-3. specialists
        selection: dict[str, Any]
        if agents is not None:
            chosen: dict[str, Entry] = {}
            for agent_id in dict.fromkeys(agents):
                e = self.registry.get(agent_id)
                if e is None:
                    raise CoordinationError("missing_agent", f"agent {agent_id} is not registered")
                if not e.enabled:
                    raise CoordinationError("agent_disabled", f"agent {agent_id} is disabled")
                if e.definition.kind != "specialist":
                    raise CoordinationError("invalid", f"{agent_id} is not a specialist")
                chosen[e.definition.task_categories[0]] = e
            selection = {"mode": "explicit", "requested": agents, "unmatched": []}
            cats = list(chosen)
        else:
            det = detect(objective, rep)
            chosen, unmatched = self.registry.match(det.categories)
            selection = {
                "mode": "detected",
                "signals": det.signals,
                "fallback": det.fallback,
                "unmatched": unmatched,
            }
            cats = [c for c in det.categories if c in chosen]
        if not chosen:
            raise CoordinationError(
                "no_agent",
                "no enabled specialist matches this objective "
                f"(needed: {selection.get('unmatched')})",
                422,
            )
        strat = choose(cats, strategy)
        pairs = edges(strat, cats)
        verifiers = self.registry.discover(kind="verifier")
        selection["verification"] = (
            verifiers[0].definition.id if verifiers else "unavailable: no enabled verifier"
        )

        # 4. assignments
        now = self._clock()
        run_id = str(uuid.uuid4())
        ids = {c: str(uuid.uuid4()) for c in cats}
        assignments: list[tuple[Assignment, list[tuple[Any, bool, str]]]] = []
        for c in cats:
            deps = tuple(ids[b] for b, after in pairs if after == c)
            if c == "critique":  # the critic challenges the other specialists' results
                deps = tuple(ids[x] for x in cats if x not in ("critique", "planning"))
            assignments.append(
                self._assignment(
                    chosen[c].definition,
                    ids[c],
                    run_id,
                    objective,
                    deps,
                    run_privacy,
                    language,
                    project_id,
                    conversation_id,
                    parent_task_id,
                    {"category": c, "signals": selection.get("signals", {}).get(c, [])},
                )
            )
        # Day 18: a scientific objective gets the Scientific Critic after the specialists
        # (outside the detected categories; verification then checks the critique too)
        critic_ids: list[str] = []
        if "science" in cats and "critique" not in cats:
            crit = self.registry.match(["critique"])[0].get("critique")
            selection["critic"] = crit.definition.id if crit else "unavailable: no enabled critic"
            if crit is not None:
                critic_ids.append(str(uuid.uuid4()))
                assignments.append(
                    self._assignment(
                        crit.definition,
                        critic_ids[0],
                        run_id,
                        objective,
                        tuple(ids[c] for c in cats if c != "planning"),
                        run_privacy,
                        language,
                        project_id,
                        conversation_id,
                        parent_task_id,
                        {"category": "critique", "signals": ["science selected"]},
                    )
                )
        if verifiers:
            v = verifiers[0].definition
            expected = {
                a.assignment_id: {
                    "agent_id": a.agent_id,
                    "required_outputs": list(a.required_outputs),
                }
                for a, _ in assignments
            }
            assignments.append(
                self._assignment(
                    v,
                    str(uuid.uuid4()),
                    run_id,
                    objective,
                    (*(ids[c] for c in cats), *critic_ids),
                    run_privacy,
                    language,
                    project_id,
                    conversation_id,
                    parent_task_id,
                    {"expected": expected},
                )
            )
        run = AgentRunRecord(
            id=run_id,
            objective=objective,
            language=language,
            status="planned",
            strategy=strat,
            categories=cats,
            selection=selection,
            project_id=project_id,
            conversation_id=conversation_id,
            parent_task_id=parent_task_id,
            actor=actor,
            privacy=run_privacy,
            execution=execution,
            max_parallel=parallel,
            created_at=now,
            updated_at=now,
        )
        with self.store.transaction() as uow:
            uow.agents.insert_run(run)
            self._event(
                uow,
                run_id,
                None,
                "run_created",
                {
                    "strategy": strat,
                    "categories": cats,
                    "selection": selection,
                    "privacy": run_privacy,
                    "execution": execution,
                    "max_parallel": parallel,
                },
            )
            for seq, (a, _log) in enumerate(assignments, start=1):
                uow.agents.insert_assignment(
                    AgentAssignmentRecord(
                        id=a.assignment_id,
                        run_id=run_id,
                        seq=seq,
                        agent_id=a.agent_id,
                        agent_version=a.agent_version,
                        status="pending",
                        body=a.model_dump(mode="json"),
                        created_at=now,
                        updated_at=now,
                    )
                )
            for a, log in assignments:
                for dep in a.depends_on:
                    uow.agents.add_dependency(
                        AgentDependencyRow(
                            run_id=run_id, assignment_id=a.assignment_id, depends_on=dep
                        )
                    )
                uow.agents.add_message(
                    AgentMessageRow(
                        run_id=run_id,
                        seq=0,
                        assignment_id=a.assignment_id,
                        direction="to_agent",
                        kind="assignment",
                        protocol=PROTOCOL,
                        body=a.model_dump(mode="json"),
                        created_at=now,
                    )
                )
                for rank, (m, included, why) in enumerate(log, start=1):
                    uow.agents.add_memory_access(
                        AgentMemoryAccessRow(
                            run_id=run_id,
                            assignment_id=a.assignment_id,
                            memory_id=m.id,
                            rank=rank,
                            included=included,
                            reasons=[*m.reasons, why],
                            created_at=now,
                        )
                    )
                self._event(
                    uow,
                    run_id,
                    a.assignment_id,
                    "assignment_created",
                    {
                        "agent_id": a.agent_id,
                        "depends_on": list(a.depends_on),
                        "memories": sum(1 for _, inc, _ in log if inc),
                        "withheld_memories": sum(1 for _, inc, _ in log if not inc),
                        "tools_matched": [
                            {"tool_id": t["tool_id"], "available": t["available"]}
                            for t in a.context.tools
                        ],
                    },
                )
        if self.tools is not None and content_marks.has_untrusted(objective):
            # Quoted/pasted material in the objective taints the run: tool actions proposed
            # by agents in this run need approval (Guardian rule tainted_action).
            self.tools.mark_untrusted(f"run:{run_id}", f"objective:{run_id}", "user_quoted")
        self._reasoning[run_id] = reasoning
        return run

    def _assignment(
        self,
        d: AgentDefinition,
        aid: str,
        run_id: str,
        objective: str,
        deps: tuple[str, ...],
        privacy: str,
        language: str,
        project_id: str | None,
        conversation_id: str | None,
        parent: str | None,
        inputs: dict[str, Any],
    ) -> tuple[Assignment, list[tuple[Any, bool, str]]]:
        scope = tuple(p for p in d.permissions if p in V0_PERMISSIONS)
        ctx, log = self.context.build(
            d,
            objective=objective,
            project_id=project_id,
            conversation_id=conversation_id,
            privacy=privacy,
            upstream=deps,
        )
        if self.tools is not None and d.tools:
            ctx = ctx.model_copy(
                update={"tools": tuple(self.tools.describe_for_agents(list(d.tools)))}
            )
        a = parse_assignment(
            {
                "assignment_id": aid,
                "run_id": run_id,
                "parent_task_id": parent,
                "agent_id": d.id,
                "agent_version": d.version,
                "objective": objective,
                "instructions": [f"Act as the {d.name}.", *d.responsibilities],
                "inputs": inputs,
                "context": ctx.model_dump(mode="json"),
                "required_outputs": list(d.required_outputs()),
                "acceptance_criteria": [
                    "every required output references at least one finding",
                    "claims cite evidence from the given material or are labelled unverified",
                    "uncertainties and limitations are stated",
                    "no action is executed; actions are proposals",
                ],
                "depends_on": list(deps),
                "timeout_s": self.registry.timeout_for(d.id),
                "permission_scope": list(scope),
                "privacy": privacy,
                "language": language,
            }
        )
        return a, log

    # ---- execution -----------------------------------------------------------------------

    async def run(self, objective: str, **kw: Any) -> AgentRunRecord:
        run = self.create_run(objective, **kw)
        return await self.execute(run.id)

    async def execute(self, run_id: str, *, _continuing: bool = False) -> AgentRunRecord:
        with self.store.read() as uow:
            run = uow.agents.get_run(run_id)
            records = list(uow.agents.assignments(run_id)) if run else []
            stored = {r.assignment_id: r for r in uow.agents.results(run_id)} if run else {}
        if run is None:
            raise CoordinationError("not_found", "run not found", 404)
        if run.status not in ("planned", "interrupted") and not _continuing:
            raise CoordinationError("invalid_state", f"run is {run.status}", 409)
        if run_id in self._running:
            raise CoordinationError("invalid_state", "run is already executing", 409)
        self._running.add(run_id)
        cancel = self._cancel.setdefault(run_id, asyncio.Event())
        reasoning = self._reasoning.get(run_id) or self._prepare(run.objective, run.language)
        ctx = RunContext(reasoning=reasoning, planner=self.planner)
        assignments = {r.id: parse_assignment(r.body) for r in records}
        status = {r.id: r.status for r in records}
        results: dict[str, AgentResult] = {k: parse_result(v.body) for k, v in stored.items()}
        for aid, st in status.items():
            if st not in ("completed", "partial") and aid not in results and not _continuing:
                status[aid] = "pending"
        self._update_run(
            run,
            status="running",
            event=("run_started", {"resumed": bool(results), "already_done": sorted(results)}),
        )
        sem = asyncio.Semaphore(run.max_parallel)
        tasks: dict[asyncio.Task[AgentResult], str] = {}
        try:
            while True:
                if cancel.is_set():
                    break
                pending = [aid for aid, st in status.items() if st == "pending"]
                for aid in pending:
                    a = assignments[aid]
                    deps = [status[d] for d in a.depends_on]
                    if any(d in ("pending", "running") for d in deps):
                        continue
                    entry = self.registry.get(a.agent_id)
                    blocked = [d for d in a.depends_on if status[d] not in USABLE]
                    if blocked and (entry is None or entry.definition.kind != "verifier"):
                        status[aid] = "skipped"
                        self._finish_assignment(
                            run_id,
                            a,
                            "skipped",
                            {
                                "code": "dependency_unusable",
                                "message": "dependencies did not finish usably: "
                                + ", ".join(
                                    f"{assignments[d].agent_id}={status[d]}" for d in blocked
                                ),
                            },
                        )
                        continue
                    status[aid] = "running"
                    upstream = {d: results[d] for d in a.depends_on if d in results}
                    t = asyncio.create_task(self._one(run, a, upstream, ctx, sem))
                    tasks[t] = aid
                if not tasks:
                    if any(st == "pending" for st in status.values()):
                        for aid, st in status.items():  # unreachable: cyclic or orphaned
                            if st == "pending":
                                status[aid] = "skipped"
                                self._finish_assignment(
                                    run_id,
                                    assignments[aid],
                                    "skipped",
                                    {"code": "unschedulable", "message": "dependencies unmet"},
                                )
                    break
                cancel_wait: asyncio.Task[Any] = asyncio.create_task(cancel.wait())
                waiting: list[asyncio.Task[Any]] = [*tasks, cancel_wait]
                done, _ = await asyncio.wait(waiting, return_when=asyncio.FIRST_COMPLETED)
                cancel_wait.cancel()
                for t in list(tasks):
                    if t not in done:
                        continue
                    aid = tasks.pop(t)
                    result = t.result()
                    results[aid] = result
                    status[aid] = result.status
        except asyncio.CancelledError:
            cancel.set()
            raise
        finally:
            if cancel.is_set():
                for t in tasks:
                    t.cancel()
                for t, aid in list(tasks.items()):
                    with contextlib.suppress(asyncio.CancelledError, Exception):
                        r = await t
                        results[aid] = r
                        status[aid] = r.status
                    if status[aid] == "running":
                        status[aid] = "cancelled"
                for aid, st in status.items():
                    if st in ("pending", "running"):
                        status[aid] = "cancelled"
                        self._finish_assignment(
                            run_id,
                            assignments[aid],
                            "cancelled",
                            {"code": "cancelled", "message": "the run was cancelled"},
                        )
            self._running.discard(run_id)
        return self._conclude(
            run_id, list(assignments.values()), status, results, cancelled=cancel.is_set()
        )

    async def _one(
        self,
        run: AgentRunRecord,
        a: Assignment,
        upstream: Mapping[str, AgentResult],
        ctx: RunContext,
        sem: asyncio.Semaphore,
    ) -> AgentResult:
        entry = self.registry.get(a.agent_id)
        async with sem, self._global:
            started = self._clock()
            with self.store.transaction() as uow:
                rec = next(r for r in uow.agents.assignments(run.id) if r.id == a.assignment_id)
                uow.agents.update_assignment(
                    rec.model_copy(
                        update={
                            "status": "running",
                            "attempt": rec.attempt + 1,
                            "started_at": started,
                            "updated_at": started,
                        }
                    )
                )
                self._event(
                    uow,
                    run.id,
                    a.assignment_id,
                    "assignment_started",
                    {"agent_id": a.agent_id, "attempt": rec.attempt + 1},
                )
            if entry is None or not entry.enabled:
                result = _fail(
                    a,
                    "refused",
                    "agent_unavailable",
                    f"agent {a.agent_id} is not registered or is disabled",
                )
            elif set(a.permission_scope) - V0_PERMISSIONS:
                result = _fail(
                    a,
                    "refused",
                    "permission_refused",
                    "assignment requests permissions that do not exist in V0",
                )
            else:
                executor, why = self._executor(run, entry, a)
                self._event_now(
                    run.id,
                    a.assignment_id,
                    "executor_selected",
                    {"executor": executor.kind, "reason": why},
                )
                try:
                    async with asyncio.timeout(a.timeout_s):
                        result = await executor.run(entry.definition, a, upstream, ctx)
                    delivered = await self._submit_tools(run, a, result)
                    if delivered:  # return the results to the requesting agent
                        a2 = self._with_results(run.id, a, delivered)
                        async with asyncio.timeout(a.timeout_s):
                            again = await executor.run(entry.definition, a2, upstream, ctx)
                        result = again.model_copy(
                            update={"proposals": (*result.proposals, *again.proposals)}
                        )
                except TimeoutError:
                    result = _fail(
                        a,
                        "timed_out",
                        "timeout",
                        f"no result within {a.timeout_s:g}s (timeout policy: {a.timeout_policy})",
                    )
                except asyncio.CancelledError:
                    self._record_result(
                        run.id, a, _fail(a, "cancelled", "cancelled", "the run was cancelled")
                    )
                    raise
                except Exception as exc:  # an agent bug must not break the run
                    result = _fail(a, "failed", "agent_error", f"{type(exc).__name__}: {exc}"[:500])
            return self._record_result(run.id, a, result)

    # ---- tools ---------------------------------------------------------------------------

    async def _submit_tools(
        self, run: AgentRunRecord, a: Assignment, result: AgentResult
    ) -> list[dict[str, Any]]:
        """Submit the agent's structured tool proposals. Guardian decides each one; results
        that are ready are returned for delivery, others wait for the user's approval."""
        if self.tools is None or result.status not in ("completed", "partial"):
            return []
        offered = {str(t.get("tool_id")) for t in a.context.tools}
        delivered: list[dict[str, Any]] = []
        proposals = [p for p in result.proposals if p.tool_id][:MAX_TOOL_PROPOSALS]
        for n, p in enumerate(proposals):
            assert p.tool_id is not None
            if p.tool_id not in offered:
                self._event_now(
                    run.id,
                    a.assignment_id,
                    "tool_proposal_rejected",
                    {"tool_id": p.tool_id, "code": "tool_not_offered"},
                )
                continue
            try:
                rec = await self.tools.submit(
                    p.tool_id,
                    dict(p.arguments),
                    actor=f"agent:{a.agent_id}",
                    origin={
                        "run_id": run.id,
                        "assignment_id": a.assignment_id,
                        "conversation_id": run.conversation_id,
                    },
                    idempotency_key=f"{a.assignment_id}:{n}:{p.tool_id}",
                )
            except Exception as exc:  # the tool service refused the proposal itself
                self._event_now(
                    run.id,
                    a.assignment_id,
                    "tool_proposal_rejected",
                    {"tool_id": p.tool_id, "code": getattr(exc, "code", type(exc).__name__)},
                )
                continue
            self._event_now(
                run.id,
                a.assignment_id,
                "tool_proposed",
                {
                    "tool_id": p.tool_id,
                    "execution_id": rec.id,
                    "status": rec.status,
                    "approval_id": rec.approval_id,
                    "tainted": rec.tainted,
                    "rule": (rec.decision or {}).get("rule"),
                },
            )
            if rec.status not in ("awaiting_approval", "proposed", "running"):
                delivered.append(self.tools.deliverable(rec.id))
        return delivered

    def _with_results(
        self, run_id: str, a: Assignment, delivered: list[dict[str, Any]]
    ) -> Assignment:
        with self.store.transaction() as uow:
            for d in delivered:
                uow.agents.add_message(
                    AgentMessageRow(
                        run_id=run_id,
                        seq=0,
                        assignment_id=a.assignment_id,
                        direction="to_agent",
                        kind="tool_result",
                        protocol=PROTOCOL,
                        body=d,
                        created_at=self._clock(),
                    )
                )
                self._event(
                    uow,
                    run_id,
                    a.assignment_id,
                    "tool_result_delivered",
                    {
                        "execution_id": d.get("execution_id"),
                        "tool_id": d.get("tool_id"),
                        "status": d.get("status"),
                        "trust": d.get("trust"),
                    },
                )
        return a.model_copy(update={"inputs": {**a.inputs, "tool_results": delivered}})

    async def deliver_tool_result(
        self, run_id: str, execution_id: str, *, actor: str
    ) -> AgentRunRecord:
        """After the user approved and ran a proposed tool, return its result to the agent
        that asked for it: a follow-up assignment for that agent plus a fresh verification,
        then re-consolidation. The earlier result is kept and marked superseded."""
        if not actor.startswith("user:"):
            raise CoordinationError("forbidden", "only the user can deliver tool results", 403)
        if self.tools is None:
            raise CoordinationError("unavailable", "no tool service is configured", 503)
        with self.store.read() as uow:
            run = uow.agents.get_run(run_id)
            records = list(uow.agents.assignments(run_id)) if run else []
            messages = list(uow.agents.messages(run_id)) if run else []
            results = {r.assignment_id for r in uow.agents.results(run_id)} if run else set()
        if run is None:
            raise CoordinationError("not_found", "run not found", 404)
        if run.status not in ("completed", "completed_with_issues", "failed"):
            raise CoordinationError("invalid_state", f"run is {run.status}", 409)
        d = self.tools.deliverable(execution_id)
        origin = d.get("origin") or {}
        if origin.get("run_id") != run_id:
            raise CoordinationError("invalid", "the tool execution belongs to another run")
        if d.get("status") in ("awaiting_approval", "proposed", "running"):
            raise CoordinationError(
                "invalid_state", f"the tool execution is {d.get('status')}", 409
            )
        if any(
            m.kind == "tool_result" and m.body.get("execution_id") == execution_id for m in messages
        ):
            raise CoordinationError("duplicate", "this result was already delivered", 409)
        by_id = {r.id: parse_assignment(r.body) for r in records}
        original = by_id.get(str(origin.get("assignment_id")))
        if original is None:
            raise CoordinationError("invalid", "the requesting assignment is unknown")
        superseded = {
            str(x.inputs.get("follow_up_of"))
            for x in by_id.values()
            if x.inputs.get("follow_up_of")
        }
        now = self._clock()
        follow = original.model_copy(
            update={
                "assignment_id": str(uuid.uuid4()),
                "depends_on": (),
                "inputs": {
                    **original.inputs,
                    "tool_results": [d],
                    "follow_up_of": original.assignment_id,
                },
            }
        )
        superseded.add(original.assignment_id)
        latest = [
            x
            for x in by_id.values()
            if x.assignment_id not in superseded
            and x.assignment_id in results
            and x.agent_id != "verification"
            and (e := self.registry.get(x.agent_id)) is not None
            and e.definition.kind == "specialist"
        ]
        specialists = [*latest, follow]
        new = [follow]
        verifiers = self.registry.discover(kind="verifier")
        if verifiers:
            v = verifiers[0].definition
            va, _ = self._assignment(
                v,
                str(uuid.uuid4()),
                run_id,
                run.objective,
                tuple(x.assignment_id for x in specialists),
                run.privacy,
                run.language,
                run.project_id,
                run.conversation_id,
                run.parent_task_id,
                {
                    "expected": {
                        x.assignment_id: {
                            "agent_id": x.agent_id,
                            "required_outputs": list(x.required_outputs),
                        }
                        for x in specialists
                    }
                },
            )
            new.append(va)
        seq = max((r.seq for r in records), default=0)
        with self.store.transaction() as uow:
            for i, x in enumerate(new, start=1):
                uow.agents.insert_assignment(
                    AgentAssignmentRecord(
                        id=x.assignment_id,
                        run_id=run_id,
                        seq=seq + i,
                        agent_id=x.agent_id,
                        agent_version=x.agent_version,
                        status="pending",
                        body=x.model_dump(mode="json"),
                        created_at=now,
                        updated_at=now,
                    )
                )
                for dep in x.depends_on:
                    uow.agents.add_dependency(
                        AgentDependencyRow(
                            run_id=run_id, assignment_id=x.assignment_id, depends_on=dep
                        )
                    )
                uow.agents.add_message(
                    AgentMessageRow(
                        run_id=run_id,
                        seq=0,
                        assignment_id=x.assignment_id,
                        direction="to_agent",
                        kind="assignment",
                        protocol=PROTOCOL,
                        body=x.model_dump(mode="json"),
                        created_at=now,
                    )
                )
            uow.agents.add_message(
                AgentMessageRow(
                    run_id=run_id,
                    seq=0,
                    assignment_id=follow.assignment_id,
                    direction="to_agent",
                    kind="tool_result",
                    protocol=PROTOCOL,
                    body=d,
                    created_at=now,
                )
            )
            self._event(
                uow,
                run_id,
                follow.assignment_id,
                "tool_result_delivered",
                {
                    "execution_id": execution_id,
                    "tool_id": d.get("tool_id"),
                    "status": d.get("status"),
                    "trust": d.get("trust"),
                    "by": actor,
                    "follow_up_of": original.assignment_id,
                },
            )
        return await self.execute(run_id, _continuing=True)

    def _executor(self, run: AgentRunRecord, e: Entry, a: Assignment) -> tuple[AgentExecutor, str]:
        default = e.executor
        if default is not None and (
            e.definition.kind != "specialist" or e.definition.id == "planning"
        ):
            return default, "deterministic agent"
        if run.execution == "model":
            return self.model_executor, "execution mode: model"
        if run.execution == "auto":
            route = RouteRequest(task=e.definition.model_task, privacy=a.privacy)
            ev = self.router.evaluate(route)
            if ev.selected is not None:
                return (
                    self.model_executor,
                    f"model eligible: {ev.selected.provider}/{ev.selected.model}",
                )
            if default is None:
                return self.model_executor, "no rule executor; model path reports the failure"
            return default, f"no eligible model ({ev.reason}); deterministic rules used"
        if default is None:
            return self.model_executor, "no rule executor attached"
        return default, "execution mode: rules"

    def _record_result(self, run_id: str, a: Assignment, result: AgentResult) -> AgentResult:
        problems: list[str] = []
        try:
            result = parse_result(result.model_dump(mode="json"))
            problems = check_result(result, a)
        except ProtocolError as exc:
            problems = exc.errors
        now = self._clock()
        with self.store.transaction() as uow:
            if problems:
                uow.agents.add_message(
                    AgentMessageRow(
                        run_id=run_id,
                        seq=0,
                        assignment_id=a.assignment_id,
                        direction="from_agent",
                        kind="result_rejected",
                        protocol=PROTOCOL,
                        body={"problems": problems, "payload": result.model_dump(mode="json")},
                        created_at=now,
                    )
                )
                self._event(
                    uow, run_id, a.assignment_id, "result_rejected", {"problems": problems[:10]}
                )
                result = _fail(
                    a,
                    "failed",
                    "malformed_result",
                    "; ".join(problems)[:1000],
                    executor=result.executor,
                )
            uow.agents.insert_result(
                AgentResultRow(
                    assignment_id=a.assignment_id,
                    run_id=run_id,
                    agent_id=a.agent_id,
                    status=result.status,
                    digest=result.digest(),
                    body=result.model_dump(mode="json"),
                    created_at=now,
                )
            )
            uow.agents.add_message(
                AgentMessageRow(
                    run_id=run_id,
                    seq=0,
                    assignment_id=a.assignment_id,
                    direction="from_agent",
                    kind="result",
                    protocol=PROTOCOL,
                    body=result.model_dump(mode="json"),
                    created_at=now,
                )
            )
            rec = next(r for r in uow.agents.assignments(run_id) if r.id == a.assignment_id)
            uow.agents.update_assignment(
                rec.model_copy(
                    update={
                        "status": result.status,
                        "finished_at": now,
                        "updated_at": now,
                        "error": result.error.model_dump() if result.error else {},
                    }
                )
            )
            self._event(
                uow,
                run_id,
                a.assignment_id,
                "assignment_finished",
                {
                    "agent_id": a.agent_id,
                    "status": result.status,
                    "executor": result.executor,
                    "findings": len(result.findings),
                    "routing_decisions": (result.model or {}).get("decision_ids", []),
                    "error": result.error.model_dump() if result.error else None,
                },
            )
        return result

    def _finish_assignment(
        self, run_id: str, a: Assignment, status: str, error: dict[str, Any]
    ) -> None:
        now = self._clock()
        with self.store.transaction() as uow:
            rec = next(r for r in uow.agents.assignments(run_id) if r.id == a.assignment_id)
            uow.agents.update_assignment(
                rec.model_copy(
                    update={"status": status, "error": error, "updated_at": now, "finished_at": now}
                )
            )
            self._event(uow, run_id, a.assignment_id, f"assignment_{status}", error)

    def _conclude(
        self,
        run_id: str,
        assignments: list[Assignment],
        status: dict[str, str],
        results: dict[str, AgentResult],
        *,
        cancelled: bool,
    ) -> AgentRunRecord:
        verifier_ids = {
            e.definition.id for e in self.registry.list() if e.definition.kind == "verifier"
        }
        with self.store.read() as uow:
            run = uow.agents.get_run(run_id)
            events = list(uow.agents.events(run_id))
        assert run is not None
        superseded = {
            str(a.inputs["follow_up_of"])
            for a in assignments
            if a.inputs.get("follow_up_of") and a.assignment_id in results
        }
        done_verifiers = [
            a for a in assignments if a.agent_id in verifier_ids and a.assignment_id in results
        ]
        superseded |= {a.assignment_id for a in done_verifiers[:-1]}
        kept = [a for a in assignments if a.assignment_id not in superseded]
        report = consolidate(
            kept,
            {k: v for k, v in status.items() if k not in superseded},
            {k: v for k, v in results.items() if k not in superseded},
            verifier_ids=verifier_ids,
            language=run.language,
        )
        report["superseded_assignments"] = sorted(superseded)
        report["tools"] = self._tool_summary(events)
        if cancelled:
            final = "cancelled"
        elif report["status"] == "no_usable_results":
            final = "failed"
        elif report["status"] == "consistent_but_unverified_content" and all(
            status[a.assignment_id] == "completed" for a in kept
        ):
            final = "completed"
        else:
            final = "completed_with_issues"
        with self.store.transaction() as uow:
            if report["verification"]["performed"]:
                self._event(
                    uow,
                    run_id,
                    None,
                    "verification_completed",
                    {"verdict": report["verification"]["verdict"]},
                )
            self._event(
                uow,
                run_id,
                None,
                "consolidated",
                {
                    "status": report["status"],
                    "contradictions": len(report["contradictions"]),
                    "missing_outputs": len(report["missing_outputs"]),
                },
            )
        now = self._clock()
        return self._update_run(
            run,
            status=final,
            report=report,
            finished_at=now,
            event=("run_finished", {"status": final}),
        )

    def _tool_summary(self, events: list[Any]) -> dict[str, Any]:
        proposed = [e for e in events if e.kind == "tool_proposed"]
        delivered = {
            e.detail.get("execution_id") for e in events if e.kind == "tool_result_delivered"
        }
        items = []
        computations = []
        analyses = []
        programming = []
        discovery = []
        for e in proposed:
            eid = e.detail.get("execution_id")
            current = e.detail.get("status")
            d: dict[str, Any] = {}
            if self.tools is not None and eid:
                with contextlib.suppress(Exception):
                    d = self.tools.deliverable(eid)
                    current = d.get("status", current)
            items.append(
                {
                    "execution_id": eid,
                    "tool_id": e.detail.get("tool_id"),
                    "assignment_id": e.assignment_id,
                    "status": current,
                    "approval_id": e.detail.get("approval_id"),
                    "delivered": eid in delivered,
                }
            )
            if d.get("engineering"):
                eng = d["engineering"]
                analyses.append(
                    {
                        "execution_id": eid,
                        "assignment_id": e.assignment_id,
                        "analysis_id": eng.get("analysis_id"),
                        "status": eng.get("status"),
                        "overall": eng.get("overall"),
                        "verification_status": eng.get("verification_status"),
                        "selection": (eng.get("selection") or {}).get("status"),
                        "feasibility": "engineering_feasibility_not_established",
                    }
                )
            if d.get("programming"):
                prog = d["programming"]
                programming.append(
                    {
                        "execution_id": eid,
                        "assignment_id": e.assignment_id,
                        "tool_id": prog.get("tool_id"),
                        "record_id": prog.get("record_id"),
                        "status": prog.get("status"),
                        "executed": False,
                        "reproduced": False,
                    }
                )
            if d.get("discovery"):
                disc = d["discovery"]
                discovery.append(
                    {
                        "execution_id": eid,
                        "assignment_id": e.assignment_id,
                        "tool_id": disc.get("tool_id"),
                        "discovery_id": disc.get("discovery_id"),
                        "hypothesis": disc.get("hypothesis"),
                        "status": disc.get("status"),
                        "hypotheses_are_findings": False,
                    }
                )
            if d.get("computation_id"):
                sim = d.get("simulation") or {}
                computations.append(
                    {
                        "execution_id": eid,
                        "tool_id": d.get("tool_id"),
                        "assignment_id": e.assignment_id,
                        "computation_id": d.get("computation_id"),
                        "verification_status": d.get("verification_status"),
                        **(
                            {
                                "simulation_id": sim.get("simulation_id"),
                                "name": sim.get("name"),
                                "specification_digest": sim.get("specification_digest"),
                                "warnings": sim.get("warnings", []),
                            }
                            if sim
                            else {}
                        ),
                    }
                )
        return {
            "proposed": items,
            "computations": computations,
            "engineering_analyses": analyses,
            "programming_records": programming,
            "discovery_projects": discovery,
            "awaiting_approval": [i for i in items if i["status"] == "awaiting_approval"],
            "note": "tool results are untrusted data; proposals are not authorizations",
        }

    # ---- control and recovery ------------------------------------------------------------

    def cancel(self, run_id: str, *, actor: str) -> AgentRunRecord:
        if not actor.startswith("user:"):
            raise CoordinationError("forbidden", "only the user can cancel a run", 403)
        with self.store.read() as uow:
            run = uow.agents.get_run(run_id)
        if run is None:
            raise CoordinationError("not_found", "run not found", 404)
        if run.status in TERMINAL_RUN:
            raise CoordinationError("invalid_state", f"run is already {run.status}", 409)
        self._cancel.setdefault(run_id, asyncio.Event()).set()
        if run_id in self._running:
            return self._update_run(run, event=("run_cancel_requested", {"by": actor}))
        with self.store.read() as uow:
            pending = [
                r
                for r in uow.agents.assignments(run_id)
                if r.status
                not in ("completed", "partial", "failed", "refused", "timed_out", "skipped")
            ]
        for r in pending:
            self._finish_assignment(
                run_id,
                parse_assignment(r.body),
                "cancelled",
                {"code": "cancelled", "message": f"cancelled by {actor}"},
            )
        return self._update_run(
            run,
            status="cancelled",
            finished_at=self._clock(),
            event=("run_cancelled", {"by": actor}),
        )

    def recover_interrupted(self) -> int:
        """At startup: runs and assignments left ``running`` by a stopped process."""
        with self.store.read() as uow:
            stale = list(uow.agents.runs(statuses=["running"], limit=10_000))
        for run in stale:
            with self.store.transaction() as uow:
                for r in uow.agents.assignments(run.id):
                    if r.status == "running":
                        uow.agents.update_assignment(
                            r.model_copy(
                                update={
                                    "status": "interrupted",
                                    "updated_at": self._clock(),
                                    "error": {
                                        "code": "interrupted",
                                        "message": "the server stopped during this assignment",
                                    },
                                }
                            )
                        )
            self._update_run(
                run,
                status="interrupted",
                event=("run_interrupted", {"reason": "the server stopped before the run finished"}),
            )
        return len(stale)

    async def resume(self, run_id: str, *, actor: str) -> AgentRunRecord:
        if not actor.startswith("user:"):
            raise CoordinationError("forbidden", "only the user can resume a run", 403)
        with self.store.read() as uow:
            run = uow.agents.get_run(run_id)
        if run is None:
            raise CoordinationError("not_found", "run not found", 404)
        if run.status != "interrupted":
            raise CoordinationError(
                "invalid_state", f"only interrupted runs resume ({run.status})", 409
            )
        self._update_run(run, event=("run_resumed", {"by": actor}))
        return await self.execute(run_id)

    # ---- inspection ----------------------------------------------------------------------

    def get(self, run_id: str) -> dict[str, Any]:
        with self.store.read() as uow:
            run = uow.agents.get_run(run_id)
            if run is None:
                raise CoordinationError("not_found", "run not found", 404)
            return {
                "run": run.model_dump(mode="json"),
                "assignments": [a.model_dump(mode="json") for a in uow.agents.assignments(run_id)],
                "dependencies": [
                    d.model_dump(mode="json") for d in uow.agents.dependencies(run_id)
                ],
                "results": [r.model_dump(mode="json") for r in uow.agents.results(run_id)],
                "events": [e.model_dump(mode="json") for e in uow.agents.events(run_id)],
                "messages": [m.model_dump(mode="json") for m in uow.agents.messages(run_id)],
                "memory_access": [
                    m.model_dump(mode="json") for m in uow.agents.memory_accesses(run_id)
                ],
            }

    def runs(self, *, limit: int = 50, offset: int = 0) -> list[AgentRunRecord]:
        with self.store.read() as uow:
            return list(uow.agents.runs(limit=limit, offset=offset))

    # ---- helpers -------------------------------------------------------------------------

    def _prepare(self, objective: str, language: str) -> ReasoningResult:
        p = self.reasoner.prepare(ProblemInput(text=objective, language=language))
        return self.reasoner.partial(p, "Prepared for the agent network (after restart).")

    def _event(
        self, uow: Any, run_id: str, aid: str | None, kind: str, detail: dict[str, Any]
    ) -> None:
        uow.agents.add_event(
            AgentEventRow(
                run_id=run_id,
                seq=0,
                assignment_id=aid,
                kind=kind,
                detail=detail,
                created_at=self._clock(),
            )
        )

    def _event_now(self, run_id: str, aid: str | None, kind: str, detail: dict[str, Any]) -> None:
        with self.store.transaction() as uow:
            self._event(uow, run_id, aid, kind, detail)

    def _update_run(
        self,
        run: AgentRunRecord,
        *,
        event: tuple[str, dict[str, Any]] | None = None,
        **changes: Any,
    ) -> AgentRunRecord:
        with self.store.transaction() as uow:
            current = uow.agents.get_run(run.id) or run
            new = current.model_copy(update={**changes, "updated_at": self._clock()})
            uow.agents.update_run(new)
            if event is not None:
                self._event(uow, run.id, None, event[0], event[1])
        return new
