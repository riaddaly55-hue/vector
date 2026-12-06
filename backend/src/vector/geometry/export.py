"""Visualisation export: glTF 2.0 (JSON with an embedded buffer) and a structured model.

The glTF file is for **viewing**: triangle meshes of the idealised primitives, the assembly
hierarchy as nodes, stable part and component identifiers and provenance in ``extras``. It is
not a CAD model: it carries no exact surfaces, tolerances or manufacturing data, and must not be
used as one. STEP or other exchange formats are not produced (no CAD kernel is available in
the base installation; see ``docs/geometry-engine.md``).

Conventions: glTF is metres, right-handed, **Y up**. The geometry engine is metres internally,
**Z up**; a single root node rotates −90° about X so that engineering Z appears up in viewers.
Part nodes hold the part's transform relative to its sub-assembly node.

Output is deterministic for a given model (stable ordering, float32 positions), so its SHA-256
identifies the export. Parts with missing dimensions or no position become empty nodes with
their status in ``extras``: nothing is drawn for geometry that is not known.
"""

from __future__ import annotations

import base64
import hashlib
import json
import struct
from typing import Any

from vector.geometry import shapes as sh
from vector.geometry import transform as tf
from vector.geometry.transform import Transform

MAX_TRIANGLES = 200_000
MAX_BUFFER_BYTES = 8 * 1024 * 1024
Z_UP_TO_Y_UP = (-0.7071067811865476, 0.0, 0.0, 0.7071067811865476)
NOT_CAD = (
    "Visualisation of idealised primitives; not a CAD model, not a manufacturing drawing and "
    "not evidence that anything has been built."
)
COLORS = {
    "envelope": (0.62, 0.68, 0.75, 0.25),
    "external": (0.95, 0.75, 0.20, 1.0),
    "component": (0.20, 0.55, 0.85, 1.0),
}


def _hex(c: str) -> tuple[float, float, float, float]:
    return (int(c[1:3], 16) / 255, int(c[3:5], 16) / 255, int(c[5:7], 16) / 255, 1.0)


def _node_tf(t: Transform) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if any(abs(x) > 0 for x in t[1]):
        out["translation"] = [round(x, 9) for x in t[1]]
    q = tf.quaternion(t[0])
    if abs(q[3] - 1.0) > 1e-12:
        out["rotation"] = [round(x, 12) for x in q]
    return out


