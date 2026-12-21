"""Mission Engine REST routes and the adapters that connect the engine to the platform.

The engine (``vector.missions``) is a pure library. This module wires its ports:

* tools — the tool service: every step is a Guardian-checked, audited tool execution proposed as
  the owning agent (``agent:<id>``); approved executions run only when the user triggers them;
* agents — the agent registry: a step's tool must be one its agent is defined to use, and a
  disabled agent owns nothing;
* storage — the ``mission`` table (document with row-version guard) and the append-only
  ``mission_event`` log; every change is also published on the event bus (``mission.*``).

A mission runs as a background task: ``start`` and ``approvals`` return at once, and the client
follows the mission through ``GET`` or the event stream. Approving a paused step needs the
administrative-actions setting, like every other approval (the token holder is the owner).
"""

from __future__ import annotations

import asyncio
import contextlib
import re
import time
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from vector.agents import mission_agent_work
from vector.api.data import Ctx
from vector.core import safety as SAFETY
from vector.core.missions import MissionLaunch
from vector.guardian.errors import PermissionDenied
from vector.guardian.models import USER
from vector.jobs import JobQueue, hold
from vector.kernel.events import Event
from vector.memory.models import SourceRef
from vector.missions import (
    TEMPLATES,
    Execution,
    Mission,
    MissionEngine,
    MissionError,
    compile_objective,
    validate,
)
from vector.missions.dynamic import (
    ModelReply,
    Planner,
    PlanTrace,
    ToolCard,
    build_cards,
    consolidate,
)
from vector.missions.report import add_outcome
from vector.persistence.models import JobRow, MissionEventRow, MissionRow
from vector.providers.errors import ErrorKind, ProviderError
from vector.providers.types import ChatMessage
from vector.router.service import RoutingError
from vector.router.types import RouteRequest, TaskCategory
from vector.tools import ToolError

ACTOR = "user:owner"
APPROVAL_WAIT_S = 900.0  # a model call waits this long for the user's decision


def _mission_ids(provenance: dict[str, Any]) -> list[str]:
    first = (provenance.get("references") or {}).get("mission")
    ids = [str(x) for x in provenance.get("missions") or []]
    return ids if first is None or first in ids else [str(first), *ids]


def _value_lines(m: Mission) -> list[str]:
    return [f"{v['name']} = {v['value']}{(' ' + v['unit']) if v.get('unit') else ''}"
            for v in m.values]  # fmt: skip


class ToolServicePort:
    def __init__(self, tools: Any) -> None:
        self.svc = tools

    @staticmethod
    def _ex(rec: Any) -> Execution:
        out = (rec.result or {}).get("output") if rec.status == "completed" else None
        return Execution(
            execution_id=rec.id,
            status=rec.status,
            output=out,
            decision=dict(rec.decision or {}),
            approval_id=rec.approval_id,
            error=dict(rec.error or {}),
        )

    def exists(self, tool_id: str) -> bool:
        return self.svc.registry.get(tool_id) is not None

    async def submit(
        self,
        tool_id: str,
        arguments: dict[str, Any],
        *,
        actor: str,
        origin: dict[str, str],
        derived_from: Sequence[str] = (),
    ) -> Execution:
        try:
            rec = await self.svc.submit(
                tool_id,
                arguments,
                actor=actor,
                origin=origin,
                derived_from=sorted(set(derived_from)) or None,
            )
        except ToolError as exc:
            raise MissionError(exc.code, exc.message, status=exc.status) from exc
        return self._ex(rec)

    async def execute_approved(self, execution_id: str) -> Execution:
        try:
            rec = await self.svc.execute_approved(execution_id, by=ACTOR)
        except ToolError as exc:
            return Execution(execution_id, "refused", error=exc.to_dict())
        return self._ex(rec)

    def get(self, execution_id: str) -> Execution:
        return self._ex(self.svc.get_record(execution_id))


class AgentRegistryPort:
    def __init__(self, registry: Any) -> None:
        self.registry = registry

    def tools_of(self, agent_id: str) -> frozenset[str] | None:
        entry = self.registry.get(agent_id)
        if entry is None or not entry.enabled:
            return None
        return frozenset(entry.definition.tools)


APPROVAL_RE = re.compile(r"\(approval ([0-9a-f]{32})\)")
ApprovalWaiter = Callable[[str, str], Awaitable[bool]]


def planning_request(*, input_tokens: int, max_output_tokens: int) -> RouteRequest:
    """What a planning or coordinating call needs from the router: a general model of
    standard level, personal privacy (data stays local unless trusted), local preferred."""
    return RouteRequest(
        task=TaskCategory.GENERAL,
        complexity="medium",
        privacy="personal",
        input_tokens=input_tokens,
        max_output_tokens=max_output_tokens,
        prefer_local=True,
    )


