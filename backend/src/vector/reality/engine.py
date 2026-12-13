"""The engine's front door: build a scene's geometry, edit it, and report what changed.

``build`` validates the document, generates each component's mesh (cached by its generator key,
so identical parts are built once), validates every mesh, resolves the kinematics and returns
everything a client needs to render and inspect the scene. ``edit`` applies structured edits
(parameter values, materials, visibility) and returns a new document version together with a
per-component account of what was regenerated, moved or left unchanged.

Edits are data, never code: a parameter id and a number, a component id and a material id, a
component id and a boolean. Anything else is rejected.
"""

from __future__ import annotations

import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any

from vector.reality import generators as GEN
from vector.reality import kinematics as K
from vector.reality import mesh as M
from vector.reality import templates as TPL
from vector.reality.scene import SceneDocument, generator_key

CACHE_SIZE = 256

_cache: OrderedDict[str, GEN.Generated] = OrderedDict()


def _generate(key: str, kind: str, params: dict[str, Any]) -> tuple[GEN.Generated, bool]:
    hit = _cache.get(key)
    if hit is not None:
        _cache.move_to_end(key)
        return hit, True
    g = GEN.generate(kind, params)
    _cache[key] = g
    while len(_cache) > CACHE_SIZE:
        _cache.popitem(last=False)
    return g, False


class EngineError(ValueError):
    pass


@dataclass
class Built:
    doc: SceneDocument
    components: dict[str, dict[str, Any]]
    kinematics: K.Resolution
    timings_ms: dict[str, float]
    warnings: list[str] = field(default_factory=list)

    def summary(self, *, buffers: bool) -> dict[str, Any]:
        comps = {}
        for cid, c in self.components.items():
            entry = {k: v for k, v in c.items() if k != "generated"}
            if buffers:
                entry["buffers"] = M.buffers(c["generated"].mesh)
            comps[cid] = entry
        return {
            "digest": self.doc.digest(),
            "version": self.doc.version,
            "components": comps,
            "kinematics": {
                "ok": self.kinematics.ok,
                "laws": {k: v.as_dict() for k, v in self.kinematics.laws.items()},
                "errors": self.kinematics.errors,
                "warnings": self.kinematics.warnings,
            },
            "timings_ms": self.timings_ms,
            "warnings": self.warnings,
        }


def build(doc: SceneDocument) -> Built:
    t0 = time.perf_counter()
    comps: dict[str, dict[str, Any]] = {}
    gen_ms = 0.0
    hits = 0
    warnings: list[str] = []
    for c in doc.components:
        key = generator_key(c.generator)
        t = time.perf_counter()
        try:
            g, hit = _generate(key, c.generator.type, dict(c.generator.params))
        except (GEN.GeneratorError, M.MeshError) as exc:
            raise EngineError(f"component {c.id}: {exc}") from exc
        dt = (time.perf_counter() - t) * 1000
        gen_ms += dt
        hits += hit
        mat = doc.materials[c.material]
        density = mat.physical.density_kg_m3 if mat.physical else None
        warnings += [f"{c.id}: {w}" for w in g.warnings]
        comps[c.id] = {
            "generated": g,
            "geometry_key": key,
            "generator": c.generator.type,
            "mesh": g.report.as_dict(),
            "analytic_volume_m3": g.analytic_volume_m3,
            "volume_relative_error": g.volume_error,
            "mass_kg": g.report.volume_m3 * density if density else None,
            "info": g.info,
            "cache_hit": hit,
            "build_ms": round(dt, 3),
        }
    t1 = time.perf_counter()
    res = K.resolve(doc)
    t2 = time.perf_counter()
    return Built(
        doc,
        comps,
        res,
        {
            "geometry_ms": round(gen_ms, 3),
            "kinematics_ms": round((t2 - t1) * 1000, 3),
            "total_ms": round((t2 - t0) * 1000, 3),
            "cache_hits": hits,
        },
        warnings,
    )


# ---- edits ----------------------------------------------------------------------------------

_PARAM_FIELDS = {
    "module": "module_mm",
    "pressure_angle": "pressure_angle_deg",
    "face_width": "face_width_mm",
    "backlash": "backlash_mm",
    "shaft_diameter": "shaft_diameter_mm",
    "driver_speed": "driver_rpm",
    "centre_distance_1_2": "centre_distance_mm",
}


@dataclass
class EditResult:
    doc: SceneDocument
    changes: dict[
        str, str
    ]  # component id -> regenerated | moved | restyled | unchanged | added | removed
    analyses: list[Any]
    summary: list[str]


