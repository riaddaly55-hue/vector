"""Engineering report (Markdown and a bounded JSON view) from an analysis record.

Every number in the report names its basis and, when computed, the computation id. The report
opens and closes with the feasibility statement.
"""

from __future__ import annotations

from typing import Any

from vector.engineering import FEASIBILITY

MAX_CHARS = 60_000


def _v(x: Any) -> str:
    if x is None:
        return "—"
    if isinstance(x, float):
        return f"{x:.6g}"
    return str(x)


def _cell(s: Any) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ")


def markdown(rec: dict[str, Any]) -> str:
    L: list[str] = []
    a = rec["assessment"]
    L += [
        f"# Engineering analysis: {rec['name']}",
        "",
        f"Analysis `{rec['id']}` · domain {rec['domain']} · status **{rec['status']}** · "
        f"verification **{rec['verification']['status'].replace('_', ' ')}** · "
        f"specification digest `{rec['problem_digest'][:16]}`",
        "",
        f"> **{FEASIBILITY}**",
        "",
        "## Summary",
        "",
        f"Overall: **{a['overall'].replace('_', ' ')}**.",
        "",
    ]
    L += [f"- {c['statement']}" for c in a["conclusions"]]
    u = rec["understanding"]
    L += ["", "## Problem", "", u["statement"], ""]
    if u["template"]:
        L += [f"Model template: `{u['template']}` — {u['template_description']}.", ""]
    L += [
        "## Requirements",
        "",
        "| Id | Priority | Requirement | Criterion | Coverage | Origin |",
        "|---|---|---|---|---|---|",
    ]
    for r in rec["requirements"]:
        L.append(
            f"| {r['id']} | {r['priority']} | {_cell(r['text'])} | "
            f"{_cell(r.get('criterion') or '—')} | "
            f"{r['coverage'].replace('_', ' ')} | {r['origin']} |"
        )
    info = rec["information"]
    L += ["", "## Known and missing information", "", "**Known parameters**", ""]
    L += [
        f"- {k['name']} = {_v(k['value'])} {k.get('unit') or ''} ({k['source']})"
        for k in info["known"]
    ] or ["- none"]
    L += ["", "**Missing (not filled in)**", ""]
    L += [
        f"- {m['name']}: {m['reason'].replace('_', ' ')}"
        + (f"; needed by {', '.join(m['needed_by'][:6])}" if m["needed_by"] else "")
        for m in info["missing"]
    ] or ["- none"]
    if info.get("optional_not_supplied"):
        L += ["", "**Optional inputs not supplied (nothing that is needed depends on them)**", ""]
        L += [
            f"- {m['name']}: {', '.join(m['needed_by'][:6])} not computed"
            for m in info["optional_not_supplied"]
        ]
    L += [
        "",
        "## Assumptions",
        "",
        "| Id | Assumption | Validity condition | Origin |",
        "|---|---|---|---|",
    ]
    for x in info["assumptions"]:
        L.append(
            f"| {x['id']} | {_cell(x['text'])} | "
            f"{_cell(x['validity'] or 'stated, not checked')} | {x['origin']} |"
        )
    md = rec["model"]
    L += ["", "## Model", ""]
    for d in md["definitions"]:
        L.append(
            f"- `{d['name']} = {d['expression']}` [{d.get('unit') or '-'}] — "
            f"{d.get('description', '')}"
        )
    if md["dynamics"]:
        dyn = md["dynamics"]
        iv = dyn["independent_variable"]
        for k, e in dyn["equations"].items():
            L.append(f"- `d{k}/d{iv} = {e}`")
        L.append(
            f"- horizon {dyn['horizon']}, solver {dyn['solver']}, rtol {dyn['rtol']:g}, "
            f"atol {dyn['atol']:g}"
        )
    for mt in md["metrics"]:
        L.append(f"- metric `{mt['name']}` = {mt['statistic']}({mt['state']})")
    L += ["", "## Candidates", ""]
    for c in rec["candidates"]:
        vals = ", ".join(f"{k}={_v(v)}" for k, v in c["values"].items()) or "as specified"
        cost = (
            f"; cost {c['cost']['value']:g} {c['cost']['currency']} (source: {c['cost']['source']})"
            if c.get("cost")
            else ""
        )
        L.append(f"- **{c['id']}** {c['name']} ({c['origin']}): {vals}{cost}")
    L += [
        "",
        "## Results",
        "",
        "| Candidate | Quantity | Value | Unit | Basis | Verification | Computation |",
        "|---|---|---|---|---|---|---|",
    ]
    for cid, vals in rec["results"].items():
        for q, v in vals.items():
            status = v.get("verification_status") or (
                "—" if v.get("basis") == "supplied" else "none"
            )
            L.append(
                f"| {cid} | {q} | {_v(v.get('value'))} | {_cell(v.get('unit') or '')} | "
                f"{v.get('basis')} | {status.replace('_', ' ')} | "
                f"{v.get('computation_id') or _cell(v.get('error') or '')} |"
            )
    L += [
        "",
        "## Conditions",
        "",
        "| Candidate | Condition | Status | Detail |",
        "|---|---|---|---|",
    ]
    conds = {c["id"]: c for c in rec["conditions"]}
    for cid, ev in rec["evaluation"].items():
        for k, e in ev.items():
            flag = " (near limit)" if e.get("near_limit") else ""
            L.append(
                f"| {cid} | {k}: {_cell(conds[k]['condition'])} | {e['status']}{flag} | "
                f"{_cell(e.get('detail', ''))} |"
            )
    if rec["cross_checks"]:
        L += ["", "**Calculation/simulation cross-checks**", ""]
        L += [
            f"- {x['candidate']}: {x['check']} — {x['outcome']} ({x['detail']})"
            for x in rec["cross_checks"]
        ]
    cmp_ = rec["comparison"]
    L += ["", "## Comparison", ""]
    for cr in cmp_["criteria"]:
        vals = ", ".join(f"{c}={_v(v)}" for c, v in cr["values"].items())
        L.append(
            f"- {cr['id']}: {cr['direction']} {cr['quantity']} (weight {_v(cr['weight'])}): "
            f"{vals}; best {cr['best'] or '—'}"
        )
    L += [
        f"- eligible: {cmp_['eligible'] or 'none'}; excluded: {cmp_['excluded'] or 'none'}",
        f"- Pareto set: {cmp_['pareto'] or 'empty'}",
        f"- selection: **{cmp_['selection']['status']}** — {cmp_['selection']['reason']}",
    ]
    for t in cmp_["trade_offs"]:
        L.append(
            f"- trade-off {t['a']} vs {t['b']}: {t['a']} better on {t['a_better_on']}, "
            f"{t['b']} better on {t['b_better_on']}"
        )
    L += [f"- note: {n}" for n in cmp_["notes"]]
    L += ["", "## Verification", "", "| Check | Outcome | Detail |", "|---|---|---|"]
    for c in rec["verification"]["checks"]:
        L.append(f"| {c['check']} | {c['outcome']} | {_cell(c['detail'])} |")
    L += ["", "## Uncertainties", ""] + [f"- {x}" for x in rec["uncertainties"]]
    L += ["", "## Limitations", ""] + [f"- {x}" for x in rec["limitations"]]
    L += ["", "## Provenance", ""]
    for c in rec["computations"]:
        L.append(
            f"- {c['kind']} `{c['tool_id']}` for {', '.join(c['candidates'])}: {c['status']}, "
            f"computation `{c.get('computation_id')}`, tool execution `{c.get('execution_id')}`, "
            f"verification {c.get('verification_status')}"
        )
    L += ["", "## Next steps", ""] + [f"- {x}" for x in rec["next_steps"]]
    L += ["", f"_{FEASIBILITY}_", ""]
    text = "\n".join(L)
    return text if len(text) <= MAX_CHARS else text[: MAX_CHARS - 40] + "\n\n…(report truncated)\n"


