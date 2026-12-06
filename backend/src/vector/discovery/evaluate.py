"""Hypothesis evaluation against explicit criteria, and a heuristic ranking.

Each criterion gets an ordinal level by a stated rule; the ranking score is the weighted sum
of the levels' points with the weights below. The score orders hypotheses for attention. It
is **not a probability**, it is not calibrated, and no numerical confidence is derived from
it. Cost is reported when the specification supplies cost data and is not scored (costs in
different units are not comparable).
"""

from __future__ import annotations

from typing import Any

from vector.discovery import RANKING_NOTE
from vector.discovery.evidence import VERIFIED

WEIGHTS = {
    "evidence_strength": 3,
    "consistency": 2,
    "contradicting_evidence": 2,
    "logical_consistency": 1,
    "testability": 2,
    "input_availability": 1,
    "computational_feasibility": 1,
    "uncertainty": 1,
}
POINTS = {
    "evidence_strength": {"strong": 3, "moderate": 2, "weak": 1, "none": 0},
    "consistency": {"consistent": 2, "mixed": 1, "inconsistent": 0},
    "contradicting_evidence": {"none": 2, "some": 1, "strong": 0},
    "logical_consistency": {"pass": 2, "fail": 0},
    "testability": {"high": 2, "medium": 1, "low": 0},
    "input_availability": {"available": 2, "partial": 1, "missing": 0},
    "computational_feasibility": {"feasible": 2, "limited": 1, "not_computational": 0},
    "uncertainty": {"low": 2, "medium": 1, "high": 0},
}
MAX_SCORE = sum(WEIGHTS[c] * max(POINTS[c].values()) for c in WEIGHTS)
METHOD = (
    "score = Σ weight × points over the criteria; weights "
    + ", ".join(f"{k} {v}" for k, v in WEIGHTS.items())
    + f"; maximum {MAX_SCORE}. "
    + RANKING_NOTE
)


