"""Feasibility and trade-off evaluation, keeping five feasibility levels apart.

- conceptual: the architecture covers the functions without a principle conflict;
- mathematical: a supplied model was evaluated and its outputs compared with the targets;
- numerical: a supplied dynamic model was simulated;
- engineering: the engineering engine analysed the architecture's engineering problem;
- experimental: cited measurements demonstrate the function within a defined scope.

A successful calculation or a converged simulation never makes a candidate feasible by
itself: each level is reported separately, and experimental feasibility is only ever
``demonstrated`` from measurement evidence (never from computation).
"""

from __future__ import annotations

from typing import Any

from vector.concepts import catalogue as cat
from vector.concepts import evidence as ev_tiers

DIMENSIONS = (
    "functional",
    "scientific_consistency",
    "engineering_complexity",
    "energy",
    "thermal",
    "size_mass",
    "materials",
    "resources",
    "maturity",
    "uncertainty",
)
INSUFFICIENT = "insufficient data"


def _levels(
    spec: dict[str, Any],
    a: dict[str, Any],
    results: list[dict[str, Any]],
    assessment: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    mine = [r for r in results if r.get("architecture") == a["id"]]
    funcs = [r["id"] for r in spec.get("requirements", []) if r.get("kind") == "function"]
    covered = set(a.get("functional_architecture", {}))
    conflicts = a.get("conflicts", [])
    if conflicts:
        conceptual = {
            "status": "conflict",
            "basis": "inherits principle conflicts " + ", ".join(conflicts),
        }
    elif a.get("origin") == "reframe" or not funcs or set(funcs) <= covered:
        conceptual = {
            "status": "consistent_at_concept_level",
            "basis": "components assigned to every function; no principle conflict "
            "found by the rules (not a proof of feasibility)",
        }
    else:
        conceptual = {
            "status": "incomplete",
            "basis": "functions without a component: " + ", ".join(sorted(set(funcs) - covered)),
        }

    def level(method: str, done: str) -> dict[str, Any]:
        rs = [r for r in mine if r["method"] == method]
        if not rs:
            return {"status": "not_evaluated", "basis": "no step was run for this level"}
        failed = [r for r in rs if r["outcome"] in ("failed", "inconclusive")]
        checks = [c for r in rs for c in (r.get("target_checks") or {}).values()]
        verdicts = {c["verdict"] for c in checks}
        if failed and len(failed) == len(rs):
            return {
                "status": "failed",
                "basis": failed[0]["basis"],
                "executions": [r.get("execution_id") for r in rs],
            }
        if "fails" in verdicts:
            status = "targets_not_met_in_model"
        elif verdicts == {"meets"}:
            status = "targets_met_in_model"
        elif "depends_on_inputs" in verdicts:
            status = "depends_on_inputs"
        else:
            status = done
        return {
            "status": status,
            "basis": "; ".join(r["basis"] for r in rs)[:500]
            + " (model-level result; not a demonstration of the device)",
            "target_checks": checks,
            "executions": [r.get("execution_id") for r in rs],
        }

    eng = [r for r in mine if r["method"] == "engineering_analysis"]
    if eng:
        r = eng[-1]
        engineering = {
            "status": "failed" if r["outcome"] == "failed" else f"analysed: {r.get('overall')}",
            "basis": r["basis"],
            "missing": r.get("missing", []),
            "executions": [x.get("execution_id") for x in eng],
        }
    else:
        engineering = {
            "status": "not_evaluated",
            "basis": "no engineering problem was supplied for this architecture",
        }
    prof = ev_tiers.profile(spec, a, assessment)
    engineering["evidence_verdict"] = prof["verdict"]
    if (
        engineering["status"] == "not_evaluated"
        and prof["verdict"] != "supported_by_cited_evidence"
    ):
        engineering["basis"] += f"; evidence basis: {prof['verdict'].replace('_', ' ')}"
    meas = [
        e
        for e in spec.get("evidence", [])
        if e["kind"] == "measurement"
        and (
            not e.get("technology")
            or any(c["name"] == e.get("technology") for c in a["components"])
        )
        and e.get("scope")
    ]
    experimental = {
        "status": "demonstrated_in_scope" if meas else "not_demonstrated",
        "basis": ("measurement evidence within a stated scope: " + ", ".join(e["id"] for e in meas))
        if meas
        else "no measurement evidence; computation cannot demonstrate a device",
        "evidence": [e["id"] for e in meas],
    }
    return {
        "conceptual": conceptual,
        "mathematical": level("calculation", "computed_no_target_to_compare"),
        "numerical": level("simulation", "simulated_no_target_to_compare"),
        "engineering": engineering,
        "experimental": experimental,
    }


def _dimensions(
    spec: dict[str, Any], a: dict[str, Any], levels: dict[str, dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    comps = a["components"]
    mats = [c.get("maturity", "unspecified") for c in comps]
    unknown = [p for p in a["parameters"] if p["status"] != "known"]
    fkeys = {c.get("function") for c in comps}
    targets = {
        (r.get("target") or {}).get("quantity", ""): r["id"]
        for r in spec.get("requirements", []) + spec.get("constraints", [])
        if r.get("target")
    }

    def data(*words: str) -> list[str]:
        return [q for q in targets if any(w in q for w in words)]

    research = sum(1 for m in mats if m == "research")
    complexity = len(comps) + 2 * research + sum(1 for m in mats if m == "emerging")
    out = {
        "functional": {
            "status": levels["conceptual"]["status"],
            "basis": levels["conceptual"]["basis"],
        },
        "scientific_consistency": {
            "status": "conflict" if a.get("conflicts") else "no_conflict_found",
            "basis": "principle rules (text and numeric); see the assessment",
        },
        "engineering_complexity": {
            "status": "low" if complexity <= 2 else "medium" if complexity <= 5 else "high",
            "basis": f"{len(comps)} component(s), {research} research-stage (relative index "
            f"{complexity}; a heuristic, not a measurement)",
        },
        "energy": {
            "status": ("targets stated: " + ", ".join(data("power", "energy")))
            if data("power", "energy")
            else INSUFFICIENT,
            "basis": "energy balance needs supplied efficiencies and capacities",
        },
        "thermal": {
            "status": "thermal management required"
            if fkeys & {"cool", "heat", "compute", "generate_electricity"}
            else "not identified",
            "basis": "from the functions involved; magnitudes need a model",
        },
        "size_mass": {
            "status": ("limits stated: " + ", ".join(data("mass", "size")))
            if data("mass", "size")
            else INSUFFICIENT,
            "basis": "component masses are not invented; supply them to compare",
        },
        "materials": {
            "status": INSUFFICIENT,
            "basis": "no material properties are assumed; supply them with sources",
        },
        "resources": {"status": INSUFFICIENT, "basis": "no prices or availability are assumed"},
        "maturity": {
            "status": "lowest: "
            + (
                "research"
                if research
                else "emerging"
                if "emerging" in mats
                else "established"
                if "established" in mats
                else "unspecified"
            ),
            "basis": cat.CATALOGUE_REF,
        },
        "uncertainty": {
            "status": "high" if len(unknown) > 4 or research else "medium" if unknown else "low",
            "basis": f"{len(unknown)} unknown parameter(s)",
        },
    }
    return out


def _range(results: list[dict[str, Any]], a: dict[str, Any]) -> dict[str, Any]:
    """Output ranges across the nominal and range-bound cases of each calculation."""
    rng: dict[str, Any] = {}
    for r in results:
        if r.get("architecture") != a["id"] or r["method"] != "calculation":
            continue
        for o, by_case in (r.get("outputs") or {}).items():
            vals = [v for v in by_case.values() if isinstance(v, int | float)]
            if vals:
                rng[o] = {
                    "min": min(vals),
                    "nominal": by_case.get("nominal"),
                    "max": max(vals),
                    "cases": len(vals),
                    "label": "computed from the user's model and stated ranges (SI)",
                }
    return rng


def evaluate(
    spec: dict[str, Any],
    archs: list[dict[str, Any]],
    results: list[dict[str, Any]],
    assessment: dict[str, Any],
) -> dict[str, Any]:
    per: dict[str, Any] = {}
    for a in archs:
        levels = _levels(spec, a, results, assessment)
        prof = ev_tiers.profile(spec, a, assessment)
        per[a["id"]] = {
            "name": a["name"],
            "levels": levels,
            "evidence": prof,
            "summary": summary(levels, prof),
            "dimensions": _dimensions(spec, a, levels),
            "ranges": _range(results, a),
            "note": "Levels are independent: a computed or simulated result is not "
            "engineering or experimental feasibility.",
        }
    return {
        "schema_version": "concept.evaluation.v1",
        "architectures": per,
        "selected": None,
        "selection_note": "No architecture is selected: competing candidates are preserved "
        "until evidence decides between them.",
    }


def summary(levels: dict[str, dict[str, Any]], prof: dict[str, Any]) -> dict[str, Any]:
    """A reasoned, conservative reading of the five levels and the evidence basis. Missing
    evidence is reported as insufficient evidence, never as a positive conclusion."""
    reasons = [f"{k}: {v['status']}" for k, v in levels.items()]
    if levels["conceptual"]["status"] == "conflict":
        overall = "conflicts_with_established_principles"
    elif levels["experimental"]["status"] == "demonstrated_in_scope":
        overall = "demonstrated_in_stated_scope_only"
    elif prof["verdict"] in ("speculative", "contested"):
        overall = prof["verdict"]
    elif any(v["status"] == "targets_not_met_in_model" for v in levels.values()):
        overall = "targets_not_met_in_model"
    else:
        overall = "insufficient_evidence"
    return {
        "overall": overall,
        "reasoning": "; ".join(reasons) + f"; evidence basis: {prof['verdict']} "
        f"({prof['reasoning'][:200]})",
        "never": "a completed calculation or a converged simulation is not proof of "
        "real-world feasibility",
    }
