"""Causal reasoning (Day 18): association is not causation, and this module says which one the
recorded evidence can support.

For every variable pair the project states something about, it sorts the evidence by how it
was obtained (``design``: experimental, observational, computational, theoretical, review, or
unstated), decides the association status from evidential items and verified computations,
and assigns a *causal status*:

* ``no_evidence``: nothing evidential about the pair;
* ``no_association``: the evidential records show no association;
* ``association_only``: an association is recorded; nothing shows the direction or rules
  out a common cause;
* ``association_with_mechanism``: as above, and a stated model links the pair (a model is a
  proposal, not evidence);
* ``interventional_support``: an experimental item (the factor was manipulated) records the
  effect; still only within its conditions;
* ``contested``: experimental or associational records disagree.

A causal reading is *allowed* only for ``interventional_support``. The explicit causal
assumptions (temporal order, no unmeasured confounding, no reverse causation, no selection
bias, valid measurement, no extrapolation) are listed with their status for each pair;
third variables linked to both members of a pair are listed as potential confounders (or
mediators: the data alone cannot tell which). ``confounding_steps`` plans a check of one
candidate on a dataset that measures all three variables: three correlations and the partial
correlation, each a separate tool call.
"""

from __future__ import annotations

import re
from itertools import combinations
from typing import Any

from vector.discovery.evidence import VERIFIED
from vector.discovery.knowledge import EVIDENTIAL

SCHEMA = "discovery.causal.v1"
R_MIN = 0.3  # same threshold as the planner's sign rule
CAUSAL_WORDS = re.compile(
    r"\b(causes?|caused|causal|leads? to|led to|results? in|drives?|induces?|due to|because of|"
    r"responsible for|effect of|affects?|influences?|produces?|triggers?)\b|"
    r"يسبب|تسبب|يؤدي إلى|تؤدي إلى|بسبب|نتيجة ل|مسؤول عن|يؤثر|تؤثر|تأثير",
    re.I,
)
NOTE = (
    "Correlation alone never establishes causation. A causal reading is allowed only where an "
    "experimental record (the factor was manipulated) supports it, and then only within that "
    "experiment's conditions."
)
ASSUMPTIONS = (
    ("CA1", "temporal_order", "the factor changes before the outcome"),
    ("CA2", "no_unmeasured_confounding", "no unmeasured common cause of factor and outcome"),
    ("CA3", "no_reverse_causation", "the outcome does not drive the factor"),
    (
        "CA4",
        "no_selection_bias",
        "the data were not selected on the outcome or a consequence of it",
    ),
    ("CA5", "valid_measurement", "factor and outcome are measured validly and reliably"),
    ("CA6", "no_extrapolation", "the relationship holds within the recorded conditions only"),
)


def _pair_items(kmap: dict[str, Any], a: str, b: str) -> list[dict[str, Any]]:
    return [i for i in kmap["items"] if {a, b} <= set(i["variables"])]


def _sign_pairs(h: dict[str, Any]) -> list[tuple[str, str, str]]:
    return [
        (*sorted(p["variables"][:2]), p["expected"])
        for p in h.get("predictions", [])
        if p.get("kind") == "sign" and len(p.get("variables", [])) == 2
    ]


def pairs(state: dict[str, Any]) -> list[tuple[str, str]]:
    out: dict[tuple[str, str], None] = {}
    for r in state["knowledge_map"]["relations"]:
        out[(r["variables"][0], r["variables"][1])] = None
    for h in state["hypotheses"]:
        for a, b, _ in _sign_pairs(h):
            out[(a, b)] = None
    for m in state["knowledge_map"]["models"]:
        for x in m["inputs"]:
            if x != m["target"]:
                lo, hi = sorted((x, m["target"]))
                out[(lo, hi)] = None
    return list(out)


def _association(
    state: dict[str, Any], a: str, b: str, items: list[dict[str, Any]]
) -> dict[str, Any]:
    present, absent = [], []
    for i in items:
        if i["kind"] in EVIDENTIAL:
            if i["polarity"] in ("increase", "decrease"):
                present.append(i["id"])
            elif i["polarity"] == "null":
                absent.append(i["id"])
    hyps = {h["id"]: h for h in state["hypotheses"]}
    for e in state.get("evidence", []):
        if not (e.get("computational") and e.get("verification_status") in VERIFIED):
            continue
        if e.get("method") != "statistics" or e["outcome"] not in ("supports", "contradicts"):
            continue
        h = hyps.get(e["hypothesis"])
        for x, y, expected in _sign_pairs(h) if h else []:
            if (x, y) != (a, b):
                continue
            says_present = (expected != "none") == (e["outcome"] == "supports")
            (present if says_present else absent).append(e["id"])
    status = (
        "contested"
        if present and absent
        else "present"
        if present
        else "absent"
        if absent
        else "unknown"
    )
    return {"status": status, "present": present, "absent": absent}