def gltf(
    spec: dict[str, Any], resolved: dict[str, Any], *, meta: dict[str, Any] | None = None
) -> tuple[dict[str, Any], dict[str, Any]]:
    """(glTF document, summary). Raises ValueError when the mesh bounds are exceeded even at
    the coarsest tessellation."""
    segments = spec.get("segments", 24)
    while True:
        doc, summary = _build(spec, resolved, segments, meta or {})
        if summary["triangles"] <= MAX_TRIANGLES and summary["buffer_bytes"] <= MAX_BUFFER_BYTES:
            return doc, summary
        if segments <= 8:
            raise ValueError(
                f"export too large: {summary['triangles']} triangles, "
                f"{summary['buffer_bytes']} bytes (limits {MAX_TRIANGLES}, {MAX_BUFFER_BYTES})"
            )
        segments = max(8, segments // 2)


def _build(
    spec: dict[str, Any], r: dict[str, Any], segments: int, meta: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    buf = bytearray()
    views: list[dict[str, Any]] = []
    accessors: list[dict[str, Any]] = []
    meshes: list[dict[str, Any]] = []
    materials: list[dict[str, Any]] = []
    nodes: list[dict[str, Any]] = [
        {"name": "VECTOR geometry (Z-up to Y-up)", "rotation": list(Z_UP_TO_Y_UP), "children": []}
    ]
    triangles = 0
    world = r["world"]
    asm_node: dict[str, int] = {"root": 0}
    assemblies = {a["id"]: a for a in spec.get("assemblies", [])}

    def node_for(aid: str, chain: tuple[str, ...] = ()) -> int:
        if aid in asm_node:
            return asm_node[aid]
        a = assemblies.get(aid)
        parent_id = (a.get("parent") if a else None) or "root"
        if aid in chain or a is None or aid not in world:
            asm_node[aid] = 0  # unplaced or undefined: attach under the root, flagged
            return 0
        parent = node_for(parent_id, (*chain, aid))
        pw = world.get(parent_id, tf.IDENTITY) if parent else tf.IDENTITY
        local = tf.compose(tf.inverse(pw), world[aid])
        n = {
            "name": a["name"],
            **_node_tf(local),
            "children": [],
            "extras": {"vector": {"kind": "assembly", "id": aid, "subsystem": a.get("subsystem")}},
        }
        nodes.append(n)
        idx = len(nodes) - 1
        nodes[parent].setdefault("children", []).append(idx)
        asm_node[aid] = idx
        return idx

    for aid in assemblies:
        node_for(aid)
    for p in spec.get("parts", []):
        pid = p["id"]
        info = r["parts"][pid]
        parent_idx = node_for(p["assembly"])
        extras: dict[str, Any] = {
            "kind": "part",
            "id": pid,
            "component_id": p.get("component_id"),
            "status": info["status"],
            "role": p.get("role", "component"),
            "dimensions": {
                n: {
                    "value": d.get("value"),
                    "unit": d.get("unit"),
                    "origin": d.get("origin"),
                    "parameter": d.get("parameter"),
                }
                for n, d in sorted(p["dims"].items())
            },
        }
        node: dict[str, Any] = {"name": f"{pid}: {p['name']}"[:120], "extras": {"vector": extras}}
        shape = r["shapes"].get(pid)
        if shape is not None:
            pw = world.get(p["assembly"], tf.IDENTITY) if parent_idx else tf.IDENTITY
            node.update(_node_tf(tf.compose(tf.inverse(pw), shape.T)))
            pos, idx = sh.mesh(shape, segments)
            triangles += len(idx) // 3
            lo = [min(v[i] for v in pos) for i in range(3)]
            hi = [max(v[i] for v in pos) for i in range(3)]
            off = len(buf)
            buf += b"".join(struct.pack("<3f", *v) for v in pos)
            views.append(
                {"buffer": 0, "byteOffset": off, "byteLength": len(buf) - off, "target": 34962}
            )
            accessors.append(
                {
                    "bufferView": len(views) - 1,
                    "componentType": 5126,
                    "count": len(pos),
                    "type": "VEC3",
                    "min": [struct.unpack("<f", struct.pack("<f", x))[0] for x in lo],
                    "max": [struct.unpack("<f", struct.pack("<f", x))[0] for x in hi],
                }
            )
            off = len(buf)
            buf += struct.pack(f"<{len(idx)}I", *idx)
            views.append(
                {"buffer": 0, "byteOffset": off, "byteLength": len(buf) - off, "target": 34963}
            )
            accessors.append(
                {
                    "bufferView": len(views) - 1,
                    "componentType": 5125,
                    "count": len(idx),
                    "type": "SCALAR",
                }
            )
            color = (
                _hex(p["color"])
                if p.get("color")
                else COLORS.get(p.get("role", "component"), COLORS["component"])
            )
            mat: dict[str, Any] = {
                "name": pid,
                "doubleSided": True,
                "pbrMetallicRoughness": {
                    "baseColorFactor": list(color),
                    "metallicFactor": 0.0,
                    "roughnessFactor": 0.8,
                },
            }
            if color[3] < 1:
                mat["alphaMode"] = "BLEND"
            materials.append(mat)
            meshes.append(
                {
                    "name": pid,
                    "primitives": [
                        {
                            "attributes": {"POSITION": len(accessors) - 2},
                            "indices": len(accessors) - 1,
                            "material": len(materials) - 1,
                            "mode": 4,
                        }
                    ],
                }
            )
            node["mesh"] = len(meshes) - 1
        nodes.append(node)
        nodes[parent_idx].setdefault("children", []).append(len(nodes) - 1)
    for n in nodes:
        if not n.get("children"):
            n.pop("children", None)
    doc: dict[str, Any] = {
        "asset": {
            "version": "2.0",
            "generator": "VECTOR geometry engine V0",
            "extras": {
                "vector": {
                    "schema": "geometry.export.v0",
                    "units": "m",
                    "source_axes": "right-handed, Z up (root node rotates to Y up)",
                    "note": NOT_CAD,
                    **meta,
                }
            },
        },
        "scene": 0,
        "scenes": [{"name": spec.get("title", "geometry")[:120], "nodes": [0]}],
        "nodes": nodes,
    }
    if meshes:
        doc.update(
            meshes=meshes,
            materials=materials,
            accessors=accessors,
            bufferViews=views,
            buffers=[
                {
                    "byteLength": len(buf),
                    "uri": "data:application/octet-stream;base64,"
                    + base64.b64encode(bytes(buf)).decode(),
                }
            ],
        )
    text = json.dumps(doc, sort_keys=True, separators=(",", ":"))
    summary = {
        "format": "gltf",
        "nodes": len(nodes),
        "meshes": len(meshes),
        "triangles": triangles,
        "buffer_bytes": len(buf),
        "document_bytes": len(text),
        "segments": segments,
        "sha256": hashlib.sha256(text.encode()).hexdigest(),
        "parts_drawn": [m["name"] for m in meshes],
        "parts_not_drawn": [p["id"] for p in spec.get("parts", []) if p["id"] not in r["shapes"]],
        "note": NOT_CAD,
    }
    return doc, summary


def model(spec: dict[str, Any], r: dict[str, Any]) -> dict[str, Any]:
    """Structured representation (``geometry.model.v0``): hierarchy, world placements in
    millimetres with quaternions, dimensions with provenance."""
    parts = []
    for p in spec.get("parts", []):
        w = r["part_world"].get(p["id"])
        parts.append(
            {
                "id": p["id"],
                "name": p["name"],
                "component_id": p.get("component_id"),
                "assembly": p["assembly"],
                "kind": p["kind"],
                "status": r["parts"][p["id"]]["status"],
                "placed_by": r["parts"][p["id"]]["placed_by"],
                "world": None
                if w is None
                else {
                    "translation_mm": [round(x * 1000, 6) for x in w[1]],
                    "quaternion_xyzw": [round(x, 12) for x in tf.quaternion(w[0])],
                },
                "dimensions": p["dims"],
            }
        )
    tree: dict[str, list[str]] = {}
    for a in spec.get("assemblies", []):
        tree.setdefault(a.get("parent") or "root", []).append(a["id"])
    for p in spec.get("parts", []):
        tree.setdefault(p["assembly"], []).append(p["id"])
    return {
        "schema_version": "geometry.model.v0",
        "units": "mm (world placements); dimensions in their own units",
        "axes": "right-handed, Z up",
        "tree": tree,
        "parts": parts,
    }
