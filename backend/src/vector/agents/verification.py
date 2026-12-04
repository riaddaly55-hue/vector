"""Verification agent behaviour: deterministic review of upstream results.

It checks structure and support, not truth: required outputs present, claims carrying
evidence, agreement between agents on the same topic, stated numeric constraints, failed or
missing assignments. Verdict:
* ``rejected`` - a contradiction between agents, a constraint violation, or a required
  output missing because an assignment failed;
* ``needs_review`` - unsupported claims, partial results, open questions, or a result that
  relies on a computation whose record is not verified (status ``computed`` or
  ``not_verified``);
* ``accepted`` - none of the above (which still does not mean the content is correct).
"""

from __future__ import annotations

import re
from collections.abc import Mapping

from vector.agents import analysis
from vector.agents.behaviours import _B, RunContext
from vector.agents.protocol import AgentResult, Assignment, Evidence

_COMPUTED = re.compile(r"verification: ([a-z_]+)\)")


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
    for aid, r in targets.items():
        for f in r.findings:
            m = _COMPUTED.search(f.statement) if f.epistemic == "computed" else None
            # also when relayed by a downstream agent ("From engineering: ...")
            simulated = "Simulated with " in f.statement
            engineered = "Engineering analysis " in f.statement
            programmed = "Programming analysis " in f.statement
            discovered = "Discovery project " in f.statement
            if m and discovered:
                # discovery hypotheses are proposals; gaps are local; nothing is a finding
                issues.append(
                    (
                        f"{r.agent_id} relies on a discovery project; its hypotheses are "
                        "proposals, not findings, its gaps are local to the project, and only "
                        "the recorded lifecycle status (with its evidence) can support a claim.",
                        "discovery",
                        (Evidence(source_kind="agent_result", ref=aid, quote=f.id),),
                    )
                )
                review = True
            elif m and programmed:
                # static code analysis: a diagnosis is never reproduced, a patch never tested
                issues.append(
                    (
                        f"{r.agent_id} relies on a static programming analysis; nothing was "
                        "executed or reproduced, so a diagnosis or patch must be confirmed by "
                        "running the project's tests.",
                        "programming",
                        (Evidence(source_kind="agent_result", ref=aid, quote=f.id),),
                    )
                )
                review = True
            elif m and engineered:
                # an engineering analysis never establishes feasibility; it always needs review
                issues.append(
                    (
                        f"{r.agent_id} relies on an engineering analysis (verification "
                        f"{m.group(1).replace('_', ' ')}); engineering feasibility is not "
                        "established by a model analysis.",
                        "engineering",
                        (Evidence(source_kind="agent_result", ref=aid, quote=f.id),),
                    )
                )
                review = True
            elif m and simulated and m.group(1) != "numerically_verified":
                issues.append(
                    (
                        f"{r.agent_id} relies on a simulation that is "
                        f"{m.group(1).replace('_', ' ')}, not numerically verified.",
                        "simulation",
                        (Evidence(source_kind="agent_result", ref=aid, quote=f.id),),
                    )
                )
                review = True
            elif m and m.group(1) in ("computed", "not_verified"):
                issues.append(
                    (
                        f"{r.agent_id} relies on a computation that is not verified "
                        f"({m.group(1).replace('_', ' ')}).",
                        "computation",
                        (Evidence(source_kind="agent_result", ref=aid, quote=f.id),),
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
