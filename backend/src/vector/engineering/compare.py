"""Design comparison.

Candidates are compared on the objectives (criteria) the problem defines, using only values
that were supplied or computed. The comparison reports, for each criterion, every candidate's
value and the best ones; the candidates eligible for comparison (those satisfying every hard
condition, with no condition unknown); the Pareto set of the eligible candidates; and the
trade-offs between them.

A winner is selected only when the criteria and weighting justify it:

* at least one objective, and with two or more objectives an explicit weight for each;
* at least two eligible candidates with a value for every criterion (if exactly one candidate
  is eligible it is reported as the only one meeting the hard conditions, not as "best");
* the best weighted score exceeds the next one by more than ``TIE`` (scores are in [0, 1]);
* costs are compared only when every eligible candidate has a supplied cost in one currency.

Otherwise ``selection.status`` is ``not_selected`` or ``tie`` with the reason.
"""

from __future__ import annotations

from itertools import combinations
from typing import Any

TIE = 0.02


def _better(a: float, b: float, direction: str) -> bool:
    return a < b if direction == "minimize" else a > b


def compare(
    objectives: list[dict[str, Any]],
    candidates: list[str],
    values: dict[str, dict[str, float | None]],
    eligibility: dict[str, str],
    *,
    units: dict[str, str | None] | None = None,
    currencies: dict[str, str] | None = None,
) -> dict[str, Any]:
    units = units or {}
    eligible = [c for c in candidates if eligibility.get(c) == "eligible"]
    excluded = {c: eligibility.get(c, "unknown") for c in candidates if c not in eligible}
    notes: list[str] = []
    if currencies is not None and any(o["quantity"] == "cost" for o in objectives):
        cur = {currencies.get(c) for c in eligible}
        if None in cur or len(cur) > 1:
            notes.append(
                "cost is not compared: not every eligible candidate has a supplied cost in one "
                "currency (no price is estimated)"
            )
            objectives = [o for o in objectives if o["quantity"] != "cost"]
    criteria: list[dict[str, Any]] = []
    for o in objectives:
        vals = {c: values.get(c, {}).get(o["quantity"]) for c in candidates}
        known = {c: v for c, v in vals.items() if v is not None and c in eligible}
        best: list[str] = []
        if known:
            target = (min if o["direction"] == "minimize" else max)(known.values())
            best = [c for c, v in known.items() if v == target]
        criteria.append(
            {
                "id": o["id"],
                "quantity": o["quantity"],
                "direction": o["direction"],
                "weight": o.get("weight"),
                "unit": units.get(o["quantity"]),
                "values": vals,
                "best": best,
                "complete": all(vals[c] is not None for c in eligible),
            }
        )
    complete = [c for c in eligible if all(cr["values"][c] is not None for cr in criteria)]
    incomplete = [c for c in eligible if c not in complete]
    for c in incomplete:
        missing = [cr["quantity"] for cr in criteria if cr["values"][c] is None]
        notes.append(f"{c} has no value for {', '.join(missing)}; it is not ranked")

    def dominates(a: str, b: str) -> bool:
        better = False
        for cr in criteria:
            va, vb = cr["values"][a], cr["values"][b]
            if _better(vb, va, cr["direction"]):
                return False
            if _better(va, vb, cr["direction"]):
                better = True
        return better

    pareto = (
        [c for c in complete if not any(dominates(o, c) for o in complete if o != c)]
        if criteria
        else []
    )
    trade_offs: list[dict[str, Any]] = []
    for a, b in combinations(complete, 2):
        a_b = [
            cr["quantity"]
            for cr in criteria
            if _better(cr["values"][a], cr["values"][b], cr["direction"])
        ]
        b_a = [
            cr["quantity"]
            for cr in criteria
            if _better(cr["values"][b], cr["values"][a], cr["direction"])
        ]
        if a_b and b_a:
            trade_offs.append({"a": a, "b": b, "a_better_on": a_b, "b_better_on": b_a})
    scores: dict[str, float] = {}
    selection: dict[str, Any]
    weights = [cr["weight"] for cr in criteria]
    if not criteria:
        selection = {"status": "not_selected", "reason": "no objectives (criteria) were defined"}
    elif not eligible:
        selection = {
            "status": "not_selected",
            "reason": "no candidate satisfies every hard condition with all conditions known",
        }
    elif len(eligible) == 1:
        selection = {
            "status": "sole_eligible",
            "candidate": eligible[0],
            "reason": "the only candidate satisfying every hard condition; no ranking was needed "
            "or made",
        }
    elif len(criteria) > 1 and any(w is None for w in weights):
        selection = {
            "status": "not_selected",
            "reason": "several objectives without explicit weights: the Pareto set and the "
            "trade-offs are reported instead of a winner",
        }
    elif len(criteria) > 1 and sum(w or 0 for w in weights) <= 0:
        selection = {"status": "not_selected", "reason": "all objective weights are zero"}
    elif len(complete) < 2:
        selection = {
            "status": "not_selected",
            "reason": "fewer than two eligible candidates have a value for every criterion",
        }
    else:
        total = sum((cr["weight"] if cr["weight"] is not None else 1.0) for cr in criteria)
        for c in complete:
            s = 0.0
            for cr in criteria:
                w = cr["weight"] if cr["weight"] is not None else 1.0
                col = [cr["values"][x] for x in complete]
                lo, hi = min(col), max(col)
                v = cr["values"][c]
                if hi == lo:
                    n = 1.0
                elif cr["direction"] == "minimize":
                    n = (hi - v) / (hi - lo)
                else:
                    n = (v - lo) / (hi - lo)
                s += w * n
            scores[c] = round(s / total, 6)
        ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
        margin = ranked[0][1] - ranked[1][1]
        if margin <= TIE:
            selection = {
                "status": "tie",
                "candidates": [c for c, s in ranked if ranked[0][1] - s <= TIE],
                "margin": round(margin, 6),
                "reason": f"the best weighted scores differ by {margin:.3f} (<= {TIE}); no winner",
            }
        else:
            selection = {
                "status": "selected",
                "candidate": ranked[0][0],
                "margin": round(margin, 6),
                "reason": "highest weighted score over the stated criteria among the eligible "
                "candidates" + ("" if len(criteria) > 1 else " (single criterion)"),
            }
    return {
        "criteria": criteria,
        "eligible": eligible,
        "excluded": excluded,
        "pareto": pareto,
        "scores": scores,
        "ranking": [c for c, _ in sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))],
        "selection": selection,
        "trade_offs": trade_offs[:20],
        "method": "min-max normalisation per criterion over the eligible candidates; weighted "
        "mean; Pareto dominance on all criteria",
        "notes": notes,
        "scope": "a comparison within the stated model and criteria; it does not establish that "
        "any design is feasible or safe",
    }
