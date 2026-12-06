"""Resolve a geometry specification into placed shapes.

* Sub-assemblies form a tree under the implicit ``root`` (identity) frame. Undefined parents,
  cycles and trees deeper than ``MAX_DEPTH`` are problems.
* A part is **complete** when every required dimension has a value; **placed** when it has a
  translation or a mate places it. A part that is incomplete or unplaced is reported and left
  out of spatial checks: nothing is assumed to fill the gap.
* Mates are applied in dependency order. The first mate naming a part places it (orientation
  from its own placement, translation from the mate); further mates on the same part are
  checked as constraints and their residual reported.

World transforms compose root → sub-assemblies → part: ``W(part) = W(parent) ∘ P(part)``.
"""

from __future__ import annotations

import math
from typing import Any

from vector.design.model import scale_of
from vector.geometry import shapes as sh
from vector.geometry import transform as tf
from vector.geometry.shapes import Shape
from vector.geometry.spec import MAX_DEPTH, MAX_EXTENT_M, MIN_EXTENT_M, REQUIRED
from vector.geometry.transform import Transform

RESIDUAL_TOL = 1e-6  # metres


def metres(value: float, unit: str) -> float:
    sc = scale_of(unit)
    if sc is None:
        raise ValueError(f"unknown length unit {unit!r}")
    return float(value) * sc


def _placement(pl: dict[str, Any]) -> Transform | None:
    if pl.get("translation") is None:
        return None
    t = [metres(x, pl.get("unit", "mm")) for x in pl["translation"]]
    return tf.make(t, pl.get("rotation_deg", (0.0, 0.0, 0.0)))


def _dims(part: dict[str, Any]) -> tuple[dict[str, float], list[str], list[str]]:
    """(dimensions in metres, missing names, problems)."""
    out: dict[str, float] = {}
    missing, problems = [], []
    for name, dim in part["dims"].items():
        if dim.get("value") is None:
            missing.append(name)
            continue
        v = metres(dim["value"], dim["unit"])
        if not MIN_EXTENT_M <= v <= MAX_EXTENT_M:
            problems.append(
                f"dimension {name} = {v:g} m is outside [{MIN_EXTENT_M:g}, {MAX_EXTENT_M:g}] m"
            )
        out[name] = v
    for name in REQUIRED[part["kind"]]:
        if name not in part["dims"]:
            missing.append(name)
    return out, sorted(set(missing)), problems


def shape_of(part: dict[str, Any]) -> tuple[Shape | None, list[str], list[str]]:
    """The part's local shape, or None with the missing dimensions and problems."""
    d, missing, problems = _dims(part)
    kind = part["kind"]
    polygon: tuple[tuple[float, float], ...] = ()
    if kind == "extrusion":
        if part.get("polygon") is not None:
            sc = metres(1.0, part.get("polygon_unit", "mm"))
            polygon = tuple((x * sc, y * sc) for x, y in part["polygon"])
            if not sh.simple(polygon):
                problems.append("the extrusion profile is not a simple polygon")
            kind = "prism"
        elif "radius" in part["dims"]:
            kind = "cylinder"
        else:
            kind = "box"
            if "height" in d:
                d["z"] = d["height"]
            missing = [m for m in missing if m != "z"]
    if missing or problems:
        return None, missing, problems
    if kind == "hollow_box" and 2 * d["wall"] >= min(d["x"], d["y"], d["z"]):
        return None, [], ["the wall is too thick for the box (no cavity left)"]
    if kind == "cone" and "top_radius" in d and d["top_radius"] == d["radius"]:
        kind = "cylinder"
    return Shape(part["id"], kind, d, polygon), [], []


def _assembly_world(spec: dict[str, Any], problems: list[str]) -> dict[str, Transform | None]:
    nodes = {a["id"]: a for a in spec.get("assemblies", [])}
    world: dict[str, Transform | None] = {"root": tf.IDENTITY}

    def resolve(aid: str, chain: tuple[str, ...]) -> Transform | None:
        if aid in world:
            return world[aid]
        if aid in chain:
            problems.append("assembly cycle: " + " -> ".join((*chain, aid)))
            world[aid] = None
            return None
        if len(chain) >= MAX_DEPTH:
            problems.append(f"assembly {aid} is deeper than {MAX_DEPTH} levels")
            world[aid] = None
            return None
        node = nodes.get(aid)
        if node is None:
            problems.append(f"undefined assembly {aid}")
            world[aid] = None
            return None
        parent = resolve(node.get("parent") or "root", (*chain, aid))
        local = _placement(node["placement"])
        world[aid] = None if parent is None or local is None else tf.compose(parent, local)
        return world[aid]

    for aid in nodes:
        resolve(aid, ())
    return world


