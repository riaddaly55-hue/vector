"""The discovery project state: one JSON document assembled from the library's stages.

``build`` runs mapping → contradictions → gaps → hypotheses → plans → evaluation;
``add_knowledge`` records a new item (and, when the user says so, links it as evidence for or
against a hypothesis) and recomputes the map, contradictions and gaps while keeping the
hypotheses, their evidence and their history; ``regenerate`` adds hypotheses for gaps that
have none, without renumbering existing ones.
"""

from __future__ import annotations

from typing import Any

from vector.discovery import LOCAL_NOVELTY, NOT_A_DISCOVERY, knowledge
from vector.discovery import causal as causal_mod
from vector.discovery import contradictions as contra_mod
from vector.discovery import evaluate as eval_mod
from vector.discovery import gaps as gaps_mod
from vector.discovery import hypotheses as hyp_mod
from vector.discovery import refine as refine_mod
from vector.discovery.investigate import Planner
from vector.discovery.spec import DiscoverySpec, KnowledgeItem

SCHEMA = "discovery.project.v0"


def _analyse(spec: DiscoverySpec, imported: dict[str, Any]) -> tuple[dict[str, Any], ...]:
    kmap = knowledge.build(spec)
    contradictions = contra_mod.find(spec, kmap, imported.get("contradictions"))
    gaps = gaps_mod.find(spec, kmap, contradictions, imported.get("gaps"))
    return kmap, contradictions, gaps  # type: ignore[return-value]


def build(
    spec: DiscoverySpec, *, available: set[str], imported: dict[str, Any] | None = None
) -> dict[str, Any]:
    imported = imported or {}
    kmap, contradictions, gaps = _analyse(spec, imported)
    gen = hyp_mod.generate(spec, kmap, contradictions, gaps, imported.get("hypotheses"))  # type: ignore[arg-type]
    state: dict[str, Any] = {
        "schema": SCHEMA,
        "spec": spec.model_dump(mode="json"),
        "imported": {k: v for k, v in imported.items() if k != "items"},
        "knowledge_map": kmap,
        "contradictions": contradictions,
        "gaps": gaps,
        "hypotheses": gen["hypotheses"],
        "groups": gen["groups"],
        "not_generated": gen["not_generated"],
        "plans": {},
        "evidence": [],
        "history": [],
        "notes": {"hypotheses": NOT_A_DISCOVERY, "gaps": LOCAL_NOVELTY},
    }
    replan(state, available)
    return state


def spec_of(state: dict[str, Any]) -> DiscoverySpec:
    return DiscoverySpec.model_validate(state["spec"])


def replan(state: dict[str, Any], available: set[str], only: list[str] | None = None) -> None:
    spec = spec_of(state)
    planner = Planner(spec, state["knowledge_map"], available)
    for h in state["hypotheses"]:
        if only is None or h["id"] in only:
            state["plans"][h["id"]] = planner.plan(h)
    reevaluate(state)


def evidence_for(state: dict[str, Any], hid: str) -> list[dict[str, Any]]:
    return [e for e in state["evidence"] if e["hypothesis"] == hid]


def reevaluate(state: dict[str, Any]) -> None:
    evals = {}
    for h in state["hypotheses"]:
        plan = state["plans"].get(h["id"])
        evals[h["id"]] = eval_mod.evaluate(
            h, state["knowledge_map"], plan, evidence_for(state, h["id"]), (plan or {}).get("cost")
        )
    state["evaluations"] = evals
    state["ranking"] = eval_mod.rank(state["hypotheses"], evals)
    # Day 18: causal status of every pair and refinement proposals follow the evidence
    state["causal"] = causal_mod.analyse(state)
    state["refinement_proposals"] = refine_mod.proposals(state, state["causal"])
    state["uncertainties"] = uncertainties(state)


