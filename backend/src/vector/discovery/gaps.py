"""Knowledge-gap detection by explicit rules over the knowledge map and contradictions.

Every gap names the items, variables, models or datasets behind it and their provenance.
``novelty`` is always ``local_only``: a gap means "not covered by the knowledge recorded in
this project", never "unknown to science".
"""

from __future__ import annotations

from typing import Any

from vector.discovery.knowledge import EVIDENTIAL
from vector.discovery.spec import DiscoverySpec

KINDS = (
    "unanswered_question",
    "conflicting_findings",
    "missing_measurement",
    "weak_assumption",
    "insufficient_evidence",
    "uninvestigated_relationship",
    "model_limitation",
)
_IMPORTED_KIND = {
    "unanswered_question": "unanswered_question",
    "conflicting_findings": "conflicting_findings",
    "missing_corroboration": "insufficient_evidence",
    "stated_limitation": "model_limitation",
}
MAX_GAPS = 80


def find(
    spec: DiscoverySpec,
    kmap: dict[str, Any],
    contradictions: list[dict[str, Any]],
    imported: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    items = {i["id"]: i for i in kmap["items"]}
    var = kmap["variables"]
    out: list[dict[str, Any]] = []

    def gap(
        kind: str,
        statement: str,
        basis: str,
        *,
        items_: list[str] | None = None,
        variables: list[str] | None = None,
        models: list[str] | None = None,
        datasets: list[str] | None = None,
        provenance: list[dict[str, Any]] | None = None,
        severity: str = "medium",
        **extra: Any,
    ) -> None:
        prov = list(provenance or [])
        for i in items_ or []:
            prov.extend(items[i]["provenance"])
        out.append(
            {
                "kind": kind,
                "statement": statement,
                "basis": basis,
                "items": items_ or [],
                "variables": variables or [],
                "models": models or [],
                "datasets": datasets or [],
                "provenance": prov[:12],
                "severity": severity,
                "novelty": "local_only",
                **extra,
            }
        )

    # 1. open questions: declared unanswered; related recorded knowledge is listed
    for q in spec.open_questions:
        related = sorted({i for v in q.variables for i in var.get(v, {}).get("items", [])})
        evid = [i for i in related if items[i]["kind"] in EVIDENTIAL]
        gap(
            "unanswered_question",
            q.text,
            f"declared open; {len(evid)} evidential item(s) relate to its variables"
            if q.variables
            else "declared open; no variables named",
            items_=related[:10],
            variables=q.variables,
            question=q.id,
            provenance=[{"source": "user", "note": f"open question {q.id}"}],
            severity="high" if not evid else "medium",
        )
    # 2. contradictions
    for c in contradictions:
        gap(
            "conflicting_findings",
            f"Conflicting records: {c['detail']}",
            f"contradiction {c['id']} ({c['basis']}, {c['severity']})",
            items_=c["items"],
            variables=c["variables"],
            contradiction=c["id"],
            provenance=c["provenance"] if not c["items"] else None,
            severity="high" if c["severity"] == "direct" else "medium",
        )
    # 3. missing measurements: variables a model needs, or an unknown names, with no value
    for v, e in var.items():
        if e["measured_in"] or e["datasets"]:
            continue
        unknown_items = [i for i in e["items"] if items[i]["kind"] == "unknown"]
        if e["models"] or unknown_items:
            gap(
                "missing_measurement",
                f"No measured value of {v} is recorded",
                (
                    "needed by model(s) " + ", ".join(e["models"])
                    if e["models"]
                    else "named as unknown by " + ", ".join(unknown_items)
                ),
                items_=unknown_items,
                variables=[v],
                models=e["models"],
                severity="high" if e["models"] else "medium",
            )
    # 4. weakly supported assumptions
    for i in kmap["items"]:
        if i["kind"] != "assumption":
            continue
        support = [
            j["id"]
            for j in kmap["items"]
            if j["id"] != i["id"]
            and i["id"] not in j["derived_from"]  # a conclusion cannot support its premise
            and j["kind"] in EVIDENTIAL
            and set(i["variables"])
            and set(i["variables"]) <= set(j["variables"])
            and j["polarity"] == i["polarity"]
        ]
        if support:
            continue
        dependants = [j["id"] for j in kmap["items"] if i["id"] in j["derived_from"]]
        gap(
            "weak_assumption",
            f"Assumption without recorded support: {i['statement']}",
            "no established, source-supported or derived item states the same"
            + (f"; {len(dependants)} item(s) are derived from it" if dependants else ""),
            items_=[i["id"], *dependants][:10],
            variables=i["variables"],
            severity="high" if dependants else "medium",
        )
    for m in kmap["models"]:
        for a in m["assumptions"]:
            gap(
                "weak_assumption",
                f"Model {m['id']} assumes: {a}",
                "a model assumption; no recorded item tests it",
                models=[m["id"]],
                provenance=m["provenance"],
                severity="low",
            )
    # 5. insufficient evidence
    for i in kmap["items"]:
        if i["kind"] == "source_supported" and i["independent_sources"] < 2:
            corroborating = [
                j["id"]
                for j in kmap["items"]
                if j["id"] != i["id"]
                and j["kind"] in EVIDENTIAL
                and i["variables"]
                and set(i["variables"]) <= set(j["variables"])
                and j["polarity"] == i["polarity"]
            ]
            if not corroborating:
                gap(
                    "insufficient_evidence",
                    f"Single-source claim: {i['statement']}",
                    "one source and no corroborating item",
                    items_=[i["id"]],
                    variables=i["variables"],
                    severity="medium",
                )
        if i["kind"] == "derived":
            weak = [d for d in i["derived_from"] if items[d]["kind"] not in EVIDENTIAL]
            if weak:
                gap(
                    "insufficient_evidence",
                    f"Derived from unsupported premises: {i['statement']}",
                    f"derived from {', '.join(weak)} (assumption/hypothesis/unknown)",
                    items_=[i["id"], *weak],
                    variables=i["variables"],
                    severity="high",
                )
    # 6. relationships stated but not covered by a model or a dataset
    for r in kmap["relations"]:
        if r["quantitatively_covered"]:
            continue
        question_only = not r["items"]
        a, b = r["variables"]
        gap(
            "uninvestigated_relationship",
            f"The relationship between {a} and {b} is "
            + ("asked about but" if question_only else "stated but")
            + " not covered by any model or dataset here",
            "relationship of items " + ", ".join(r["items"])
            if r["items"]
            else "named together in an open question",
            items_=r["items"][:10],
            variables=[a, b],
            severity="medium" if r["evidential_items"] else "low",
        )
    # 7. model limitations and spec-level limitations
    for m in kmap["models"]:
        for lim in m["limitations"]:
            gap(
                "model_limitation",
                f"Model {m['id']} ({m['name']}): {lim}",
                "a limitation stated for the model",
                models=[m["id"]],
                variables=[m["target"]],
                provenance=m["provenance"],
                severity="medium",
            )
        untested = not any(m["target"] in d["columns"] for d in kmap["datasets"])
        if untested:
            gap(
                "model_limitation",
                f"Model {m['id']} ({m['name']}) has no observed data for its target "
                f"{m['target']} in this project",
                "the model cannot be compared with observations here",
                models=[m["id"]],
                variables=[m["target"]],
                provenance=m["provenance"],
                severity="medium",
            )
    for lim in spec.limitations:
        gap(
            "model_limitation",
            lim,
            "a known limitation stated in the specification",
            provenance=[{"source": "user", "note": "specification limitation"}],
            severity="low",
        )
    # imported research gaps keep their own provenance
    for g in imported or []:
        gap(
            _IMPORTED_KIND.get(str(g.get("kind")), "insufficient_evidence"),
            str(g.get("statement") or g.get("description") or "research gap")[:1000],
            f"imported from research gap ({g.get('kind')})",
            provenance=g.get("provenance") or [],
            severity="medium",
            imported=True,
        )
    ordered = sorted(
        out,
        key=lambda g: ({"high": 0, "medium": 1, "low": 2}[g["severity"]], KINDS.index(g["kind"])),
    )
    return [{"id": f"G{n}", **g} for n, g in enumerate(ordered[:MAX_GAPS], 1)]
