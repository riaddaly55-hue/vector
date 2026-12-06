"""Multi-objective comparison and bounded refinement.

The comparison reuses the engineering engine's comparison (:mod:`vector.engineering.compare`):
only configurations satisfying every hard constraint with every constraint known are eligible;
the Pareto set and pairwise trade-offs are reported; a single configuration is selected only
when the objectives and explicit weights justify it (otherwise ``not_selected`` or ``tie``).
Cost is compared only when a cost was supplied for every eligible configuration in one
currency; no price is ever estimated.

Refinement is a deterministic, bounded search: around each Pareto configuration, every
continuous design variable gets the midpoints to its neighbouring levels, choices are limited
to the options present in the Pareto set, and the new grid is generated with the same limits
(at most ``MAX_ROUNDS`` rounds and ``configs.MAX_TOTAL`` configurations per design version).
"""

from __future__ import annotations

from typing import Any

from vector.design import configs as cfgs
from vector.design.evaluate import unit_value
from vector.engineering import compare as eng_compare

MAX_ROUNDS = 2
CURRENCIES = {"USD", "EUR", "GBP", "JPY", "CNY", "SAR", "AED", "EGP", "MAD", "INR"}


def _value(spec: dict[str, Any], c: dict[str, Any], q: str, unit: str | None) -> float | None:
    out = (c.get("outputs") or {}).get(q)
    si = out["si"] if out else c.get("inputs_si", {}).get(q)
    if si is None:
        return None
    if unit:
        return unit_value(si, unit)
    if out and out.get("value") is not None:
        return float(out["value"])
    return float(si)


def _unit_of(spec: dict[str, Any], q: str) -> str | None:
    for group in ("equations", "parameters", "variables"):
        for x in spec.get(group, []):
            if x["name"] == q:
                u: str | None = x.get("unit")
                return u
    return None


def compare(spec: dict[str, Any], configs: list[dict[str, Any]]) -> dict[str, Any]:
    objectives = [
        {
            "id": o["id"],
            "quantity": o["quantity"],
            "direction": o["direction"],
            "weight": o.get("weight"),
        }
        for o in spec.get("objectives", [])
    ]
    ids = [c["id"] for c in configs]
    units = {
        o["quantity"]: (
            next(
                (
                    x.get("unit")
                    for x in spec.get("objectives", [])
                    if x["quantity"] == o["quantity"]
                ),
                None,
            )
            or _unit_of(spec, o["quantity"])
        )
        for o in objectives
    }
    values = {
        c["id"]: {
            o["quantity"]: _value(spec, c, o["quantity"], units[o["quantity"]]) for o in objectives
        }
        for c in configs
    }
    elig = {c["id"]: c.get("eligibility", "unknown") for c in configs}
    currencies = None
    cost = next((o for o in objectives if o["quantity"] == "cost"), None)
    if cost is not None:
        u = (units.get("cost") or "").upper()
        currencies = {
            c["id"]: u
            for c in configs
            if u in CURRENCIES and values[c["id"]].get("cost") is not None
        }
    res = eng_compare.compare(objectives, ids, values, elig, units=units, currencies=currencies)
    if not objectives:
        res["notes"].append("no objectives defined: configurations are listed, not ranked")
    if not res["eligible"]:
        res["statement"] = (
            "no configuration satisfies every hard constraint with every constraint known; no "
            "design is recommended"
        )
    else:
        res["statement"] = (
            f"{len(res['eligible'])} configuration(s) satisfy every hard constraint in the "
            f"model; Pareto set: {', '.join(res['pareto']) or 'none (objectives incomplete)'}"
        )
    res["counts"] = {s: sum(1 for v in elig.values() if v == s) for s in sorted(set(elig.values()))}
    return res


def refinement_grid(
    spec: dict[str, Any], configs: list[dict[str, Any]], pareto: list[str]
) -> dict[str, list[Any]] | None:
    """Levels for one refinement round around the Pareto configurations, or None."""
    chosen = [c for c in configs if c["id"] in pareto]
    if not chosen:
        return None
    grid: dict[str, list[Any]] = {}
    refined = False
    for v in spec.get("variables", []):
        if v["kind"] == "choice":
            grid[v["name"]] = sorted({c["values"][v["name"]] for c in chosen})
            continue
        lv = sorted(
            {
                float(x)
                for c in configs
                for x in [c["values"].get(v["name"])]
                if isinstance(x, int | float)
            }
        )
        new: set[float] = set()
        for c in chosen:
            x = float(c["values"][v["name"]])
            new.add(x)
            i = lv.index(x) if x in lv else None
            if i is None or v["kind"] != "continuous":
                continue
            if i > 0:
                new.add((lv[i - 1] + x) / 2)
            if i < len(lv) - 1:
                new.add((lv[i + 1] + x) / 2)
        grid[v["name"]] = sorted(new)
        refined = refined or bool(new - set(lv))
    return grid if refined else None


def refine(
    spec: dict[str, Any],
    checks: dict[str, Any],
    configs: list[dict[str, Any]],
    pareto: list[str],
) -> dict[str, Any] | None:
    """New configurations for one refinement round (bounded), or None when nothing is left
    to refine or the design version's budget is spent."""
    budget = cfgs.MAX_TOTAL - len(configs)
    grid = refinement_grid(spec, configs, pareto)
    if grid is None or budget <= 0:
        return None
    seen = {tuple(sorted((k, str(v)) for k, v in c["values"].items())) for c in configs}
    gen = cfgs.generate(
        spec,
        checks,
        limit=min(cfgs.MAX_CONFIGS, budget),
        start=len(configs) + 1,
        grid_override=grid,
    )
    fresh = [
        c
        for c in gen["configurations"]
        if tuple(sorted((k, str(v)) for k, v in c["values"].items())) not in seen
    ]
    for k, c in enumerate(fresh):
        c["id"] = f"K{len(configs) + k + 1:02d}"
        c["round"] = "refinement"
    gen["configurations"] = fresh
    gen["generated"] = len(fresh)
    return gen if fresh else None
