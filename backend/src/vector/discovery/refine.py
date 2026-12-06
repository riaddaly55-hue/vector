"""Hypothesis refinement with version history (Day 18).

A refinement never edits a hypothesis in place: evidence was gathered for a specific
statement. ``refine`` creates a new hypothesis (next id, ``version`` + 1, ``refines`` the old
one, same group and competitors) and moves the old one to ``superseded`` through the lifecycle,
recording *why* (reason, the changed fields with their old and new values, the evidence that
prompted it, actor and time). Rejected and superseded hypotheses stay in the project with their
evidence; ``lineage`` returns the whole chain.

``proposals`` suggests refinements when the evidence changes (a scope restriction when results
differ by condition, rewording causal language that only associational evidence supports,
reconsidering a contradicted hypothesis). Proposals are not applied: someone has to call
``refine`` (or reject) explicitly.
"""

from __future__ import annotations

import copy
from typing import Any

from vector.discovery import lifecycle
from vector.discovery.causal import CAUSAL_WORDS
from vector.discovery.evidence import VERIFIED

SCHEMA = "discovery.refinement.v1"
FIELDS = ("statement", "conditions", "assumptions", "predictions", "explanations")


class RefinementError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def refine(
    state: dict[str, Any],
    hid: str,
    *,
    changes: dict[str, Any],
    reason: str,
    actor: str,
    at: str,
    evidence: list[str] | None = None,
    origin: str = "manual",
) -> tuple[dict[str, Any], dict[str, Any]]:
    old = next((h for h in state["hypotheses"] if h["id"] == hid), None)
    if old is None:
        raise RefinementError("not_found", f"no hypothesis {hid}")
    unknown = sorted(set(changes) - set(FIELDS))
    if unknown:
        raise RefinementError("invalid_change", f"cannot change {unknown}; allowed: {FIELDS}")
    diff = {
        k: {"from": copy.deepcopy(old.get(k)), "to": v}
        for k, v in changes.items()
        if v is not None and v != old.get(k)
    }
    if not diff:
        raise RefinementError("no_change", "the refinement changes nothing")
    known = {e["id"] for e in state.get("evidence", [])} | {
        i["id"] for i in state["knowledge_map"]["items"]
    }
    bad = [e for e in evidence or [] if e not in known]
    if bad:
        raise RefinementError("invalid_evidence", f"unknown evidence or items {bad}")
    if "statement" in diff and not str(changes["statement"]).strip():
        raise RefinementError("invalid_change", "the statement cannot be empty")
    t = lifecycle.transition(
        old,
        "superseded",
        actor=actor,
        evidence=[e for e in state.get("evidence", []) if e["hypothesis"] == hid],
        has_plan=hid in state.get("plans", {}),
        reason=reason,
        at=at,
    )  # raises TransitionRefused (e.g. a confirmed hypothesis needs the user)
    new_id = f"H{max(int(h['id'][1:]) for h in state['hypotheses']) + 1}"
    new = copy.deepcopy(old)
    for k, d in diff.items():
        new[k] = d["to"]
    record = {
        "from": hid,
        "to": new_id,
        "version": old.get("version", 1) + 1,
        "reason": reason[:2000],
        "changes": diff,
        "evidence": list(evidence or []),
        "actor": actor,
        "at": at,
        "origin": origin,
    }
    new.update(
        {
            "id": new_id,
            "status": "proposed",
            "version": old.get("version", 1) + 1,
            "refines": hid,
            "lineage": [*old.get("lineage", []), hid],
            "refinement": record,
        }
    )
    old["status"] = "superseded"
    old["superseded_by"] = new_id
    for h in state["hypotheses"]:
        if h["group"] == old["group"] and h["id"] != hid:
            h["competing_with"] = [*h.get("competing_with", []), new_id]
    new["competing_with"] = [x for x in old.get("competing_with", []) if x != hid]
    state["hypotheses"].append(new)
    for g in state["groups"]:
        if g["id"] == old["group"]:
            g["members"].append(new_id)
    t["superseded_by"] = new_id
    state["history"].append(t)
    state.setdefault("refinements", []).append(record)
    return new, t


def lineage(state: dict[str, Any], hid: str) -> list[dict[str, Any]]:
    """Every version of the hypothesis ``hid`` belongs to, oldest first."""
    by = {h["id"]: h for h in state["hypotheses"]}
    if hid not in by:
        return []
    root = hid
    while by[root].get("refines") in by:
        root = by[root]["refines"]
    chain, cur = [], root
    while cur in by:
        h = by[cur]
        chain.append(
            {
                "id": h["id"],
                "version": h.get("version", 1),
                "statement": h["statement"],
                "status": h["status"],
                "refinement": h.get("refinement"),
                "superseded_by": h.get("superseded_by"),
            }
        )
        cur = h.get("superseded_by")
    return chain


def proposals(state: dict[str, Any], causal: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    items = {i["id"]: i for i in state["knowledge_map"]["items"]}
    by_pair = {tuple(p["pair"]): p for p in (causal or {}).get("pairs", [])}
    out: list[dict[str, Any]] = []
    for h in state["hypotheses"]:
        if h["status"] in ("superseded", "rejected"):
            continue
        ev = [e for e in state.get("evidence", []) if e["hypothesis"] == h["id"]]
        good = [
            e
            for e in ev
            if (e.get("computational") and e.get("verification_status") in VERIFIED)
            or e.get("source") in ("source", "measurement")
        ]
        sup = [e for e in good if e["outcome"] == "supports"]
        con = [e for e in good if e["outcome"] == "contradicts"]
        sup_cond = {
            items[i]["conditions"]
            for i in h.get("supporting", [])
            if items.get(i, {}).get("conditions")
        }
        con_cond = {
            items[i]["conditions"]
            for i in h.get("conflicting", [])
            if items.get(i, {}).get("conditions")
        }
        if (
            (sup or h.get("supporting"))
            and (con or h.get("conflicting"))
            and sup_cond
            and con_cond
            and sup_cond != con_cond
        ):
            out.append(
                {
                    "hypothesis": h["id"],
                    "kind": "restrict_scope",
                    "suggested": {"conditions": "; ".join(sorted(sup_cond))[:300]},
                    "reason": "supporting and conflicting records come from different conditions "
                    f"({'; '.join(sorted(sup_cond))} vs {'; '.join(sorted(con_cond))})",
                    "evidence": [*h.get("supporting", []), *h.get("conflicting", [])][:10],
                }
            )
        if con and h["status"] in ("contradicted", "under_investigation", "inconclusive"):
            out.append(
                {
                    "hypothesis": h["id"],
                    "kind": "reconsider",
                    "suggested": None,
                    "reason": f"{len(con)} verified record(s) contradict it: reject it, or refine "
                    "it (scope, form or assumptions) and investigate the new version",
                    "evidence": [e["id"] for e in con],
                }
            )
        if CAUSAL_WORDS.search(h["statement"]):
            vs = sorted(set(h.get("variables", [])))[:2]
            p = by_pair.get(tuple(vs)) if len(vs) == 2 else None
            if p is not None and not p["causal_claim_allowed"]:
                out.append(
                    {
                        "hypothesis": h["id"],
                        "kind": "reword_associational",
                        "suggested": {
                            "statement": f"{vs[1]} is associated with {vs[0]} (direction and "
                            "causation not established)"
                        },
                        "reason": f"causal wording, but the pair's causal status is "
                        f"{p['causal_status']}",
                        "evidence": p["items"][:10],
                    }
                )
    return out[:60]
