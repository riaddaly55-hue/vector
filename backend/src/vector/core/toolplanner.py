"""The Core's model planner: mission text → validated tool plan → execution → verification.

One routed model call drafts the plan (the router chooses the model: the owner-authorized
hosted planning model when configured, else the local model, with automatic fallback when the
hosted one is out of quota or offline). The draft is parsed and validated against the tool
registry; if it is invalid the model gets one repair round with the validator's exact
messages. Execution goes step by step through the engine port (the tool service: Guardian
decides and audits every call). A reference that cannot be resolved at run time gets one
repair round with the real outputs so far. Nothing here grants or skips an approval: a step
that needs one stops the plan as ``awaiting_approval``.

The report says which model planned (provider, model, decision ids), whether the plan was
valid, what ran, every verification and the latencies — the UI and the evaluation read it.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from vector.core import toolplan as TP
from vector.core.engines import EngineResult
from vector.providers import ChatMessage
from vector.router import RouteRequest, TaskCategory

PLAN_MAX_OUTPUT = 4096
MAX_ROUNDS = 3  # the draft and up to two repairs with the validator's messages


class ToolPort(Protocol):
    def available(self, tool_id: str) -> bool: ...

    def specs(self, tool_ids: Sequence[str]) -> list[TP.ToolSpec]: ...

    def check_arguments(self, tool_id: str, arguments: dict[str, Any]) -> list[str]: ...

    async def run(
        self,
        tool_id: str,
        arguments: dict[str, Any],
        *,
        actor: str,
        conversation_id: str,
        task_id: str,
        derived_from: Sequence[str] = (),
    ) -> EngineResult: ...


@dataclass
class ModelCall:
    purpose: str  # draft | repair | runtime_repair
    provider: str | None
    model: str | None
    decision_id: str | None
    latency_s: float
    ok: bool
    cost_status: str | None = None
    error: str | None = None
    fallback: bool = False


@dataclass
class StepRun:
    id: str
    tool_id: str
    role: str
    status: str
    execution_id: str | None = None
    tool_verification: str | None = None
    latency_s: float = 0.0
    error: str | None = None
    output_preview: str = ""
    agent: str | None = None  # the specialist that ran it (Guardian decided as that agent)
    grant: str | None = None  # "standing": allowed by the owner's standing grant, not asked


@dataclass
class PlanReport:
    mission: str
    language: str = "en"
    status: str = "planning"  # no_tools | invalid_plan | planner_unavailable | awaiting_approval
    # | failed | completed
    plan: dict[str, Any] | None = None
    valid: bool = False
    validation_errors: list[str] = field(default_factory=list)
    rounds: list[list[str]] = field(default_factory=list)  # validator errors per model reply
    replies: list[str] = field(default_factory=list)  # raw model replies (bounded), for audit
    model_calls: list[ModelCall] = field(default_factory=list)
    steps: list[StepRun] = field(default_factory=list)
    retried: list[StepRun] = field(default_factory=list)  # failed attempts that were repaired
    checks: list[dict[str, Any]] = field(default_factory=list)
    verified: bool = False
    answer: str = ""
    plan_latency_s: float = 0.0
    execute_latency_s: float = 0.0
    outputs: dict[str, Any] = field(default_factory=dict)
    path_fixes: list[str] = field(default_factory=list)  # references re-pointed by relocate()
    # project memory the planner was given as context (never evidence) and the step arguments
    # whose value came from it rather than from the mission text
    context: list[dict[str, Any]] = field(default_factory=list)
    memory_inputs: list[dict[str, Any]] = field(default_factory=list)
    # the Verification agent's review of a team plan (>= 2 specialists): verdict, issues, note
    review: dict[str, Any] | None = None
    # set once the model has seen tool outputs (a runtime repair): every later step is then
    # derived from that untrusted material and is proposed to Guardian as tainted
    outputs_seen: bool = False
    # completes a plan the model wrote, also a repaired one, with what the request already fixes
    complete: Callable[[dict[str, Any]], None] | None = None

    @property
    def planner(self) -> ModelCall | None:
        ok = [c for c in self.model_calls if c.ok and c.purpose != "agent_review"]
        return ok[-1] if ok else None

    def to_dict(self, *, with_outputs: bool = False) -> dict[str, Any]:
        d = {
            "mission": self.mission,
            "language": self.language,
            "status": self.status,
            "plan": self.plan,
            "valid": self.valid,
            "validation_errors": self.validation_errors,
            "rounds": self.rounds,
            "model_calls": [vars(c) for c in self.model_calls],
            "planned_by": (
                {
                    "provider": self.planner.provider,
                    "model": self.planner.model,
                    # the router moved on from the first-choice model (e.g. a used-up quota)
                    **({"fallback": True} if self.planner.fallback else {}),
                }
                if self.planner
                else None
            ),
            "steps": [vars(s) for s in self.steps],
            "retried": [vars(s) for s in self.retried],
            "checks": self.checks,
            "path_fixes": self.path_fixes,
            "context": self.context,
            "memory_inputs": self.memory_inputs,
            "team": TP.team(self.plan),
            "review": self.review,
            "outputs_seen": self.outputs_seen,
            "verified": self.verified,
            "answer": self.answer,
            "plan_latency_s": round(self.plan_latency_s, 2),
            "execute_latency_s": round(self.execute_latency_s, 2),
        }
        if with_outputs:
            d["outputs"] = self.outputs
        return d


Notify = Callable[[dict[str, Any]], Awaitable[None]]


def _derived_from(report: PlanReport, step: TP.PlanStep) -> list[str]:
    """The tool executions a step's arguments come from, so the tool service marks the step
    tainted (Guardian rule ``tainted_action``): the steps it references, or every completed
    step once the model has seen tool outputs while repairing the plan."""
    used = {r.split(".", 1)[0] for r in TP.refs(step.arguments)}
    return [
        r.execution_id
        for r in report.steps
        if r.execution_id and r.status == "completed" and (report.outputs_seen or r.id in used)
    ]


async def _quiet(_: dict[str, Any]) -> None:
    return None


def planning_route(input_tokens: int, *, privacy: str = "personal") -> RouteRequest:
    """Planning and tool selection: a general model of standard level. The owner's preferred
    planning provider (``router_preferred_providers`` / ``planning_providers``) ranks first;
    cross-provider fallback is allowed so an exhausted or offline hosted model falls back to
    the local one under the same requirements."""
    return RouteRequest(
        task=TaskCategory.GENERAL,
        complexity="medium",
        privacy=privacy,
        input_tokens=input_tokens,
        max_output_tokens=PLAN_MAX_OUTPUT,
        allow_cross_provider_fallback=True,
        latency="prefer_fast",
    )


class ToolPlanner:
    def __init__(
        self,
        router: Any,
        port: ToolPort,
        *,
        preferred_providers: Sequence[str] = (),
        allowlist: Sequence[str] = TP.PLANNER_TOOLS,
        timeout_s: float | None = 120.0,
        thinking: bool | None = None,
        agents: Mapping[str, Sequence[str]] | None = None,
        busy_retry_s: float | Sequence[float] = 0.0,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.router = router
        self.port = port
        self.preferred = tuple(preferred_providers)
        self.allowlist = tuple(allowlist)
        self.timeout_s = timeout_s
        self.thinking = thinking
        # waits before each retry of a model call that failed on a passing provider condition
        # (rate limit, overload / HTTP 503); after the last one the plan reports "busy"
        self.busy_retries: tuple[float, ...] = (
            (busy_retry_s,) if isinstance(busy_retry_s, int | float) else tuple(busy_retry_s)
        )
        self.busy_retries = tuple(w for w in self.busy_retries if w > 0)
        self._sleep = sleep
        # specialist agent id -> tool ids it may run (the agent registry); empty: no team
        self.agents: dict[str, tuple[str, ...]] = {a: tuple(ts) for a, ts in (agents or {}).items()}

    def tools(self) -> list[TP.ToolSpec]:
        return self.port.specs([t for t in self.allowlist if self.port.available(t)])

    async def _ask(
        self,
        report: PlanReport,
        purpose: str,
        messages: list[ChatMessage],
        system: str,
        actor: str,
        conversation_id: str | None,
        privacy: str,
    ) -> str | None:
        """One model call, retried after each wait in ``busy_retries`` while the provider is
        busy (each attempt is recorded in ``report.model_calls``)."""
        text = await self._ask_once(
            report, purpose, messages, system, actor, conversation_id, privacy
        )
        for wait in self.busy_retries:
            if text is not None or not _busy(report.model_calls[-1].error):
                break
            await self._sleep(wait)
            text = await self._ask_once(
                report, purpose, messages, system, actor, conversation_id, privacy
            )
        return text

    async def _ask_once(
        self,
        report: PlanReport,
        purpose: str,
        messages: list[ChatMessage],
        system: str,
        actor: str,
        conversation_id: str | None,
        privacy: str,
    ) -> str | None:
        tokens = sum(len(m.content.encode()) for m in messages) + len(system.encode()) + 64
        route = planning_route(tokens, privacy=privacy)
        if self.preferred:
            route = route.model_copy(update={"preferred_providers": self.preferred})
        if self.thinking is not None:
            route = route.model_copy(update={"thinking": self.thinking})
        t0 = time.monotonic()
        try:
            r = await self.router.generate(
                route,
                messages,
                system=system,
                actor=actor,
                conversation_id=conversation_id,
                timeout_s=self.timeout_s,
                # JSON mode only: strict schemas turn the open ``arguments`` objects into
                # empty ones (observed with Gemini); the plan is validated here instead
                response_schema={"type": "object"},
                deterministic=True,
            )
        except Exception as exc:  # RoutingError, PermissionDenied, provider errors
            report.model_calls.append(
                ModelCall(
                    purpose,
                    None,
                    None,
                    getattr(exc, "decision_id", None),
                    time.monotonic() - t0,
                    False,
                    error=f"{type(exc).__name__}: {exc}"[:300],
                )
            )
            return None
        last = r.attempts[-1] if r.attempts else {}
        report.model_calls.append(
            ModelCall(
                purpose,
                r.provider,
                r.model,
                r.decision_id,
                time.monotonic() - t0,
                True,
                cost_status=last.get("cost_status"),
                fallback=len(r.attempts) > 1,
            )
        )
        report.replies.append(str(r.result.text)[:6000])
        return str(r.result.text)

    async def plan(
        self,
        mission: str,
        *,
        actor: str,
        conversation_id: str | None = None,
        privacy: str = "personal",
        context: Sequence[Mapping[str, Any]] = (),
    ) -> PlanReport:
        report = PlanReport(mission=mission)
        report.context = [
            {k: c.get(k) for k in ("id", "kind", "content", "epistemic")} for c in context
        ]
        t0 = time.monotonic()
        tools = self.tools()
        if not tools:
            report.status = "planner_unavailable"
            report.validation_errors = ["no planner tools are available"]
            return report
        system = TP.system_prompt(tools, self.agents)
        messages = [ChatMessage(role="user", content=TP.with_context(mission, report.context))]
        text = await self._ask(report, "draft", messages, system, actor, conversation_id, privacy)
        for attempt in range(MAX_ROUNDS):
            if text is None:
                report.status = "planner_unavailable"
                break
            plan, errors = TP.parse(text)
            val = None
            if plan is not None:
                val = TP.validate(
                    plan,
                    self.port.available,
                    self.port.check_arguments,
                    allowlist=self.allowlist,
                    agents=self.agents or None,
                )
                errors = val.errors
                if val.ok:
                    plan = TP.assign_agents(plan, self.agents)
            report.rounds.append(list(errors))
            if plan is not None and val is not None and val.ok:
                report.plan = plan.model_dump(mode="json")
                report.language = plan.language
                report.valid = True
                report.validation_errors = []
                report.status = "planned" if plan.needs_tools else "no_tools"
                report.memory_inputs = TP.memory_inputs(report.plan, mission, report.context)
                break
            report.validation_errors = errors
            report.plan = plan.model_dump(mode="json") if plan is not None else None
            report.status = "invalid_plan"
            if attempt == MAX_ROUNDS - 1:
                break
            messages = [
                *messages,
                ChatMessage(role="assistant", content=text[:12000]),
                ChatMessage(role="user", content=TP.repair_prompt(errors)),
            ]
            text = await self._ask(
                report, "repair", messages, system, actor, conversation_id, privacy
            )
        report.plan_latency_s = time.monotonic() - t0
        return report

    async def execute(
        self,
        report: PlanReport,
        *,
        actor: str,
        conversation_id: str,
        task_id: str,
        privacy: str = "personal",
        notify: Notify = _quiet,
    ) -> PlanReport:
        if report.status != "planned" or report.plan is None:
            return report
        plan = TP.ToolPlan.model_validate(report.plan)
        t0 = time.monotonic()
        # a resumed run brings the outputs of the steps that completed before it paused; those
        # steps are never run again (the live dict is the report's, so each save sees progress)
        outputs: dict[str, Any] = report.outputs
        repaired = False
        exec_repaired = False
        i = 0
        steps = list(plan.steps)
        while i < len(steps):
            s = steps[i]
            if s.id in outputs:
                i += 1
                continue
            inlined, notes = TP.inline_bare_refs(s.arguments, outputs)
            if notes:
                plan = _with_arguments(plan, s.id, inlined)
                report.plan = plan.model_dump(mode="json")
                report.path_fixes.extend(notes)
                steps = list(plan.steps)
                s = steps[i]
            try:
                args = TP.resolve(s.arguments, outputs)
            except TP.RefError as exc:
                # a key one level off in an argument reference: re-pointed deterministically
                # (unique in the tool's own output) and reported, before asking the model
                moved, notes = TP.repoint_args(s.arguments, outputs)
                if notes:
                    try:
                        TP.resolve(moved, outputs)
                    except TP.RefError:
                        pass
                    else:
                        plan = _with_arguments(plan, s.id, moved)
                        report.plan = plan.model_dump(mode="json")
                        report.path_fixes.extend(notes)
                        steps = list(plan.steps)
                        continue
                if repaired:
                    report.steps.append(StepRun(s.id, s.tool_id, s.role, "failed", error=str(exc)))
                    report.status = "failed"
                    break
                repaired = True
                fixed = await self._runtime_repair(
                    report, plan, s, str(exc), outputs, actor, conversation_id, privacy
                )
                if fixed is None:
                    report.steps.append(StepRun(s.id, s.tool_id, s.role, "failed", error=str(exc)))
                    report.status = "failed"
                    break
                plan = fixed
                report.plan = plan.model_dump(mode="json")
                steps = list(plan.steps)
                continue  # retry the same index with the repaired plan
            await notify(
                {
                    "type": "plan.step",
                    "step": s.id,
                    "tool_id": s.tool_id,
                    "state": "run",
                    "agent": s.agent,
                }
            )
            st = time.monotonic()
            # arguments with references are validated only once resolved: a mismatch is the
            # plan's error (handled like a tool error below), never sent to the tool service
            bad = self.port.check_arguments(s.tool_id, args)
            if bad:
                # a reference that landed on a result object where the tool wants its number:
                # re-pointed only if the tool's own input model then accepts the arguments
                moved, notes = TP.unwrap_args(s.arguments, outputs)
                if notes:
                    unwrapped = TP.resolve(moved, outputs)
                    if not self.port.check_arguments(s.tool_id, unwrapped):
                        args, bad = unwrapped, []
                        plan = _with_arguments(plan, s.id, moved)
                        s = next(x for x in plan.steps if x.id == s.id)
                        report.plan = plan.model_dump(mode="json")
                        report.path_fixes.extend(notes)
                        steps = list(plan.steps)
            if bad:
                res = EngineResult(
                    "failed",
                    error={"code": "invalid_arguments", "message": "; ".join(bad)[:500]},
                )
            else:
                # a step owned by a specialist is proposed as that agent: Guardian decides it
                # with the agent's (lower) autonomy, never with the owner's
                # what a page or a paper supplied is not the owner's own request: such a step is
                # proposed as the system, and Guardian asks before it writes or goes online
                own = (
                    "system:plan"
                    if s.id in TP.from_outside(plan, seen=outputs if report.outputs_seen else ())
                    else actor
                )
                res = await self.port.run(
                    s.tool_id,
                    args,
                    actor=f"agent:{s.agent}" if s.agent else own,
                    conversation_id=conversation_id,
                    task_id=task_id,
                    derived_from=_derived_from(report, s),
                )
            run = StepRun(
                s.id,
                s.tool_id,
                s.role,
                res.status,
                execution_id=res.execution_id,
                latency_s=round(time.monotonic() - st, 3),
                tool_verification=TP.tool_verification(res.output),
                error=str(res.error.get("message") or "")[:300] or None,
                output_preview=json.dumps(res.output, ensure_ascii=False, default=str)[:400],
                agent=s.agent,
                grant="standing" if res.rule == "standing_grant" else None,
            )
            report.steps.append(run)
            await notify(
                {
                    "type": "plan.step",
                    "step": s.id,
                    "tool_id": s.tool_id,
                    "state": res.status,
                    "execution_id": run.execution_id,
                    "latency_s": run.latency_s,
                    "tool_verification": run.tool_verification,
                    "error": run.error,
                    "agent": s.agent,
                    "grant": run.grant,
                }
            )
            if res.status == "failed" and not exec_repaired:
                # one repair round for a tool error (invalid or infeasible arguments): the model
                # sees the tool's own message and may change this step and the later ones;
                # refusals and approvals are Guardian's decisions and are never "repaired"
                exec_repaired = True
                fixed = await self._runtime_repair(
                    report,
                    plan,
                    s,
                    f"{s.tool_id} failed: {run.error or 'no message'}",
                    outputs,
                    actor,
                    conversation_id,
                    privacy,
                )
                if fixed is not None:
                    report.steps.pop()  # the failed attempt is kept apart, not as a result
                    report.retried.append(run)
                    plan = fixed
                    report.plan = plan.model_dump(mode="json")
                    steps = list(plan.steps)
                    continue
            if res.status != "completed":
                report.status = (
                    "awaiting_approval" if res.status == "awaiting_approval" else "failed"
                )
                break
            outputs[s.id] = res.output
            i += 1
        else:
            report.status = "executed"
        report.execute_latency_s += time.monotonic() - t0
        if report.status == "executed":
            plan, fixes = TP.relocate_plan(plan, outputs)
            if fixes:
                # a key one level off (result.numeric for result.value.numeric), unique in the
                # tool's own output: re-pointed deterministically and reported with the result
                report.path_fixes = fixes
                report.plan = plan.model_dump(mode="json")
            self._verify(report, plan, outputs)
            if not report.verified and any(_path_miss(c) for c in report.checks):
                fixed = await self._check_repair(
                    report, plan, outputs, actor, conversation_id, privacy
                )
                if fixed is not None:
                    plan = fixed
                    report.plan = plan.model_dump(mode="json")
                    self._verify(report, plan, outputs)
            if len(TP.team(report.plan)) >= 2:
                await self._review(report, actor, conversation_id, privacy)
            await notify(
                {
                    "type": "plan.checked",
                    "checks": report.checks,
                    "verified": report.verified,
                    "plan": report.plan,
                    "path_fixes": report.path_fixes,
                    "review": report.review,
                    "team": TP.team(report.plan),
                }
            )
        return report

    @staticmethod
    def apply_held(
        report: PlanReport,
        execution_id: str,
        status: str,
        output: Mapping[str, Any] | None,
        error: str | None = None,
    ) -> bool:
        """Record the outcome of the step that paused for approval (its held tool call ran, or
        was denied). Returns True when the plan can continue from the next step."""
        step = next((s for s in report.steps if s.execution_id == execution_id), None)
        if step is None:
            return False
        step.status = status
        step.error = error
        if status == "completed":
            out = dict(output or {})
            report.outputs[step.id] = out
            step.tool_verification = TP.tool_verification(out)
            step.output_preview = json.dumps(out, ensure_ascii=False, default=str)[:400]
            report.status = "planned"
            return True
        report.status = "refused" if status in ("refused", "denied", "cancelled") else "failed"
        return False

    async def _review(
        self, report: PlanReport, actor: str, conversation_id: str | None, privacy: str
    ) -> None:
        """The Verification agent reviews a team plan: whether the specialists' tool results
        answer the mission and agree with each other. It cannot compute or add values. A
        rejection withdraws "verified"; it can never grant it. The model call is made on the
        owner's request (through Guardian like every model call): the agent gets no autonomy."""
        lines = [
            f"- {s.id} by {s.agent or 'core'} ({s.tool_id}, {s.status}, tool verification "
            f"{s.tool_verification or 'none'}): {s.output_preview[:300]}"
            for s in report.steps
        ]
        checks = [
            f"- {c.get('step')}.{c.get('path')} {c.get('op')}: "
            f"{'passed' if c.get('passed') else 'FAILED'} {str(c.get('detail') or '')[:160]}"
            for c in report.checks
        ]
        content = (
            f"Mission: {report.mission}\nTeam results:\n"
            + "\n".join(lines)
            + "\nChecks:\n"
            + "\n".join(checks)
            + f"\nAnswer to report: {report.answer[:400]}"
        )
        text = await self._ask(
            report,
            "agent_review",
            [ChatMessage(role="user", content=content[:12000])],
            REVIEW_SYSTEM,
            actor,
            conversation_id,
            privacy,
        )
        call = report.model_calls[-1] if report.model_calls else None
        by = f"{call.provider}/{call.model}" if call and call.ok else None
        if text is None:
            report.review = {"agent": "verification", "verdict": "unavailable", "issues": [],
                             "note": "the review model was unavailable", "by": None}  # fmt: skip
            return
        data, _ = _json_object(text)
        verdict = str(data.get("verdict") or "")
        if verdict not in ("accepted", "needs_review", "rejected"):
            verdict = "needs_review"
        issues = [str(i)[:200] for i in (data.get("issues") or []) if i][:5]
        note = str(data.get("note") or "")[:300]
        report.review = {"agent": "verification", "verdict": verdict, "issues": issues,
                         "note": note, "by": by}  # fmt: skip
        if verdict == "rejected" and report.verified:
            report.verified = False
            report.status = "failed"  # the run is not "completed" once its reviewer rejects it
            report.checks.append(
                {
                    "step": "review",
                    "path": "verification_agent",
                    "op": "accepted",
                    "passed": False,
                    "detail": (note or "; ".join(issues))[:300],
                }
            )

    def _verify(self, report: PlanReport, plan: TP.ToolPlan, outputs: Mapping[str, Any]) -> None:
        results = [TP.run_check(c, outputs) for c in plan.checks]
        results += TP.unresolved(plan.answer_template, outputs)
        results += TP.uncovered(plan)
        filled = TP.fill(plan.answer_template, outputs) if plan.answer_template else ""
        results += TP.unstated_settings(plan, filled)
        report.checks = [vars(r) for r in results]
        tool_fail = [
            s for s in report.steps if (s.tool_verification or "") in TP.FAILED_VERIFICATION
        ]
        verify_steps = [s for s in report.steps if s.role == "verify"]
        ok = (
            all(r.passed for r in results)
            and not tool_fail
            and all(s.status == "completed" for s in verify_steps)
            and (bool(results) or bool(verify_steps))
        )
        report.verified = ok
        report.status = "completed" if ok else "failed"
        report.answer = filled

    async def _check_repair(
        self,
        report: PlanReport,
        plan: TP.ToolPlan,
        outputs: Mapping[str, Any],
        actor: str,
        conversation_id: str | None,
        privacy: str,
    ) -> TP.ToolPlan | None:
        """One round when check paths do not exist in the real outputs: the model sees the
        outputs' actual shape and may change only ``checks`` and ``answer_template``. The steps
        already ran and are not changed or run again; check targets stay as planned."""
        misses = [c["detail"] for c in report.checks if _path_miss(c)]
        content = (
            "All steps ran. Some checks or answer placeholders need fixing (paths that do not "
            "exist in the real outputs, or an answer that leaves out a computed result):\n"
            + "\n".join(f"- {m}" for m in misses[:8])
            + "\n(Lines starting with 'answer' are answer_template placeholders.)"
            + "\nActual output shapes (path = sample value):\n"
            + "\n".join(f"{k}.{line}" for k, v in outputs.items() for line in TP.skeleton(v)[:80])
            + "\nReturn the whole JSON plan with corrected check paths and answer_template "
            "only. Keep steps identical. Each check keeps its step, op, value, upper, tolerance "
            "and absolute exactly as planned: only its path may change, so that it points at "
            "the real output holding the planned quantity."
        )
        messages = [
            ChatMessage(role="user", content=report.mission),
            ChatMessage(role="assistant", content=json.dumps(plan.model_dump(mode="json"))),
            ChatMessage(role="user", content=content[:30000]),
        ]
        text = await self._ask(
            report,
            "check_repair",
            messages,
            TP.system_prompt(self.tools(), self.agents),
            actor,
            conversation_id,
            privacy,
        )
        if text is None:
            return None
        fixed, _errors = TP.parse(text)
        if fixed is None:
            return None
        # Only checks and the answer template are taken from the reply; the steps already ran,
        # so any change the model made to them is ignored rather than failing the repair.
        # A check's expectation is fixed before its output is seen: after seeing the real
        # outputs the model may only re-point paths. Otherwise it could rewrite a check to
        # expect whatever came out (observed live: a failed verify step "expected" to fail).
        if _expectations(fixed.checks) != _expectations(plan.checks):
            report.validation_errors = ["check repair changed what a check expects"]
            return None
        if not any(c.op in TP.VALUE_OPS for c in fixed.checks) and not all(
            s.tool_id in TP.PRESENCE_TOOLS for s in fixed.steps
        ):
            return None
        return plan.model_copy(
            update={"checks": fixed.checks, "answer_template": fixed.answer_template}
        )

    async def _runtime_repair(
        self,
        report: PlanReport,
        plan: TP.ToolPlan,
        step: TP.PlanStep,
        problem: str,
        outputs: Mapping[str, Any],
        actor: str,
        conversation_id: str | None,
        privacy: str,
    ) -> TP.ToolPlan | None:
        """One repair round when a reference does not resolve: the model sees the real outputs
        of the completed steps and returns the plan with corrected references. Completed steps
        must be kept unchanged (they are not run again)."""
        report.outputs_seen = True  # tool output (untrusted) is shown to the model below
        content = (
            f"While running your plan, step {step.id} failed: {problem}\n"
            "Actual output shapes of the completed steps (path = sample value):\n"
            + "\n".join(f"{k}.{line}" for k, v in outputs.items() for line in TP.skeleton(v)[:80])
            + "\nReturn the whole corrected JSON plan. Keep completed steps exactly as they "
            "were; fix the failing step (its arguments or references) and any later steps or "
            "checks so they match the tool's message and these real outputs."
        )
        tools = self.tools()
        messages = [
            ChatMessage(role="user", content=report.mission),
            ChatMessage(role="assistant", content=json.dumps(plan.model_dump(mode="json"))),
            ChatMessage(role="user", content=content),
        ]
        text = await self._ask(
            report,
            "runtime_repair",
            messages,
            TP.system_prompt(tools, self.agents),
            actor,
            conversation_id,
            privacy,
        )
        if text is None:
            return None
        fixed, errors = TP.parse(text)
        if fixed is None:
            report.validation_errors = errors
            return None
        kept = {s.id: s for s in plan.steps if s.id in outputs}
        if any(kept[k] != next((s for s in fixed.steps if s.id == k), None) for k in kept):
            report.validation_errors = ["runtime repair changed completed steps"]
            return None
        # what is done stays in front, wherever the model listed it: no step is passed over
        fixed = fixed.model_copy(update={"steps": [
            *kept.values(), *(s for s in fixed.steps if s.id not in kept)]})  # fmt: skip
        # checks on completed steps were written before their outputs were seen; the model
        # has seen them now, so it may re-point their paths but not add, drop or re-target them
        if _expectations(fixed.checks, set(kept)) != _expectations(plan.checks, set(kept)):
            report.validation_errors = ["runtime repair changed checks on completed steps"]
            return None
        val = TP.validate(
            fixed,
            self.port.available,
            self.port.check_arguments,
            allowlist=self.allowlist,
            agents=self.agents or None,
        )
        if not val.ok:
            report.validation_errors = val.errors
            return None
        if report.complete is not None:
            whole = fixed.model_dump(mode="json")
            report.complete(whole)
            fixed = TP.ToolPlan.model_validate(whole)
        return TP.assign_agents(fixed, self.agents)


