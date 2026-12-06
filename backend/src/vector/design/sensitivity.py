"""Deterministic local sensitivity and one-at-a-time interval analysis.

For one evaluated configuration, every numeric input the chosen outputs depend on is varied
one at a time:

* **local sensitivity**: ``x (1 ± h)`` with ``h = 5 %``; the normalised coefficient
  ``S = (Δy / y) / (Δx / x)`` (central difference) says how strongly an output responds to a
  relative change of the input. An input equal to zero, or an output equal to zero, gets no
  normalised coefficient (the absolute slope is reported instead);
* **interval analysis**: when the input has a stated uncertainty, a valid range or (for a
  design variable) bounds, the output is computed at the low and high end. The spread is
  *one-at-a-time*: interactions are not covered and it is not a guaranteed bound.

Every interval keeps its basis (``measured``, ``stated``, ``assumed``, ``valid range`` or
``variable bounds``); an assumed spread is never labelled measured. The cases are computed by
``science.evaluate_model`` through the tool service.

High-impact unknowns: unknown parameters an output depends on block the analysis and are
listed first. High-impact assumptions: assumed or estimated inputs with ``|S| >= 0.5`` or
among the three largest. This is not a reliability or safety assessment.
"""

from __future__ import annotations

from typing import Any

from vector.design import model
from vector.design.evaluate import MAX_CASES, _defs

STEP = 0.05
MAX_INPUTS = 16
MAX_CONFIGS = 3
HIGH = 0.5
NOT_RELIABILITY = (
    "Local, one-at-a-time sensitivity of the model: it shows which inputs matter most in the "
    "model; it is not a reliability, safety or uncertainty-propagation result."
)


def _interval(spec: dict[str, Any], name: str, x_si: float) -> tuple[float, float, str] | None:
    for p in spec.get("parameters", []):
        if p["name"] != name:
            continue
        sc = model.scale_of(p.get("unit"))
        if sc is None:
            return None
        u = p.get("uncertainty")
        if u:
            if u["kind"] == "interval":
                return u["low"] * sc, u["high"] * sc, f"uncertainty ({u['basis']})"
            if u["kind"] == "relative":
                d = abs(x_si) * u["value"]
                return x_si - d, x_si + d, f"uncertainty ({u['basis']})"
            return x_si - u["value"] * sc, x_si + u["value"] * sc, f"uncertainty ({u['basis']})"
        if p.get("range"):
            return p["range"][0] * sc, p["range"][1] * sc, "valid range"
        return None
    for v in spec.get("variables", []):
        if v["name"] == name and v["kind"] == "continuous":
            sc = model.scale_of(v.get("unit"))
            if sc is None:
                return None
            return v["lower"] * sc, v["upper"] * sc, "variable bounds"
    return None


def _origin(spec: dict[str, Any], cfg: dict[str, Any], name: str) -> str:
    for p in cfg.get("option_parameters", []):
        if p["name"] == name:
            return str(p["origin"])
    for p in spec.get("parameters", []):
        if p["name"] == name:
            return str(p["origin"])
    return "design_variable"


