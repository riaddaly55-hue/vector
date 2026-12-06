"""Investigation orchestration: which existing engine answers which open question.

A plan is a list of steps. Computational steps name an existing, Guardian-checked tool
(``science.evaluate_model``, ``science.simulate_ode``, ``engineering.analyze``,
``discovery.start``) with fully specified arguments built from the user's models and
parameter values; a step whose inputs are unknown is listed as not executable with the missing
names, never run on invented values. Literature, measurement and expert review steps are
proposals: they are never executed here (research reads external sources and starts only
when the user starts it; measurements need people).

Interpretation rules are fixed with each step before anything runs.
"""

from __future__ import annotations

from typing import Any

from vector.concepts import parameters as prm
from vector.concepts import units

EVALUATE = "science.evaluate_model"
SIMULATE = "science.simulate_ode"
ENGINEERING = "engineering.analyze"
DISCOVERY = "discovery.start"
RESEARCH = "research.start"
COMPUTATIONAL = (EVALUATE, SIMULATE, ENGINEERING, DISCOVERY)
AGENT = {
    "calculation": "mathematics",
    "simulation": "scientific",
    "engineering_analysis": "engineering",
    "hypothesis_investigation": "scientific",
    "literature": "research",
    "measurement": None,
    "programming": "programming",
    "review": "scientific_critic",
}
MAX_CASES = 50
MAX_DEFS = 40
_DISCOVERY_DOMAIN = {
    "energy": "physics",
    "thermal": "physics",
    "mechanics": "physics",
    "fluids": "physics",
    "electromagnetism": "physics",
    "optics": "physics",
    "propulsion": "engineering",
    "aerospace": "engineering",
    "electrical": "engineering",
    "wind": "engineering",
    "chemistry": "chemistry",
    "biology": "biology",
    "medicine": "biology",
    "materials": "materials",
    "computing": "software",
    "communication": "engineering",
    "cryogenics": "physics",
}


