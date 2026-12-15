"""Constructive solid geometry on closed triangle solids: union, difference, intersection.

Method: binary space partitioning (the classic polygon-BSP algorithm popularised by csg.js,
after Naylor, Amanatides and Thibault, "Merging BSP trees yields polyhedral set operations",
1990). Each solid's polygons build a BSP tree; a solid's polygons are *clipped* by the other's
tree (pieces in the other solid's inside cells are removed, coplanar pieces are kept or removed
according to their orientation, which settles touching faces). The three operations are the
standard compositions of clip and inversion (see :func:`boolean`).

Robustness, in this module rather than left to chance:

* **tolerances are relative**: one length ``tol = REL_TOL × model size`` is used for plane
  classification, vertex welding and T-junction detection, so millimetre and kilometre models
  behave alike;
* **bounding-box culling**: a polygon whose box misses the other solid's box is outside it;
  it is kept or dropped without touching the tree (fewer splits, identical result);
* **disjoint inputs** short-circuit (union = both shells, intersection = empty, difference = A);
* **watertight output**: BSP splitting leaves T-junctions (a vertex of one face lying on an
  edge of its neighbour). The result is welded, zero-height slivers are dropped, every
  unmatched edge gets the vertices that lie on it inserted, and each convex polygon is
  triangulated (a fan from its centroid when it has collinear vertices, so no triangle is
  degenerate). The result is then validated (``solid.validate``): for closed, consistently
  oriented inputs the output is expected to be a closed, consistently oriented manifold, and the
  report states whether it is.

Limits: inputs must be closed solids (a BSP of an open surface has no inside); floating-point
geometry, no exact predicates; cost grows with the number of polygons the trees split
(``MAX_POLYGONS`` bounds it). Coplanar faces of curved tessellations from different sources may
produce slivers.
"""

from __future__ import annotations

import bisect
import math
from typing import Literal

from vector.geometry.solid import REL_TOL, Solid, Welder, compact, validate
from vector.geometry.transform import Vec

Op = Literal["union", "difference", "intersection"]
MAX_POLYGONS = 120_000  # polygons alive at any stage of one operation


class CSGError(ValueError):
    pass


class Poly:
    __slots__ = ("hi", "lo", "n", "v", "w")

    def __init__(self, v: list[Vec], n: Vec, w: float) -> None:
        self.v = v
        self.n = n
        self.w = w
        xs = [p[0] for p in v]
        ys = [p[1] for p in v]
        zs = [p[2] for p in v]
        self.lo = (min(xs), min(ys), min(zs))
        self.hi = (max(xs), max(ys), max(zs))

    def flipped(self) -> Poly:
        return Poly(self.v[::-1], (-self.n[0], -self.n[1], -self.n[2]), -self.w)


def _polys(s: Solid) -> list[Poly]:
    out: list[Poly] = []
    for ia, ib, ic in s.triangles:
        a, b, c = s.positions[ia], s.positions[ib], s.positions[ic]
        ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        ln = math.sqrt(nx * nx + ny * ny + nz * nz)
        if ln <= 0:
            continue
        n = (nx / ln, ny / ln, nz / ln)
        w = (
            n[0] * (a[0] + b[0] + c[0]) + n[1] * (a[1] + b[1] + c[1]) + n[2] * (a[2] + b[2] + c[2])
        ) / 3
        out.append(Poly([a, b, c], n, w))
    return out


# ---- splitting -------------------------------------------------------------------------------

COPLANAR, FRONT, BACK, SPANNING = 0, 1, 2, 3


def _split(p: Poly, n: Vec, w: float, eps: float, front: list[Poly], back: list[Poly]) -> None:
    """Split ``p`` by the plane (n, w): coplanar pieces go front or back by orientation."""
    ptype = 0
    types = []
    for v in p.v:
        t = n[0] * v[0] + n[1] * v[1] + n[2] * v[2] - w
        k = BACK if t < -eps else (FRONT if t > eps else COPLANAR)
        ptype |= k
        types.append(k)
    if ptype == COPLANAR:
        d = n[0] * p.n[0] + n[1] * p.n[1] + n[2] * p.n[2]
        (front if d > 0 else back).append(p)
    elif ptype == FRONT:
        front.append(p)
    elif ptype == BACK:
        back.append(p)
    else:
        f: list[Vec] = []
        b: list[Vec] = []
        m = len(p.v)
        for i in range(m):
            j = (i + 1) % m
            ti, tj = types[i], types[j]
            vi, vj = p.v[i], p.v[j]
            if ti != BACK:
                f.append(vi)
            if ti != FRONT:
                b.append(vi)
            if (ti | tj) == SPANNING:
                di = n[0] * vi[0] + n[1] * vi[1] + n[2] * vi[2]
                dj = n[0] * vj[0] + n[1] * vj[1] + n[2] * vj[2]
                t = (w - di) / (dj - di)
                x = (vi[0] + t * (vj[0] - vi[0]), vi[1] + t * (vj[1] - vi[1]),
                     vi[2] + t * (vj[2] - vi[2]))  # fmt: skip
                f.append(x)
                b.append(x)
        if len(f) >= 3:
            front.append(Poly(f, p.n, p.w))
        if len(b) >= 3:
            back.append(Poly(b, p.n, p.w))


