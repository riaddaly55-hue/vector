"""Concept investigation report: 18 sections, English or Arabic headings.

Every statement in the report carries a reference in brackets: a specification id (R1, C2,
AS1, E3…), a parameter name, a catalogue principle (P1…), an investigation step and its tool
execution id, or a gap id. Unknowns are printed as "unknown", never as numbers. The report
ends with the concept's maturity and the remaining work; it never states that an invention
exists.
"""

from __future__ import annotations

from typing import Any

from vector.concepts import lifecycle

TITLES = {
    "en": [
        "Original idea",
        "Structured concept",
        "Intended functionality",
        "Requirements",
        "Relevant scientific principles",
        "Existing technologies",
        "Scientific assessment",
        "Knowledge gaps",
        "Candidate architectures",
        "Parameters and constraints",
        "Mathematical analyses",
        "Simulation results",
        "Engineering comparisons",
        "Risks and uncertainties",
        "Unresolved questions",
        "Prototype roadmap",
        "Verification requirements",
        "Maturity and remaining work",
    ],
    "ar": [
        "الفكرة الأصلية",
        "المفهوم المهيكل",
        "الوظائف المقصودة",
        "المتطلبات",
        "المبادئ العلمية ذات الصلة",
        "التقنيات الموجودة",
        "التقييم العلمي",
        "فجوات المعرفة",
        "البنى المرشحة",
        "المعاملات والقيود",
        "التحليلات الرياضية",
        "نتائج المحاكاة",
        "المقارنات الهندسية",
        "المخاطر وعدم اليقين",
        "أسئلة غير محسومة",
        "خارطة النموذج الأولي",
        "متطلبات التحقق",
        "النضج والعمل المتبقي",
    ],
}
NOTE = {
    "en": "This report structures an investigation. It does not show that the concept works: "
    "computational results describe models, not devices, and no experimental demonstration is "
    "implied unless measurement evidence is cited.",
    "ar": "هذا التقرير ينظم تحقيقاً. لا يثبت أن المفهوم يعمل: النتائج الحسابية تصف نماذج لا "
    "أجهزة، ولا يُفترض أي إثبات تجريبي ما لم تُذكر أدلة قياس.",
}


def _fmt(v: Any, unit: str | None = None) -> str:
    if v is None:
        return "unknown"
    s = f"{v:.6g}" if isinstance(v, float) else str(v)
    return f"{s} {unit}".strip() if unit else s


def _target(t: dict[str, Any] | None) -> str:
    if not t:
        return ""
    if t["operator"] == "between":
        return f"{t['quantity']} between {_fmt(t['value'])} and {_fmt(t['upper'], t.get('unit'))}"
    return f"{t['quantity']} {t['operator']} {_fmt(t['value'], t.get('unit'))}"


