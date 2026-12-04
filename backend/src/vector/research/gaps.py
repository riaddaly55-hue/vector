"""Research gaps (rules): what the collected sources do not answer, where they conflict,
what they say they could not establish, which relationships were never examined together,
and which parts of the research could not be done. Each gap carries a follow-up."""

from __future__ import annotations

from itertools import combinations
from typing import Any

from vector.research.evidence import LIMITATION
from vector.research.models import Evidence, ResearchSpec
from vector.research.text import has_any, terms


def gaps(
    spec: ResearchSpec,
    evidence: list[Evidence],
    claims: list[dict[str, Any]],
    contradictions: list[dict[str, Any]],
    coverage: dict[str, Any],
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    def add(kind: str, description: str, follow_up: str, **refs: Any) -> None:
        out.append(
            {
                "id": f"gap{len(out) + 1}",
                "kind": kind,
                "description": description,
                "follow_up": follow_up,
                **refs,
            }
        )

    answered = {e.subquestion_id for e in evidence}
    for sq in spec.subquestions:
        if sq.id not in answered:
            add(
                "unanswered_question",
                f"No retrieved source addresses: {sq.text}",
                "search for sources that address this sub-question directly",
                subquestion_id=sq.id,
            )
    for c in claims:
        if c["status"] == "single_source":
            add(
                "missing_corroboration",
                "A finding is supported by a single source only (no independent agreement)",
                "look for an independent source reporting the same finding",
                claim_id=c["id"],
                evidence_ids=c["evidence_ids"],
            )
    for k in contradictions:
        add(
            "conflicting_findings",
            "Sources disagree; " + "; ".join(k["possible_explanations"]),
            "find studies that control for the differing factors",
            contradiction_id=k["id"],
            evidence_ids=[k["evidence_a"], k["evidence_b"]],
        )
    for e in evidence:
        hit = has_any(e.excerpt, LIMITATION)
        if hit:
            add(
                "methodological_limitation",
                f"A source states a limitation ({hit[0]})",
                "check whether later work addressed this limitation",
                evidence_ids=[e.id],
            )
    concepts = spec.concepts[:4]
    for a, b in combinations(concepts, 2):
        ta, tb = set(terms(a)), set(terms(b))
        if not ta or not tb:
            continue
        both = [e for e in evidence if ta & set(e.terms) and tb & set(e.terms)]
        only_a = [e for e in evidence if ta & set(e.terms)]
        only_b = [e for e in evidence if tb & set(e.terms)]
        if not both and only_a and only_b:
            add(
                "underexplored_relationship",
                f"'{a}' and '{b}' each appear in the sources, but never together in one excerpt",
                f"look for work that studies '{a}' and '{b}' together",
                concepts=[a, b],
                evidence_ids=[only_a[0].id, only_b[0].id],
            )
    for s in coverage.get("partial_sources", []):
        add(
            "incomplete_extraction",
            f"Source {s} was only partially extracted",
            "obtain a complete copy or a better-structured format",
            source_id=s,
        )
    for p in coverage.get("unavailable_providers", []):
        add(
            "source_coverage",
            f"Provider {p['provider']} was not available ({p['reason']})",
            "enable the provider or upload relevant documents",
            provider=p["provider"],
        )
    for p in coverage.get("pending", []):
        add(
            "pending_acquisition",
            f"Source {p['ref']} awaits the user's approval",
            "approve or deny the retrieval, then continue the research",
            source_id=p["source_id"],
        )
    if not evidence:
        add(
            "no_evidence",
            "No evidence was extracted, so the question is not answered",
            "add sources (enable a provider, approve retrievals or upload documents)",
        )
    return out[:100]