class RouterModelPort:
    """The planner's model port: one structured generation through the Model Router.

    The router chooses the model (local preferred, personal privacy), enforces budget and
    records the decision; the caller validates whatever comes back. Each call is made as the
    role's agent (``agent:planning``, ``agent:coordinator``) and Guardian decides it like any
    agent model call. When Guardian asks, ``wait`` reports the approval to the user and waits
    for the decision; an approved call is retried once with that single-use approval."""

    def __init__(
        self, router: Any, *, timeout_s: float | None = None, wait: ApprovalWaiter | None = None
    ) -> None:
        self.router = router
        self.timeout_s = timeout_s
        self.wait = wait

    async def complete(
        self, *, actor: str, system: str, prompt: str, schema: dict[str, Any], max_tokens: int
    ) -> ModelReply:
        req = planning_request(
            input_tokens=(len(system) + len(prompt)) // 3, max_output_tokens=max_tokens
        )
        approval: str | None = None
        while True:
            t0 = time.monotonic()
            try:
                r = await self.router.generate(
                    req,
                    [ChatMessage(role="user", content=prompt)],
                    system=system,
                    actor=actor,
                    timeout_s=self.timeout_s,
                    response_schema=schema,
                    approval_id=approval,
                    deterministic=True,  # plans and outcomes must be repeatable
                )
                break
            except RoutingError as exc:
                raise MissionError(
                    "model_unavailable", f"no model could do this: {exc}", status=503,
                    routing=exc.to_dict(),
                ) from exc  # fmt: skip
            except ProviderError as exc:
                found = APPROVAL_RE.search(str(exc))
                if (
                    exc.kind is ErrorKind.FORBIDDEN
                    and found
                    and approval is None
                    and self.wait is not None
                ):
                    if await self.wait(found.group(1), actor):
                        approval = found.group(1)
                        continue
                    raise MissionError(
                        "guardian_refused", f"the user did not approve the {actor} model call"
                    ) from exc
                code = "guardian_refused" if exc.kind is ErrorKind.FORBIDDEN else "model_failed"
                raise MissionError(code, str(exc)[:300], status=503) from exc
        key = f"{r.provider}/{r.model}"
        local = next((c.local for c in self.router.candidates() if c.key == key), False)
        u = r.result.usage
        return ModelReply(
            text=r.result.text,
            provider=r.provider,
            model=r.model,
            latency_ms=(time.monotonic() - t0) * 1000,
            input_tokens=u.input_tokens,
            output_tokens=u.output_tokens,
            decision_id=r.decision_id,
            cost_usd=0.0 if local else None,
        )


class SchemaChecker:
    """Validates planned arguments against the tool's own input model before anything runs."""

    def __init__(self, registry: Any) -> None:
        self.registry = registry

    def check_args(self, tool_id: str, arguments: dict[str, Any]) -> list[str]:
        tool = self.registry.get(tool_id)
        if tool is None:
            return [f"unknown tool {tool_id}"]
        try:
            tool.input_model.model_validate(arguments)
        except Exception as exc:  # pydantic ValidationError: report the field errors
            errs = getattr(exc, "errors", None)
            if callable(errs):
                return [
                    f"{tool_id} argument {'.'.join(str(x) for x in e.get('loc', ()))}: "
                    f"{e.get('msg', '')}"
                    for e in errs()[:8]
                ]
            return [f"{tool_id} arguments: {exc}"[:300]]
        return []


