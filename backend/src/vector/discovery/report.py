"""Discovery reports: the project state as traceable sections (``discovery.report.v0``).

Day 18 adds a ``scientific_reasoning`` section: causal status per variable pair (with what
the design allows and the confounders not excluded), causal checks, model-proposed hypotheses
(labelled), the refinement history with superseded versions, and the latest critique.

Every entry says what it is: a recorded fact (with its epistemic kind and provenance), a
computed result (with tool record ids and verification status), a hypothesis (with its
lifecycle status) or a suggestion. Only hypotheses whose recorded status is ``supported`` or
``confirmed_in_scope`` appear under conclusions, with their scope and limitations.
"""

from __future__ import annotations

from typing import Any

from vector.discovery import COMPUTATION_NOTE, LOCAL_NOVELTY, NOT_A_DISCOVERY, RANKING_NOTE

SCHEMA = "discovery.report.v0"
SECTIONS = (
    "objective",
    "current_state_of_knowledge",
    "known_facts",
    "evidence_summary",
    "knowledge_gaps",
    "competing_hypotheses",
    "evaluation_results",
    "investigations_performed",
    "computational_results",
    "contradictions",
    "remaining_uncertainties",
    "recommended_next_investigations",
    "scientific_reasoning",
    "conclusions_and_limitations",
)
TITLES = {
    "en": {
        "objective": "Objective",
        "current_state_of_knowledge": "Current state of knowledge",
        "known_facts": "Known facts",
        "evidence_summary": "Evidence summary",
        "knowledge_gaps": "Knowledge gaps",
        "competing_hypotheses": "Competing hypotheses",
        "evaluation_results": "Evaluation results",
        "investigations_performed": "Investigations performed",
        "computational_results": "Computational results",
        "contradictions": "Contradictions",
        "remaining_uncertainties": "Remaining uncertainties",
        "recommended_next_investigations": "Recommended next investigations",
        "scientific_reasoning": "Scientific reasoning: causality, revisions and critique",
        "conclusions_and_limitations": "Conclusions and limitations",
    },
    "ar": {
        "objective": "الهدف",
        "current_state_of_knowledge": "الحالة الراهنة للمعرفة",
        "known_facts": "الحقائق المعروفة",
        "evidence_summary": "ملخص الأدلة",
        "knowledge_gaps": "الفجوات المعرفية",
        "competing_hypotheses": "الفرضيات المتنافسة",
        "evaluation_results": "نتائج التقييم",
        "investigations_performed": "التحقيقات المنفذة",
        "computational_results": "النتائج الحسابية",
        "contradictions": "التناقضات",
        "remaining_uncertainties": "أوجه عدم اليقين المتبقية",
        "recommended_next_investigations": "التحقيقات المقترحة التالية",
        "scientific_reasoning": "الاستدلال العلمي: السببية والمراجعات والنقد",
        "conclusions_and_limitations": "الاستنتاجات والقيود",
    },
}
LABELS = {
    "en": {
        "fact": "recorded",
        "computed": "computed",
        "hypothesis": "hypothesis",
        "suggestion": "suggestion",
        "verified": "verified within scope",
        "model": "model-proposed, unverified",
        "superseded": "superseded",
        "causal_allowed": "causal claim supported by the design",
        "causal_not_allowed": "no causal claim (association at most)",
        "critique": "critique",
        "refined": "refined",
    },
    "ar": {
        "fact": "مسجَّل",
        "computed": "محسوب",
        "hypothesis": "فرضية",
        "suggestion": "اقتراح",
        "verified": "مؤكد ضمن النطاق",
        "model": "مقترح من نموذج، غير متحقق منه",
        "superseded": "مستبدَلة",
        "causal_allowed": "ادعاء سببي يدعمه التصميم",
        "causal_not_allowed": "لا ادعاء سببي (ارتباط على الأكثر)",
        "critique": "نقد",
        "refined": "مُنقَّحة",
    },
}


