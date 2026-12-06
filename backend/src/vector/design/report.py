"""Design report (Markdown or JSON sections).

Every number in the report is printed with its provenance: a parameter with its origin and
source, a computed value with the tool execution id of the calculation or simulation that
produced it. Unknowns are printed as "unknown". The report ends with what to investigate next;
it never states that a design is built, demonstrated or ready for manufacturing.
"""

from __future__ import annotations

from typing import Any

from vector.design import model
from vector.design.sensitivity import NOT_RELIABILITY

TITLES = (
    "Parent concept",
    "Selected architecture",
    "Subsystems and components",
    "Interfaces",
    "Design variables",
    "Parameters and sources",
    "Equations",
    "Constraints",
    "Candidate configurations",
    "Calculation results",
    "Simulation results",
    "Sensitivity analysis",
    "Pareto alternatives and trade-offs",
    "Verification status",
    "Unknowns",
    "Risks",
    "Recommended next investigation",
    "Version history",
)
NOTE = (
    "This report describes a parametric design model and its computed behaviour. Computations "
    "describe the model, not a device: nothing here has been built, measured or experimentally "
    "validated, and passing the model's checks is not readiness for manufacturing."
)
MAX_CHARS = 120_000


def _g(v: Any) -> str:
    if v is None:
        return "unknown"
    if isinstance(v, float):
        return f"{v:.6g}"
    return str(v)


def _src(s: dict[str, Any] | None) -> str:
    s = s or {}
    parts = [s.get("kind", "")]
    if s.get("ref"):
        parts.append(str(s["ref"])[:120])
    if s.get("date"):
        parts.append(str(s["date"]))
    return "; ".join(p for p in parts if p)


def _cell(x: Any) -> str:
    return str(x).replace("|", "/").replace("\n", " ")[:300]


def risks(state: dict[str, Any]) -> list[str]:
    spec = state["spec"]
    out: list[str] = []
    for c in spec.get("components", []):
        if c.get("status") in ("hypothetical", "research"):
            out.append(f"{c['id']} {c['name']} is {c['status']} (no demonstrated class)")
    for s in state.get("sensitivity") or []:
        for o, r in (s.get("outputs") or {}).items():
            for n in r.get("high_impact_assumptions", []):
                out.append(
                    f"{o} depends strongly on the {n} assumption (config {s['configuration']})"
                )
    near = sorted(
        {
            f"{r['id']} ({c['id']})"
            for c in state.get("configurations") or []
            for r in c.get("constraints", [])
            if r.get("near_limit")
        }
    )
    if near:
        out.append("constraints within 5 % of their limit: " + ", ".join(near[:12]))
    for u in (state.get("checks") or {}).get("constraint_units", []):
        if u["status"] != "compatible":
            out.append(f"constraint {u['id']}: {u['status']} ({u.get('reason', '')})")
    syn = (state.get("verification") or {}).get("synthetic_values") or []
    if syn:
        out.append("synthetic values (not data about real parts): " + ", ".join(syn))
    return out[:40]


def next_steps(state: dict[str, Any]) -> list[str]:
    out: list[str] = []
    for s in state.get("sensitivity") or []:
        for _o, r in (s.get("outputs") or {}).items():
            for n in r.get("high_impact_assumptions", []):
                step = f"replace the assumed value of {n} with a measurement or datasheet value"
                if step not in out:
                    out.append(step)
        for n in s.get("high_impact_unknowns", []):
            out.append(f"obtain {n} (it blocks the sensitivity analysis)")
    ver = state.get("verification") or {}
    for m in ver.get("missing_information", [])[:10]:
        out.append(f"supply {m['name']}: {m['required_source']}")
    levels = ver.get("levels") or {}
    if levels.get("numerically_verified") in ("computed_not_verified", "not_run"):
        out.append("run the calculations where an independent check is available (SymPy)")
    if levels.get("simulation") == "not_run" and state["spec"].get("dynamics"):
        out.append("simulate the dynamics of the Pareto configurations")
    out.append("bench-test the most promising configuration's energy budget with measured parts")
    return out[:20]


def _setting(p: dict[str, Any]) -> str:
    unit = p.get("unit") or ""
    return f"{p['name']}={_g(p['value'])} {unit} [{p['origin']}; {_src(p.get('source'))}]"


def _si_unit(unit: str | None) -> str:
    """Simulation states are reported in SI: name the unit only when it is already SI."""
    return unit if unit and model.scale_of(unit) == 1 else "(SI)"


def _output(o: dict[str, Any]) -> str:
    v = o["value"] if o["value"] is not None else o["si"]
    return f"{_g(v)} {o['unit']}" if o.get("unit") else f"{_g(v)} (SI)"