def _designs(
    spec: dict[str, Any], items: list[dict[str, Any]], a: str, b: str
) -> dict[str, list[str]]:
    by: dict[str, list[str]] = {
        "experimental": [],
        "observational": [],
        "computational": [],
        "theoretical": [],
        "review": [],
        "unstated": [],
    }
    for i in items:
        if i["kind"] in EVIDENTIAL:
            by[i.get("design") or "unstated"].append(i["id"])
    for d in spec.get("datasets", []):
        if {a, b} <= set(d["columns"]):
            by[d.get("design") or "unstated"].append(d["id"])
    return by


def _confounders(state: dict[str, Any], a: str, b: str) -> list[dict[str, Any]]:
    linked: dict[str, set[str]] = {}
    for r in state["knowledge_map"]["relations"]:
        x, y = r["variables"][:2]
        for v, other in ((x, y), (y, x)):
            linked.setdefault(v, set()).add(other)
    out: list[dict[str, Any]] = []
    spec = state["spec"]
    for c in sorted((linked.get(a, set()) & linked.get(b, set())) - {a, b}):
        out.append({"variable": c, "basis": "the project relates it to both", "datasets": []})
    for d in spec.get("datasets", []):
        cols = set(d["columns"])
        if {a, b} <= cols:
            for c in sorted(cols - {a, b}):
                e: dict[str, Any] | None = next((x for x in out if x["variable"] == c), None)
                if e is None:
                    e = {"variable": c, "basis": "measured alongside both", "datasets": []}
                    out.append(e)
                e["datasets"].append(d["id"])
    for x in out:
        x["adjustable"] = bool(x["datasets"])
        x["role"] = "confounder or mediator (the data alone cannot tell which)"
    return out[:12]