def add_knowledge(
    state: dict[str, Any],
    item: KnowledgeItem,
    *,
    available: set[str],
    evidence: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Append ``item``; recompute map, contradictions and gaps. ``evidence`` =
    ``{"hypothesis": H, "outcome": supports|contradicts, "source": source|measurement,
    "actor": ..., "id": ...}`` links the item to a hypothesis as a user-recorded evidence entry."""
    spec_dict = dict(state["spec"])
    spec_dict["knowledge"] = [*spec_dict["knowledge"], item.model_dump(mode="json")]
    spec = DiscoverySpec.model_validate(spec_dict)  # re-validates references and provenance
    state["spec"] = spec.model_dump(mode="json")
    imported = state.get("imported") or {}
    kmap, contradictions, gaps = _analyse(spec, imported)
    state["knowledge_map"], state["contradictions"], state["gaps"] = kmap, contradictions, gaps
    record = None
    if evidence is not None:
        h = next(x for x in state["hypotheses"] if x["id"] == evidence["hypothesis"])
        key = "supporting" if evidence["outcome"] == "supports" else "conflicting"
        if item.id not in h[key]:
            h[key].append(item.id)
        record = {
            "id": evidence["id"],
            "hypothesis": h["id"],
            "step": None,
            "method": evidence["source"],
            "tool": None,
            "computational": False,
            "source": evidence["source"],
            "item": item.id,
            "outcome": evidence["outcome"],
            "basis": f"recorded by {evidence['actor']}: {item.statement[:300]}",
            "provenance": [p.model_dump(exclude_none=True) for p in item.provenance],
            "verification_status": "user_recorded",
        }
        state["evidence"].append(record)
    replan(state, available)
    return record


def regenerate(state: dict[str, Any], available: set[str]) -> list[str]:
    spec = spec_of(state)
    gen = hyp_mod.generate(
        spec,
        state["knowledge_map"],
        state["contradictions"],
        state["gaps"],
        (state.get("imported") or {}).get("hypotheses"),
    )
    seen = {(h["rule"], h["statement"]) for h in state["hypotheses"]}
    n = len(state["hypotheses"])
    g = len(state["groups"])
    added: list[str] = []
    for grp in gen["groups"]:
        members = [h for h in gen["hypotheses"] if h["group"] == grp["id"]]
        if any((h["rule"], h["statement"]) in seen for h in members):
            continue
        if n + len(members) > hyp_mod.MAX_HYPOTHESES:
            break
        g += 1
        gid = f"HG{g}"
        mapping = {}
        for h in members:
            n += 1
            mapping[h["id"]] = f"H{n}"
        for h in members:
            h = {
                **h,
                "id": mapping[h["id"]],
                "group": gid,
                "competing_with": [mapping[x] for x in h["competing_with"]],
            }
            state["hypotheses"].append(h)
            added.append(h["id"])
        state["groups"].append({**grp, "id": gid, "members": [mapping[x] for x in grp["members"]]})
    replan(state, available, only=added)
    return added


def uncertainties(state: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for i in state["knowledge_map"]["items"]:
        if i["kind"] in ("assumption", "unknown", "hypothesis"):
            out.append({"source": i["id"], "kind": i["kind"], "text": i["statement"][:300]})
    for g in state["gaps"]:
        if g["severity"] == "high":
            out.append({"source": g["id"], "kind": "gap", "text": g["statement"][:300]})
    for e in state["evidence"]:
        if e["outcome"] in ("failed", "inconclusive"):
            out.append(
                {"source": e["id"], "kind": f"evidence_{e['outcome']}", "text": e["basis"][:300]}
            )
    for hid, ev in (state.get("evaluations") or {}).items():
        lv = {c["criterion"]: c for c in ev["criteria"]}
        if lv["uncertainty"]["level"] == "high":
            out.append(
                {
                    "source": hid,
                    "kind": "hypothesis_uncertainty",
                    "text": lv["uncertainty"]["basis"],
                }
            )
    for lim in spec_of(state).limitations:
        out.append({"source": "spec", "kind": "limitation", "text": lim[:300]})
    return out[:150]


def add_model_hypotheses(
    state: dict[str, Any],
    accepted: list[dict[str, Any]],
    *,
    available: set[str],
    model: dict[str, Any],
    question: str,
) -> list[str]:
    """Append validated model-proposed hypotheses as one new competing group. They start as
    ``proposed`` like any other; nothing they cite counts as support unless the rule check in
    ``modelassist.parse_hypotheses`` agreed."""
    room = hyp_mod.MAX_HYPOTHESES + 20 - len(state["hypotheses"])
    accepted = accepted[: max(room, 0)]
    if not accepted:
        return []
    gid = f"HG{len(state['groups']) + 1}"
    n = max((int(h["id"][1:]) for h in state["hypotheses"]), default=0)
    ids = [f"H{n + k}" for k in range(1, len(accepted) + 1)]
    prov = {
        "source": "model",
        "ref": model.get("decision_id"),
        "note": f"{model.get('provider')}/{model.get('model')} (unverified model proposal)",
    }
    pair_of: dict[str, set[tuple[str, ...]]] = {}
    for h in state["hypotheses"]:
        pair_of[h["id"]] = {
            tuple(sorted(p["variables"][:2]))
            for p in h.get("predictions", [])
            if p.get("kind") == "sign"
        }
    for hid, c in zip(ids, accepted, strict=True):
        pairs = {tuple(sorted(p["variables"][:2])) for p in c["predictions"] if p["kind"] == "sign"}
        rivals = [
            h["id"]
            for h in state["hypotheses"]
            if h["status"] != "superseded" and pairs & pair_of.get(h["id"], set())
        ]
        h = {
            **c,
            "id": hid,
            "group": gid,
            "domain": state["spec"]["domain"],
            "gaps": [],
            "models": [],
            "compatible_with": [],
            "status": "proposed",
            "version": 1,
            "provenance": [prov],
            "competing_with": [x for x in ids if x != hid] + rivals,
        }
        for r in rivals:
            other = next(x for x in state["hypotheses"] if x["id"] == r)
            other["competing_with"] = [*other.get("competing_with", []), hid]
        state["hypotheses"].append(h)
    state["groups"].append(
        {"id": gid, "gaps": [], "question": question[:500], "members": ids, "origin": "model"}
    )
    replan(state, available, only=ids)
    return ids
