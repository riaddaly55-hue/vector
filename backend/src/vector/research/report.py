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

import json
from typing import Any

from vector.persistence.models import ResearchDocumentRow, ResearchSourceRow
from vector.research import synthesis
from vector.research.models import Evidence, Report, ResearchSpec
from vector.simulation import summary as simulation_summary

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
    """Citation fields with their basis. Scholarly provider metadata takes precedence; the
    document's internal metadata is kept separately (``document_metadata``) and never
    replaces a provider title. Missing fields stay missing."""
    meta = source.body.get("provider_metadata") or {}
    dmeta = source.body.get("document_metadata") or {}
    ref: dict[str, Any] = {"label": label, "source_id": source.id, "kind": source.kind}
    title = source.title or meta.get("title")
    if title:
        ref["title"] = title
        ref["title_basis"] = source.body.get("title_basis") or (
            f"provider metadata ({source.provider})"
            if meta.get("title")
            else "retrieved page or document title"
        )
    if source.kind == "upload":
        ref["filename"] = source.body.get("filename")
    else:
        ref["url"] = source.ref
        if source.body.get("final_url") and source.body["final_url"] != source.ref:
            ref["final_url"] = source.body["final_url"]
    fields = (
        "authors", "published", "venue", "doi", "arxiv_id", "version", "updated",
        "journal_ref", "primary_category", "work_type",
    )  # fmt: skip
    for key in fields:
        if meta.get(key):
            ref[key] = meta[key]
    ptype = meta.get("publication_type")
    ref["publication_type"] = ptype or "unknown"
    ref["publication_type_basis"] = meta.get("publication_type_basis") or (
        "not reported by a scholarly provider"
    )
    if meta.get("abstract"):
        ref["abstract_available"] = True
    if any(meta.get(k) for k in fields):
        ref["metadata_basis"] = f"reported by {source.provider} (not verified)"
    if not meta.get("authors") and dmeta.get("author"):
        ref["authors"] = [dmeta["author"]]
        ref["metadata_basis"] = "document metadata (not verified)"
    doc_meta = {
        k: dmeta[k] for k in ("title", "author", "creationdate", "producer") if dmeta.get(k)
    }
    if doc_meta:
        ref["document_metadata"] = doc_meta
    if source.body.get("document_title_rejected"):
        ref["document_title_rejected"] = source.body["document_title_rejected"]
    if source.retrieved_at:
        ref["retrieved_at"] = source.retrieved_at.isoformat()
    if source.content_sha256:
        ref["content_sha256"] = source.content_sha256
    if source.execution_id:
        ref["tool_execution_id"] = source.execution_id
    return ref


def _rel_summary(row: ResearchSourceRow) -> dict[str, Any] | None:
    cur = (row.body.get("relevance") or {}).get("current")
    if not cur:
        return None
    return {"class": cur["class"], "score": cur["score"], "reason": cur.get("reason")}


def status_layers(
    sources: dict[str, tuple[ResearchSourceRow, ResearchDocumentRow | None]],
    evidence: list[Evidence],
    stages: dict[str, dict[str, Any]],
    coverage: dict[str, Any],
) -> dict[str, Any]:
    """Keeps apart what was retrieved, what is relevant, what was extracted, what was
    interpreted and what is verified. None of these implies the next."""
    acquired = [r for r, _ in sources.values() if r.status == "acquired"]
    cls = [(_rel_summary(r) or {}).get("class") for r in acquired]
    after_reading = [
        x
        for x in coverage.get("excluded_candidates") or []
        if str(x.get("stage", "")).startswith("full text")
    ]
    used = {e.source_id for e in evidence}
    interp = stages.get("interpret", {})
    return {
        "sources_retrieved": len(acquired) + len(after_reading),
        "sources_directly_relevant": cls.count("directly_relevant"),
        "sources_related_background": cls.count("related_background"),
        "sources_excluded_after_retrieval": len(after_reading),
        "candidates_not_retrieved": len(coverage.get("excluded_candidates") or []),
        "sources_with_evidence": len(used),
        "evidence_extracted": len(evidence),
        "evidence_complete_sentences": sum(1 for e in evidence if e.excerpt_quality == "complete"),
        "evidence_limited_quality": sum(1 for e in evidence if e.excerpt_quality == "limited"),
        "scientific_interpretation": interp.get("status", "not run")
        + (f" ({interp['note']})" if interp.get("note") else ""),
        "verified_conclusions": sum(
            1 for e in evidence if e.verification_status == "user_verified"
        ),
        "note": "retrieval, relevance, extraction, interpretation and verification are separate: "
        "a retrieved source may be irrelevant, extracted evidence is source-reported, and no "
        "conclusion is verified unless the user verified it",
    }


