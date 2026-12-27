"""Machine code for a part (run only inside the forge worker).

``cad.slice``  layers for a filament printer, cut by PrusaSlicer. The finished G-code is read again:
               outlines of several layers against sections of the solid, size, layer count, plastic.
``cad.mill``   paths for a three-axis mill with a flat cutter, one clamping: levels from the top,
               each cleared in rings around what must stay, small holes drilled. The finished
               G-code is read again by a separate simulation that takes material off a height map
               and compares it with the part: nothing cut too deep, what is left, no rapid move
               through material.
"""

from __future__ import annotations

import math
import re
from itertools import pairwise
from typing import Any, NamedTuple

from vector.forge.catalog import JobContext, Operation, OperationError
from vector.forge.making_spec import CUTTING, PLASTICS, MillSpec, SliceSpec
from vector.forge.ops.cad import _cq, _engines, bbox, build_part

UP = {
    "+z": None, "-z": ((1, 0, 0), 180), "+x": ((0, 1, 0), -90), "-x": ((0, 1, 0), 90),
    "+y": ((1, 0, 0), 90), "-y": ((1, 0, 0), -90),
}  # fmt: skip
MAX_POINTS = 90_000  # in the picture data


def _laid(shape: Any, up: str, z0: float = 0.0) -> Any:
    """Turned so that ``up`` looks up, centred, its lowest point at ``z0``."""
    if UP[up]:
        axis, deg = UP[up]  # type: ignore[misc]
        shape = shape.rotate((0, 0, 0), axis, deg)
    lo, hi = bbox(shape)
    cq = _cq()
    return shape.translate(cq.Vector(-(lo[0] + hi[0]) / 2, -(lo[1] + hi[1]) / 2, z0 - lo[2]))


def _check(name: str, ok: bool, detail: str) -> dict[str, Any]:
    return {"name": name, "status": "passed" if ok else "failed", "detail": detail}


def read(text: str) -> list[tuple[str, float, float, float, float, float, str]]:
    """Moves of a G-code file: (G0 or G1, x, y, z, plastic pushed, feed mm/min, kind)."""
    x = y = z = e = 0.0
    feed, kind, relative = 0.0, "", False
    out = []
    for line in text.splitlines():
        if line.startswith(";TYPE:"):
            kind = line[6:].strip()
            continue
        code = re.split(r"[;(]", line, maxsplit=1)[0].strip()
        if not code:
            continue
        words = {w[0]: w[1:] for w in code.split()}
        head = code.split()[0]
        if head in ("M82", "M83"):
            relative = head == "M83"
        elif head == "G92" and "E" in words:
            e = float(words["E"])
        elif head == "M6":
            kind = "T" + words.get("T", "")
        elif head in ("G0", "G1"):
            x, y, z = (float(words.get(k, v)) for k, v in zip("XYZ", (x, y, z), strict=True))
            feed = float(words.get("F", feed))
            push = 0.0
            if "E" in words:
                new = float(words["E"])
                push = new if relative else new - e
                e = new
            out.append((head, x, y, z, push, feed, kind))
    return out


