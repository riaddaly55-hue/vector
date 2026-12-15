"""Mesh exchange formats: STL (binary and ASCII) and OBJ out and STL in; glTF 2.0 out.

All writers take a :class:`~vector.geometry.solid.Solid` in **metres** and a target length unit
for the unitless formats (STL and OBJ carry no unit: the unit used is reported, and is ``mm``
by default because that is what slicers and most CAD tools assume). glTF is always metres and
Y up: one root node rotates the Z-up model −90° about X, as in ``geometry.export``.

Output is deterministic (fixed float formatting, stable order), so its SHA-256 identifies it.

The STL reader is defensive: the input size and the triangle count are bounded, the binary
layout must match its declared triangle count exactly, every coordinate must be finite, ASCII
must be well-formed ``facet``/``outer loop``/``vertex`` blocks. Vertices are welded (STL stores
every triangle separately), degenerate triangles are dropped and counted, and the result is
validated (watertight, oriented, outward) and its mass properties computed. Facet normals in
the file are ignored (they are often wrong); orientation is taken from the vertex order.
"""

from __future__ import annotations

import base64
import hashlib
import json
import math
import struct
from typing import Any, Literal

from vector.concepts.dimensions import dims_of_unit
from vector.design.model import scale_of
from vector.geometry.solid import MAX_TRIANGLES, REL_TOL, Solid, compact, weld
from vector.geometry.spec import LENGTH
from vector.geometry.transform import Vec

Format = Literal["stl_binary", "stl_ascii", "obj", "gltf"]
FORMATS: dict[str, str] = {
    "stl_binary": ".stl",
    "stl_ascii": ".stl",
    "obj": ".obj",
    "gltf": ".gltf",
}
MEDIA_TYPES = {
    "stl_binary": "model/stl",
    "stl_ascii": "model/stl",
    "obj": "model/obj",
    "gltf": "model/gltf+json",
}
MAX_IMPORT_BYTES = 32 * 1024 * 1024
MAX_IMPORT_TRIANGLES = MAX_TRIANGLES
Z_UP_TO_Y_UP = (-0.7071067811865476, 0.0, 0.0, 0.7071067811865476)


class MeshFormatError(ValueError):
    pass


def unit_factor(unit: str) -> float:
    """Metres per ``unit``."""
    try:
        is_length = bool(unit) and dims_of_unit(unit) == LENGTH
    except (ValueError, KeyError):
        is_length = False
    sc = scale_of(unit) if is_length else None
    if sc is None or sc <= 0:
        raise MeshFormatError(f"unknown length unit {unit!r}")
    return float(sc)


def _normal(a: Vec, b: Vec, c: Vec) -> Vec:
    ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    n = (uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx)
    ln = math.sqrt(n[0] ** 2 + n[1] ** 2 + n[2] ** 2)
    return (n[0] / ln, n[1] / ln, n[2] / ln) if ln > 0 else (0.0, 0.0, 0.0)


def _num(x: float) -> str:
    s = f"{x:.9g}"
    return "0" if s == "-0" else s


# ---- writers ---------------------------------------------------------------------------------


def stl_binary(s: Solid, *, unit: str = "mm", name: str = "VECTOR solid") -> bytes:
    k = 1.0 / unit_factor(unit)
    head = f"{name} (unit: {unit}; VECTOR)".encode("ascii", "replace")[:80].ljust(80, b" ")
    out = bytearray(head)
    out += struct.pack("<I", len(s.triangles))
    rec = struct.Struct("<12fH")
    for ia, ib, ic in s.triangles:
        a, b, c = s.positions[ia], s.positions[ib], s.positions[ic]
        n = _normal(a, b, c)
        out += rec.pack(*n, *(x * k for x in a), *(x * k for x in b), *(x * k for x in c), 0)
    return bytes(out)