def build(state: dict[str, Any], *, project_id: str, generated_at: str) -> dict[str, Any]:
    spec = state["spec"]
    kmap = state["knowledge_map"]
    lang = spec.get("language", "en")
    items = kmap["items"]
    hyps = state["hypotheses"]
    plans = state["plans"]
    evals = state.get("evaluations") or {}
    ev = state["evidence"]
    status = {h["id"]: h["status"] for h in hyps}
    s: dict[str, Any] = {}
    s["objective"] = {
        "objective": spec["objective"],
        "domain": spec["domain"],
        "context": spec["context"],
        "desired_outcomes": spec["desired_outcomes"],
        "constraints": spec["constraints"],
    }
    s["current_state_of_knowledge"] = {
        "by_kind": kmap["coverage"]["by_kind"],
        "variables": kmap["coverage"]["variables"],
        "measured_variables": kmap["coverage"]["measured_variables"],
        "provenance_sources": kmap["coverage"]["provenance_sources"],
        "note": kmap["note"],
    }
    s["known_facts"] = [
        {
            "id": i["id"],
            "kind": i["kind"],
            "statement": i["statement"],
            "label": "fact",
            "provenance": i["provenance"],
        }
        for i in items
        if i["kind"] in ("established", "source_supported", "derived")
    ]
    s["evidence_summary"] = {
        "items_by_kind": kmap["coverage"]["by_kind"],
        "assumptions": [
            {"id": i["id"], "statement": i["statement"]} for i in items if i["kind"] == "assumption"
        ],
        "unknowns": [
            {"id": i["id"], "statement": i["statement"]} for i in items if i["kind"] == "unknown"
        ],
        "investigation_records": len(ev),
        "by_outcome": {
            o: sum(1 for e in ev if e["outcome"] == o)
            for o in ("supports", "contradicts", "inconclusive", "context", "failed")
        },
    }
    s["knowledge_gaps"] = {
        "note": LOCAL_NOVELTY,
        "gaps": [
            {
                k: g[k]
                for k in (
                    "id",
                    "kind",
                    "statement",
                    "basis",
                    "items",
                    "severity",
                    "novelty",
                    "provenance",
                )
            }
            for g in state["gaps"]
        ],
    }
    s["competing_hypotheses"] = {
        "note": NOT_A_DISCOVERY,
        "groups": [
            {
                "group": g["id"],
                "question": g["question"],
                "gaps": g["gaps"],
                "state": (state["ranking"]["groups"].get(g["id"]) or {}).get("state"),
                "members": [
                    {
                        "id": h["id"],
                        "statement": h["statement"],
                        "status": h["status"],
                        "label": "model" if h.get("origin") == "model" else "hypothesis",
                        "origin": h.get("origin", "rules"),
                        "version": h.get("version", 1),
                        "superseded_by": h.get("superseded_by"),
                        "supporting": h["supporting"],
                        "conflicting": h["conflicting"],
                        "predictions": [p["statement"] for p in h["predictions"]],
                    }
                    for h in hyps
                    if h["group"] == g["id"]
                ],
            }
            for g in state["groups"]
        ],
    }
    s["evaluation_results"] = {
        "method": evals[next(iter(evals))]["method"] if evals else RANKING_NOTE,
        "is_probability": False,
        "ranking": state["ranking"]["overall"][:40],
        "classifications": {k: v["classification"] for k, v in evals.items()},
    }
    s["investigations_performed"] = [
        {
            "hypothesis": h,
            "step": e["step"],
            "method": e["method"],
            "tool": e["tool"],
            "execution_id": e.get("execution_id"),
            "outcome": e["outcome"],
        }
        for e in ev
        for h in [e["hypothesis"]]
        if e.get("computational")
    ]
    s["computational_results"] = {
        "note": COMPUTATION_NOTE,
        "results": [
            {
                "id": e["id"],
                "hypothesis": e["hypothesis"],
                "label": "computed",
                "outcome": e["outcome"],
                "basis": e["basis"],
                "values": e.get("values"),
                "computation_id": e.get("computation_id"),
                "execution_id": e.get("execution_id"),
                "verification_status": e.get("verification_status"),
            }
            for e in ev
            if e.get("computational")
        ],
    }
    s["contradictions"] = [
        {k: c[k] for k in ("id", "items", "basis", "detail", "severity")}
        for c in state["contradictions"]
    ]
    s["remaining_uncertainties"] = state.get("uncertainties") or []
    nxt = []
    for h in sorted(hyps, key=lambda h: -evals.get(h["id"], {}).get("heuristic_score", 0)):
        if h["status"] in ("rejected", "confirmed_in_scope", "contradicted"):
            continue
        run = {e["step"] for e in ev if e["hypothesis"] == h["id"]}
        for st in (plans.get(h["id"]) or {}).get("steps", []):
            if st["id"] in run or st["role"] == "context":
                continue
            nxt.append(
                {
                    "hypothesis": h["id"],
                    "step": st["id"],
                    "label": "suggestion",
                    "method": st["method"],
                    "purpose": st["purpose"],
                    "executable": st["executable"],
                    "tool": st["tool"] or st.get("proposed_tool"),
                    "note": st["reason"] or st.get("evidence_needed"),
                }
            )
            if len(nxt) >= 25:
                break
    s["recommended_next_investigations"] = nxt
    causal = state.get("causal") or {}
    crit = (state.get("critiques") or [None])[-1]
    s["scientific_reasoning"] = {
        "causal_note": causal.get("note"),
        "causal_pairs": [
            {
                "pair": p["pair"],
                "causal_status": p["causal_status"],
                "causal_claim_allowed": p["causal_claim_allowed"],
                "basis": p["basis"],
                "designs": {k: v for k, v in p["designs"].items() if v},
                "potential_confounders": [c["variable"] for c in p["potential_confounders"]][:8],
                "unchecked_assumptions": [
                    a["id"] for a in p["assumptions"] if a["status"] != "addressed"
                ],
            }
            for p in causal.get("pairs", [])[:30]
        ],
        "causal_warnings": causal.get("warnings", [])[:20],
        "causal_checks": [
            {
                k: c.get(k)
                for k in ("id", "pair", "third", "outcome", "basis", "r", "partial_r", "note")
            }
            for c in state.get("causal_checks", [])[-10:]
        ],
        "model_hypotheses": [
            {
                "id": h["id"],
                "statement": h["statement"],
                "status": h["status"],
                "label": "model",
                "rationale": h.get("rationale"),
                "uncertainty": h.get("uncertainty"),
                "provenance": h.get("provenance"),
            }
            for h in hyps
            if h.get("origin") == "model"
        ][:20],
        "model_runs": [
            {k: r.get(k) for k in ("task", "status", "provider", "model", "accepted", "at")}
            for r in state.get("model_runs", [])[-5:]
        ],
        "refinements": [
            {k: r[k] for k in ("from", "to", "version", "reason", "evidence", "actor", "at")}
            | {"changed": sorted(r["changes"])}
            for r in state.get("refinements", [])[-20:]
        ],
        "superseded": [
            {"id": h["id"], "statement": h["statement"], "superseded_by": h.get("superseded_by")}
            for h in hyps
            if h["status"] == "superseded"
        ],
        "refinement_proposals": state.get("refinement_proposals", [])[:10],
        "critique": None
        if crit is None
        else {
            "at": crit["at"],
            "verdict": crit["verdict"],
            "counts": crit["counts"],
            "criticisms": [
                {k: c.get(k) for k in ("id", "category", "severity", "target", "message", "origin")}
                for c in crit["criticisms"][:15]
            ],
        },
    }
    concluded = [h for h in hyps if h["status"] in ("supported", "confirmed_in_scope")]
    hist = state["history"]
    s["conclusions_and_limitations"] = {
        "findings": [
            {
                "hypothesis": h["id"],
                "statement": h["statement"],
                "status": h["status"],
                "label": "verified" if h["status"] == "confirmed_in_scope" else "hypothesis",
                "scope": next(
                    (
                        x.get("scope")
                        for x in reversed(hist)
                        if x["hypothesis"] == h["id"] and x["to"] == h["status"]
                    ),
                    None,
                ),
                "limitations": next(
                    (
                        x.get("limitations")
                        for x in reversed(hist)
                        if x["hypothesis"] == h["id"] and x["to"] == h["status"]
                    ),
                    None,
                ),
                "evidence": next(
                    (
                        x["evidence"]
                        for x in reversed(hist)
                        if x["hypothesis"] == h["id"] and x["to"] == h["status"]
                    ),
                    [],
                ),
            }
            for h in concluded
        ],
        "status_counts": {
            st: sum(1 for v in status.values() if v == st)
            for st in (
                "proposed",
                "under_investigation",
                "supported",
                "contradicted",
                "inconclusive",
                "rejected",
                "confirmed_in_scope",
                "superseded",
            )
        },
        "limitations": [
            *spec["limitations"],
            NOT_A_DISCOVERY,
            LOCAL_NOVELTY,
            COMPUTATION_NOTE,
            RANKING_NOTE,
        ],
        "statement": "No breakthrough or discovery is claimed."
        if not any(h["status"] == "confirmed_in_scope" for h in hyps)
        else "Confirmed items hold only within their recorded scope and limitations.",
    }
    return {
        "schema": SCHEMA,
        "project_id": project_id,
        "generated_at": generated_at,
        "language": lang,
        "sections": s,
        "titles": TITLES[lang],
        "labels": LABELS[lang],
    }