CALCULATION_NOTE = (
    "A computation cannot independently establish the truth of its input assumptions: these "
    "results check arithmetic, algebra or units on the stated inputs only. They are not "
    "evidence and not findings."
)


SIMULATION_NOTE = (
    "A simulation cannot independently establish that its assumptions represent reality: it "
    "shows what the stated equations, parameters and initial conditions imply, computed "
    "numerically. Simulation results are not external evidence, not literature claims and not "
    "findings."
)


def simulation(record: dict[str, Any], context: dict[str, Any] | None) -> dict[str, Any]:
    """A linked simulation record in report form (bounded: no trajectory arrays)."""
    ctx = context or {}
    o = simulation_summary.overview(record)
    return {
        **{
            k: o[k]
            for k in (
                "simulation_id",
                "name",
                "status",
                "verification_status",
                "verification_summary",
                "independent_variable",
                "equations",
                "parameters",
                "initial",
                "t_span",
                "solver",
                "tolerances",
                "final",
                "estimated_global_error",
                "warnings",
                "errors",
                "request_digest",
                "created_at",
            )
        },
        "purpose": ctx.get("purpose", ""),
        "inputs": ctx.get("inputs", "user_provided"),
        "execution_id": ctx.get("execution_id"),
        "engineering_analysis": ctx.get("engineering_analysis"),
    }


PROGRAMMING_NOTE = (
    "A programming record is a static analysis of source files: nothing was executed, imported "
    "or reproduced. Its findings are not external evidence and not findings of this research; a "
    "diagnosis stays a hypothesis and a patch stays unverified until the project's tests are run."
)


def programming(row: Any) -> dict[str, Any]:
    """A linked programming record in report form (bounded; nothing re-run or upgraded)."""
    rec = row.record
    highlights: list[str] = []
    if row.kind == "project":
        s = rec.get("summary", {})
        highlights.append(
            f"{s.get('files')} files, {s.get('components')} components, "
            f"{s.get('entry_points')} entry points, {s.get('tests')} tests"
        )
    elif row.kind == "diagnosis":
        highlights += [
            f"{h['id']} ({h['status']}, score {h['score']}): {str(h['statement'])[:200]}"
            for h in rec.get("hypotheses", [])[:3]
        ]
    elif row.kind == "analysis":
        highlights += [
            f"{r['rule']}: {str(r['finding'])[:200]}" for r in rec.get("refactoring", [])[:3]
        ]
    elif row.kind == "patch":
        highlights.append(f"{str(rec.get('issue'))[:200]}")
    elif row.kind == "verification":
        highlights += [f"{c['check']}: {c['status']}" for c in rec.get("checks", [])]
    return {
        "record_id": row.id,
        "kind": row.kind,
        "name": row.name,
        "status": row.status,
        "root": row.root,
        "snapshot_digest": row.snapshot_digest,
        "execution_id": row.execution_id,
        "created_at": row.created_at.isoformat(),
        "highlights": highlights,
        "executed": False,
    }


def _programming_md(records: list[dict[str, Any]]) -> list[str]:
    lines = ["", "## Programming analyses", "", f"> {PROGRAMMING_NOTE}", ""]
    for p in records:
        lines.append(
            f"- **{p['name']}** ({p['kind']} {str(p['record_id'])[:12]}; status {p['status']}; "
            f"snapshot {str(p['snapshot_digest'])[:12]}; execution "
            f"{str(p['execution_id'])[:12]}; not executed)"
        )
        lines += [f"  - {h}" for h in p["highlights"]]
    return lines


DISCOVERY_NOTE = (
    "A discovery project organises knowledge, gaps and competing hypotheses. Its hypotheses are "
    "proposals, not findings of this research; its gaps are relative to the project's recorded "
    "knowledge only; its rankings are heuristic, not probabilities. Only a status recorded with "
    "evidence counts, and 'confirmed_in_scope' holds only within its stated scope."
)


