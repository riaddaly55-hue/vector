"""Pure functions that compare agent results. Used by the Verification agent (to judge) and
by the Coordinator (to consolidate). Nothing here merges or rewrites a result."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

from vector.agents.protocol import AgentResult, Assignment

CLAIM_KINDS = frozenset({"conclusion", "evaluation", "observation", "recommendation"})
UNSUPPORTED_EPISTEMIC = frozenset({"model_claim", "inference"})
_NUM = re.compile(r"-?\d+(?:\.\d+)?")


def _norm(v: str) -> str:
    return re.sub(r"\s+", " ", v.strip().lower().rstrip("."))


def topics(results: Mapping[str, AgentResult]) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for aid, r in results.items():
        for f in r.findings:
            if f.topic and f.value is not None:
                out[f.topic].append(
                    {
                        "assignment_id": aid,
                        "agent_id": r.agent_id,
                        "finding": f.id,
                        "value": f.value,
                        "kind": f.kind,
                        "epistemic": f.epistemic,
                    }
                )
    return out


def agreements(results: Mapping[str, AgentResult]) -> list[dict[str, Any]]:
    out = []
    for topic, items in topics(results).items():
        agents = {i["agent_id"] for i in items}
        values = {_norm(i["value"]) for i in items}
        if len(agents) >= 2 and len(values) == 1:
            out.append({"topic": topic, "value": items[0]["value"], "agents": sorted(agents)})
    return out


def contradictions(results: Mapping[str, AgentResult]) -> list[dict[str, Any]]:
    out = []
    for topic, items in topics(results).items():
        values = {_norm(i["value"]) for i in items}
        if len(values) > 1:
            out.append(
                {
                    "topic": topic,
                    "positions": [
                        {
                            k: i[k]
                            for k in ("agent_id", "assignment_id", "finding", "value", "epistemic")
                        }
                        for i in items
                    ],
                    "conclusions": any(i["kind"] == "conclusion" for i in items),
                }
            )
    return out


def unsupported(results: Mapping[str, AgentResult]) -> list[dict[str, Any]]:
    """Claims that rest on nothing: a model claim or inference without any evidence."""
    return [
        {
            "agent_id": r.agent_id,
            "assignment_id": aid,
            "finding": f.id,
            "statement": f.statement[:300],
            "epistemic": f.epistemic,
        }
        for aid, r in results.items()
        for f in r.findings
        if f.kind in CLAIM_KINDS and f.epistemic in UNSUPPORTED_EPISTEMIC and not f.evidence
    ]


def missing_outputs(
    assignments: Sequence[Assignment],
    results: Mapping[str, AgentResult],
    statuses: Mapping[str, str],
) -> list[dict[str, Any]]:
    out = []
    for a in assignments:
        r = results.get(a.assignment_id)
        if r is None:
            out.append(
                {
                    "assignment_id": a.assignment_id,
                    "agent_id": a.agent_id,
                    "missing": list(a.required_outputs),
                    "reason": f"no result ({statuses.get(a.assignment_id, 'unknown')})",
                }
            )
            continue
        missing = [o for o in a.required_outputs if not r.outputs.get(o)]
        if missing:
            out.append(
                {
                    "assignment_id": a.assignment_id,
                    "agent_id": a.agent_id,
                    "missing": missing,
                    "reason": f"result {r.status}",
                }
            )
    return out


def open_questions(results: Mapping[str, AgentResult]) -> list[dict[str, Any]]:
    out = []
    for aid, r in results.items():
        for f in r.findings:
            if f.kind == "question":
                out.append({"agent_id": r.agent_id, "assignment_id": aid, "question": f.statement})
        for u in r.uncertainties:
            out.append({"agent_id": r.agent_id, "assignment_id": aid, "uncertainty": u})
    return out


def assumption_differences(results: Mapping[str, AgentResult]) -> list[dict[str, Any]]:
    by_agent = {r.agent_id: {_norm(x) for x in r.assumptions} for r in results.values()}
    if len([a for a in by_agent.values() if a]) < 2:
        return []
    shared = set.intersection(*[s for s in by_agent.values() if s])
    return [
        {"agent_id": agent, "assumptions_not_shared": sorted(s - shared)}
        for agent, s in sorted(by_agent.items())
        if s - shared
    ]


def constraint_violations(
    results: Mapping[str, AgentResult], constraints: Sequence[Any]
) -> list[dict[str, Any]]:
    """Numeric findings on a constrained subject that break an upper/lower/exact bound."""
    out = []
    for c in constraints:
        if c.value is None or not c.subject:
            continue
        for aid, r in results.items():
            for f in r.findings:
                if f.topic != c.subject or f.value is None or f.epistemic == "user_stated":
                    continue
                m = _NUM.search(f.value)
                if not m:
                    continue
                v = float(m.group())
                broken = (
                    (c.kind == "upper_bound" and v > c.value)
                    or (c.kind == "lower_bound" and v < c.value)
                    or (c.kind == "exact" and v != c.value)
                )
                if broken:
                    out.append(
                        {
                            "agent_id": r.agent_id,
                            "assignment_id": aid,
                            "finding": f.id,
                            "constraint": c.text,
                            "value": f.value,
                        }
                    )
    return out
