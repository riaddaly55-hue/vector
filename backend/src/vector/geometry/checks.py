"""Geometry checks (``geometry.checks.v0``).

* **Validation:** invalid dimensions, undefined references, invalid transforms, assembly
  cycles and depth, misaligned or circular mates, missing dimensions, unplaced parts.
* **Interference:** every pair of placed parts is classified (``separated``, ``touching``,
  ``overlapping``, ``overlap_suspected``) with the method that decided it. A world-aligned
  bounding-box overlap is reported separately and is never called a collision.
* **Rules:** clearance and containment rules, plus the containment implied by a
  sub-assembly's envelope: ``satisfied``, ``violated`` or ``unknown`` (with the reason).
* **Traceability:** each part's component, each dimension's origin and design parameter, and
  design interfaces that no mate realises.

The checks describe the geometric model only. They say nothing about tolerances, materials,
fasteners, manufacturing processes or a built assembly.
"""

from __future__ import annotations

import itertools
import math
from typing import Any

from vector.geometry import collide, shapes
from vector.geometry import transform as tf
from vector.geometry.assembly import metres, resolve

MAX_PAIRS = 7_260  # 121 choose 2
NOTE = (
    "Geometric model checks only: bounding-box overlap is not interference, distances are those "
    "of the idealised primitives, and nothing here assesses tolerances, materials, assembly "
    "processes or manufacturability."
)


def _mm(v: float | None) -> float | None:
    return None if v is None else round(v * 1000, 6)


def _rule(
    rule: dict[str, Any], rel: dict[str, Any] | None, cont: dict[str, Any] | None
) -> dict[str, Any]:
    need = metres(rule["min"], rule["unit"])
    out = {
        "id": rule["id"],
        "kind": rule["kind"],
        "a": rule["a"],
        "b": rule["b"],
        "min_mm": _mm(need),
        "hard": rule.get("hard", True),
        "requirement": rule.get("requirement", ""),
    }
    if rule["kind"] == "contained":
        if cont is None:
            return {**out, "status": "unknown", "reason": "a part is not placed or not complete"}
        if cont["status"] == "not_checkable":
            return {**out, "status": "unknown", "reason": cont["reason"]}
        margin = cont["margin"]
        ok = cont["status"] == "inside" and margin >= need - collide.CONTACT
        status = "satisfied" if ok else "violated"
        if not ok and not cont["exact"] and cont["status"] == "inside":
            status = "unknown"
        return {
            **out,
            "status": status,
            "margin_mm": _mm(margin),
            "exact": cont["exact"],
            "method": cont["method"],
        }
    if rel is None:
        return {**out, "status": "unknown", "reason": "a part is not placed or not complete"}
    lo, hi = rel["distance"]
    if rel["outcome"] in ("overlapping",):
        status = "violated"
    elif lo >= need - collide.CONTACT:
        status = "satisfied"
    elif hi is not None and hi < need - collide.CONTACT:
        status = "violated"
    else:
        status = "unknown"
    return {
        **out,
        "status": status,
        "distance_mm": [_mm(lo), _mm(hi)],
        "outcome": rel["outcome"],
        "method": rel["method"],
        "exact": rel.get("exact", False),
    }