def _picture(levels: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every n-th level only, if there are too many points to draw."""
    n = sum(len(line) for lv in levels for p in lv["paths"].values() for line in p) // 2
    step = max(1, math.ceil(n / MAX_POINTS))
    return [lv for i, lv in enumerate(levels) if i % step == 0 or i == len(levels) - 1]


# ---- printing --------------------------------------------------------------------------------

KINDS = {
    "External perimeter": "wall", "Overhang perimeter": "wall", "Perimeter": "inner",
    "Internal infill": "infill", "Solid infill": "solid", "Top solid infill": "solid",
    "Bridge infill": "solid", "Gap fill": "solid", "Support material": "support",
    "Support material interface": "support", "Skirt/Brim": "skirt", "Skirt": "skirt",
    "Brim": "skirt",
}  # fmt: skip


def _command(s: SliceSpec) -> list[str]:
    hot, bed, density, _, fan = PLASTICS[s.plastic]
    x, y, z = s.bed_mm
    v = s.speed_mm_s
    opts: dict[str, Any] = {
        "gcode-flavor": "marlin2", "bed-shape": f"0x0,{x:g}x0,{x:g}x{y:g},0x{y:g}",
        "max-print-height": z, "center": f"{x / 2:g},{y / 2:g}",
        "layer-height": s.layer_mm, "first-layer-height": s.layer_mm,
        "nozzle-diameter": s.nozzle_mm, "filament-diameter": 1.75, "filament-density": density,
        "filament-type": s.plastic, "temperature": hot, "first-layer-temperature": hot,
        "bed-temperature": bed, "first-layer-bed-temperature": bed,
        "perimeters": s.walls, "fill-density": f"{s.infill * 100:g}%",
        "fill-pattern": "rectilinear" if s.infill >= 1 else s.pattern,
        "top-solid-layers": max(3, round(0.8 / s.layer_mm)),
        "bottom-solid-layers": max(3, round(0.8 / s.layer_mm)),
        "extrusion-width": round(1.125 * s.nozzle_mm, 3),
        "external-perimeter-extrusion-width": round(1.125 * s.nozzle_mm, 3),
        "first-layer-extrusion-width": round(1.125 * s.nozzle_mm, 3),
        "perimeter-speed": v, "external-perimeter-speed": v / 2, "small-perimeter-speed": v / 2,
        "infill-speed": 1.3 * v, "solid-infill-speed": v, "top-solid-infill-speed": v / 2,
        "support-material-speed": v, "travel-speed": max(130.0, v), "first-layer-speed": 20,
        "retract-length": 0.8, "skirts": 1, "brim-width": s.brim_mm,
        "max-fan-speed": 100 if fan else 30, "min-fan-speed": 35 if fan else 0,
        "threads": 1,
    }  # fmt: skip
    out = ["--export-gcode", "part.stl", "--output", "part.gcode", "--dont-arrange"]
    out += [f"--{k}={v}" for k, v in opts.items()]
    out += ["--support-material", "--support-material-auto"] if s.supports else []
    return out


def _seconds(text: str) -> float:
    m = re.search(r"estimated printing time \(normal mode\) = (.*)", text)
    if not m:
        return math.nan
    unit = {"d": 86400, "h": 3600, "m": 60, "s": 1}
    return float(sum(int(n) * unit[u] for n, u in re.findall(r"(\d+)([dhms])", m[1])))


def _area(loops: list[list[tuple[float, float]]], width: float) -> float:
    """Area within closed outlines whose middle line lies half a width inside the surface."""
    total = 0.0
    for p in loops:
        q = p[1:] + p[:1]
        a = sum(u[0] * v[1] - v[0] * u[1] for u, v in zip(p, q, strict=True)) / 2
        length = sum(math.dist(u, v) for u, v in zip(p, q, strict=True))
        inside = sum(_within(p[0], o) for o in loops if o is not p) % 2
        total += (abs(a) - length * width / 2) * -1 if inside else abs(a) + length * width / 2
    return total


def _within(p: tuple[float, float], loop: list[tuple[float, float]]) -> bool:
    hit = False
    for a, b in zip(loop, loop[1:] + loop[:1], strict=True):
        if (a[1] > p[1]) != (b[1] > p[1]):
            hit ^= p[0] < (b[0] - a[0]) * (p[1] - a[1]) / (b[1] - a[1]) + a[0]
    return hit


def _section(tri: Any, z: float) -> float:
    """Area of a solid at a height: the outline from its triangles, summed with their direction."""
    total = 0.0
    for t in tri:
        side = [p[2] > z for p in t]
        if all(side) or not any(side):
            continue
        # where the outline enters and leaves the triangle, the solid on its left
        ends: list[Any] = [None, None]
        for i in range(3):
            a, b = t[i], t[(i + 1) % 3]
            if side[i] != side[(i + 1) % 3]:
                f = (z - a[2]) / (b[2] - a[2])
                ends[int(side[i])] = (a[0] + f * (b[0] - a[0]), a[1] + f * (b[1] - a[1]))
        (x0, y0), (x1, y1) = ends[1], ends[0]
        total += (x0 * y1 - x1 * y0) / 2
    return abs(total)


def op_slice(args: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
    spec = SliceSpec.model_validate(args.get("slice") or {})
    _known(spec.part.material)
    _, solid = build_part(spec.part)
    _engines(ctx)
    shape = _laid(solid, spec.up)
    lo, hi = bbox(shape)
    size = [b - a for a, b in zip(lo, hi, strict=True)]
    free = (spec.bed_mm[0] - 10, spec.bed_mm[1] - 10, spec.bed_mm[2])
    if any(a > b for a, b in zip(size, free, strict=True)):
        raise OperationError(
            "invalid_spec",
            f"{size[0]:.0f} × {size[1]:.0f} × {size[2]:.0f} mm does not fit the printer "
            f"({spec.bed_mm[0]:g} × {spec.bed_mm[1]:g} × {spec.bed_mm[2]:g} mm, 5 mm free at the "
            "sides): turn it, split it or give a larger bed",
        )
    layers = size[2] / spec.layer_mm
    if layers * (size[0] + size[1]) * (1 + 20 * spec.infill) > 3e6 or layers > 4000:
        raise OperationError("invalid_spec", "too many layers for this size: take thicker ones")
    _cq().exporters.export(_cq().Workplane(obj=shape), "part.stl", tolerance=0.01,
                           angularTolerance=0.1)  # fmt: skip
    log = ctx.run_solver("prusa-slicer", _command(spec), ctx.solver_timeout_s)
    try:
        with open("part.gcode", encoding="utf-8") as fh:
            text = fh.read()
    except OSError as exc:
        raise OperationError("solver_failed", f"nothing was sliced: {log.strip()[-300:]}") from exc
    version = re.search(r"PrusaSlicer ([\d.]+)", text)
    ctx.engines["prusa-slicer"] = version[1] if version else "?"
    ctx.keep("part.gcode")
    ctx.keep("part.stl")

    # --- the finished file, read on its own
    cx, cy = spec.bed_mm[0] / 2, spec.bed_mm[1] / 2
    width = round(1.125 * spec.nozzle_mm, 3)
    thread = math.pi / 4 * 1.75**2
    levels: dict[float, dict[str, Any]] = {}
    pushed = {k: 0.0 for k in ("wall", "inner", "infill", "solid", "support", "skirt")}
    box = [math.inf, math.inf, -math.inf, -math.inf]
    at = (0.0, 0.0, 0.0)
    plain = 0.0  # seconds without speeding up and slowing down
    line: list[float] | None = None
    was = ("", 0.0)
    for _, x, y, z, e, feed, kind in read(text):
        way = math.dist(at[:2], (x, y))
        plain += (way or abs(e) or abs(z - at[2])) / max(feed, 1) * 60
        k = KINDS.get(kind)
        if e > 0 and way > 0 and k:
            pushed[k] += e * thread
            lv = levels.setdefault(round(z, 3), {"z": round(z, 3), "paths": {}})
            if line is None or was != (k, z):
                line = [round(at[0] - cx, 2), round(at[1] - cy, 2)]
                lv["paths"].setdefault(k, []).append(line)
                was = (k, z)
            line += [round(x - cx, 2), round(y - cy, 2)]
            if k not in ("skirt", "support"):
                box = [min(box[0], x), min(box[1], y), max(box[2], x), max(box[3], y)]
        elif way > 0:
            line = None
        at = (x, y, z)
    rows = [levels[z] for z in sorted(levels)]
    if not rows:
        raise OperationError("solver_failed", "the sliced file prints nothing")
    printed = sum(v for k, v in pushed.items() if k not in ("skirt", "support"))
    volume = float(solid.Volume())
    verts, tris = shape.tessellate(0.01, 0.1)
    tri = [[(verts[i].x, verts[i].y, verts[i].z) for i in t] for t in tris]
    compared, worst = [], 0.0
    solid_rows = [r for r in rows if "wall" in r["paths"]]
    for i in sorted({round(f * (len(solid_rows) - 1)) for f in (0.08, 0.3, 0.5, 0.7, 0.92)}):
        r = solid_rows[i]
        loops = [list(zip(p[::2], p[1::2], strict=True)) for p in _joined(r["paths"]["wall"])]
        got, want = _area(loops, width), _section(tri, r["z"] - spec.layer_mm / 2)
        off = abs(got - want) / max(want, 1e-9)
        worst = max(worst, off)
        compared.append({"z_mm": r["z"], "sliced_mm2": got, "solid_mm2": want, "off": off})
    seconds = _seconds(text)
    _, _, density, price, _ = PLASTICS[spec.plastic]
    grams = sum(pushed.values()) / 1000 * density
    due = math.ceil(size[2] / spec.layer_mm - 0.5)
    wide = [box[2] - box[0] + width, box[3] - box[1] + width]
    from vector.forge.ops.making import hanging

    share = hanging(shape)
    checks = [
        _check("layers", abs(len(solid_rows) - due) <= 1,
               f"{len(solid_rows)} layers, {due} expected"),
        _check("outline", max(abs(wide[0] - size[0]), abs(wide[1] - size[1])) <= 0.15 + width / 4,
               f"printed {wide[0]:.2f} × {wide[1]:.2f} mm, solid {size[0]:.2f} × {size[1]:.2f} mm"),
        _check("layer_area", worst <= 0.03,
               f"outlines of {len(compared)} layers within {worst:.2%} of the solid's sections"),
        _check("plastic", 0 < printed <= 1.06 * volume,
               f"{printed / 1000:.2f} cm³ pushed out, the solid has {volume / 1000:.2f} cm³"),
        _check("time", seconds >= 0.9 * plain,
               f"{seconds / 60:.0f} min from the slicer; {plain / 60:.0f} min without speeding up"),
    ]  # fmt: skip
    if not spec.supports:
        said = f"{share:.0%} of the surface hangs over more than 45° without support"
        checks.append(_check("overhangs", share <= 0.02, said))
    ctx_json(ctx, "paths.json", {"kind": "print", "size": size, "levels": _picture(rows)})
    return {
        "name": spec.part.name, "plastic": spec.plastic, "up": spec.up, "size_mm": size,
        "layers": len(solid_rows), "layer_mm": spec.layer_mm, "seconds": seconds,
        "minutes": seconds / 60, "seconds_without_ramps": plain, "grams": grams,
        "metres": sum(pushed.values()) / thread / 1000,
        "cost_usd": grams / 1000 * price, "cm3": {k: v / 1000 for k, v in pushed.items() if v},
        "share_filled": printed / volume, "compared": compared, "checks": checks,
        "verified": all(c["status"] == "passed" for c in checks),
        "assumed": [
            f"generic {spec.nozzle_mm:g} mm printer, nozzle {PLASTICS[spec.plastic][0]} °C and bed "
            f"{PLASTICS[spec.plastic][1]} °C as usual for {spec.plastic}: compare with the roll",
            "start and end commands of the slicer for a Marlin printer: check them for yours",
        ],
        "method": "sliced by PrusaSlicer; the file was read again and compared with the solid. "
        "Not printed.",
    }  # fmt: skip


def _joined(lines: list[list[float]]) -> list[list[float]]:
    """Outlines that were cut into pieces (overhangs have another name), closed again."""
    out: list[list[float]] = []
    for p in lines:
        if out and math.dist(out[-1][-2:], p[:2]) < 0.02:
            out[-1] = out[-1] + p[2:]
        else:
            out.append(list(p))
    return [p for p in out if len(p) >= 6]


def ctx_json(ctx: JobContext, name: str, data: Any) -> None:
    import json

    with open(name, "w", encoding="utf-8") as fh:
        json.dump(data, fh, separators=(",", ":"))
    ctx.keep(name)


# ---- milling ---------------------------------------------------------------------------------

TOL = 0.02  # mm, between the solid and its triangles
SAFE = 5.0  # above the block
REACH, DRILL_REACH = 5.0, 10.0  # usual working depths of cutters and drills, in diameters
DEEPER = 0.2  # into the board underneath, so that the part comes free


class Level(NamedTuple):
    """One height: what must be empty down to it, and what of that the tools clear."""

    z: float
    free: Any
    cut: Any


class _Shadow:
    """What of the part lies above a height, seen from the top."""

    def __init__(self, tri: Any) -> None:
        import numpy as np
        import shapely

        n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        size = np.linalg.norm(n, axis=1)
        up = n[:, 2] > 1e-9 * np.maximum(size, 1e-12)  # above any solid there is a face looking up
        up &= n[:, 2] / 2 > 1e-7
        self.tri = tri[up]
        self.low = self.tri[:, :, 2].min(axis=1)
        self.high = self.tri[:, :, 2].max(axis=1)
        flat = self.high - self.low < 1e-6
        self.flats = sorted({round(float(z), 3) for z in self.high[flat]})
        self.shapely = shapely
        self.done = shapely.Polygon()
        self.left = np.ones(len(self.tri), bool)

    def above(self, z: float) -> Any:
        """Call with falling heights."""
        s = self.shapely
        eps = 1e-4
        full = self.left & (self.low >= z + eps)
        if full.any():
            self.done = s.union_all([self.done, *s.polygons(self.tri[full][:, :, :2])])
            self.left &= ~full
        part = self.left & (self.high > z + eps)
        if not part.any():
            return self.done
        cut = [_clip(t, z + eps) for t in self.tri[part]]
        return s.union_all([self.done, *(s.Polygon(c) for c in cut if len(c) > 2)])


def _clip(t: Any, z: float) -> list[tuple[float, float]]:
    out = []
    for i in range(3):
        a, b = t[i], t[(i + 1) % 3]
        if a[2] >= z:
            out.append((float(a[0]), float(a[1])))
        if (a[2] >= z) != (b[2] >= z):
            f = (z - a[2]) / (b[2] - a[2])
            out.append((float(a[0] + f * (b[0] - a[0])), float(a[1] + f * (b[1] - a[1]))))
    return out


def _polys(g: Any) -> list[Any]:
    if g.is_empty:
        return []
    return [p for p in getattr(g, "geoms", [g]) if p.geom_type == "Polygon" and p.area > 1e-4]


class _Code:
    def __init__(self, top: float) -> None:
        self.lines: list[str] = []
        self.safe = top + SAFE
        self.at: tuple[float, float, float] | None = None

    def go(self, x: float, y: float, z: float, feed: float | None = None) -> None:
        f = f" F{feed:.0f}" if feed else ""
        self.lines.append(f"{'G1' if feed else 'G0'} X{x:.3f} Y{y:.3f} Z{z:.3f}{f}")
        self.at = (x, y, z)

    def over(self, x: float, y: float, z: float) -> None:
        """Up, across, down to just above."""
        if self.at:
            self.go(self.at[0], self.at[1], self.safe)
        else:  # where the tool stands is not known: first straight up
            self.lines.append(f"G0 Z{self.safe:.3f}")
        self.go(x, y, self.safe)
        self.go(x, y, z)


def _cut_level(code: _Code, room: Any, before: float, z: float, step: float, tool: float,
               feed: float, plunge: float) -> None:  # fmt: skip
    """Clear ``room`` (where the middle of the cutter may be) at one height, from inside out."""
    import shapely

    for p in _polys(room):
        rings: list[Any] = []
        inner, k = p, 0
        while not inner.is_empty and k < 2000:
            # the material always on the right of the way: climb milling with a normal spindle
            turned = [shapely.geometry.polygon.orient(q) for q in _polys(inner)]
            rings.append([r for q in turned for r in (*q.interiors, q.exterior)])
            k += 1
            inner = p.buffer(-k * step)
        order = [r for level in reversed(rings) for r in level]
        reach = p.buffer(0.02)
        down = False
        while order:
            # the nearest ring of the innermost level that is left
            here = code.at
            r = order.pop(0)
            pts = [(float(a), float(b)) for a, b in r.simplify(0.005).coords]
            if len(pts) < 3:
                continue
            if here:
                i = min(range(len(pts) - 1), key=lambda j: math.dist(pts[j], here[:2]))
                pts = pts[i:-1] + pts[: i + 1]
            if (
                down
                and here
                and reach.covers(shapely.LineString([here[:2], pts[0]]))
                and math.dist(here[:2], pts[0]) < 3 * tool
            ):
                code.go(*pts[0], z, feed)
            else:
                code.over(*pts[0], before + 0.5)
                code.go(*pts[0], before, plunge)
                # down along the ring, at most 3 degrees
                around = sum(math.dist(a, b) for a, b in pairwise(pts))
                laps = min(
                    40, max(1, math.ceil((before - z) / (around * math.tan(math.radians(3)))))
                )
                gone = 0.0
                for _ in range(laps):
                    for a, b in pairwise(pts):
                        gone += math.dist(a, b)
                        code.go(*b, before - (before - z) * gone / (around * laps), feed)
                down = True
            for q in pts[1:]:
                code.go(*q, z, feed)


def _known(material: str | None) -> Any:
    """The material of the database, or None when none is given."""
    from vector.forge.materials import get

    mat = get(material) if material else None
    if material and mat is None:
        raise OperationError("unknown_material", f"no material {material!r}")
    return mat


def _speeds(spec: MillSpec) -> tuple[str, float, float, float, float]:
    mat = _known(spec.part.material)
    words = f"{mat.name} {mat.category}" if mat else "aluminium"
    if mat is not None and "composite" in mat.category:
        raise OperationError("invalid_spec", "fibre composites need other tools: not covered")
    for word, vc, fz, ap, kc in CUTTING:
        if word in words.lower():
            return word, vc, fz, ap, kc
    raise OperationError("invalid_spec", f"no cutting values for {spec.part.material}")


def op_mill(args: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
    import numpy as np
    import shapely

    from vector.forge.ops.making import cylinders

    spec = MillSpec.model_validate(args.get("mill") or {})
    _, solid = build_part(spec.part)
    _engines(ctx)
    ctx.engines["shapely"] = f"{shapely.__version__} (GEOS {shapely.geos_version_string})"
    word, vc, share, deep, pressure = _speeds(spec)
    shape = _laid(solid, spec.up)
    lo, hi = bbox(shape)
    size = [b - a for a, b in zip(lo, hi, strict=True)]
    shape = shape.translate(_cq().Vector(0, 0, -size[2] - spec.face_mm))  # zero: top of the block
    part_top, bottom = -spec.face_mm, -spec.face_mm - size[2]
    tool, r = spec.tool_mm, spec.tool_mm / 2
    if max(size) > 600:
        raise OperationError("invalid_spec", "parts up to 600 mm")
    down = spec.step_down_mm or deep * tool
    if size[2] / down > 150:
        raise OperationError("invalid_spec", "too many levels: take a larger step down")
    step = spec.step_over * tool
    rpm = min(spec.max_rpm, vc * 1000 / math.pi / tool)
    feed = rpm * spec.flutes * share * tool
    plunge = feed / 3

    verts, tris = shape.tessellate(TOL, 0.2)
    if len(tris) > 60_000:
        raise OperationError("invalid_spec", "the part has too much detail for this method")
    v = np.array([(p.x, p.y, p.z) for p in verts])
    tri = v[np.array(tris)]
    shadow = _Shadow(tri)
    outline = _Shadow(tri).above(bottom - 1)
    outside = shapely.union_all([shapely.Polygon(p.exterior) for p in _polys(outline)])
    window = outside.buffer(r + 0.9 * step)
    stops = [z for z in shadow.flats if bottom + 1e-3 < z <= part_top + 1e-6]
    heights = _levels(part_top, bottom, down, stops) if spec.face_mm else _levels(
        part_top, bottom, down, stops)[1:]  # fmt: skip
    tab_h = min(1.5, size[2] / 3)
    tabs = _tabs(outside, tool) if spec.tabs else shapely.Polygon()

    code = _Code(0.0)
    before = 0.0
    free_at: list[tuple[float, Any]] = []  # what must be empty down to each level
    x0, y0, x1, y1 = outside.bounds
    around = shapely.box(x0 - 3 * tool, y0 - 3 * tool, x1 + 3 * tool, y1 + 3 * tool)
    for z in heights:
        last = z <= bottom + 1e-6
        keep = shadow.above(z)
        free_at.append((z, around.difference(keep.buffer(0))))
        if last or z < bottom + tab_h:
            keep = shapely.union_all([keep, tabs])
        room = window.difference(keep.buffer(r + TOL, quad_segs=32))
        _cut_level(code, room, before, z - (DEEPER if last else 0), step, tool, feed, plunge)
        before = z
    paths = code.lines
    # holes the cutter does not fit in
    holes: dict[float, list[tuple[float, float, float, float]]] = {}
    narrow = []
    for h in cylinders(shape):
        d = round(2 * h["radius"], 3)
        if not h["hollow"] or abs(h["axis"][2]) < 0.9999 or h["turn"] < 0.99 or d > tool + 0.1:
            continue
        a, b = sorted((h["from"][2], h["to"][2]), reverse=True)
        free = not shadow_over(tri, h["from"][0], h["from"][1], a, d / 2)
        if spec.drill and free and d >= 0.5:
            holes.setdefault(d, []).append((h["from"][0], h["from"][1], a, b))
        else:
            narrow.append(d)
    head = [
        f"({spec.part.name}: three-axis milling, {spec.up} up, {word})",
        "(zero: middle of the part, top of the block)",
        "(not checked)",  # replaced once it was simulated
        "G21 G90 G17 G94",
    ]
    tools = [(1, tool, "flat end mill", paths, rpm)]
    for i, (d, spots) in enumerate(sorted(holes.items()), start=2):
        c = _Code(0.0)
        turn = min(spec.max_rpm, vc * 0.4 * 1000 / math.pi / d)
        speed = turn * 0.015 * d
        for x, y, a, b in sorted(spots):
            end = b - (DEEPER + 0.3 * d if b <= bottom + 1e-3 else 0)
            c.over(x, y, a + 1)
            z = a
            while z > end + 1e-9:
                z = max(end, z - 2 * d)
                c.go(x, y, z, speed)
                c.go(x, y, a + 1)  # up for the chips
                if z > end + 1e-9:
                    c.go(x, y, z + 0.5)
        if c.at:
            c.go(c.at[0], c.at[1], c.safe)
        tools.append((i, d, "drill", c.lines, turn))
    if code.at:
        code.go(code.at[0], code.at[1], code.safe)
    text = list(head)
    for i, d, name, lines, turn in tools:
        if lines:
            text += [f"(T{i} D{d:g} {name})", f"M6 T{i}", f"S{turn:.0f} M3", *lines, "M5"]
    text.append("M30")
    with open("part.nc", "w", encoding="ascii", errors="replace") as fh:
        fh.write("\n".join(text) + "\n")

    # --- the finished file, read on its own
    edge = r + step + 2
    block = [lo[0] - edge, lo[1] - edge, hi[0] + edge, hi[1] + edge]
    with open("part.nc", encoding="ascii") as fh:
        moves = read(fh.read())
    drilled = [(shapely.Point(x, y).buffer(d / 2 + 0.05), b)
               for d, spots in holes.items() for x, y, _, b in spots]  # fmt: skip
    reach = [Level(z, free, _reached(free, r, [c for c, b in drilled if b <= z + 1e-3]))
             for z, free in free_at]  # fmt: skip
    hull = outside.convex_hull
    sim = simulate(moves, {f"T{i}": d for i, d, *_ in tools}, tri, block, bottom,
                   (reach, hull.difference(tabs.buffer(r))))  # fmt: skip
    closed, corner_mm3 = _closed(reach, hull)
    missed = sorted(closed + sim["missed"], key=lambda q: -q["mm3"])
    left = max(sim["left_mm3"], corner_mm3 + sum(q["mm3"] for q in missed))
    far = [f"{d:g} mm {name} {deepest:.0f} mm deep, {deepest / d:.0f} diameters: it would bend or "
           "its holder would touch"
           for (_, d, name, lines, _), deepest in (
               (t, _deepest(t[3]) if t[0] > 1 else size[2] + spec.face_mm) for t in tools)
           if lines and deepest > (REACH if name != "drill" else DRILL_REACH) * d]  # fmt: skip
    tab_mm3 = float(tabs.difference(outline).area) * tab_h
    under = sim["columns_mm3"] - float(solid.Volume())
    ap = min(down, size[2] + spec.face_mm)
    removal = ap * step * feed / 60  # mm³/s, the most in the open
    kw = 2 * ap * tool * feed / 60 * pressure / 1e6 / 2  # a full slot
    checks = [
        _check("not_too_deep", sim["too_deep_mm"] <= 0.06,
               f"deepest cut into the part {max(0.0, sim['too_deep_mm']):.3f} mm (simulated on a "
               f"{sim['cell_mm']:.2f} mm grid)"),
        _check("rapid_moves", sim["rapid_hits"] == 0,
               f"{sim['rapid_hits']} rapid moves through material"),
        _check("all_cut", not missed,
               f"{left:.0f} mm³ left: corners that a {tool:g} mm cutter leaves round, "
               "and steps lower than 0.3 mm on slopes" if not missed else
               f"not cut in {len(missed)} place{'s' * (len(missed) > 1)}: " + ", ".join(
                   f"{q['mm']:.1f} mm thick at x {q['x']:g}, y {q['y']:g} ({q['mm3']:.0f} mm³)"
                   for q in missed[:4]) + ": too narrow for this "
               "cutter, or steps on a slope or a rounded edge, which needs a chamfer or ball "
               "cutter"),
        _check("tool_reach", not far, "; ".join(far) or
               f"no tool works deeper than {REACH:g} (cutter) or {DRILL_REACH:g} (drill) of its "
               "diameters; the holder itself is not simulated"),
        _check("from_one_side", under <= 0.005 * solid.Volume() + 1,
               f"{max(0.0, under):.0f} mm³ lie under an overhang and need another clamping"),
    ]  # fmt: skip
    bad = [c["name"] for c in checks if c["status"] != "passed"]
    if not {"not_too_deep", "rapid_moves"} & set(
        bad
    ):  # a file that would ruin the part is not kept
        text[2] = (f"(NOT VERIFIED: {' '.join(bad)} failed in the simulation)" if bad else
                   "(checked by simulation only: try it in air first)")  # fmt: skip
        with open("part.nc", "w", encoding="ascii", errors="replace") as fh:
            fh.write("\n".join(text) + "\n")
        ctx.keep("part.nc")
    levels = _mill_levels(moves)
    ctx_json(ctx, "paths.json", {
        "kind": "mill", "size": size, "levels": _picture(levels), "surface": sim["surface"],
    })  # fmt: skip
    return {
        "name": spec.part.name, "material": spec.part.material, "up": spec.up, "size_mm": size,
        "block_mm": [block[2] - block[0], block[3] - block[1], size[2] + spec.face_mm],
        "levels": len(heights), "step_down_mm": down, "step_over_mm": step,
        "rpm": rpm, "feed_mm_min": feed, "cutting_speed_m_min": math.pi * tool * rpm / 1000,
        "power_kw": kw, "removal_cm3_min": removal * 60 / 1000,
        "seconds": sim["seconds"] + 20 * (len(tools) - 1),
        "minutes": sim["seconds"] / 60 + (len(tools) - 1) / 3, "metres": sim["metres"],
        "tools": [{"number": i, "diameter_mm": d, "kind": n} for i, d, n, ln, _ in tools if ln],
        "holes_drilled": sum(map(len, holes.values())), "holes_too_narrow": narrow,
        "tabs_mm3": tab_mm3, "left_mm3": left, "left_mm": sim["left_mm"],
        "missed": missed[:20],
        "too_deep_mm": sim["too_deep_mm"], "checks": checks,
        "verified": all(c["status"] == "passed" for c in checks),
        "assumed": [
            f"carbide cutter of {tool:g} mm with {spec.flutes} flutes, usual values for "
            f"{'aluminium' if word == 'alumin' else word}: "
            f"{vc:g} m/min, {share * tool:.3f} mm a tooth, but at most {spec.max_rpm:g} rpm",
            "block faced underneath and held on a board; the path goes "
            f"{DEEPER:g} mm into the board",
            *([f"four bridges, {tab_h:.1f} mm high, hold the part and are cut by hand"]
              if spec.tabs else []),
            "drills with a flat tip: a real one leaves a cone at the bottom of a blind hole",
            "rapid moves at 3 m/min; plain G0 and G1 only",
        ],
        "method": "rings around what must stay, level by level; the finished file was simulated "
        "on a height map and compared with the part. Not machined.",
    }  # fmt: skip


def _deepest(lines: list[str]) -> float:
    return -min((float(m) for ln in lines for m in re.findall(r"Z(-?[\d.]+)", ln)), default=0.0)


def shadow_over(tri: Any, x: float, y: float, z: float, radius: float) -> bool:
    """Is there material of the part above ``z`` within the hole's circle?"""
    import numpy as np

    top = _heights(tri, np.array([x + radius * 0.8 * math.cos(a) for a in range(6)] + [x]),
                   np.array([y + radius * 0.8 * math.sin(a) for a in range(6)] + [y]))  # fmt: skip
    return bool((top > z + 1e-3).any())


def _levels(top: float, bottom: float, step: float, stops: list[float]) -> list[float]:
    """From the top down, at most ``step`` apart, with a level on every flat face."""
    marks = sorted({top, bottom, *stops}, reverse=True)
    out = [marks[0]]
    for a, b in pairwise(marks):
        if a - b < 1e-3:
            continue
        n = math.ceil((a - b) / step - 1e-9)
        out += [a - (a - b) * (i + 1) / n for i in range(n)]
    return out


def _tabs(outside: Any, tool: float) -> Any:
    """Four bridges between the part and the rest of the block."""
    import shapely

    out = []
    for p in _polys(outside):
        x0, y0, x1, y1 = p.bounds
        cx, cy, w, far = (x0 + x1) / 2, (y0 + y1) / 2, 1.5, 3 * tool + 10
        beams = [
            shapely.box(cx, cy - w, x1 + far, cy + w),
            shapely.box(x0 - far, cy - w, cx, cy + w),
            shapely.box(cx - w, cy, cx + w, y1 + far),
            shapely.box(cx - w, y0 - far, cx + w, cy),
        ]
        out += [b.difference(p) for b in beams]
    return shapely.union_all(out)


def _heights(tri: Any, x: Any, y: Any) -> Any:
    """Highest point of the triangles over each place, -inf beside them."""
    import numpy as np

    out = np.full(x.shape, -np.inf)
    a, b, c = tri[:, 0], tri[:, 1], tri[:, 2]
    det = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (c[:, 0] - a[:, 0]) * (b[:, 1] - a[:, 1])
    for i in np.flatnonzero(det > 1e-9):  # looking up
        lo, hi = tri[i].min(axis=0), tri[i].max(axis=0)
        near = (x >= lo[0] - 1e-9) & (x <= hi[0] + 1e-9) & (y >= lo[1] - 1e-9) & (y <= hi[1] + 1e-9)
        if not near.any():
            continue
        px, py = x[near] - a[i, 0], y[near] - a[i, 1]
        u = (px * (c[i, 1] - a[i, 1]) - py * (c[i, 0] - a[i, 0])) / det[i]
        w = (py * (b[i, 0] - a[i, 0]) - px * (b[i, 1] - a[i, 1])) / det[i]
        z = a[i, 2] + u * (b[i, 2] - a[i, 2]) + w * (c[i, 2] - a[i, 2])
        hit = (u >= -1e-9) & (w >= -1e-9) & (u + w <= 1 + 1e-9)
        out[near] = np.maximum(out[near], np.where(hit, z, -np.inf))
    return out


def _grid_heights(tri: Any, xs: Any, ys: Any) -> Any:
    """``_heights`` on a grid, only where each triangle lies."""
    import numpy as np

    out = np.full((len(ys), len(xs)), -np.inf)
    cell = xs[1] - xs[0]
    for t in tri:
        a, b, c = t
        det = (b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1])
        if det <= 1e-9:
            continue
        lo, hi = t.min(axis=0), t.max(axis=0)
        i0, i1 = math.ceil((lo[0] - xs[0]) / cell - 1e-9), math.floor((hi[0] - xs[0]) / cell + 1e-9)
        j0, j1 = math.ceil((lo[1] - ys[0]) / cell - 1e-9), math.floor((hi[1] - ys[0]) / cell + 1e-9)
        if i1 < i0 or j1 < j0:
            continue
        px, py = xs[i0 : i1 + 1][None, :] - a[0], ys[j0 : j1 + 1][:, None] - a[1]
        u = (px * (c[1] - a[1]) - py * (c[0] - a[0])) / det
        w = (py * (b[0] - a[0]) - px * (b[1] - a[1])) / det
        z = np.where((u >= -1e-9) & (w >= -1e-9) & (u + w <= 1 + 1e-9),
                     a[2] + u * (b[2] - a[2]) + w * (c[2] - a[2]), -np.inf)  # fmt: skip
        part = out[j0 : j1 + 1, i0 : i1 + 1]
        np.maximum(part, z, out=part)
    return out