def stl_ascii(s: Solid, *, unit: str = "mm", name: str = "vector_solid") -> bytes:
    k = 1.0 / unit_factor(unit)
    nm = "".join(ch if ch.isalnum() or ch in "_-" else "_" for ch in name)[:60] or "solid"
    lines = [f"solid {nm}"]
    for ia, ib, ic in s.triangles:
        a, b, c = s.positions[ia], s.positions[ib], s.positions[ic]
        n = _normal(a, b, c)
        lines.append(f"  facet normal {_num(n[0])} {_num(n[1])} {_num(n[2])}")
        lines.append("    outer loop")
        for p in (a, b, c):
            lines.append(f"      vertex {_num(p[0] * k)} {_num(p[1] * k)} {_num(p[2] * k)}")
        lines.append("    endloop")
        lines.append("  endfacet")
    lines.append(f"endsolid {nm}")
    return ("\n".join(lines) + "\n").encode("ascii")


def obj(s: Solid, *, unit: str = "mm", name: str = "vector_solid") -> bytes:
    k = 1.0 / unit_factor(unit)
    nm = "".join(ch if ch.isalnum() or ch in "_-" else "_" for ch in name)[:60] or "solid"
    lines = [f"# VECTOR mesh export; unit: {unit}; Z up", f"o {nm}"]
    lines += [f"v {_num(x * k)} {_num(y * k)} {_num(z * k)}" for x, y, z in s.positions]
    lines += [f"f {a + 1} {b + 1} {c + 1}" for a, b, c in s.triangles]
    return ("\n".join(lines) + "\n").encode("ascii")


def gltf(s: Solid, *, name: str = "VECTOR solid", extras: dict[str, Any] | None = None) -> bytes:
    """glTF 2.0 JSON with one embedded base64 buffer (float32 positions, uint32 indices)."""
    pos = struct.pack(f"<{3 * len(s.positions)}f", *(c for p in s.positions for c in p))
    idx = struct.pack(f"<{3 * len(s.triangles)}I", *(i for t in s.triangles for i in t))
    pad = (4 - len(pos) % 4) % 4
    buf = pos + b"\x00" * pad + idx
    f32 = [struct.unpack("<f", struct.pack("<f", c))[0] for p in s.positions for c in p]
    mins = [min(f32[k::3]) for k in range(3)] if s.positions else [0.0, 0.0, 0.0]
    maxs = [max(f32[k::3]) for k in range(3)] if s.positions else [0.0, 0.0, 0.0]
    doc: dict[str, Any] = {
        "asset": {"version": "2.0", "generator": "VECTOR geometry CAD export"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [
            {"name": "VECTOR CAD (Z-up to Y-up)", "rotation": list(Z_UP_TO_Y_UP), "children": [1]},
            {"name": name[:120], "mesh": 0},
        ],
        "meshes": [
            {
                "name": name[:120],
                "primitives": [{"attributes": {"POSITION": 0}, "indices": 1, "mode": 4}],
            }
        ],
        "accessors": [
            {
                "bufferView": 0,
                "componentType": 5126,
                "count": len(s.positions),
                "type": "VEC3",
                "min": mins,
                "max": maxs,
            },
            {
                "bufferView": 1,
                "componentType": 5125,
                "count": 3 * len(s.triangles),
                "type": "SCALAR",
            },
        ],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": len(pos), "target": 34962},
            {"buffer": 0, "byteOffset": len(pos) + pad, "byteLength": len(idx), "target": 34963},
        ],
        "buffers": [
            {
                "byteLength": len(buf),
                "uri": "data:application/octet-stream;base64,"
                + base64.b64encode(buf).decode("ascii"),
            }
        ],
        "extras": {"vector": {"unit": "m", "up": "Z (rotated to glTF Y up)", **(extras or {})}},
    }
    return json.dumps(doc, sort_keys=True, separators=(",", ":")).encode("utf-8")


def write(fmt: str, s: Solid, *, unit: str = "mm", name: str = "vector_solid",
          extras: dict[str, Any] | None = None) -> bytes:  # fmt: skip
    if fmt == "stl_binary":
        return stl_binary(s, unit=unit, name=name)
    if fmt == "stl_ascii":
        return stl_ascii(s, unit=unit, name=name)
    if fmt == "obj":
        return obj(s, unit=unit, name=name)
    if fmt == "gltf":
        return gltf(s, name=name, extras=extras)
    raise MeshFormatError(f"unknown format {fmt!r}")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---- readers ---------------------------------------------------------------------------------


