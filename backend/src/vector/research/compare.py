"""Comparison and contradiction engine (rules).

Evidence items about the same sub-question from *different* sources are compared when they
share enough topic terms. For each pair: direction (increase / decrease / no effect),
reported quantities with the same unit, methods, conditions or populations, and stated
assumptions. Opposite directions are a disagreement; both findings are kept and the
differences found are listed as *possible* explanations. Nothing is averaged, merged or
resolved by rules: every contradiction stays ``unresolved`` unless the user resolves it.
"""

from __future__ import annotations

import uuid
from itertools import combinations
from typing import Any

from vector.research.models import Evidence
from vector.research.text import jaccard

POLARITY_TERMS = {
    "increas",
    "higher",
    "improv",
    "enhanc",
    "rais",
    "boost",
    "greater",
    "gain",
    "rise",
    "decreas",
    "reduc",
    "lower",
    "declin",
    "drop",
    "worsen",
    "degrad",
    "loss",
    "significant",
    "effect",
    "differenc",
    "chang",
}
SIM_MIN = 0.2
MAX_PAIRS = 600


def _topic(e: Evidence) -> set[str]:
    return {t for t in e.terms if not any(t.startswith(p) for p in POLARITY_TERMS)}


def _units(e: Evidence) -> dict[str, list[float]]:
    out: dict[str, list[float]] = {}
    for q in e.quantities:
        out.setdefault(q["unit"], []).append(float(q["value"]))
    return out


def compare_pair(a: Evidence, b: Evidence) -> dict[str, Any] | None:
    sim = jaccard(_topic(a), _topic(b))
    if sim < SIM_MIN:
        return None
    differences: dict[str, Any] = {}
    if set(a.methods) != set(b.methods) and (a.methods or b.methods):
        differences["methods"] = {"a": a.methods, "b": b.methods}
    if set(a.conditions) != set(b.conditions) and (a.conditions or b.conditions):
        differences["conditions"] = {"a": a.conditions, "b": b.conditions}
    ua, ub = _units(a), _units(b)
    shared = set(ua) & set(ub)
    measured = []
    for unit in sorted(shared):
        va, vb = max(ua[unit]), max(ub[unit])
        hi = max(abs(va), abs(vb)) or 1.0
        if abs(va - vb) / hi > 0.25:
            measured.append({"unit": unit, "a": va, "b": vb})
    if measured:
        differences["values"] = measured
    if set(ua) and set(ub) and not shared:
        differences["measurement"] = {"a_units": sorted(ua), "b_units": sorted(ub)}
    if a.assumptions or b.assumptions:
        differences["assumptions"] = {"a": a.assumptions, "b": b.assumptions}
    pa, pb = a.polarity, b.polarity
    directional = {"increase", "decrease"}
    if (pa in directional and pb in directional and pa != pb) or (
        "null" in (pa, pb) and ({pa, pb} & directional)
    ):
        relation = "disagree"
    elif pa == pb and pa != "neutral" and "values" not in differences:
        relation = "agree"
    elif pa == pb and pa != "neutral":
        relation = "agree_direction_differ_magnitude"
    else:
        relation = "related"
    return {
        "a": a.id,
        "b": b.id,
        "source_a": a.source_id,
        "source_b": b.source_id,
        "subquestion_id": a.subquestion_id,
        "similarity": round(sim, 3),
        "relation": relation,
        "direction": {"a": pa, "b": pb},
        "differences": differences,
    }


def compare(evidence: list[Evidence], origins: dict[str, str]) -> list[dict[str, Any]]:
    """Pairs from different sources (bounded). ``origins`` maps a source id to its origin
    (web host, or the upload's content hash): two sources with the same origin are compared
    but are not *independent*, so their agreement does not count as corroboration."""
    out: list[dict[str, Any]] = []
    pairs = [(a, b) for a, b in combinations(evidence, 2) if a.source_id != b.source_id]
    for a, b in pairs[:MAX_PAIRS]:
        r = compare_pair(a, b)
        if r is not None:
            oa, ob = origins.get(a.source_id), origins.get(b.source_id)
            r["independent"] = bool(oa and ob and oa != ob)
            out.append(r)
    return out


