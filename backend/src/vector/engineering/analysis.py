"""The engineering analysis workflow (``engineering.analysis.v0``).

Twelve recorded stages:

1. understanding        - domain, template, what is asked
2. requirements         - specified and extracted requirements, normalised, with coverage
3. information          - known values, missing information (never filled in), assumptions
4. constraints          - every condition to check (constraints, acceptance criteria,
                          requirement criteria, design-variable bounds)
5. models               - the resolved model: definitions, dynamics, metrics, what it produces
6. candidates           - supplied and generated (bounds-grid samples) candidate designs
7. evaluation plan      - which calculations and simulations are needed for which candidate
8. calculations         - one ``science.evaluate_model`` tool call for all candidates
9. simulations          - one ``science.simulate_ode`` tool call per candidate with dynamics
10. comparison          - conditions evaluated, Pareto set, trade-offs, justified selection
11. verification        - engineering checks (``vector.engineering.verify``)
12. assessment          - per-candidate status, supported conclusions, uncertainties,
                          limitations, next steps; feasibility is never claimed

The engine never computes: calculations and simulations are tool calls made through the
``submit`` callable, which the caller wires to the tool service (so Guardian decides each
call). Every value in the result names its basis (supplied, calculated, simulated) and, when
computed, the computation id, tool execution id and verification status.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from itertools import product
from typing import Any

from vector.engineering import FEASIBILITY
from vector.engineering import verify as checks
from vector.engineering.compare import compare
from vector.engineering.constraints import collect, evaluate
from vector.engineering.model import ResolvedModel, known_values, resolve
from vector.engineering.requirements import normalize
from vector.engineering.spec import MAX_CANDIDATES, Candidate, EngineeringProblem

RECORD = "engineering.analysis.v0"
EVALUATE = "science.evaluate_model"
SIMULATE = "science.simulate_ode"
# (tool_id, arguments) -> {"execution_id", "status", "output", "error"}
Submit = Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]


def digest(problem: EngineeringProblem) -> str:
    body = json.dumps(problem.model_dump(mode="json"), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(body.encode()).hexdigest()


def _fmt(v: float | None) -> str:
    return "n/a" if v is None else f"{v:.6g}"


# ---- candidates ---------------------------------------------------------------------------------


def candidates(p: EngineeringProblem) -> tuple[list[Candidate], list[str]]:
    notes: list[str] = []
    out = list(p.candidates)
    g = p.generation
    if g is not None:
        dvs = p.design_variables
        unbounded = [d.name for d in dvs if d.lower is None or d.upper is None]
        if not dvs:
            notes.append("candidate generation needs design variables; none are declared")
        elif unbounded:
            notes.append(
                f"no candidates generated: {', '.join(unbounded)} lack lower and upper bounds"
            )
        else:
            axes = []
            for d in dvs:
                lo, hi = float(d.lower), float(d.upper)  # type: ignore[arg-type]
                axes.append([lo, hi] if g.levels == 2 else [lo, (lo + hi) / 2, hi])
            grid = list(product(*axes))
            room = min(g.max_candidates, MAX_CANDIDATES - len(out))
            if len(grid) > room:
                step = (len(grid) - 1) / max(room - 1, 1)
                grid = [grid[round(i * step)] for i in range(room)] if room > 0 else []
                notes.append(f"the {g.levels}-level grid was thinned to {len(grid)} points")
            have = {tuple(c.values.get(d.name) for d in dvs) for c in out}
            n = 0
            for pt in grid:
                if pt in have:
                    continue
                n += 1
                vals = {d.name: v for d, v in zip(dvs, pt, strict=True)}
                label = ", ".join(f"{k}={v:g}" for k, v in vals.items())
                out.append(
                    Candidate(
                        id=f"G{n}",
                        name=f"generated: {label}"[:80],
                        values=vals,
                        description="bounds-grid sample point (not an optimised design)",
                        origin="generated",
                    )
                )
    if not out:
        out = [
            Candidate(
                id="baseline",
                name="the specified configuration",
                description="no candidates were given; the parameters as stated",
            )
        ]
        notes.append("no candidates were given or generated: the stated configuration is analysed")
    return out, notes


# ---- the engine ---------------------------------------------------------------------------------


class EngineeringEngine:
    def __init__(self, clock: Callable[[], datetime] | None = None) -> None:
        self._clock = clock or (lambda: datetime.now(UTC))

    async def analyze(
        self, problem: EngineeringProblem, *, analysis_id: str, submit: Submit
    ) -> dict[str, Any]:
        t_start = time.monotonic()
        p = problem
        stages: list[dict[str, Any]] = []

        def stage(name: str, status: str, summary: str) -> None:
            stages.append(
                {
                    "number": len(stages) + 1,
                    "stage": name,
                    "status": status,
                    "summary": summary[:400],
                }
            )

        m = resolve(p)
        t = m.template
        # 1 understanding
        understanding = {
            "name": p.name,
            "domain": p.domain,
            "statement": p.statement,
            "template": t.name if t else None,
            "template_description": t.description if t else None,
            "objectives": [o.model_dump(mode="json") for o in p.objectives],
            "required_outputs": list(p.required_outputs),
            "verification_methods": list(p.verification_methods),
        }
        stage(
            "understanding",
            "completed",
            f"{p.domain} problem"
            + (f" using the {t.name} model" if t else "")
            + f"; {len(p.objectives)} objective(s), {len(p.required_outputs)} required output(s)",
        )
        # 5 (needed early) producible quantities
        producible = set(m.quantities)
        # 4 constraints (collected before requirements so coverage can link them)
        conds = collect(p)
        # 2 requirements
        reqs, extra = normalize(p, conds, producible)
        conds = [*conds, *extra]
        uncovered = [r["id"] for r in reqs if r["coverage"] != "verifiable"]
        stage(
            "requirements",
            "completed",
            f"{len(reqs)} requirement(s) ({sum(r['origin'] == 'extracted' for r in reqs)} "
            f"extracted from the statement); {len(uncovered)} not verifiable as stated",
        )
        # 3 information
        cands, cand_notes = candidates(p)
        # an optional input is missing only when a quantity it feeds is needed (by an
        # objective, a condition or a required output); otherwise it is listed as not supplied
        needed = (
            {o.quantity for o in p.objectives}
            | {cd.condition.quantity for cd in conds}
            | set(p.required_outputs)
        )
        if any(mt.name in needed for mt in m.metrics):  # metrics need the whole dynamics
            needed |= {u for u in m.uses if u.endswith(")") or "/d" in u}
        queue = list(needed)
        while queue:  # everything a needed quantity depends on, transitively
            for sym in m.uses.get(queue.pop(), []):
                if sym not in needed:
                    needed.add(sym)
                    queue.append(sym)
        missing: list[dict[str, Any]] = []
        optional: list[dict[str, Any]] = []
        for x in m.missing:
            item = {
                "name": x.name,
                "reason": x.reason,
                "needed_by": x.needed_by,
                "unit": x.unit,
                "description": x.description,
            }
            if x.reason == "optional_template_input" and not needed & set(x.needed_by):
                optional.append(item)
            else:
                missing.append(item)
        for o in p.objectives:
            if o.quantity not in producible:
                missing.append(
                    {
                        "name": o.quantity,
                        "reason": "objective_not_produced",
                        "needed_by": [o.id],
                        "unit": None,
                        "description": "",
                    }
                )
        for q in p.required_outputs:
            if q not in producible:
                missing.append(
                    {
                        "name": q,
                        "reason": "required_output_not_produced",
                        "needed_by": ["required_outputs"],
                        "unit": None,
                        "description": "",
                    }
                )
        for cd in conds:
            if cd.condition.quantity not in producible:
                missing.append(
                    {
                        "name": cd.condition.quantity,
                        "reason": "condition_not_produced",
                        "needed_by": [cd.id],
                        "unit": cd.condition.unit,
                        "description": "",
                    }
                )
        undeclared_dv = [
            (c.id, d.name) for c in cands for d in p.design_variables if d.name not in c.values
        ]
        for cid, name in undeclared_dv:
            missing.append(
                {
                    "name": name,
                    "reason": "no_candidate_value",
                    "needed_by": [cid],
                    "unit": None,
                    "description": f"candidate {cid} gives no value",
                }
            )
        horizon_needed = m.dynamics is not None and p.model.horizon is None
        if horizon_needed:
            missing.append(
                {
                    "name": "model.horizon",
                    "reason": "no_value",
                    "needed_by": ["simulation"],
                    "unit": None,
                    "description": "the simulated time span [t0, t1]",
                }
            )
        known = [
            {
                "name": prm.name,
                "value": prm.value,
                "unit": prm.unit,
                "source": prm.source,
                "assumption": prm.assumption,
            }
            for prm in p.parameters
            if prm.value is not None
        ]
        assumptions = [
            {
                "id": a.id,
                "text": a.text,
                "category": a.category,
                "validity": a.validity.text() if a.validity else None,
                "origin": "template"
                if t and any(a.id == x.id for x in t.assumptions)
                else "specified",
            }
            for a in m.assumptions
        ]
        stage(
            "information",
            "completed" if not missing else "incomplete",
            f"{len(known)} known parameter value(s); {len(missing)} missing item(s); "
            f"{len(assumptions)} explicit assumption(s)",
        )
        stage("constraints", "completed", f"{len(conds)} condition(s) to check")
        model_view = {
            "template": t.name if t else None,
            "definitions": [
                {
                    "name": d.name,
                    "expression": d.expression,
                    "unit": d.unit,
                    "description": d.description,
                    "origin": m.quantities[d.name].origin,
                }
                for d in m.definitions
            ],
            "dynamics": None
            if m.dynamics is None
            else {
                "independent_variable": m.dynamics.independent_variable,
                "states": [s.model_dump(mode="json") for s in m.dynamics.states],
                "equations": dict(m.dynamics.equations),
                "horizon": list(p.model.horizon) if p.model.horizon else None,
                "solver": p.model.solver,
                "rtol": p.model.rtol,
                "atol": p.model.atol,
            },
            "metrics": [x.model_dump(mode="json") for x in m.metrics],
            "notes": m.notes,
            "limitations": m.limitations,
            "quantities": {
                k: {"kind": q.kind, "unit": q.unit, "origin": q.origin}
                for k, q in m.quantities.items()
            },
        }
        stage(
            "models",
            "completed",
            f"{len(m.definitions)} definition(s)"
            + (f", {len(m.dynamics.states)} state(s) of dynamics" if m.dynamics else "")
            + f", {len(m.metrics)} metric(s)",
        )
        stage(
            "candidates",
            "completed",
            f"{len(cands)} candidate(s): {sum(c.origin == 'supplied' for c in cands)} supplied, "
            f"{sum(c.origin == 'generated' for c in cands)} generated",
        )
        # 7 plan
        plan: dict[str, Any] = {
            "calculations": EVALUATE if m.definitions else None,
            "simulations": [c.id for c in cands]
            if m.dynamics is not None and not horizon_needed
            else [],
        }
        stage(
            "evaluation_plan",
            "completed",
            ("1 calculation call for all candidates" if m.definitions else "no calculations")
            + f"; {len(plan['simulations'])} simulation call(s)",
        )
        # values: supplied first
        results: dict[str, dict[str, dict[str, Any]]] = {}
        for c in cands:
            r: dict[str, dict[str, Any]] = {}
            for k, kv in known_values(p, c).items():
                r[k] = {"value": kv, "unit": m.unit(k), "basis": "supplied"}
            results[c.id] = r
        computations: list[dict[str, Any]] = []
        # 8 calculations
        if m.definitions:
            await self._calculate(p, m, cands, results, computations, submit)
            calc = computations[-1]
            stage(
                "calculations",
                "completed" if calc["status"] == "completed" else "failed",
                f"{EVALUATE}: {calc['status']}"
                + (
                    f", {calc.get('verification_status')}"
                    if calc.get("verification_status")
                    else ""
                )
                + (f" ({calc['error']['code']})" if calc.get("error") else ""),
            )
        else:
            stage("calculations", "not_applicable", "the model has no algebraic definitions")
        # 9 simulations
        if plan["simulations"]:
            sims = await self._simulate(p, m, cands, results, computations, submit)
            ok = sum(1 for s in sims if s["status"] == "completed")
            stage(
                "simulations",
                "completed" if ok == len(sims) else ("partial" if ok else "failed"),
                f"{ok} of {len(sims)} simulation(s) completed",
            )
        else:
            stage(
                "simulations",
                "not_applicable" if m.dynamics is None else "skipped",
                "the model has no dynamics"
                if m.dynamics is None
                else "no simulation horizon (model.horizon) was given",
            )
        # 10 comparison: evaluate conditions, assumptions, cross-checks
        evaluation: dict[str, dict[str, Any]] = {}
        assumption_checks: dict[str, dict[str, Any]] = {}
        eligibility: dict[str, str] = {}
        for c in cands:
            ev: dict[str, Any] = {}
            for cond in conds:
                v = (results[c.id].get(cond.condition.quantity) or {}).get("value")
                ev[cond.id] = {
                    **evaluate(cond.condition, v, m.unit(cond.condition.quantity)),
                    "hard": cond.hard,
                    "source": cond.source,
                }
            evaluation[c.id] = ev
            ac: dict[str, Any] = {}
            for a in m.assumptions:
                if a.validity is None:
                    ac[a.id] = {"status": "unchecked", "detail": "stated; no validity condition"}
                else:
                    v = (results[c.id].get(a.validity.quantity) or {}).get("value")
                    ac[a.id] = evaluate(a.validity, v, m.unit(a.validity.quantity))
            assumption_checks[c.id] = ac
            hard = [e for e in ev.values() if e["hard"]]
            if any(e["status"] == "violated" for e in hard):
                eligibility[c.id] = "violates_hard_condition"
            elif any(e["status"] in ("unknown", "unit_mismatch") for e in hard):
                eligibility[c.id] = "unknown_conditions"
            elif any(e["status"] == "violated" for e in ac.values()):
                eligibility[c.id] = "assumption_violated"
            else:
                eligibility[c.id] = "eligible"
        cross = self._cross_checks(p, m, cands, results)
        flat = {c.id: {k: v.get("value") for k, v in results[c.id].items()} for c in cands}
        comparison = compare(
            [o.model_dump(mode="json") for o in p.objectives],
            [c.id for c in cands],
            flat,
            eligibility,
            units={k: q.unit for k, q in m.quantities.items()},
            currencies={c.id: c.cost.currency for c in cands if c.cost is not None},
        )
        comparison["eligibility"] = eligibility
        stage(
            "comparison",
            "completed",
            f"{len(comparison['eligible'])} eligible candidate(s); Pareto set "
            f"{comparison['pareto'] or 'empty'}; selection: {comparison['selection']['status']}",
        )
        record: dict[str, Any] = {
            "schema": RECORD,
            "id": analysis_id,
            "name": p.name,
            "domain": p.domain,
            "problem_digest": digest(p),
            "problem": p.model_dump(mode="json"),
            "understanding": understanding,
            "requirements": reqs,
            "information": {
                "known": known,
                "missing": missing,
                "optional_not_supplied": optional,
                "assumptions": assumptions,
            },
            "conditions": [
                {
                    "id": cd.id,
                    "source": cd.source,
                    "condition": cd.condition.text(),
                    "quantity": cd.condition.quantity,
                    "hard": cd.hard,
                    "requirement": cd.requirement,
                    "description": cd.description,
                }
                for cd in conds
            ],
            "model": model_view,
            "candidates": [{**c.model_dump(mode="json")} for c in cands],
            "candidate_notes": cand_notes,
            "plan": plan,
            "computations": computations,
            "results": results,
            "evaluation": evaluation,
            "assumption_checks": assumption_checks,
            "cross_checks": cross,
            "comparison": comparison,
            "feasibility": {
                "status": "engineering_feasibility_not_established",
                "statement": FEASIBILITY,
            },
        }
        record["assessment"] = self._assess(record)
        record["uncertainties"] = checks.uncertainties(record)
        record["limitations"] = [
            *m.limitations,
            "units are labels: they are compared as written and never converted automatically",
            "generated candidates are grid samples within the bounds, not optimised designs",
            "conditions are checked at the computed values only; no tolerance or uncertainty "
            "propagation is performed",
            FEASIBILITY,
        ]
        record["verification"] = checks.verify(record)
        stage(
            "verification",
            "completed",
            f"{record['verification']['status']}: "
            + ", ".join(f"{c['check']}={c['outcome']}" for c in record["verification"]["checks"]),
        )
        record["epistemic"] = checks.epistemic(record)
        record["next_steps"] = checks.next_steps(record)
        stage(
            "assessment",
            "completed",
            f"overall: {record['assessment']['overall']}; feasibility not established",
        )
        record["stages"] = stages
        all_failed = bool(computations) and all(c["status"] != "completed" for c in computations)
        record["status"] = (
            "failed"
            if all_failed
            else "incomplete"
            if missing or record["assessment"]["overall"] == "incomplete"
            else "completed"
        )
        record["duration_ms"] = int((time.monotonic() - t_start) * 1000)
        record["created_at"] = self._clock().isoformat()
        return record

    # ---- calculations -------------------------------------------------------------------

    async def _calculate(
        self,
        p: EngineeringProblem,
        m: ResolvedModel,
        cands: list[Candidate],
        results: dict[str, dict[str, dict[str, Any]]],
        computations: list[dict[str, Any]],
        submit: Submit,
    ) -> None:
        needed = {s for d in m.definitions for s in m.uses.get(d.name, [])}
        cases = [
            {
                "id": c.id,
                "values": {k: v for k, v in known_values(p, c).items() if k in needed},
            }
            for c in cands
        ]
        args = {
            "definitions": [{"name": d.name, "expression": d.expression} for d in m.definitions],
            "cases": cases,
        }
        out = await submit(EVALUATE, args)
        entry = self._entry("calculation", EVALUATE, [c.id for c in cands], out)
        computations.append(entry)
        if out.get("status") != "completed":
            for c in cands:
                for d in m.definitions:
                    results[c.id].setdefault(
                        d.name,
                        {
                            "value": None,
                            "unit": d.unit,
                            "basis": "calculated",
                            "error": f"calculation {out.get('status')}: "
                            + str((out.get("error") or {}).get("code", "")),
                            "execution_id": out.get("execution_id"),
                        },
                    )
            return
        res = (out.get("output") or {}).get("result") or {}
        by_case = {c["id"]: c for c in res.get("cases", [])}
        for c in cands:
            case = by_case.get(c.id, {"values": {}, "errors": {}})
            for d in m.definitions:
                v = case["values"].get(d.name)
                results[c.id][d.name] = {
                    "value": v,
                    "unit": d.unit,
                    "basis": "calculated",
                    "computation_id": entry["computation_id"],
                    "execution_id": entry["execution_id"],
                    "verification_status": entry["verification_status"] if v is not None else None,
                    **({"error": case["errors"].get(d.name)} if v is None else {}),
                }

    # ---- simulations ---------------------------------------------------------------------

    async def _simulate(
        self,
        p: EngineeringProblem,
        m: ResolvedModel,
        cands: list[Candidate],
        results: dict[str, dict[str, dict[str, Any]]],
        computations: list[dict[str, Any]],
        submit: Submit,
    ) -> list[dict[str, Any]]:
        dyn = m.dynamics
        assert dyn is not None and p.model.horizon is not None
        states = {s.name for s in dyn.states}
        symbols = sorted(
            {
                s
                for k, v in m.uses.items()
                if (k.startswith("d") and "/d" in k) or k.endswith("0)")
                for s in v
            }
            - states
        )
        out_entries: list[dict[str, Any]] = []
        for c in cands:
            vals = {k: e.get("value") for k, e in results[c.id].items()}
            absent = [s for s in symbols if vals.get(s) is None]
            if absent:
                entry = {
                    "kind": "simulation",
                    "tool_id": SIMULATE,
                    "candidates": [c.id],
                    "status": "not_run",
                    "error": {
                        "code": "missing_inputs",
                        "message": f"no value for {', '.join(absent)}",
                    },
                    "computation_id": None,
                    "execution_id": None,
                    "verification_status": None,
                }
                computations.append(entry)
                out_entries.append(entry)
                for mt in m.metrics:
                    results[c.id][mt.name] = {
                        "value": None,
                        "unit": mt.unit,
                        "basis": "simulated",
                        "error": f"not simulated: no value for {', '.join(absent)}",
                    }
                continue
            initial = [
                {
                    "name": s.name,
                    "initial": s.initial if isinstance(s.initial, float | int) else vals[s.initial],
                }
                for s in dyn.states
            ]
            eq_symbols = [
                s
                for s in symbols
                if any(
                    s in m.uses.get(f"d{k}/d{dyn.independent_variable}", []) for k in dyn.equations
                )
            ]
            spec = {
                "name": f"{p.name} - {c.name}"[:80],
                "independent_variable": dyn.independent_variable,
                "states": initial,
                "equations": dict(dyn.equations),
                "parameters": [{"name": s, "value": vals[s]} for s in eq_symbols],
                "t_span": list(p.model.horizon),
                "solver": p.model.solver,
                "rtol": p.model.rtol,
                "atol": p.model.atol,
                "output_points": p.model.output_points,
                "metadata": {"engineering_candidate": c.id},
            }
            out = await submit(SIMULATE, spec)
            entry = self._entry("simulation", SIMULATE, [c.id], out)
            computations.append(entry)
            out_entries.append(entry)
            res = (out.get("output") or {}).get("result") or {}
            for mt in m.metrics:
                v: float | None = None
                if out.get("status") == "completed":
                    rng = (res.get("range") or {}).get(mt.state) or {}
                    if mt.statistic == "final":
                        v = (res.get("final") or {}).get(mt.state)
                    elif mt.statistic == "min":
                        v = rng.get("min")
                    elif mt.statistic == "max":
                        v = rng.get("max")
                    elif rng:
                        v = max(abs(rng["min"]), abs(rng["max"]))
                results[c.id][mt.name] = {
                    "value": v,
                    "unit": mt.unit,
                    "basis": "simulated",
                    "statistic": f"{mt.statistic}({mt.state})",
                    "computation_id": entry["computation_id"],
                    "execution_id": entry["execution_id"],
                    "verification_status": entry["verification_status"] if v is not None else None,
                    **(
                        {
                            "error": f"simulation {out.get('status')}: "
                            + str((out.get("error") or {}).get("code", ""))
                        }
                        if v is None
                        else {}
                    ),
                }
        return out_entries

    @staticmethod
    def _entry(kind: str, tool_id: str, cids: list[str], out: dict[str, Any]) -> dict[str, Any]:
        o = out.get("output") or {}
        err = out.get("error") or None
        return {
            "kind": kind,
            "tool_id": tool_id,
            "candidates": cids,
            "status": out.get("status"),
            "execution_id": out.get("execution_id"),
            "approval_id": out.get("approval_id"),
            "computation_id": o.get("computation_id") or (err or {}).get("computation_id"),
            "verification_status": (o.get("verification") or {}).get("status"),
            "verification_summary": (o.get("verification") or {}).get("summary"),
            "warnings": list(o.get("warnings") or [])[:10],
            "error": err,
        }

    # ---- cross-checks -------------------------------------------------------------------

    @staticmethod
    def _cross_checks(
        p: EngineeringProblem,
        m: ResolvedModel,
        cands: list[Candidate],
        results: dict[str, dict[str, dict[str, Any]]],
    ) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        if not m.cross_checks or p.model.horizon is None:
            return out
        span = p.model.horizon[1] - p.model.horizon[0]
        for x in m.cross_checks:
            for c in cands:
                r = results[c.id]
                got = (r.get(x.metric) or {}).get("value")
                expected = (r.get(x.definition) or {}).get("value")
                ts = (r.get(x.timescale) or {}).get("value")
                scale = (r.get(x.scale_metric) or {}).get("value")
                item: dict[str, Any] = {
                    "candidate": c.id,
                    "check": f"{x.metric} vs {x.definition}",
                    "description": x.description,
                }
                if got is None or expected is None or ts is None:
                    item.update(outcome="not_applicable", detail="a value it needs is missing")
                elif ts <= 0 or span < x.factor * ts:
                    item.update(
                        outcome="not_applicable",
                        detail=f"the horizon {span:g} is shorter than {x.factor:g} x "
                        f"{x.timescale} ({_fmt(ts)})",
                    )
                else:
                    tol = x.rel * max(abs(expected), abs(scale or 0.0), 1e-12)
                    diff = abs(got - expected)
                    item.update(
                        outcome="passed" if diff <= tol else "failed",
                        detail=f"{x.metric} = {_fmt(got)}, {x.definition} = {_fmt(expected)}, "
                        f"difference {diff:.3e} (tolerance {tol:.3e})",
                        calculated=(r.get(x.definition) or {}).get("computation_id"),
                        simulated=(r.get(x.metric) or {}).get("computation_id"),
                    )
                out.append(item)
        return out

    # ---- assessment ---------------------------------------------------------------------

    @staticmethod
    def _assess(rec: dict[str, Any]) -> dict[str, Any]:
        per: dict[str, Any] = {}
        conclusions: list[dict[str, Any]] = []
        comp_ids = {
            c["candidates"][0] if c["kind"] == "simulation" else "*": c.get("computation_id")
            for c in rec["computations"]
        }
        for cand in rec["candidates"]:
            cid = cand["id"]
            ev = rec["evaluation"][cid]
            ac = rec["assumption_checks"][cid]
            violated = [k for k, e in ev.items() if e["status"] == "violated" and e["hard"]]
            soft = [k for k, e in ev.items() if e["status"] == "violated" and not e["hard"]]
            unknown = [k for k, e in ev.items() if e["status"] in ("unknown", "unit_mismatch")]
            bad_assumptions = [k for k, e in ac.items() if e["status"] == "violated"]
            refs = [x for x in (comp_ids.get("*"), comp_ids.get(cid)) if x]
            if violated:
                status = "violates_criteria"
            elif unknown:
                status = "incomplete"
            elif bad_assumptions:
                status = "model_assumption_violated"
            elif not ev:
                status = "no_criteria"
            else:
                status = "meets_stated_criteria_in_model"
            per[cid] = {
                "status": status,
                "violated": violated,
                "soft_violated": soft,
                "unknown": unknown,
                "assumptions_violated": bad_assumptions,
            }
            if status == "meets_stated_criteria_in_model":
                text = (
                    f"Candidate {cid} satisfies all {len(ev)} evaluated condition(s) in the stated "
                    "model."
                )
            elif status == "violates_criteria":
                details = "; ".join(ev[k]["detail"] for k in violated[:5])
                text = f"Candidate {cid} violates {', '.join(violated)} ({details})."
            elif status == "incomplete":
                text = (
                    f"Candidate {cid} cannot be assessed on {', '.join(unknown[:8])}: "
                    "values are missing."
                )
            elif status == "model_assumption_violated":
                text = (
                    f"Candidate {cid} meets the conditions, but model assumption(s) "
                    f"{', '.join(bad_assumptions)} do not hold, so the model does not apply."
                )
            else:
                text = f"Candidate {cid} has no condition to evaluate."
            conclusions.append(
                {
                    "statement": text,
                    "kind": "candidate_assessment",
                    "candidate": cid,
                    "support": [
                        *(
                            {"kind": "condition", "id": k}
                            for k in (violated or unknown or list(ev))
                        ),
                        *({"kind": "assumption", "id": k} for k in bad_assumptions),
                        *({"kind": "computation", "id": r} for r in refs),
                    ],
                }
            )
        sel = rec["comparison"]["selection"]
        conclusions.append(
            {
                "statement": (
                    f"Selected {sel['candidate']}: {sel['reason']}."
                    if sel["status"] == "selected"
                    else f"{sel.get('candidate')} is the only candidate meeting the hard "
                    "conditions."
                    if sel["status"] == "sole_eligible"
                    else f"No candidate is selected: {sel['reason']}."
                ),
                "kind": "selection",
                "candidate": sel.get("candidate"),
                "support": [{"kind": "comparison", "id": "selection"}],
            }
        )
        statuses = [v["status"] for v in per.values()]
        overall = (
            "incomplete"
            if rec["information"]["missing"] or "incomplete" in statuses
            else "criteria_met_by_some_candidates"
            if "meets_stated_criteria_in_model" in statuses
            else "no_candidate_meets_criteria"
        )
        return {
            "candidates": per,
            "overall": overall,
            "conclusions": conclusions,
            "feasibility": "engineering_feasibility_not_established",
        }