# ---- BSP tree (arrays; iterative, so depth is not limited by the Python stack) ---------------


class Tree:
    def __init__(self, polys: list[Poly], eps: float) -> None:
        self.n: list[Vec] = []
        self.w: list[float] = []
        self.front: list[int] = []
        self.back: list[int] = []
        self.eps = eps
        if not polys:
            return
        stack: list[tuple[int, list[Poly]]] = [(self._node(polys), polys)]
        while stack:
            node, ps = stack.pop()
            n, w = self.n[node], self.w[node]
            fl: list[Poly] = []
            bl: list[Poly] = []
            for p in ps:
                _split(p, n, w, eps, fl, bl)
            # coplanar polygons (either orientation) belong to this node: drop them
            fl = [p for p in fl if not self._on(p, n, w)]
            bl = [p for p in bl if not self._on(p, n, w)]
            if len(self.n) > MAX_POLYGONS:
                raise CSGError("the BSP tree grew beyond its limit")
            if fl:
                child = self._node(fl)
                self.front[node] = child
                stack.append((child, fl))
            if bl:
                child = self._node(bl)
                self.back[node] = child
                stack.append((child, bl))

    def _on(self, p: Poly, n: Vec, w: float) -> bool:
        e = self.eps
        return all(abs(n[0] * v[0] + n[1] * v[1] + n[2] * v[2] - w) <= e for v in p.v)

    def _node(self, ps: list[Poly]) -> int:
        """A new node whose plane is chosen among a few candidates (fewest splits)."""
        best = ps[0]
        if len(ps) > 8:
            step = max(1, len(ps) // 5)
            cands = ps[::step][:5]
            sample = ps[:: max(1, len(ps) // 150)]
            best_cost = math.inf
            e = self.eps
            for c in cands:
                spans = 0
                bal = 0
                for p in sample:
                    k = 0
                    for v in p.v:
                        t = c.n[0] * v[0] + c.n[1] * v[1] + c.n[2] * v[2] - c.w
                        k |= BACK if t < -e else (FRONT if t > e else COPLANAR)
                    if k == SPANNING:
                        spans += 1
                    elif k == FRONT:
                        bal += 1
                    elif k == BACK:
                        bal -= 1
                cost = 4 * spans + abs(bal)
                if cost < best_cost:
                    best, best_cost = c, cost
        self.n.append(best.n)
        self.w.append(best.w)
        self.front.append(-1)
        self.back.append(-1)
        return len(self.n) - 1

    def clip(self, polys: list[Poly], *, inverted: bool) -> list[Poly]:
        """Remove the parts of ``polys`` inside this tree's solid (or, ``inverted``, inside its
        complement). Coplanar pieces facing the same way as the face count as outside."""
        if not self.n:
            return list(polys)
        out: list[Poly] = []
        eps = self.eps
        stack: list[tuple[int, list[Poly]]] = [(0, polys)]
        total = 0
        while stack:
            node, ps = stack.pop()
            n, w = self.n[node], self.w[node]
            fchild, bchild = self.front[node], self.back[node]
            if inverted:
                n, w = (-n[0], -n[1], -n[2]), -w
                fchild, bchild = bchild, fchild
            fl: list[Poly] = []
            bl: list[Poly] = []
            for p in ps:
                _split(p, n, w, eps, fl, bl)
            total += len(fl) + len(bl)
            if total > 40 * MAX_POLYGONS:
                raise CSGError("the boolean operation split too many polygons")
            if fchild >= 0:
                stack.append((fchild, fl))
            else:
                out.extend(fl)
            if bchild >= 0:
                stack.append((bchild, bl))
        if len(out) > MAX_POLYGONS:
            raise CSGError(f"the result has more than {MAX_POLYGONS} polygons")
        return out


def _overlaps(p: Poly, lo: Vec, hi: Vec) -> bool:
    return not (
        p.hi[0] < lo[0] or p.lo[0] > hi[0] or p.hi[1] < lo[1] or p.lo[1] > hi[1]
        or p.hi[2] < lo[2] or p.lo[2] > hi[2]
    )  # fmt: skip


def _clip(polys: list[Poly], tree: Tree, box: tuple[Vec, Vec], *, inverted: bool) -> list[Poly]:
    """Clip with bounding-box culling: far polygons are outside the tree's solid."""
    lo, hi = box
    near = [p for p in polys if _overlaps(p, lo, hi)]
    far = [p for p in polys if not _overlaps(p, lo, hi)] if not inverted else []
    return far + tree.clip(near, inverted=inverted)


def _flip(ps: list[Poly]) -> list[Poly]:
    return [p.flipped() for p in ps]


def _grow(box: tuple[Vec, Vec], e: float) -> tuple[Vec, Vec]:
    lo, hi = box
    return (lo[0] - e, lo[1] - e, lo[2] - e), (hi[0] + e, hi[1] + e, hi[2] + e)


# ---- reassembly into a closed triangle solid ---------------------------------------------------


def _height(a: Vec, b: Vec, c: Vec) -> float:
    """Distance of ``b`` from the line through ``a`` and ``c``."""
    ux, uy, uz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    vx, vy, vz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    cx, cy, cz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
    ln = math.sqrt(ux * ux + uy * uy + uz * uz)
    if ln == 0:
        return math.sqrt(vx * vx + vy * vy + vz * vz)
    return math.sqrt(cx * cx + cy * cy + cz * cz) / ln


def _thin(pts: list[Vec], ring: list[int], tol: float) -> bool:
    """The polygon has (numerically) no area: every vertex is within ``tol`` of the line
    through its two farthest-apart vertices."""
    a = pts[ring[0]]
    far = max(ring, key=lambda i: sum((pts[i][k] - a[k]) ** 2 for k in range(3)))
    b = pts[far]
    if far == ring[0]:
        return True
    return all(_height(a, pts[i], b) <= tol for i in ring)


def _fix_t_junctions(pts: list[Vec], rings: list[list[int]], tol: float) -> int:
    """Insert into every unmatched edge the vertices that lie on it. Returns insertions."""
    directed: set[tuple[int, int]] = set()
    for r in rings:
        for i in range(len(r)):
            directed.add((r[i], r[(i + 1) % len(r)]))
    open_edges = [(a, b) for a, b in directed if (b, a) not in directed]
    if not open_edges:
        return 0
    cand = sorted({v for e in open_edges for v in e}, key=lambda i: pts[i][0])
    xs = [pts[i][0] for i in cand]
    open_set = set(open_edges)
    inserted = 0
    for r in rings:
        k = 0
        while k < len(r):
            a, b = r[k], r[(k + 1) % len(r)]
            if (a, b) not in open_set:
                k += 1
                continue
            pa, pb = pts[a], pts[b]
            lo_x, hi_x = min(pa[0], pb[0]) - tol, max(pa[0], pb[0]) + tol
            dx, dy, dz = pb[0] - pa[0], pb[1] - pa[1], pb[2] - pa[2]
            l2 = dx * dx + dy * dy + dz * dz
            hits: list[tuple[float, int]] = []
            for j in range(bisect.bisect_left(xs, lo_x), bisect.bisect_right(xs, hi_x)):
                v = cand[j]
                if v in (a, b):
                    continue
                p = pts[v]
                t = ((p[0] - pa[0]) * dx + (p[1] - pa[1]) * dy + (p[2] - pa[2]) * dz) / l2
                if t <= 1e-12 or t >= 1 - 1e-12:
                    continue
                qx, qy, qz = pa[0] + t * dx - p[0], pa[1] + t * dy - p[1], pa[2] + t * dz - p[2]
                if qx * qx + qy * qy + qz * qz <= tol * tol:
                    hits.append((t, v))
            if hits:
                hits.sort()
                r[k + 1 : k + 1] = [v for _, v in hits]
                inserted += len(hits)
                k += len(hits) + 1
            else:
                k += 1
    return inserted


def _triangulate(pts: list[Vec], ring: list[int], tol: float) -> list[tuple[int, int, int]]:
    """Triangles of a convex polygon; a centroid fan when it has collinear vertices."""
    m = len(ring)
    if m == 3:
        return [(ring[0], ring[1], ring[2])]
    collinear = any(
        _height(pts[ring[i - 1]], pts[ring[i]], pts[ring[(i + 1) % m]]) <= tol for i in range(m)
    )
    if not collinear:
        return [(ring[0], ring[i], ring[i + 1]) for i in range(1, m - 1)]
    c = (
        sum(pts[i][0] for i in ring) / m,
        sum(pts[i][1] for i in ring) / m,
        sum(pts[i][2] for i in ring) / m,
    )
    pts.append(c)
    ci = len(pts) - 1
    return [(ci, ring[i], ring[(i + 1) % m]) for i in range(m)]


def assemble(polys: list[Poly], tol: float) -> Solid:
    """Weld, remove slivers, repair T-junctions and triangulate polygons into a solid."""
    welder = Welder(tol)
    rings: list[list[int]] = []
    for p in polys:
        r: list[int] = []
        for v in p.v:
            i = welder.add(v)
            if not r or r[-1] != i:
                r.append(i)
        while len(r) > 1 and r[0] == r[-1]:
            r.pop()
        if len(r) >= 3:
            rings.append(r)
    pts = welder.points
    rings = [r for r in rings if not _thin(pts, r, tol)]
    for _ in range(6):
        if not _fix_t_junctions(pts, rings, tol):
            break
    tris: list[tuple[int, int, int]] = []
    for r in rings:
        tris += _triangulate(pts, r, tol)
    return compact(Solid(list(pts), tris))


# ---- operations --------------------------------------------------------------------------------


def _disjoint(a: tuple[Vec, Vec], b: tuple[Vec, Vec]) -> bool:
    return any(a[1][k] < b[0][k] or b[1][k] < a[0][k] for k in range(3))


def boolean(a: Solid, b: Solid, op: Op) -> Solid:
    """``a ∪ b``, ``a − b`` or ``a ∩ b`` of two closed solids (see the module docstring)."""
    if op not in ("union", "difference", "intersection"):
        raise CSGError(f"unknown boolean operation {op!r}")
    if not a.triangles or not b.triangles:
        if op == "union":
            return a.merged(b)
        return a.copy() if op == "difference" else Solid()
    scale = max(a.scale(), b.scale())
    tol = REL_TOL * scale
    box_a, box_b = _grow(a.bbox(), tol), _grow(b.bbox(), tol)
    if _disjoint(box_a, box_b):
        if op == "union":
            return a.merged(b)
        return a.copy() if op == "difference" else Solid()
    pa, pb = _polys(a), _polys(b)
    if len(pa) + len(pb) > MAX_POLYGONS:
        raise CSGError(f"inputs have more than {MAX_POLYGONS} polygons together")
    ta, tb = Tree(pa, tol), Tree(pb, tol)
    if op == "union":
        a1 = _clip(pa, tb, box_b, inverted=False)
        b1 = _clip(pb, ta, box_a, inverted=False)
        b2 = _flip(_clip(_flip(b1), ta, box_a, inverted=False))
        out = a1 + b2
    elif op == "difference":
        a1 = _clip(_flip(pa), tb, box_b, inverted=False)
        b1 = _clip(pb, ta, box_a, inverted=True)
        b2 = _flip(_clip(_flip(b1), ta, box_a, inverted=True))
        out = _flip(a1) + _flip(b2)
    else:
        b1 = _clip(pb, ta, box_a, inverted=True)
        a1 = _clip(_flip(pa), tb, box_b, inverted=True)
        b2 = _clip(_flip(b1), ta, box_a, inverted=True)
        out = _flip(a1) + _flip(b2)
    return assemble(out, tol)


def union_all(solids: list[Solid]) -> Solid:
    """Union of many solids; bounding-box-disjoint groups are concatenated without a BSP."""
    acc = Solid()
    for s in solids:
        acc = boolean(acc, s, "union") if acc.triangles else s.copy()
    return acc


def checked(a: Solid, b: Solid, op: Op) -> tuple[Solid, dict[str, object]]:
    """The result and its validation report."""
    r = boolean(a, b, op)
    return r, validate(r)


__all__ = ["CSGError", "Op", "assemble", "boolean", "checked", "union_all"]