def explain(c: dict[str, Any]) -> list[str]:
    reasons = []
    d = c["differences"]
    if "methods" in d:
        reasons.append(
            f"different methods ({', '.join(d['methods']['a']) or 'not stated'} vs "
            f"{', '.join(d['methods']['b']) or 'not stated'})"
        )
    if "conditions" in d:
        reasons.append(
            f"different conditions or populations ("
            f"{', '.join(d['conditions']['a']) or 'not stated'} vs "
            f"{', '.join(d['conditions']['b']) or 'not stated'})"
        )
    if "values" in d:
        reasons.append(
            "different reported values: "
            + "; ".join(f"{v['a']} vs {v['b']} {v['unit']}" for v in d["values"])
        )
    if "measurement" in d:
        reasons.append("different measurement units or quantities")
    if "assumptions" in d:
        reasons.append("stated assumptions differ")
    return reasons


def contradictions(comparisons: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for c in comparisons:
        if c["relation"] != "disagree":
            continue
        reasons = explain(c)
        out.append(
            {
                "id": uuid.uuid4().hex,
                "evidence_a": c["a"],
                "evidence_b": c["b"],
                "source_a": c["source_a"],
                "source_b": c["source_b"],
                "direction": c["direction"],
                "differences": c["differences"],
                "possible_explanations": reasons
                or [
                    "no methodological, condition or measurement difference was found in the "
                    "excerpts; the disagreement is unexplained"
                ],
                "status": "unresolved",
                "handling": "both findings are preserved; rules do not decide which is right",
            }
        )
    return out


def apply_verification(
    evidence: list[Evidence], comparisons: list[dict[str, Any]]
) -> list[Evidence]:
    """Set verification status and related claims from comparisons. Corroboration needs a
    *different* source in the same direction; it never makes a claim an established fact."""
    agree: dict[str, set[str]] = {e.id: set() for e in evidence}
    disagree: dict[str, set[str]] = {e.id: set() for e in evidence}
    related: dict[str, set[str]] = {e.id: set() for e in evidence}
    for c in comparisons:
        a, b = c["a"], c["b"]
        if c["relation"] == "agree" and c.get("independent"):
            agree[a].add(b)
            agree[b].add(a)
        elif c["relation"] == "disagree":
            disagree[a].add(b)
            disagree[b].add(a)
        else:
            related[a].add(b)
            related[b].add(a)
    out = []
    for e in evidence:
        if disagree[e.id]:
            status = "contested"
        elif agree[e.id]:
            status = "corroborated"
        else:
            status = "single_source"
        out.append(
            e.model_copy(
                update={
                    "verification_status": status,
                    "related": {
                        "agrees_with": sorted(agree[e.id]),
                        "disagrees_with": sorted(disagree[e.id]),
                        "related_to": sorted(related[e.id])[:10],
                    },
                }
            )
        )
    return out


def claims(evidence: list[Evidence]) -> list[dict[str, Any]]:
    """Group evidence into claims: items on the same sub-question that agree or share most
    topic terms. The claim statement is the earliest excerpt of the group (verbatim)."""
    groups: list[list[Evidence]] = []
    for e in evidence:
        placed = False
        for g in groups:
            head = g[0]
            if head.subquestion_id == e.subquestion_id and (
                e.id in head.related.get("agrees_with", [])
                or jaccard(_topic(head), _topic(e)) >= 0.5
            ):
                g.append(e)
                placed = True
                break
        if not placed:
            groups.append([e])
    out = []
    for g in groups:
        sources = sorted({e.source_id for e in g})
        contested = any(e.verification_status == "contested" for e in g)
        out.append(
            {
                "id": uuid.uuid4().hex,
                "statement": g[0].claim,
                "statement_basis": "verbatim excerpt of the first evidence item in the group",
                "subquestion_id": g[0].subquestion_id,
                "evidence_ids": [e.id for e in g],
                "source_ids": sources,
                "status": "contested"
                if contested
                else "corroborated"
                if len(sources) > 1
                else "single_source",
                "evidence_types": sorted({e.evidence_type for e in g}),
            }
        )
    return out
