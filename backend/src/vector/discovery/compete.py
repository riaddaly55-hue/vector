"""Hypothesis competition (Day 18): compare explanations, find what would tell them apart.

For a group (or any chosen set) of hypotheses it reports, per hypothesis:
* **explanatory coverage**: the recorded items it accounts for (supporting or compatible),
  those it conflicts with, and those it leaves unexplained among the items about its
  variables;
* **consistency**: conflicts with established/source-supported items and with its own
  competitors' verified evidence;
* the **evidence balance** of recorded evidence (computational and empirical kept apart).

For every pair it lists **discriminating predictions** (predictions on the same observable
with different expected outcomes) and **shared predictions** (which cannot discriminate:
confirming one does not favour it over the other), then designs **discriminating tests**: the
planned step of each competitor that measures the same thing, with an outcome table saying
which result favours which hypothesis. A pair with no discriminating prediction is reported
as *not distinguishable with the recorded predictions* rather than forced apart.
"""

from __future__ import annotations

from itertools import combinations
from typing import Any

from vector.discovery.evidence import VERIFIED
from vector.discovery.knowledge import EVIDENTIAL

SCHEMA = "discovery.competition.v1"
NOTE = (
    "Comparison by explicit rules over recorded items, predictions and evidence. It ranks "
    "nothing as true; it shows where the competitors differ and what observation would favour "
    "one over another."
)


def _observable(p: dict[str, Any]) -> tuple[Any, ...] | None:
    k = p.get("kind")
    if k == "sign":
        return ("sign", *sorted(p["variables"][:2]))
    if k == "model_fit":
        return ("model_fit", p.get("model"))
    if k in ("replication", "assumption_check"):
        return (k, *sorted(p.get("items", [])))
    if k == "measurement_agreement":
        return ("measurement_agreement", p.get("quantity"), *sorted(p.get("items", [])))
    if k == "condition_dependence":
        return ("condition_dependence", *sorted(p.get("items", [])))
    if k == "models_distinct":
        return ("models_distinct", *sorted(p.get("models", [])))
    if k == "semantic":
        return ("semantic", *sorted(p.get("variables", [])), p.get("observable"))
    return None


def _expect(p: dict[str, Any]) -> str:
    return str(p.get("expected") or "holds")


def coverage(h: dict[str, Any], kmap: dict[str, Any]) -> dict[str, Any]:
    items = {i["id"]: i for i in kmap["items"]}
    vs = set(h.get("variables", []))
    about = [
        i["id"]
        for i in kmap["items"]
        if i["kind"] in EVIDENTIAL and vs and len(vs & set(i["variables"])) >= min(2, len(vs))
    ]
    explains = sorted(set(h.get("supporting", [])) | set(h.get("compatible_with", [])))
    conflicts = sorted(set(h.get("conflicting", [])))
    unexplained = [i for i in about if i not in explains and i not in conflicts]
    evidential_conflicts = [i for i in conflicts if items.get(i, {}).get("kind") in EVIDENTIAL]
    return {
        "explains": explains,
        "conflicts_with": conflicts,
        "unexplained": unexplained,
        "relevant_items": about,
        "coverage_ratio": None
        if not about
        else round(len(set(explains) & set(about)) / len(about), 3),
        "evidential_conflicts": evidential_conflicts,
    }


def balance(h: dict[str, Any], evidence: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, dict[str, list[str]]] = {
        "computational": {"supports": [], "contradicts": [], "other": []},
        "empirical": {"supports": [], "contradicts": [], "other": []},
    }
    for e in evidence:
        if e["hypothesis"] != h["id"]:
            continue
        side = "computational" if e.get("computational") else "empirical"
        good = (
            e.get("tool_status") == "completed" and e.get("verification_status") in VERIFIED
            if side == "computational"
            else e.get("source") in ("source", "measurement")
        )
        key = e["outcome"] if e["outcome"] in ("supports", "contradicts") and good else "other"
        out[side][key].append(e["id"])
    return out


