"""Quantitative evaluation of configurations (requests and interpretation).

This module builds the arguments of existing, Guardian-checked tools and reads their records;
it computes nothing itself:

* ``science.evaluate_model``: every equation, for every evaluable configuration (one case per
  configuration, values in SI base units), in batches of at most ``MAX_CASES`` cases;
* ``science.simulate_ode``: the design's dynamics for selected configurations.

A configuration with an unknown input is *not evaluable*; it is reported with the missing
names and never computed with a substitute value. Results are labelled by their method
(``calculation`` or ``simulation``) and keep the execution id of the tool call; measured data
only ever enters as a parameter with ``measured`` origin and a source.
"""

from __future__ import annotations

from typing import Any

from vector.concepts.parameters import names_in
from vector.design import model
from vector.design.configs import check_constraint

EVALUATE = "science.evaluate_model"
SIMULATE = "science.simulate_ode"
MAX_CASES = 50
MAX_DEFS = 40
MAX_SIMULATIONS = 3
SIM_POINTS = 21


def _defs(spec: dict[str, Any], checks: dict[str, Any]) -> list[dict[str, str]]:
    eqs = {e["name"]: e for e in spec.get("equations", [])}
    order = checks.get("order") or list(eqs)
    return [{"name": n, "expression": eqs[n]["expression"]} for n in order][:MAX_DEFS]


def calculation_requests(
    spec: dict[str, Any], checks: dict[str, Any], configs: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], dict[str, list[str]]]:
    """Batches of ``science.evaluate_model`` arguments, and the configurations that cannot be
    evaluated with their missing inputs."""
    if checks.get("cycles") or not spec.get("equations"):
        return [], {}
    needed = model.inputs_of(spec)
    missing: dict[str, list[str]] = {}
    cases: list[dict[str, Any]] = []
    for c in configs:
        if c["status"] == "rejected":
            continue
        gaps = [n for n in needed if n not in c["inputs_si"]]
        if gaps:
            missing[c["id"]] = gaps
            continue
        cases.append({"id": c["id"], "values": {n: c["inputs_si"][n] for n in needed}})
    defs = _defs(spec, checks)
    batches = [
        {"definitions": defs, "cases": cases[i : i + MAX_CASES]}
        for i in range(0, len(cases), MAX_CASES)
    ]
    return batches, missing


