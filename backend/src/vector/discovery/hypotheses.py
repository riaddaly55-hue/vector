"""Competing-hypothesis generation by explicit rules.

Each rule produces a *group* of alternatives for one gap, so the alternatives compete instead
of being merged into a single story: a conflict yields "A holds", "B holds", "both hold
under different conditions" and "the disagreement is an artifact"; an uninvestigated
relationship yields "increases", "decreases" and "no association"; candidate models compete
for the same target. Every hypothesis has status ``proposed`` and carries the label
:data:`LABEL`; none is a finding.
"""

from __future__ import annotations

from typing import Any

from vector.discovery.knowledge import EVIDENTIAL
from vector.discovery.spec import DiscoverySpec

LABEL = "HYPOTHESIS (proposed, unverified; not a finding)"
MAX_HYPOTHESES = 60
_SIGN = {"increase": "positive", "decrease": "negative", "null": "none"}
_WORD = {
    "positive": "increases as {a} increases",
    "negative": "decreases as {a} increases",
    "none": "is not associated with {a}",
}


def _short(text: str, n: int = 160) -> str:
    return text if len(text) <= n else text[: n - 1] + "…"


class _Builder:
    def __init__(self, spec: DiscoverySpec, kmap: dict[str, Any]) -> None:
        self.spec = spec
        self.items = {i["id"]: i for i in kmap["items"]}
        self.kmap = kmap
        self.out: list[dict[str, Any]] = []
        self.groups: list[dict[str, Any]] = []

    def group(self, gap_ids: list[str], question: str, members: list[dict[str, Any]]) -> None:
        gid = f"HG{len(self.groups) + 1}"
        ids = []
        for m in members:
            if len(self.out) >= MAX_HYPOTHESES:
                break
            hid = f"H{len(self.out) + 1}"
            ids.append(hid)
            sup = [i for i in m.get("supporting", []) if i in self.items]
            con = [i for i in m.get("conflicting", []) if i in self.items]
            prov: list[dict[str, Any]] = []
            for i in (*sup, *con):
                prov.extend(self.items[i]["provenance"])
            self.out.append(
                {
                    "id": hid,
                    "group": gid,
                    "label": LABEL,
                    "statement": m["statement"],
                    "domain": self.spec.domain,
                    "rule": m["rule"],
                    "gaps": gap_ids,
                    "supporting": sup,
                    "conflicting": con,
                    "assumptions": m.get("assumptions", []),
                    "predictions": m.get("predictions", []),
                    "variables": m.get("variables", []),
                    "explanations": m.get("explanations", []),
                    "models": m.get("models", []),
                    "compatible_with": m.get("compatible_with", []),
                    "status": "proposed",
                    "provenance": [*m.get("provenance", []), *prov][:12],
                }
            )
        for hid in ids:
            h = next(x for x in self.out if x["id"] == hid)
            h["competing_with"] = [x for x in ids if x != hid]
        if ids:
            self.groups.append({"id": gid, "gaps": gap_ids, "question": question, "members": ids})

    def by_polarity(self, a: str, b: str) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {"positive": [], "negative": [], "none": []}
        for i in self.items.values():
            if {a, b} <= set(i["variables"]) and i["polarity"] in _SIGN:
                out[_SIGN[i["polarity"]]].append(i["id"])
        return out

    def sign_prediction(self, a: str, b: str, sign: str) -> dict[str, Any]:
        return {
            "kind": "sign",
            "variables": [a, b],
            "expected": sign,
            "statement": f"in data covering both, {b} " + _WORD[sign].format(a=a),
        }

    # ---- rules ------------------------------------------------------------------------

    def relationship(self, gap_ids: list[str], a: str, b: str, question: str) -> None:
        pol = self.by_polarity(a, b)
        members = []
        for sign in ("positive", "negative", "none"):
            others = [s for s in pol if s != sign]
            members.append(
                {
                    "rule": "relationship_direction",
                    "statement": f"{b} " + _WORD[sign].format(a=a),
                    "supporting": pol[sign],
                    "conflicting": [i for s in others for i in pol[s]],
                    "variables": [a, b],
                    "assumptions": ["the relationship is monotonic over the range considered"]
                    if sign != "none"
                    else ["any association is too weak to detect in the range considered"],
                    "predictions": [self.sign_prediction(a, b, sign)],
                    "explanations": (
                        ["a direct mechanism", "a common cause (confounding)", "reverse direction"]
                        if sign != "none"
                        else ["no mechanism links them", "opposing effects cancel"]
                    ),
                }
            )
        self.group(gap_ids, question, members)

    def conflict(self, gap_ids: list[str], c: dict[str, Any]) -> None:
        a, b = (self.items[c["items"][0]], self.items[c["items"][1]])
        quantity = c["variables"][0] if c["basis"] == "measurement_disagreement" else None
        pair = c["variables"][:2] if len(c["variables"]) >= 2 else None

        def holds(x: dict[str, Any], y: dict[str, Any]) -> dict[str, Any]:
            preds: list[dict[str, Any]] = [
                {
                    "kind": "replication",
                    "items": [x["id"]],
                    "statement": f"an independent study under {x['conditions'] or 'the same'} "
                    "conditions reproduces " + x["id"],
                }
            ]
            if pair and x["polarity"] in _SIGN:
                preds.insert(0, self.sign_prediction(pair[0], pair[1], _SIGN[x["polarity"]]))
            return {
                "rule": "conflict_one_side",
                "statement": f"{x['id']} is correct: {_short(x['statement'])}",
                "supporting": [x["id"]],
                "conflicting": [y["id"]],
                "variables": c["variables"],
                "predictions": preds,
                "explanations": [f"{y['id']} has an error in method, sample or measurement"],
            }

        members = [holds(a, b), holds(b, a)]
        members.append(
            {
                "rule": "conflict_moderator",
                "statement": f"Both {a['id']} and {b['id']} hold under different conditions"
                + (f" ({a['conditions'] or 'unstated'} vs {b['conditions'] or 'unstated'})"),
                # both records are *compatible* with it; neither is evidence for a moderator
                "supporting": [],
                "conflicting": [],
                "compatible_with": [a["id"], b["id"]],
                "variables": c["variables"],
                "assumptions": [
                    "the two records describe different conditions, ranges or populations"
                ],
                "predictions": [
                    {
                        "kind": "condition_dependence",
                        "items": [a["id"], b["id"]],
                        "statement": "the outcome changes with the differing condition "
                        "when everything else is held fixed",
                    }
                ],
                "explanations": [
                    "a moderating variable",
                    "different ranges of the variables",
                    "different populations or materials",
                ],
            }
        )
        members.append(
            {
                "rule": "conflict_artifact",
                "statement": f"The disagreement between {a['id']} and {b['id']} is an artifact of "
                "measurement, method or analysis",
                "supporting": [],
                "conflicting": [],
                "variables": c["variables"],
                "predictions": [
                    *(
                        [
                            {
                                "kind": "measurement_agreement",
                                "items": [a["id"], b["id"]],
                                "quantity": quantity,
                                "statement": "with a common method the two values agree within "
                                "their uncertainties",
                            }
                        ]
                        if quantity
                        else []
                    ),
                    {
                        "kind": "replication",
                        "items": [a["id"], b["id"]],
                        "statement": "repeating both with one protocol removes the disagreement",
                    },
                ],
                "explanations": [
                    "calibration or unit error",
                    "selection or sampling difference",
                    "analysis choice",
                ],
            }
        )
        self.group(gap_ids, f"Which account of {c['detail']} holds?", members)

    def models(self, gap_ids_by_model: dict[str, list[str]]) -> None:
        targets: dict[str, list[Any]] = {}
        for m in self.spec.models:
            targets.setdefault(m.target, []).append(m)
        for target, ms in targets.items():
            gaps = sorted({g for m in ms for g in gap_ids_by_model.get(m.id, [])})
            members = []
            algebraic = [m.id for m in ms if m.kind == "algebraic"]
            for m in ms:
                preds: list[dict[str, Any]] = [
                    {
                        "kind": "model_fit",
                        "model": m.id,
                        "target": target,
                        "statement": f"{m.id} reproduces observed {target} within the relative "
                        f"tolerance {self.spec.tolerance:g}",
                    }
                ]
                if m.kind == "algebraic" and len(algebraic) > 1:
                    preds.append(
                        {
                            "kind": "models_distinct",
                            "models": algebraic,
                            "statement": "the candidate models are not algebraically "
                            "equivalent, so data can distinguish them",
                        }
                    )
                members.append(
                    {
                        "rule": "competing_models",
                        "statement": f"{m.name} ({m.id}) describes {target}",
                        "supporting": [],
                        "conflicting": [],
                        "variables": [target, *m.inputs()],
                        "assumptions": list(m.assumptions),
                        "predictions": preds,
                        "models": [m.id],
                        "explanations": [f"the mechanism encoded by {m.id}"],
                        "provenance": [p.model_dump(exclude_none=True) for p in m.provenance],
                    }
                )
            members.append(
                {
                    "rule": "competing_models",
                    "statement": f"None of the candidate models ({', '.join(m.id for m in ms)}) "
                    f"describes {target} within tolerance: a factor or form is missing",
                    "supporting": [],
                    "conflicting": [],
                    "variables": [target],
                    "predictions": [
                        {
                            "kind": "model_fit",
                            "model": m.id,
                            "target": target,
                            "expected": "misfit",
                            "statement": f"{m.id} misses observed {target} beyond tolerance",
                        }
                        for m in ms
                    ],
                    "models": [m.id for m in ms],
                    "explanations": [
                        "an omitted variable",
                        "a different functional form",
                        "the data are outside the models' validity range",
                    ],
                }
            )
            self.group(gaps, f"Which model, if any, describes {target}?", members)

    def assumption(self, gap_ids: list[str], i: dict[str, Any]) -> None:
        dependants = [j for j in self.items.values() if i["id"] in j["derived_from"]]
        pred_hold: list[dict[str, Any]] = [
            {
                "kind": "assumption_check",
                "items": [i["id"]],
                "statement": f"evidence for the assumption {i['id']} is found",
            }
        ]
        pred_fail: list[dict[str, Any]] = [
            {
                "kind": "assumption_check",
                "items": [i["id"]],
                "expected": "fails",
                "statement": f"evidence against the assumption {i['id']} is found",
            }
        ]
        if len(i["variables"]) >= 2 and i["polarity"] in _SIGN:
            a, b = sorted(i["variables"])[:2]
            sign = _SIGN[i["polarity"]]
            pred_hold.insert(0, self.sign_prediction(a, b, sign))
            other = "none" if sign != "none" else "positive"
            pred_fail.insert(0, self.sign_prediction(a, b, other))
        self.group(
            gap_ids,
            f"Does the assumption {i['id']} hold?",
            [
                {
                    "rule": "assumption_test",
                    "statement": f"The assumption holds: {_short(i['statement'])}",
                    "supporting": [i["id"]],
                    "variables": i["variables"],
                    "predictions": pred_hold,
                },
                {
                    "rule": "assumption_test",
                    "statement": f"The assumption fails: {_short(i['statement'])}"
                    + (
                        f"; {', '.join(j['id'] for j in dependants)} would need revision"
                        if dependants
                        else ""
                    ),
                    "conflicting": [i["id"]],
                    "variables": i["variables"],
                    "predictions": pred_fail,
                    "explanations": ["the assumption was adopted for convenience"],
                },
            ],
        )

    def single_source(self, gap_ids: list[str], i: dict[str, Any]) -> None:
        base: list[dict[str, Any]] = []
        if len(i["variables"]) >= 2 and i["polarity"] in _SIGN:
            a, b = sorted(i["variables"])[:2]
            base = [self.sign_prediction(a, b, _SIGN[i["polarity"]])]
        self.group(
            gap_ids,
            f"Does {i['id']} replicate?",
            [
                {
                    "rule": "replication",
                    "statement": f"{i['id']} replicates: {_short(i['statement'])}",
                    "supporting": [i["id"]],
                    "variables": i["variables"],
                    "predictions": [
                        *base,
                        {
                            "kind": "replication",
                            "items": [i["id"]],
                            "statement": "an independent source reports the same",
                        },
                    ],
                },
                {
                    "rule": "replication",
                    "statement": f"{i['id']} does not replicate",
                    "conflicting": [i["id"]],
                    "variables": i["variables"],
                    "predictions": [
                        {
                            "kind": "replication",
                            "items": [i["id"]],
                            "expected": "fails",
                            "statement": "independent sources do not report it",
                        }
                    ],
                    "explanations": ["chance finding", "a source-specific method or sample"],
                },
            ],
        )


