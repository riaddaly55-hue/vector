"""Contradiction analysis: explicit conflicts, opposite directions of the same relationship
and disagreeing measurements of the same quantity. A contradiction says that two recorded
items cannot both hold as stated; it does not say which one is wrong.
"""

from __future__ import annotations

import math
from itertools import combinations
from typing import Any

from vector.discovery.knowledge import EVIDENTIAL
from vector.discovery.spec import DiscoverySpec

_OPPOSITE = {("increase", "decrease"), ("decrease", "increase")}
_EFFECT = {"increase", "decrease"}


def _severity(kinds: tuple[str, str]) -> str:
    n = sum(k in EVIDENTIAL for k in kinds)
    return "direct" if n == 2 else "partial" if n == 1 else "speculative"


def find(
    spec: DiscoverySpec, kmap: dict[str, Any], imported: list[dict[str, Any]] | None = None
) -> list[dict[str, Any]]:
    by_id = {i["id"]: i for i in kmap["items"]}
    found: dict[tuple[str, str, str], dict[str, Any]] = {}

    def add(a: str, b: str, basis: str, detail: str, variables: list[str]) -> None:
        x, y = sorted((a, b))
        key = (x, y, basis)
        if key in found:
            return
        ia, ib = by_id[x], by_id[y]
        found[key] = {
            "items": [x, y],
            "basis": basis,
            "detail": detail,
            "variables": variables,
            "kinds": [ia["kind"], ib["kind"]],
            "severity": _severity((ia["kind"], ib["kind"])),
            "conditions": [ia["conditions"], ib["conditions"]],
            "provenance": [*ia["provenance"], *ib["provenance"]][:12],
        }

    for i in kmap["items"]:
        for other in i["conflicts_with"]:
            add(
                i["id"],
                other,
                "declared",
                "recorded as conflicting by the user or source",
                sorted(set(i["variables"]) & set(by_id[other]["variables"])),
            )
    for a, b in combinations(kmap["items"], 2):
        if "unknown" in (a["kind"], b["kind"]):
            continue
        shared = sorted(set(a["variables"]) & set(b["variables"]))
        pa, pb = a["polarity"], b["polarity"]
        if len(shared) >= 2 and ((pa, pb) in _OPPOSITE):
            add(
                a["id"],
                b["id"],
                "opposite_direction",
                f"one states an increase, the other a decrease, for {', '.join(shared)}",
                shared,
            )
        elif len(shared) >= 2 and {pa, pb} & _EFFECT and "null" in (pa, pb):
            add(
                a["id"],
                b["id"],
                "effect_vs_null",
                f"one states an effect, the other no effect, for {', '.join(shared)}",
                shared,
            )
        for ma in a["measurements"]:
            for mb in b["measurements"]:
                d = _disagree(ma, mb, spec.tolerance)
                if d:
                    add(a["id"], b["id"], "measurement_disagreement", d, [ma["quantity"]])
    out = []
    for n, c in enumerate(found.values(), 1):
        out.append({"id": f"C{n}", "origin": "rule", **c})
    for n, c in enumerate(imported or [], len(out) + 1):
        out.append(
            {
                "id": f"C{n}",
                "origin": "research",
                "items": [],
                "basis": "imported",
                "detail": str(c.get("detail") or c.get("statement") or "")[:500],
                "variables": [],
                "kinds": [],
                "severity": "partial",
                "conditions": [],
                "provenance": c.get("provenance") or [],
            }
        )
    return out[:100]


def _disagree(ma: dict[str, Any], mb: dict[str, Any], tol: float) -> str | None:
    if ma["quantity"] != mb["quantity"] or (ma.get("unit") or "") != (mb.get("unit") or ""):
        return None  # different quantities or units: not compared (no conversion is guessed)
    a, b = float(ma["value"]), float(mb["value"])
    ua, ub = ma.get("uncertainty"), mb.get("uncertainty")
    if ua is not None and ub is not None and (ua > 0 or ub > 0):
        z = abs(a - b) / math.hypot(ua, ub)
        if z > 2:
            return (
                f"{ma['quantity']}: {a:g} ± {ua:g} vs {b:g} ± {ub:g} "
                f"({z:.2g} combined standard uncertainties apart, threshold 2)"
            )
        return None
    scale = max(abs(a), abs(b))
    if scale > 0 and abs(a - b) / scale > tol:
        return (
            f"{ma['quantity']}: {a:g} vs {b:g} (relative difference "
            f"{abs(a - b) / scale:.2g} > tolerance {tol:g}; no uncertainties supplied)"
        )
    return None