def plan(
    spec: dict[str, Any], checks: dict[str, Any], cfg: dict[str, Any], outputs: list[str]
) -> dict[str, Any]:
    """The cases to compute, or why the analysis cannot be performed responsibly."""
    reasons: list[str] = []
    unknown = [
        p["name"]
        for p in spec.get("parameters", [])
        if p["origin"] == "unknown"
        and p["name"] in model.inputs_of(spec, outputs)
        and p["name"] not in cfg.get("inputs_si", {})
    ]
    if unknown:
        reasons.append("unknown inputs the outputs depend on: " + ", ".join(unknown))
    if cfg.get("status") != "evaluated":
        reasons.append(f"configuration {cfg['id']} has not been evaluated")
    if not outputs:
        reasons.append("no output named for the analysis")
    if reasons:
        return {
            "configuration": cfg["id"],
            "status": "cannot_be_performed_responsibly",
            "reasons": reasons,
            "high_impact_unknowns": unknown,
        }
    inputs = [
        n for n in model.inputs_of(spec, outputs) if isinstance(cfg["inputs_si"].get(n), float)
    ][:MAX_INPUTS]
    base = {n: cfg["inputs_si"][n] for n in model.inputs_of(spec)}
    cases = [{"id": "base", "values": dict(base)}]
    meta: dict[str, dict[str, Any]] = {}
    for n in inputs:
        x = base[n]
        meta[n] = {"value_si": x, "origin": _origin(spec, cfg, n)}
        if x != 0:
            cases.append({"id": f"{n}.minus", "values": {**base, n: x * (1 - STEP)}})
            cases.append({"id": f"{n}.plus", "values": {**base, n: x * (1 + STEP)}})
        else:
            meta[n]["note"] = "input is zero: no relative step"
        iv = _interval(spec, n, x)
        if iv:
            lo, hi, basis = iv
            meta[n]["interval"] = {"low_si": lo, "high_si": hi, "basis": basis}
            cases.append({"id": f"{n}.low", "values": {**base, n: lo}})
            cases.append({"id": f"{n}.high", "values": {**base, n: hi}})
    defs = _defs(spec, checks)
    batches = [
        {"definitions": defs, "cases": cases[i : i + MAX_CASES]}
        for i in range(0, len(cases), MAX_CASES)
    ]
    return {
        "configuration": cfg["id"],
        "status": "planned",
        "outputs": outputs,
        "inputs": meta,
        "batches": batches,
        "step": STEP,
    }


def analyse(p: dict[str, Any], results: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Coefficients, intervals and rankings from the computed cases ({case id: values})."""
    if p["status"] != "planned":
        return p
    base = results.get("base")
    if base is None:
        return {
            **p,
            "status": "failed",
            "reasons": ["the base case was not computed"],
            "batches": None,
        }
    per_output: dict[str, Any] = {}
    for o in p["outputs"]:
        y0 = base.get(o)
        if not isinstance(y0, int | float):
            per_output[o] = {"status": "not_computed"}
            continue
        rows = []
        for n, m in p["inputs"].items():
            row: dict[str, Any] = {"input": n, "origin": m["origin"], "value_si": m["value_si"]}
            ym, yp = results.get(f"{n}.minus", {}).get(o), results.get(f"{n}.plus", {}).get(o)
            if isinstance(ym, int | float) and isinstance(yp, int | float):
                dx = 2 * STEP * m["value_si"]
                row["slope_si"] = (yp - ym) / dx
                row["coefficient"] = ((yp - ym) / y0) / (2 * STEP) if y0 != 0 else None
            iv = m.get("interval")
            if iv:
                lo = results.get(f"{n}.low", {}).get(o)
                hi = results.get(f"{n}.high", {}).get(o)
                if isinstance(lo, int | float) and isinstance(hi, int | float):
                    row["output_interval_si"] = [min(lo, hi), max(lo, hi)]
                    row["interval_basis"] = iv["basis"]
            rows.append(row)
        ranked = sorted(
            rows,
            key=lambda r: -abs(r.get("coefficient") or 0.0),
        )
        top = [r["input"] for r in ranked[:3] if r.get("coefficient")]
        assumptions = [
            r["input"]
            for r in ranked
            if r["origin"] in ("assumed", "estimated")
            and r.get("coefficient") is not None
            and (abs(r["coefficient"]) >= HIGH or r["input"] in top)
        ]
        spans = [r["output_interval_si"] for r in rows if r.get("output_interval_si")]
        per_output[o] = {
            "status": "analysed",
            "base_si": y0,
            "ranking": ranked,
            "most_influential": top,
            "high_impact_assumptions": assumptions,
            "one_at_a_time_span_si": [min(s[0] for s in spans), max(s[1] for s in spans)]
            if spans
            else None,
            "span_bases": sorted({r["interval_basis"] for r in rows if r.get("interval_basis")}),
        }
    return {
        "configuration": p["configuration"],
        "status": "analysed",
        "outputs": per_output,
        "step": p["step"],
        "method": "central difference (±5 %) and one-at-a-time intervals",
        "statement": NOT_RELIABILITY,
        "limitations": [
            "one input varied at a time: interactions are not covered",
            "intervals with basis 'assumed' are assumptions, not measurements",
            "results describe the model, not the device",
        ],
    }
