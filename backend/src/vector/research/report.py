"""Citations, report generation and traceability verification.

* Citations exist only for sources that were actually retrieved (status ``acquired``) and
  used by at least one evidence item. Reference fields are copied from what was retrieved:
  provider-reported metadata, document metadata or the page title, each marked with its
  basis. A missing author, date, venue or page stays missing: nothing is invented.
* Findings are evidence excerpts (verbatim) with their evidence ids and citation labels.
  Conclusions describe the state of the evidence per sub-question; they add no new claims.
* Traceability: every finding is checked back to an evidence record, the exact excerpt in
  the stored document text, an acquired source and a citation.
"""

from __future__ import annotations

from typing import Any

from vector.persistence.models import ResearchDocumentRow, ResearchSourceRow
from vector.research.models import Evidence, Report, ResearchSpec

NOTICE = (
    "Findings are verbatim excerpts from retrieved sources, which are untrusted external "
    "content. Evidence types and comparisons come from deterministic rules; no claim has been "
    "verified as true, and agreement between sources does not make a claim an established "
    "fact. Hypotheses are labelled and are not findings or discoveries."
)
TYPE_LABEL = {
    "established_fact": "established fact (user-verified)",
    "published_research_finding": "published research finding (as reported by the source)",
    "observational_evidence": "observational evidence (as reported by the source)",
    "logical_inference": "logical inference (stated by the source)",
    "hypothesis": "hypothesis (stated by the source)",
    "unverified_claim": "unverified claim",
}


def reference(source: ResearchSourceRow, label: str) -> dict[str, Any]:
    meta = source.body.get("provider_metadata") or {}
    dmeta = source.body.get("document_metadata") or {}
    ref: dict[str, Any] = {"label": label, "source_id": source.id}
    title = source.title or meta.get("title") or dmeta.get("title")
    if title:
        ref["title"] = title
        ref["title_basis"] = "retrieved page or document title"
    if source.kind == "upload":
        ref["filename"] = source.body.get("filename")
    else:
        ref["url"] = source.ref
        if source.body.get("final_url") and source.body["final_url"] != source.ref:
            ref["final_url"] = source.body["final_url"]
    for key in ("authors", "published", "venue", "doi", "work_type"):
        if meta.get(key):
            ref[key] = meta[key]
    if any(meta.get(k) for k in ("authors", "published", "venue", "doi", "work_type")):
        ref["metadata_basis"] = f"reported by {source.provider} (not verified)"
    if not meta.get("authors") and dmeta.get("author"):
        ref["authors"] = [dmeta["author"]]
        ref["metadata_basis"] = "document metadata (not verified)"
    if source.retrieved_at:
        ref["retrieved_at"] = source.retrieved_at.isoformat()
    if source.content_sha256:
        ref["content_sha256"] = source.content_sha256
    if source.execution_id:
        ref["tool_execution_id"] = source.execution_id
    return ref