def _values(spec: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {p["name"]: p for p in spec.get("parameters", [])}


def _num(p: dict[str, Any]) -> float | None:
    """Parameter value in SI when its unit is known and linear; else the raw value when no
    unit is given; else None (an affine or unknown unit is not silently converted)."""
    if p.get("value") is None:
        return None
    u = p.get("unit")
    if not u:
        return float(p["value"])
    if units.is_affine(u):
        return None
    return units.to_si(float(p["value"]), u)


def cases(
    spec: dict[str, Any], names: list[str]
) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    """Nominal case plus one-at-a-time low/high cases from parameter ranges (SI values).

    Returns (cases, missing names, notes)."""
    ps = _values(spec)
    missing, notes, nominal = [], [], {}
    for n in names:
        p = ps.get(n)
        v = _num(p) if p else None
        if v is None:
            if p and p.get("unit") and units.is_affine(p["unit"]) and p.get("value") is not None:
                notes.append(f"{n} is in {p['unit']}; give it in K for computation")
            missing.append(n)
            continue
        nominal[n] = v
    if missing:
        return [], missing, notes
    out = [{"id": "nominal", "values": dict(nominal)}]
    for n in names:
        p = ps[n]
        if not p.get("range"):
            continue
        scale = units.to_si(1.0, p.get("unit")) if p.get("unit") else 1.0
        if scale is None:
            continue
        for tag, bound in (("low", p["range"][0]), ("high", p["range"][1])):
            if len(out) >= MAX_CASES:
                break
            out.append({"id": f"{n}_{tag}", "values": {**nominal, n: float(bound) * scale}})
    notes.append("values converted to SI base units; ranges varied one at a time")
    return out, [], notes


def _target_for(spec: dict[str, Any], name: str) -> tuple[str, dict[str, Any]] | None:
    for g in ("requirements", "constraints"):
        for r in spec.get(g, []):
            t = r.get("target")
            if t and t["quantity"] == name:
                return r["id"], t
    return None


def _step(
    method: str, tool: str | None, args: dict[str, Any] | None, available: set[str], **kw: Any
) -> dict[str, Any]:
    missing = kw.pop("missing_inputs", [])
    executable = tool is not None and tool in available and not missing
    reason = kw.pop("reason", None)
    if tool is not None and tool not in available:
        reason = f"{tool} is not available here (it may need the scientific extra)"
    elif missing:
        reason = "missing inputs (unknown; not assumed): " + ", ".join(missing)
    return {
        "method": method,
        "tool": tool,
        "args": args,
        "agent": AGENT.get(method),
        "computational": tool is not None,
        "executable": executable,
        "reason": reason,
        "missing_inputs": missing,
        **kw,
    }


def model_steps(
    spec: dict[str, Any], model: dict[str, Any], arch: str, available: set[str]
) -> list[dict[str, Any]]:
    steps = []
    defs = model.get("definitions") or []
    if defs:
        defined = {d["name"] for d in defs}
        inputs = sorted({n for d in defs for n in prm.names_in(d["expression"])} - defined)
        cs, missing, notes = cases(spec, inputs)
        outputs = model.get("outputs") or [d["name"] for d in defs]
        checks = {o: _target_for(spec, o) for o in outputs}
        steps.append(
            _step(
                "calculation",
                EVALUATE,
                {
                    "definitions": [
                        {"name": d["name"], "expression": d["expression"]} for d in defs
                    ][:MAX_DEFS],
                    "cases": cs,
                }
                if cs
                else None,
                available,
                missing_inputs=missing,
                role="evaluate",
                architecture=arch,
                model=model["id"],
                purpose=f"evaluate {model['name']} at nominal and range-bound inputs",
                inputs=inputs,
                outputs=outputs,
                notes=notes,
                target_checks={o: {"ref": c[0], "target": c[1]} for o, c in checks.items() if c},
                rule="for each output with a target: 'meets' when every case satisfies it, "
                "'fails' when none does, 'depends_on_inputs' otherwise (SI values compared)",
            )
        )
    dyn = model.get("dynamics")
    if dyn:
        ps = _values(spec)
        names = sorted(
            {n for e in dyn["equations"].values() for n in prm.names_in(e)}
            - {s["name"] for s in dyn["states"]}
            - {dyn["independent_variable"]}
        )
        initial_names = [s["initial"] for s in dyn["states"] if isinstance(s["initial"], str)]
        params, missing = [], []
        for n in dict.fromkeys(names + initial_names):
            v = _num(ps[n]) if n in ps else None
            if v is None:
                missing.append(n)
            else:
                params.append({"name": n, "value": v})
        pv = {p["name"]: p["value"] for p in params}
        states = []
        for s in dyn["states"]:
            ini = s["initial"]
            states.append(
                {"name": s["name"], "initial": pv.get(ini, 0.0) if isinstance(ini, str) else ini}
            )
        t0, t1 = dyn["horizon"]
        args = {
            "name": f"{model['id']} {model['name']}"[:80],
            "independent_variable": dyn["independent_variable"],
            "states": states,
            "equations": dict(dyn["equations"]),
            "parameters": [p for p in params if p["name"] in names],
            "t_span": [t0, t1],
            "t_eval": [t0 + (t1 - t0) * k / 20 for k in range(21)],
        }
        steps.append(
            _step(
                "simulation",
                SIMULATE,
                None if missing else args,
                available,
                missing_inputs=missing,
                role="simulate",
                architecture=arch,
                model=model["id"],
                purpose=f"simulate {model['name']} over {dyn['independent_variable']} in "
                f"[{t0:g}, {t1:g}]",
                outputs=[s["name"] for s in dyn["states"]],
                target_checks={
                    s["name"]: {"ref": c[0], "target": c[1]}
                    for s in dyn["states"]
                    if (c := _target_for(spec, s["name"]))
                },
                rule="a converged run is numerical evidence about the model, not about the "
                "device; targets are checked on the final state",
            )
        )
    return steps


def discovery_spec(spec: dict[str, Any], assessment: dict[str, Any] | None) -> dict[str, Any]:
    """A Discovery project for the open scientific questions of the concept."""
    doms = [_DISCOVERY_DOMAIN.get(d) for d in spec.get("domains", [])]
    domain = next((d for d in doms if d), "engineering")
    qs: list[dict[str, Any]] = []
    for g in (assessment or {}).get("gaps", [])[:30]:
        qs.append({"id": f"Q{len(qs) + 1}", "text": g["text"][:1000]})
    if not qs:
        qs = [{"id": "Q1", "text": f"Which mechanisms could deliver: {spec['title'][:900]}?"}]
    return {
        "objective": f"Investigate the scientific basis of the concept: {spec['title']}"[:4000],
        "domain": domain,
        "context": spec["original_idea"][:4000],
        "language": spec.get("language", "en"),
        "open_questions": qs,
        "constraints": [c["text"][:1000] for c in spec.get("constraints", [])][:30],
        "desired_outcomes": [o["text"][:1000] for o in spec.get("desired_outcomes", [])][:20],
        "limitations": ["created from a concept investigation; no evidence imported"],
    }


def plan(
    spec: dict[str, Any],
    archs: list[dict[str, Any]],
    available: set[str],
    assessment: dict[str, Any] | None = None,
    *,
    discovery: bool = False,
) -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = []
    models = spec.get("models", [])
    for a in archs:
        for m in models:
            if m.get("architecture") in (None, a["id"]):
                steps += model_steps(spec, m, a["id"], available)
        if a.get("engineering_problem"):
            steps.append(
                _step(
                    "engineering_analysis",
                    ENGINEERING,
                    {"problem": a["engineering_problem"]},
                    available,
                    role="engineer",
                    architecture=a["id"],
                    purpose=f"engineering analysis of {a['name']} (requirements, constraints, "
                    "candidates) by the engineering engine",
                    rule="the engine's own verdict is recorded; it does not establish experimental "
                    "feasibility",
                )
            )
        unknown = [p["name"] for p in a.get("parameters", []) if p["status"] != "known"]
        if unknown:
            steps.append(
                _step(
                    "measurement",
                    None,
                    None,
                    available,
                    role="evidence_request",
                    architecture=a["id"],
                    purpose=f"obtain values for {', '.join(unknown[:8])}",
                    reason="unknown parameters are obtained by measurement, datasheets or cited "
                    "sources (by people; never run here)",
                    missing_inputs=[],
                )
            )
    seen: set[str] = set()
    for t in (assessment or {}).get("technologies", []):
        for c in t["candidates"][:2]:
            if c["evidence"] or c["name"] in seen:
                continue
            seen.add(c["name"])
            steps.append(
                _step(
                    "literature",
                    None,
                    None,
                    available,
                    role="evidence_request",
                    purpose=f"evidence that {c['name']} can provide '{t['text'][:120]}' at the "
                    "stated targets",
                    reason="a research run is proposed, not started: it reads external sources "
                    "and the user starts it",
                    proposed_tool=RESEARCH,
                    proposed_args={
                        "question": f"What performance has {c['name']} demonstrated "
                        f"for: {t['text'][:300]}?"
                    },
                )
            )
    if (assessment or {}).get("conflicts"):
        steps.append(
            _step(
                "review",
                None,
                None,
                available,
                role="evidence_request",
                purpose="scientific critique of the conflict findings and reframes",
                reason="proposed for the Scientific Critic agent",
            )
        )
    if discovery:
        steps.append(
            _step(
                "hypothesis_investigation",
                DISCOVERY,
                {"spec": discovery_spec(spec, assessment)},
                available,
                role="discover",
                purpose="open a Discovery project for the concept's scientific questions",
                rule="the discovery project records gaps and hypotheses; it decides nothing about "
                "feasibility",
            )
        )
    for i, s in enumerate(steps):
        s["id"] = f"S{i + 1}"
    return steps


def _ok(value: float, t: dict[str, Any]) -> bool | None:
    lo = units.to_si(t["value"], t.get("unit")) if t.get("unit") else t["value"]
    if lo is None:
        return None
    lo = float(lo)
    op = t["operator"]
    if op == ">=":
        return value >= lo
    if op == ">":
        return value > lo
    if op == "<=":
        return value <= lo
    if op == "<":
        return value < lo
    if op == "==":
        return abs(value - lo) <= 1e-9 * max(1.0, abs(lo))
    hi = units.to_si(t["upper"], t.get("unit")) if t.get("unit") else t["upper"]
    return None if hi is None else lo <= value <= hi


def interpret(step: dict[str, Any], rec: dict[str, Any]) -> dict[str, Any]:
    """Read a tool record by the step's fixed rule."""
    out = rec.get("output") or {}
    base = {
        "step": step["id"],
        "method": step["method"],
        "tool": step["tool"],
        "architecture": step.get("architecture"),
        "model": step.get("model"),
        "execution_id": rec.get("execution_id"),
        "computation_id": out.get("computation_id") or out.get("analysis_id"),
        "tool_status": rec.get("status"),
        "verification_status": (out.get("verification") or {}).get("status")
        or out.get("verification_status"),
        "source": "computation",
    }
    if rec.get("status") != "completed":
        err = rec.get("error") or {}
        return {
            **base,
            "outcome": "failed",
            "basis": f"the tool call ended {rec.get('status')}: {err.get('code', '')} "
            f"{str(err.get('message', ''))[:200]}".strip(),
        }
    try:
        if step["method"] == "calculation":
            result = out.get("result") or {}
            by_case = {c["id"]: c.get("values") or {} for c in result.get("cases", [])}
            checks = {}
            for o, tc in (step.get("target_checks") or {}).items():
                vals = [v.get(o) for v in by_case.values()]
                okv = [_ok(float(v), tc["target"]) for v in vals if isinstance(v, int | float)]
                verdict = (
                    "meets"
                    if okv and all(okv)
                    else "fails"
                    if okv and not any(okv)
                    else "depends_on_inputs"
                    if okv
                    else "not_computed"
                )
                checks[o] = {
                    "ref": tc["ref"],
                    "verdict": verdict,
                    "values": [v for v in vals if isinstance(v, int | float)][:50],
                }
            outputs = {
                o: {cid: v.get(o) for cid, v in by_case.items()} for o in step.get("outputs", [])
            }
            return {
                **base,
                "outcome": "computed",
                "outputs": outputs,
                "target_checks": checks,
                "basis": f"{len(by_case)} case(s) evaluated",
            }
        if step["method"] == "simulation":
            result = out.get("result") or {}
            states = result.get("states") or {}
            final = {k: (v[-1] if v else None) for k, v in states.items()}
            checks = {}
            for o, tc in (step.get("target_checks") or {}).items():
                v = final.get(o)
                ok1 = _ok(float(v), tc["target"]) if isinstance(v, int | float) else None
                checks[o] = {
                    "ref": tc["ref"],
                    "verdict": "meets" if ok1 else "fails" if ok1 is False else "not_computed",
                    "final": v,
                }
            return {
                **base,
                "outcome": "simulated",
                "final_state": final,
                "convergence": out.get("convergence", ""),
                "target_checks": checks,
                "basis": "the ODE solver completed; this is evidence about the model only",
            }
        if step["method"] == "engineering_analysis":
            return {
                **base,
                "outcome": "analysed",
                "overall": out.get("overall"),
                "feasibility": out.get("feasibility"),
                "missing": out.get("missing", []),
                "conclusions": (out.get("conclusions") or [])[:10],
                "basis": f"engineering engine verdict: {out.get('overall')}",
            }
        if step["method"] == "hypothesis_investigation":
            return {
                **base,
                "outcome": "opened",
                "discovery_id": out.get("discovery_id"),
                "basis": "discovery project created",
            }
    except (KeyError, TypeError, ValueError) as exc:
        return {**base, "outcome": "inconclusive", "basis": f"result not interpretable: {exc}"}
    return {**base, "outcome": "inconclusive", "basis": "no interpretation rule"}