def overview(rec: dict[str, Any]) -> dict[str, Any]:
    """A bounded summary (what tools and agents read)."""
    return {
        "analysis_id": rec["id"],
        "name": rec["name"],
        "domain": rec["domain"],
        "status": rec["status"],
        "overall": rec["assessment"]["overall"],
        "verification_status": rec["verification"]["status"],
        "candidates": {k: v["status"] for k, v in rec["assessment"]["candidates"].items()},
        "selection": rec["comparison"]["selection"],
        "pareto": rec["comparison"]["pareto"],
        "missing": sorted({m["name"] for m in rec["information"]["missing"]})[:30],
        "computations": [
            {
                k: c.get(k)
                for k in (
                    "kind",
                    "tool_id",
                    "candidates",
                    "status",
                    "computation_id",
                    "execution_id",
                    "verification_status",
                )
            }
            for c in rec["computations"]
        ][:30],
        "conclusions": [c["statement"] for c in rec["assessment"]["conclusions"]][:20],
        "feasibility": FEASIBILITY,
    }


def text(rec: dict[str, Any]) -> str:
    o = overview(rec)
    parts = [
        f"Engineering analysis {o['analysis_id']} ({o['status']}; "
        f"{o['overall'].replace('_', ' ')}; "
        f"verification {o['verification_status'].replace('_', ' ')})",
        *o["conclusions"],
    ]
    if o["missing"]:
        parts.append("missing: " + ", ".join(o["missing"]))
    parts.append(FEASIBILITY)
    return "\n".join(parts)[:3000]
