"""Mission execution: run bound steps through Guardian-checked tools, in dependency order.

The engine owns no tools and no permissions. It reaches the tool service through
:class:`ToolPort`; every step is proposed as ``agent:<owner>`` so Guardian decides it with that
agent's autonomy (an agent may never do more than the user granted), and the step's tool must be
one the owning agent is defined to use (:class:`AgentDirectory`), so a mission cannot escalate an
agent's privileges. When Guardian asks the user, the step and the mission pause in
``awaiting_approval``; the user's decision resumes them. Nothing is retried silently.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

from vector.missions import refs
from vector.missions.report import finalise, summarise
from vector.missions.schema import (
    MAX_STEPS,
    TERMINAL_MISSION,
    TERMINAL_STEP,
    Decision,
    Mission,
    MissionError,
    Step,
)


@dataclass
class Execution:
    """What the tool service reports about one execution."""

    execution_id: str
    status: str  # completed | awaiting_approval | refused | failed | expired | cancelled ...
    output: dict[str, Any] | None = None
    decision: dict[str, Any] = field(default_factory=dict)
    approval_id: str | None = None
    error: dict[str, Any] = field(default_factory=dict)


class ToolPort(Protocol):
    async def submit(
        self, tool_id: str, arguments: dict[str, Any], *, actor: str, origin: dict[str, str]
    ) -> Execution: ...

    async def execute_approved(self, execution_id: str) -> Execution: ...

    def get(self, execution_id: str) -> Execution: ...

    def exists(self, tool_id: str) -> bool: ...


class AgentDirectory(Protocol):
    def tools_of(self, agent_id: str) -> frozenset[str] | None: ...


Saver = Callable[[Mission, str, dict[str, Any]], None]  # (mission, event kind, detail)


USER_OWNER = "user"
# transient failures worth another attempt; everything else is reported as it happened
RETRYABLE = frozenset(
    {"timeout", "worker_crashed", "worker_error", "temporarily_unavailable", "rate_limited",
     "network_error", "provider_unavailable", "overloaded"}
)  # fmt: skip
MAX_ATTEMPTS = 3
ARTIFACT_KEYS = ("scene_id", "concept_id", "design_id", "geometry_id", "computation_id")


def actor_of(owner: str) -> str:
    return "user:owner" if owner == USER_OWNER else f"agent:{owner}"


def _digest(args: dict[str, Any]) -> str:
    raw = json.dumps(args, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


def _ancestors(mission: Mission, step_id: str) -> set[str]:
    deps = {s.id: s.depends_on for s in mission.steps}
    seen: set[str] = set()
    todo = list(deps.get(step_id, []))
    while todo:
        d = todo.pop()
        if d not in seen and d in deps:
            seen.add(d)
            todo += deps[d]
    return seen


def validate(mission: Mission, tools: ToolPort, agents: AgentDirectory) -> None:
    """Structural and authorization checks before a mission may run."""
    ids = [s.id for s in mission.steps]
    if len(ids) != len(set(ids)):
        raise MissionError("invalid_mission", "duplicate step ids")
    if len(ids) > MAX_STEPS:
        raise MissionError("invalid_mission", f"at most {MAX_STEPS} steps")
    known = set(ids)
    for s in mission.steps:
        for d in s.depends_on:
            if d not in known or d == s.id:
                raise MissionError("invalid_mission", f"{s.id} depends on unknown step {d}")
        for r in refs.refs_in(s.arguments):
            step, _ = refs.split_ref(r)
            if step not in _ancestors(mission, s.id):
                raise MissionError(
                    "invalid_mission",
                    f"{s.id} uses the output of {step} without depending on it",
                )
        if not tools.exists(s.tool_id):
            raise MissionError("unknown_tool", f"{s.id}: tool {s.tool_id} is not registered")
        if s.owner == USER_OWNER:
            # A step runs as the user only to commit the user's own stated values (engines that
            # never accept dimensions from an agent). Its arguments are fixed when the mission
            # is compiled, are covered by the digest the user starts, and never take another
            # step's output.
            if refs.refs_in(s.arguments):
                raise MissionError(
                    "invalid_mission",
                    f"{s.id} runs as the user and may not use another step's output",
                    status=403,
                )
            continue
        allowed = agents.tools_of(s.owner)
        if allowed is None:
            raise MissionError("unknown_agent", f"{s.id}: agent {s.owner} is not registered")
        if s.tool_id not in allowed:
            raise MissionError(
                "agent_not_permitted",
                f"{s.id}: the {s.owner} agent is not defined to use {s.tool_id}; a mission "
                "cannot extend an agent's tools",
                status=403,
            )
    for cc in mission.cross_checks:
        for side in (cc.left, cc.right):
            step, _ = refs.split_ref(side)
            if step not in known:
                raise MissionError("invalid_mission", f"cross-check {cc.id}: unknown {step}")
    # cycles (Kahn)
    deps = {s.id: set(s.depends_on) for s in mission.steps}
    done: set[str] = set()
    while deps:
        ready = [k for k, v in deps.items() if v <= done]
        if not ready:
            raise MissionError("invalid_mission", f"dependency cycle among {sorted(deps)}")
        for k in ready:
            done.add(k)
            del deps[k]


class MissionEngine:
    def __init__(
        self,
        tools: ToolPort,
        agents: AgentDirectory,
        save: Saver,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.tools = tools
        self.agents = agents
        self.save = save
        self._clock = clock or (lambda: datetime.now(UTC))
        self._cancelled: set[str] = set()

    # ---- lifecycle -------------------------------------------------------------------------

    async def start(self, mission: Mission) -> Mission:
        if mission.status != "draft":
            raise MissionError("invalid_state", f"mission is {mission.status}", status=409)
        validate(mission, self.tools, self.agents)
        mission.status = "running"
        mission.started_at = mission.updated_at = self._clock()
        self.save(mission, "started", {"digest": mission.definition_digest()})
        return await self.advance(mission)

    async def resume(self, mission: Mission, decisions: dict[str, bool]) -> Mission:
        """Continue after the user decided pending approvals (already resolved in Guardian).
        ``decisions`` maps step id to approve/deny."""
        if mission.status != "awaiting_approval":
            raise MissionError("invalid_state", f"mission is {mission.status}", status=409)
        waiting = {s.id: s for s in mission.steps if s.status == "awaiting_approval"}
        unknown = [k for k in decisions if k not in waiting]
        if unknown:
            raise MissionError("not_pending", f"not awaiting approval: {unknown}", status=404)
        mission.status = "running"
        self.save(mission, "resumed", {"decisions": decisions})

        async def one(step: Step, approve: bool) -> None:
            if not approve:
                self._finish(
                    step,
                    "refused",
                    error={"code": "approval_denied", "message": "the user denied the request"},
                )
                self.save(mission, "step", {"step": step.id, "status": step.status})
                return
            assert step.execution_id
            t0 = time.perf_counter()
            ex = await self.tools.execute_approved(step.execution_id)
            self._apply(mission, step, ex, t0)

        await asyncio.gather(*(one(waiting[k], v) for k, v in decisions.items()))
        return await self.advance(mission)

    def cancel(self, mission: Mission) -> Mission:
        if mission.status in TERMINAL_MISSION:
            raise MissionError("invalid_state", f"mission is {mission.status}", status=409)
        self._cancelled.add(mission.id)
        for s in mission.steps:
            if s.status in ("pending", "awaiting_approval"):
                self._finish(s, "cancelled")
        if not any(s.status == "running" for s in mission.steps):
            finalise(mission, self._clock(), cancelled=True)
        self.save(mission, "cancelled", {})
        return mission

    # ---- scheduling ------------------------------------------------------------------------

    def _outputs(self, mission: Mission) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for s in mission.steps:
            if s.execution_id and s.status in ("completed", "check_failed"):
                ex = self.tools.get(s.execution_id)
                if ex.output is not None:
                    out[s.id] = ex.output
        return out

    async def advance(self, mission: Mission) -> Mission:
        while mission.id not in self._cancelled:
            by_id = {s.id: s for s in mission.steps}
            for s in mission.steps:  # a dependency without a usable output skips its dependants
                if s.status == "pending" and any(
                    by_id[d].status in TERMINAL_STEP and by_id[d].status != "completed"
                    for d in s.depends_on
                ):
                    bad = [d for d in s.depends_on if by_id[d].status != "completed"]
                    self._finish(
                        s,
                        "skipped",
                        error={
                            "code": "dependency_incomplete",
                            "message": f"depends on {', '.join(bad)}, which did not complete",
                        },
                    )
                    self.save(mission, "step", {"step": s.id, "status": "skipped"})
            ready = [
                s
                for s in mission.steps
                if s.status == "pending"
                and all(by_id[d].status == "completed" for d in s.depends_on)
            ]
            if not ready:
                break
            outputs = self._outputs(mission)
            await asyncio.gather(*(self._run(mission, s, outputs) for s in ready))
        if mission.id in self._cancelled:
            if not any(s.status == "running" for s in mission.steps):
                finalise(mission, self._clock(), cancelled=True)
                self.save(mission, "finished", {"status": mission.status})
            return mission
        if any(s.status == "awaiting_approval" for s in mission.steps):
            mission.status = "awaiting_approval"
            mission.updated_at = self._clock()
            self.save(
                mission,
                "awaiting_approval",
                {"steps": [s.id for s in mission.steps if s.status == "awaiting_approval"]},
            )
            return mission
        finalise(mission, self._clock(), outputs=self._outputs(mission))
        self.save(mission, "finished", {"status": mission.status})
        return mission

    async def _run(self, mission: Mission, step: Step, outputs: dict[str, Any]) -> None:
        step.status = "running"
        step.started_at = self._clock()
        try:
            args = refs.resolve(step.arguments, outputs)
        except MissionError as exc:
            self._finish(step, "failed", error=exc.to_dict())
            self.save(mission, "step", {"step": step.id, "status": "failed"})
            return
        step.resolved_arguments_digest = _digest(args)
        self.save(mission, "step", {"step": step.id, "status": "running"})
        t0 = time.perf_counter()
        while True:
            step.attempts += 1
            try:
                ex = await self.tools.submit(
                    step.tool_id,
                    args,
                    actor=actor_of(step.owner),
                    origin={"mission_id": mission.id, "mission_step": step.id},
                )
            except MissionError as exc:
                self._finish(step, "refused", error=exc.to_dict())
                self.save(mission, "step", {"step": step.id, "status": "refused"})
                return
            code = str((ex.error or {}).get("code", ""))
            if ex.status == "failed" and code in RETRYABLE and step.attempts < MAX_ATTEMPTS:
                self.save(
                    mission, "retry", {"step": step.id, "attempt": step.attempts, "code": code}
                )
                continue
            break
        self._apply(mission, step, ex, t0)

    def _apply(self, mission: Mission, step: Step, ex: Execution, t0: float) -> None:
        step.execution_id = ex.execution_id
        d = ex.decision or {}
        step.decision = Decision(
            verdict=str(d.get("verdict", "")),
            rule=str(d.get("rule", "")),
            reason=str(d.get("reason", "")),
            effective_risk=d.get("effective_risk"),
        )
        elapsed = (time.perf_counter() - t0) * 1000
        if ex.status == "awaiting_approval":
            step.status = "awaiting_approval"
            step.approval_id = ex.approval_id
            step.summary = "Guardian asked the user to approve this request"
        elif ex.status == "completed":
            output = ex.output or {}
            step.check_results = [refs.evaluate(c, output) for c in step.checks]
            ok = all(r.status == "passed" for r in step.check_results)
            step.summary = summarise(step, output)
            step.artifacts = {
                k: str(output[k]) for k in ARTIFACT_KEYS if isinstance(output.get(k), str)
            }
            self._finish(step, "completed" if ok else "check_failed", ms=elapsed)
        elif ex.status in ("refused", "expired"):
            self._finish(step, "refused", error=ex.error, ms=elapsed)
        elif ex.status == "cancelled":
            self._finish(step, "cancelled", error=ex.error, ms=elapsed)
        else:
            self._finish(step, "failed", error=ex.error or {"code": ex.status}, ms=elapsed)
        self.save(mission, "step", {"step": step.id, "status": step.status})

    def _finish(
        self,
        step: Step,
        status: str,
        *,
        error: dict[str, Any] | None = None,
        ms: float | None = None,
    ) -> None:
        step.status = status  # type: ignore[assignment]
        step.finished_at = self._clock()
        if error:
            step.error = {k: v for k, v in error.items() if k in ("code", "message", "errors")}
        if ms is not None:
            step.duration_ms = round(ms, 1)
