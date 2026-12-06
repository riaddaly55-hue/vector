"""Equations, dependencies and dimensional checks of a design.

The equations are text in the safe expression language; here they are only *read*: names are
extracted (:func:`vector.concepts.parameters.names_in`) and dimensions are inferred by walking
a parsed tree (:mod:`vector.concepts.dimensions`, which never compiles or evaluates code).
Values are computed only by ``science.evaluate_model`` through the tool service.

Dimensions come from declared units (the concept engine's SI unit table). A name without a
unit, or with a unit the table does not know, has an *unknown* dimension; it is never guessed.
Constraint units are compared with the dimension of the constrained quantity; when either is
unknown the constraint is ``unit_unverified`` and is not compared, so no unit compatibility is
ever silently assumed.
"""

from __future__ import annotations

from typing import Any

from vector.concepts import dimensions as dims
from vector.concepts import units
from vector.concepts.parameters import names_in

Dims = dims.Dims


def values_si(spec: dict[str, Any]) -> tuple[dict[str, float | None], list[str]]:
    """Every parameter's value in SI base units (None when unknown, or when its unit cannot
    be converted linearly, e.g. degrees Celsius), with notes."""
    out: dict[str, float | None] = {}
    notes: list[str] = []
    for p in spec.get("parameters", []):
        out[p["name"]] = to_si(p.get("value"), p.get("unit"), p["name"], notes)
    return out, notes


def to_si(value: float | None, unit: str | None, name: str, notes: list[str]) -> float | None:
    if value is None:
        return None
    if not unit:
        return float(value)
    if units.is_affine(unit):
        notes.append(f"{name} is in {unit}; give it in K to compute with it")
        return None
    v = units.to_si(float(value), unit)
    if v is None:
        notes.append(f"{name}: unit {unit!r} is not known to the unit table; not converted")
    return v


def scale_of(unit: str | None) -> float | None:
    """SI factor of a unit (1 for no unit); None when unknown or affine."""
    if not unit:
        return 1.0
    if units.is_affine(unit):
        return None
    return units.to_si(1.0, unit)