def _step_for(plan: dict[str, Any] | None, n: int) -> dict[str, Any] | None:
    steps: list[dict[str, Any]] = (plan or {}).get("steps", [])
    for s in steps:
        if s.get("prediction") == n and s.get("role") == "test":
            return s
    for s in steps:
        if s.get("prediction") == n:
            return s
    return None


def discriminate(h1: dict[str, Any], h2: dict[str, Any], plans: dict[str, Any]) -> dict[str, Any]:
    def index(h: dict[str, Any]) -> dict[tuple[Any, ...], tuple[int, dict[str, Any]]]:
        out: dict[tuple[Any, ...], tuple[int, dict[str, Any]]] = {}
        for n, p in enumerate(h.get("predictions", [])):
            key = _observable(p)
            if key is not None:
                out[key] = (n, p)
        return out

    p1, p2 = index(h1), index(h2)
    discriminating: list[dict[str, Any]] = []
    shared: list[dict[str, Any]] = []
    tests: list[dict[str, Any]] = []
    for key in p1.keys() & p2.keys():
        (n1, a), (n2, b) = p1[key], p2[key]
        if _expect(a) == _expect(b):
            shared.append({"observable": list(key), "statement": a["statement"]})
            continue
        discriminating.append(
            {
                "observable": list(key),
                h1["id"]: {"expected": _expect(a), "statement": a["statement"]},
                h2["id"]: {"expected": _expect(b), "statement": b["statement"]},
            }
        )
        s1, s2 = _step_for(plans.get(h1["id"]), n1), _step_for(plans.get(h2["id"]), n2)
        step = s1 or s2
        tests.append(
            {
                "observable": list(key),
                "method": (step or {}).get("method"),
                "tool": (step or {}).get("tool"),
                "executable": bool(step and step.get("executable")),
                "steps": {h1["id"]: (s1 or {}).get("id"), h2["id"]: (s2 or {}).get("id")},
                "evidence_needed": (step or {}).get("evidence_needed"),
                "outcomes": [
                    {"if": (s1 or {}).get("supports_if") or a["statement"], "favours": h1["id"]},
                    {"if": (s2 or {}).get("supports_if") or b["statement"], "favours": h2["id"]},
                ],
                "note": "a single test favours one competitor over the other; it does not "
                "establish the favoured one",
            }
        )
    only1 = [p1[k][1]["statement"] for k in p1.keys() - p2.keys()]
    only2 = [p2[k][1]["statement"] for k in p2.keys() - p1.keys()]
    return {
        "pair": [h1["id"], h2["id"]],
        "discriminating_predictions": discriminating,
        "shared_predictions": shared,
        "unique_predictions": {h1["id"]: only1[:6], h2["id"]: only2[:6]},
        "tests": tests,
        "distinguishable": bool(discriminating),
        "note": None
        if discriminating
        else "not distinguishable with the recorded predictions: a confirmed shared prediction "
        "favours neither",
    }


def compare(state: dict[str, Any], ids: list[str]) -> dict[str, Any]:
    hs = [h for h in state["hypotheses"] if h["id"] in ids]
    kmap = state["knowledge_map"]
    rows = []
    for h in hs:
        ev = state.get("evaluations", {}).get(h["id"], {})
        rows.append(
            {
                "id": h["id"],
                "statement": h["statement"],
                "status": h["status"],
                "origin": h.get("origin", "rules"),
                "coverage": coverage(h, kmap),
                "evidence": balance(h, state.get("evidence", [])),
                "classification": ev.get("classification"),
                "heuristic_score": ev.get("heuristic_score"),
                "consistency": "conflicts with evidential items"
                if coverage(h, kmap)["evidential_conflicts"]
                else "no recorded conflict",
            }
        )
    pairs = [discriminate(a, b, state.get("plans", {})) for a, b in combinations(hs, 2)]
    executable = [t for p in pairs for t in p["tests"] if t["executable"]]
    return {
        "schema": SCHEMA,
        "hypotheses": rows,
        "pairs": pairs,
        "recommended_tests": executable[:10]
        + [t for p in pairs for t in p["tests"] if not t["executable"]][:10],
        "undistinguishable_pairs": [p["pair"] for p in pairs if not p["distinguishable"]],
        "resolved": False,
        "note": NOTE,
    }