def build(
    spec: ResearchSpec,
    *,
    stages: dict[str, dict[str, Any]],
    sources: dict[str, tuple[ResearchSourceRow, ResearchDocumentRow | None]],
    quality: dict[str, dict[str, Any]],
    evidence: list[Evidence],
    claims: list[dict[str, Any]],
    comparisons: list[dict[str, Any]],
    contradictions: list[dict[str, Any]],
    gaps: list[dict[str, Any]],
    hypotheses: list[dict[str, Any]],
    citations: dict[str, str],
    coverage: dict[str, Any],
    interpretation: dict[str, Any] | None,
    agent_review: dict[str, Any] | None,
) -> Report:
    ev = {e.id: e for e in evidence}
    findings = []
    for c in claims:
        items = [ev[i] for i in c["evidence_ids"] if i in ev]
        findings.append(
            {
                "claim_id": c["id"],
                "subquestion_id": c["subquestion_id"],
                "statement": c["statement"],
                "statement_basis": c["statement_basis"],
                "evidence_ids": c["evidence_ids"],
                "citations": sorted(
                    {citations[e.source_id] for e in items if e.source_id in citations}
                ),
                "evidence_types": [TYPE_LABEL[t] for t in c["evidence_types"]],
                "status": c["status"],
                "locations": [
                    {
                        "evidence_id": e.id,
                        "citation": citations.get(e.source_id),
                        "section": e.location.section,
                        "page": e.location.page,
                    }
                    for e in items
                ],
            }
        )
    used = {e.source_id for e in evidence}
    source_list: list[dict[str, Any]] = []
    for sid, (row, doc) in sources.items():
        source_list.append(
            {
                "source_id": sid,
                "citation": citations.get(sid),
                "title": row.title,
                "kind": row.kind,
                "provider": row.provider,
                "status": row.status,
                "extraction": doc.status if doc else None,
                "warnings": (doc.body.get("warnings") if doc else []) or [],
                "used_in_evidence": sid in used,
                "quality": quality.get(sid),
                "trust": row.trust,
            }
        )
    conclusions = []
    for sq in spec.subquestions:
        items = [e for e in evidence if e.subquestion_id == sq.id]
        srcs = {e.source_id for e in items}
        contested = sum(
            1
            for k in contradictions
            if ev.get(k["evidence_a"]) and ev[k["evidence_a"]].subquestion_id == sq.id
        )
        if not items:
            state = "not answered by the retrieved sources"
        else:
            state = (
                f"{len(items)} source-reported excerpt(s) from {len(srcs)} source(s)"
                + (f"; {contested} unresolved contradiction(s)" if contested else "")
                + "; no established conclusion is drawn by rules"
            )
        conclusions.append(
            {
                "subquestion_id": sq.id,
                "subquestion": sq.text,
                "state": state,
                "evidence_ids": [e.id for e in items],
            }
        )
    incomplete = [
        k
        for k, v in stages.items()
        if v.get("status") in ("blocked", "unavailable", "failed", "refused", "partial")
    ]
    complete = not incomplete and bool(evidence) and not coverage.get("pending")
    limitations = [
        "rules-based extraction: relevant sentences are selected by term overlap, so relevant "
        "passages using other wording can be missed",
        "direction and contradiction detection use wording cues; they can misread complex "
        "sentences",
        "source quality is assessed from visible cues only and is not claim truth",
    ]
    if coverage.get("unavailable_providers"):
        limitations.append(
            "unavailable providers: "
            + ", ".join(p["provider"] for p in coverage["unavailable_providers"])
        )
    if coverage.get("partial_sources"):
        limitations.append(f"{len(coverage['partial_sources'])} source(s) only partially extracted")
    if coverage.get("pending"):
        limitations.append(f"{len(coverage['pending'])} retrieval(s) await the user's approval")
    title = f"Research report: {spec.question[:120]}"
    if not complete:
        title += " (incomplete)"
    return Report(
        title=title,
        research_question=spec.original_question,
        objectives=spec.objectives,
        scope=spec.scope.model_dump() if spec.scope else {},
        methodology={
            "method": "deterministic rules (V.E.C.T.O.R. Research Engine v0)",
            "stages": [
                {"stage": k, "status": v.get("status"), "note": v.get("note")}
                for k, v in stages.items()
            ],
            "providers": coverage.get("providers", []),
            "subquestions": [s.model_dump() for s in spec.subquestions],
            "evidence_types_sought": spec.evidence_types_required,
            "source_quality_required": spec.source_quality_required,
            "assumptions": spec.assumptions,
        },
        sources=source_list,
        findings=findings,
        evidence_comparison=[c for c in comparisons if c["relation"] != "related"][:100],
        contradictions=contradictions,
        research_gaps=gaps,
        hypotheses=hypotheses,
        limitations=limitations,
        conclusions=conclusions,
        references=[
            reference(sources[sid][0], label)
            for sid, label in sorted(citations.items(), key=lambda kv: int(kv[1][1:]))
        ],
        completeness={
            "complete": complete,
            "incomplete_stages": incomplete,
            "unavailable_providers": coverage.get("unavailable_providers", []),
            "pending_approvals": coverage.get("pending", []),
            "evidence_items": len(evidence),
            "sources_used": len(used),
        },
        model_interpretation=interpretation,
        agent_review=agent_review,
        notice=NOTICE,
    )