def discovery(row: Any) -> dict[str, Any]:
    """A linked discovery project in report form (bounded; statuses as recorded)."""
    st = row.state
    counts: dict[str, int] = {}
    for h in st.get("hypotheses", []):
        counts[h["status"]] = counts.get(h["status"], 0) + 1
    return {
        "discovery_id": row.id,
        "name": row.name,
        "domain": row.domain,
        "execution_id": row.execution_id,
        "updated_at": row.updated_at.isoformat(),
        "gaps": len(st.get("gaps", [])),
        "hypotheses": len(st.get("hypotheses", [])),
        "status_counts": counts,
        "evidence_records": len(st.get("evidence", [])),
        "hypotheses_are_findings": False,
    }


def _discovery_md(projects: list[dict[str, Any]]) -> list[str]:
    lines = ["", "## Discovery projects", "", f"> {DISCOVERY_NOTE}", ""]
    for p in projects:
        st = ", ".join(f"{k} {v}" for k, v in sorted(p["status_counts"].items()))
        lines.append(
            f"- **{p['name'][:120]}** (discovery {str(p['discovery_id'])[:12]}; {p['gaps']} "
            f"gap(s); {p['hypotheses']} hypothesis(es): {st or 'none'}; "
            f"{p['evidence_records']} evidence record(s))"
        )
    return lines


ENGINEERING_NOTE = (
    "An engineering analysis checks stated models against stated criteria. Its results are not "
    "external evidence, not literature claims and not findings, and engineering feasibility is "
    "not established: that needs validated models, real data, applicable codes and standards, "
    "testing and review by a qualified engineer."
)


def engineering(
    record: dict[str, Any],
    *,
    execution_id: str | None = None,
    created_at: str | None = None,
) -> dict[str, Any]:
    """A linked engineering analysis in report form (bounded; nothing recomputed or upgraded).
    The values come from the stored analysis; each computed one keeps its computation id."""
    comps = record.get("computations", [])
    assessment = record.get("assessment", {})
    verification = record.get("verification", {})
    checks = verification.get("checks", [])
    elig = (record.get("comparison") or {}).get("eligibility", {})
    per = assessment.get("candidates", {})
    unsupported = [
        {"statement": c.get("statement", ""), "reason": "cites no support"}
        for c in assessment.get("conclusions", [])
        if not c.get("support")
    ]
    for chk in checks:
        if chk["check"] == "unsupported_conclusions" and chk["outcome"] != "passed":
            unsupported += [
                {"statement": str(i.get("statement") or i), "reason": str(i.get("verdict", ""))}
                for i in chk.get("items", [])[:10]
            ]
    unsupported.append(
        {
            "statement": "any candidate is feasible, buildable or safe in the real world",
            "reason": "never supported by a model analysis",
        }
    )
    return {
        "analysis_id": record.get("id"),
        "name": record.get("name"),
        "domain": record.get("domain"),
        "status": record.get("status"),
        "overall": assessment.get("overall"),
        "verification_status": verification.get("status"),
        "problem_digest": record.get("problem_digest"),
        "execution_id": execution_id,
        "created_at": created_at or record.get("created_at"),
        "requirements": [
            {k: r.get(k) for k in ("id", "priority", "text", "criterion", "coverage", "origin")}
            for r in record.get("requirements", [])
        ][:40],
        "assumptions": [
            {k: a.get(k) for k in ("id", "text", "validity", "origin")}
            for a in (record.get("information") or {}).get("assumptions", [])
        ][:30],
        "missing": [m["name"] for m in (record.get("information") or {}).get("missing", [])][:30],
        "candidates": [
            {
                "id": c["id"],
                "name": c.get("name"),
                "origin": c.get("origin"),
                "values": c.get("values", {}),
                "eligibility": elig.get(c["id"]),
                "assessment": (per.get(c["id"]) or {}).get("status"),
            }
            for c in record.get("candidates", [])
        ][:12],
        "selection": (record.get("comparison") or {}).get("selection"),
        "calculations": [
            {
                k: c.get(k)
                for k in (
                    "tool_id",
                    "candidates",
                    "status",
                    "computation_id",
                    "execution_id",
                    "verification_status",
                )
            }
            for c in comps
            if c.get("kind") == "calculation"
        ],
        "simulations": [
            {
                k: c.get(k)
                for k in (
                    "tool_id",
                    "candidates",
                    "status",
                    "computation_id",
                    "execution_id",
                    "verification_status",
                )
            }
            for c in comps
            if c.get("kind") == "simulation"
        ],
        "verification": [
            {"check": c["check"], "outcome": c["outcome"], "detail": c.get("detail", "")[:300]}
            for c in checks
        ],
        "conclusions_in_model": [c.get("statement", "") for c in assessment.get("conclusions", [])][
            :20
        ],
        "uncertainties": list(record.get("uncertainties", []))[:30],
        "unsupported_conclusions": unsupported[:20],
        "feasibility": "engineering_feasibility_not_established",
        "inputs": "user_provided",
    }


