"""Engineering verification: checks over an analysis record (pure; re-runnable later on the
stored record, optionally with claims to check).

Checks and outcomes (passed | failed | inconclusive | not_applicable):

* ``requirement_coverage``     - every requirement has a condition on a quantity the model
                                 produces (a *must* requirement without one fails)
* ``constraint_satisfaction``  - some candidate satisfies every hard condition (fails when each
                                 candidate violates one; inconclusive when values are missing)
* ``missing_parameters``       - no required information is missing
* ``assumption_validity``      - assumptions with a validity condition hold for the eligible
                                 candidates (a violated assumption fails)
* ``mathematical_consistency`` - computations succeeded and calculation/simulation cross-checks
                                 agree (a disagreement fails)
* ``calculation_verification`` - verification status of the calculation records
* ``simulation_verification``  - verification status of the simulation records
* ``unsupported_conclusions``  - every conclusion cites existing support; claims of feasibility
                                 or safety are never supported; checked claims
* ``uncertainty_disclosure``   - limitations, uncertainties and the feasibility statement are
                                 present

Labels: values are *supplied*, *calculated* or *simulated*; computed values carry the
verification status of their record (*numerically verified*, *partially verified*, *not
verified*, or *computed* without verification). The analysis as a whole is never more than
"checks passed in the stated model": engineering feasibility is not established.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from vector.engineering import FEASIBILITY
from vector.scientific.specs import Spec

ClaimKind = Literal[
    "meets_requirement", "satisfies_condition", "best_candidate", "verified", "feasible", "safe"
]


class Claim(Spec):
    kind: ClaimKind
    candidate: str | None = Field(default=None, max_length=40)
    ref: str | None = Field(default=None, max_length=60)  # requirement or condition id
    statement: str = Field(default="", max_length=500)


def _check(name: str, outcome: str, detail: str, items: list[Any] | None = None) -> dict[str, Any]:
    return {"check": name, "outcome": outcome, "detail": detail[:600], "items": (items or [])[:30]}


def _status_check(name: str, comps: list[dict[str, Any]], what: str) -> dict[str, Any]:
    if not comps:
        return _check(name, "not_applicable", f"no {what} in this analysis")
    st = [
        (
            c.get("computation_id") or c.get("execution_id"),
            c["status"],
            c.get("verification_status"),
        )
        for c in comps
    ]
    not_done = [x for x in st if x[1] != "completed"]
    failed = [x for x in st if x[1] == "completed" and x[2] == "not_verified"]
    partial = [x for x in st if x[1] == "completed" and x[2] in ("partially_verified", "computed")]
    items = [{"ref": r, "status": s, "verification": v} for r, s, v in st]
    if failed:
        return _check(name, "failed", f"{len(failed)} {what} not verified", items)
    if not_done:
        return _check(name, "inconclusive", f"{len(not_done)} {what} did not complete", items)
    if partial:
        return _check(
            name,
            "inconclusive",
            f"{len(partial)} {what} only partially verified or unverified",
            items,
        )
    return _check(name, "passed", f"all {len(st)} {what} numerically verified", items)


def verify(rec: dict[str, Any], claims: list[Claim] | None = None) -> dict[str, Any]:
    out: list[dict[str, Any]] = []
    # requirement coverage
    reqs = rec["requirements"]
    gaps = [r for r in reqs if r["coverage"] != "verifiable"]
    must_gaps = [r["id"] for r in gaps if r["priority"] == "must"]
    if not reqs:
        out.append(_check("requirement_coverage", "inconclusive", "no requirements were stated"))
    elif must_gaps:
        out.append(
            _check(
                "requirement_coverage",
                "failed",
                f"must requirement(s) without a verifiable condition: {', '.join(must_gaps)}",
                [
                    {"id": r["id"], "coverage": r["coverage"], "note": r.get("coverage_note")}
                    for r in gaps
                ],
            )
        )
    elif gaps:
        out.append(
            _check(
                "requirement_coverage",
                "inconclusive",
                f"{len(gaps)} should/may requirement(s) are not verifiable as stated",
                [{"id": r["id"], "coverage": r["coverage"]} for r in gaps],
            )
        )
    else:
        out.append(
            _check(
                "requirement_coverage",
                "passed",
                f"all {len(reqs)} requirement(s) have a verifiable condition",
            )
        )
    # constraint satisfaction
    elig = rec["comparison"]["eligibility"]
    if not rec["conditions"]:
        out.append(_check("constraint_satisfaction", "inconclusive", "no conditions were stated"))
    elif any(v == "eligible" for v in elig.values()):
        ok = [c for c, v in elig.items() if v == "eligible"]
        out.append(
            _check(
                "constraint_satisfaction",
                "passed",
                f"candidate(s) {', '.join(ok)} satisfy every hard condition",
                [elig],
            )
        )
    elif any(v == "unknown_conditions" for v in elig.values()):
        out.append(
            _check(
                "constraint_satisfaction",
                "inconclusive",
                "some conditions could not be evaluated (missing values or units)",
                [elig],
            )
        )
    else:
        out.append(
            _check(
                "constraint_satisfaction",
                "failed",
                "no candidate satisfies every hard condition and its model assumptions",
                [elig],
            )
        )
    # missing information
    miss = rec["information"]["missing"]
    out.append(
        _check(
            "missing_parameters",
            "failed",
            f"{len(miss)} missing item(s): " + ", ".join(sorted({m["name"] for m in miss}))[:400],
            miss,
        )
        if miss
        else _check("missing_parameters", "passed", "no required information is missing")
    )
    # assumptions
    viol: list[dict[str, Any]] = []
    unknown: list[str] = []
    checkable = 0
    for cid, ac in rec["assumption_checks"].items():
        for aid, e in ac.items():
            if e["status"] == "unchecked":
                continue
            checkable += 1
            if e["status"] == "violated":
                viol.append({"candidate": cid, "assumption": aid, "detail": e.get("detail")})
            elif e["status"] in ("unknown", "unit_mismatch"):
                unknown.append(f"{cid}:{aid}")
    unchecked = sorted(
        {
            aid
            for ac in rec["assumption_checks"].values()
            for aid, e in ac.items()
            if e["status"] == "unchecked"
        }
    )
    if viol:
        out.append(
            _check(
                "assumption_validity", "failed", f"{len(viol)} assumption check(s) violated", viol
            )
        )
    elif unknown:
        out.append(
            _check(
                "assumption_validity",
                "inconclusive",
                f"validity not evaluable for {', '.join(unknown[:10])}",
            )
        )
    elif checkable:
        out.append(
            _check(
                "assumption_validity",
                "passed",
                f"{checkable} validity check(s) hold; {len(unchecked)} assumption(s) are "
                f"stated without a check",
                unchecked,
            )
        )
    else:
        out.append(
            _check(
                "assumption_validity",
                "inconclusive",
                "no assumption has a checkable validity condition",
                unchecked,
            )
        )
    # mathematical consistency
    comps = rec["computations"]
    xs = rec["cross_checks"]
    xfail = [x for x in xs if x["outcome"] == "failed"]
    xpass = [x for x in xs if x["outcome"] == "passed"]
    errs = [c for c in comps if c["status"] not in ("completed",)]
    if xfail:
        out.append(
            _check(
                "mathematical_consistency",
                "failed",
                "calculation and simulation disagree: " + "; ".join(x["detail"] for x in xfail[:3]),
                xfail,
            )
        )
    elif errs:
        out.append(
            _check(
                "mathematical_consistency",
                "inconclusive",
                f"{len(errs)} computation(s) did not complete",
                [
                    {"tool": c["tool_id"], "status": c["status"], "error": c.get("error")}
                    for c in errs
                ],
            )
        )
    elif xpass:
        out.append(
            _check(
                "mathematical_consistency",
                "passed",
                f"{len(xpass)} calculation/simulation cross-check(s) agree; definitions are "
                f"acyclic and parsed",
                xpass,
            )
        )
    elif comps and all(c.get("verification_status") == "numerically_verified" for c in comps):
        out.append(
            _check(
                "mathematical_consistency",
                "passed",
                "definitions are acyclic and parsed; every computation was confirmed by an "
                "independent evaluation (no calculation/simulation cross-check was applicable)",
                xs,
            )
        )
    else:
        out.append(
            _check(
                "mathematical_consistency",
                "inconclusive",
                "definitions are acyclic and parsed; no independent cross-check was applicable",
                xs,
            )
        )
    out.append(
        _status_check(
            "calculation_verification",
            [c for c in comps if c["kind"] == "calculation"],
            "calculation(s)",
        )
    )
    out.append(
        _status_check(
            "simulation_verification",
            [c for c in comps if c["kind"] == "simulation"],
            "simulation(s)",
        )
    )
    # conclusions and claims
    known_ids = (
        {c["id"] for c in rec["conditions"]}
        | {a["id"] for a in rec["information"]["assumptions"]}
        | {c.get("computation_id") for c in comps}
        | {"selection"}
    )
    bad = []
    for c in rec["assessment"]["conclusions"]:
        refs = c.get("support") or []
        if not refs or any(r["id"] not in known_ids for r in refs):
            bad.append(c["statement"])
        low = c["statement"].lower()
        if ("feasible" in low or "safe" in low) and "not established" not in low:
            bad.append(c["statement"])
    claim_results = [check_claim(rec, cl) for cl in claims or []]
    unsupported_claims = [r for r in claim_results if r["verdict"] != "supported"]
    if bad:
        out.append(
            _check(
                "unsupported_conclusions",
                "failed",
                f"{len(bad)} conclusion(s) without valid support",
                bad,
            )
        )
    elif unsupported_claims:
        out.append(
            _check(
                "unsupported_conclusions",
                "failed",
                f"{len(unsupported_claims)} of {len(claim_results)} claim(s) are not "
                f"supported by the analysis",
                unsupported_claims,
            )
        )
    else:
        out.append(
            _check(
                "unsupported_conclusions",
                "passed",
                f"{len(rec['assessment']['conclusions'])} conclusion(s) cite existing support"
                + (f"; {len(claim_results)} claim(s) supported" if claim_results else ""),
            )
        )
    # disclosure
    absent = [
        name
        for name, ok in (
            ("feasibility statement", bool(rec.get("feasibility", {}).get("statement"))),
            ("limitations", bool(rec.get("limitations"))),
            ("uncertainties", bool(rec.get("uncertainties"))),
        )
        if not ok
    ]
    out.append(
        _check(
            "uncertainty_disclosure",
            "failed" if absent else "passed",
            f"missing from the record: {', '.join(absent)}"
            if absent
            else "the feasibility statement, limitations and uncertainties are part of the record",
        )
    )
    outcomes = [c["outcome"] for c in out]
    status = (
        "checks_failed"
        if "failed" in outcomes
        else "incomplete"
        if "inconclusive" in outcomes
        else "checks_passed_in_model"
    )
    return {
        "status": status,
        "checks": out,
        "claims": claim_results,
        "feasibility": "engineering_feasibility_not_established",
        "note": "checks of the stated model against the stated criteria; " + FEASIBILITY,
    }


def check_claim(rec: dict[str, Any], cl: Claim) -> dict[str, Any]:
    base = {"claim": cl.model_dump(mode="json")}
    cands = {c["id"] for c in rec["candidates"]}
    if cl.kind in ("feasible", "safe"):
        return {**base, "verdict": "unsupported", "reason": FEASIBILITY}
    if cl.candidate is None or cl.candidate not in cands:
        return {
            **base,
            "verdict": "unsupported",
            "reason": "the claim names no candidate of this analysis",
        }
    ev = rec["evaluation"][cl.candidate]
    ac = rec["assumption_checks"][cl.candidate]
    bad_assumption = [k for k, e in ac.items() if e["status"] == "violated"]
    if cl.kind in ("meets_requirement", "satisfies_condition"):
        if cl.kind == "meets_requirement":
            req = next((r for r in rec["requirements"] if r["id"] == cl.ref), None)
            if req is None:
                return {**base, "verdict": "unsupported", "reason": f"no requirement {cl.ref}"}
            ids = req["conditions"]
            if not ids:
                return {
                    **base,
                    "verdict": "unsupported",
                    "reason": f"{cl.ref} has no verifiable condition",
                }
        else:
            if cl.ref not in ev:
                return {**base, "verdict": "unsupported", "reason": f"no condition {cl.ref}"}
            ids = [cl.ref]
        st = [ev[i]["status"] for i in ids]
        if "violated" in st:
            return {
                **base,
                "verdict": "contradicted",
                "reason": "; ".join(ev[i]["detail"] for i in ids if ev[i]["status"] == "violated"),
            }
        if any(s != "satisfied" for s in st):
            return {
                **base,
                "verdict": "unsupported",
                "reason": "some conditions could not be evaluated",
            }
        if bad_assumption:
            return {
                **base,
                "verdict": "unsupported",
                "reason": f"model assumption(s) {', '.join(bad_assumption)} do not hold",
            }
        return {
            **base,
            "verdict": "supported",
            "reason": f"{', '.join(ids)} satisfied in the stated model",
            "conditions": ids,
        }
    if cl.kind == "best_candidate":
        sel = rec["comparison"]["selection"]
        if sel["status"] in ("selected", "sole_eligible") and sel.get("candidate") == cl.candidate:
            return {**base, "verdict": "supported", "reason": sel["reason"]}
        if sel["status"] in ("selected", "sole_eligible"):
            return {
                **base,
                "verdict": "contradicted",
                "reason": f"the comparison selects {sel.get('candidate')}",
            }
        return {**base, "verdict": "unsupported", "reason": sel["reason"]}
    # verified
    vals = rec["results"][cl.candidate]
    statuses = {
        str(v.get("verification_status"))
        for v in vals.values()
        if v.get("basis") in ("calculated", "simulated")
    }
    if statuses and statuses <= {"numerically_verified", "symbolically_verified"}:
        return {
            **base,
            "verdict": "supported",
            "reason": "every computed value of the candidate is numerically verified",
        }
    return {
        **base,
        "verdict": "unsupported",
        "reason": f"computed values have statuses {sorted(statuses)}",
    }


def epistemic(rec: dict[str, Any]) -> dict[str, Any]:
    counts: dict[str, int] = {}
    for vals in rec["results"].values():
        for v in vals.values():
            if v.get("value") is None:
                continue
            b = v.get("basis", "supplied")
            counts[b] = counts.get(b, 0) + 1
            if b in ("calculated", "simulated"):
                s = v.get("verification_status") or "computed"
                counts[s] = counts.get(s, 0) + 1
    return {
        "values": counts,
        "labels": {
            "supplied": "given in the problem specification",
            "calculated": "computed by science.evaluate_model through Guardian",
            "simulated": "read from a science.simulate_ode trajectory through Guardian",
            "numerically_verified": "the computation record passed an independent numerical check",
            "partially_verified": "only partial checks passed",
            "not_verified": "a verification check failed",
            "computed": "no verification procedure was applied",
        },
        "feasibility": "engineering_feasibility_not_established",
    }


def uncertainties(rec: dict[str, Any]) -> list[str]:
    out: list[str] = []
    for m in rec["information"]["missing"]:
        out.append(
            f"missing: {m['name']} ({m['reason'].replace('_', ' ')}"
            + (f"; needed by {', '.join(m['needed_by'][:4])}" if m["needed_by"] else "")
            + ")"
        )
    for c in rec["computations"]:
        if c["status"] != "completed":
            out.append(
                f"{c['kind']} {c['tool_id']} for {', '.join(c['candidates'])}: {c['status']}"
            )
        elif c.get("verification_status") != "numerically_verified":
            out.append(
                f"{c['kind']} {c.get('computation_id')} is "
                f"{str(c.get('verification_status')).replace('_', ' ')}"
            )
    for cid, ev in rec["evaluation"].items():
        for k, e in ev.items():
            if e.get("near_limit"):
                out.append(f"{cid}: {k} is satisfied within 5 % of its limit ({e['detail']})")
            if e["status"] == "unit_mismatch":
                out.append(f"{cid}: {k} not evaluated ({e['detail']})")
    stated = [a["id"] for a in rec["information"]["assumptions"] if not a.get("validity")]
    if stated:
        out.append(f"assumption(s) stated without a validity check: {', '.join(stated)}")
    if any(c["origin"] == "generated" for c in rec["candidates"]):
        out.append("generated candidates are grid samples within the bounds, not optimised designs")
    out.append(
        "a numerically correct calculation or simulation does not establish that a "
        "real-world design is safe or feasible"
    )
    return out[:60]


def next_steps(rec: dict[str, Any]) -> list[str]:
    out: list[str] = []
    for m in rec["information"]["missing"]:
        if m["reason"] in ("no_value", "template_input", "undeclared", "no_candidate_value"):
            out.append(
                f"supply {m['name']}"
                + (f" [{m['unit']}]" if m.get("unit") else "")
                + (f" - {m['description']}" if m.get("description") else "")
            )
        elif m["reason"] != "optional_template_input":
            out.append(f"define how {m['name']} is obtained ({m['reason'].replace('_', ' ')})")
    for r in rec["requirements"]:
        if r["coverage"] != "verifiable":
            out.append(f"make requirement {r['id']} verifiable: {r.get('coverage_note', '')}")
    if rec["comparison"]["selection"]["status"] == "not_selected" and len(rec["candidates"]) > 1:
        out.append("state objective weights if a single preferred candidate is wanted")
    out.append(
        "validate the model and data against measurements, applicable standards and "
        "review by a qualified engineer before any real-world use"
    )
    return list(dict.fromkeys(out))[:40]