def _assumptions(
    designs: dict[str, list[str]], confounders: list[dict[str, Any]], items: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    exp = bool(designs["experimental"])
    with_unc = any(
        m.get("uncertainty") is not None for i in items for m in i.get("measurements", [])
    )
    status = {
        "temporal_order": ("addressed", "an intervention precedes the outcome by design")
        if exp
        else ("assumed", "no record establishes the order"),
        "no_unmeasured_confounding": (
            "partially_addressed",
            "manipulation controls for confounders only if assignment was randomised",
        )
        if exp
        else (
            "partially_addressed",
            "measured candidates exist and can be adjusted for; unmeasured ones cannot",
        )
        if any(c["adjustable"] for c in confounders)
        else ("assumed", "nothing rules out a common cause"),
        "no_reverse_causation": ("addressed", "the factor was manipulated")
        if exp
        else ("assumed", "observational association is symmetric"),
        "no_selection_bias": ("assumed", "sampling is not recorded"),
        "valid_measurement": ("partially_addressed", "uncertainties are recorded")
        if with_unc
        else ("assumed", "no uncertainty or method is recorded"),
        "no_extrapolation": ("assumed", "conclusions are limited to the recorded conditions"),
    }
    return [
        {"id": cid, "name": name, "text": text, "status": status[name][0], "basis": status[name][1]}
        for cid, name, text in ASSUMPTIONS
    ]


def _status(
    designs: dict[str, list[str]],
    assoc: dict[str, Any],
    items: list[dict[str, Any]],
    mechanisms: list[str],
) -> tuple[str, str]:
    exp_items = [i for i in items if i["id"] in designs["experimental"]]
    exp_pol = {
        i["polarity"] for i in exp_items if i["polarity"] in ("increase", "decrease", "null")
    }
    if len(exp_pol) > 1:
        return "contested", "experimental records disagree"
    if exp_pol & {"increase", "decrease"}:
        return (
            "interventional_support",
            f"experimental record(s) {', '.join(i['id'] for i in exp_items)} manipulated the "
            "factor; a causal reading is supported within their conditions only",
        )
    if assoc["status"] == "contested":
        return "contested", "association evidence disagrees"
    if assoc["status"] == "present":
        if mechanisms:
            return (
                "association_with_mechanism",
                f"association recorded and model(s) {', '.join(mechanisms)} propose a mechanism; "
                "a model is a proposal, not evidence of causation",
            )
        return "association_only", "association recorded; no experiment, so no causal reading"
    if assoc["status"] == "absent":
        return "no_association", "the evidential records show no association"
    return "no_evidence", "nothing evidential about this pair"


def analyse(state: dict[str, Any]) -> dict[str, Any]:
    kmap = state["knowledge_map"]
    spec = state["spec"]
    out: list[dict[str, Any]] = []
    for a, b in pairs(state)[:60]:
        items = _pair_items(kmap, a, b)
        designs = _designs(spec, items, a, b)
        assoc = _association(state, a, b, items)
        mechanisms = [m["id"] for m in kmap["models"] if {a, b} <= {m["target"], *m["inputs"]}]
        conf = _confounders(state, a, b)
        status, basis = _status(designs, assoc, items, mechanisms)
        alternatives = []
        if status != "interventional_support":
            alternatives.append(
                {"kind": "reverse_causation", "text": f"{b} may drive {a} rather than the reverse"}
            )
        if conf:
            alternatives.append(
                {
                    "kind": "third_variable",
                    "text": "common cause or mediator: "
                    + ", ".join(c["variable"] for c in conf[:6]),
                }
            )
        elif status != "interventional_support":
            alternatives.append(
                {"kind": "unmeasured_confounding", "text": "an unrecorded common cause"}
            )
        alternatives += [
            {
                "kind": "selection_bias",
                "text": "how the cases were selected may create the pattern",
            },
            {"kind": "chance", "text": "a small or single sample may show a spurious pattern"},
            {"kind": "measurement_artifact", "text": "a shared measurement error may couple them"},
        ]
        out.append(
            {
                "pair": [a, b],
                "items": [i["id"] for i in items],
                "designs": designs,
                "association": assoc,
                "mechanisms": mechanisms,
                "causal_status": status,
                "basis": basis,
                "causal_claim_allowed": status == "interventional_support",
                "potential_confounders": conf,
                "assumptions": _assumptions(designs, conf, items),
                "alternative_explanations": alternatives,
            }
        )
    by_pair: dict[tuple[str, ...], dict[str, Any]] = {tuple(x["pair"]): x for x in out}
    warnings = overreach(state, by_pair)
    return {
        "schema": SCHEMA,
        "pairs": out,
        "warnings": warnings,
        "note": NOTE,
    }


def overreach(
    state: dict[str, Any], by_pair: dict[tuple[str, ...], dict[str, Any]]
) -> list[dict[str, Any]]:
    """Statements with causal wording whose pair has no interventional support."""
    out = []
    sources: list[tuple[str, str, list[str]]] = [
        (i["id"], i["statement"], i["variables"]) for i in state["knowledge_map"]["items"]
    ] + [(h["id"], h["statement"], h.get("variables", [])) for h in state["hypotheses"]]
    for sid, text, variables in sources:
        if not CAUSAL_WORDS.search(text):
            continue
        for a, b in combinations(sorted(set(variables)), 2):
            p = by_pair.get((a, b))
            if p is not None and not p["causal_claim_allowed"]:
                out.append(
                    {
                        "source": sid,
                        "pair": [a, b],
                        "text": text[:300],
                        "causal_status": p["causal_status"],
                        "issue": "causal wording without interventional evidence",
                    }
                )
    return out[:60]


def pair_analysis(state: dict[str, Any], a: str, b: str) -> dict[str, Any] | None:
    key = tuple(sorted((a, b)))
    return next((p for p in analyse(state)["pairs"] if tuple(p["pair"]) == key), None)


# ---- confounder check (computation through the tool service) ---------------------------------


def _rows(columns: dict[str, list[float | None]], names: list[str]) -> list[int]:
    n = len(next(iter(columns.values())))
    return [i for i in range(n) if all(columns[c][i] is not None for c in names)]


def confounding_steps(spec: dict[str, Any], a: str, b: str, c: str) -> dict[str, Any]:
    """Three correlation steps (``science.statistics``) on the rows complete for a, b and c,
    and the partial-correlation formula evaluated by ``science.evaluate_model`` once they are
    known. Refuses (``reason``) if no dataset has the three columns with at least 4 rows."""
    for d in spec.get("datasets", []):
        cols = d["columns"]
        if not {a, b, c} <= set(cols):
            continue
        rows = _rows(cols, [a, b, c])
        if len(rows) < 4:
            continue

        def corr(
            x: str, y: str, cols: dict[str, Any] = cols, rows: list[int] = rows
        ) -> dict[str, Any]:
            return {
                "analysis": "correlation",
                "x": [cols[x][i] for i in rows],
                "y": [cols[y][i] for i in rows],
            }

        return {
            "dataset": d["id"],
            "rows": len(rows),
            "correlations": {
                "rab": corr(a, b),
                "rac": corr(a, c),
                "rbc": corr(b, c),
            },
            "partial_expression": "(rab - rac*rbc)/sqrt((1 - rac^2)*(1 - rbc^2))",
            "reason": None,
        }
    return {
        "dataset": None,
        "reason": f"no dataset measures {a}, {b} and {c} together in at least 4 complete rows",
    }


def interpret_confounding(rab: float, partial: float | None, c: str) -> dict[str, Any]:
    """Decision rule stated in advance (R_MIN = 0.3). Never a causal conclusion."""
    if partial is None:
        return {"outcome": "inconclusive", "basis": "the partial correlation is undefined"}
    if abs(rab) < R_MIN:
        return {
            "outcome": "no_association_to_explain",
            "basis": f"|r| = {abs(rab):.3g} < {R_MIN}: there is little association to explain",
        }
    if abs(partial) < R_MIN:
        return {
            "outcome": "explained_by_third_variable",
            "basis": f"r = {rab:.3g} falls to {partial:.3g} after adjusting for {c}: consistent "
            f"with {c} being a common cause or a mediator",
        }
    if (partial > 0) == (rab > 0):
        return {
            "outcome": "persists_after_adjustment",
            "basis": f"r = {rab:.3g}, {partial:.3g} after adjusting for {c}: {c} does not explain "
            "the association; other unmeasured confounders are not ruled out and causation is "
            "not shown",
        }
    return {
        "outcome": "reverses_after_adjustment",
        "basis": f"r = {rab:.3g} reverses to {partial:.3g} after adjusting for {c} "
        "(a Simpson-type pattern): the unadjusted association is misleading",
    }