def _diff(old: SceneDocument, new: SceneDocument) -> dict[str, str]:
    o = {c.id: c for c in old.components}
    n = {c.id: c for c in new.components}
    out: dict[str, str] = {}
    for cid, c in n.items():
        if cid not in o:
            out[cid] = "added"
        elif generator_key(c.generator) != generator_key(o[cid].generator):
            out[cid] = "regenerated"
        elif c.transform != o[cid].transform or c.parent != o[cid].parent:
            out[cid] = "moved"
        elif c.material != o[cid].material or c.visible != o[cid].visible:
            out[cid] = "restyled"
        else:
            out[cid] = "unchanged"
    for cid in o:
        if cid not in n:
            out[cid] = "removed"
    # a joint moved (new axis position or phase) moves its child even if the transform is equal
    oj = {j.child: j for j in old.joints}
    for j in new.joints:
        if out.get(j.child) == "unchanged" and (j.child not in oj or j != oj[j.child]):
            out[j.child] = "moved"
    return out


def edit(doc: SceneDocument, edits: list[dict[str, Any]]) -> EditResult:
    """Apply structured edits; returns the next version of the document."""
    if not edits or len(edits) > 50:
        raise EngineError("between 1 and 50 edits")
    params: dict[str, float] = {}
    mats: dict[str, str] = {}
    vis: dict[str, bool] = {}
    for e in edits:
        kind = e.get("op")
        if kind == "set_parameter" and set(e) == {"op", "id", "value"}:
            v = e["value"]
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                raise EngineError(f"parameter {e['id']}: value must be a number")
            params[str(e["id"])] = float(v)
        elif kind == "set_material" and set(e) == {"op", "component", "material"}:
            mats[str(e["component"])] = str(e["material"])
        elif kind == "set_visible" and set(e) == {"op", "component", "visible"}:
            if not isinstance(e["visible"], bool):
                raise EngineError("visible must be true or false")
            vis[str(e["component"])] = e["visible"]
        else:
            raise EngineError(f"unsupported edit {e!r}")
    ids = {c.id for c in doc.components}
    for cid in [*mats, *vis]:
        if cid not in ids:
            raise EngineError(f"unknown component {cid}")
    for mid in mats.values():
        if mid not in doc.materials:
            raise EngineError(f"unknown material {mid}")
    summary: list[str] = []
    analyses: list[Any] = []
    new = doc
    if params:
        req = TPL.request_from_scene(doc)
        data = req.model_dump()
        sources = dict(req.sources)
        pmap = {p.id: p for p in doc.parameters}
        for pid, v in params.items():
            p = pmap.get(pid)
            if p is None:
                raise EngineError(f"unknown parameter {pid}")
            if not p.editable:
                raise EngineError(f"parameter {pid} is derived and cannot be set directly")
            if (p.minimum is not None and v < p.minimum) or (
                p.maximum is not None and v > p.maximum
            ):
                raise EngineError(
                    f"{p.label} must be between {p.minimum:g} and {p.maximum:g} {p.unit}".strip()
                )
            if pid.startswith("z") and pid[1:].isdigit():
                if v != int(v):
                    raise EngineError(f"{p.label} must be a whole number")
                data["teeth"][int(pid[1:]) - 1] = int(v)
                sources["teeth"] = "user"
            elif pid in _PARAM_FIELDS:
                data[_PARAM_FIELDS[pid]] = v
                sources[_PARAM_FIELDS[pid]] = "user"
            else:
                raise EngineError(f"parameter {pid} cannot be edited")
            summary.append(
                f"{p.label}: {p.value:g} → {v:g} {p.unit}".strip()
                if isinstance(p.value, (int, float))
                else f"{p.label} → {v:g}"
            )
        data["sources"] = sources
        # keep the user's material choices for components that still exist
        try:
            rebuilt, analyses = TPL.build_gear_train(TPL.GearTrainRequest.model_validate(data))
        except (TPL.TemplateError, ValueError) as exc:
            raise EngineError(str(exc)) from exc
        old_comp = {c.id: c for c in doc.components}
        comps = [
            c.model_copy(
                update={"material": old_comp[c.id].material, "visible": old_comp[c.id].visible}
            )
            if c.id in old_comp and old_comp[c.id].material in rebuilt.materials
            else c
            for c in rebuilt.components
        ]
        new = rebuilt.model_copy(update={"components": comps, "name": doc.name})
    if mats or vis:
        comps = []
        for c in new.components:
            upd: dict[str, Any] = {}
            if c.id in mats:
                upd["material"] = mats[c.id]
                summary.append(f"{c.name}: material → {new.materials[mats[c.id]].name}")
            if c.id in vis:
                upd["visible"] = vis[c.id]
                summary.append(f"{c.name}: {'shown' if vis[c.id] else 'hidden'}")
            comps.append(c.model_copy(update=upd) if upd else c)
        new = new.model_copy(update={"components": comps})
    new = SceneDocument.model_validate(
        {**new.model_dump(by_alias=True), "version": doc.version + 1}
    )
    return EditResult(new, _diff(doc, new), analyses, summary)
