"""Draft a parametric design from a concept architecture.

The draft copies what the concept investigation established and adds nothing else:

* subsystems, components (function, status, ports) and interfaces from the architecture's
  structure (``concept.architecture.v1``);
* every component property and interface parameter becomes a design parameter. Its value is
  taken only from a concept parameter of the same name that has one; otherwise it is
  ``unknown`` with the source that would supply it (a datasheet or measurement);
* concept parameters keep their values, units, ranges and provenance (``supplied`` ->
  ``user_supplied``, research values -> ``source_derived`` with their reference);
* the concept's mathematical models (for this architecture or for all) become equations with
  the model as their source, and their dynamics the design's dynamics;
* quantitative targets of requirements and constraints become design constraints that trace
  back to the requirement id.

Design variables and objectives are not invented: the user declares them.
"""

from __future__ import annotations

import re
from typing import Any

from vector.concepts.units import dimension_name
from vector.design.spec import MAX_PARAMETERS, SCHEMA

_ORIGIN = {
    "supplied": "user_supplied",
    "measured": "measured",
    "assumed": "assumed",
    "estimated": "estimated",
    "unknown": "unknown",
}
_CATEGORY = {
    "mass": "mass",
    "length": "size",
    "area": "size",
    "volume": "size",
    "energy": "energy",
    "power": "energy",
    "temperature": "thermal",
    "time": "performance",
}
_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,23}$")
_PORT_KINDS = {"energy", "material", "information", "mechanical", "thermal"}


def _short(cid: str) -> str:
    return cid.split(".")[-1]


def _param(p: dict[str, Any], concept_ref: str) -> dict[str, Any] | None:
    if not _NAME.match(p["name"]) or p.get("expression"):
        return None
    origin = _ORIGIN.get(p.get("kind", "supplied"), "assumed")
    src = p.get("source") or {}
    source: dict[str, Any] = {"kind": "concept", "ref": concept_ref, "note": src.get("note", "")}
    if p.get("origin") == "research" and p.get("value") is not None:
        origin = "source_derived"
        source = {"kind": "research", "ref": src.get("ref", ""), "note": src.get("note", "")}
    if origin == "measured":
        source = {"kind": "measurement", "ref": src.get("ref") or src.get("note") or concept_ref}
    if origin == "estimated" and not (p.get("description") or src.get("note")):
        source["note"] = "estimate stated in the concept specification"
    if p.get("value") is None:
        origin = "unknown"
    out = {
        "name": p["name"],
        "description": p.get("description", ""),
        "value": p.get("value"),
        "unit": p.get("unit"),
        "origin": origin,
        "source": source,
    }
    if p.get("range"):
        out["range"] = list(p["range"])
    return out


