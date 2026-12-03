"""Result consolidation. The report lists agreement, contradictions, unsupported claims,
missing evidence/outputs, open questions, differing assumptions and conflicting conclusions
side by side. It never merges contradicting positions or picks a winner: an unresolved
disagreement is reported as such, and the overall status says so."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from vector.agents import analysis
from vector.agents.protocol import AgentResult, Assignment

USABLE = ("completed", "partial")


def consolidate(
    assignments: Sequence[Assignment],
    statuses: Mapping[str, str],
    results: Mapping[str, AgentResult],
    *,
    verifier_ids: set[str],
    language: str = "en",
) -> dict[str, Any]:
    specialist = {k: v for k, v in results.items() if v.agent_id not in verifier_ids}
    specialist_assignments = [a for a in assignments if a.agent_id not in verifier_ids]
    usable = {k: v for k, v in specialist.items() if v.status in USABLE}
    verification = next((r for r in results.values() if r.agent_id in verifier_ids), None)
    verdict = None
    if verification is not None and verification.status in USABLE:
        verdict = next((f.value for f in verification.findings if f.kind == "verdict"), None)
    contradictions = analysis.contradictions(usable)
    conflicting_conclusions = [c for c in contradictions if c["conclusions"]]
    missing = analysis.missing_outputs(specialist_assignments, specialist, statuses)
    unsupported = analysis.unsupported(usable)
    no_evidence = [
        {"agent_id": r.agent_id, "assignment_id": aid, "finding": f.id}
        for aid, r in usable.items()
        for f in r.findings
        if not f.evidence and f.kind in ("conclusion", "evaluation", "hypothesis")
    ]
    if not usable:
        status = "no_usable_results"
    elif contradictions:
        status = "disagreement_reported"
    elif verdict == "rejected":
        status = "rejected_by_verification"
    elif missing or unsupported or verdict in (None, "needs_review"):
        status = "incomplete_or_needs_review"
    else:
        status = "consistent_but_unverified_content"
    per_agent = [
        {
            "assignment_id": a.assignment_id,
            "agent_id": a.agent_id,
            "status": statuses.get(a.assignment_id, "unknown"),
            "executor": results[a.assignment_id].executor if a.assignment_id in results else None,
            "summary": results[a.assignment_id].summary if a.assignment_id in results else "",
            "findings": len(results[a.assignment_id].findings) if a.assignment_id in results else 0,
            "limitations": list(results[a.assignment_id].limitations)
            if a.assignment_id in results
            else [],
        }
        for a in assignments
    ]
    report = {
        "schema_version": "agent.report.v0",
        "status": status,
        "consensus": "not claimed: agreement below is per topic only"
        if not contradictions
        else "none: agents disagree (see contradictions)",
        "verification": {
            "verdict": verdict,
            "performed": verification is not None and verification.status in USABLE,
            "issues": [f.statement for f in verification.findings if f.kind == "issue"]
            if verification is not None
            else [],
        },
        "agreements": analysis.agreements(usable),
        "contradictions": contradictions,
        "conflicting_conclusions": conflicting_conclusions,
        "unsupported_claims": unsupported,
        "missing_evidence": no_evidence,
        "missing_outputs": missing,
        "unresolved_questions": analysis.open_questions(usable),
        "assumption_differences": analysis.assumption_differences(usable),
        "uncertainties": sorted({u for r in usable.values() for u in r.uncertainties}),
        "proposals": [
            {"agent_id": r.agent_id, **p.model_dump()} for r in usable.values() for p in r.proposals
        ],
        "agents": per_agent,
        "generated_by": "coordinator rules (no model); nothing was executed",
    }
    report["summary"] = _summary(report, language)
    return report


def _summary(r: dict[str, Any], language: str) -> str:
    n = len(r["agents"])
    c = len(r["contradictions"])
    m = len(r["missing_outputs"])
    q = len(r["unresolved_questions"])
    v = r["verification"]["verdict"] or "not performed"
    if language == "ar":
        return (
            f"شارك {n} وكيل/وكلاء. التحقق: {v}. تعارضات: {c}. مخرجات ناقصة: {m}. "
            f"أسئلة مفتوحة: {q}. لم يتم تنفيذ أي إجراء ولا يُدّعى توافق."
        )
    return (
        f"{n} agent assignment(s). Verification: {v}. Contradictions: {c}. Missing outputs: "
        f"{m}. Open questions: {q}. Nothing was executed and no consensus is claimed."
    )