def simulate(moves: list[Any], tools: dict[str, float], tri: Any, block: list[float],
             bottom: float, reach: tuple[list[Level], Any] | None = None,
             ) -> dict[str, Any]:  # fmt: skip
    """Take the material off a height map move by move; compare what is left with the part and,
    with ``reach``, find the places a cutter could have cleared and slopes left as steps."""
    import numpy as np
    from scipy.ndimage import maximum_filter, minimum_filter

    x0, y0, x1, y1 = block
    thin = min(tools.values())
    cell = max(max(x1 - x0, y1 - y0) / 420, min(0.25, thin / 6))
    xs, ys = np.arange(x0, x1 + cell, cell), np.arange(y0, y1 + cell, cell)
    map_ = np.zeros((len(ys), len(xs)))
    stamps: dict[str, tuple[int, Any]] = {}
    for k, d in tools.items():
        n = math.ceil(d / 2 / cell)
        g = np.arange(-n, n + 1) * cell
        stamps[k] = (n, np.hypot(*np.meshgrid(g, g)) <= d / 2 + 1e-9)
    at = None
    seconds = metres = 0.0
    hits = 0
    for head, x, y, z, _, feed, kind in moves:
        if at is None:
            at = (x, y, z)
            continue
        way = math.dist(at, (x, y, z))
        rapid = head == "G0"
        seconds += way / (3000 if rapid else feed) * 60
        metres += way / 1000
        n, disc = stamps[kind]
        if min(at[2], z) < 0:
            count = max(1, math.ceil(math.dist(at[:2], (x, y)) / (0.7 * cell)))
            for s in range(count + 1):
                f = s / count
                px, py, pz = (a + (b - a) * f for a, b in zip(at, (x, y, z), strict=True))
                i, j = round((px - x0) / cell), round((py - y0) / cell)
                a0, b0 = max(0, j - n), max(0, i - n)
                field = map_[a0 : j + n + 1, b0 : i + n + 1]
                m = disc[a0 - j + n :, b0 - i + n :][: field.shape[0], : field.shape[1]]
                if field.size == 0:
                    continue
                if rapid:
                    # a cell of doubt at the rim
                    inner = m & (
                        np.roll(m, 1, 0) & np.roll(m, -1, 0) & np.roll(m, 1, 1) & np.roll(m, -1, 1)
                    )
                    if (field[inner] > pz + 1e-3).any():
                        hits += 1
                        break
                else:
                    np.minimum(field, np.where(m, pz, np.inf), out=field)
        at = (x, y, z)
    want = np.maximum(_grid_heights(tri, xs, ys), bottom)
    got = np.maximum(map_, bottom)
    inside = _grid_heights(tri, xs, ys) > -np.inf
    # an edge may lie anywhere within a cell: compare with the nearest cells
    deep = float((minimum_filter(want, 3) - got).max())
    look = _within_area(reach[1], xs, ys) if reach else _filled(inside)
    over = np.where(look, got - maximum_filter(want, 3), 0)
    over[over < 0.02] = 0
    # ``over`` misses the cells beside a wall: they belong to the same places
    near = maximum_filter(over, 3) > 0
    volume = float(np.where(near & look, np.maximum(got - want, 0), 0).sum() * cell * cell)
    spots = _not_done(reach[0], look, want, got, xs, ys) if reach else []
    skip = max(1, math.ceil(max(map_.shape) / 180))
    small = got[::skip, ::skip]
    return {
        "cell_mm": cell, "too_deep_mm": deep, "rapid_hits": hits, "seconds": seconds,
        "metres": metres, "left_mm3": volume, "missed": spots, "left_mm": float(over.max()),
        "columns_mm3": float((want - bottom)[inside].sum() * cell * cell),
        "surface": {"x0": x0, "y0": y0, "step": cell * skip, "columns": small.shape[1],
                    "z": [round(float(q), 2) for q in small.ravel()]},
    }  # fmt: skip