def declared(spec: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Each defined name: kind, unit and dimension (None = unknown)."""
    out: dict[str, dict[str, Any]] = {}
    for p in spec.get("parameters", []):
        out[p["name"]] = {"kind": "parameter", "unit": p.get("unit")}
    for v in spec.get("variables", []):
        out[v["name"]] = {"kind": "variable", "unit": v.get("unit")}
    for e in spec.get("equations", []):
        out[e["name"]] = {"kind": "equation", "unit": e.get("unit")}
    dyn = spec.get("dynamics")
    if dyn:
        for s in dyn["states"]:
            out[s["name"]] = {"kind": "state", "unit": s.get("unit")}
        out.setdefault(
            dyn["independent_variable"], {"kind": "independent", "unit": dyn.get("time_unit")}
        )
    for info in out.values():
        info["dims"] = dims.dims_of_unit(info["unit"])
    return out


def _order(spec: dict[str, Any]) -> tuple[list[str] | None, list[list[str]]]:
    eqs = {e["name"]: e for e in spec.get("equations", [])}
    deps = {n: [d for d in names_in(e["expression"]) if d in eqs] for n, e in eqs.items()}
    order: list[str] = []
    state: dict[str, int] = {}
    cycles: list[list[str]] = []

    def visit(n: str, path: list[str]) -> None:
        if state.get(n) == 2:
            return
        if state.get(n) == 1:
            cycles.append([*path[path.index(n) :], n])
            return
        state[n] = 1
        for d in deps[n]:
            visit(d, [*path, n])
        state[n] = 2
        order.append(n)

    for n in eqs:
        visit(n, [])
    return (None if cycles else order), cycles


def check(spec: dict[str, Any]) -> dict[str, Any]:
    """Equation and constraint checks: undefined names, dependency order and cycles,
    dimensional status of each equation and unit compatibility of each constraint."""
    names = declared(spec)
    env: dict[str, Dims | None] = {n: i["dims"] for n, i in names.items()}
    order, cycles = _order(spec)
    eqs = {e["name"]: e for e in spec.get("equations", [])}
    results: dict[str, dict[str, Any]] = {}
    for n in order or list(eqs):
        e = eqs[n]
        used = names_in(e["expression"])
        undefined = sorted(u for u in used if u not in names)
        r: dict[str, Any] = {
            "id": e["id"],
            "name": n,
            "expression": e["expression"],
            "unit": e.get("unit"),
            "uses": used,
            "origin": e.get("origin", "user_supplied"),
            "source": e.get("source") or {},
        }
        if undefined:
            r.update(
                status="not_checkable",
                verified=False,
                reason="undefined name(s): " + ", ".join(undefined),
                undefined=undefined,
            )
            results[n] = r
            continue
        inf = dims.infer(e["expression"], env)
        decl = names[n]["dims"]
        status = inf["status"]
        reason = inf.get("reason", "")
        if status in ("consistent", "partially_checked"):
            got = inf.get("dims")
            if e.get("unit") and decl is None:
                status, reason = "partially_checked", f"unit {e['unit']!r} is not known"
            elif decl is None:
                status = "no_reference"
                reason = (
                    f"no declared unit to compare with; the expression has dimension "
                    f"{dims.named(got)}"
                )
                if env.get(n) is None and inf["status"] == "consistent":
                    env[n] = got  # an inferred dimension (labelled) for later equations
                    r["inferred_dims"] = dims.render(got)
            elif got is not None and tuple(got) != tuple(decl):
                status = "inconsistent"
                reason = (
                    f"the expression has dimension {dims.named(got)} but {n} is declared in "
                    f"{e['unit']} ({dims.named(decl)})"
                )
            if inf.get("unknown"):
                reason = (
                    (reason + "; " if reason else "")
                    + "unknown dimension(s): "
                    + ", ".join(inf["unknown"])
                )
        r.update(
            status=status,
            verified=status == "consistent",
            reason=reason,
            unknown=inf.get("unknown", []),
            implied_units=inf.get("implied_units", []),
        )
        results[n] = r
    constraint_units = []
    for c in spec.get("constraints", []):
        q = c["quantity"]
        if q not in names:
            constraint_units.append(
                {
                    "id": c["id"],
                    "quantity": q,
                    "status": "undefined_quantity",
                    "reason": f"{q} is not a parameter, variable or equation",
                }
            )
            continue
        have = env.get(q)
        want = dims.dims_of_unit(c.get("unit")) if c.get("unit") else None
        if c.get("unit") and want is None:
            status, why = "unit_unverified", f"unit {c['unit']!r} is not known"
        elif have is None:
            status, why = "unit_unverified", f"the dimension of {q} is unknown"
        elif not c.get("unit"):
            ok = tuple(have) == dims.DIMLESS
            status = "compatible" if ok else "unit_unverified"
            why = "" if ok else f"no unit given for a {dims.named(have)} quantity"
        elif want is not None and tuple(have) == tuple(want):
            status, why = "compatible", ""
        else:
            status = "incompatible"
            why = f"{q} is {dims.named(have)} but the limit is in {c['unit']} ({dims.named(want)})"
        constraint_units.append({"id": c["id"], "quantity": q, "status": status, "reason": why})
    statuses = [r["status"] for r in results.values()]
    if not statuses:
        coverage = "none"
    elif all(s == "consistent" for s in statuses):
        coverage = "full"
    elif any(s in ("consistent", "partially_checked") for s in statuses):
        coverage = "partial"
    else:
        coverage = "none"
    return {
        "schema_version": "design.checks.v0",
        "order": order,
        "cycles": cycles,
        "equations": [results[n] for n in (order or list(eqs)) if n in results],
        "constraint_units": constraint_units,
        "coverage": coverage,
        "counts": {s: statuses.count(s) for s in sorted(set(statuses))},
        "statement": (
            "every equation is dimensionally consistent with its declared unit"
            if coverage == "full"
            else f"partial dimensional check ({coverage}): not a full verification"
        ),
    }


def inputs_of(spec: dict[str, Any], outputs: list[str] | None = None) -> list[str]:
    """The free names (parameters and variables) the equations need, optionally only those
    reaching the given outputs."""
    eqs = {e["name"]: e for e in spec.get("equations", [])}
    want = outputs or list(eqs)
    seen: set[str] = set()
    free: set[str] = set()
    stack = list(want)
    while stack:
        n = stack.pop()
        if n in seen:
            continue
        seen.add(n)
        if n in eqs:
            stack.extend(names_in(eqs[n]["expression"]))
        else:
            free.add(n)
    return sorted(free)


def structure(spec: dict[str, Any], checks: dict[str, Any]) -> dict[str, Any]:
    """Structural validity: every component in a subsystem, every interface between known
    components, every equation defined and ordered, every constraint on a defined quantity."""
    problems: list[str] = []
    warnings: list[str] = []
    in_sub = {c for s in spec.get("subsystems", []) for c in s["components"]}
    for c in spec.get("components", []):
        if c["id"] not in in_sub:
            warnings.append(f"component {c['id']} ({c['name']}) is in no subsystem")
        if c.get("status") == "to_be_selected":
            warnings.append(f"component {c['id']} ({c['name']}) is not selected yet")
    if checks["cycles"]:
        problems.append(
            "circular equations: " + "; ".join(" -> ".join(c) for c in checks["cycles"])
        )
    for e in checks["equations"]:
        if e.get("undefined"):
            problems.append(f"{e['id']} {e['name']}: undefined {', '.join(e['undefined'])}")
        if e["status"] == "inconsistent":
            problems.append(f"{e['id']} {e['name']}: dimensionally inconsistent ({e['reason']})")
    for cu in checks["constraint_units"]:
        if cu["status"] in ("undefined_quantity", "incompatible"):
            problems.append(f"constraint {cu['id']}: {cu['reason']}")
    if not spec.get("equations"):
        warnings.append("no equations: nothing can be evaluated")
    return {
        "valid": not problems,
        "problems": problems,
        "warnings": warnings,
        "statement": "structurally valid (the specification is complete and consistent as a "
        "structure; this says nothing about the device)"
        if not problems
        else "structurally invalid",
    }