def evaluate(
    h: dict[str, Any],
    kmap: dict[str, Any],
    plan: dict[str, Any] | None,
    evidence: list[dict[str, Any]],
    cost: dict[str, Any] | None = None,
) -> dict[str, Any]:
    items = {i["id"]: i for i in kmap["items"]}
    sup = [items[i] for i in h["supporting"] if i in items]
    con = [items[i] for i in h["conflicting"] if i in items]
    comp_sup = [e for e in evidence if e["outcome"] == "supports"]
    comp_con = [e for e in evidence if e["outcome"] == "contradicts"]
    verified_sup = [e for e in comp_sup if e.get("verification_status") in VERIFIED]
    verified_con = [e for e in comp_con if e.get("verification_status") in VERIFIED]
    crit: list[dict[str, Any]] = []

    def put(name: str, level: str, basis: str) -> None:
        crit.append(
            {
                "criterion": name,
                "level": level,
                "points": POINTS[name][level],
                "weight": WEIGHTS[name],
                "basis": basis,
            }
        )

    # evidence strength
    kinds = [i["kind"] for i in sup]
    sources = {
        (p["source"], p.get("ref") or p.get("note"))
        for i in sup
        if i["kind"] in ("source_supported", "derived")
        for p in i["provenance"]
    }
    if "established" in kinds or len(sources) >= 2:
        put(
            "evidence_strength",
            "strong",
            f"supporting: {', '.join(i['id'] + ' (' + i['kind'] + ')' for i in sup)}",
        )
    elif "source_supported" in kinds or "derived" in kinds or verified_sup:
        put(
            "evidence_strength",
            "moderate",
            "one source-supported/derived item"
            if kinds
            else f"{len(verified_sup)} verified computation(s) agree (computational only)",
        )
    elif sup or comp_sup:
        put(
            "evidence_strength",
            "weak",
            "only assumptions/hypotheses or unverified computations support it",
        )
    else:
        put("evidence_strength", "none", "no recorded support")
    # consistency with recorded knowledge
    ck = {i["kind"] for i in con}
    if "established" in ck:
        put("consistency", "inconsistent", "conflicts with an established item")
    elif ck & {"source_supported", "derived"}:
        put(
            "consistency",
            "mixed",
            "conflicts with source-supported or derived items: " + ", ".join(i["id"] for i in con),
        )
    else:
        put("consistency", "consistent", "no conflicting evidential item")
    # contradicting evidence (items and computations)
    n_con = sum(1 for i in con if i["kind"] in ("established", "source_supported", "derived"))
    if "established" in ck or n_con >= 2 or verified_con:
        put(
            "contradicting_evidence",
            "strong",
            f"{n_con} evidential item(s), {len(verified_con)} verified computation(s) against",
        )
    elif n_con or comp_con or con:
        put(
            "contradicting_evidence",
            "some",
            f"{len(con)} item(s), {len(comp_con)} computation(s) against",
        )
    else:
        put("contradicting_evidence", "none", "nothing recorded against it")
    # logical consistency
    problems = []
    if set(h["supporting"]) & set(h["conflicting"]):
        problems.append("an item both supports and conflicts with it")
    signs: dict[tuple[str, ...], set[str]] = {}
    for p in h["predictions"]:
        if p["kind"] == "sign":
            signs.setdefault(tuple(p["variables"]), set()).add(p["expected"])
    if any(len(v) > 1 for v in signs.values()):
        problems.append("its predictions disagree on the direction of one relationship")
    if comp_sup and comp_con and {e["step"] for e in comp_sup} & {e["step"] for e in comp_con}:
        problems.append("one step both supports and contradicts it")
    put(
        "logical_consistency",
        "fail" if problems else "pass",
        "; ".join(problems) or "no internal contradiction among its items and predictions",
    )
    # testability, inputs, feasibility
    steps = (plan or {}).get("steps", [])
    tests = [s for s in steps if s["role"] == "test"]
    requests = [s for s in steps if s["role"] == "evidence_request"]
    if any(s["executable"] for s in tests):
        put("testability", "high", "an executable computation tests a prediction")
    elif tests or requests:
        put("testability", "medium", "testable with additional data, sources or tools")
    elif plan is None:
        put(
            "testability",
            "medium" if h["predictions"] else "low",
            "predictions stated; no plan yet" if h["predictions"] else "no prediction",
        )
    else:
        put("testability", "low", "no step can test it")
    if not tests:
        put(
            "input_availability",
            "missing" if plan is not None else "partial",
            "no computational test is defined" if plan is not None else "no plan yet",
        )
    elif all(s["executable"] for s in tests):
        put("input_availability", "available", "every computational test has its inputs")
    elif any(s["executable"] for s in tests):
        put("input_availability", "partial", "some tests lack inputs or tools")
    else:
        miss = sorted({x for s in tests for x in s["missing_inputs"]})
        put(
            "input_availability",
            "missing",
            "missing: " + (", ".join(miss) if miss else "tools or complete data"),
        )
    comp = [s for s in steps if s["computational"]]
    if any(s["executable"] for s in comp):
        put(
            "computational_feasibility",
            "feasible",
            "computations within the tool limits are available",
        )
    elif comp:
        put(
            "computational_feasibility",
            "limited",
            "; ".join(sorted({str(s["reason"]) for s in comp if s["reason"]}))[:300],
        )
    else:
        put(
            "computational_feasibility",
            "not_computational",
            "needs literature, measurement or experiment",
        )
    # uncertainty
    lv = {c["criterion"]: c["level"] for c in crit}
    if lv["evidence_strength"] in ("none", "weak") or lv["contradicting_evidence"] == "strong":
        put("uncertainty", "high", "little support or strong contradicting evidence")
    elif (
        lv["evidence_strength"] == "strong"
        and lv["contradicting_evidence"] == "none"
        and not (len(h["assumptions"]) > 2)
    ):
        put("uncertainty", "low", "strong support, nothing against, few assumptions")
    else:
        put("uncertainty", "medium", f"{len(h['assumptions'])} assumption(s); mixed record")
    score = sum(c["points"] * c["weight"] for c in crit)
    lv = {c["criterion"]: c["level"] for c in crit}
    if lv["logical_consistency"] == "fail":
        cls = "logically_inconsistent"
    elif lv["contradicting_evidence"] == "strong" or lv["consistency"] == "inconsistent":
        cls = "contested"
    elif lv["evidence_strength"] == "strong" and lv["contradicting_evidence"] == "none":
        cls = "well_supported"
    elif lv["evidence_strength"] in ("strong", "moderate"):
        cls = "partially_supported"
    else:
        cls = "speculative"
    return {
        "hypothesis": h["id"],
        "criteria": crit,
        "cost": cost or {"assessed": False, "note": "no cost data supplied"},
        "heuristic_score": score,
        "max_score": MAX_SCORE,
        "classification": cls,
        "computational_support_only": bool(comp_sup) and not sup,
        "method": METHOD,
        "is_probability": False,
    }


def rank(
    hypotheses: list[dict[str, Any]], evaluations: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    """Order by heuristic score within each group and overall. Equal scores share a rank;
    a tie at the top of a group is reported as unresolved (no forced consensus)."""

    def ranks(ids: list[str]) -> list[dict[str, Any]]:
        ordered = sorted(ids, key=lambda i: (-evaluations[i]["heuristic_score"], i))
        out, prev, r = [], None, 0
        for n, i in enumerate(ordered, 1):
            s = evaluations[i]["heuristic_score"]
            if s != prev:
                r, prev = n, s
            out.append(
                {
                    "hypothesis": i,
                    "rank": r,
                    "heuristic_score": s,
                    "classification": evaluations[i]["classification"],
                }
            )
        return out

    groups: dict[str, list[str]] = {}
    for h in hypotheses:
        # superseded versions are kept for the record but no longer compete
        if h["id"] in evaluations and h["status"] != "superseded":
            groups.setdefault(h["group"], []).append(h["id"])
    by_group = {}
    for g, ids in groups.items():
        rs = ranks(ids)
        top = [r for r in rs if r["rank"] == 1]
        by_group[g] = {
            "ranking": rs,
            "resolved": False,
            "state": "tied_at_top" if len(top) > 1 else "leading_alternative",
            "note": "the leading alternative is the best-ranked by the heuristic, not shown "
            "to be true; the alternatives remain open"
            if len(top) == 1
            else "the top alternatives are equally ranked; nothing here decides between them",
        }
    return {
        "groups": by_group,
        "overall": ranks([i for ids in groups.values() for i in ids]),
        "method": METHOD,
        "is_probability": False,
    }
