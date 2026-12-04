"""Research plan and source categories (rules). The plan says what will be done, with which
kinds of sources, and which of those are actually available right now."""

from __future__ import annotations

from typing import Any

from vector.research.models import ResearchSpec

CATEGORIES: dict[str, dict[str, Any]] = {
    "scholarly_literature": {
        "description": "peer-reviewed articles and preprints found through scholarly APIs",
        "providers": ["openalex", "arxiv"],
        "serves": [
            "published research findings",
            "experimental studies",
            "reviews and syntheses",
            "mechanistic studies",
            "quantitative measurements",
        ],
    },
    "web": {
        "description": "web pages found through the owner-configured web search",
        "providers": ["searxng"],
        "serves": ["observational evidence", "datasets and observations"],
    },
    "user_documents": {
        "description": "documents the user uploaded to this research project",
        "providers": ["user_documents"],
        "serves": [
            "published research findings",
            "datasets and observations",
            "quantitative measurements",
        ],
    },
    "project_sources": {
        "description": "sources collected earlier for the same project",
        "providers": ["project_sources"],
        "serves": ["published research findings", "observational evidence"],
    },
}


def source_categories(
    spec: ResearchSpec, availability: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    out = []
    for name, cat in CATEGORIES.items():
        provs = [
            {"provider": p, **availability.get(p, {"available": False, "reason": "not configured"})}
            for p in cat["providers"]
        ]
        relevant = sorted(set(cat["serves"]) & set(spec.evidence_types_required)) or ["general"]
        out.append(
            {
                "category": name,
                "description": cat["description"],
                "relevant_for": relevant,
                "providers": provs,
                "available": any(p["available"] for p in provs),
            }
        )
    return out


def plan(spec: ResearchSpec) -> dict[str, Any]:
    assert spec.scope is not None
    steps = [
        ("discover", "query every available source provider with the user's question"),
        (
            "acquire",
            f"retrieve up to {spec.scope.max_sources} sources through the tool "
            "service; network access needs the user's approval",
        ),
        (
            "extract",
            "split retrieved documents into located sentences and keep those relevant "
            "to each sub-question as verbatim excerpts",
        ),
        (
            "classify",
            "label each evidence item by type and assess each source's quality "
            "(criteria, not scores)",
        ),
        (
            "compare",
            "compare evidence on the same topic across sources: direction, values, "
            "methods, conditions, assumptions",
        ),
        ("contradictions", "keep both sides of every disagreement and explain the differences"),
        ("gaps", "list unanswered sub-questions, single-source claims and limitations"),
        ("hypotheses", "propose labelled hypotheses only where evidence supports them"),
        ("report", "build a cited report; every finding links to its evidence"),
        ("traceability", "check every finding back to a retrieved source and exact excerpt"),
    ]
    return {
        "schema_version": "research.plan.v0",
        "steps": [{"stage": s, "action": a} for s, a in steps],
        "subquestions": [
            {"id": s.id, "text": s.text, "seeks": spec.evidence_types_required}
            for s in spec.subquestions
        ],
        "limits": {"max_sources": spec.scope.max_sources},
        "method": "deterministic rules; models only if the user selects model interpretation",
    }