def calculation(record: dict[str, Any], context: dict[str, Any] | None) -> dict[str, Any]:
    """A linked computation record in report form (no recomputation, nothing upgraded)."""
    ctx = context or {}
    v = record.get("verification") or {}
    return {
        "computation_id": record.get("id"),
        "operation": record.get("operation"),
        "status": record.get("status"),
        "verification_status": v.get("status", "computed"),
        "verification_summary": v.get("summary", ""),
        "result": record.get("output"),
        "units": record.get("output_units"),
        "method": record.get("method", ""),
        "assumptions": record.get("assumptions", []),
        "warnings": record.get("warnings", []),
        "limitations": record.get("limitations", []),
        "errors": record.get("errors", []),
        "purpose": ctx.get("purpose", ""),
        "inputs": ctx.get("inputs", "user_provided"),
        "execution_id": ctx.get("execution_id"),
        "engineering_analysis": ctx.get("engineering_analysis"),
        "request_digest": (record.get("reproducibility") or {}).get("request_digest"),
        "created_at": record.get("created_at"),
    }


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
    calculations: list[dict[str, Any]] | None = None,
    simulations: list[dict[str, Any]] | None = None,
    engineering: list[dict[str, Any]] | None = None,
    programming: list[dict[str, Any]] | None = None,
    discovery: list[dict[str, Any]] | None = None,
    answer: dict[str, Any] | None = None,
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
                "excerpt_quality": "limited"
                if any(e.excerpt_quality == "limited" for e in items)
                else "complete",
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
                "relevance": _rel_summary(row),
                "title_basis": row.body.get("title_basis"),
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
    if coverage.get("excluded_candidates"):
        limitations.append(
            f"{len(coverage['excluded_candidates'])} candidate source(s) were not used because "
            "the relevance rules rated them weakly related or irrelevant (listed in the report)"
        )
    limited = sum(1 for e in evidence if e.excerpt_quality == "limited")
    if limited:
        limitations.append(
            f"{limited} evidence excerpt(s) are fragments (no complete sentence was available); "
            "they are marked limited"
        )
    limitations.append(
        "relevance is rated by term rules (see research.relevance); it is not a judgement of "
        "scientific quality or truth"
    )
    if calculations:
        limitations.append(
            f"{len(calculations)} linked calculation(s) check computations on stated inputs; "
            "they do not establish that those inputs are true"
        )
    if simulations:
        limitations.append(
            f"{len(simulations)} linked simulation(s) show what their stated models imply; they "
            "do not establish that those models represent reality"
        )
    if engineering:
        limitations.append(
            f"{len(engineering)} linked engineering analysis(es) check stated models against "
            "stated criteria; they are not evidence and do not establish engineering feasibility"
        )
    if programming:
        limitations.append(
            f"{len(programming)} linked programming record(s) are static code analyses; "
            "nothing was executed or reproduced and they are not evidence"
        )
    if discovery:
        limitations.append(
            f"{len(discovery)} linked discovery project(s) hold hypotheses and gaps, not "
            "findings; they are not evidence"
        )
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
            "research_status": status_layers(sources, evidence, stages, coverage),
            "excluded_candidates": coverage.get("excluded_candidates", []),
        },
        model_interpretation=interpretation,
        agent_review=agent_review,
        calculations=calculations or [],
        simulations=simulations or [],
        engineering=engineering or [],
        programming=programming or [],
        discovery=discovery or [],
        answer=answer,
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
    ]
    lines += synthesis.lines(r.answer) if r.answer else []
    lines += ["## Objectives", ""]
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
    rs = r.completeness.get("research_status") or {}
    if rs:
        lines += ["", "## Research status", ""]
        lines += [
            f"- sources retrieved: {rs['sources_retrieved']} (directly relevant "
            f"{rs['sources_directly_relevant']}, related background "
            f"{rs['sources_related_background']}, excluded after reading "
            f"{rs['sources_excluded_after_retrieval']}); candidates not retrieved: "
            f"{rs['candidates_not_retrieved']}",
            f"- evidence extracted: {rs['evidence_extracted']} from "
            f"{rs['sources_with_evidence']} source(s) ({rs['evidence_complete_sentences']} "
            f"complete sentences, {rs['evidence_limited_quality']} limited)",
            f"- scientific interpretation: {rs['scientific_interpretation']}",
            f"- verified conclusions: {rs['verified_conclusions']}",
            f"- {rs['note']}",
        ]
    lines += ["", "## Sources", ""]
    for s in r.sources:
        tier = (s.get("quality") or {}).get("tier", "not assessed")
        rel = s.get("relevance") or {}
        rel_txt = f"relevance {rel['class']} ({rel['score']})" if rel else "relevance not rated"
        lines.append(
            f"- {s.get('citation') or '(not cited)'} {s['title'] or s['source_id']} "
            f"[{s['kind']}, {s['status']}, {rel_txt}, extraction {s['extraction']}, "
            f"quality tier {tier}, {s['trust']}]"
        )
    excluded = r.completeness.get("excluded_candidates") or []
    if excluded:
        lines += ["", "## Candidates not used", ""]
        for x in excluded[:40]:
            lines.append(
                f"- {x.get('title') or x['ref']} ({x['ref'][:120]}): {x.get('class')} "
                f"({x.get('score')}), {x.get('reason')}; at {x.get('stage')}"
            )
    lines += ["", "## Findings", ""]
    if not r.findings:
        lines.append("No findings: no evidence was extracted from retrieved sources.")
    for f in r.findings:
        cites = " ".join(f"[{c}]" for c in f["citations"])
        flag = " (limited excerpt)" if f.get("excerpt_quality") == "limited" else ""
        lines.append(f'- ({f["subquestion_id"]}, {f["status"]}) "{f["statement"]}" {cites}{flag}')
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
    if r.calculations:
        lines += ["", "## Calculations", "", f"> {CALCULATION_NOTE}", ""]
        for c in r.calculations:
            inputs = c["inputs"]
            src = (
                "evidence " + ", ".join(i[:8] for i in inputs.get("evidence_ids", []))
                if isinstance(inputs, dict)
                else "user-provided inputs"
            )
            res = json.dumps(c["result"], ensure_ascii=False, default=str)
            res = res if len(res) <= 300 else res[:299] + "…"
            lines.append(
                f"- {c['operation']} ({c['status']}; verification: "
                f"{str(c['verification_status']).replace('_', ' ')}): {c['purpose']}"
            )
            if c["status"] == "completed":
                lines.append(f"  - result: {res}" + (f" [{c['units']}]" if c["units"] else ""))
            else:
                err = (c["errors"] or [{}])[0]
                lines.append(f"  - no result: {err.get('code', 'failed')}")
            lines.append(
                f"  - inputs: {src}; computation {str(c['computation_id'])[:12]}"
                + (
                    f"; part of engineering analysis {str(c['engineering_analysis'])[:12]}"
                    if c.get("engineering_analysis")
                    else ""
                )
            )
            for key in ("assumptions", "warnings"):
                if c[key]:
                    lines.append(f"  - {key}: " + "; ".join(map(str, c[key]))[:400])
    if r.simulations:
        lines += ["", "## Simulations", "", f"> {SIMULATION_NOTE}", ""]
        for sm in r.simulations:
            iv = sm.get("independent_variable") or "t"
            eqs = "; ".join(f"d{k}/d{iv} = {e}" for k, e in (sm.get("equations") or {}).items())
            lines.append(
                f"- {sm['name']} ({sm['status']}; verification: "
                f"{str(sm['verification_status']).replace('_', ' ')}): {sm['purpose']}"
            )
            lines.append(f"  - model: {eqs[:400]}")
            lines.append(
                f"  - parameters: {sm['parameters']}; initial: {sm['initial']}; span: "
                f"{sm['t_span']}; solver {sm['solver']}"
            )
            if sm["status"] == "completed":
                lines.append(
                    f"  - final values: {sm['final']}; estimated global error: "
                    f"{sm['estimated_global_error']}"
                )
            else:
                err = (sm["errors"] or [{}])[0]
                lines.append(f"  - no result: {err.get('code', 'failed')}")
            inputs = sm["inputs"]
            src = (
                "evidence " + ", ".join(i[:8] for i in inputs.get("evidence_ids", []))
                if isinstance(inputs, dict)
                else "user-provided inputs"
            )
            lines.append(
                f"  - inputs: {src}; simulation {str(sm['simulation_id'])[:12]}"
                + (
                    f"; part of engineering analysis {str(sm['engineering_analysis'])[:12]}"
                    if sm.get("engineering_analysis")
                    else ""
                )
            )
            if sm["warnings"]:
                lines.append("  - warnings: " + "; ".join(map(str, sm["warnings"]))[:400])
    if r.engineering:
        lines += _engineering_md(r.engineering)
    if r.programming:
        lines += _programming_md(r.programming)
    if r.discovery:
        lines += _discovery_md(r.discovery)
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
        if ref.get("arxiv_id"):
            parts.append(f"arXiv:{ref['arxiv_id']}{ref.get('version') or ''}")
        if ref.get("doi"):
            parts.append(f"DOI {ref['doi']}")
        if ref.get("journal_ref"):
            parts.append(f"journal reference (author-reported): {ref['journal_ref']}")
        parts.append(f"type: {ref.get('publication_type', 'unknown')}")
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


