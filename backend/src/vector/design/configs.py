"""Bounded generation of candidate configurations.

A configuration fixes every design variable: a level of each continuous or discrete variable,
and one option of each choice (a component or architecture alternative, which sets parameter
values with their own provenance). The full factorial is used when it has at most
``MAX_CONFIGS`` members; otherwise a deterministic reduced set is used (the centre point, each
variable swept one at a time, then the corners in a fixed order) and the number left out is
reported. Nothing outside the declared levels and options is generated.

Every configuration keeps its inputs: the variable values, the option labels, every parameter
an option set, and the assumed or estimated parameters it relies on. Before any computation, a
configuration is rejected when a hard constraint on a quantity it fixes directly (a variable or
a parameter) is violated; constraints on computed quantities are checked after evaluation.
"""

from __future__ import annotations

import itertools
from typing import Any

from vector.design import model
from vector.engineering import constraints as eng_constraints
from vector.engineering.spec import Condition

MAX_CONFIGS = 48
MAX_TOTAL = 96  # configurations of one design version, refinement rounds included
ASSUMED = ("assumed", "estimated")


def levels(v: dict[str, Any]) -> list[Any]:
    if v["kind"] == "choice":
        return [o["label"] for o in v["options"]]
    if v["levels"]:
        return [float(x) for x in v["levels"]]
    lo, hi, n = float(v["lower"]), float(v["upper"]), int(v["points"])
    return [lo + (hi - lo) * k / (n - 1) for k in range(n)]


def _reduced(grid: list[list[Any]], limit: int) -> list[tuple[Any, ...]]:
    mid = tuple(g[len(g) // 2] for g in grid)
    out: list[tuple[Any, ...]] = [mid]
    for i, g in enumerate(grid):
        for x in g:
            t = tuple(x if j == i else mid[j] for j in range(len(grid)))
            if t not in out:
                out.append(t)
    for corner in itertools.product(*[(g[0], g[-1]) for g in grid]):
        if len(out) >= limit:
            break
        if corner not in out:
            out.append(corner)
    return out[:limit]


def check_constraint(c: dict[str, Any], value_si: float | None, unit_status: str) -> dict[str, Any]:
    """One constraint against a value in SI. Reuses the engineering engine's condition logic
    (margins, near-limit flag) on SI values. Units must have been found compatible."""
    base = {
        "id": c["id"],
        "quantity": c["quantity"],
        "hard": c.get("hard", True),
        "category": c.get("category"),
        "requirement": c.get("requirement", ""),
    }
    if unit_status != "compatible":
        return {
            **base,
            "status": "unit_unverified" if unit_status == "unit_unverified" else "not_checked",
            "detail": f"units {unit_status}",
        }
    scale = model.scale_of(c.get("unit"))
    if scale is None:
        return {**base, "status": "not_checked", "detail": "constraint unit not convertible"}
    cond = Condition(
        quantity=c["quantity"],
        operator=c["operator"],
        value=c["value"] * scale,
        upper=c["upper"] * scale if c.get("upper") is not None else None,
    )
    r = eng_constraints.evaluate(cond, value_si, None)
    return {**base, **{k: r[k] for k in r if k != "detail"}, "detail": r["detail"] + " (SI)"}


def generate(
    spec: dict[str, Any],
    checks: dict[str, Any],
    *,
    limit: int = MAX_CONFIGS,
    start: int = 1,
    grid_override: dict[str, list[Any]] | None = None,
) -> dict[str, Any]:
    """Candidate configurations of the design (bounded)."""
    limit = max(1, min(limit, MAX_CONFIGS))
    variables = spec.get("variables", [])
    grid = [list((grid_override or {}).get(v["name"]) or levels(v)) for v in variables]
    total = 1
    for g in grid:
        total *= len(g)
    if total <= limit:
        combos = list(itertools.product(*grid)) if grid else [()]
        strategy = "full_factorial"
    else:
        combos = _reduced(grid, limit)
        strategy = "reduced (centre, one-at-a-time sweeps, corners)"
    params = {p["name"]: p for p in spec.get("parameters", [])}
    base_si, notes = model.values_si(spec)
    unit_status = {u["id"]: u["status"] for u in checks.get("constraint_units", [])}
    configs: list[dict[str, Any]] = []
    for k, combo in enumerate(combos):
        values: dict[str, Any] = {}
        si = dict(base_si)
        sets: list[dict[str, Any]] = []
        choices: dict[str, str] = {}
        for v, x in zip(variables, combo, strict=True):
            if v["kind"] == "choice":
                opt = next(o for o in v["options"] if o["label"] == x)
                choices[v["name"]] = x
                values[v["name"]] = x
                for p in opt["sets"]:
                    sets.append({**p, "set_by": f"{v['name']}={x}"})
                    si[p["name"]] = model.to_si(p["value"], p.get("unit"), p["name"], notes)
            else:
                values[v["name"]] = x
                sc = model.scale_of(v.get("unit"))
                si[v["name"]] = None if sc is None else float(x) * sc
        overridden = {p["name"] for p in sets}
        assumptions = [
            {
                "name": p["name"],
                "value": p.get("value"),
                "unit": p.get("unit"),
                "origin": p["origin"],
                "source": p.get("source", {}),
                "set_by": "specification",
            }
            for n, p in params.items()
            if p["origin"] in ASSUMED and n not in overridden
        ] + [
            {
                "name": p["name"],
                "value": p["value"],
                "unit": p.get("unit"),
                "origin": p["origin"],
                "source": p.get("source", {}),
                "set_by": p["set_by"],
            }
            for p in sets
            if p["origin"] in ASSUMED
        ]
        cfg: dict[str, Any] = {
            "id": f"K{start + k:02d}",
            "values": values,
            "choices": choices,
            "option_parameters": sets,
            "inputs_si": {n: v for n, v in si.items() if v is not None},
            "assumptions": assumptions,
            "status": "generated",
            "rejections": [],
        }
        for c in spec.get("constraints", []):
            if not c.get("hard", True) or c["quantity"] not in si:
                continue
            r = check_constraint(c, si[c["quantity"]], unit_status.get(c["id"], "not_checked"))
            if r["status"] == "violated":
                cfg["rejections"].append(r)
        if cfg["rejections"]:
            cfg["status"] = "rejected"
        configs.append(cfg)
    return {
        "strategy": strategy,
        "design_space": total,
        "generated": len(configs),
        "left_out": max(0, total - len(configs)),
        "rejected_before_evaluation": sum(1 for c in configs if c["status"] == "rejected"),
        "configurations": configs,
        "notes": sorted(set(notes)),
        "limit": limit,
    }
