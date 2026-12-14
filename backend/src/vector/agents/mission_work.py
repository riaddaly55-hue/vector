"""Specialist-agent record of a finished mission: what each agent's steps did.

A pure, deterministic function over a mission object. It is duck-typed so this layer does not
import ``vector.missions`` (which sits above it): it reads ``mission.steps`` (each with
``id``, ``owner``, ``tool_id``, ``status`` and ``check_results`` whose items have a
``status``), ``mission.cross_checks`` (each with ``id``, ``left`` and ``right`` references of
the form ``S<n>.<path>``) and ``mission.cross_check_results`` (each with ``id`` and
``status``). Attributes or mapping keys both work, so a ``Mission`` model and its JSON dump
give the same record.

Counting rules (nothing is inferred beyond the mission's own statuses):
* ``steps_run``: the tool was submitted and returned (``completed``, ``check_failed``,
  ``failed``); ``steps_completed`` is ``completed``; ``steps_failed`` is ``check_failed`` or
  ``failed``; ``steps_refused`` (Guardian, the tool service or the user refused) and
  ``steps_not_run`` (``skipped``, ``cancelled`` and any still open status) are separate.
* acceptance checks: the statuses of each owned step's ``check_results``.
* cross-checks: a cross-check *involves* an agent when its ``left`` or ``right`` reference
  points into one of that agent's steps; it is counted once per involved agent. A cross-check
  result whose definition is missing or whose references name no known step is reported as
  unattributed rather than credited to anyone.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field
from typing import Any

RUN = frozenset({"completed", "check_failed", "failed"})
FAILED = frozenset({"check_failed", "failed"})
_STEP_REF = re.compile(r"^\s*(S[0-9]{1,2})(?:\.|$)")


def _get(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _items(obj: Any, name: str) -> list[Any]:
    value = _get(obj, name)
    return list(value) if isinstance(value, Iterable) and not isinstance(value, str) else []


def _tally(statuses: Iterable[str]) -> dict[str, int]:
    out = {"passed": 0, "failed": 0, "not_evaluable": 0}
    for s in statuses:
        out[s if s in out else "not_evaluable"] += 1
    return out


@dataclass
class AgentMissionWork:
    agent: str
    step_ids: list[str] = field(default_factory=list)
    tools: list[str] = field(default_factory=list)
    steps_assigned: int = 0
    steps_run: int = 0
    steps_completed: int = 0
    steps_failed: int = 0
    steps_refused: int = 0
    steps_not_run: int = 0
    checks_passed: int = 0
    checks_failed: int = 0
    checks_not_evaluable: int = 0
    cross_checks_passed: int = 0
    cross_checks_failed: int = 0
    cross_checks_not_evaluable: int = 0
    # collaboration: values this agent's steps handed to / received from other steps, and the
    # verification gates it answers for
    handoffs_sent: int = 0
    handoffs_received: int = 0
    handoffs_invalid: int = 0
    gates_passed: int = 0
    gates_failed: int = 0
    # performance: tool time of its steps (Guardian wait excluded) and submissions (retries)
    duration_ms: float = 0.0
    attempts: int = 0


@dataclass
class MissionAgentWork:
    mission_id: str
    mission_status: str
    agents: list[AgentMissionWork]
    unattributed_cross_checks: dict[str, int]

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def mission_agent_work(mission: Any) -> MissionAgentWork:
    """Per-agent work of a mission, agents in order of their first step."""
    by_agent: dict[str, AgentMissionWork] = {}
    owner_of: dict[str, str] = {}
    for step in _items(mission, "steps"):
        agent = str(_get(step, "owner", "") or "unassigned")
        sid = str(_get(step, "id", ""))
        status = str(_get(step, "status", "pending"))
        w = by_agent.setdefault(agent, AgentMissionWork(agent=agent))
        if sid:
            owner_of[sid] = agent
            w.step_ids.append(sid)
        tool = _get(step, "tool_id")
        if tool and str(tool) not in w.tools:
            w.tools.append(str(tool))
        w.steps_assigned += 1
        if status in RUN:
            w.steps_run += 1
        if status == "completed":
            w.steps_completed += 1
        elif status in FAILED:
            w.steps_failed += 1
        elif status == "refused":
            w.steps_refused += 1
        else:
            w.steps_not_run += 1
        ms = _get(step, "duration_ms")
        if isinstance(ms, int | float):
            w.duration_ms = round(w.duration_ms + float(ms), 1)
        att = _get(step, "attempts")
        if isinstance(att, int):
            w.attempts += att
        checks = _tally(str(_get(c, "status", "")) for c in _items(step, "check_results"))
        w.checks_passed += checks["passed"]
        w.checks_failed += checks["failed"]
        w.checks_not_evaluable += checks["not_evaluable"]

    defs = {str(_get(x, "id", "")): x for x in _items(mission, "cross_checks")}
    unattributed: list[str] = []
    for result in _items(mission, "cross_check_results"):
        status = str(_get(result, "status", ""))
        definition = defs.get(str(_get(result, "id", "")))
        involved: list[str] = []
        for side in ("left", "right"):
            m = _STEP_REF.match(str(_get(definition, side, "") or "")) if definition else None
            owner = owner_of.get(m.group(1)) if m else None
            if owner is not None and owner not in involved:
                involved.append(owner)
        if not involved:
            unattributed.append(status)
            continue
        accountable = _get(definition, "owner") if definition else None
        if accountable and str(accountable) not in involved:  # the agent that answers for it
            involved.append(str(accountable))
            by_agent.setdefault(str(accountable), AgentMissionWork(agent=str(accountable)))
        for agent in involved:
            w = by_agent[agent]
            if status == "passed":
                w.cross_checks_passed += 1
            elif status == "failed":
                w.cross_checks_failed += 1
            else:
                w.cross_checks_not_evaluable += 1
    for h in _items(mission, "handoffs"):
        src = str(_get(h, "from_agent", "") or "")
        dst = str(_get(h, "to_agent", "") or "")
        if src:
            by_agent.setdefault(src, AgentMissionWork(agent=src)).handoffs_sent += 1
        if dst:
            w = by_agent.setdefault(dst, AgentMissionWork(agent=dst))
            w.handoffs_received += 1
            if str(_get(h, "status", "")) == "invalid":
                w.handoffs_invalid += 1
    for g in _items(mission, "gate_results"):
        owner = str(_get(g, "owner", "") or "verification")
        w = by_agent.setdefault(owner, AgentMissionWork(agent=owner))
        if str(_get(g, "status", "")) == "passed":
            w.gates_passed += 1
        else:
            w.gates_failed += 1
    return MissionAgentWork(
        mission_id=str(_get(mission, "id", "")),
        mission_status=str(_get(mission, "status", "")),
        agents=list(by_agent.values()),
        unattributed_cross_checks=_tally(unattributed),
    )