def _engineering_md(analyses: list[dict[str, Any]]) -> list[str]:
    def comp(c: dict[str, Any]) -> str:
        return (
            f"  - {c['tool_id']} for {', '.join(c.get('candidates') or [])}: {c['status']}; "
            f"verification: {str(c.get('verification_status')).replace('_', ' ')}; "
            f"computation {str(c.get('computation_id'))[:12]}, execution "
            f"{str(c.get('execution_id'))[:12]}"
        )

    lines = ["", "## Engineering analyses", "", f"> {ENGINEERING_NOTE}", ""]
    for a in analyses:
        lines += [
            f"### {a['name']} (analysis {str(a['analysis_id'])[:12]})",
            "",
            f"Status {a['status']}; {str(a['overall']).replace('_', ' ')}; verification "
            f"{str(a['verification_status']).replace('_', ' ')}; execution "
            f"{str(a['execution_id'])[:12]}; feasibility not established.",
            "",
            "- **Engineering requirements**",
        ]
        lines += [
            f"  - {r['id']} ({r['priority']}, {str(r['coverage']).replace('_', ' ')}): "
            f"{str(r['text'])[:200]}" + (f" [{r['criterion']}]" if r.get("criterion") else "")
            for r in a["requirements"]
        ] or ["  - none stated"]
        lines.append("- **Assumptions**")
        lines += [
            f"  - {x['id']}: {str(x['text'])[:200]}"
            + (f" (validity: {x['validity']})" if x.get("validity") else " (not checked)")
            for x in a["assumptions"]
        ] or ["  - none stated"]
        if a["missing"]:
            lines.append(f"  - missing information (not filled in): {', '.join(a['missing'])}")
        lines.append("- **Candidate designs**")
        lines += [
            f"  - {c['id']} {c['name']} ({c['origin']}): {c['values'] or 'as specified'}; "
            f"{str(c['eligibility']).replace('_', ' ')}; {str(c['assessment']).replace('_', ' ')}"
            for c in a["candidates"]
        ]
        sel = a.get("selection") or {}
        lines.append(
            f"  - selection: {sel.get('status')}"
            + (f" {sel['candidate']}" if sel.get("candidate") else "")
            + f" ({sel.get('reason', '')})"
        )
        lines.append("- **Calculations**")
        lines += [comp(c) for c in a["calculations"]] or ["  - none"]
        lines.append("- **Simulations**")
        lines += [comp(c) for c in a["simulations"]] or ["  - none"]
        lines.append(
            f"- **Verification results** ({str(a['verification_status']).replace('_', ' ')})"
        )
        lines += [f"  - {c['check']}: {c['outcome']}" for c in a["verification"]]
        lines.append("- **Uncertainties**")
        lines += [f"  - {u[:300]}" for u in a["uncertainties"]] or ["  - none recorded"]
        lines.append("- **Unsupported conclusions** (not established by this analysis)")
        lines += [
            f"  - {u['statement'][:300]} ({u['reason']})" for u in a["unsupported_conclusions"]
        ]
        lines.append("")
    return lines
