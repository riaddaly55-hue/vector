"""Design projects: version history, changes and lifecycle (``design.project.v0``).

A design's specification is versioned. A change never overwrites: it creates the next version
with its actor, reason, parent version and a summary diff, and the earlier specification stays
in the history (and in the persisted version log). Derived results (configurations,
calculations, simulations, sensitivity, comparison, verification) belong to one version and
are cleared when a new version is made; the earlier version's summary is kept in its history
entry.

Lifecycle: ``draft`` -> ``specified`` (structurally valid) -> ``configured`` -> ``evaluated``
-> ``compared`` -> ``verification_recorded``. Moves are automatic and forward only; a new
version returns the design to ``draft`` or ``specified``. No state means "manufactured",
"demonstrated" or "ready for production".
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from vector.design import model
from vector.design.spec import DesignSpec

STATES = ("draft", "specified", "configured", "evaluated", "compared", "verification_recorded")
MAX_VERSIONS = 30
DERIVED = (
    "generation",
    "configurations",
    "calculations",
    "simulations",
    "sensitivity",
    "comparison",
    "refinements",
    "verification",
)
_GROUPS = (
    ("parameters", "name"),
    ("variables", "name"),
    ("equations", "id"),
    ("constraints", "id"),
    ("objectives", "id"),
    ("components", "id"),
    ("interfaces", "id"),
    ("subsystems", "id"),
    ("acceptance", "id"),
)


def validate(spec: dict[str, Any]) -> dict[str, Any]:
    return DesignSpec.model_validate(spec).model_dump(mode="json", by_alias=True)


def digest(spec: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()[:32]


def analyse(state: dict[str, Any]) -> None:
    """(Re)compute the static checks of the current specification."""
    checks = model.check(state["spec"])
    state["checks"] = checks
    state["structure"] = model.structure(state["spec"], checks)


def new(
    spec: dict[str, Any], *, actor: str, at: str, reason: str, links: dict[str, Any]
) -> dict[str, Any]:
    spec = validate(spec)
    state: dict[str, Any] = {
        "schema_version": "design.project.v0",
        "version": 1,
        "spec": spec,
        "status": "draft",
        "links": links,
        "versions": [
            {
                "version": 1,
                "parent": None,
                "actor": actor,
                "reason": reason,
                "at": at,
                "digest": digest(spec),
                "diff": {},
                "spec": spec,
            }
        ],
        "lifecycle": [],
    }
    analyse(state)
    advance(state, "specified", actor=actor, at=at, reason="structurally valid")
    return state


def diff(old: dict[str, Any], new_spec: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for group, key in _GROUPS:
        a = {x[key]: x for x in old.get(group, [])}
        b = {x[key]: x for x in new_spec.get(group, [])}
        changed = sorted(k for k in a.keys() & b.keys() if a[k] != b[k])
        added, removed = sorted(b.keys() - a.keys()), sorted(a.keys() - b.keys())
        if changed or added or removed:
            out[group] = {"added": added, "removed": removed, "changed": changed}
    if old.get("dynamics") != new_spec.get("dynamics"):
        out["dynamics"] = "changed"
    return out


def apply_changes(spec: dict[str, Any], changes: dict[str, Any]) -> dict[str, Any]:
    """``set``: {parameter name: fields to update}; ``add``: {group: [items]};
    ``replace``: {group: [items]} (an item replaces the one with the same key); ``remove``:
    [names or ids]. The result is validated as a whole."""
    s = json.loads(json.dumps(spec))
    keys = dict(_GROUPS)
    for name, fields in (changes.get("set") or {}).items():
        p = next((x for x in s["parameters"] if x["name"] == name), None)
        if p is None:
            raise ValueError(f"no parameter {name}")
        p.update(fields)
        if fields.get("value") is not None and "origin" not in fields:
            raise ValueError(f"{name}: a new value needs its origin (and source)")
    for group, items in (changes.get("replace") or {}).items():
        if group not in keys:
            raise ValueError(f"unknown group {group}")
        for it in items:
            idx = next(
                (i for i, x in enumerate(s[group]) if x[keys[group]] == it[keys[group]]), None
            )
            if idx is None:
                raise ValueError(f"no {group} item {it[keys[group]]} to replace")
            s[group][idx] = it
    for group, items in (changes.get("add") or {}).items():
        if group == "dynamics":
            s["dynamics"] = items
            continue
        if group not in keys:
            raise ValueError(f"unknown group {group}")
        s[group].extend(items)
    for ref in changes.get("remove") or []:
        if ref == "dynamics":
            s["dynamics"] = None
            continue
        for group, key in _GROUPS:
            s[group] = [x for x in s[group] if x[key] != ref]
        for sub in s["subsystems"]:
            sub["components"] = [c for c in sub["components"] if c != ref]
    for k in ("title", "notes"):
        if k in changes:
            s[k] = changes[k]
    return validate(s)


def revise(
    state: dict[str, Any], new_spec: dict[str, Any], *, actor: str, at: str, reason: str
) -> dict[str, Any]:
    """The next version (never an overwrite)."""
    new_spec = validate(new_spec)
    if digest(new_spec) == digest(state["spec"]):
        raise ValueError("the change leaves the specification unchanged")
    d = diff(state["spec"], new_spec)
    summary = {
        "configurations": len(state.get("configurations") or []),
        "eligible": len(
            [c for c in state.get("configurations") or [] if c.get("eligibility") == "eligible"]
        ),
        "pareto": (state.get("comparison") or {}).get("pareto", []),
        "verification": (state.get("verification") or {}).get("levels"),
    }
    state["versions"][-1]["results"] = summary
    state["version"] += 1
    state["spec"] = new_spec
    state["versions"].append(
        {
            "version": state["version"],
            "parent": state["version"] - 1,
            "actor": actor,
            "reason": reason,
            "at": at,
            "digest": digest(new_spec),
            "diff": d,
            "spec": new_spec,
        }
    )
    if len(state["versions"]) > MAX_VERSIONS:  # the persisted log keeps every version
        state["versions"] = [state["versions"][0], *state["versions"][-(MAX_VERSIONS - 1) :]]
    for k in DERIVED:
        state.pop(k, None)
    state["status"] = "draft"
    analyse(state)
    advance(state, "specified", actor=actor, at=at, reason="structurally valid")
    return d


def advance(state: dict[str, Any], target: str, *, actor: str, at: str, reason: str) -> bool:
    cur = state["status"]
    if STATES.index(target) <= STATES.index(cur):
        return False
    if target != "specified" and not (state.get("structure") or {}).get("valid"):
        return False
    if target == "specified" and not (state.get("structure") or {}).get("valid"):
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