def resolve(spec: dict[str, Any]) -> dict[str, Any]:
    problems: list[str] = []
    warnings: list[str] = []
    world = _assembly_world(spec, problems)
    parts = {p["id"]: p for p in spec.get("parts", [])}
    info: dict[str, dict[str, Any]] = {}
    local: dict[str, Shape] = {}
    part_world: dict[str, Transform] = {}
    for pid, p in parts.items():
        shp, missing, probs = shape_of(p)
        status = "complete" if shp is not None else ("invalid" if probs else "missing_dimensions")
        info[pid] = {"status": status, "missing": missing, "problems": probs, "placed_by": None}
        problems += [f"part {pid}: {x}" for x in probs]
        if shp is not None:
            local[pid] = shp
        if p["assembly"] not in world:
            world[p["assembly"]] = None
            problems.append(f"part {pid}: undefined assembly {p['assembly']}")
    mated = {m["part"] for m in spec.get("mates", [])}
    for pid, p in parts.items():
        parent = world.get(p["assembly"])
        pl = _placement(p["placement"])
        if pid in mated or parent is None or pl is None:
            continue
        w = tf.compose(parent, pl)
        part_world[pid] = w
        info[pid]["placed_by"] = "placement"

    mate_results: list[dict[str, Any]] = []
    pending = list(spec.get("mates", []))
    progress = True
    while pending and progress:
        progress = False
        for m in list(pending):
            if m["target"] not in parts or m["part"] not in parts:
                problems.append(
                    f"mate {m['id']}: undefined part "
                    f"{m['part'] if m['part'] not in parts else m['target']}"
                )
                pending.remove(m)
                progress = True
                continue
            if m["target"] not in part_world:
                if m["target"] not in mated:  # it will never be placed
                    mate_results.append(
                        {
                            "id": m["id"],
                            "status": "not_applied",
                            "reason": f"target {m['target']} is not placed or not complete",
                        }
                    )
                    pending.remove(m)
                    progress = True
                continue
            pending.remove(m)
            progress = True
            mate_results.append(_apply(m, parts, local, part_world, world, info, problems))
    for m in pending:
        problems.append(
            f"mate {m['id']}: target {m['target']} is never placed (circular mates or an "
            "unplaced chain)"
        )
        mate_results.append(
            {"id": m["id"], "status": "not_applied", "reason": "target never placed"}
        )
    shapes: dict[str, Shape] = {}
    for pid, w in part_world.items():
        ok, why = tf.valid(w)
        if not ok:
            problems.append(f"part {pid}: invalid transform ({why})")
            continue
        if pid in local:
            shapes[pid] = local[pid].at(w)
    for pid, i in info.items():
        if pid not in part_world and i["status"] == "complete":
            i["status"] = "unplaced"
        elif pid in part_world and i["status"] == "complete":
            i["status"] = "placed"
    return {
        "shapes": shapes,
        "world": {k: v for k, v in world.items() if v is not None},
        "part_world": part_world,
        "parts": info,
        "mates": mate_results,
        "problems": problems,
        "warnings": warnings,
    }


def _apply(
    m: dict[str, Any],
    parts: dict[str, dict[str, Any]],
    local: dict[str, Shape],
    part_world: dict[str, Transform],
    world: dict[str, Transform | None],
    info: dict[str, dict[str, Any]],
    problems: list[str],
) -> dict[str, Any]:
    pid, tid = m["part"], m["target"]
    if pid not in local or tid not in local:
        missing = pid if pid not in local else tid
        return {
            "id": m["id"],
            "status": "not_applied",
            "reason": f"{missing} has missing dimensions",
        }
    tw = part_world[tid]
    try:
        pb_local, nb_local = sh.anchor(local[tid], m["target_anchor"])
        pa_local, na_local = sh.anchor(local[pid], m["anchor"])
    except ValueError as exc:
        problems.append(f"mate {m['id']}: {exc}")
        return {"id": m["id"], "status": "not_applied", "reason": str(exc)}
    pb, nb = tf.apply(tw, pb_local), tf.apply_dir(tw, nb_local)
    gap = metres(m["gap"]["value"], m["gap"]["unit"])
    target_point = tf.add(pb, tf.scale(nb, gap)) if tf.norm(nb) > 0 else pb
    ox, oy, oz = (metres(v, m["gap"]["unit"]) for v in m.get("offset") or (0.0, 0.0, 0.0))
    target_point = tf.add(target_point, tf.apply_dir(tw, (ox, oy, oz)))
    parent = world.get(parts[pid]["assembly"])
    if parent is None:
        return {
            "id": m["id"],
            "status": "not_applied",
            "reason": "the part's assembly is not placed",
        }
    rot = tf.compose(parent, tf.make((0.0, 0.0, 0.0), parts[pid]["placement"]["rotation_deg"]))[0]
    na = tf.mat_vec(rot, na_local)
    result: dict[str, Any] = {
        "id": m["id"],
        "part": pid,
        "target": tid,
        "kind": m["kind"],
        "interface": m.get("interface"),
    }
    if m["kind"] == "contact" and tf.norm(na) > 0 and tf.norm(nb) > 0:
        c = tf.dot(na, nb)
        result["normal_alignment"] = c
        if c > -1 + 1e-6:
            problems.append(
                f"mate {m['id']}: anchor {m['anchor']} of {pid} does not face "
                f"{m['target_anchor']} of {tid} (normals at "
                f"{math.degrees(math.acos(max(-1, min(1, c)))):.1f}°)"
            )
            result["status"] = "misaligned"
    t = tf.sub(target_point, tf.mat_vec(rot, pa_local))
    if pid in part_world:  # already placed: check this mate as a constraint
        cur = tf.apply(part_world[pid], pa_local)
        res = tf.norm(tf.sub(cur, target_point))
        result.update(
            residual_m=res,
            status=result.get("status") or ("satisfied" if res <= RESIDUAL_TOL else "violated"),
        )
        return result
    part_world[pid] = (rot, t)
    info[pid]["placed_by"] = f"mate:{m['id']}"
    result.setdefault("status", "applied")
    return result