def _check_count(n: int, max_triangles: int) -> None:
    if n == 0:
        raise MeshFormatError("the file has no triangles")
    if n > max_triangles:
        raise MeshFormatError(f"{n} triangles: more than the limit of {max_triangles}")


def _finite(vals: tuple[float, ...]) -> None:
    if not all(math.isfinite(v) for v in vals):
        raise MeshFormatError("non-finite coordinate in the file")


def read_stl(
    data: bytes,
    *,
    unit: str = "mm",
    max_bytes: int = MAX_IMPORT_BYTES,
    max_triangles: int = MAX_IMPORT_TRIANGLES,
) -> tuple[Solid, dict[str, Any]]:
    """Parse STL (binary or ASCII; detected from the layout) into a welded solid in metres.
    Returns the solid and a report of what was read."""
    if len(data) > max_bytes:
        raise MeshFormatError(f"{len(data)} bytes: more than the limit of {max_bytes}")
    k = unit_factor(unit)
    soup: list[Vec] = []
    fmt = ""
    name = ""
    if len(data) >= 84:
        (n,) = struct.unpack_from("<I", data, 80)
        if 84 + 50 * n == len(data):
            fmt = "binary"
            _check_count(n, max_triangles)
            rec = struct.Struct("<12fH")
            for i in range(n):
                vals = rec.unpack_from(data, 84 + 50 * i)
                _finite(vals[3:12])
                for j in range(3):
                    soup.append((vals[3 + 3 * j] * k, vals[4 + 3 * j] * k, vals[5 + 3 * j] * k))
            name = data[:80].decode("ascii", "replace").strip()
    if not fmt:
        if not data.lstrip()[:5].lower() == b"solid":
            raise MeshFormatError(
                "not an STL file (binary size does not match its triangle count, and the text "
                "does not start with 'solid')"
            )
        fmt = "ascii"
        try:
            text = data.decode("ascii")
        except UnicodeDecodeError as exc:
            raise MeshFormatError("ASCII STL contains non-ASCII bytes") from exc
        tok = text.split()
        name = " ".join(tok[1:2]) if len(tok) > 1 and tok[1] != "facet" else ""
        i = 1 if not name else 2
        facets = 0
        while i < len(tok):
            t = tok[i].lower()
            if t == "endsolid":
                break
            if t != "facet":
                raise MeshFormatError(f"unexpected token {tok[i][:20]!r} in ASCII STL")
            if [x.lower() for x in tok[i + 1 : i + 2]] != ["normal"] or (
                [x.lower() for x in tok[i + 5 : i + 7]] != ["outer", "loop"]
            ):
                raise MeshFormatError("malformed facet in ASCII STL")
            i += 7
            for _ in range(3):
                if i + 3 >= len(tok) or tok[i].lower() != "vertex":
                    raise MeshFormatError("a facet needs three vertices")
                try:
                    v = (float(tok[i + 1]), float(tok[i + 2]), float(tok[i + 3]))
                except ValueError as exc:
                    raise MeshFormatError("bad number in ASCII STL") from exc
                _finite(v)
                soup.append((v[0] * k, v[1] * k, v[2] * k))
                i += 4
            if [x.lower() for x in tok[i : i + 2]] != ["endloop", "endfacet"]:
                raise MeshFormatError("a facet must end with 'endloop endfacet'")
            i += 2
            facets += 1
            if facets > max_triangles:
                raise MeshFormatError(f"more than the limit of {max_triangles} triangles")
        else:
            raise MeshFormatError("ASCII STL has no 'endsolid'")
        _check_count(facets, max_triangles)
    raw = Solid(soup, [(3 * t, 3 * t + 1, 3 * t + 2) for t in range(len(soup) // 3)])
    tol = REL_TOL * raw.scale()
    welded = weld(raw, tol)
    report = {
        "format": f"stl_{fmt}",
        "name": name[:80],
        "unit_assumed": unit,
        "triangles_in_file": len(raw.triangles),
        "triangles": len(welded.triangles),
        "dropped_degenerate": len(raw.triangles) - len(welded.triangles),
        "vertices": len(welded.positions),
        "weld_tolerance_m": tol,
    }
    return compact(welded), report
