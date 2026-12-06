"""Geometry projects: versions, changes, staleness and explicit synchronisation
(``geometry.project.v0``).

A geometry model links the design it came from (design id, design specification version and
digest, configuration, concept id) and records the design values it bound. When the design
changes, the geometry is **not** updated: ``staleness`` reports which bound parameters changed,
and only an explicit ``sync`` creates a new geometry version from the current design (keeping
placements, mates, rules and dimensions the user entered). Every change is a new version; the
previous checks and export summary are kept in its history entry.

Lifecycle: ``draft`` (incomplete or unchecked) -> ``checked`` -> ``exported``. A new version
returns to ``draft``. No state means "manufacturable" or "built".
"""

from __future__ import annotations

import json
from typing import Any

from vector.geometry import convert
from vector.geometry.spec import GeometrySpec

STATES = ("draft", "checked", "exported")
MAX_VERSIONS = 30
DERIVED = ("checks", "export", "volume_check")
_GROUPS = {"parts": "id", "assemblies": "id", "mates": "id", "rules": "id"}
STALE_NOTE = (
    "The geometry is never updated silently: run geometry.sync to create a new geometry version "
    "from the current design, or keep this version as it is."
)


def validate(spec: dict[str, Any]) -> dict[str, Any]:
    return GeometrySpec.model_validate(spec).model_dump(mode="json", by_alias=True)


def new(
    spec: dict[str, Any],
    *,
    actor: str,
    at: str,
    reason: str,
    links: dict[str, Any],
    bound: dict[str, Any],
) -> dict[str, Any]:
    spec = validate(spec)
    return {
        "schema_version": "geometry.project.v0",
        "version": 1,
        "spec": spec,
        "status": "draft",
        "links": links,
        "bound": bound,
        "versions": [
            {
                "version": 1,
                "parent": None,
                "actor": actor,
                "reason": reason,
                "at": at,
                "digest": convert.digest(spec),
                "diff": {},
                "design_version": links.get("design_version"),
            }
        ],
        "lifecycle": [],
    }