def assign_citations(
    evidence: list[Evidence], sources: dict[str, Any], existing: dict[str, str]
) -> dict[str, str]:
    """Stable labels S1, S2... in order of first use; only acquired sources are citable."""
    labels = dict(existing)
    n = max((int(v[1:]) for v in labels.values()), default=0)
    for e in evidence:
        sid = e.source_id
        row = sources.get(sid, (None, None))[0]
        if sid in labels or row is None or row.status != "acquired":
            continue
        n += 1
        labels[sid] = f"S{n}"
    return {sid: lab for sid, lab in labels.items() if sid in {e.source_id for e in evidence}}


def traceability(
    report: Report,
    evidence: dict[str, Evidence],
    sources: dict[str, tuple[ResearchSourceRow, ResearchDocumentRow | None]],
    citations: dict[str, str],
) -> dict[str, Any]:
    failures = []
    checked = 0
    labels = set(citations.values())
    for f in report.findings:
        for eid in f["evidence_ids"]:
            checked += 1
            e = evidence.get(eid)
            if e is None:
                failures.append({"evidence_id": eid, "problem": "evidence record missing"})
                continue
            src = sources.get(e.source_id)
            if src is None or src[0].status != "acquired":
                failures.append({"evidence_id": eid, "problem": "source not retrieved"})
                continue
            doc = src[1]
            if doc is None or doc.text[e.location.char_start : e.location.char_end] != e.excerpt:
                failures.append(
                    {
                        "evidence_id": eid,
                        "problem": "excerpt not found at its location in the stored document",
                    }
                )
            if citations.get(e.source_id) not in labels:
                failures.append({"evidence_id": eid, "problem": "no citation for the source"})
        for label in f["citations"]:
            if label not in labels:
                failures.append({"claim_id": f["claim_id"], "problem": f"unknown citation {label}"})
    for ref in report.references:
        row = sources.get(ref["source_id"], (None, None))[0]
        if row is None or row.status != "acquired":
            failures.append({"reference": ref["label"], "problem": "cited source not retrieved"})
    interp = report.model_interpretation or {}
    for s in interp.get("statements", []):
        for eid in s.get("evidence_ids", []):
            if eid not in evidence:
                failures.append(
                    {
                        "model_statement": s.get("statement", "")[:80],
                        "problem": f"unknown evidence {eid}",
                    }
                )
    return {"checked_links": checked, "failures": failures, "traceable": not failures}