class MissionService:
    def __init__(self, ctx: Any) -> None:
        self.ctx = ctx
        self.store = ctx.db
        self.engine = MissionEngine(
            ToolServicePort(ctx.tools), AgentRegistryPort(ctx.core.agents), self._save
        )
        self._tasks: dict[str, asyncio.Task[Any]] = {}
        self._docs: dict[str, Mission] = {}  # live documents of running missions
        self._plans: dict[str, dict[str, Any]] = {}  # planning jobs (in memory, bounded)
        self._plan_tasks: dict[str, asyncio.Task[Any]] = {}
        # Guardian approvals that a planning or coordinating model call is waiting for
        self.model_approvals: dict[str, dict[str, Any]] = {}
        # every mission run is a durable job (vector.jobs): leased by this process, settled
        # after a restart. Contexts built without a queue (some tests) run without one.
        self.jobs: JobQueue | None = getattr(ctx, "jobs", None)
        self._recover()

    # ---- after a restart -----------------------------------------------------------------

    def _recover(self) -> None:
        """Reconcile missions a previous gateway process left mid-run.

        A mission run is a job leased by the process that runs it. A job still ``running``
        whose lease belongs to another process was cut off: the queue marks it
        ``interrupted``. A stored mission that still says ``running`` (or a Coordinator outcome
        still waiting for an approval) is reconciled here. Nothing is approved and no step
        runs on its own: the mission becomes ``interrupted`` and waits for the owner to resume
        or cancel it. A step that was running when the process stopped is set back to pending
        only when its tool is idempotent and writes nothing (re-running it cannot repeat an
        effect); otherwise it is recorded as failed, because its result was never recorded.
        A mission that was waiting for the owner (``awaiting_approval``) is untouched.
        """
        if self.jobs is not None:
            for job, status in self.jobs.recover():
                self.ctx.guardian.audit.append(
                    "system:jobs", "job.recovered", "ok",
                    {"job_id": job.id, "kind": job.kind, "status": status},
                )  # fmt: skip
        cut: list[Mission] = []
        offset = 0
        while True:
            with self.store.read() as uow:
                rows = list(uow.missions.missions(limit=200, offset=offset))
            if not rows:
                break
            offset += len(rows)
            for row in rows:
                outcome = row.document.get("outcome") or {}
                if row.status == "running" or outcome.get("pending_approval"):
                    try:
                        cut.append(Mission.model_validate(row.document))
                    except Exception as exc:  # an unreadable document stays as it is
                        self.ctx.guardian.audit.append(
                            "system:missions", "mission.interrupted", "failed",
                            {"mission_id": row.id, "error": str(exc)[:200]},
                        )  # fmt: skip
        for m in cut:
            try:
                self._interrupted(m)
            except Exception as exc:  # one bad record never blocks the missions service
                self.ctx.guardian.audit.append(
                    "system:missions", "mission.interrupted", "failed",
                    {"mission_id": m.id, "error": str(exc)[:200]},
                )  # fmt: skip

    def _rerunnable(self, tool_id: str) -> bool:
        tool = self.ctx.tools.registry.get(tool_id)
        d = getattr(tool, "definition", None)
        # idempotent and writes nothing (pure, compute or a network read): running it again
        # cannot repeat an effect, and Guardian decides the new call as it did the first
        return bool(d is not None and d.idempotent and d.side_effect != "local_write")

    def _interrupted(self, m: Mission) -> None:
        why = "the gateway stopped while this mission was running"
        steps: dict[str, str] = {}
        if m.status == "running":
            for s in m.steps:
                if s.status != "running":
                    continue
                if self._rerunnable(s.tool_id):
                    # read-only and idempotent: running it again on resume repeats no effect
                    s.status = "pending"
                    s.execution_id = None
                    s.approval_id = None
                    s.started_at = None
                    s.resolved_arguments_digest = None
                    s.error = {
                        "code": "interrupted",
                        "message": "the gateway stopped while this read-only step ran; "
                        "it runs again when the mission is resumed",
                    }
                else:
                    self.engine._finish(s, "failed", error={
                        "code": "interrupted",
                        "message": "the gateway stopped while this step ran; "
                                   "its result was not recorded",
                    })  # fmt: skip
                steps[s.id] = s.status
            m.status = "interrupted"
            m.verification = {**m.verification, "error": {"code": "interrupted", "message": why}}
        else:
            why = "the gateway stopped while the Coordinator's model call waited for approval"
        m.outcome = {
            "text": "",
            "error": {"code": "interrupted", "message": why},
            "agents": mission_agent_work(m).as_dict()["agents"],
        }
        self._save(m, "interrupted", {"steps": steps, "reason": why})
        self.ctx.guardian.audit.append(
            "system:missions", "mission.interrupted", "ok",
            {"mission_id": m.id, "status": m.status, "steps": steps},
        )  # fmt: skip

    # ---- storage -----------------------------------------------------------------------

    def _save(self, m: Mission, kind: str, detail: dict[str, Any]) -> None:
        now = datetime.now(UTC)
        m.updated_at = now
        with self.store.transaction() as uow:
            row = uow.missions.get_mission(m.id)
            doc = m.model_dump(mode="json")
            if row is None:
                uow.missions.insert_mission(
                    MissionRow(
                        id=m.id,
                        title=m.title,
                        template=m.template,
                        status=m.status,
                        digest=m.definition_digest(),
                        actor=m.created_by,
                        document=doc,
                        created_at=m.created_at,
                        updated_at=now,
                    )
                )
            else:
                new = row.model_copy(
                    update={
                        "status": m.status,
                        "document": doc,
                        "version": row.version + 1,
                        "updated_at": now,
                    }
                )
                if not uow.missions.update_mission(new, expected_version=row.version):
                    raise MissionError("conflict", "the mission changed concurrently", status=409)
            seq = uow.missions.last_seq(m.id) + 1
            uow.missions.add_mission_event(
                MissionEventRow(
                    id=str(uuid4()),
                    mission_id=m.id,
                    seq=seq,
                    kind=kind,
                    detail=detail,
                    created_at=now,
                )
            )
        self.ctx.bus.publish(
            Event(
                topic=f"mission.{kind}",
                source="missions",
                payload={"mission_id": m.id, "status": m.status, "seq": seq, **detail},
            )
        )

    def load(self, mission_id: str) -> Mission:
        if mission_id in self._docs:
            return self._docs[mission_id]
        with self.store.read() as uow:
            row = uow.missions.get_mission(mission_id)
        if row is None:
            raise MissionError("not_found", "mission not found", status=404)
        return Mission.model_validate(row.document)

    def running(self, mission_id: str) -> bool:
        t = self._tasks.get(mission_id)
        return t is not None and not t.done()

    # ---- lifecycle -----------------------------------------------------------------------

    def _safety(self, objective: str, action: str) -> None:
        """The project's safety boundary (CLAUDE.md, non-negotiable) applies to every mission
        entry point as to Core chat: nothing is planned, compiled or run."""
        if crossed := SAFETY.boundary(objective):
            self.ctx.guardian.audit.append("agent:planning", action, "refused", {"reason": crossed})
            raise MissionError("safety_boundary", SAFETY.refusal(objective), status=422)

    def create(self, objective: str, *, template: str | None, research: bool) -> Mission:
        self._safety(objective, "mission.create")
        m = compile_objective(
            objective, now=datetime.now(UTC), template=template, research=research
        )
        validate(m, self.engine.tools, self.engine.agents)
        m.memory_used = self._prior(m)
        self._save(m, "created", {"template": m.template, "digest": m.definition_digest()})
        self.ctx.guardian.audit.append(
            ACTOR, "mission.create", "ok", {"mission_id": m.id, "template": m.template}
        )
        return m

    def _spawn(self, m: Mission, coro: Any, action: str) -> None:
        if self.running(m.id):
            coro.close()
            raise MissionError("busy", "the mission is already running", status=409)
        job: JobRow | None = None
        if self.jobs is not None:
            row, created = self.jobs.enqueue(
                "mission.run", {"mission_id": m.id, "action": action}, dedup_key=f"mission:{m.id}"
            )
            if not created:  # another process holds this mission's run
                coro.close()
                raise MissionError("busy", "the mission is already running", status=409)
            job = self.jobs.claim_id(row.id)
        self._docs[m.id] = m

        async def body() -> dict[str, Any]:
            await coro
            # every finished mission (planned or templated) gets the Coordinator's
            # consolidation, the per-agent record and, when verified, project knowledge
            if m.status in ("completed", "completed_with_issues", "failed"):
                await self._conclude(m)
            return {"mission_id": m.id, "status": m.status}

        async def run() -> None:
            try:
                if job is not None and self.jobs is not None:
                    await hold(self.jobs, job, body())
                else:
                    await body()
            except Exception as exc:  # recorded, never silently lost
                m.status = "failed"
                m.verification = {
                    **m.verification,
                    "error": {"code": "engine_error", "message": str(exc)[:300]},
                }
                self._save(m, "error", {"message": str(exc)[:300]})
            finally:
                self._docs.pop(m.id, None)

        self._tasks[m.id] = asyncio.get_running_loop().create_task(run())

    # ---- dynamic planning ------------------------------------------------------------------

    def model_available(self) -> bool:
        """Whether the router would select a model for a planning call now (a dry run of its
        own eligibility rules: configured, privacy, budget, capability, context)."""
        router = getattr(self.ctx, "router", None)
        if router is None:
            return False
        try:
            ev = router.evaluate(planning_request(input_tokens=6000, max_output_tokens=2000))
        except Exception:  # an unusable router plans nothing
            return False
        return getattr(ev, "selected", None) is not None

    def cards(self) -> list[ToolCard]:
        agent_tools = {
            e.definition.id: list(e.definition.tools)
            for e in self.ctx.core.agents.list()
            if e.enabled
        }
        tools = [
            (
                t.definition.id,
                t.definition.description,
                t.definition.input_schema,
                t.definition.output_schema,
            )
            for t in self.ctx.tools.registry.list()
            if self.ctx.tools.registry.enabled(t.definition.id)
        ]
        return build_cards(tools, agent_tools)

    def _memories(self, objective: str) -> list[dict[str, Any]]:
        mem = getattr(self.ctx.core, "memory", None)
        if mem is None:
            return []
        out = []
        for r in mem.for_context(objective, project_id=None, conversation_id=None, limit=6):
            out.append(
                {
                    "id": r.id,
                    "text": r.content,
                    "why": ", ".join(str(x) for x in r.reasons)[:120],
                    "kind": r.kind,
                    "epistemic": r.epistemic,
                }
            )
        return out

    def _waiter(self, where: dict[str, Any], on_change: Callable[[], None]) -> ApprovalWaiter:
        """Wait for the user's decision on a Guardian approval a model call asked for."""

        async def wait(approval_id: str, actor: str) -> bool:
            info = {"approval_id": approval_id, "actor": actor, "what": "model.invoke"}
            self.model_approvals[approval_id] = info
            where["approval"] = info
            on_change()
            deadline = time.monotonic() + APPROVAL_WAIT_S
            try:
                while time.monotonic() < deadline:
                    a = self.ctx.guardian.get_approval(approval_id)
                    status = getattr(getattr(a, "status", None), "value", "pending")
                    if status in ("approved", "denied"):
                        return bool(status == "approved")
                    if status != "pending":  # expired (Guardian's TTL) or otherwise lapsed
                        break
                    await asyncio.sleep(0.5)
                # nobody decided: say so, never report the lapse as the user's refusal
                raise MissionError(
                    "approval_expired",
                    f"the {actor} model call was not decided before its approval expired",
                    status=409,
                )
            finally:
                self.model_approvals.pop(approval_id, None)
                where["approval"] = None
                on_change()

        return wait

    def resolve_model_approval(self, approval_id: str, approve: bool) -> dict[str, Any]:
        info = self.model_approvals.get(approval_id)
        if info is None:
            raise MissionError(
                "not_pending", "no model call is waiting for this approval", status=404
            )
        try:
            self.ctx.guardian.resolve(approval_id, approve, by=USER)
        except KeyError as exc:
            raise MissionError("not_pending", "approval expired or unknown", status=404) from exc
        except PermissionDenied as exc:  # already decided
            raise MissionError("not_pending", str(exc), status=409) from exc
        return {**info, "approved": approve}

    def _port(self, wait: ApprovalWaiter | None) -> RouterModelPort:
        return RouterModelPort(
            self.ctx.router, timeout_s=self.ctx.settings.provider_timeout_s, wait=wait
        )

    def plan_job(self, plan_id: str) -> dict[str, Any]:
        job = self._plans.get(plan_id)
        if job is None:
            raise MissionError("not_found", "planning job not found", status=404)
        return {**job, "trace": job["trace"].as_dict()}

    def begin_plan(self, objective: str, *, start: bool) -> dict[str, Any]:
        """Start planning in the background; the client follows ``plan_job``."""
        self._safety(objective, "mission.plan")
        if not self.model_available():
            raise MissionError(
                "model_unavailable", "no language model is configured for planning", status=503
            )
        if sum(1 for t in self._plan_tasks.values() if not t.done()) >= 2:
            raise MissionError("busy", "two missions are already being planned", status=429)
        plan_id = f"plan_{uuid4().hex[:12]}"
        trace = PlanTrace()
        job: dict[str, Any] = {
            "id": plan_id,
            "objective": objective,
            "status": "planning",
            "trace": trace,
            "mission_id": None,
            "error": None,
            "memories": [],
            "started_at": datetime.now(UTC).isoformat(),
        }
        self._plans[plan_id] = job
        for old in list(self._plans)[:-50]:  # bounded history
            self._plans.pop(old, None)
        self._plan_tasks[plan_id] = asyncio.get_running_loop().create_task(
            self._plan(job, trace, start=start)
        )
        return self.plan_job(plan_id)

    async def _plan(self, job: dict[str, Any], trace: PlanTrace, *, start: bool) -> None:
        objective = job["objective"]
        try:
            job["memories"] = memories = self._memories(objective)

            def changed() -> None:
                job["status"] = "awaiting_approval" if job.get("approval") else "planning"

            planner = Planner(
                self._port(self._waiter(job, changed)),
                self.engine.tools,
                self.engine.agents,
                self.cards(),
                checker=SchemaChecker(self.ctx.tools.registry),
            )
            m = await planner.plan(objective, now=datetime.now(UTC), memories=memories, trace=trace)
            m.created_by = ACTOR
            self._save(
                m,
                "created",
                {"template": m.template, "origin": "dynamic", "digest": m.definition_digest()},
            )
            p = m.planning
            self.ctx.guardian.audit.append(
                "agent:planning",
                "mission.plan",
                "ok",
                {
                    "mission_id": m.id,
                    "calls": len(p.get("calls", [])),
                    "rejected": len(p.get("rejected_attempts", [])),
                    "steps": len(m.steps),
                },
            )
            job.update(status="planned", mission_id=m.id)
            if start:
                self.start(m.id)
                job["status"] = "started"
        except MissionError as exc:
            job.update(status="needs_input" if exc.code == "needs_input" else "failed",
                       error=exc.to_dict())  # fmt: skip
            self.ctx.guardian.audit.append(
                "agent:planning", "mission.plan", "failed",
                {"code": exc.code, "calls": len(trace.calls)},
            )  # fmt: skip
        except Exception as exc:  # recorded, never silently lost
            job.update(status="failed", error={"code": "planner_error", "message": str(exc)[:300]})
            self.ctx.guardian.audit.append(
                "agent:planning", "mission.plan", "failed", {"code": "planner_error"}
            )
        job["finished_at"] = datetime.now(UTC).isoformat()

    async def _conclude(self, m: Mission) -> None:
        """Coordinator consolidation (grounding-checked) and knowledge preservation."""
        holder: dict[str, Any] = {}

        def changed() -> None:
            if holder.get("approval"):
                m.outcome = {"by": "agent:coordinator", "pending_approval": holder["approval"]}
                self._save(
                    m, "outcome_approval", {"approval_id": holder["approval"]["approval_id"]}
                )
            else:
                m.outcome = {}

        try:
            m.outcome = await consolidate(m, self._port(self._waiter(holder, changed)))
            add_outcome(m)
        except MissionError as exc:
            m.outcome = {"text": "", "error": exc.to_dict()}
        # per-agent record (steps, acceptance checks, cross-checks): derived from the
        # mission's own recorded results, never from model text
        m.outcome = {**m.outcome, "agents": mission_agent_work(m).as_dict()["agents"]}
        kept = self._remember(m)
        if kept:
            m.outcome = {**m.outcome, "memory": kept}
        self._save(m, "outcome", {"grounded": m.outcome.get("grounded"), "memory": kept})

    def _prior(self, m: Mission) -> list[dict[str, Any]]:
        """Shared knowledge for the team: verified outcomes of earlier runs of this same
        mission, with their memory ids (provenance). Offered as context only: no value in the
        plan comes from them, and the user can inspect or delete each record."""
        mem = getattr(self.ctx.core, "memory", None)
        if mem is None or m.memory_used:
            return list(m.memory_used)
        try:
            prior = mem.prior_missions(_value_lines(m), m.objective)
        except Exception:  # knowledge is optional; a memory fault never blocks a mission
            return []
        return [
            {
                "id": r.id,
                "text": r.content[:400],
                "why": "an earlier verified run of this mission (same stated values and objective)",
                "missions": _mission_ids(r.provenance)[-5:],
            }
            for r in prior
        ]

    def _remember(self, m: Mission) -> list[str]:
        mem = getattr(self.ctx.core, "memory", None)
        if mem is None or m.status not in ("completed", "completed_with_issues"):
            return []
        values = _value_lines(m)
        results = [f"{s.id} {s.title}: {s.summary}" for s in m.steps
                   if s.status == "completed" and s.summary]  # fmt: skip
        results += [
            f"cross-check {c.description}: passed (observed {c.observed}, expected {c.expected})"
            for c in m.cross_check_results
            if c.status == "passed"
        ]
        rep = mem.observe_mission(
            SourceRef(source_kind="task_result", privacy="personal"),  # mission id: in refs
            mission_id=m.id,
            title=m.title,
            objective=m.objective,
            status=m.status,
            values=values,
            results=results,
        )
        return [*rep.created, *rep.reinforced, *rep.superseded, *rep.candidates]

    def start(self, mission_id: str) -> Mission:
        m = self.load(mission_id)
        if m.status != "draft":
            raise MissionError("invalid_state", f"mission is {m.status}", status=409)
        self.ctx.guardian.audit.append(ACTOR, "mission.start", "ok", {"mission_id": m.id})
        self._spawn(m, self.engine.start(m), "start")
        return m

    def decide(self, mission_id: str, approve: list[str], deny: list[str]) -> Mission:
        m = self.load(mission_id)
        if self.running(m.id):
            raise MissionError("busy", "the mission is still running", status=409)
        if m.status != "awaiting_approval":
            raise MissionError("invalid_state", f"mission is {m.status}", status=409)
        waiting = {s.id: s for s in m.steps if s.status == "awaiting_approval"}
        unknown = [s for s in [*approve, *deny] if s not in waiting]
        if unknown or set(approve) & set(deny):
            raise MissionError("not_pending", f"not awaiting approval: {unknown}", status=404)
        for sid, ok in [*((s, True) for s in approve), *((s, False) for s in deny)]:
            aid = waiting[sid].approval_id
            if aid:
                # expired or lost: the tool service reports it when executing
                with contextlib.suppress(KeyError):
                    self.ctx.guardian.resolve(aid, ok, by=USER)
        self.ctx.guardian.audit.append(
            ACTOR, "mission.approvals", "ok", {"mission_id": m.id, "approve": approve, "deny": deny}
        )
        decisions = {**dict.fromkeys(approve, True), **dict.fromkeys(deny, False)}
        self._spawn(m, self.engine.resume(m, decisions), "decide")
        return m

    def resume(self, mission_id: str) -> Mission:
        """Continue an interrupted mission at the owner's request: steps that never ran (and
        read-only steps cut off mid-run) run now, each through Guardian as before; dependants
        of a step that failed are skipped by the usual rules."""
        m = self.load(mission_id)
        if m.status != "interrupted":
            raise MissionError("invalid_state", f"mission is {m.status}", status=409)
        self._safety(m.objective, "mission.resume")  # stored before the boundary existed
        m.status = "running"
        m.outcome = {}
        m.verification = {k: v for k, v in m.verification.items() if k != "error"}
        self.ctx.guardian.audit.append(ACTOR, "mission.resume", "ok", {"mission_id": m.id})
        self._save(m, "resumed", {})
        self._spawn(m, self.engine.advance(m), "resume")
        return m

    def cancel(self, mission_id: str) -> Mission:
        m = self.load(mission_id)
        self.engine.cancel(m)
        self.ctx.guardian.audit.append(ACTOR, "mission.cancel", "ok", {"mission_id": m.id})
        return m

    async def wait(self, mission_id: str) -> None:
        t = self._tasks.get(mission_id)
        if t is not None:
            await asyncio.shield(t)


