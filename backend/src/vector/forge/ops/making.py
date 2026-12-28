"""Drawings and manufacture of a part (run only inside the forge worker).

``cad.drawing``  three views (first angle, hidden lines by OpenCascade), overall sizes, a table of
                 holes and slots with positions and tolerances, title block; SVG for reading and
                 DXF (true size, real dimensions) for other programs.
``cad.make``     can the part be milled or printed, and what may it cost: walls measured with rays
                 through the solid, inner corners no cutter reaches, tool sizes, hole depths,
                 clampings, overhangs; time and cost by simple rates that the caller can change.
"""

from __future__ import annotations

import itertools
import math
import re
from html import escape
from typing import Any

from vector.forge.catalog import JobContext, Operation, OperationError
from vector.forge.making_spec import DrawingSpec, MakeSpec, general, hole
from vector.forge.ops.cad import _cq, _density, _engines, bbox, build_part, mass_properties

SHEETS = {"A3": (420.0, 297.0), "A4": (297.0, 210.0)}
SCALES = (10, 5, 2, 1, 0.5, 0.2, 0.1, 0.05, 0.02, 0.01)
REACH = 5.0  # usual cutters work about so many diameters deep
Vec = tuple[float, float, float]
#: view: (towards the viewer, right on the sheet)
VIEWS: dict[str, tuple[Vec, Vec]] = {
    "front": ((0, -1, 0), (1, 0, 0)),
    "top": ((0, 0, 1), (1, 0, 0)),
    "left": ((-1, 0, 0), (0, -1, 0)),
}


def _dot(a: Any, b: Any) -> float:
    return float(sum(x * y for x, y in zip(a, b, strict=True)))


def _cross(a: Any, b: Any) -> Vec:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


# ---- holes and rounded corners ---------------------------------------------------------------


def cylinders(shape: Any) -> list[dict[str, Any]]:
    """Every cylindrical face: axis, radius, length, share of the full turn, hollow or not."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.TopAbs import TopAbs_REVERSED

    out = []
    for f in shape.Faces():
        if f.geomType() != "CYLINDER":
            continue
        s = BRepAdaptor_Surface(f.wrapped)
        c = s.Cylinder()
        ax, p = c.Axis().Direction(), c.Axis().Location()
        turn = abs(s.LastUParameter() - s.FirstUParameter()) / (2 * math.pi)
        lo, hi = sorted((s.FirstVParameter(), s.LastVParameter()))
        d = (ax.X(), ax.Y(), ax.Z())
        at = (p.X(), p.Y(), p.Z())
        # the surface normal points away from the axis unless the face is reversed or the
        # cylinder's own frame is left-handed
        outward = (f.wrapped.Orientation() != TopAbs_REVERSED) == bool(c.Direct())
        u = (s.FirstUParameter() + s.LastUParameter()) / 2
        q = s.Value(u, (lo + hi) / 2)
        out.append(
            {
                "axis": d,
                "from": tuple(a + lo * k for a, k in zip(at, d, strict=True)),
                "to": tuple(a + hi * k for a, k in zip(at, d, strict=True)),
                "side": (q.X(), q.Y(), q.Z()),
                "radius": c.Radius(),
                "length": hi - lo,
                "turn": turn,
                "hollow": not outward,
                "face": f,
            }
        )
    return out


def _same(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Both on one axis with one radius."""
    if abs(a["radius"] - b["radius"]) > 1e-6 or abs(abs(_dot(a["axis"], b["axis"])) - 1) > 1e-9:
        return False
    d = [x - y for x, y in zip(a["from"], b["from"], strict=True)]
    return math.sqrt(_dot(_cross(d, a["axis"]), _cross(d, a["axis"]))) < 1e-5


