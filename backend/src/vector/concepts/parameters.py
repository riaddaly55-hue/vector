"""Parameter management: dependency graph and consistency checks.

Checks are reported, never repaired: an unknown value stays unknown, a contradiction is
reported with both sides, and a physical-impossibility check fires only where a valid,
unit-aware rule exists (negative mass/length/energy capacity/time, temperature below
absolute zero, a fraction or efficiency outside [0, 1], a speed above the speed of light).
"""

from __future__ import annotations

import re
from typing import Any

from vector.concepts import units

C_LIGHT = 299_792_458.0  # m/s (exact, SI definition)
_FUNCS = {
    "sin",
    "cos",
    "tan",
    "asin",
    "acos",
    "atan",
    "exp",
    "log",
    "ln",
    "sqrt",
    "abs",
    "min",
    "max",
    "pi",
    "e",
    "pow",
    "sinh",
    "cosh",
    "tanh",
    "floor",
    "ceil",
    "log10",
}
_IDENT = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*\b")
_FRACTION = re.compile(r"efficien|fraction|ratio|_eff$|^eta|^cp$|probability|availability", re.I)
_NONNEG = {"mass", "length", "time", "volume", "area", "energy"}


def names_in(expression: str | None) -> list[str]:
    if not expression:
        return []
    return sorted({n for n in _IDENT.findall(expression) if n not in _FUNCS})


def graph(spec: dict[str, Any]) -> dict[str, Any]:
    """Nodes, edges (dependency -> dependent), a topological order (or None) and cycles."""
    params = {p["name"]: p for p in spec.get("parameters", [])}
    deps: dict[str, list[str]] = {}
    for n, p in params.items():
        deps[n] = sorted(set(p.get("depends_on") or []) | set(names_in(p.get("expression"))))
    edges = [[d, n] for n, ds in deps.items() for d in ds]
    order: list[str] = []
    state: dict[str, int] = {}
    cycles: list[list[str]] = []

    def visit(n: str, path: list[str]) -> None:
        if state.get(n) == 2:
            return
        if state.get(n) == 1:
            cyc = [*path[path.index(n) :], n]
            if sorted(cyc[:-1]) not in [sorted(c[:-1]) for c in cycles]:
                cycles.append(cyc)
            return
        state[n] = 1
        for d in deps.get(n, []):
            if d in params:
                visit(d, [*path, n])
        state[n] = 2
        order.append(n)

    for n in sorted(params):
        visit(n, [])
    return {
        "nodes": [
            {
                "name": n,
                "kind": p.get("kind", "supplied"),
                "unit": p.get("unit"),
                "known": p.get("value") is not None or bool(p.get("expression")),
            }
            for n, p in sorted(params.items())
        ],
        "edges": edges,
        "order": None if cycles else order,
        "cycles": cycles,
        "undefined": sorted({d for ds in deps.values() for d in ds if d not in params}),
    }


def _issue(code: str, severity: str, subject: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"code": code, "severity": severity, "subject": subject, "message": message, **extra}