def markdown(rep: dict[str, Any], limit: int = 60_000) -> str:
    t, lab, s = rep["titles"], rep["labels"], rep["sections"]
    out = [f"# {s['objective']['objective'][:200]}", ""]

    def head(k: str) -> None:
        out.extend(["", f"## {t[k]}", ""])

    head("objective")
    out.append(f"{s['objective']['objective']} ({s['objective']['domain']})")
    head("current_state_of_knowledge")
    out.append(
        ", ".join(f"{k}: {v}" for k, v in s["current_state_of_knowledge"]["by_kind"].items())
    )
    head("known_facts")
    for f in s["known_facts"]:
        src = "; ".join(p.get("ref") or p["source"] for p in f["provenance"])
        out.append(f"- [{lab['fact']}: {f['kind']}] {f['id']}: {f['statement']} ({src})")
    head("evidence_summary")
    out.append(", ".join(f"{k}: {v}" for k, v in s["evidence_summary"]["by_outcome"].items()))
    head("knowledge_gaps")
    out.append(f"_{s['knowledge_gaps']['note']}_")
    for g in s["knowledge_gaps"]["gaps"]:
        out.append(f"- {g['id']} [{g['kind']}, {g['severity']}]: {g['statement']} — {g['basis']}")
    head("competing_hypotheses")
    out.append(f"_{s['competing_hypotheses']['note']}_")
    for g in s["competing_hypotheses"]["groups"]:
        out.append(f"- {g['group']}: {g['question']} ({g['state']})")
        for h in g["members"]:
            out.append(f"  - [{lab['hypothesis']}: {h['status']}] {h['id']}: {h['statement']}")
    head("evaluation_results")
    out.append(f"_{s['evaluation_results']['method']}_")
    for r in s["evaluation_results"]["ranking"]:
        out.append(
            f"- {r['hypothesis']}: rank {r['rank']}, heuristic score "
            f"{r['heuristic_score']}, {r['classification']}"
        )
    head("investigations_performed")
    for i in s["investigations_performed"]:
        out.append(
            f"- {i['hypothesis']} {i['step']}: {i['tool']} → {i['outcome']} "
            f"(execution {i['execution_id']})"
        )
    head("computational_results")
    out.append(f"_{s['computational_results']['note']}_")
    for r in s["computational_results"]["results"]:
        out.append(
            f"- [{lab['computed']}] {r['id']} ({r['hypothesis']}): {r['outcome']} — "
            f"{r['basis']}; verification: {r['verification_status']}"
        )
    head("contradictions")
    for c in s["contradictions"]:
        out.append(f"- {c['id']} [{c['severity']}] {', '.join(c['items'])}: {c['detail']}")
    head("remaining_uncertainties")
    for u in s["remaining_uncertainties"]:
        out.append(f"- {u['source']} ({u['kind']}): {u['text']}")
    head("recommended_next_investigations")
    for n in s["recommended_next_investigations"]:
        out.append(
            f"- [{lab['suggestion']}] {n['hypothesis']} {n['step']}: {n['purpose']} "
            f"({n['tool'] or n['method']})"
        )
    head("scientific_reasoning")
    sr = s.get("scientific_reasoning") or {}
    if sr.get("causal_note"):
        out.append(f"_{sr['causal_note']}_")
    for p in sr.get("causal_pairs", []):
        tag = lab["causal_allowed"] if p["causal_claim_allowed"] else lab["causal_not_allowed"]
        conf = ", ".join(p["potential_confounders"])
        out.append(
            f"- {' – '.join(p['pair'])}: {p['causal_status']} [{tag}]"
            + (f"; not excluded: {conf}" if conf else "")
        )
    for w in sr.get("causal_warnings", []):
        out.append(f"- ⚠ {w['source']}: {w['issue']} ({w['causal_status']})")
    for cc in sr.get("causal_checks", []):
        out.append(
            f"- [{lab['computed']}] {cc['id']} {' – '.join(cc['pair'] or [])} | {cc['third']}: "
            f"{cc['outcome']} — {cc['basis']}"
        )
    for h in sr.get("model_hypotheses", []):
        out.append(f"- [{lab['model']}: {h['status']}] {h['id']}: {h['statement']}")
    for r in sr.get("refinements", []):
        out.append(
            f"- [{lab['refined']}] {r['from']} → {r['to']} (v{r['version']}): {r['reason']}"
            f" ({', '.join(r['changed'])})"
        )
    for h in sr.get("superseded", []):
        out.append(f"- [{lab['superseded']}] {h['id']} → {h['superseded_by']}: {h['statement']}")
    cr = sr.get("critique")
    if cr:
        out.append(f"- [{lab['critique']}] {cr['verdict']}")
        for c0 in cr["criticisms"]:
            out.append(f"  - {c0['id']} [{c0['category']}, {c0['severity']}] {c0['message']}")
    head("conclusions_and_limitations")
    c = s["conclusions_and_limitations"]
    out.append(c["statement"])
    for f in c["findings"]:
        tag = lab["verified"] if f["label"] == "verified" else lab["hypothesis"]
        out.append(
            f"- [{tag}: {f['status']}] {f['hypothesis']}: {f['statement']}"
            + (f" — scope: {f['scope']}" if f["scope"] else "")
        )
    for lim in c["limitations"]:
        out.append(f"- {lim}")
    text = "\n".join(out) + "\n"
    return text if len(text) <= limit else text[: limit - 40] + "\n\n[report truncated]\n"
