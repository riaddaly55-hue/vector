"""Resolved primitives (lengths in metres, placed by a world transform).

Each primitive is defined in its local frame, centred on the origin (see ``spec``). This
module gives, for every kind:

* the exact volume;
* the support function ``h(d)`` (the point of the shape farthest along ``d``), from which the
  exact world-aligned bounding box and the convex-distance algorithms follow;
* an exact point-containment test;
* face anchors (centre of each local bounding-box face, with its outward normal);
* a bounded triangle mesh for visualisation.

A polygon extrusion whose profile is not convex is handled through its convex hull wherever a
support function is used, and every result derived from it says so (``exact_convex`` False).
A hollow box (an enclosure) is solid between its outer box and its inner cavity.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from vector.geometry import transform as tf
from vector.geometry.transform import Transform, Vec

Point2 = tuple[float, float]
ANCHORS: dict[str, Vec] = {
    "center": (0.0, 0.0, 0.0),
    "+x": (1.0, 0.0, 0.0),
    "-x": (-1.0, 0.0, 0.0),
    "+y": (0.0, 1.0, 0.0),
    "-y": (0.0, -1.0, 0.0),
    "+z": (0.0, 0.0, 1.0),
    "-z": (0.0, 0.0, -1.0),
}
MAX_TRIANGLES_PER_PART = 20_000


@dataclass(frozen=True)
class Shape:
    part_id: str
    kind: str  # box, hollow_box, cylinder, sphere, cone, prism (polygon extrusion)
    d: dict[str, float]
    polygon: tuple[Point2, ...] = ()
    T: Transform = tf.IDENTITY

    @property
    def hull(self) -> tuple[Point2, ...]:
        return convex_hull(self.polygon) if self.kind == "prism" else ()

    @property
    def exact_convex(self) -> bool:
        """True when the support function describes the shape exactly (it is convex)."""
        if self.kind == "hollow_box":
            return False
        if self.kind == "prism":
            return is_convex(self.polygon)
        return True

    def at(self, T: Transform) -> Shape:
        return Shape(self.part_id, self.kind, self.d, self.polygon, T)


# ---- polygons ---------------------------------------------------------------------------------


def area(poly: tuple[Point2, ...]) -> float:
    s = 0.0
    for i, (x1, y1) in enumerate(poly):
        x2, y2 = poly[(i + 1) % len(poly)]
        s += x1 * y2 - x2 * y1
    return s / 2


def convex_hull(points: tuple[Point2, ...]) -> tuple[Point2, ...]:
    pts = sorted(set(points))
    if len(pts) <= 2:
        return tuple(pts)

    def turn(o: Point2, a: Point2, b: Point2) -> float:
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower: list[Point2] = []
    for p in pts:
        while len(lower) >= 2 and turn(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    upper: list[Point2] = []
    for p in reversed(pts):
        while len(upper) >= 2 and turn(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return tuple(lower[:-1] + upper[:-1])


def is_convex(poly: tuple[Point2, ...]) -> bool:
    return len(convex_hull(poly)) == len(set(poly)) == len(poly)


def simple(poly: tuple[Point2, ...]) -> bool:
    """No two non-adjacent edges intersect (and the area is not zero)."""
    n = len(poly)
    if n < 3 or abs(area(poly)) < 1e-18:
        return False

    def inter(p1: Point2, p2: Point2, p3: Point2, p4: Point2) -> bool:
        def o(a: Point2, b: Point2, c: Point2) -> float:
            return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

        d1, d2, d3, d4 = o(p3, p4, p1), o(p3, p4, p2), o(p1, p2, p3), o(p1, p2, p4)
        return (d1 > 0) != (d2 > 0) and (d3 > 0) != (d4 > 0)

    for i in range(n):
        for j in range(i + 1, n):
            if abs(i - j) <= 1 or (i == 0 and j == n - 1):
                continue
            if inter(poly[i], poly[(i + 1) % n], poly[j], poly[(j + 1) % n]):
                return False
    return True


def in_polygon(poly: tuple[Point2, ...], x: float, y: float) -> bool:
    inside = False
    n = len(poly)
    for i in range(n):
        (x1, y1), (x2, y2) = poly[i], poly[(i + 1) % n]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def _seg_dist(p: Point2, a: Point2, b: Point2) -> float:
    ax, ay = b[0] - a[0], b[1] - a[1]
    t = max(0.0, min(1.0, ((p[0] - a[0]) * ax + (p[1] - a[1]) * ay) / (ax * ax + ay * ay or 1)))
    return math.hypot(p[0] - a[0] - t * ax, p[1] - a[1] - t * ay)


def triangulate(poly: tuple[Point2, ...]) -> list[tuple[int, int, int]]:
    """Ear clipping of a simple polygon (counter-clockwise result indices)."""
    idx = list(range(len(poly)))
    if area(poly) < 0:
        idx.reverse()
    tris: list[tuple[int, int, int]] = []
    guard = 0
    while len(idx) > 3 and guard < 10_000:
        guard += 1
        for k in range(len(idx)):
            i, j, m = idx[k - 1], idx[k], idx[(k + 1) % len(idx)]
            a, b, c = poly[i], poly[j], poly[m]
            if (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]) <= 0:
                continue
            if any(q not in (i, j, m) and in_polygon((a, b, c), *poly[q]) for q in idx):
                continue
            tris.append((i, j, m))
            idx.pop(k)
            break
        else:
            break  # degenerate: stop rather than loop
    if len(idx) == 3:
        tris.append((idx[0], idx[1], idx[2]))
    return tris


# ---- local geometry -----------------------------------------------------------------------


def half_extents(s: Shape) -> Vec:
    d = s.d
    if s.kind in ("box", "hollow_box"):
        return (d["x"] / 2, d["y"] / 2, d["z"] / 2)
    if s.kind == "sphere":
        return (d["radius"], d["radius"], d["radius"])
    if s.kind in ("cylinder", "cone"):
        r = max(d["radius"], d.get("top_radius", 0.0))
        return (r, r, d["height"] / 2)
    xs = [abs(p[0]) for p in s.polygon]
    ys = [abs(p[1]) for p in s.polygon]
    return (max(xs), max(ys), d["height"] / 2)


def volume(s: Shape) -> float:
    d = s.d
    if s.kind == "box":
        return d["x"] * d["y"] * d["z"]
    if s.kind == "hollow_box":
        w = d["wall"]
        return d["x"] * d["y"] * d["z"] - (d["x"] - 2 * w) * (d["y"] - 2 * w) * (d["z"] - 2 * w)
    if s.kind == "cylinder":
        return math.pi * d["radius"] ** 2 * d["height"]
    if s.kind == "sphere":
        return 4 / 3 * math.pi * d["radius"] ** 3
    if s.kind == "cone":
        r, t = d["radius"], d.get("top_radius", 0.0)
        return math.pi * d["height"] / 3 * (r * r + r * t + t * t)
    return abs(area(s.polygon)) * d["height"]


def local_support(s: Shape, v: Vec) -> Vec:
    d = s.d
    if s.kind in ("box", "hollow_box"):
        return (
            math.copysign(d["x"] / 2, v[0]),
            math.copysign(d["y"] / 2, v[1]),
            math.copysign(d["z"] / 2, v[2]),
        )
    if s.kind == "sphere":
        n = tf.norm(v)
        return tf.scale(v, d["radius"] / n) if n > 0 else (d["radius"], 0.0, 0.0)
    h = d["height"] / 2
    if s.kind in ("cylinder", "cone"):
        rxy = math.hypot(v[0], v[1])
        ux, uy = (v[0] / rxy, v[1] / rxy) if rxy > 0 else (1.0, 0.0)
        if s.kind == "cylinder":
            r = d["radius"]
            return (ux * r, uy * r, math.copysign(h, v[2]))
        rb, rt = d["radius"], d.get("top_radius", 0.0)
        bottom = (ux * rb, uy * rb, -h)
        top = (ux * rt, uy * rt, h)
        return top if tf.dot(top, v) > tf.dot(bottom, v) else bottom
    best = max(s.hull, key=lambda p: p[0] * v[0] + p[1] * v[1])
    return (best[0], best[1], math.copysign(h, v[2]))


def support(s: Shape, v: Vec) -> Vec:
    """World point of ``s`` farthest along the world direction ``v``."""
    return tf.apply(s.T, local_support(s, tf.mat_vec(tf.transpose(s.T[0]), v)))


def aabb(s: Shape) -> tuple[Vec, Vec]:
    """Exact world-aligned bounding box (of the convex hull of the shape)."""
    lo = tuple(support(s, ax)[i] for i, ax in enumerate(((-1.0, 0, 0), (0, -1.0, 0), (0, 0, -1.0))))
    hi = tuple(support(s, ax)[i] for i, ax in enumerate(((1.0, 0, 0), (0, 1.0, 0), (0, 0, 1.0))))
    return lo, hi  # type: ignore[return-value]


def local_contains(s: Shape, p: Vec, margin: float = 0.0) -> bool:
    """``p`` (local) lies inside the solid, at least ``margin`` from its boundary along the
    coordinate checks used (exact for boxes, spheres, cylinders and prisms; for a cone the
    margin is applied to radius and height separately, which is conservative)."""
    d = s.d
    x, y, z = p
    if s.kind in ("box", "hollow_box"):
        hx, hy, hz = d["x"] / 2 - margin, d["y"] / 2 - margin, d["z"] / 2 - margin
        inside = abs(x) < hx and abs(y) < hy and abs(z) < hz
        if not inside or s.kind == "box":
            return inside
        w = d["wall"]
        cx, cy, cz = d["x"] / 2 - w + margin, d["y"] / 2 - w + margin, d["z"] / 2 - w + margin
        return not (abs(x) < cx and abs(y) < cy and abs(z) < cz)  # in the wall, not the cavity
    if s.kind == "sphere":
        return tf.norm(p) < d["radius"] - margin
    h = d["height"] / 2 - margin
    if abs(z) >= h:
        return False
    rho = math.hypot(x, y)
    if s.kind == "cylinder":
        return rho < d["radius"] - margin
    if s.kind == "cone":
        f = (z + d["height"] / 2) / d["height"]
        r = d["radius"] + (d.get("top_radius", 0.0) - d["radius"]) * f
        return rho < r - margin
    if not in_polygon(s.polygon, x, y):
        return False
    n = len(s.polygon)
    return min(_seg_dist((x, y), s.polygon[i], s.polygon[(i + 1) % n]) for i in range(n)) > margin


def contains(s: Shape, p: Vec, margin: float = 0.0) -> bool:
    return local_contains(s, tf.apply(tf.inverse(s.T), p), margin)


def anchor(s: Shape, name: str) -> tuple[Vec, Vec]:
    if name.startswith("inner"):
        if s.kind != "hollow_box":
            raise ValueError(f"anchor {name} needs a hollow box")
        n = ANCHORS[name[5:]]
        w = s.d["wall"]
        he = (s.d["x"] / 2 - w, s.d["y"] / 2 - w, s.d["z"] / 2 - w)
        return (n[0] * he[0], n[1] * he[1], n[2] * he[2]), tf.scale(n, -1.0)
    return _outer_anchor(s, name)


def _outer_anchor(s: Shape, name: str) -> tuple[Vec, Vec]:
    """(local point, local outward normal) of a face anchor of the local bounding box."""
    n = ANCHORS[name]
    he = half_extents(s)
    return (n[0] * he[0], n[1] * he[1], n[2] * he[2]), n


def centre(s: Shape) -> Vec:
    return s.T[1]


# ---- meshes -------------------------------------------------------------------------------


def _box(hx: float, hy: float, hz: float, flip: bool = False) -> tuple[list[Vec], list[int]]:
    v = [(sx * hx, sy * hy, sz * hz) for sz in (-1, 1) for sy in (-1, 1) for sx in (-1, 1)]
    faces = [
        (0, 2, 3, 1),
        (4, 5, 7, 6),
        (0, 1, 5, 4),
        (2, 6, 7, 3),
        (0, 4, 6, 2),
        (1, 3, 7, 5),
    ]
    idx: list[int] = []
    for a, b, c, d in faces:
        tri = [a, b, c, a, c, d]
        idx += tri[::-1] if flip else tri
    return v, idx


def _ring(r: float, z: float, n: int) -> list[Vec]:
    return [
        (r * math.cos(2 * math.pi * k / n), r * math.sin(2 * math.pi * k / n), z) for k in range(n)
    ]


def _solid_of_rings(
    bottom: list[Vec], top: list[Vec], rb: float, rt: float, h: float
) -> tuple[list[Vec], list[int]]:
    n = len(bottom)
    v = [*bottom, *top, (0.0, 0.0, -h), (0.0, 0.0, h)]
    cb, ct = 2 * n, 2 * n + 1
    idx: list[int] = []
    for k in range(n):
        k2 = (k + 1) % n
        idx += [k, k2, n + k2, k, n + k2, n + k]  # side
        idx += [cb, k2, k]  # bottom cap (facing -z)
        if rt > 0:
            idx += [ct, n + k, n + k2]  # top cap
    return v, idx


def mesh(s: Shape, segments: int = 24) -> tuple[list[Vec], list[int]]:
    """Local-frame triangle mesh (positions, indices), counter-clockwise outward faces."""
    n = max(8, min(64, segments))
    d = s.d
    if s.kind == "box":
        return _box(d["x"] / 2, d["y"] / 2, d["z"] / 2)
    if s.kind == "hollow_box":
        w = d["wall"]
        ov, oi = _box(d["x"] / 2, d["y"] / 2, d["z"] / 2)
        iv, ii = _box(d["x"] / 2 - w, d["y"] / 2 - w, d["z"] / 2 - w, flip=True)
        return ov + iv, oi + [i + len(ov) for i in ii]
    if s.kind == "sphere":  # UV sphere with single pole vertices (closed, no degenerate faces)
        r, lat = d["radius"], max(4, n // 2)
        v: list[Vec] = [(0.0, 0.0, r)]
        for i in range(1, lat):
            th = math.pi * i / lat
            for k in range(n):
                ph = 2 * math.pi * k / n
                v.append(
                    (
                        r * math.sin(th) * math.cos(ph),
                        r * math.sin(th) * math.sin(ph),
                        r * math.cos(th),
                    )
                )
        v.append((0.0, 0.0, -r))
        south = len(v) - 1

        def at(i: int, k: int) -> int:  # ring i (1..lat-1), segment k
            return 1 + (i - 1) * n + k % n

        idx: list[int] = []
        for k in range(n):
            idx += [0, at(1, k), at(1, k + 1)]
            idx += [south, at(lat - 1, k + 1), at(lat - 1, k)]
        for i in range(1, lat - 1):
            for k in range(n):
                a, b, c, e = at(i, k), at(i, k + 1), at(i + 1, k), at(i + 1, k + 1)
                idx += [a, c, e, a, e, b]
        return v, idx
    h = d["height"] / 2
    if s.kind in ("cylinder", "cone"):
        rb = d["radius"]
        rt = rb if s.kind == "cylinder" else d.get("top_radius", 0.0)
        return _solid_of_rings(_ring(rb, -h, n), _ring(rt, h, n), rb, rt, h)
    poly = s.polygon if area(s.polygon) > 0 else tuple(reversed(s.polygon))
    m = len(poly)
    v = [(x, y, -h) for x, y in poly] + [(x, y, h) for x, y in poly]
    idx = []
    for a, b, c in triangulate(poly):
        idx += [m + a, m + b, m + c, c, b, a]
    for k in range(m):
        k2 = (k + 1) % m
        idx += [k, k2, m + k2, k, m + k2, m + k]
    return v, idx