class CoreMissionPort:
    """The Core's mission port: compile, validate, store and start through the service."""

    def __init__(self, get_service: Any) -> None:
        self.get_service = get_service

    async def launch(self, objective: str, *, conversation_id: str) -> MissionLaunch:
        svc: MissionService = self.get_service()
        if not svc.ctx.settings.tools_enabled:
            return MissionLaunch("refused", error={"message": "tools are disabled"})
        if svc.model_available():
            # a configured model plans the mission; the validated plan starts by itself
            try:
                job = svc.begin_plan(objective, start=True)
            except MissionError as exc:
                return MissionLaunch("refused", error=exc.to_dict())
            return MissionLaunch("planning", plan_id=job["id"], title=objective[:120])
        try:
            m = svc.create(objective, template=None, research=True)
            svc.start(m.id)
        except MissionError as exc:
            if exc.code == "needs_input":
                return MissionLaunch(
                    "needs_input",
                    missing=list(exc.detail.get("missing", [])),
                    question=str(exc.detail.get("question", "")),
                )
            return MissionLaunch("refused", error=exc.to_dict())
        return MissionLaunch(
            "started",
            mission_id=m.id,
            title=m.title,
            template=m.template,
            digest=m.definition_digest(),
            steps=[
                {"id": s.id, "title": s.title, "owner": s.owner, "tool_id": s.tool_id}
                for s in m.steps
            ],
        )