def _targets(spec: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    out = []
    for group in ("requirements", "constraints", "acceptance_criteria"):
        for x in spec.get(group, []):
            if x.get("target"):
                out.append((x["id"], x["target"]))
    return out


def _bounds(t: dict[str, Any]) -> tuple[float | None, float | None] | None:
    """(lower, upper) in SI for a target, or None when the unit is unknown or affine."""
    lo = units.to_si(t["value"], t.get("unit"))
    if lo is None:
        if t.get("unit") is None:
            lo = float(t["value"])
        else:
            return None
    hi: float | None = None
    if t.get("upper") is not None:
        hi = units.to_si(t["upper"], t.get("unit")) if t.get("unit") else float(t["upper"])
    op = t["operator"]
    if op in (">=", ">"):
        return (lo, None)
    if op in ("<=", "<"):
        return (None, lo)
    if op == "==":
        return (lo, lo)
    return (lo, hi)


def impossible(name: str, value: float, unit: str | None) -> str | None:
    """A reason when a value is physically impossible under a valid rule, else None."""
    dim = units.dimension_name(unit)
    if unit and units.is_affine(unit):
        u = unit.strip()
        kelvin = value + 273.15 if u in ("°C", "degC", "celsius") else (value + 459.67) / 1.8
        if kelvin < 0:
            return f"{value:g} {unit} is below absolute zero (0 K)"
        return None
    si = units.to_si(value, unit) if unit else value
    if si is None:
        return None
    if dim == "temperature" and si < 0:
        return f"{value:g} {unit} is below absolute zero (0 K)"
    if dim in _NONNEG and si < 0:
        return f"a {dim} cannot be negative ({value:g} {unit})"
    if dim == "speed" and abs(si) > C_LIGHT:
        return f"{value:g} {unit} exceeds the speed of light in vacuum"
    if (dim == "dimensionless" or unit is None) and _FRACTION.search(name):
        frac = si
        if frac < 0 or frac > 1:
            return f"{name} is a fraction and must lie in [0, 1] (got {frac:g})"
    return None


def check(spec: dict[str, Any]) -> list[dict[str, Any]]:
    """All parameter and constraint issues, each with a code, severity and explanation."""
    issues: list[dict[str, Any]] = []
    params = {p["name"]: p for p in spec.get("parameters", [])}
    g = graph(spec)
    for cyc in g["cycles"]:
        issues.append(
            _issue("dependency_cycle", "error", cyc[0], "circular dependency: " + " -> ".join(cyc))
        )
    for n in g["undefined"]:
        users = [
            m
            for m, p in params.items()
            if n in (set(p.get("depends_on") or []) | set(names_in(p.get("expression"))))
        ]
        issues.append(
            _issue(
                "undefined_parameter",
                "error",
                n,
                f"'{n}' is used by {', '.join(users)} but is not defined",
                used_by=users,
            )
        )
    for n, p in params.items():
        if p.get("required") and p.get("value") is None and not p.get("expression"):
            issues.append(
                _issue(
                    "missing_required",
                    "error",
                    n,
                    f"required parameter '{n}' has no value (unknown)",
                )
            )
        unit = p.get("unit")
        if unit and units.parse(unit) is None:
            issues.append(
                _issue(
                    "unknown_unit",
                    "warning",
                    n,
                    f"unit '{unit}' of '{n}' is not recognised; it cannot be "
                    "checked for consistency",
                )
            )
        for label, v in (
            ("value", p.get("value")),
            *(("range", r) for r in (p.get("range") or [])),
        ):
            if v is None:
                continue
            why = impossible(n, float(v), unit)
            if why:
                issues.append(
                    _issue(
                        "physically_impossible",
                        "error",
                        n,
                        f"{n} {label}: {why}",
                        basis="physical rule",
                    )
                )
        if p.get("value") is not None and p.get("range"):
            lo, hi = p["range"]
            if not lo <= p["value"] <= hi:
                issues.append(
                    _issue(
                        "value_outside_range",
                        "error",
                        n,
                        f"{n} = {p['value']:g} lies outside its range [{lo:g}, {hi:g}]",
                    )
                )
        if (
            p.get("kind") in ("assumed", "estimated")
            and not p.get("range")
            and not ((p.get("source") or {}).get("ref"))
        ):
            issues.append(
                _issue(
                    "unbounded_assumption",
                    "warning",
                    n,
                    f"{p['kind']} value of '{n}' has neither a range nor a "
                    "reference; its uncertainty is unbounded",
                )
            )
        if unit and units.is_affine(unit) and p.get("expression"):
            issues.append(
                _issue(
                    "affine_unit",
                    "warning",
                    n,
                    f"'{n}' uses {unit} in a formula; use K for temperature differences and ratios",
                )
            )
    # parameters and targets naming the same quantity must have compatible units
    tg = _targets(spec)
    for sid, t in tg:
        p = params.get(t["quantity"])
        if p and t.get("unit") and p.get("unit"):
            ok = units.compatible(t["unit"], p["unit"])
            if ok is False:
                issues.append(
                    _issue(
                        "incompatible_units",
                        "error",
                        t["quantity"],
                        f"{sid} states {t['quantity']} in {t['unit']} but the "
                        f"parameter is in {p['unit']}",
                        refs=[sid],
                    )
                )
        if t.get("unit") and units.parse(t["unit"]) is None:
            issues.append(
                _issue(
                    "unknown_unit", "warning", sid, f"unit '{t['unit']}' in {sid} is not recognised"
                )
            )
        why = impossible(t["quantity"], float(t["value"]), t.get("unit"))
        if why and t["operator"] in ("==", ">=", ">", "between"):
            issues.append(
                _issue(
                    "physically_impossible",
                    "error",
                    sid,
                    f"{sid}: {why}",
                    basis="physical rule",
                    refs=[sid],
                )
            )
    # contradictory bounds on the same quantity (after conversion to SI)
    by_q: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for sid, t in tg:
        by_q.setdefault(t["quantity"], []).append((sid, t))
    for q, ts in by_q.items():
        for i, (a, ta) in enumerate(ts):
            for b, tb in ts[i + 1 :]:
                if (
                    ta.get("unit")
                    and tb.get("unit")
                    and units.compatible(ta["unit"], tb["unit"]) is False
                ):
                    issues.append(
                        _issue(
                            "incompatible_units",
                            "error",
                            q,
                            f"{a} and {b} state {q} in incompatible units "
                            f"({ta['unit']} vs {tb['unit']})",
                            refs=[a, b],
                        )
                    )
                    continue
                ba, bb = _bounds(ta), _bounds(tb)
                if ba is None or bb is None:
                    continue
                lo = max(x for x in (ba[0], bb[0], -float("inf")) if x is not None)
                hi = min(x for x in (ba[1], bb[1], float("inf")) if x is not None)
                if lo > hi:
                    issues.append(
                        _issue(
                            "contradictory_constraints",
                            "error",
                            q,
                            f"{a} and {b} cannot both hold for {q}: the lower "
                            "bound exceeds the upper bound",
                            refs=[a, b],
                        )
                    )
    # a supplied parameter value that violates a target on the same quantity
    for sid, t in tg:
        p = params.get(t["quantity"])
        if not p or p.get("value") is None:
            continue
        bt = _bounds(t)
        v = units.to_si(p["value"], p.get("unit")) if p.get("unit") else p["value"]
        if bt is None or v is None:
            continue
        if (bt[0] is not None and v < bt[0]) or (bt[1] is not None and v > bt[1]):
            issues.append(
                _issue(
                    "parameter_violates_target",
                    "error",
                    t["quantity"],
                    f"the supplied {t['quantity']} ({p['value']:g} "
                    f"{p.get('unit') or ''}) does not satisfy {sid}",
                    refs=[sid],
                )
            )
    return issues


def unknown_parameters(spec: dict[str, Any], needed: list[str]) -> list[str]:
    """Names in ``needed`` without a value or a formula in the spec (never filled in)."""
    params = {p["name"]: p for p in spec.get("parameters", [])}
    return [
        n
        for n in needed
        if n not in params or (params[n].get("value") is None and not params[n].get("expression"))
    ]


def summary(spec: dict[str, Any]) -> dict[str, Any]:
    ps = spec.get("parameters", [])
    kinds: dict[str, int] = {}
    for p in ps:
        kinds[p.get("kind", "supplied")] = kinds.get(p.get("kind", "supplied"), 0) + 1
    issues = check(spec)
    return {
        "count": len(ps),
        "by_kind": kinds,
        "unknown": [p["name"] for p in ps if p.get("value") is None and not p.get("expression")],
        "graph": graph(spec),
        "issues": issues,
        "errors": sum(1 for i in issues if i["severity"] == "error"),
    }
