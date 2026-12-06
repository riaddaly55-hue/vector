"""Design verification record (``design.verification.v0``).

Five levels are recorded separately and never merged:

* ``structurally_valid``: the specification is complete and consistent as a structure
  (components in subsystems, interfaces between known components, equations defined and
  acyclic, constraints on defined quantities with compatible units);
* ``mathematically_evaluated``: the equations were evaluated for at least one configuration
  through ``science.evaluate_model``;
* ``numerically_verified``: the computation engine's own verification (an independent
  re-evaluation) passed for every calculation; a simulation's solver verification is listed
  separately;
* ``engineering_constraints_satisfied``: at least one configuration satisfies every hard
  constraint *in the model* (with every constraint known);
* ``experimentally_demonstrated``: never set by computation. No measurement of a built device
  exists in this engine; it stays ``not_demonstrated``.

Manufacturing readiness is not assessed: a model that passes says nothing about tolerances,
materials, processes, safety certification or cost of production.
"""

from __future__ import annotations

from typing import Any

VERIFIED = ("numerically_verified", "symbolically_verified")


def record(state: dict[str, Any]) -> dict[str, Any]:
    spec = state["spec"]
    checks = state.get("checks") or {}
    structure = state.get("structure") or {}
    configs = state.get("configurations") or []
    calcs = state.get("calculations") or []
    sims = state.get("simulations") or []
    evaluated = [c for c in configs if c.get("status") == "evaluated"]
    eligible = [c for c in evaluated if c.get("eligibility") == "eligible"]
    failures: list[str] = list(structure.get("problems", []))

    constraints_checked = []
    for k in spec.get("constraints", []):
        res = [r for c in evaluated for r in c.get("constraints", []) if r["id"] == k["id"]]
        counts = {
            s: sum(1 for r in res if r["status"] == s) for s in sorted({r["status"] for r in res})
        }
        unit: dict[str, Any] = next(
            (u for u in checks.get("constraint_units", []) if u["id"] == k["id"]), {}
        )
        constraints_checked.append(
            {
                "id": k["id"],
                "quantity": k["quantity"],
                "hard": k.get("hard", True),
                "requirement": k.get("requirement", ""),
                "unit_check": unit.get("status"),
                "results": counts,
            }
        )
        if unit.get("status") == "unit_unverified":
            failures.append(f"constraint {k['id']}: units unverified ({unit.get('reason', '')})")
    requirements: dict[str, dict[str, Any]] = {}
    for c in constraints_checked:
        if c["requirement"]:
            r = requirements.setdefault(c["requirement"], {"constraints": [], "results": {}})
            r["constraints"].append(c["id"])
            for s, n in c["results"].items():
                r["results"][s] = r["results"].get(s, 0) + n

    calc_status = [c.get("verification_status") for c in calcs if c.get("status") == "completed"]
    if not calc_status:
        numerical = "not_run"
    elif all(s in VERIFIED for s in calc_status):
        numerical = "verified"
    elif any(s in VERIFIED or s == "partially_verified" for s in calc_status):
        numerical = "partially_verified"
    elif any(s == "not_verified" for s in calc_status):
        numerical = "failed"
        failures.append("a calculation's independent verification failed")
    else:
        numerical = "computed_not_verified"
    for c in calcs:
        if c.get("status") != "completed":
            failures.append(f"calculation {c.get('execution_id')} ended {c.get('status')}")
    for s in sims:
        if s.get("outcome") == "failed":
            failures.append(f"simulation of {s['configuration']} failed: {s.get('basis', '')}")
    not_eval = [c for c in configs if c.get("status") == "not_evaluable"]
    if not_eval:
        failures.append(
            f"{len(not_eval)} configuration(s) not evaluable for unknown inputs: "
            + ", ".join(sorted({n for c in not_eval for n in c.get("missing_inputs", [])}))
        )
    if evaluated and not eligible:
        failures.append("no evaluated configuration satisfies every hard constraint")

    params = spec.get("parameters", [])
    option_params = [
        p for v in spec.get("variables", []) for o in v.get("options", []) for p in o["sets"]
    ]
    assumptions = [
        {
            "name": p["name"],
            "origin": p["origin"],
            "value": p.get("value"),
            "unit": p.get("unit"),
            "source": p.get("source", {}),
        }
        for p in params + option_params
        if p["origin"] in ("assumed", "estimated")
    ]
    synthetic = sorted(
        {
            p["name"]
            for p in params + option_params
            if (p.get("source") or {}).get("kind") == "synthetic"
        }
    )
    missing = [
        {
            "name": p["name"],
            "needed_for": "design inputs",
            "required_source": p.get("required_source")
            or "a measurement, datasheet or cited source",
        }
        for p in params
        if p["origin"] == "unknown"
    ]
    for c in spec.get("components", []):
        if c.get("status") == "to_be_selected":
            missing.append(
                {
                    "name": c["id"],
                    "needed_for": c["name"],
                    "required_source": "a component selection",
                }
            )

    levels = {
        "structurally_valid": "passed" if structure.get("valid") else "failed",
        "mathematically_evaluated": "passed" if evaluated else "not_run",
        "numerically_verified": numerical,
        "simulation": (
            "not_run"  # none requested, or none could run (unavailable, unknown inputs)
            if not any(s.get("outcome") == "simulated" for s in sims)
            else "completed"
            if all(s.get("outcome") == "simulated" for s in sims)
            else "partial"
        ),
        "engineering_constraints_satisfied": (
            f"satisfied_in_model_by_{len(eligible)}_configuration(s)"
            if eligible
            else "not_satisfied"
            if evaluated
            else "unknown"
        ),
        "experimentally_demonstrated": "not_demonstrated",
        "manufacturing_readiness": "not_assessed",
    }
    return {
        "schema_version": "design.verification.v0",
        "spec_version": state.get("version"),
        "levels": levels,
        "requirements_checked": requirements,
        "constraints_checked": constraints_checked,
        "equations_checked": [
            {
                "id": e["id"],
                "name": e["name"],
                "status": e["status"],
                "verified": e["verified"],
                "reason": e.get("reason", ""),
            }
            for e in checks.get("equations", [])
        ],
        "dimensional_verification": {
            "coverage": checks.get("coverage", "none"),
            "statement": checks.get("statement", "not checked"),
        },
        "calculation_refs": [c.get("execution_id") for c in calcs if c.get("execution_id")],
        "simulation_refs": [s.get("execution_id") for s in sims if s.get("execution_id")],
        "sensitivity_refs": [
            x for s in (state.get("sensitivity") or []) for x in s.get("execution_ids", [])
        ],
        "unresolved_assumptions": assumptions,
        "synthetic_values": synthetic,
        "missing_information": missing,
        "failures": failures,
        "statement": (
            "Verification of the design model only. Mathematical evaluation, numerical "
            "verification and constraint satisfaction in the model are separate results; none "
            "of them is an experimental demonstration, and the design is not assessed as ready "
            "for manufacturing."
        ),
    }
