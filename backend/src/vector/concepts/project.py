"""Concept project state, corrections and version history.

The state holds the current specification and everything derived from it (assessment,
architectures, investigation plan and results, evaluation, prototype plan). Every change to
the specification creates a new version with a diff, an actor and a reason. A *major* change
(the idea, functions, requirements, constraints, targets or parameter values) needs the user,
clears the derived results (they stay summarised in the history) and returns the concept to
``structured``. A *minor* change (confirming inferred elements, adding evidence, models or
architectures, editing descriptions) may come from an agent.
"""

from __future__ import annotations

import copy
import hashlib
import json
from typing import Any

from vector.concepts.spec import ConceptSpec

GROUPS = (
    "functions",
    "desired_outcomes",
    "environment",
    "requirements",
    "constraints",
    "inputs",
    "assumptions",
    "unknowns",
    "technologies",
    "acceptance_criteria",
    "evidence",
    "models",
    "architectures",
)
CONFIRMABLE = set(GROUPS) - {"evidence", "models", "architectures"}
MAJOR_GROUPS = ("functions", "requirements", "constraints")
DERIVED = ("assessment", "architectures", "plan", "results", "evaluation", "prototype")


def digest(spec: dict[str, Any]) -> str:
    blob = json.dumps(spec, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()


def validate(spec: dict[str, Any]) -> dict[str, Any]:
    return ConceptSpec.model_validate(spec).model_dump(mode="json")


def new(spec: dict[str, Any], *, actor: str, at: str) -> dict[str, Any]:
    s = validate(spec)
    return {
        "spec": s,
        "version": 1,
        "status": "structured",
        "history": [
            {
                "version": 1,
                "at": at,
                "actor": actor,
                "change": "created",
                "reason": "concept created",
                "diff": {},
                "digest": digest(s),
            }
        ],
        **{k: None for k in DERIVED},
    }


def _key(group: str, x: dict[str, Any]) -> str:
    return x.get("id") or x.get("name") or json.dumps(x, sort_keys=True)


def diff(old: dict[str, Any], new_: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for g in (*GROUPS, "parameters"):
        a = {_key(g, x): x for x in old.get(g, [])}
        b = {_key(g, x): x for x in new_.get(g, [])}
        d = {
            "added": sorted(set(b) - set(a)),
            "removed": sorted(set(a) - set(b)),
            "changed": sorted(k for k in set(a) & set(b) if a[k] != b[k]),
        }
        if any(d.values()):
            out[g] = d
    for f in ("title", "original_idea", "language", "domains", "flags"):
        if old.get(f) != new_.get(f):
            out[f] = {"changed": True}
    return out


def classify(old: dict[str, Any], new_: dict[str, Any], d: dict[str, Any]) -> str:
    if "original_idea" in d:
        return "major"
    for g in MAJOR_GROUPS:
        if g not in d:
            continue
        if d[g]["added"] or d[g]["removed"]:
            return "major"
        a = {_key(g, x): x for x in old.get(g, [])}
        b = {_key(g, x): x for x in new_.get(g, [])}
        for k in d[g]["changed"]:
            x, y = dict(a[k]), dict(b[k])
            x.pop("confirmed", None)
            y.pop("confirmed", None)
            if x != y:
                return "major"
    if "parameters" in d:
        a = {p["name"]: p for p in old.get("parameters", [])}
        b = {p["name"]: p for p in new_.get("parameters", [])}
        if d["parameters"]["removed"]:
            return "major"
        if any(b[k].get("value") is not None for k in d["parameters"]["added"]):
            return "major"  # a new numerical value enters the concept
        for k in d["parameters"]["changed"]:
            if any(
                a[k].get(f) != b[k].get(f) for f in ("value", "unit", "range", "expression", "kind")
            ):
                return "major"
    return "minor"


def correct(spec: dict[str, Any], corrections: dict[str, Any]) -> dict[str, Any]:
    """Apply user/agent corrections to a specification and validate the result.

    Supported keys: ``confirm`` (ids of inferred elements), ``remove`` (ids or parameter
    names), ``set`` (top-level fields: title, environment… replaced wholesale), ``add``
    (group -> list of elements, appended or replacing the element with the same id/name)."""
    s = copy.deepcopy(spec)
    for i in corrections.get("confirm", []):
        hit = False
        for g in GROUPS:
            for x in s.get(g, []):
                if x.get("id") == i and g in CONFIRMABLE:
                    x["confirmed"] = True
                    hit = True
        if i in s.get("domains", []):
            hit = True
        if not hit:
            raise ValueError(f"nothing to confirm with id {i}")
    for i in corrections.get("remove", []):
        before = sum(len(s.get(g, [])) for g in (*GROUPS, "parameters")) + len(s["domains"])
        for g in GROUPS:
            s[g] = [x for x in s.get(g, []) if x.get("id") != i]
        s["parameters"] = [p for p in s.get("parameters", []) if p["name"] != i]
        s["domains"] = [d for d in s.get("domains", []) if d != i]
        after = sum(len(s.get(g, [])) for g in (*GROUPS, "parameters")) + len(s["domains"])
        if after == before:
            raise ValueError(f"nothing to remove with id {i}")
    for f, v in (corrections.get("set") or {}).items():
        if f in ("schema_version",):
            continue
        s[f] = v
    for g, items in (corrections.get("add") or {}).items():
        if g not in (*GROUPS, "parameters", "domains"):
            raise ValueError(f"cannot add to {g}")
        cur = s.setdefault(g, [])
        for it in items:
            if g == "domains":
                if it not in cur:
                    cur.append(it)
                continue
            k = _key(g, it)
            idx = next((n for n, x in enumerate(cur) if _key(g, x) == k), None)
            if idx is None:
                cur.append(it)
            else:
                cur[idx] = it
    return validate(s)


def update(
    state: dict[str, Any],
    new_spec: dict[str, Any],
    *,
    actor: str,
    by_user: bool,
    reason: str,
    at: str,
) -> tuple[dict[str, Any], str, dict[str, Any]]:
    """A new version of the state. Returns (state, change kind, diff); raises PermissionError
    for a major change not made by the user and ValueError when nothing changed."""
    old = state["spec"]
    s = validate(new_spec)
    d = diff(old, s)
    if not d:
        raise ValueError("the specification is unchanged")
    kind = classify(old, s, d)
    if kind == "major" and not by_user:
        raise PermissionError("a major change to the concept needs the user")
    st = copy.deepcopy(state)
    st["spec"] = s
    st["version"] = state["version"] + 1
    entry: dict[str, Any] = {
        "version": st["version"],
        "at": at,
        "actor": actor,
        "change": kind,
        "reason": reason,
        "diff": d,
        "digest": digest(s),
    }
    if kind == "major":
        entry["superseded_results"] = {k: bool(state.get(k)) for k in DERIVED}
        if state.get("assessment"):
            entry["previous_classification"] = state["assessment"]["classification"][
                "classification"
            ]
        for k in DERIVED:
            st[k] = None
    st["history"].append(entry)
    return st, kind, d