def _apart(group: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Faces on one axis, split where nothing lies between them: the holes of two flanges."""
    base, axis = group[0]["from"], group[0]["axis"]

    def span(c: dict[str, Any]) -> list[float]:
        return sorted(_dot([x - y for x, y in zip(c[k], base, strict=True)], axis)
                      for k in ("from", "to"))  # fmt: skip

    out: list[list[dict[str, Any]]] = []
    end = -math.inf
    for c in sorted(group, key=lambda c: span(c)[0]):
        lo, hi = span(c)
        if lo > end + 1e-4:
            out.append([])
        out[-1].append(c)
        end = max(end, hi)
    return out


def _ends(shape: Any, rec: dict[str, Any], rays: _Rays) -> tuple[bool, bool]:
    """Whether a hole or slot is open where its axis begins and where it ends."""
    from cadquery import Vector

    axis, r = rec["axis"], rec["radius"]
    u = rec.get("along") or _cross(axis, (0, 0, 1) if abs(axis[2]) < 0.9 else (1, 0, 0))
    k = math.sqrt(_dot(u, u))
    u = (u[0] / k, u[1] / k, u[2] / k)
    v = _cross(axis, u)
    angles = (90, 270) if "along" in rec else range(0, 360, 45)
    out = []
    for sign in (-1, 1):
        end = [a + sign * (rec["length"] / 2 + 0.05) * b
               for a, b in zip(rec["at"], axis, strict=True)]  # fmt: skip

        def solid(far: float, end: Any = end) -> float:
            """Share of a ring just beyond the end that lies in material."""
            ring = []
            for deg in angles:
                c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
                q = [e + far * (c * a + s * b) for e, a, b in zip(end, u, v, strict=True)]
                ring.append(shape.isInside(Vector(*q), 1e-6))
            return float(sum(ring) / len(ring))

        if solid(r * 1.03 + 0.05) < 0.45:
            out.append(True)  # the material ends here
            continue
        if solid(r * 0.85) > 0.55 or shape.isInside(Vector(*end), 1e-6):
            out.append(False)  # a floor, or the shoulder above a narrower hole
            continue
        # a countersink opens, the point left by a drill closes
        hit = rays.hits((end[0], end[1], end[2]), tuple(sign * x for x in axis))
        out.append(not hit or hit[0] > 1.1 * r)
    return out[0], out[1]


def _beside(p: Any, n: Any, slot: dict[str, Any]) -> bool:
    """Is the flat face at ``p`` a side of the slot?"""
    d = [a - b for a, b in zip(p, slot["at"], strict=True)]
    near = math.dist(p, slot["at"]) < slot["radius"] + slot["length"]
    return bool(near and abs(_dot(d, n) + slot["radius"]) < 1e-4)


def _steps(shape: Any, slots: list[dict[str, Any]]) -> dict[str, Any]:
    """Where flat faces and round outsides lie along X, Y and Z, from the lower corner; outer
    diameters; and how many faces have a form that no size here gives."""
    lo, hi = bbox(shape)
    at = [{0.0, round(b - a, 3)} for a, b in zip(lo, hi, strict=True)]
    other = 0
    for f in shape.Faces():
        kind = f.geomType()
        if kind == "PLANE":
            c = f.Center()
            n = f.normalAt(c)
            k = max(range(3), key=lambda i: abs((n.x, n.y, n.z)[i]))
            if abs((n.x, n.y, n.z)[k]) < 1 - 1e-9:
                other += 1
                continue
            p = (c.x, c.y, c.z)
            if any(_beside(p, (n.x, n.y, n.z), s) for s in slots):
                continue  # the side of a slot, which the table gives
            at[k].add(round(p[k] - lo[k], 3))
        elif kind != "CYLINDER":
            other += 1
    round_: dict[tuple[float, ...], list[float]] = {}
    outer: set[float] = set()
    for c in cylinders(shape):
        if c["hollow"]:
            continue
        k = max(range(3), key=lambda i: abs(c["axis"][i]))
        if abs(c["axis"][k]) < 1 - 1e-9:
            other += 1
            continue
        if c["turn"] < 0.97:
            outer.add(round(c["radius"], 3))
        box = c["face"].BoundingBox(1e-3)
        for i, (low, high) in enumerate(((box.xmin, box.xmax), (box.ymin, box.ymax),
                                         (box.zmin, box.zmax))):  # fmt: skip
            for x, s in ((low, -1), (high, 1)):
                rim = c["from"][i] + s * c["radius"]
                if i != k and abs(x - rim) < 0.01:
                    at[i].add(round(rim - lo[i], 3))
        if c["turn"] > 0.97:
            ends = sorted(round(c[e][k] - lo[k], 3) for e in ("from", "to"))
            key = (
                round(2 * c["radius"], 3),
                k,
                *(round(c["from"][i], 3) for i in range(3) if i != k),
            )
            was = round_.get(key, ends)
            round_[key] = [min(was[0], ends[0]), max(was[1], ends[1])]
    lines = []
    for places in at:
        row: list[float] = []
        for x in sorted(places):
            if not row or x - row[-1] > 0.02:
                row.append(x)
        lines.append(row)
    return {
        "x": lines[0], "y": lines[1], "z": lines[2],
        "outer": [{"diameter": key[0], "axis": "XYZ"[int(key[1])], "from": a, "to": b}
                  for key, (a, b) in sorted(round_.items(), reverse=True)],
        "outer_radii": sorted(outer), "other": other,
    }  # fmt: skip


def cut_corners(shape: Any) -> list[tuple[float, Any]]:
    """Hollow arcs that are no rounded corners: a hole centred on a corner or close to an edge
    leaves less than half a turn, and the faces beside it do not run into it smoothly. The radius
    and the middle of each axis."""
    out = []
    faces = shape.Faces()
    for c in cylinders(shape):
        if not c["hollow"] or c["turn"] > 0.45:
            continue
        # the straight sides of the face, where the arc begins and ends
        sides = [e for e in c["face"].Edges()
                 if e.geomType() == "LINE" and abs(abs(_dot(e.tangentAt(0.5).toTuple(), c["axis"]))
                                                   - 1) < 1e-6]  # fmt: skip
        smooth = 0
        for e in sides:
            p = e.positionAt(0.5)
            n = c["face"].normalAt(p)
            for f in faces:
                if not f.isSame(c["face"]) and any(q.isSame(e) for q in f.Edges()):
                    smooth += abs(f.normalAt(p).dot(n)) > 0.999
        if sides and not smooth:
            at = tuple((a + b) / 2 for a, b in zip(c["from"], c["to"], strict=True))
            out.append((c["radius"], at))
    return out


def holes(shape: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[float]]:
    """Round holes, slots with round ends, and the radii of the other hollow corners."""
    groups: list[list[dict[str, Any]]] = []
    for c in cylinders(shape):
        if not c["hollow"]:
            continue
        for g in groups:
            if _same(g[0], c):
                g.append(c)
                break
        else:
            groups.append([c])
    round_, half, radii = [], [], []
    for g in [part for whole in groups for part in _apart(whole)]:
        a = g[0]
        spans = [
            sorted(
                _dot([x - y for x, y in zip(e, a["from"], strict=True)], a["axis"])
                for e in (c["from"], c["to"])
            )
            for c in g
        ]
        lo, hi = min(s[0] for s in spans), max(s[1] for s in spans)
        area = sum(c["turn"] * c["length"] for c in g)
        rec = {
            "axis": a["axis"],
            "at": tuple(x + (lo + hi) / 2 * k for x, k in zip(a["from"], a["axis"], strict=True)),
            "radius": a["radius"],
            "length": hi - lo,
            "side": a["side"],
        }
        share = area / (hi - lo) if hi > lo else 0
        if share > 0.97:
            round_.append(rec)
        elif share > 0.55:  # a drilled hole that breaks through a side
            round_.append(rec | {"broken": True})
        elif 0.45 < share < 0.55 and len(g) == 1:
            half.append(rec)
        else:
            radii.append(a["radius"])
    slots = []
    while half:
        a = half.pop()
        for b in half:
            d = [x - y for x, y in zip(b["at"], a["at"], strict=True)]
            if (
                abs(a["radius"] - b["radius"]) < 1e-6
                and abs(abs(_dot(a["axis"], b["axis"])) - 1) < 1e-9
                and abs(_dot(d, a["axis"])) < 1e-5
                # each round end bulges away from the other one
                and _dot([x - y for x, y in zip(a["side"], a["at"], strict=True)], d) < 0
            ):
                half.remove(b)
                slots.append(
                    {
                        **a,
                        "at": tuple((x + y) / 2 for x, y in zip(a["at"], b["at"], strict=True)),
                        "along": tuple(d),
                        "total": math.sqrt(_dot(d, d)) + 2 * a["radius"],
                    }
                )
                break
        else:  # a hole on an edge, or the round end of a slot that is open there
            round_.append(a | {"broken": True})
    return round_, slots, sorted({round(r, 3) for r in radii})


# ---- drawing ---------------------------------------------------------------------------------


def _project(shape: Any, out: Vec, right: Vec) -> dict[str, list[Any]]:
    """Visible and hidden edges of one view as flat edges (x to the right, y up)."""
    from OCP.BRepLib import BRepLib
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    from OCP.HLRAlgo import HLRAlgo_Projector
    from OCP.HLRBRep import HLRBRep_Algo, HLRBRep_HLRToShape

    cq = _cq()
    # edges inside a plane or a smooth surface are no edges of the drawing
    BRepLib.EncodeRegularity_s(shape.wrapped, 1e-4)
    algo = HLRBRep_Algo()
    algo.Add(shape.wrapped)
    algo.Projector(HLRAlgo_Projector(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(*out), gp_Dir(*right))))
    algo.Update()
    algo.Hide()
    got = HLRBRep_HLRToShape(algo)
    lines: dict[str, list[Any]] = {"visible": [], "hidden": []}
    for kind, parts in (
        ("visible", (got.VCompound(), got.OutLineVCompound())),
        ("hidden", (got.HCompound(), got.OutLineHCompound())),
    ):
        for c in parts:
            if c is None or c.IsNull():
                continue
            BRepLib.BuildCurves3d_s(c)
            lines[kind] += cq.Shape(c).Edges()
    return lines


def _flat(edge: Any) -> dict[str, Any]:
    """One flat edge as a line, circle, arc or a chain of points."""
    kind = edge.geomType()
    a, b = edge.startPoint(), edge.endPoint()
    if kind == "LINE":
        return {"kind": "line", "points": [(a.x, a.y), (b.x, b.y)]}
    n = 180 if kind == "CIRCLE" else 48
    pts = [(p.x, p.y) for p in edge.positions([i / n for i in range(n + 1)])]
    if kind == "CIRCLE" and edge.IsClosed():
        c = edge.arcCenter()
        return {"kind": "circle", "c": (c.x, c.y), "r": edge.radius(), "points": pts}
    return {"kind": "chain", "points": pts}


def _box(edges: list[dict[str, Any]]) -> tuple[float, float, float, float]:
    xs = [p[0] for e in edges for p in e["points"]]
    ys = [p[1] for e in edges for p in e["points"]]
    # a sampled circle misses its outermost points by a little
    for e in edges:
        if e["kind"] == "circle":
            xs += [e["c"][0] - e["r"], e["c"][0] + e["r"]]
            ys += [e["c"][1] - e["r"], e["c"][1] + e["r"]]
    return min(xs), min(ys), max(xs), max(ys)


def _n(x: float) -> str:
    return f"{round(x, 2):g}"


class _Svg:
    def __init__(self, w: float, h: float) -> None:
        self.w, self.h = w, h
        self.body: list[str] = []

    def line(self, x1: float, y1: float, x2: float, y2: float, css: str) -> None:
        self.body.append(
            f'<line class="{css}" x1="{x1:.3f}" y1="{y1:.3f}" x2="{x2:.3f}" y2="{y2:.3f}"/>'
        )

    def chain(self, pts: list[tuple[float, float]], css: str) -> None:
        d = "M" + "L".join(f"{x:.3f} {y:.3f}" for x, y in pts)
        self.body.append(f'<path class="{css}" d="{d}"/>')

    def text(self, x: float, y: float, s: str, size: float = 3.5, at: str = "start",
             turn: float = 0) -> None:  # fmt: skip
        r = f' transform="rotate({turn:g} {x:.3f} {y:.3f})"' if turn else ""
        self.body.append(
            f'<text x="{x:.3f}" y="{y:.3f}" font-size="{size:g}" text-anchor="{at}"{r}>'
            f"{escape(s)}</text>"
        )

    def arrow(self, x: float, y: float, dx: float, dy: float) -> None:
        a, b = 2.6, 0.45  # tip at (x, y), pointing along (dx, dy)
        bx, by = x - a * dx, y - a * dy
        self.body.append(
            f'<path class="fill" d="M{x:.3f} {y:.3f}L{bx - b * dy:.3f} {by + b * dx:.3f}'
            f'L{bx + b * dy:.3f} {by - b * dx:.3f}Z"/>'
        )

    def done(self) -> str:
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w:g}mm" height="{self.h:g}mm" '
            f'viewBox="0 0 {self.w:g} {self.h:g}">'
            "<style>line,path,circle{fill:none;stroke:#000}.v{stroke-width:.5}"
            ".h{stroke-width:.25;stroke-dasharray:2 1}.d{stroke-width:.18}"
            ".c{stroke-width:.18;stroke-dasharray:4 .8 .8 .8}.f{stroke-width:.6}"
            ".fill{fill:#000;stroke:none}text{font-family:Arial,Helvetica,sans-serif;fill:#000}"
            f'</style><rect width="{self.w:g}" height="{self.h:g}" fill="#fff"/>'
            + "".join(self.body)
            + "</svg>"
        )


def _where(rec: dict[str, Any], view: str) -> tuple[float, float]:
    out, right = VIEWS[view]
    return _dot(rec["at"], right), _dot(rec["at"], _cross(out, right))


def op_drawing(args: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
    cq = _cq()
    spec = DrawingSpec.model_validate(args.get("drawing"))
    _engines(ctx)
    _, shape = build_part(spec.part)
    shape = shape.clean()  # no edges left between faces of one plane
    density, source = _density(spec.part)
    mp = mass_properties(shape, density)
    size = mp["bbox_mm"]["size"]
    turned = size[2] > 1.4 * max(size[0], size[1])
    if turned:  # long parts lie on the sheet: the part's Z becomes the sheet's X
        shape = shape.rotate(cq.Vector(0, 0, 0), cq.Vector(0, 1, 0), 90)
    lo, hi = bbox(shape)
    size = [b - a for a, b in zip(lo, hi, strict=True)]
    views: dict[str, dict[str, Any]] = {}
    for name, (out, right) in VIEWS.items():
        lines = _project(shape, out, right)
        flat = {k: [_flat(e) for e in v] for k, v in lines.items()}
        if not flat["visible"]:
            raise OperationError("operation_failed", f"the {name} view has no edges")
        views[name] = {**flat, "box": _box(flat["visible"] + flat["hidden"])}
    # do the drawn outlines have the size of the solid?
    expect = {"front": (size[0], size[2]), "top": (size[0], size[1]), "left": (size[1], size[2])}
    worst = 0.0
    for name, (w, h) in expect.items():
        x0, y0, x1, y1 = views[name]["box"]
        worst = max(worst, abs(x1 - x0 - w), abs(y1 - y0 - h))
    sheet_w, sheet_h = SHEETS[spec.sheet]
    gap, edge = 26.0, 12.0
    table_h = 52.0  # title block and tables
    room_w, room_h = sheet_w - 2 * edge - 2 * gap - 8, sheet_h - 2 * edge - 2 * gap - table_h
    scale = next(
        (s for s in SCALES if (size[0] + size[1]) * s <= room_w and
         (size[1] + size[2]) * s <= room_h), None)  # fmt: skip
    if scale is None:
        raise OperationError("invalid_spec", "the part is too large for this sheet")
    round_, slots, radii = holes(shape)
    # one row of the table per hole or slot, seen along its axis
    rows: list[dict[str, Any]] = []
    rays = _Rays(shape)
    wrong: list[str] = []
    for rec, kind in [(r, "hole") for r in round_] + [(s, "slot") for s in slots]:
        view = next((v for v, (o, _) in VIEWS.items() if abs(abs(_dot(rec["axis"], o)) - 1) < 1e-6),
                    None)  # fmt: skip
        x, y = _where(rec, view) if view else (0.0, 0.0)
        bx = views[view]["box"] if view else (0, 0, 0, 0)
        d = 2 * rec["radius"]
        fit = next((f for k, f in spec.fits.items() if abs(float(k) - d) < 0.005), None)
        depth = rec["length"]
        first, last = _ends(shape, rec, rays)
        if not _is_open(shape, rec):
            wrong.append(f"{kind} of {d:.2f} mm")
        # a blind hole seen from its closed side lies on the far side of the view
        near = view is not None and _dot(rec["axis"], VIEWS[view][0]) * (1 if last else -1) > 0
        rows.append(
            {
                "kind": kind,
                "view": view,
                "x": x - bx[0] if view else None,
                "y": y - bx[1] if view else None,
                "diameter": d,
                "length": rec.get("total"),
                "depth": depth,
                "through": first and last,
                "far_side": bool(view) and first != last and not near,
                "closed": not first and not last,
                "broken": bool(rec.get("broken")),
                "fit": fit if kind == "hole" else None,
                "tolerance": hole(d, fit) if fit else general(d, spec.tolerance),
                "at": (x, y),
            }
        )
    rows.sort(key=lambda r: (r["view"] or "z", r["kind"], round(r["x"] or 0, 2), r["y"] or 0))
    for i, r in enumerate(rows):
        r["tag"] = f"{'S' if r['kind'] == 'slot' else 'H'}{i + 1}"
    steps = _steps(shape, slots)
    svg, shown = _sheet(spec, views, rows, radii, size, scale, mp, density, turned, steps)
    pages = [svg]
    while shown < len(rows):
        page, more = _more(spec, rows, shown, len(pages) + 1)
        pages.append(page)
        shown += more
    for i, page in enumerate(pages, start=1):
        with open(ctx.keep("drawing.svg" if i == 1 else f"drawing_{i}.svg"), "w",
                  encoding="utf-8") as f:  # fmt: skip
            f.write(page)
    back = _dxf(ctx.keep("drawing.dxf"), views, rows, size, spec, steps)
    written = {t for p in pages for t in re.findall(r">([HS]\d+)</text>", p.partition(TABLE)[2])}
    checks = [
        {
            "name": "views_match_solid",
            "status": "passed" if worst < 0.02 else "failed",
            "detail": f"outlines of the three views against the solid's own size: largest "
            f"difference {worst:.4f} mm",
        },
        {
            "name": "dxf_reads_back",
            "status": "passed"
            if back["difference"] < 0.02 and back["dimensions"] >= 3
            else "failed",
            "detail": f"DXF read again: {back['entities']} entities, {back['dimensions']} "
            f"dimensions, front view differs by {back['difference']:.4f} mm",
        },
    ]
    missing = [r["tag"] for r in rows if r["tag"] not in written]
    checks.append(
        {
            "name": "table_matches_solid",
            "status": "failed" if wrong or missing else "passed",
            "detail": f"not free in the solid: {', '.join(wrong)}"
            if wrong
            else f"not in a table: {', '.join(missing)}"
            if missing
            else f"{len(rows)} holes and slots looked up in the solid: free inside, ends as written"
            + (f"; tables on {len(pages)} sheets" if len(pages) > 1 else ""),
        }
    )
    lost = [r["tag"] for r in rows if r["view"] is None]
    open_ = [f"{t}: slanted, no true view" for t in lost]
    cut = cut_corners(shape)
    low = bbox(shape)[0]
    for radius, at in cut[:4]:
        x, y, z = (round(a - b, 6) + 0.0 for a, b in zip(at, low, strict=True))
        open_.append(
            f"hole of {2 * radius:.4g} mm cut by an edge, its middle at x {x:.4g}, y {y:.4g}, "
            f"z {z:.4g} from the lowest corner of the part: only its radius is given"
        )
    if len(cut) > 4:
        open_.append(f"{len(cut) - 4} more holes cut by an edge")
    if steps["other"]:
        open_.append(f"{steps['other']} slanted, conical or curved faces have no sizes "
                     "of their own (take them from the DXF or STEP file)")  # fmt: skip
    return {
        "name": spec.part.name,
        "sheet": spec.sheet,
        "scale": scale,
        "size_mm": size,
        "turned": turned,
        "holes": [{k: v for k, v in r.items() if k != "at"} for r in rows],
        "inner_radii_mm": radii,
        "tolerance": f"ISO 2768-{spec.tolerance}",
        "steps_mm": {k: steps[k] for k in "xyz"},
        "outer_mm": steps["outer"],
        "outer_radii_mm": steps["outer_radii"],
        "sheets": len(pages),
        "not_drawn": open_,
        "mass_properties": mp,
        "density_source": source,
        "checks": checks,
        "verified": all(c["status"] == "passed" for c in checks),
        "method": "hidden lines by OpenCascade HLR; first-angle projection; holes read from the "
        "solid's cylindrical faces",
    }


def _scale_text(s: float) -> str:
    return f"{s:g}:1" if s >= 1 else f"1:{1 / s:g}"


def _sheet(
    spec: DrawingSpec,
    views: dict[str, dict[str, Any]],
    rows: list[dict[str, Any]],
    radii: list[float],
    size: list[float],
    scale: float,
    mp: dict[str, Any],
    density: float,
    turned: bool,
    steps: dict[str, Any],
) -> tuple[str, int]:
    """The sheet, and how many rows of the table it has room for."""
    w, h = SHEETS[spec.sheet]
    s = _Svg(w, h)
    for a in ((10, 10, w - 10, 10), (w - 10, 10, w - 10, h - 10), (w - 10, h - 10, 10, h - 10),
              (10, h - 10, 10, 10)):  # fmt: skip
        s.line(a[0], a[1], a[2], a[3], "f")
    gap = 26.0
    left, top = 34.0, 22.0
    # lower left corner of each view on the sheet
    corner = {
        "front": (left, top + size[2] * scale),
        "top": (left, top + (size[2] + size[1]) * scale + gap),
        "left": (left + size[0] * scale + gap, top + size[2] * scale),
    }

    def put(view: str, x: float, y: float) -> tuple[float, float]:
        bx, (cx, cy) = views[view]["box"], corner[view]
        return cx + (x - bx[0]) * scale, cy - (y - bx[1]) * scale

    for name, v in views.items():
        for kind, css in (("hidden", "h"), ("visible", "v")):
            for e in v[kind]:
                s.chain([put(name, *p) for p in e["points"]], css)
    for r in rows:
        if r["view"] is None:
            continue
        x, y = put(r["view"], *r["at"])
        k = r["diameter"] / 2 * scale + 2
        s.line(x - k, y, x + k, y, "c")
        s.line(x, y - k, x, y + k, "c")
        over = k * 0.72 if r["kind"] == "hole" else k + 1.5
        s.text(x + (over if r["kind"] == "hole" else 2), y - over, r["tag"], 3)
    # overall sizes
    fx, fy = corner["front"]
    tx, ty = corner["top"]
    for (x, y), key, whole, upright in (((fx, fy), "x", size[0], False),
                                        ((fx, fy), "z", size[2], True),
                                        ((tx, ty), "y", size[1], True)):  # fmt: skip
        many = _chain(s, x, y, steps[key], scale, upright)
        x2, y2 = (x, y - whole * scale) if upright else (x + whole * scale, y)
        _dim(s, x, y, x2, y2, 15 if many else 9, _n(whole), upright=upright)
    s.text(left, 17, "FRONT", 2.5)
    s.text(corner["left"][0], 17, "LEFT", 2.5)
    s.text(tx, ty - size[1] * scale - 3, "TOP", 2.5)
    # hole table to the right of the top view, or under the left view
    bx = w - 200
    wide = left + size[0] * scale + 4 > bx  # the top view reaches over the table
    above = (corner["top"][1] if wide else top + size[2] * scale) + 10
    count = max(0, min(len(rows), 24, int((h - 62 - above) / 4.2) - 2))
    if count:
        _table(s, bx, h - 62 - 4.2 * (count + 2), rows[:count])
    if count < len(rows):
        s.text(bx, h - 50, f"{len(rows) - count} of {len(rows)} holes on the next sheet", 3)
    said = [f"Ø{_n(o['diameter'])} ({o['axis']} {_n(o['from'])} to {_n(o['to'])})"
            for o in steps["outer"]]  # fmt: skip
    long = [f"{k.upper()}: " + ", ".join(_n(x) for x in steps[k]) for k in "xyz"
            if len(steps[k]) > CHAIN]  # fmt: skip
    notes = [*(["Outside: " + ", ".join(said[:5])] if said else []), *long]
    for i, line in enumerate(notes):
        s.text(12, h - 13 - 4 * (len(notes) - 1 - i), line[:110], 2.8)
    # title block
    x0, y0 = w - 200, h - 46
    s.line(x0, y0, w - 10, y0, "f")
    s.line(x0, y0, x0, h - 10, "f")
    for k in (1, 2):
        s.line(x0, y0 + 12 * k, w - 10, y0 + 12 * k, "d")
    for x in (x0 + 80, x0 + 135):
        s.line(x, y0, x, h - 10, "d")
    cells2 = [
        ("Part", spec.title or spec.part.name),
        ("Material", spec.part.material or f"{density:g} kg/m³ assumed"),
        ("Mass", f"{mp['mass_kg']:.4g} kg"),
        ("General tolerance", f"ISO 2768-{spec.tolerance}"),
        ("Scale", f"{_scale_text(scale)} on {spec.sheet}"),
        ("Projection", "first angle, mm"),
        (
            "Radii inside / outside",
            (", ".join(_n(r) for r in radii[:4]) or "none")
            + " / "
            + (", ".join(_n(r) for r in steps["outer_radii"][:4]) or "none"),
        ),
        ("Lying on the sheet" if turned else "Position", "X = part Z" if turned else "as modelled"),
        ("State", "draft, not released"),
    ]
    for i, (k, word) in enumerate(cells2):
        cx = x0 + (0, 80, 135)[i % 3] + 2
        cy = y0 + 12 * (i // 3)
        s.text(cx, cy + 4, k, 2.3)
        s.text(cx, cy + 9.4, str(word)[: 40 if i % 3 == 0 else 26], 3.6)
    return s.done(), count


TABLE = "HOLES AND SLOTS (mm, from the lower left corner of the view)"
CHAIN = 11  # so many places along one side are drawn as sizes; more are listed


def _table(s: _Svg, bx: float, by: float, rows: list[dict[str, Any]]) -> None:
    s.text(bx, by, TABLE, 2.6)
    head = ("No.", "View", "X", "Y", "Size", "Depth", "Tolerance")
    cols = (0, 12, 28, 44, 60, 98, 126)
    for col, word in zip(cols, head, strict=True):
        s.text(bx + col, by + 4.6, word, 2.6)
    s.line(bx, by + 5.8, bx + 172, by + 5.8, "d")
    for i, r in enumerate(rows):
        y = by + 9.6 + 4.2 * i
        what = f"Ø{_n(r['diameter'])}" if r["kind"] == "hole" else (
            f"{_n(r['diameter'])} x {_n(r['length'])} slot")  # fmt: skip
        tol = (
            f"{r['fit']} (+{r['tolerance']:.3f} / 0)" if r["fit"] and r["tolerance"]
            else f"±{r['tolerance']:g}" if r["tolerance"] else "general"
        )  # fmt: skip
        depth = _n(r["depth"])
        depth = (f"through {depth}" if r["through"] else f"{depth}, far side" if r["far_side"]
                 else f"{depth}, inside" if r["closed"] else depth)  # fmt: skip
        if r["broken"]:
            depth += ", open side"
        cells = (r["tag"], (r["view"] or "slanted").upper(),
                 _n(r["x"]) if r["view"] else "", _n(r["y"]) if r["view"] else "", what,
                 depth, tol)  # fmt: skip
        for col, word in zip(cols, cells, strict=True):
            s.text(bx + col, y, word, 2.8)


def _more(spec: DrawingSpec, rows: list[dict[str, Any]], start: int, page: int) -> tuple[str, int]:
    """A further sheet with the rest of the table."""
    w, h = SHEETS[spec.sheet]
    s = _Svg(w, h)
    for a in ((10, 10, w - 10, 10), (w - 10, 10, w - 10, h - 10), (w - 10, h - 10, 10, h - 10),
              (10, h - 10, 10, 10)):  # fmt: skip
        s.line(a[0], a[1], a[2], a[3], "f")
    s.text(16, 18, f"{spec.title or spec.part.name}: sheet {page}, draft, not released", 3.6)
    fit = int((h - 50) / 4.2)
    done = 0
    for bx in range(16, int(w) - 185, 192):
        part = rows[start + done : start + done + fit]
        if part:
            _table(s, bx, 26, part)
        done += len(part)
    if start + done < len(rows):
        s.text(16, h - 14, f"{len(rows) - start - done} holes on the next sheet", 3)
    return s.done(), done


def _is_open(shape: Any, rec: dict[str, Any]) -> bool:
    """No material of the solid within the hole or slot."""
    from cadquery import Vector

    return not any(
        shape.isInside(
            Vector(*(a + t * rec["length"] * k
                     for a, k in zip(rec["at"], rec["axis"], strict=True))), 1e-6)
        for t in (-0.49, -0.25, 0, 0.25, 0.49)
    )  # fmt: skip


def _chain(s: _Svg, x: float, y: float, places: list[float], scale: float, upright: bool) -> bool:
    """Sizes from step to step beside a view; False when only the overall size is to be drawn."""
    if not 2 < len(places) <= CHAIN:
        return False
    off = 8.0
    small = 0
    for a in places:
        if upright:
            s.line(x - 1, y - a * scale, x - off - 1.5, y - a * scale, "d")
            s.line(x - off - 0.9, y - a * scale + 0.9, x - off + 0.9, y - a * scale - 0.9, "d")
        else:
            s.line(x + a * scale, y + 1, x + a * scale, y + off + 1.5, "d")
            s.line(x + a * scale - 0.9, y + off + 0.9, x + a * scale + 0.9, y + off - 0.9, "d")
    ends = places[0] * scale, places[-1] * scale
    if upright:
        s.line(x - off, y - ends[0], x - off, y - ends[1], "d")
    else:
        s.line(x + ends[0], y + off, x + ends[1], y + off, "d")
    for a, b in itertools.pairwise(places):
        mid, word = (a + b) / 2 * scale, _n(b - a)
        # a number wider than its step goes to the other side of the line in turn
        small = small + 1 if (b - a) * scale < 1.6 * len(word) + 1 else 0
        shift = 3.0 if small % 2 else -1.0
        if upright:
            s.text(x - off + shift, y - mid, word, 2.5, "middle", -90)
        else:
            s.text(x + mid, y + off + shift, word, 2.5, "middle")
    return True


def _dim(s: _Svg, x1: float, y1: float, x2: float, y2: float, off: float, text: str,
         upright: bool = False) -> None:  # fmt: skip
    """A size below (or left of) two points."""
    if upright:
        x = x1 - off
        for y in (y1, y2):
            s.line(x1 - 1, y, x - 2, y, "d")
        s.line(x, y1, x, y2, "d")
        s.arrow(x, y1, 0, 1)
        s.arrow(x, y2, 0, -1)
        s.text(x - 1.5, (y1 + y2) / 2, text, 3.5, "middle", -90)
    else:
        y = y1 + off
        for x in (x1, x2):
            s.line(x, y1 + 1, x, y + 2, "d")
        s.line(x1, y, x2, y, "d")
        s.arrow(x1, y, -1, 0)
        s.arrow(x2, y, 1, 0)
        s.text((x1 + x2) / 2, y - 1.5, text, 3.5, "middle")


def _dxf(
    path: str,
    views: dict[str, dict[str, Any]],
    rows: list[dict[str, Any]],
    size: list[float],
    spec: DrawingSpec,
    steps: dict[str, Any],
) -> dict[str, Any]:
    import ezdxf.filemanagement as files
    from ezdxf import bbox as extents
    from ezdxf import units

    doc = files.new("R2010", setup=True)
    doc.units = units.MM
    doc.layers.add("VISIBLE", lineweight=50)
    doc.layers.add("HIDDEN", linetype="DASHED", lineweight=25)
    doc.layers.add("CENTER", linetype="CENTER", lineweight=18)
    doc.layers.add("SIZES", lineweight=18)
    m = doc.modelspace()
    gap = max(40.0, 0.25 * max(size))
    origin = {"front": (0.0, 0.0), "top": (0.0, -gap - size[1]), "left": (size[0] + gap, 0.0)}
    for name, v in views.items():
        ox, oy = origin[name][0] - v["box"][0], origin[name][1] - v["box"][1]
        for kind, layer in (("hidden", "HIDDEN"), ("visible", "VISIBLE")):
            for e in v[kind]:
                at = {"layer": layer}
                pts = [(x + ox, y + oy) for x, y in e["points"]]
                if e["kind"] == "line":
                    m.add_line(pts[0], pts[1], dxfattribs=at)
                elif e["kind"] == "circle":
                    m.add_circle((e["c"][0] + ox, e["c"][1] + oy), e["r"], dxfattribs=at)
                else:
                    m.add_lwpolyline(pts, dxfattribs=at)
    for r in rows:
        if r["view"] is None:
            continue
        ox, oy = origin[r["view"]]
        k = r["diameter"] / 2 + 2
        x, y = r["x"] + ox, r["y"] + oy
        m.add_line((x - k, y), (x + k, y), dxfattribs={"layer": "CENTER"})
        m.add_line((x, y - k), (x, y + k), dxfattribs={"layer": "CENTER"})
        m.add_text(r["tag"], height=2.5, dxfattribs={"layer": "SIZES"}).set_placement((x + k, y))
    text = {"dimtxt": max(2.5, max(size) / 60), "dimasz": max(2.5, max(size) / 60)}
    Spot = tuple[float, float]
    sizes: list[tuple[Spot, Spot, Spot, int]] = [
        ((0, -gap / 3), (0, 0), (size[0], 0), 0),
        ((-gap / 3, 0), (0, 0), (0, size[2]), 90),
        ((-gap / 3, 0), origin["top"], (0, origin["top"][1] + size[1]), 90),
    ]
    for key, turn, y0 in (("x", 0, 0.0), ("z", 90, 0.0), ("y", 90, origin["top"][1])):
        for a, b in itertools.pairwise(steps[key] if len(steps[key]) > 2 else []):
            base = (0.0, -gap / 7) if turn == 0 else (-gap / 7, 0.0)
            one = (a, 0.0) if turn == 0 else (0.0, y0 + a)
            two = (b, 0.0) if turn == 0 else (0.0, y0 + b)
            sizes.append((base, one, two, turn))
    for base, p1, p2, angle in sizes:
        m.add_linear_dim(base=base, p1=p1, p2=p2, angle=angle, override=text,
                         dxfattribs={"layer": "SIZES"}).render()  # fmt: skip
    doc.saveas(path)
    again = files.readfile(path)
    seen = [e for e in again.modelspace() if e.dxf.layer == "VISIBLE"]
    box = extents.extents(
        [e for e in seen if (b := extents.extents([e])).has_data and b.extmin.y > -gap / 2
         and b.extmax.x < size[0] + gap / 2], fast=True)  # fmt: skip
    diff = max(abs(box.size.x - size[0]), abs(box.size.y - size[2])) if box.has_data else 1e9
    return {
        "entities": len(again.modelspace()),
        "dimensions": len(again.modelspace().query("DIMENSION")),
        "difference": float(diff),
    }


# ---- manufacture -----------------------------------------------------------------------------


class _Rays:
    """Distances through a solid."""

    def __init__(self, shape: Any) -> None:
        from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector

        self.cut = IntCurvesFace_ShapeIntersector()
        self.cut.Load(shape.wrapped, 1e-6)

    def hits(self, at: Vec, along: Vec) -> list[float]:
        from OCP.gp import gp_Dir, gp_Lin, gp_Pnt

        self.cut.Perform(gp_Lin(gp_Pnt(*at), gp_Dir(*along)), 1e-4, 1e5)
        return sorted(self.cut.WParameter(i + 1) for i in range(self.cut.NbPnt()))


def _on(face: Any, p: Any) -> bool:
    from OCP.BRepTopAdaptor import BRepTopAdaptor_FClass2d
    from OCP.GeomAPI import GeomAPI_ProjectPointOnSurf
    from OCP.gp import gp_Pnt, gp_Pnt2d
    from OCP.TopAbs import TopAbs_IN

    at = GeomAPI_ProjectPointOnSurf(gp_Pnt(*p), face._geomAdaptor())
    u, v = at.LowerDistanceParameters()
    inside: bool = BRepTopAdaptor_FClass2d(face.wrapped, 1e-6).Perform(gp_Pnt2d(u, v)) == TopAbs_IN
    return inside


def _faces(shape: Any) -> list[tuple[Vec, list[Vec], float]]:
    """Flat faces: outward normal, some points on each, area."""
    out = []
    for f in shape.Faces():
        if f.geomType() != "PLANE":
            continue
        c = f.Center()
        n = f.normalAt(c)
        nn = (n.x, n.y, n.z)
        b = f.BoundingBox()
        u = _cross(nn, (0, 0, 1) if abs(nn[2]) < 0.9 else (1, 0, 0))
        k = math.sqrt(_dot(u, u))
        u = (u[0] / k, u[1] / k, u[2] / k)
        v = _cross(nn, u)
        r = b.DiagonalLength / 2
        mid = ((b.xmin + b.xmax) / 2, (b.ymin + b.ymax) / 2, (b.zmin + b.zmax) / 2)
        pts: list[Vec] = []
        for i in range(-4, 5):
            for j in range(-4, 5):
                p = tuple(m + r * (i * a + j * d) / 4.5 for m, a, d in zip(mid, u, v, strict=True))
                if _on(f, p):
                    pts.append((p[0], p[1], p[2]))
        out.append((nn, pts, f.Area()))
    return out


def walls(shape: Any) -> tuple[float | None, Vec | None]:
    """Thinnest wall: from flat faces by rays into the solid, and beside round holes."""
    rays = _Rays(shape)
    best: tuple[float | None, Vec | None] = (None, None)
    for n, pts, _ in _faces(shape):
        inward = (-n[0], -n[1], -n[2])
        for p in pts:
            hit = rays.hits(p, inward)
            if hit and (best[0] is None or hit[0] < best[0]):
                best = (hit[0], p)
    # beside a hole: to a flat side, to an outer cylinder, to the next hole
    round_, _, _ = holes(shape)
    flats = [f for f in shape.Faces() if f.geomType() == "PLANE"]
    outer = [c for c in cylinders(shape) if not c["hollow"]]
    beside: list[tuple[float, Vec]] = []
    for i, h in enumerate(round_):
        at, axis, r = h["at"], h["axis"], h["radius"]
        for f in flats:
            c = f.Center()
            m = f.normalAt(c)
            n = (m.x, m.y, m.z)
            far = _dot((c.x - at[0], c.y - at[1], c.z - at[2]), n)
            q = (at[0] + far * n[0], at[1] + far * n[1], at[2] + far * n[2])
            if abs(_dot(n, axis)) < 1e-6 and far > r and _on(f, q):
                beside.append((far - r, q))
        for o, outside in [(o, True) for o in outer] + [(o, False) for o in round_[:i]]:
            if abs(abs(_dot(o["axis"], axis)) - 1) > 1e-9:
                continue
            b = o["from"] if outside else o["at"]
            d = (at[0] - b[0], at[1] - b[1], at[2] - b[2])
            side = _cross(d, axis)
            apart = math.sqrt(_dot(side, side))
            if outside:
                along = sorted(_dot([x - y for x, y in zip(o[e], at, strict=True)], axis)
                               for e in ("from", "to"))  # fmt: skip
                reach = -h["length"] / 2 < along[1] and along[0] < h["length"] / 2
                gap = o["radius"] - apart - r
            else:
                reach = abs(_dot(d, axis)) < (h["length"] + o["length"]) / 2
                gap = apart - r - o["radius"]
            if reach and gap > 1e-6:
                beside.append((gap, at))
    for wall, q in beside:
        if best[0] is None or wall < best[0]:
            best = (wall, q)
    return best


def grooves(shape: Any) -> tuple[float, float, float] | None:
    """The gap between two flat walls that is deepest for its width: depth in widths, width and
    depth. The depth is counted from the nearest open side a cutter can come from."""
    rays = _Rays(shape)
    best: tuple[float, float, float] | None = None
    ways: list[Vec] = [(1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)]
    for n, pts, _ in _faces(shape):
        for p in pts:
            hit = rays.hits(p, n)
            if not hit:
                continue
            w = hit[0]
            q = (p[0] + n[0] * w / 2, p[1] + n[1] * w / 2, p[2] + n[2] * w / 2)
            deep = []
            for d in ways:
                if abs(_dot(d, n)) < 1e-6 and not rays.hits(q, d):
                    rim = max(_dot(o, d) for o in pts)
                    deep.append(rim - _dot(p, d))
            if deep and (best is None or min(deep) / w > best[0]):
                best = (min(deep) / w, w, min(deep))
    return best


def corners(shape: Any) -> list[Vec]:
    """Sharp inner edges that no straight cutter reaches from outside."""
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
    from OCP.TopExp import TopExp
    from OCP.TopoDS import TopoDS
    from OCP.TopTools import TopTools_IndexedDataMapOfShapeListOfShape

    cq = _cq()
    around = TopTools_IndexedDataMapOfShapeListOfShape()
    TopExp.MapShapesAndAncestors_s(shape.wrapped, TopAbs_EDGE, TopAbs_FACE, around)
    rays = _Rays(shape)
    bad: list[Vec] = []
    for i in range(1, around.Extent() + 1):
        edge = TopoDS.Edge_s(around.FindKey(i))
        faces = [cq.Face(TopoDS.Face_s(f)) for f in around.FindFromIndex(i)]
        if BRep_Tool.Degenerated_s(edge) or len(faces) != 2:
            continue
        if any(f.geomType() != "PLANE" for f in faces):
            continue
        mid = cq.Edge(edge).positionAt(0.5)
        n1, n2 = (f.normalAt(f.Center()) for f in faces)
        if abs(n1.dot(n2)) > 0.999:
            continue
        inside = mid + (n1 - n2) * 0.02
        if not shape.isInside(inside, 1e-6):
            continue  # an outer edge
        start = mid + (n1 + n2) * 0.02
        at = (start.x, start.y, start.z)
        if rays.hits(at, (n1.x, n1.y, n1.z)) and rays.hits(at, (n2.x, n2.y, n2.z)):
            bad.append((mid.x, mid.y, mid.z))
    return bad


def _finding(rule: str, ok: bool, text: str, fix: str = "") -> dict[str, Any]:
    return {"rule": rule, "ok": ok, "text": text, "fix": "" if ok else fix}


def hanging(shape: Any) -> float:
    """Share of the surface that hangs over by more than 45°, the underside left out."""
    verts, tris = shape.tessellate(0.1, 0.3)
    low = bbox(shape)[0][2]
    hang = total = 0.0
    for t in tris:
        a, b, c = (verts[i] for i in t)
        n = (b - a).cross(c - a)
        area = n.Length / 2
        if area <= 0:
            continue
        total += area
        if n.z / n.Length < -math.sin(math.radians(45)) and max(a.z, b.z, c.z) > low + 0.2:
            hang += area
    return hang / total if total else 0.0


def op_make(args: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
    from vector.forge.materials import get

    spec = MakeSpec.model_validate(args.get("make"))
    _engines(ctx)
    _, shape = build_part(spec.part)
    shape = shape.clean()  # no edges left between faces of one plane
    density, source = _density(spec.part)
    mat = get(spec.part.material) if spec.part.material else None
    mp = mass_properties(shape, density)
    size = mp["bbox_mm"]["size"]
    volume = mp["volume_mm3"]
    thin, thin_at = walls(shape)
    round_, slots, radii = holes(shape)
    price = mat.cost_usd_kg if mat else None
    findings: list[dict[str, Any]] = []
    out: dict[str, Any]
    if spec.process == "milling":
        if mat and mat.category not in ("metal", "polymer"):
            raise OperationError("invalid_spec", f"milling of a {mat.category} is not covered")
        soft = density < 3500
        least = spec.thinnest_wall_mm or (0.8 if mat is None or mat.category == "metal" else 1.5)
        sharp = corners(shape)
        inner = [r for r in radii if r > 0.05] + [s["radius"] for s in slots]
        tight = min(inner) if inner else None
        findings = [
            _finding("walls", thin is None or thin >= least - 1e-6,
                     "no opposite flat walls" if thin is None else
                     f"thinnest wall {thin:.2f} mm, at least {least:g} mm wanted",
                     "make the wall thicker"),
            _finding("sharp inner corners", not sharp,
                     f"{len(sharp)} inner edges that a round cutter cannot make" if sharp else
                     "every inner edge can be reached", "round the corners or cut them free"),
            _finding("cutter size", tight is None or 2 * tight >= spec.smallest_tool_mm,
                     "no rounded pockets" if tight is None else
                     f"smallest inner radius {tight:.2f} mm: cutter up to {2 * tight:.2f} mm",
                     f"use radii of at least {spec.smallest_tool_mm / 2:g} mm"),
        ]  # fmt: skip
        deep = [h for h in round_ if h["length"] > 8 * 2 * h["radius"]]
        findings.append(
            _finding("deep holes", not deep,
                     f"{len(deep)} holes deeper than 8 diameters" if deep else
                     f"{len(round_)} holes, none deeper than 8 diameters",
                     "drill from both sides or shorten the hole"))  # fmt: skip
        # corners of pockets: the cutter that fits must reach the floor
        far = [(c["length"] / (2 * c["radius"]), c) for c in cylinders(shape)
               if c["hollow"] and c["turn"] < 0.97 and c["radius"] > 0.05]  # fmt: skip
        worst = max(far, key=lambda x: x[0], default=None)
        findings.append(
            _finding("cutter reach", worst is None or worst[0] <= REACH,
                     "no rounded pockets" if worst is None else
                     f"deepest inner corner: {worst[1]['length']:.1f} mm with radius "
                     f"{worst[1]['radius']:.2f} mm, {worst[0]:.1f} cutter diameters deep, at most "
                     f"{REACH:g} wanted", "use larger radii or a shallower pocket"))  # fmt: skip
        slit = grooves(shape)
        findings.append(
            _finding("narrow grooves", slit is None or slit[0] <= REACH,
                     "no gap between flat walls" if slit is None else
                     f"narrowest gap for its depth: {slit[1]:.2f} mm wide, its middle about "
                     f"{slit[2]:.1f} mm from the nearest opening"
                     f" ({slit[0]:.1f} widths), at most {REACH:g} widths wanted",
                     "widen the groove or make it shallower"))  # fmt: skip
        shells = len(shape.Shells())
        solids = len(shape.Solids())
        findings.append(
            _finding("closed voids", shells <= solids,
                     f"{shells - solids} hollow spaces inside that no tool reaches"
                     if shells > solids else "no hollow space inside",
                     "open the space or join the part from two"))  # fmt: skip
        # clampings: one, and one more for each further direction of holes and pockets
        axes: list[Any] = []
        for h in round_ + slots:
            if not any(abs(abs(_dot(h["axis"], a)) - 1) < 1e-6 for a in axes):
                axes.append(h["axis"])
        clamps = max(1, len(axes)) + 1  # turned over once for the underside
        flat = min(range(3), key=lambda i: size[i])
        stock = [s + (2 if i == flat else 6) for i, s in enumerate(size)]
        stock_v = stock[0] * stock[1] * stock[2]
        rate = 30_000 if soft else 6_000  # mm³ a minute, small milling machine
        finish = 10_000 if soft else 5_000  # mm² a minute
        cut = (stock_v - volume) / rate + mp["surface_area_mm2"] / finish + 0.5 * len(round_)
        once = spec.prepare_min + spec.setup_min * clamps
        minutes = cut + 2 * clamps + once / spec.quantity  # two minutes to load each clamping
        raw = stock_v * 1e-9 * density
        out = {
            "stock_mm": stock, "stock_kg": raw, "removed": 1 - volume / stock_v,
            "clampings": clamps, "cutting_min": cut, "minutes": minutes,
        }  # fmt: skip
        assumed = [
            f"block {stock[0]:.0f} × {stock[1]:.0f} × {stock[2]:.0f} mm; "
            f"{rate / 1000:g} cm³ a minute roughing, {finish / 100:g} cm² a minute finishing",
            f"{spec.setup_min:g} minutes for each of {clamps} clampings and "
            f"{spec.prepare_min:g} minutes of preparation, shared by {spec.quantity}",
        ]
    else:
        if mat and mat.category != "polymer":
            raise OperationError("invalid_spec", "printing is covered for plastics only")
        least = spec.thinnest_wall_mm or 1.2
        hang = hanging(shape)
        shell = min(volume, mp["surface_area_mm2"] * 1.2)
        solid = shell + (volume - shell) * spec.infill
        minutes = (solid / spec.flow_mm3_s / 60 + size[2] / 0.2 * 0.05
                   + 10 + spec.prepare_min / 3 / spec.quantity)  # fmt: skip
        raw = solid * 1e-9 * density * 1.05
        findings = [
            _finding("walls", thin is None or thin >= least - 1e-6,
                     "no opposite flat walls" if thin is None else
                     f"thinnest wall {thin:.2f} mm, at least {least:g} mm wanted",
                     "make the wall thicker"),
            _finding("overhangs", hang <= 0.02,
                     f"{hang * 100:.0f} % of the surface hangs over more than 45°",
                     "turn the part or add supports"),
            _finding("small holes", all(h["radius"] >= 1 for h in round_),
                     f"{sum(h['radius'] < 1 for h in round_)} holes under 2 mm",
                     "print smaller and drill"),
        ]  # fmt: skip
        out = {"printed_g": raw * 1000, "minutes": minutes, "overhang_share": hang}
        assumed = [f"{spec.infill:.0%} filling, walls of 1.2 mm, {spec.flow_mm3_s:g} mm³/s"]
    rate_h = spec.rate_per_h if spec.process == "milling" else min(spec.rate_per_h, 4.0)
    material = raw * price * 1.3 if price else None  # 30 % for the saw cut and scrap
    cost = minutes / 60 * rate_h + (material or 0)
    if price is None:
        assumed.append("no material price known: material left out of the cost")
    assumed.append(f"{rate_h:g} USD an hour; material price from the database, plus 30 %")
    return {
        "name": spec.part.name,
        "process": spec.process,
        "quantity": spec.quantity,
        "mass_kg": mp["mass_kg"],
        "size_mm": size,
        "thinnest_wall_mm": thin,
        "thinnest_at_mm": thin_at,
        "holes": len(round_),
        "slots": len(slots),
        **out,
        "material_usd": material,
        "cost_usd": cost,
        "findings": findings,
        "can_be_made": all(f["ok"] for f in findings),
        "assumed": assumed,
        "density_source": source,
        "checks": [
            {"name": f["rule"], "status": "passed" if f["ok"] else "failed", "detail": f["text"]}
            for f in findings
        ],
        # an estimate has nothing to be verified against; the findings are measured on the solid
        "verified": all(f["ok"] for f in findings),
        "method": "walls and inner edges measured on the solid; time and cost by simple rates, "
        "a first estimate and not a quotation",
    }


OPS = [
    Operation("cad.drawing", op_drawing, ("cadquery", "ezdxf"), "three views with sizes"),
    Operation("cad.make", op_make, ("cadquery",), "milling or printing: checks and cost"),
]
