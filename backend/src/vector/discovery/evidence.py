"""Interpretation of computation results as evidence, by the rule fixed in the plan.

An evidence record states the outcome (``supports`` / ``contradicts`` / ``inconclusive`` /
``context`` / ``failed``), the values it rests on, the tool record ids and the verification
status of the computation. Computational evidence is labelled as such: it shows what a model
or dataset implies, not that the world behaves that way.
"""

from __future__ import annotations

import math
from typing import Any

from vector.discovery import COMPUTATION_NOTE
from vector.discovery.investigate import (
    ALPHA,
    FIT_CONTRADICT,
    FIT_SUPPORT,
    PRED,
    R_MIN,
)

VERIFIED = ("numerically_verified", "symbolically_verified")


def _num(v: Any) -> float | None:
    return float(v) if isinstance(v, int | float) and math.isfinite(v) else None


def interpret(step: dict[str, Any], rec: dict[str, Any]) -> dict[str, Any]:
    out = rec.get("output") or {}
    result = out.get("result")
    if result is None and step["role"] == "context" and rec.get("status") == "completed":
        result = out  # engineering/programming tools return their summary directly
    verification = (out.get("verification") or {}).get("status")
    base = {
        "step": step["id"],
        "method": step["method"],
        "tool": step["tool"],
        "execution_id": rec.get("execution_id"),
        "computation_id": out.get("computation_id"),
        "tool_status": rec.get("status"),
        "verification_status": verification,
        "computational": True,
        "source": "computation",
        "note": COMPUTATION_NOTE,
    }
    if rec.get("status") != "completed" or result is None:
        err = rec.get("error") or {}
        return {
            **base,
            "outcome": "failed",
            "basis": f"the tool call ended {rec.get('status')}: "
            f"{err.get('code', '')} {str(err.get('message', ''))[:200]}".strip(),
        }
    if step["role"] == "context":
        return {
            **base,
            "outcome": "context",
            "basis": "context only; not evidence for or against the hypothesis",
            "values": _context_values(step, result),
        }
    try:
        if step["method"] == "statistics":
            outcome, basis, values = _sign(step, result)
        elif step["method"] == "model_evaluation":
            outcome, basis, values = _fit(step, _model_pred(result))
        elif step["method"] == "simulation":
            outcome, basis, values = _fit(step, _sim_pred(step, result))
        elif step["method"] == "symbolic_equivalence":
            eq = result.get("equivalent")
            values = {"equivalent": eq, "basis": result.get("basis")}
            if eq is True:
                outcome, basis = "contradicts", "the models are symbolically equivalent"
            elif eq is False:
                outcome, basis = (
                    "supports",
                    "the models are not equivalent"
                    + (
                        f" (counterexample {result.get('counterexample')})"
                        if result.get("counterexample")
                        else ""
                    ),
                )
            else:
                outcome, basis = "inconclusive", "equivalence could not be decided"
        else:
            outcome, basis, values = "inconclusive", "no interpretation rule", {}
    except (KeyError, TypeError, ValueError) as exc:  # unexpected result shape
        outcome, basis, values = "inconclusive", f"result not interpretable: {exc}", {}
    if outcome in ("supports", "contradicts") and verification not in VERIFIED:
        basis += f" (verification status '{verification}': not independently verified)"
    return {
        **base,
        "outcome": outcome,
        "basis": basis,
        "values": values,
        "rule": step["supports_if"]
        if outcome == "supports"
        else step["contradicts_if"]
        if outcome == "contradicts"
        else None,
    }