def _within_area(area: Any, xs: Any, ys: Any) -> Any:
    import shapely

    shapely.prepare(area)
    return shapely.contains_xy(area, xs[None, :], ys[:, None])


def _reached(free: Any, r: float, drilled: list[Any]) -> Any:
    """What of ``free`` a round cutter clears, together with the drilled holes."""
    import shapely

    mill = free.buffer(-r - TOL, quad_segs=32).buffer(r, quad_segs=32)
    return shapely.union_all([mill, *drilled]) if drilled else mill


def _closed(levels: list[Level], hull: Any) -> tuple[list[dict[str, float]], float]:
    """Places where the cutter does not fit, and the volume of the plain round corners.

    Exact outlines, no grid. A round corner is what is left where the wall makes one turn, both
    sides of which the cutter touches. Anything else is a feature that is not there: a slot, a
    notch, a keyway, a small hole."""
    import shapely

    corners = 0.0
    found: list[tuple[Any, dict[str, float]]] = []
    before = 0.0
    for lv in levels:
        high, before = before - lv.z, lv.z
        rest = shapely.intersection(lv.free.difference(lv.cut.buffer(3 * TOL)), hull)
        for p in _polys(rest):
            if high <= 0 or p.buffer(-0.01).is_empty:
                continue
            if _is_corner(p, lv.free):
                corners += p.area * high
                continue
            old = next((q for g, q in found if g.intersects(p)), None)
            if old is None:
                at = p.representative_point()
                old = {"mm3": 0.0, "mm": 0.0, "x": round(at.x, 1), "y": round(at.y, 1)}
                found.append((p, old))
            old["mm3"] += p.area * high
            old["mm"] += high
    return [q for _, q in found], corners