def check(spec: dict[str, Any], resolved: dict[str, Any] | None = None) -> dict[str, Any]:
    r = resolved or resolve(spec)
    placed: dict[str, shapes.Shape] = r["shapes"]
    parts = {p["id"]: p for p in spec.get("parts", [])}
    problems = list(r["problems"])
    warnings = list(r["warnings"])

    part_rows = []
    missing = []
    for pid, p in parts.items():
        i = r["parts"][pid]
        row: dict[str, Any] = {
            "id": pid,
            "name": p["name"],
            "component_id": p.get("component_id"),
            "kind": p["kind"],
            "status": i["status"],
            "placed_by": i["placed_by"],
            "assembly": p["assembly"],
            "role": p.get("role", "component"),
        }
        if pid in placed:
            s = placed[pid]
            lo, hi = shapes.aabb(s)
            row.update(
                volume_m3=shapes.volume(s),
                aabb_mm=[[_mm(x) for x in lo], [_mm(x) for x in hi]],
                exact_convex=s.exact_convex,
                resolved_kind=s.kind,
            )
        for name in i["missing"]:
            d = p["dims"].get(name, {})
            missing.append(
                {
                    "part": pid,
                    "dimension": name,
                    "parameter": d.get("parameter"),
                    "required_source": d.get("required_source")
                    or f"{name} of {p['name']} (datasheet, drawing or measurement)",
                }
            )
        if i["status"] == "unplaced":
            warnings.append(f"part {pid} has no position (no placement or mate)")
        row["dimensions"] = {
            n: {
                "value": d.get("value"),
                "unit": d.get("unit"),
                "origin": d.get("origin"),
                "parameter": d.get("parameter"),
                "source": (d.get("source") or {}).get("kind"),
            }
            for n, d in p["dims"].items()
        }
        part_rows.append(row)

    # mate normals help the separating-plane search for parts that are meant to touch
    normals: dict[frozenset[str], list[tuple[float, float, float]]] = {}
    for m in spec.get("mates", []):
        if m["part"] in placed and m["target"] in placed:
            t = placed[m["target"]]
            _p, n = shapes.anchor(t, m["target_anchor"])
            normals.setdefault(frozenset((m["part"], m["target"])), []).append(tf.apply_dir(t.T, n))

    rules = list(spec.get("rules", []))
    parent_of = {a["id"]: a.get("parent") or "root" for a in spec.get("assemblies", [])}

    def under(aid: str, top: str) -> bool:
        seen: set[str] = set()
        while aid not in seen and aid != "root":
            if aid == top:
                return True
            seen.add(aid)
            aid = parent_of.get(aid, "root")
        return top == "root"

    for a in spec.get("assemblies", []):
        env = a.get("envelope")
        if not env:
            continue
        if env not in parts:
            problems.append(f"assembly {a['id']}: undefined envelope part {env}")
            continue
        for pid, p in parts.items():
            if pid != env and p.get("role") != "external" and under(p["assembly"], a["id"]):
                rules.append(
                    {
                        "id": f"ENV.{a['id']}.{pid}"[:32],
                        "kind": "contained",
                        "a": pid,
                        "b": env,
                        "min": 0.0,
                        "unit": "mm",
                        "hard": True,
                        "requirement": "",
                        "implied": True,
                    }
                )
    want: dict[frozenset[str], float] = {}
    for ru in rules:
        if ru["kind"] == "clearance":
            k = frozenset((ru["a"], ru["b"]))
            want[k] = max(want.get(k, 0.0), metres(ru["min"], ru["unit"]))

    pairs = []
    counts: dict[str, int] = {}
    relations: dict[frozenset[str], dict[str, Any]] = {}
    ids = sorted(placed)
    for a_id, b_id in itertools.islice(itertools.combinations(ids, 2), MAX_PAIRS):
        a, b = placed[a_id], placed[b_id]
        key = frozenset((a_id, b_id))
        (alo, ahi), (blo, bhi) = shapes.aabb(a), shapes.aabb(b)
        gap = max(max(blo[i] - ahi[i], alo[i] - bhi[i]) for i in range(3))
        if gap > max(want.get(key, 0.0), collide.CONTACT) and "hollow_box" not in (a.kind, b.kind):
            rel: dict[str, Any] = {
                "aabb_overlap": False,
                "aabb_gap": gap,
                "outcome": "separated",
                "relation": "apart",
                "method": "aabb",
                "distance": [gap, None],
                "exact": False,
            }
        else:
            rel = collide.pair(a, b, normals.get(key))
        relations[key] = rel
        counts[rel["outcome"]] = counts.get(rel["outcome"], 0) + 1
        if rel["outcome"] != "separated" or rel["aabb_overlap"] or key in want:
            pairs.append(
                {
                    "a": a_id,
                    "b": b_id,
                    **{k: v for k, v in rel.items() if k not in ("distance", "aabb_gap")},
                    "distance_mm": [_mm(x) for x in rel["distance"]],
                    "aabb_gap_mm": _mm(rel["aabb_gap"]),
                }
            )
    interference = [p for p in pairs if p["outcome"] in ("overlapping", "overlap_suspected")]
    aabb_only = [
        p for p in pairs if p["aabb_overlap"] and p["outcome"] in ("separated", "touching")
    ]

    rule_rows = []
    for ru in rules:
        pa, pb = placed.get(ru["a"]), placed.get(ru["b"])
        if ru["a"] not in parts or ru["b"] not in parts:
            problems.append(f"rule {ru['id']}: undefined part")
            continue
        cont = collide.contained(pa, pb) if (ru["kind"] == "contained" and pa and pb) else None
        rrel = relations.get(frozenset((ru["a"], ru["b"]))) if ru["kind"] == "clearance" else None
        row = _rule(ru, rrel, cont)
        row["implied"] = ru.get("implied", False)
        rule_rows.append(row)

    interfaces = []
    realised = {m.get("interface") for m in spec.get("mates", []) if m.get("interface")}
    for itf in spec.get("design_interfaces", []):
        interfaces.append({**itf, "realised_by_mate": itf["id"] in realised})

    statuses = [r_["status"] for r_ in rule_rows]
    hard_violations = [x for x in rule_rows if x["status"] == "violated" and x["hard"]]
    complete = not missing and all(i["status"] == "placed" for i in r["parts"].values())
    result = {
        "schema_version": "geometry.checks.v0",
        "valid": not problems,
        "complete": complete,
        "parts": part_rows,
        "placed": len(placed),
        "total_parts": len(parts),
        "missing_dimensions": missing,
        "mates": r["mates"],
        "pairs": pairs[:400],
        "pair_counts": counts,
        "interference": interference,
        "aabb_overlap_without_interference": [(p["a"], p["b"]) for p in aabb_only],
        "rules": rule_rows,
        "rule_counts": {s: statuses.count(s) for s in sorted(set(statuses))},
        "interfaces": interfaces,
        "problems": problems,
        "warnings": warnings,
        "volume_total_m3": math.fsum(shapes.volume(s) for s in placed.values()),
        "note": NOTE,
    }
    result["verdict"] = (
        "invalid"
        if problems
        else "interference"
        if any(p["outcome"] == "overlapping" for p in interference)
        else "rule_violations"
        if hard_violations
        else "unresolved"
        if interference or "unknown" in statuses or not complete
        else "consistent_in_model"
    )
    return result