def diff(old: dict[str, Any], new_spec: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for group, key in _GROUPS.items():
        a = {x[key]: x for x in old.get(group, [])}
        b = {x[key]: x for x in new_spec.get(group, [])}
        changed = sorted(k for k in a.keys() & b.keys() if a[k] != b[k])
        added, removed = sorted(b.keys() - a.keys()), sorted(a.keys() - b.keys())
        if changed or added or removed:
            out[group] = {"added": added, "removed": removed, "changed": changed}
    return out


def apply_changes(spec: dict[str, Any], changes: dict[str, Any]) -> dict[str, Any]:
    """``dims``: {part: {dimension: dim}}; ``placements``: {part or assembly: placement};
    ``add`` / ``replace``: {group: [items]}; ``remove``: [ids] (a removed part takes its mates
    and rules with it); ``title``, ``notes``, ``segments``. Validated as a whole."""
    s = json.loads(json.dumps(spec))
    parts = {p["id"]: p for p in s["parts"]}
    asms = {a["id"]: a for a in s["assemblies"]}
    for pid, dims in (changes.get("dims") or {}).items():
        if pid not in parts:
            raise ValueError(f"no part {pid}")
        for name, d in dims.items():
            if not isinstance(d, dict):
                raise ValueError(f"{pid}.{name}: a dimension is an object with value, unit, origin")
            parts[pid]["dims"][name] = d
    for nid, pl in (changes.get("placements") or {}).items():
        target = parts.get(nid) or asms.get(nid)
        if target is None:
            raise ValueError(f"no part or assembly {nid}")
        target["placement"] = pl
    for group, items in (changes.get("replace") or {}).items():
        if group not in _GROUPS:
            raise ValueError(f"unknown group {group}")
        for it in items:
            idx = next((i for i, x in enumerate(s[group]) if x["id"] == it.get("id")), None)
            if idx is None:
                raise ValueError(f"no {group} item {it.get('id')} to replace")
            s[group][idx] = it
    for group, items in (changes.get("add") or {}).items():
        if group not in _GROUPS:
            raise ValueError(f"unknown group {group}")
        s[group].extend(items)
    removed = set(changes.get("remove") or [])
    if removed:
        for group in _GROUPS:
            s[group] = [x for x in s[group] if x["id"] not in removed]
        s["mates"] = [
            m for m in s["mates"] if m["part"] not in removed and m["target"] not in removed
        ]
        s["rules"] = [r for r in s["rules"] if r["a"] not in removed and r["b"] not in removed]
    for k in ("title", "notes", "segments"):
        if k in changes:
            s[k] = changes[k]
    return validate(s)


def revise(
    state: dict[str, Any],
    new_spec: dict[str, Any],
    *,
    actor: str,
    at: str,
    reason: str,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    new_spec = validate(new_spec)
    if convert.digest(new_spec) == convert.digest(state["spec"]) and not extra:
        raise ValueError("the change leaves the geometry unchanged")
    d = diff(state["spec"], new_spec)
    state["versions"][-1]["results"] = {
        "verdict": (state.get("checks") or {}).get("verdict"),
        "export_sha256": (state.get("export") or {}).get("sha256"),
    }
    state["version"] += 1
    state["spec"] = new_spec
    entry = {
        "version": state["version"],
        "parent": state["version"] - 1,
        "actor": actor,
        "reason": reason,
        "at": at,
        "digest": convert.digest(new_spec),
        "diff": d,
        "design_version": state["links"].get("design_version"),
    }
    if extra:
        entry.update(extra)
    state["versions"].append(entry)
    if len(state["versions"]) > MAX_VERSIONS:
        state["versions"] = [state["versions"][0], *state["versions"][-(MAX_VERSIONS - 1) :]]
    for k in DERIVED:
        state.pop(k, None)
    state["status"] = "draft"
    return d


def advance(state: dict[str, Any], target: str, *, actor: str, at: str, reason: str) -> bool:
    cur = state["status"]
    if STATES.index(target) <= STATES.index(cur):
        return False
    state["lifecycle"].append(
        {
            "from": cur,
            "to": target,
            "actor": actor,
            "reason": reason,
            "at": at,
            "spec_version": state["version"],
        }
    )
    state["status"] = target
    return True


def staleness(state: dict[str, Any], design: dict[str, Any] | None) -> dict[str, Any]:
    """Whether the design changed since this geometry was drawn from it, and how."""
    links = state["links"]
    if not links.get("design_id"):
        return {"status": "not_linked", "stale": False}
    if design is None:
        return {
            "status": "design_missing",
            "stale": True,
            "statement": "the linked design no longer exists; the geometry is kept as is",
        }
    linked, current = links.get("design_version"), design.get("version")
    base = {"design_version_linked": linked, "design_version_current": current}
    if linked == current:
        return {**base, "status": "current", "stale": False}
    cfg = links.get("configuration")
    available = cfg is None or any(c["id"] == cfg for c in design.get("configurations") or [])
    params, _ = convert.parameter_values(design, cfg if available else None)
    by_option = (
        set()
        if available
        else {
            p["name"]
            for v in design["spec"].get("variables", [])
            for o in v.get("options", [])
            for p in o.get("sets", [])
        }
        | {v["name"] for v in design["spec"].get("variables", [])}
    )
    changed, not_compared = [], []
    for name, old in (state.get("bound") or {}).items():
        if name in by_option:
            not_compared.append(name)
            continue
        p = params.get(name)
        now = (
            {"value": p.get("value"), "unit": p.get("unit"), "origin": p.get("origin")}
            if p is not None
            else {"missing": True}
        )
        if now != old:
            changed.append({"parameter": name, "was": old, "now": now})
    out = {
        **base,
        "status": "stale",
        "stale": True,
        "changed_parameters": changed,
        "geometry_relevant": bool(changed),
        "statement": STALE_NOTE,
    }
    if not available:
        out["configuration_unavailable"] = cfg
        out["not_compared"] = sorted(not_compared)
        out["note"] = (
            f"configuration {cfg} is not in the current design version (its "
            "configurations are regenerated per version); option values could not be "
            "compared"
        )
    return out


def sync(
    state: dict[str, Any], design_id: str, design: dict[str, Any], *, configuration: str | None
) -> tuple[dict[str, Any], dict[str, Any]]:
    """A new specification with every bound dimension re-read from the current design (and
    new components added as unplaced parts). Returns (spec, report)."""
    params, _ = convert.parameter_values(design, configuration)
    spec = json.loads(json.dumps(state["spec"]))
    version = design.get("version", 1)
    changed: list[str] = []
    reref: list[str] = []  # same value, provenance now points at the current design version
    for p in spec["parts"]:
        for name, d in list(p["dims"].items()):
            pname = d.get("parameter")
            if not pname:
                continue
            factor = 0.5 if pname.endswith("_diameter") and name == "radius" else 1.0
            nd = (
                convert.bind(params[pname], design_id, version, factor)
                if pname in params
                else {
                    "value": None,
                    "parameter": pname,
                    "required_source": f"design parameter {pname} (no longer in the design)",
                }
            )
            if nd != d:
                p["dims"][name] = nd
                key = ("value", "unit", "origin")
                if any(nd.get(k) != d.get(k) for k in key):
                    changed.append(f"{p['id']}.{name}")
                else:
                    reref.append(f"{p['id']}.{name}")
    comps = {c["id"]: c for c in design["spec"].get("components", [])}
    have = {p.get("component_id") for p in spec["parts"]}
    fresh, _n, _b = convert.draft(design_id, design, configuration=configuration)
    added = [p for p in fresh["parts"] if p["component_id"] not in have]
    spec["parts"] += added
    spec["design_version"] = version
    spec["configuration"] = configuration
    spec["design_interfaces"] = fresh["design_interfaces"]
    orphaned = sorted(
        p["id"] for p in spec["parts"] if p.get("component_id") and p["component_id"] not in comps
    )
    report = {
        "changed_dimensions": changed,
        "provenance_updated": len(reref),
        "added_parts": [p["id"] for p in added],
        "parts_without_design_component": orphaned,
        "bound": convert.bound_values(params, spec),
    }
    return validate(spec), report