def generate(
    spec: DiscoverySpec,
    kmap: dict[str, Any],
    contradictions: list[dict[str, Any]],
    gaps: list[dict[str, Any]],
    imported: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    b = _Builder(spec, kmap)
    contra = {c["id"]: c for c in contradictions}
    done_pairs: set[tuple[str, str]] = set()
    not_generated: list[dict[str, Any]] = []
    model_gaps: dict[str, list[str]] = {}
    for g in gaps:
        for m in g["models"]:
            model_gaps.setdefault(m, []).append(g["id"])
    for g in gaps:
        kind = g["kind"]
        if kind == "conflicting_findings" and g.get("contradiction") in contra:
            c = contra[g["contradiction"]]
            if len(c["items"]) == 2:
                b.conflict([g["id"]], c)
                done_pairs.add(tuple(sorted(c["variables"][:2])))
                continue
        if (
            kind in ("uninvestigated_relationship", "unanswered_question")
            and len(g["variables"]) >= 2
        ):
            pair = tuple(sorted(g["variables"][:2]))
            if pair not in done_pairs:
                done_pairs.add(pair)
                related = [
                    x["id"]
                    for x in gaps
                    if tuple(sorted(x["variables"][:2])) == pair
                    and x["kind"] in ("uninvestigated_relationship", "unanswered_question")
                ]
                b.relationship(related, pair[0], pair[1], g["statement"])
            continue
        if kind == "weak_assumption" and g["items"]:
            b.assumption([g["id"]], b.items[g["items"][0]])
            continue
        if kind == "insufficient_evidence" and g["items"] and not g.get("imported"):
            i = b.items[g["items"][0]]
            if i["kind"] == "source_supported":
                b.single_source([g["id"]], i)
                continue
        if kind in ("missing_measurement", "model_limitation") and g["models"]:
            continue  # handled by the competing-model groups below
        not_generated.append(
            {
                "gap": g["id"],
                "kind": kind,
                "reason": "no hypothesis rule applies: the gap calls for "
                "evidence (a measurement, a source or a model), not a guess",
            }
        )
    if spec.models:
        b.models(model_gaps)
    for h in imported or []:
        if len(b.out) >= MAX_HYPOTHESES:
            break
        b.group(
            [],
            "imported from research",
            [
                {
                    "rule": "research_import",
                    "statement": str(h.get("statement") or "")[:1000],
                    "provenance": h.get("provenance") or [],
                    "predictions": [
                        {
                            "kind": "replication",
                            "items": [],
                            "statement": "the research's proposed test is carried out",
                        }
                    ],
                }
            ],
        )
    return {
        "hypotheses": b.out,
        "groups": b.groups,
        "not_generated": not_generated[:60],
        "label": LABEL,
    }


def has_evidential_support(h: dict[str, Any], kmap: dict[str, Any]) -> bool:
    kinds = {i["id"]: i["kind"] for i in kmap["items"]}
    return any(kinds.get(i) in EVIDENTIAL for i in h["supporting"])
