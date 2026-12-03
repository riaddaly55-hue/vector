"""Verification agent behaviour: deterministic review of upstream results.

It checks structure and support, not truth: required outputs present, claims carrying
evidence, agreement between agents on the same topic, stated numeric constraints, failed or
missing assignments. Verdict:
* ``rejected`` - a contradiction between agents, a constraint violation, or a required
  output missing because an assignment failed;
* ``needs_review`` - unsupported claims, partial results or open questions;
* ``accepted`` - none of the above (which still does not mean the content is correct).
"""

from __future__ import annotations

from collections.abc import Mapping

from vector.agents import analysis
from vector.agents.behaviours import _B, RunContext
from vector.agents.protocol import AgentResult, Assignment, Evidence


def verify(a: Assignment, up: Mapping[str, AgentResult], ctx: RunContext) -> AgentResult:
    b = _B(a)
    targets = {k: v for k, v in up.items() if v.agent_id != a.agent_id}
    expected = a.inputs.get("expected", {})  # assignment id -> required outputs + status
    issues: list[tuple[str, str, tuple[Evidence, ...]]] = []
    reject = review = False
    for aid, info in expected.items():
        r = targets.get(aid)
        if r is None or r.status in ("failed", "refused", "timed_out", "cancelled"):
            why = (info.get("status") or "no result") if r is None else r.status
            issues.append(
                (f"{info.get('agent_id')} produced no usable result ({why}).", "missing", ())
            )
            reject = True
            continue
        missing = [o for o in info.get("required_outputs", []) if not r.outputs.get(o)]
        if missing:
            issues.append(
                (
                    f"{r.agent_id} is missing required output(s) {missing}.",
                    "missing",
                    (Evidence(source_kind="agent_result", ref=aid),),
                )
            )
            review = True
        if r.status == "partial":
            review = True
    for c in analysis.contradictions(targets):
        who = ", ".join(f"{p['agent_id']}={p['value']}" for p in c["positions"])
        issues.append(
            (
                f"Agents disagree on {c['topic']}: {who}.",
                "contradiction",
                tuple(
                    Evidence(source_kind="agent_result", ref=p["assignment_id"], quote=p["finding"])
                    for p in c["positions"]
                ),
            )
        )
        reject = True
    for u in analysis.unsupported(targets):
        issues.append(
            (
                f"Unsupported claim from {u['agent_id']}: {u['statement']}",
                "evidence",
                (Evidence(source_kind="agent_result", ref=u["assignment_id"], quote=u["finding"]),),
            )
        )
        review = True
    constraints = ctx.reasoning.problem.constraints if ctx.reasoning is not None else []
    for v in analysis.constraint_violations(targets, constraints):
        issues.append(
            (
                f"{v['agent_id']} value {v['value']} violates '{v['constraint']}'.",
                "constraint",
                (Evidence(source_kind="agent_result", ref=v["assignment_id"], quote=v["finding"]),),
            )
        )
        reject = True
    if analysis.open_questions(targets):
        review = True
    verdict = "rejected" if reject else "needs_review" if review else "accepted"
    b.add(
        "verdict",
        "verdict",
        f"Verification verdict: {verdict}.",
        topic="verification",
        value=verdict,
        confidence="high" if verdict != "accepted" else "medium",
        evidence=tuple(Evidence(source_kind="agent_result", ref=aid) for aid in targets)[:20],
    )
    for text, kind, ev in issues:
        b.add("issues", "issue", text, topic=f"issue:{kind}", evidence=ev)
    return b.result(
        limitations=("checks structure, evidence and agreement; does not establish truth",),
        summary=f"{verdict}: {len(issues)} issue(s) across {len(targets)} result(s).",
    )