# ---- routes ------------------------------------------------------------------------------------


class CreateBody(BaseModel):
    objective: str = Field(min_length=1, max_length=4000)
    template: str | None = Field(default=None, max_length=64)
    research: bool = True
    start: bool = False


class PlanBody(BaseModel):
    objective: str = Field(min_length=1, max_length=4000)
    start: bool = False


class DecisionBody(BaseModel):
    approve: bool


class ApprovalsBody(BaseModel):
    approve: list[str] = Field(default_factory=list, max_length=20)
    deny: list[str] = Field(default_factory=list, max_length=20)


def service(c: Any) -> MissionService:
    svc: MissionService | None = getattr(c, "missions", None)
    if svc is None:
        svc = MissionService(c)
        c.missions = svc
    return svc


def view(svc: MissionService, m: Mission) -> dict[str, Any]:
    return {**m.model_dump(mode="json"), "running": svc.running(m.id),
            "digest": m.definition_digest()}  # fmt: skip


def build_router(api_prefix: str, deps: list[Any]) -> APIRouter:
    router = APIRouter(prefix=f"{api_prefix}/missions", dependencies=deps)

    def enabled(c: Any) -> None:
        if not c.settings.tools_enabled:
            raise HTTPException(
                status_code=403,
                detail={"code": "tools_disabled", "message": "tools are disabled in this profile"},
            )

    def fail(exc: MissionError) -> HTTPException:
        return HTTPException(status_code=exc.status, detail=exc.to_dict())

    @router.get("/templates")
    def templates() -> dict[str, Any]:
        return {"templates": list(TEMPLATES), "schema": "mission.v0"}

    @router.post("", status_code=201)
    async def create(c: Ctx, body: CreateBody) -> dict[str, Any]:
        enabled(c)
        svc = service(c)
        try:
            m = svc.create(body.objective, template=body.template, research=body.research)
            if body.start:
                m = svc.start(m.id)
        except MissionError as exc:
            raise fail(exc) from exc
        return view(svc, m)

    @router.post("/plan", status_code=202)
    async def plan(c: Ctx, body: PlanBody) -> dict[str, Any]:
        """Dynamic planning: a language model reads the objective and proposes a plan, which is
        validated (tools, owners, provenance of every number, argument schemas) before it is
        stored. Follow ``GET /missions/plan/{plan_id}``."""
        enabled(c)
        try:
            return service(c).begin_plan(body.objective, start=body.start)
        except MissionError as exc:
            raise fail(exc) from exc

    @router.get("/plan/{plan_id}")
    def plan_status(c: Ctx, plan_id: str) -> dict[str, Any]:
        try:
            return service(c).plan_job(plan_id)
        except MissionError as exc:
            raise fail(exc) from exc

    @router.post("/model-approvals/{approval_id}")
    def model_approval(c: Ctx, approval_id: str, body: DecisionBody) -> dict[str, Any]:
        """Approve or deny a planning/coordinating model call Guardian asked about."""
        enabled(c)
        if not c.settings.admin_actions_enabled:
            c.guardian.audit.append(
                ACTOR, "mission.model_approval", "denied", {"reason": "admin actions disabled"}
            )
            raise HTTPException(status_code=403, detail="administrative actions are disabled")
        try:
            return service(c).resolve_model_approval(approval_id, body.approve)
        except MissionError as exc:
            raise fail(exc) from exc

    @router.get("/model-approvals")
    def model_approvals(c: Ctx) -> dict[str, Any]:
        return {"items": list(service(c).model_approvals.values())}

    @router.get("/planner")
    def planner(c: Ctx) -> dict[str, Any]:
        svc = service(c)
        cards = svc.cards()
        return {
            "model_available": svc.model_available(),
            "tools": [
                {"id": k.id, "owners": list(k.owners), "user_only": k.user_only} for k in cards
            ],
        }

    @router.get("")
    def list_(
        c: Ctx, limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0)
    ) -> dict[str, Any]:
        service(c)  # reconciles missions a previous process left mid-run, once per process
        with c.db.read() as uow:
            rows = uow.missions.missions(limit=limit, offset=offset)
        return {
            "items": [
                {
                    "id": r.id,
                    "title": r.title,
                    "template": r.template,
                    "status": r.status,
                    "updated_at": r.updated_at.isoformat(),
                }
                for r in rows
            ]
        }

    @router.get("/{mission_id}")
    def get(c: Ctx, mission_id: str) -> dict[str, Any]:
        svc = service(c)
        try:
            return view(svc, svc.load(mission_id))
        except MissionError as exc:
            raise fail(exc) from exc

    @router.get("/{mission_id}/events")
    def events(c: Ctx, mission_id: str, after: int = Query(0, ge=0)) -> dict[str, Any]:
        with c.db.read() as uow:
            rows = uow.missions.mission_events(mission_id, after=after)
        return {
            "items": [
                {"seq": r.seq, "kind": r.kind, "detail": r.detail, "at": r.created_at.isoformat()}
                for r in rows
            ]
        }

    @router.get("/{mission_id}/report", response_class=PlainTextResponse)
    def report(c: Ctx, mission_id: str) -> str:
        svc = service(c)
        try:
            m = svc.load(mission_id)
        except MissionError as exc:
            raise fail(exc) from exc
        if not m.report:
            raise HTTPException(status_code=409, detail={"code": "not_finished"})
        return m.report

    @router.post("/{mission_id}/start", status_code=202)
    async def start(c: Ctx, mission_id: str) -> dict[str, Any]:
        enabled(c)
        svc = service(c)
        try:
            return view(svc, svc.start(mission_id))
        except MissionError as exc:
            raise fail(exc) from exc

    @router.post("/{mission_id}/resume", status_code=202)
    async def resume(c: Ctx, mission_id: str) -> dict[str, Any]:
        enabled(c)
        svc = service(c)
        try:
            return view(svc, svc.resume(mission_id))
        except MissionError as exc:
            raise fail(exc) from exc

    @router.post("/{mission_id}/approvals", status_code=202)
    async def approvals(c: Ctx, mission_id: str, body: ApprovalsBody) -> dict[str, Any]:
        enabled(c)
        if not c.settings.admin_actions_enabled:
            c.guardian.audit.append(
                ACTOR, "mission.approvals", "denied", {"reason": "admin actions disabled"}
            )
            raise HTTPException(status_code=403, detail="administrative actions are disabled")
        svc = service(c)
        try:
            return view(svc, svc.decide(mission_id, body.approve, body.deny))
        except MissionError as exc:
            raise fail(exc) from exc

    @router.post("/{mission_id}/cancel")
    def cancel(c: Ctx, mission_id: str) -> dict[str, Any]:
        svc = service(c)
        try:
            return view(svc, svc.cancel(mission_id))
        except MissionError as exc:
            raise fail(exc) from exc

    return router