def sections(state: dict[str, Any], name: str = "") -> list[dict[str, Any]]:
    s = state["spec"]
    lang = s.get("language", "en")
    a = state.get("assessment") or {}
    archs = state.get("architectures") or []
    results = state.get("results") or []
    ev = state.get("evaluation") or {}
    proto = state.get("prototype") or {}
    out: list[list[str]] = [[] for _ in range(18)]

    out[0] += [s["original_idea"], f"[origin: user; language: {lang}]"]
    out[1] += [f"title: {s['title']} [spec v{state['version']}, {s['schema_version']}]"]
    for g in (
        "environment",
        "inputs",
        "desired_outcomes",
        "assumptions",
        "unknowns",
        "technologies",
    ):
        for x in s.get(g, []):
            tag = x.get("origin", "user") if g != "unknowns" else "unknown"
            conf = "" if x.get("confirmed", True) else ", unconfirmed"
            out[1].append(f"{g}: {x['text']} [{x['id']}; {tag}{conf}]")
    if s.get("domains"):
        out[1].append("domains: " + ", ".join(s["domains"]) + " [inferred]")
    for f in s.get("functions", []):
        out[2].append(f"{f['text']} [{f['id']}; {f.get('origin', 'user')}]")
    if not s.get("functions"):
        out[2].append("No intended function identified [unknowns].")
    for r in (
        s.get("requirements", []) + s.get("constraints", []) + s.get("acceptance_criteria", [])
    ):
        conf = "" if r.get("confirmed", True) else ", unconfirmed"
        out[3].append(
            f"{r['text']}"
            + (f" — {_target(r.get('target'))}" if r.get("target") else "")
            + f" [{r['id']}; {r.get('origin', 'user')}"
            f"{conf}]"
        )
    for p in a.get("principles", []):
        out[4].append(f"{p['name']}: {p['statement']} [{p['id']}; {p['basis']}]")
    for t in a.get("technologies", []):
        for c in t["candidates"]:
            ref = ", ".join(c["evidence"]) or "catalogue only"
            out[5].append(
                f"{t['requirement']}: {c['name']} ({c['maturity']}; {c['principle']}) [{ref}]"
            )
    for e in s.get("evidence", []):
        cit = e.get("citation") or {}
        if cit:
            meta = ", ".join(
                x
                for x in (
                    "; ".join(cit.get("authors", [])[:3]),
                    cit.get("published"),
                    cit.get("venue"),
                    f"doi:{cit['doi']}" if cit.get("doi") else None,
                )
                if x
            )
            title = cit.get("title") or "untitled"
            rel = e.get("relevance") or "unclassified"
            out[5].append(
                f"{e['statement'][:200]} — {title} ({meta or 'no metadata'}) "
                f"[{e['id']}; {e['source']['ref']}; relevance {rel}; task {e.get('task') or '-'}]"
            )
    for t in state.get("research_tasks") or []:
        out[5].append(
            f"Research task {t['id']} ({t['category']}): {t['question']} [status {t['status']}"
            f"{'; research ' + t['research_id'] if t.get('research_id') else ''}; "
            f"{len(t.get('imported_evidence', []))} evidence item(s)]"
        )
    if state.get("research_tasks"):
        out[5].append(
            "Novelty is not assessed: searches cover only the configured sources [research]."
        )
    cls = a.get("classification")
    if cls:
        out[6].append(f"Classification: {cls['label']} [{', '.join(cls['evidence']) or 'rules'}]")
        out[6].append(f"Reasoning: {cls['reasoning']}")
        for p in cls["per_requirement"]:
            out[6].append(
                f"{p['requirement']}: {p['label']} — {p['reasoning']} "
                f"[{', '.join(p['evidence']) or 'catalogue'}]"
            )
        for c in a.get("conflicts", []):
            out[6].append(
                f"CONFLICT with {c['principle_name']}: '{c['matched']}' "
                f"[{c['statement']}; basis: {c['basis']}; caused by: "
                f"{c['conflicting_assumption']}]"
            )
        cats: dict[str, int] = {}
        for c in a.get("claims", []):
            cats[c["category"]] = cats.get(c["category"], 0) + 1
        out[6].append("Claims by category: " + ", ".join(f"{k} {v}" for k, v in cats.items()))
        out[6] += [f"Limitation: {x}" for x in cls["limitations"]]
    else:
        out[6].append("Not assessed yet.")
    for g in a.get("gaps", []):
        out[7].append(f"{g['text']} [{g['id']}; {g['kind']}; resolve by: {g['how_to_resolve']}]")
    for ar in archs:
        out[8].append(
            f"{ar['id']} {ar['name']} ({ar['origin']}): "
            + "; ".join(
                f"{k}: {', '.join(v)}" for k, v in ar.get("functional_architecture", {}).items()
            )
            + f" [selected: no; conflicts: {', '.join(ar.get('conflicts', [])) or 'none'}]"
        )
        st = ar.get("structure") or {}
        if st:
            out[8].append(
                f"  energy: {ar.get('energy_topology', 'unknown')}; subsystems: "
                + ", ".join(f"{x['id']} ({len(x['components'])})" for x in st["subsystems"])
                + f"; {len(st['interfaces'])} interface(s), all specifications unknown"
                f" [{st['schema_version']}]"
            )
            for c in st["components"]:
                out[8].append(
                    f"  {c['id']} {c['name']} — {c.get('function') or 'function unknown'}; "
                    f"{c['status']}; in: {', '.join(i['what'] for i in c['inputs']) or '-'}; "
                    f"out: {', '.join(o['what'] for o in c['outputs']) or '-'} [{c['basis']}]"
                )
            if st.get("hypothetical_components"):
                out[8].append(
                    "  hypothetical: "
                    + ", ".join(st["hypothetical_components"])
                    + " [not known technology classes]"
                )
        if ar.get("provenance", {}).get("kind") == "model":
            out[8].append(
                f"  model-proposed, unverified [router decision "
                f"{ar['provenance'].get('decision_id')}]"
            )
        if ar.get("advantages"):
            out[8].append(f"  advantages: {'; '.join(ar['advantages'])}")
        if ar.get("limitations"):
            out[8].append(f"  limitations: {'; '.join(ar['limitations'])}")
    for p in s.get("parameters", []):
        rng = f", range {p['range'][0]:g}–{p['range'][1]:g}" if p.get("range") else ""
        out[9].append(
            f"{p['name']} = {_fmt(p.get('value'), p.get('unit'))}{rng} "
            f"[{p.get('kind')}; confidence {p.get('confidence')}; "
            f"{p.get('origin', 'user')}]"
        )
    for i in (a.get("parameters") or {}).get("issues", []):
        out[9].append(f"ISSUE {i['code']}: {i['message']} [{i['subject']}]")
    for r in results:
        line = (
            f"{r['step']} {r['method']} for {r.get('architecture')}"
            f"{' / ' + r['model'] if r.get('model') else ''}: {r['outcome']} — {r['basis']} "
            f"[execution {r.get('execution_id')}; verification "
            f"{r.get('verification_status')}]"
        )
        for o, c in (r.get("target_checks") or {}).items():
            line += f"; {o} vs {c['ref']}: {c['verdict']}"
        idx = {"calculation": 10, "simulation": 11, "engineering_analysis": 12}.get(r["method"])
        if idx is not None:
            out[idx].append(line)
    dims = a.get("dimensions") or {}
    for e in dims.get("equations", []):
        out[10].append(
            f"Units: {e['equation']} — {e['status'].replace('_', ' ')}: {e.get('reason', '')} "
            f"[{e['where']}]"
        )
    if dims.get("equations"):
        out[10].append(f"Dimensional check: {dims['statement']} [coverage {dims['coverage']}]")
    for k in (10, 11):
        if not out[k]:
            out[k].append("None run (a model with known inputs is needed) [plan].")
    for aid, e in (ev.get("architectures") or {}).items():
        lv = "; ".join(f"{k}: {v['status']}" for k, v in e["levels"].items())
        out[12].append(f"{aid} {e['name']}: {lv} [evaluation]")
        pr = e.get("evidence")
        if pr:
            counts = ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in pr["counts"].items() if v)
            out[12].append(f"  evidence basis: {pr['verdict']} — {pr['reasoning']} ({counts})")
        if e.get("summary"):
            out[12].append(f"  overall: {e['summary']['overall']} [{e['summary']['never']}]")
        for o, rg in e.get("ranges", {}).items():
            out[12].append(
                f"  {o}: {rg['min']:.4g} … {rg['max']:.4g} (nominal "
                f"{_fmt(rg['nominal'])}) [{rg['label']}]"
            )
    if ev:
        out[12].append(ev["selection_note"])
    for ar in archs:
        for f in ar.get("failure_modes", [])[:6]:
            out[13].append(f"{ar['id']}: failure mode — {f} [catalogue]")
        for u in ar.get("uncertainties", [])[:6]:
            out[13].append(f"{ar['id']}: {u} [architecture]")
    for c in a.get("claims", []):
        if c["category"] in ("unsupported_assumption", "speculative_extension"):
            out[13].append(f"{c['category']}: {c['text']} [{c['subject']}; {c['basis']}]")
    for u in s.get("unknowns", []):
        out[14].append(f"{u['text']} [{u['id']}]")
    for ar in archs[:3]:
        for q in (ar.get("structure") or {}).get("unresolved_questions", [])[:6]:
            out[14].append(f"{q} [{ar['id']}]")
    for st in state.get("plan") or []:
        if not st["executable"]:
            out[14].append(f"{st['purpose']} [{st['id']}; {st['method']}; {st.get('reason')}]")
    if proto:
        out[15].append(f"Status: {proto['status']}")
        for r in proto.get("reasons", []):
            out[15].append(f"Reason: {r}")
        for stg in proto.get("stages", []):
            out[15].append(
                f"{stg['id']} {stg['name']}: pass if {stg['pass']}; fail if {stg['fail']}"
            )
        if proto.get("safety"):
            out[15].append(proto["safety"])
        if proto.get("disclaimer"):
            out[15].append(proto["disclaimer"])
    else:
        out[15].append("No prototype plan yet.")
    for ar in archs[:4]:
        for v in ar.get("verification_requirements", []):
            out[16].append(f"{ar['id']}: {v}")
    for r in s.get("acceptance_criteria", []):
        out[16].append(f"acceptance: {r['text']} [{r['id']}]")
    status = state.get("status", "structured")
    out[17].append(f"Lifecycle state: {lifecycle.LABELS.get(status, status)}")
    levels = (
        {
            k: sorted({e["levels"][k]["status"] for e in (ev.get("architectures") or {}).values()})
            for k in ("conceptual", "mathematical", "numerical", "engineering", "experimental")
        }
        if ev
        else {}
    )
    for lname, lvals in levels.items():
        out[17].append(f"{lname} feasibility: {', '.join(lvals)}")
    if status != "demonstrated_in_scope":
        out[17].append("Not demonstrated: no experimental validation is recorded.")
    out[17].append(
        f"Remaining work: {len(a.get('gaps', []))} gap(s), "
        f"{sum(1 for st in (state.get('plan') or []) if not st['executable'])} "
        "open investigation step(s)."
    )
    for m in (state.get("model_runs") or [])[-5:]:
        out[17].append(
            f"Model assistance ({m.get('task')}): {m.get('status')}"
            + (f" — {m.get('reason')}" if m.get("reason") else "")
            + f" [accepted {m.get('accepted', 0)}, rejected {m.get('rejected', 0)}; "
            f"decisions {', '.join(m.get('decision_ids') or []) or '-'}]"
        )
    out[17].append(NOTE[lang])
    titles = TITLES[lang]
    return [{"n": i + 1, "title": titles[i], "lines": out[i] or ["—"]} for i in range(18)]


def markdown(state: dict[str, Any], name: str = "") -> str:
    secs = sections(state, name)
    lang = state["spec"].get("language", "en")
    head = f"# {state['spec']['title']}\n\n> {NOTE[lang]}\n"
    body = []
    for sec in secs:
        body.append(
            f"## {sec['n']}. {sec['title']}\n\n" + "\n".join(f"- {x}" for x in sec["lines"])
        )
    return head + "\n\n" + "\n\n".join(body) + "\n"