def read_calculation(rec: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """{case id: {"values": {...}, "errors": {...}}} from a tool record."""
    if rec.get("status") != "completed":
        return {}
    result = (rec.get("output") or {}).get("result") or {}
    return {
        c["id"]: {"values": c.get("values") or {}, "errors": c.get("errors") or {}}
        for c in result.get("cases", [])
    }


def unit_value(si: float | None, unit: str | None) -> float | None:
    sc = model.scale_of(unit)
    if si is None or sc in (None, 0):
        return None
    return si / sc


def apply(
    spec: dict[str, Any],
    checks: dict[str, Any],
    configs: list[dict[str, Any]],
    calc_records: list[dict[str, Any]],
    missing: dict[str, list[str]],
) -> list[dict[str, Any]]:
    """Attach outputs, constraint checks and eligibility to every configuration."""
    by_case: dict[str, dict[str, Any]] = {}
    ref_of: dict[str, dict[str, Any]] = {}
    for rec in calc_records:
        got = read_calculation(rec)
        for cid, v in got.items():
            by_case[cid] = v
            ref_of[cid] = {
                "execution_id": rec.get("execution_id"),
                "verification_status": rec.get("verification_status"),
            }
        if rec.get("status") != "completed":
            for cid in rec.get("case_ids", []):
                ref_of[cid] = {
                    "execution_id": rec.get("execution_id"),
                    "error": rec.get("error"),
                }
    units = {e["name"]: e.get("unit") for e in spec.get("equations", [])}
    unit_status = {u["id"]: u["status"] for u in checks.get("constraint_units", [])}
    out = []
    for c in configs:
        c = {**c}
        if c["status"] == "rejected":
            c["eligibility"] = "rejected"
            out.append(c)
            continue
        if c["id"] in missing:
            c.update(
                status="not_evaluable",
                missing_inputs=missing[c["id"]],
                eligibility="unknown",
                basis="unknown input(s): " + ", ".join(missing[c["id"]]) + " (not assumed)",
            )
            out.append(c)
            continue
        res = by_case.get(c["id"])
        if res is None:
            c.update(
                status="evaluation_failed",
                eligibility="unknown",
                calculation=ref_of.get(c["id"]),
                basis="the calculation did not return this configuration",
            )
            out.append(c)
            continue
        outputs = {
            n: {
                "si": v,
                "value": unit_value(v, units.get(n)),
                "unit": units.get(n),
                "method": "calculation",
            }
            for n, v in res["values"].items()
            if isinstance(v, int | float)
        }
        quantities = dict(c["inputs_si"])
        quantities.update({n: o["si"] for n, o in outputs.items()})
        checks_out = []
        for k in spec.get("constraints", []):
            qv = quantities.get(k["quantity"])
            checks_out.append(check_constraint(k, qv, unit_status.get(k["id"], "not_checked")))
        hard = [r for r in checks_out if r["hard"]]
        if any(r["status"] == "violated" for r in hard):
            elig = "violates"
        elif (hard and all(r["status"] == "satisfied" for r in hard)) or not hard:
            elig = "eligible"
        else:
            elig = "unknown"
        c.update(
            status="evaluated",
            outputs=outputs,
            errors=res["errors"],
            constraints=checks_out,
            eligibility=elig,
            calculation=ref_of.get(c["id"]),
        )
        out.append(c)
    return out


def simulation_request(
    spec: dict[str, Any], cfg: dict[str, Any]
) -> tuple[dict[str, Any] | None, list[str]]:
    """``science.simulate_ode`` arguments for one configuration, or the missing names."""
    dyn = spec.get("dynamics")
    if not dyn:
        return None, []
    known: dict[str, float] = dict(cfg.get("inputs_si") or {})
    known.update({n: o["si"] for n, o in (cfg.get("outputs") or {}).items()})
    states = {s["name"] for s in dyn["states"]}
    names = sorted(
        {n for e in dyn["equations"].values() for n in names_in(e)}
        - states
        - {dyn["independent_variable"]}
    )
    missing = [n for n in names if n not in known]
    st = []
    for s in dyn["states"]:
        ini = s["initial"]
        if isinstance(ini, str):
            if ini not in known:
                missing.append(ini)
                continue
            st.append({"name": s["name"], "initial": known[ini]})
        else:
            sc = model.scale_of(s.get("unit")) or 1.0
            st.append({"name": s["name"], "initial": float(ini) * sc})
    if missing:
        return None, sorted(set(missing))
    tsc = model.scale_of(dyn.get("time_unit")) or 1.0
    t0, t1 = dyn["horizon"][0] * tsc, dyn["horizon"][1] * tsc
    return {
        "name": f"{cfg['id']} {dyn.get('name', 'dynamics')}"[:80],
        "independent_variable": dyn["independent_variable"],
        "states": st,
        "equations": dict(dyn["equations"]),
        "parameters": [{"name": n, "value": known[n]} for n in names],
        "t_span": [t0, t1],
        "t_eval": [t0 + (t1 - t0) * k / (SIM_POINTS - 1) for k in range(SIM_POINTS)],
    }, []


def read_simulation(cfg_id: str, rec: dict[str, Any], spec: dict[str, Any]) -> dict[str, Any]:
    base = {
        "configuration": cfg_id,
        "execution_id": rec.get("execution_id"),
        "method": "simulation",
        "tool_status": rec.get("status"),
    }
    if rec.get("status") != "completed":
        err = rec.get("error") or {}
        return {
            **base,
            "outcome": "failed",
            "basis": f"{err.get('code', rec.get('status'))}: {str(err.get('message', ''))[:200]}",
        }
    out = rec.get("output") or {}
    result = out.get("result") or {}
    series = result.get("states") or {}
    t = result.get("t") or result.get("times") or []
    final = {k: (v[-1] if v else None) for k, v in series.items()}
    minimum = {k: (min(v) if v else None) for k, v in series.items()}
    units = {s["name"]: s.get("unit") for s in spec["dynamics"]["states"]}
    return {
        **base,
        "outcome": "simulated",
        "final_state": final,
        "minimum": minimum,
        "units_si": True,
        "state_units": units,
        "points": len(t) or max((len(v) for v in series.values()), default=0),
        "verification_status": (out.get("verification") or {}).get("status"),
        "convergence": out.get("convergence", ""),
        "basis": "the ODE solver completed; evidence about the model, not about the device",
    }