def markdown(report: Report, trace: dict[str, Any] | None = None) -> str:
    r = report
    lines = [
        f"# {r.title}",
        "",
        f"> {r.notice}",
        "",
        "## Research question",
        "",
        r.research_question.strip(),
        "",
        "## Objectives",
        "",
    ]
    lines += [f"- {o}" for o in r.objectives]
    lines += ["", "## Scope", ""]
    for k in ("included", "excluded"):
        for item in r.scope.get(k, []):
            lines.append(f"- {k}: {item}")
    lines += ["", "## Methodology", "", f"Method: {r.methodology['method']}", ""]
    lines += [
        f"- {s['stage']}: {s['status']}" + (f" ({s['note']})" if s.get("note") else "")
        for s in r.methodology["stages"]
    ]
    lines += ["", "## Sources", ""]
    for s in r.sources:
        tier = (s.get("quality") or {}).get("tier", "not assessed")
        lines.append(
            f"- {s.get('citation') or '(not cited)'} {s['title'] or s['source_id']} "
            f"[{s['kind']}, {s['status']}, extraction {s['extraction']}, "
            f"quality tier {tier}, {s['trust']}]"
        )
    lines += ["", "## Findings", ""]
    if not r.findings:
        lines.append("No findings: no evidence was extracted from retrieved sources.")
    for f in r.findings:
        cites = " ".join(f"[{c}]" for c in f["citations"])
        lines.append(f'- ({f["subquestion_id"]}, {f["status"]}) "{f["statement"]}" {cites}')
    lines += ["", "## Evidence comparison", ""]
    for c in r.evidence_comparison[:30]:
        lines.append(
            f"- {c['relation']}: {c['a'][:8]} vs {c['b'][:8]} (similarity {c['similarity']})"
        )
    lines += ["", "## Contradictions", ""]
    if not r.contradictions:
        lines.append("None detected by the rules.")
    for con in r.contradictions:
        lines.append(
            f"- {con['evidence_a'][:8]} vs {con['evidence_b'][:8]} ({con['status']}): "
            + "; ".join(con["possible_explanations"])
        )
    lines += ["", "## Research gaps", ""]
    lines += [f"- {g['kind']}: {g['description']} -> {g['follow_up']}" for g in r.research_gaps]
    lines += ["", "## Hypotheses", ""]
    if not r.hypotheses:
        lines.append("None: no hypothesis was justified by the collected evidence.")
    if r.hypotheses:
        lines.append(f"> {r.hypotheses[0].get('label') or 'HYPOTHESIS: not a finding'}")
        lines.append("")
    for h in r.hypotheses:
        lines.append(f"- **HYPOTHESIS** ({h['status']}, not a finding): {h['statement']}")
        for key, title in (
            ("supporting_observations", "Supporting observations"),
            ("assumptions", "Assumptions"),
            ("alternative_explanations", "Alternative explanations"),
            ("missing_evidence", "Missing evidence"),
            ("verification_methods", "How to test it"),
        ):
            vals = h.get(key) or []
            if vals:
                shown = "; ".join(
                    str(v)
                    if not isinstance(v, dict)
                    else str(v.get("text") or v.get("evidence_id") or v)
                    for v in vals
                )
                lines.append(f"  - {title}: {shown[:600]}")
    if r.model_interpretation:
        lines += ["", "## Model interpretation (unverified)", ""]
        for s in r.model_interpretation.get("statements", []):
            lines.append(
                f"- {s['statement']} (evidence: {', '.join(i[:8] for i in s['evidence_ids'])})"
            )
    lines += ["", "## Limitations", ""]
    lines += [f"- {x}" for x in r.limitations]
    lines += ["", "## Conclusions", ""]
    lines += [f"- {c['subquestion']}: {c['state']}" for c in r.conclusions]
    lines += ["", "## References", ""]
    for ref in r.references:
        parts = [f"[{ref['label']}]", ref.get("title") or "(untitled)"]
        if ref.get("authors"):
            parts.append(", ".join(ref["authors"][:5]))
        if ref.get("published"):
            parts.append(str(ref["published"]))
        if ref.get("venue"):
            parts.append(str(ref["venue"]))
        parts.append(ref.get("url") or ref.get("filename") or "")
        if ref.get("retrieved_at"):
            parts.append(f"retrieved {ref['retrieved_at'][:10]}")
        lines.append("- " + ". ".join(p for p in parts if p))
    if trace is not None:
        lines += [
            "",
            "## Traceability",
            "",
            f"Checked {trace['checked_links']} evidence link(s): "
            + ("all traceable." if trace["traceable"] else f"{len(trace['failures'])} problem(s)."),
        ]
    c = r.completeness
    lines += ["", "## Completeness", "", f"Complete: {'yes' if c['complete'] else 'no'}"]
    if c["incomplete_stages"]:
        lines.append("Incomplete stages: " + ", ".join(c["incomplete_stages"]))
    return "\n".join(lines) + "\n"