def _busy(error: str | None) -> bool:
    """A passing provider condition worth one retry (rate limit, overload, cooling down)."""
    e = (error or "").lower()
    if e.startswith(("permissiondenied", "approvalrequired")):
        return False  # Guardian's decisions are never retried
    return bool(_BUSY.search(e))


_BUSY = re.compile(
    r"\b(429|503|rate[ _-]?limit\w*|overload\w*|provider_unavailable|resource_exhausted)\b"
)


REVIEW_SYSTEM = (
    "You are the Verification Agent of V.E.C.T.O.R. Specialist agents ran engine tools for a "
    "mission. Judge only whether their reported results answer the mission and agree with "
    "each other (units, magnitudes, obvious contradictions). You cannot compute and must not "
    "introduce new values. Reply with JSON only: "
    '{"verdict": "accepted" | "needs_review" | "rejected", "issues": [short strings], '
    '"note": one sentence}. Use rejected only for a clear contradiction or a result that does '
    "not answer the mission."
)


def _json_object(text: str) -> tuple[dict[str, Any], str | None]:
    t = text.strip()
    if t.startswith("```"):
        t = t.strip("`")
        t = t[t.find("{") :] if "{" in t else t
    start, end = t.find("{"), t.rfind("}")
    if start < 0 or end <= start:
        return {}, "no JSON object"
    try:
        data = json.loads(t[start : end + 1])
    except ValueError as exc:
        return {}, str(exc)
    return (data, None) if isinstance(data, dict) else ({}, "not an object")


def _expectations(checks: Sequence[TP.PlanCheck], steps: set[str] | None = None) -> list[str]:
    """What the checks expect, without their paths or reasons (order-independent)."""
    keep = [c for c in checks if steps is None or c.step in steps]
    return sorted(
        json.dumps(c.model_dump(mode="json", exclude={"path", "why"}), sort_keys=True) for c in keep
    )


def _path_miss(check: Mapping[str, Any]) -> bool:
    d = str(check.get("detail") or "")
    return not check.get("passed") and (
        ": no key " in d
        or "out of range" in d
        or "has no output" in d
        or "is not a number" in d
        or "is an object, not a single value" in d
        or "answer states no result of" in d
    )


def _with_arguments(plan: TP.ToolPlan, step_id: str, arguments: Any) -> TP.ToolPlan:
    steps = [
        x.model_copy(update={"arguments": arguments}) if x.id == step_id else x for x in plan.steps
    ]
    return plan.model_copy(update={"steps": steps})