def _is_corner(rest: Any, free: Any) -> bool:
    """One wall without a break that turns to one side by at most 125 degrees."""
    import shapely

    walls = free.boundary
    if rest.interiors:
        return False
    pts = list(rest.exterior.coords)
    sides: list[Any] = []
    for a, b in pairwise(pts):
        if math.dist(a, b) < 1e-6:
            continue
        mid = shapely.Point((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        if mid.distance(walls) < 1e-3:
            sides.append((a, b))
        else:
            sides.append(None)
    if None not in sides:
        return False
    k = sides.index(None)
    runs: list[list[Any]] = [[]]
    for side in sides[k:] + sides[:k]:
        if side is None:
            if runs[-1]:
                runs.append([])
        else:
            runs[-1].append(side)
    runs = [q for q in runs if sum(math.dist(*e) for e in q) > 0.05]
    if len(runs) != 1:
        return False
    turn = 0.0
    for (a, b), (c, d) in pairwise(runs[0]):
        one, two = math.atan2(b[1] - a[1], b[0] - a[0]), math.atan2(d[1] - c[1], d[0] - c[0])
        turn += abs(math.remainder(two - one, 2 * math.pi))
    return math.degrees(turn) <= 125


def _not_done(levels: list[Level], look: Any, want: Any, got: Any, xs: Any, ys: Any) -> list[Any]:
    """On the grid: what the cutter fits in but the file leaves, and slopes left as steps."""
    import numpy as np
    from scipy.ndimage import find_objects, label, maximum_filter

    cell = float(xs[1] - xs[0])
    able, empty = np.zeros_like(want), np.zeros_like(want)
    was: tuple[Any, Any, Any] | None = None
    for lv in levels:
        if was is None or not was[0].equals_exact(lv.free, 1e-6) or not was[1].equals(lv.cut):
            masks = [_within_area(g.buffer(-k * cell), xs, ys)
                     for g, k in ((lv.cut, 2.2), (lv.free, 1.5))]  # fmt: skip
            was = (lv.free, lv.cut, masks)
        able[was[2][0]] = lv.z
        empty[was[2][1]] = lv.z
    undone = np.where(look, got - able, 0)
    undone[undone < 0.06] = 0
    steps = np.where(look, np.minimum(empty, got) - maximum_filter(want, 5), 0)
    steps[steps < 0.3] = 0
    out = []
    for field in (undone, steps):
        marks, _ = label(field > 0, np.ones((3, 3), int))
        for i, where in enumerate(find_objects(marks), start=1):
            mask = marks[where] == i
            if mask.sum() < 4:
                continue  # rounding at the rim
            j, k = np.argwhere(mask).mean(axis=0)
            out.append({"mm3": float(field[where][mask].sum() * cell * cell),
                        "mm": float(field[where][mask].max()),
                        "x": round(float(xs[where[1].start]) + float(k) * cell, 1),
                        "y": round(float(ys[where[0].start]) + float(j) * cell, 1)})  # fmt: skip
    return out


def _filled(inside: Any) -> Any:
    from scipy.ndimage import binary_fill_holes

    return binary_fill_holes(inside)


def _mill_levels(moves: list[Any]) -> list[dict[str, Any]]:
    """Cutting moves by height for the picture; ramps belong to the level they end on."""
    levels: dict[float, dict[str, Any]] = {}
    line: list[float] | None = None
    was: tuple[float, str] | None = None
    at = None
    for head, x, y, z, _, _, kind in moves:
        if head == "G1" and at is not None and (x, y) != at[:2] and abs(z - at[2]) < 1e-6:
            lv = levels.setdefault(z, {"z": z, "paths": {}})
            if line is None or was != (z, kind):
                line = [round(at[0], 2), round(at[1], 2)]
                lv["paths"].setdefault("cut", []).append(line)
                was = (z, kind)
            line += [round(x, 2), round(y, 2)]
        else:
            line = None
            if head == "G1" and at is not None and (x, y) == at[:2] and kind != "T1":
                lv = levels.setdefault(z, {"z": z, "paths": {}})
                turn = [a * math.pi / 4 for a in range(9)]
                ring = [round(q, 2) for a in turn for q in (x + math.cos(a), y + math.sin(a))]
                lv["paths"].setdefault("drill", []).append(ring)
        at = (x, y, z)
    return [levels[z] for z in sorted(levels, reverse=True)]


OPS = [
    Operation("cad.slice", op_slice, ("cadquery",), "layers for a filament printer"),
    Operation("cad.mill", op_mill, ("cadquery", "shapely", "scipy.ndimage"), "three-axis paths"),
]