def draft(
    concept_id: str, concept_state: dict[str, Any], architecture_id: str
) -> tuple[dict[str, Any], list[str]]:
    """A ``design.spec.v0`` draft and notes on what was not carried over."""
    cspec = concept_state["spec"]
    version = concept_state.get("version")
    arch = next(
        (a for a in concept_state.get("architectures") or [] if a["id"] == architecture_id), None
    )
    if arch is None:
        raise KeyError(architecture_id)
    ref = f"concept {concept_id} v{version} architecture {architecture_id}"
    notes: list[str] = []
    st = arch.get("structure") or {}
    params: dict[str, dict[str, Any]] = {}
    for p in cspec.get("parameters", []):
        d = _param(p, f"concept {concept_id} v{version}")
        if d is None:
            notes.append(
                f"concept parameter {p['name']} not copied (derived by an expression or name "
                "longer than 24 characters); restate it as an equation or rename it"
            )
            continue
        params[d["name"]] = d

    def prop(name: str, owner: str, what: str, src: str) -> str | None:
        if name in params:
            return name
        n = f"{owner}_{name}"[:24]
        if not _NAME.match(n):
            return None
        if n not in params:
            if len(params) >= MAX_PARAMETERS:
                notes.append(f"parameter limit reached: {n} not created")
                return None
            params[n] = {
                "name": n,
                "description": f"{name.replace('_', ' ')} of {what}",
                "value": None,
                "unit": None,
                "origin": "unknown",
                "role": "property",
                "source": {"kind": "concept", "ref": ref},
                "required_source": src,
            }
        return n

    components = []
    for c in st.get("components") or []:
        short = _short(c["id"])
        props = []
        for p in c.get("parameters") or []:
            n = prop(
                p["name"], short, c["name"], f"datasheet or measurement of the selected {c['name']}"
            )
            if n:
                props.append(n)
        components.append(
            {
                "id": c["id"],
                "name": c["name"][:120],
                "function": str(c.get("function") or "")[:80],
                "subsystem": c.get("subsystem") or "",
                "status": c.get("status")
                if c.get("status")
                in ("established", "emerging", "research", "hypothetical", "to_be_selected")
                else "to_be_selected",
                "inputs": [
                    {"kind": x["kind"], "what": str(x.get("what", ""))[:120]}
                    for x in c.get("inputs", [])
                    if x.get("kind") in _PORT_KINDS
                ][:10],
                "outputs": [
                    {"kind": x["kind"], "what": str(x.get("what", ""))[:120]}
                    for x in c.get("outputs", [])
                    if x.get("kind") in _PORT_KINDS
                ][:10],
                "properties": props[:20],
                "note": str(c.get("basis", ""))[:1000],
            }
        )
    comp_ids = {c["id"] for c in components}
    interfaces = []
    for i in st.get("interfaces") or []:
        if i["from"] not in comp_ids or i["to"] not in comp_ids:
            continue
        kind = i.get("kind") if i.get("kind") in _PORT_KINDS else "information"
        names = []
        for p in i.get("parameters") or []:
            n = prop(
                p["name"],
                _short(i["id"]),
                f"interface {i['id']} ({i.get('what', '')})",
                "interface specification of the selected components",
            )
            if n:
                names.append(n)
        interfaces.append(
            {
                "id": i["id"],
                "source": i["from"],
                "target": i["to"],
                "kind": kind,
                "what": str(i.get("what", ""))[:200],
                "parameters": names[:10],
            }
        )
    subsystems = [
        {
            "id": s["id"],
            "name": s["id"].replace("_", " "),
            "components": [c for c in s.get("components", []) if c in comp_ids],
        }
        for s in st.get("subsystems") or []
    ]
    equations: list[dict[str, Any]] = []
    dynamics = None
    for m in cspec.get("models", []):
        if m.get("architecture") not in (None, architecture_id):
            continue
        for d in m.get("definitions", []):
            if not _NAME.match(d["name"]) or d["name"] in params:
                notes.append(f"model {m['id']} definition {d['name']} not copied (name clash)")
                continue
            if len(equations) >= 40:
                break
            equations.append(
                {
                    "id": f"E{len(equations) + 1}",
                    "name": d["name"],
                    "expression": d["expression"],
                    "unit": d.get("unit"),
                    "origin": "concept_model",
                    "description": f"from concept model {m['id']} ({m['name']})"[:1000],
                    "source": {
                        "kind": "concept",
                        "ref": f"concept {concept_id} v{version} model {m['id']}",
                        "note": m.get("principle", "")[:1000],
                    },
                }
            )
        dyn = m.get("dynamics")
        if dyn and dynamics is None:
            dynamics = {
                "name": m["name"][:80],
                "independent_variable": dyn.get("independent_variable", "t"),
                "time_unit": dyn.get("time_unit"),
                "states": dyn["states"],
                "equations": dyn["equations"],
                "horizon": dyn["horizon"],
                "source": {
                    "kind": "concept",
                    "ref": f"concept {concept_id} v{version} model {m['id']}",
                },
            }
    constraints = []
    for group in ("requirements", "constraints"):
        for r in cspec.get(group, []):
            t = r.get("target")
            if not t or not _NAME.match(t["quantity"]):
                continue
            dim = dimension_name(t.get("unit")) or ""
            constraints.append(
                {
                    "id": r["id"],
                    "quantity": t["quantity"],
                    "operator": t["operator"],
                    "value": t["value"],
                    "upper": t.get("upper"),
                    "unit": t.get("unit"),
                    "hard": True,
                    "category": _CATEGORY.get(dim, "performance"),
                    "requirement": r["id"],
                    "text": r["text"][:1000],
                    "source": {
                        "kind": "concept",
                        "ref": f"concept {concept_id} v{version} {r['id']}",
                    },
                }
            )
    spec = {
        "schema": SCHEMA,
        "title": f"{cspec['title'][:150]} — design of {architecture_id}",
        "concept_id": concept_id,
        "concept_version": version,
        "architecture_id": architecture_id,
        "subsystems": subsystems,
        "components": components,
        "interfaces": interfaces,
        "parameters": list(params.values()),
        "variables": [],
        "equations": equations,
        "dynamics": dynamics,
        "constraints": constraints,
        "objectives": [],
        "acceptance": [],
        "notes": [
            "drafted from the concept architecture; properties without a value are unknown",
            "design variables and objectives are declared by the user, never invented",
        ],
    }
    return spec, notes