def sections(state: dict[str, Any]) -> list[dict[str, Any]]:
    spec = state["spec"]
    links = state.get("links") or {}
    S: list[list[str]] = [[] for _ in TITLES]
    S[0] += [
        f"Concept: {links.get('concept_id') or 'none (stand-alone design)'}"
        + (
            f", specification version {links.get('concept_version')}"
            if links.get("concept_id")
            else ""
        ),
        f"Design: {spec['title']} (design version {state['version']})",
    ]
    S[1] += [f"Architecture: {spec.get('architecture_id') or 'not linked'}"]
    subs = {c: s["id"] for s in spec.get("subsystems", []) for c in s["components"]}
    S[2] += [
        "| Id | Component | Function | Subsystem | Status | Properties |",
        "|---|---|---|---|---|---|",
    ]
    S[2] += [
        f"| {c['id']} | {_cell(c['name'])} | {c.get('function', '')} | "
        f"{subs.get(c['id'], c.get('subsystem', ''))} "
        f"| {c.get('status')} | {', '.join(c.get('properties', []))} |"
        for c in spec.get("components", [])
    ]
    S[3] += [
        f"- {i['id']}: {i['source']} -> {i['target']} ({i['kind']}: {i.get('what', '')}); "
        f"parameters {', '.join(i.get('parameters', [])) or 'none'}"
        for i in spec.get("interfaces", [])
    ] or ["No interfaces declared."]
    for v in spec.get("variables", []):
        if v["kind"] == "choice":
            opts = "; ".join(
                f"{o['label']} ({', '.join(_setting(p) for p in o['sets'])})" for o in v["options"]
            )
            S[4].append(f"- {v['name']} (choice): {opts}")
        else:
            lv = (
                v.get("levels")
                or f"{v['points']} points in [{_g(v.get('lower'))}, {_g(v.get('upper'))}]"
            )
            S[4].append(f"- {v['name']} ({v['kind']}, {v.get('unit') or 'no unit'}): {lv}")
    if not spec.get("variables"):
        S[4].append("No design variables declared: a single configuration is evaluated.")
    S[5] += [
        "| Name | Value | Unit | Origin | Source | Range / uncertainty |",
        "|---|---|---|---|---|---|",
    ]
    for p in spec.get("parameters", []):
        unc = p.get("uncertainty")
        extra = []
        if p.get("range"):
            extra.append(f"range {p['range']}")
        if unc:
            extra.append(f"{unc['kind']} uncertainty ({unc['basis']})")
        if p["origin"] == "unknown" and p.get("required_source"):
            extra.append(f"needs: {p['required_source']}")
        S[5].append(
            f"| {p['name']} | {_g(p.get('value'))} | {p.get('unit') or ''} | {p['origin']} | "
            f"{_cell(_src(p.get('source')))} | {_cell('; '.join(extra))} |"
        )
    checks = state.get("checks") or {}
    for e in checks.get("equations", []):
        S[6].append(
            f"- {e['id']} {e['name']} = {e['expression']} [{e.get('unit') or 'no unit'}] — "
            f"dimensions: {e['status']}{(' (' + e['reason'] + ')') if e.get('reason') else ''}; "
            f"source: {_src(e.get('source'))}"
        )
    S[6].append(
        f"Dimensional coverage: {checks.get('coverage', 'none')} — {checks.get('statement', '')}"
    )
    cu = {u["id"]: u for u in checks.get("constraint_units", [])}
    for c in spec.get("constraints", []):
        rng = (
            f"{_g(c['value'])}..{_g(c['upper'])}" if c["operator"] == "between" else _g(c["value"])
        )
        S[7].append(
            f"- {c['id']} ({'hard' if c.get('hard', True) else 'soft'}, {c.get('category')}): "
            f"{c['quantity']} {c['operator']} {rng} {c.get('unit') or ''}; traces "
            f"{c.get('requirement') or 'no requirement'}; units "
            f"{cu.get(c['id'], {}).get('status', 'unchecked')}"
        )
    gen = state.get("generation") or {}
    configs = state.get("configurations") or []
    if gen:
        S[8].append(
            f"Strategy {gen.get('strategy')}: {len(configs)} configuration(s) of a design space of "
            f"{gen.get('design_space')} (limit {gen.get('limit')}; "
            f"{gen.get('left_out', 0)} left out); "
            f"{gen.get('rejected_before_evaluation', 0)} rejected before evaluation."
        )
    for c in configs[:60]:
        vals = ", ".join(f"{k}={_g(v)}" for k, v in c["values"].items())
        why = ""
        if c.get("rejections"):
            why = " — rejected: " + "; ".join(r["detail"] for r in c["rejections"])[:200]
        if c.get("missing_inputs"):
            why = " — not evaluable: unknown " + ", ".join(c["missing_inputs"])
        S[8].append(f"- {c['id']} [{c.get('status')}, {c.get('eligibility', '-')}] {vals}{why}")
    if not configs:
        S[8].append("No configurations generated yet.")
    outs = [e["name"] for e in spec.get("equations", [])]
    for c in [c for c in configs if c.get("status") == "evaluated"][:40]:
        ref = (c.get("calculation") or {}).get("execution_id")
        vals = ", ".join(
            f"{n}={_output(c['outputs'][n])}" for n in outs if n in c.get("outputs", {})
        )
        S[9].append(f"- {c['id']}: {vals} [calculation, execution {ref}]")
    for calc in state.get("calculations") or []:
        S[9].append(
            f"- call {calc.get('execution_id')}: {calc.get('status')}, verification "
            f"{calc.get('verification_status') or 'n/a'} ({len(calc.get('case_ids', []))} case(s))"
        )
    if not S[9]:
        S[9].append("No calculation has run.")
    for s in state.get("simulations") or []:
        if s.get("outcome") == "simulated":
            su = s.get("state_units") or {}
            fin = ", ".join(
                f"{k}={_g(v)} {_si_unit(su.get(k))}" for k, v in s["final_state"].items()
            )
            mn = ", ".join(
                f"{k} min {_g(v)} {_si_unit(su.get(k))}" for k, v in s["minimum"].items()
            )
            S[10].append(
                f"- {s['configuration']}: final {fin}; {mn} [simulation, execution "
                f"{s['execution_id']}, verification {s.get('verification_status') or 'n/a'}]"
            )
        else:
            S[10].append(f"- {s['configuration']}: {s.get('outcome')} — {s.get('basis', '')}")
    if not S[10]:
        S[10].append(
            "No simulation has run" + ("." if spec.get("dynamics") else " (no dynamics declared).")
        )
    for s in state.get("sensitivity") or []:
        if s.get("status") != "analysed":
            S[11].append(
                f"- {s['configuration']}: {s.get('status')} — {'; '.join(s.get('reasons', []))}"
            )
            continue
        for o, r in s["outputs"].items():
            if r.get("status") != "analysed":
                continue
            top = ", ".join(
                f"{x['input']} (S={_g(x.get('coefficient'))}, {x['origin']})"
                for x in r["ranking"][:5]
            )
            span = r.get("one_at_a_time_span_si")
            S[11].append(
                f"- {s['configuration']} {o}: most influential {top}"
                + (
                    f"; one-at-a-time span {_g(span[0])}..{_g(span[1])} SI (bases: "
                    f"{', '.join(r['span_bases'])})"
                    if span
                    else ""
                )
                + f" [executions {', '.join(s.get('execution_ids', []))}]"
            )
    S[11].append(NOT_RELIABILITY)
    comp = state.get("comparison")
    if comp:
        S[12].append(comp.get("statement", ""))
        S[12].append(f"Selection: {comp['selection']['status']} — {comp['selection']['reason']}")
        for t in comp.get("trade_offs", [])[:10]:
            S[12].append(
                f"- {t['a']} better on {', '.join(t['a_better_on'])}; "
                f"{t['b']} better on {', '.join(t['b_better_on'])}"
            )
        S[12] += [f"Note: {n}" for n in comp.get("notes", [])]
    else:
        S[12].append("Not compared yet.")
    ver = state.get("verification")
    if ver:
        S[13] += [f"- {k}: {v}" for k, v in ver["levels"].items()]
        S[13] += [f"- failure: {f}" for f in ver["failures"][:20]]
        S[13].append(ver["statement"])
    else:
        S[13].append("Verification not recorded yet.")
    unknowns = [p for p in spec.get("parameters", []) if p["origin"] == "unknown"]
    S[14] += [
        f"- {p['name']}: {p.get('required_source') or 'source needed'}" for p in unknowns[:60]
    ]
    if not unknowns:
        S[14].append("No unknown parameters.")
    S[15] += [f"- {r}" for r in risks(state)] or ["No specific risks identified by the checks."]
    S[16] += [f"- {x}" for x in next_steps(state)]
    for v in state.get("versions", []):
        S[17].append(
            f"- v{v['version']} ({v['at'][:19]}, {v['actor']}): {v['reason']}"
            + (f"; changes {', '.join(v['diff'])}" if v.get("diff") else "")
            + (f"; results then: {v['results']}" if v.get("results") else "")
        )
    return [{"title": t, "lines": lines} for t, lines in zip(TITLES, S, strict=True)]


def markdown(state: dict[str, Any]) -> str:
    out = [f"# Design report: {state['spec']['title']}", "", f"> {NOTE}", ""]
    for i, s in enumerate(sections(state), 1):
        out += [f"## {i}. {s['title']}", "", *s["lines"], ""]
    text = "\n".join(out)
    return text if len(text) <= MAX_CHARS else text[:MAX_CHARS] + "\n\n[truncated]"
