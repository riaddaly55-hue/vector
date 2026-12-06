"""Knowledge mapping: what is recorded, at which epistemic level, from where, and how the
variables relate. Nothing here judges truth; the map only organises the specification.
"""

from __future__ import annotations

import re
from itertools import combinations
from typing import Any

from vector.discovery.spec import KINDS, DiscoverySpec, KnowledgeItem

SCHEMA = "discovery.knowledge_map.v0"
EVIDENTIAL = ("established", "source_supported", "derived")  # items that count as support
SPECULATIVE = ("assumption", "hypothesis", "unknown")
LEVEL = {
    "established": 3,
    "source_supported": 2,
    "derived": 2,
    "assumption": 1,
    "hypothesis": 0,
    "unknown": 0,
}


def item_variables(item: KnowledgeItem, known: list[str]) -> list[str]:
    """Declared variables, measured quantities and known variable names in the statement."""
    out = dict.fromkeys([*item.variables, *(m.quantity for m in item.measurements)])
    for name in known:
        if name not in out and re.search(
            rf"(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9_])", item.statement
        ):
            out[name] = None
    return list(out)


def provenance_refs(item: KnowledgeItem) -> list[dict[str, Any]]:
    return [p.model_dump(exclude_none=True) for p in item.provenance]


def independent_sources(item: KnowledgeItem) -> int:
    return len({(p.source, p.ref or p.note) for p in item.provenance})


def build(spec: DiscoverySpec) -> dict[str, Any]:
    names = spec.variables()
    items: list[dict[str, Any]] = []
    var_index: dict[str, dict[str, Any]] = {
        v: {
            "items": [],
            "measured_in": [],
            "models": [],
            "datasets": [],
            "questions": [],
            "units": [],
            "support": 0,
        }
        for v in names
    }
    for k in spec.knowledge:
        vs = item_variables(k, names)
        items.append(
            {
                "id": k.id,
                "kind": k.kind,
                "statement": k.statement,
                "variables": vs,
                "polarity": k.effective_polarity(),
                "measurements": [m.model_dump(exclude_none=True) for m in k.measurements],
                "conditions": k.conditions,
                "derived_from": list(k.derived_from),
                "conflicts_with": list(k.conflicts_with),
                "provenance": provenance_refs(k),
                "independent_sources": independent_sources(k),
                "design": k.design,
            }
        )
        for v in vs:
            e = var_index.setdefault(
                v,
                {
                    "items": [],
                    "measured_in": [],
                    "models": [],
                    "datasets": [],
                    "questions": [],
                    "units": [],
                    "support": 0,
                },
            )
            e["items"].append(k.id)
            e["support"] = max(e["support"], LEVEL[k.kind])
        for ms in k.measurements:
            var_index[ms.quantity]["measured_in"].append(k.id)
            if ms.unit and ms.unit not in var_index[ms.quantity]["units"]:
                var_index[ms.quantity]["units"].append(ms.unit)
    for m in spec.models:
        for v in dict.fromkeys([m.target, *m.inputs()]):
            var_index[v]["models"].append(m.id)
    for d in spec.datasets:
        for c in d.columns:
            var_index[c]["datasets"].append(d.id)
            if c in d.units and d.units[c] not in var_index[c]["units"]:
                var_index[c]["units"].append(d.units[c])
    for q in spec.open_questions:
        for v in q.variables:
            var_index[v]["questions"].append(q.id)

    relations = _relations(spec, items)
    layers = {kind: [i["id"] for i in items if i["kind"] == kind] for kind in KINDS}
    sources: dict[str, int] = {}
    for i in items:
        for p in i["provenance"]:
            sources[p["source"]] = sources.get(p["source"], 0) + 1
    return {
        "schema": SCHEMA,
        "objective": spec.objective,
        "domain": spec.domain,
        "items": items,
        "layers": layers,
        "variables": var_index,
        "relations": relations,
        "models": [
            {
                "id": m.id,
                "name": m.name,
                "kind": m.kind,
                "target": m.target,
                "inputs": m.inputs(),
                "assumptions": m.assumptions,
                "limitations": m.limitations,
                "provenance": [p.model_dump(exclude_none=True) for p in m.provenance],
            }
            for m in spec.models
        ],
        "datasets": [
            {
                "id": d.id,
                "name": d.name,
                "columns": list(d.columns),
                "rows": d.rows(),
                "conditions": d.conditions,
                "provenance": [p.model_dump(exclude_none=True) for p in d.provenance],
            }
            for d in spec.datasets
        ],
        "questions": [q.model_dump() for q in spec.open_questions],
        "coverage": {
            "items": len(items),
            "by_kind": {kind: len(ids) for kind, ids in layers.items()},
            "provenance_sources": sources,
            "variables": len(var_index),
            "measured_variables": sorted(
                v for v, e in var_index.items() if e["measured_in"] or e["datasets"]
            ),
            "unsupported_variables": sorted(v for v, e in var_index.items() if e["support"] < 2),
        },
        "note": "A map of the recorded knowledge only; it says nothing about knowledge outside "
        "this project.",
    }


def _relations(spec: DiscoverySpec, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Variable pairs that items state something about, and whether a model or a dataset in
    the specification covers the pair quantitatively."""
    pairs: dict[tuple[str, str], dict[str, Any]] = {}
    for i in items:
        for a, b in combinations(sorted(i["variables"]), 2):
            r = pairs.setdefault(
                (a, b), {"variables": [a, b], "items": [], "polarities": {}, "kinds": {}}
            )
            r["items"].append(i["id"])
            r["polarities"][i["id"]] = i["polarity"]
            r["kinds"][i["id"]] = i["kind"]
    for q in spec.open_questions:
        for a, b in combinations(sorted(q.variables), 2):
            pairs.setdefault(
                (a, b), {"variables": [a, b], "items": [], "polarities": {}, "kinds": {}}
            )
    out = []
    for (a, b), r in sorted(pairs.items()):
        models = [m.id for m in spec.models if {a, b} <= {m.target, *m.inputs()}]
        datasets = [d.id for d in spec.datasets if {a, b} <= set(d.columns)]
        evidential = [i for i in r["items"] if r["kinds"][i] in EVIDENTIAL]
        out.append(
            {
                **r,
                "models": models,
                "datasets": datasets,
                "evidential_items": evidential,
                "quantitatively_covered": bool(models or datasets),
            }
        )
    return out[:400]