def _sign(step: dict[str, Any], result: dict[str, Any]) -> tuple[str, str, dict[str, Any]]:
    d = result["descriptive"]
    r = _num(d.get("pearson_r"))
    inference = result.get("inference")  # a note string, not a dict, when SciPy is absent
    p = _num(inference.get("pearson_p_value")) if isinstance(inference, dict) else None
    values = {
        "pearson_r": r,
        "spearman_rho": _num(d.get("spearman_rho")),
        "n_pairs": d.get("n_pairs"),
        "p_value": p,
        "r_min": R_MIN,
        "alpha": ALPHA,
    }
    if r is None:
        return "inconclusive", "correlation undefined", values
    significant = p is None or p < ALPHA
    present = abs(r) >= R_MIN and significant
    sign = "positive" if r > 0 else "negative"
    expected = step["expected"]
    desc = f"r = {r:.3g}" + (f", p = {p:.3g}" if p is not None else ", no p-value (SciPy absent)")
    if expected == "none":
        if not present and (p is None or p >= ALPHA) and abs(r) < R_MIN:
            return "supports", f"{desc}: no association detected (weak support)", values
        if present:
            return "contradicts", f"{desc}: an association is present", values
        return "inconclusive", f"{desc}: neither clearly present nor absent", values
    if present and sign == expected:
        return "supports", f"{desc}: {sign} association", values
    if present and sign != expected:
        return "contradicts", f"{desc}: {sign} association, opposite to the prediction", values
    return (
        "inconclusive",
        f"{desc}: below the stated threshold |r| ≥ {R_MIN}"
        + (f" or p ≥ {ALPHA}" if p is not None else ""),
        values,
    )


def _model_pred(result: dict[str, Any]) -> dict[str, float | None]:
    return {c["id"]: _num((c.get("values") or {}).get(PRED)) for c in result["cases"]}


def _sim_pred(step: dict[str, Any], result: dict[str, Any]) -> dict[str, float | None]:
    ts = [float(t) for t in result["t"]]
    series = result["states"].get(step["target"]) or []
    out: dict[str, float | None] = {}
    for key in step["observed"]:
        t = float(key)
        j = min(range(len(ts)), key=lambda k: abs(ts[k] - t))
        close = abs(ts[j] - t) <= 1e-9 * max(1.0, abs(t))
        out[key] = _num(series[j]) if close and j < len(series) else None
    return out


def _fit(step: dict[str, Any], pred: dict[str, float | None]) -> tuple[str, str, dict[str, Any]]:
    tol = float(step["tolerance"])
    rows = []
    for cid, obs in step["observed"].items():
        pv = pred.get(cid)
        if pv is None or obs is None:
            rows.append({"case": cid, "observed": obs, "predicted": pv, "within": None})
            continue
        rel = abs(pv - obs) / max(abs(obs), 1e-12)
        rows.append(
            {
                "case": cid,
                "observed": obs,
                "predicted": pv,
                "relative_error": rel,
                "within": rel <= tol,
            }
        )
    compared = [r for r in rows if r["within"] is not None]
    values: dict[str, Any] = {"cases": rows[:50], "compared": len(compared), "tolerance": tol}
    if not compared:
        return "inconclusive", "no case could be compared", values
    share = sum(1 for r in compared if r["within"]) / len(compared)
    errs = [r["relative_error"] for r in compared]
    values |= {
        "share_within": share,
        "max_relative_error": max(errs),
        "rms_relative_error": math.sqrt(sum(e * e for e in errs) / len(errs)),
    }
    misfit = step["supports_if"].startswith("fewer")
    desc = f"{share:.0%} of {len(compared)} case(s) within relative tolerance {tol:g}"
    fits = share >= FIT_SUPPORT
    fails = share < FIT_CONTRADICT
    if fits:
        return ("contradicts" if misfit else "supports"), desc, values
    if fails:
        return ("supports" if misfit else "contradicts"), desc, values
    return "inconclusive", desc, values


def _context_values(step: dict[str, Any], result: Any) -> dict[str, Any]:
    if step["method"] == "calculation":
        cases = result.get("cases") or [{}]
        return {"z": _num((cases[0].get("values") or {}).get("z"))}
    if isinstance(result, dict):
        return {
            k: result[k]
            for k in list(result)[:8]
            if isinstance(result[k], str | int | float | bool)
        }
    return {}