def compare_group(state: dict[str, Any], group: str) -> dict[str, Any]:
    g = next((x for x in state["groups"] if x["id"] == group), None)
    if g is None:
        raise KeyError(group)
    return {"group": group, "question": g["question"], **compare(state, g["members"])}


def model_discrimination(
    spec: dict[str, Any], models: list[str], points: int = 25
) -> dict[str, Any]:
    """Arguments for evaluating competing algebraic models of one target over the recorded
    input range (``science.evaluate_model``), to find where their predictions differ by more
    than the tolerance: the conditions under which a measurement would discriminate them."""
    ms = [m for m in spec.get("models", []) if m["id"] in models and m["kind"] == "algebraic"]
    if len(ms) < 2 or len({m["target"] for m in ms}) != 1:
        return {"reason": "needs two or more algebraic models of the same target"}
    from vector.discovery.investigate import substitute

    inputs: list[str] = []
    for m in ms:
        names = [n for n in _names(m["expression"]) if n not in m["parameters"]]
        inputs.extend(x for x in names if x not in inputs)
    ranges: dict[str, tuple[float, float]] = {}
    for x in inputs:
        vals = [
            v for d in spec.get("datasets", []) for v in d["columns"].get(x, []) if v is not None
        ]
        if len(vals) < 2:
            return {"reason": f"no recorded range for input {x}"}
        ranges[x] = (min(vals), max(vals))
    if len(inputs) != 1:
        return {"reason": "discrimination scan supports models of one input variable"}
    x = inputs[0]
    lo, hi = ranges[x]
    grid = [lo + (hi - lo) * i / (points - 1) for i in range(points)]
    defs = [
        {"name": f"p_{m['id']}"[:24], "expression": substitute(m["expression"], m["parameters"])}
        for m in ms
    ]
    return {
        "reason": None,
        "input": x,
        "range": [lo, hi],
        "args": {
            "definitions": defs,
            "cases": [{"id": f"c{i}", "values": {x: v}} for i, v in enumerate(grid)],
        },
        "models": [m["id"] for m in ms],
        "tolerance": spec.get("tolerance", 0.05),
    }


def _names(expr: str) -> list[str]:
    import re

    funcs = {"sin", "cos", "tan", "exp", "log", "ln", "sqrt", "abs", "pi", "e", "min", "max"}
    return list(
        dict.fromkeys(n for n in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", expr) if n not in funcs)
    )


def interpret_discrimination(result: dict[str, Any], scan: dict[str, Any]) -> dict[str, Any]:
    """Where do the evaluated models differ by more than the relative tolerance?"""
    tol = float(scan["tolerance"])
    keys = [f"p_{m}"[:24] for m in scan["models"]]
    xs = {c["id"]: c["values"][scan["input"]] for c in scan["args"]["cases"]}
    differ = []
    for c in result.get("cases", []):
        vals = [c.get("values", {}).get(k) for k in keys]
        if any(v is None for v in vals):
            continue
        nums = [float(v) for v in vals if v is not None]
        hi, lo = max(nums), min(nums)
        scale = max(abs(hi), abs(lo), 1e-12)
        if (hi - lo) / scale > tol:
            differ.append(
                {"x": xs.get(c["id"]), "predictions": dict(zip(scan["models"], vals, strict=True))}
            )
    return {
        "input": scan["input"],
        "differ_at": differ,
        "discriminating_range": [differ[0]["x"], differ[-1]["x"]] if differ else None,
        "distinguishable_within_range": bool(differ),
        "basis": f"relative difference above {tol:g} at {len(differ)} of "
        f"{len(scan['args']['cases'])} points in the recorded range of {scan['input']}",
    }
