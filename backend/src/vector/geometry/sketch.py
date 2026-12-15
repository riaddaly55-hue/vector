"""2D sketch profiles and the solid operations built on them: extrude (with holes) and revolve.

A **loop** is a closed chain of segments, each a straight line or a circular arc (end point,
centre, direction), starting and ending at the same point. Validation checks the chain closes,
every arc's start and end lie on its circle, arcs sweep less than a full turn, and that the
tessellated loop is simple (no self-intersection) with non-zero area. Convenience loops:
rectangles (optionally with corner fillets), circles, slots (stadiums) and polygons.

A **region** is one outer loop and any number of holes: holes must lie inside the outer loop
and must not touch or overlap each other. Orientation is normalised (outer counter-clockwise,
holes clockwise). Each loop keeps its *exact* area (from the line and arc geometry: the shoelace
term of each chord plus the circular-segment area of each arc), so tessellation error can be
stated rather than hidden.

Arcs are tessellated with ``segments`` chords per full turn (vertices on the arc, so the
tessellated area is slightly smaller than the exact area). Caps are triangulated by ear
clipping after joining each hole to the outer boundary through a mutually visible bridge.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field

from vector.geometry.solid import Solid, Tri
from vector.geometry.transform import Vec

Point = tuple[float, float]
MAX_LOOP_POINTS = 4096
MAX_HOLES = 400


class SketchError(ValueError):
    pass


# ---- segments and loops ----------------------------------------------------------------------


@dataclass(frozen=True)
class Line:
    to: Point


@dataclass(frozen=True)
class Arc:
    to: Point
    centre: Point
    ccw: bool = True


Segment = Line | Arc


def _arc_sweep(start: Point, a: Arc) -> tuple[float, float, float]:
    """(radius, start angle, signed sweep) of an arc from ``start``."""
    cx, cy = a.centre
    r0 = math.hypot(start[0] - cx, start[1] - cy)
    t0 = math.atan2(start[1] - cy, start[0] - cx)
    t1 = math.atan2(a.to[1] - cy, a.to[0] - cx)
    sw = t1 - t0
    if a.ccw:
        while sw <= 0:
            sw += 2 * math.pi
    else:
        while sw >= 0:
            sw -= 2 * math.pi
    return r0, t0, sw


@dataclass
class Loop:
    """A closed loop: ``start`` then segments; the last segment ends at ``start``."""

    start: Point
    segments: list[Segment] = field(default_factory=list)

    def check(self, tol: float) -> list[str]:
        problems: list[str] = []
        if not self.segments:
            return ["a loop needs at least one segment"]
        cur = self.start
        for i, s in enumerate(self.segments):
            if math.dist(cur, s.to) <= tol and isinstance(s, Line):
                problems.append(f"segment {i} has zero length")
            if isinstance(s, Arc):
                r0 = math.dist(cur, s.centre)
                r1 = math.dist(s.to, s.centre)
                if r0 <= tol:
                    problems.append(f"arc {i} has zero radius")
                elif abs(r0 - r1) > max(tol, 1e-9 * r0):
                    problems.append(
                        f"arc {i}: start and end are not on one circle (radii {r0:.6g}, {r1:.6g})"
                    )
                elif math.dist(cur, s.to) <= tol:
                    problems.append(f"arc {i} is a full circle: split it into two arcs")
            cur = s.to
        if math.dist(cur, self.start) > tol:
            problems.append(
                f"the loop is not closed: it ends {math.dist(cur, self.start):.6g} from its start"
            )
        return problems

    def exact_area(self) -> float:
        """Signed area of the exact (line + arc) region (positive counter-clockwise)."""
        s = 0.0
        cur = self.start
        for seg in self.segments:
            s += (cur[0] * seg.to[1] - seg.to[0] * cur[1]) / 2
            if isinstance(seg, Arc):
                r, _t0, sw = _arc_sweep(cur, seg)
                s += r * r / 2 * (sw - math.sin(sw))  # circular segment, signed by direction
            cur = seg.to
        return s

    def points(self, segments: int) -> list[Point]:
        """Tessellation: vertices on the loop, ``segments`` chords per full turn of an arc."""
        out: list[Point] = [self.start]
        cur = self.start
        for seg in self.segments:
            if isinstance(seg, Arc):
                r, t0, sw = _arc_sweep(cur, seg)
                n = max(1, math.ceil(abs(sw) / (2 * math.pi) * segments - 1e-9))
                cx, cy = seg.centre
                for k in range(1, n):
                    t = t0 + sw * k / n
                    out.append((cx + r * math.cos(t), cy + r * math.sin(t)))
            out.append(seg.to)
            cur = seg.to
        out.pop()  # the closing point repeats the start
        if len(out) > MAX_LOOP_POINTS:
            raise SketchError(f"a loop tessellates to more than {MAX_LOOP_POINTS} points")
        return out

    def transformed(self, dx: float, dy: float, angle: float = 0.0) -> Loop:
        c, s = math.cos(angle), math.sin(angle)

        def f(p: Point) -> Point:
            return (c * p[0] - s * p[1] + dx, s * p[0] + c * p[1] + dy)

        segs: list[Segment] = [
            Arc(f(x.to), f(x.centre), x.ccw) if isinstance(x, Arc) else Line(f(x.to))
            for x in self.segments
        ]
        return Loop(f(self.start), segs)


def polygon(points: Sequence[Point]) -> Loop:
    pts = [(float(x), float(y)) for x, y in points]
    if len(pts) < 3:
        raise SketchError("a polygon needs at least 3 points")
    segs: list[Segment] = [Line(p) for p in pts[1:]]
    return Loop(pts[0], [*segs, Line(pts[0])])


def rectangle(w: float, h: float, fillet: float = 0.0, centre: Point = (0.0, 0.0)) -> Loop:
    """Axis-aligned rectangle centred at ``centre``; ``fillet`` rounds the four corners."""
    if w <= 0 or h <= 0:
        raise SketchError("a rectangle needs a positive width and height")
    if fillet < 0 or fillet > min(w, h) / 2 + 1e-15:
        raise SketchError("the fillet radius must be between 0 and half the shorter side")
    x, y = w / 2, h / 2
    cx, cy = centre
    if fillet == 0:
        return polygon([(cx - x, cy - y), (cx + x, cy - y), (cx + x, cy + y), (cx - x, cy + y)])
    r = fillet
    segs: list[Segment] = []
    start = (cx - x + r, cy - y)
    corners = [
        ((cx + x - r, cy - y), (cx + x, cy - y + r), (cx + x - r, cy - y + r)),
        ((cx + x, cy + y - r), (cx + x - r, cy + y), (cx + x - r, cy + y - r)),
        ((cx - x + r, cy + y), (cx - x, cy + y - r), (cx - x + r, cy + y - r)),
        ((cx - x, cy - y + r), (cx - x + r, cy - y), (cx - x + r, cy - y + r)),
    ]
    cur = start
    for line_end, arc_end, centre_ in corners:
        if math.dist(cur, line_end) > 1e-12 * max(w, h):
            segs.append(Line(line_end))
        segs.append(Arc(arc_end, centre_, True))
        cur = arc_end
    return Loop(start, segs)


def circle(r: float, centre: Point = (0.0, 0.0)) -> Loop:
    if r <= 0:
        raise SketchError("a circle needs a positive radius")
    cx, cy = centre
    return Loop(
        (cx + r, cy),
        [Arc((cx - r, cy), centre, True), Arc((cx + r, cy), centre, True)],
    )


def slot(length: float, width: float, centre: Point = (0.0, 0.0), angle: float = 0.0) -> Loop:
    """A stadium: ``length`` between the two arc centres, ``width`` across (angle in radians)."""
    if length <= 0 or width <= 0:
        raise SketchError("a slot needs a positive length and width")
    r, a = width / 2, length / 2
    loop = Loop(
        (-a, -r),
        [Line((a, -r)), Arc((a, r), (a, 0.0), True), Line((-a, r)), Arc((-a, -r), (-a, 0.0), True)],
    )
    return loop.transformed(centre[0], centre[1], angle)


# ---- 2D polygon helpers ----------------------------------------------------------------------


def signed_area(pts: Sequence[Point]) -> float:
    s = 0.0
    n = len(pts)
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return s / 2


def _orient(o: Point, a: Point, b: Point) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _cross_segments(p1: Point, p2: Point, q1: Point, q2: Point, eps: float) -> bool:
    """Proper or touching intersection of two segments (shared endpoints excluded by caller)."""
    d1, d2 = _orient(q1, q2, p1), _orient(q1, q2, p2)
    d3, d4 = _orient(p1, p2, q1), _orient(p1, p2, q2)
    if ((d1 > eps and d2 < -eps) or (d1 < -eps and d2 > eps)) and (
        (d3 > eps and d4 < -eps) or (d3 < -eps and d4 > eps)
    ):
        return True

    def on(a: Point, b: Point, p: Point, d: float) -> bool:
        return (
            abs(d) <= eps
            and min(a[0], b[0]) - 1e-15 <= p[0] <= max(a[0], b[0]) + 1e-15
            and min(a[1], b[1]) - 1e-15 <= p[1] <= max(a[1], b[1]) + 1e-15
        )

    return on(q1, q2, p1, d1) or on(q1, q2, p2, d2) or on(p1, p2, q1, d3) or on(p1, p2, q2, d4)


def _edges_cross(a: Sequence[Point], b: Sequence[Point] | None, eps: float) -> bool:
    """Any crossing among the edges of ring ``a`` (``b`` None) or between rings ``a`` and ``b``
    (bounding-box pruned, sorted sweep on x)."""

    def edges(r: Sequence[Point], tag: int) -> list[tuple[float, float, int, int]]:
        n = len(r)
        return [
            (min(r[i][0], r[(i + 1) % n][0]), max(r[i][0], r[(i + 1) % n][0]), tag, i)
            for i in range(n)
        ]

    rings = [a] if b is None else [a, b]
    es = sorted(edges(a, 0) + (edges(b, 1) if b is not None else []))
    active: list[tuple[float, float, int, int]] = []
    for e in es:
        active = [x for x in active if x[1] >= e[0] - 1e-15]
        r1 = rings[e[2]]
        n1 = len(r1)
        p1, p2 = r1[e[3]], r1[(e[3] + 1) % n1]
        for x in active:
            if b is not None and x[2] == e[2]:
                continue
            r2 = rings[x[2]]
            n2 = len(r2)
            if b is None:
                i, j = e[3], x[3]
                if abs(i - j) == 1 or abs(i - j) == n1 - 1:
                    continue  # adjacent edges share a vertex
            q1, q2 = r2[x[3]], r2[(x[3] + 1) % n2]
            if _cross_segments(p1, p2, q1, q2, eps):
                return True
        active.append(e)
    return False


def point_in(pts: Sequence[Point], x: float, y: float) -> bool:
    inside = False
    n = len(pts)
    for i in range(n):
        (x1, y1), (x2, y2) = pts[i], pts[(i + 1) % n]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


# ---- regions -----------------------------------------------------------------------------------


@dataclass
class Region:
    outer: Loop
    holes: list[Loop] = field(default_factory=list)

    def scale(self) -> float:
        pts = self.outer.points(16)
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return max(max(xs) - min(xs), max(ys) - min(ys), 1e-300)

    def exact_area(self) -> float:
        return abs(self.outer.exact_area()) - sum(abs(h.exact_area()) for h in self.holes)

    def rings(self, segments: int) -> list[list[Point]]:
        """Validated tessellation: outer counter-clockwise, holes clockwise."""
        problems = self.check(segments)
        if problems:
            raise SketchError("; ".join(problems[:8]))
        return self._rings(segments)

    def _rings(self, segments: int) -> list[list[Point]]:
        out = []
        for i, lp in enumerate([self.outer, *self.holes]):
            pts = lp.points(segments)
            a = signed_area(pts)
            if (i == 0) != (a > 0):
                pts.reverse()
            out.append(pts)
        return out

    def check(self, segments: int = 32) -> list[str]:
        if len(self.holes) > MAX_HOLES:
            return [f"more than {MAX_HOLES} holes"]
        tol = 1e-9 * self.scale()
        problems: list[str] = []
        for i, lp in enumerate([self.outer, *self.holes]):
            name = "outer loop" if i == 0 else f"hole {i - 1}"
            problems += [f"{name}: {p}" for p in lp.check(tol)]
        if problems:
            return problems
        rings = self._rings(segments)
        eps = tol * tol
        for i, r in enumerate(rings):
            name = "outer loop" if i == 0 else f"hole {i - 1}"
            if len(r) < 3 or abs(signed_area(r)) <= tol * self.scale():
                problems.append(f"{name} has no area")
            elif _edges_cross(r, None, eps):
                problems.append(f"{name} intersects itself")
        if problems:
            return problems
        outer = rings[0]
        for i, h in enumerate(rings[1:]):
            if not all(point_in(outer, *p) for p in h) or _edges_cross(outer, h, eps):
                problems.append(f"hole {i} is not strictly inside the outer loop")
        boxes = [
            (min(p[0] for p in h), max(p[0] for p in h), min(p[1] for p in h), max(p[1] for p in h))
            for h in rings[1:]
        ]
        for i in range(len(boxes)):
            for j in range(i):
                bi, bj = boxes[i], boxes[j]
                if bi[1] < bj[0] or bj[1] < bi[0] or bi[3] < bj[2] or bj[3] < bi[2]:
                    continue
                hi, hj = rings[i + 1], rings[j + 1]
                if _edges_cross(hi, hj, eps) or point_in(hj, *hi[0]) or point_in(hi, *hj[0]):
                    problems.append(f"holes {j} and {i} overlap or touch")
        return problems


# ---- triangulation -----------------------------------------------------------------------------


def _bridge(merged: list[int], hole: list[int], pts: list[Point]) -> list[int]:
    """Join ``hole`` (clockwise) into ``merged`` (counter-clockwise) via a visible pair."""
    h = max(range(len(hole)), key=lambda k: (pts[hole[k]][0], -pts[hole[k]][1]))
    hp = pts[hole[h]]
    order = sorted(
        range(len(merged)),
        key=lambda k: (pts[merged[k]][0] - hp[0]) ** 2 + (pts[merged[k]][1] - hp[1]) ** 2,
    )
    n = len(merged)
    nh = len(hole)
    for k in order:
        op = pts[merged[k]]
        if op == hp:
            continue
        blocked = False
        for m in range(n):
            q1, q2 = pts[merged[m]], pts[merged[(m + 1) % n]]
            if op in (q1, q2):
                continue
            if _cross_segments(hp, op, q1, q2, 0.0):
                blocked = True
                break
        if not blocked:
            for m in range(nh):
                q1, q2 = pts[hole[m]], pts[hole[(m + 1) % nh]]
                if hp in (q1, q2):
                    continue
                if _cross_segments(hp, op, q1, q2, 0.0):
                    blocked = True
                    break
        if blocked:
            continue
        # the bridge must leave the outer vertex into the polygon's interior (its wedge)
        a, b, c = pts[merged[k - 1]], op, pts[merged[(k + 1) % n]]
        convex = _orient(a, b, c) > 0
        l1, l2 = _orient(a, b, hp) > 0, _orient(b, c, hp) > 0
        if (convex and not (l1 and l2)) or (not convex and not (l1 or l2)):
            continue
        hole_seq = hole[h:] + hole[:h] + [hole[h]]
        return merged[: k + 1] + hole_seq + [merged[k]] + merged[k + 1 :]
    raise SketchError("cannot connect a hole to the outer boundary")


def _ear_clip(ring: list[int], pts: list[Point]) -> list[Tri]:
    """Ear clipping of one counter-clockwise ring (doubly linked; only reflex vertices can
    block an ear)."""
    n = len(ring)
    if n < 3:
        return []
    prev = [(i - 1) % n for i in range(n)]
    nxt = [(i + 1) % n for i in range(n)]
    alive = n

    def P(i: int) -> Point:
        return pts[ring[i]]

    def reflex(i: int) -> bool:
        return _orient(P(prev[i]), P(i), P(nxt[i])) <= 0

    refl = {i for i in range(n) if reflex(i)}
    tris: list[Tri] = []
    i = 0
    stall = 0
    while alive > 3:
        a, c = prev[i], nxt[i]
        is_ear = i not in refl
        if is_ear:
            pa, pb, pc = P(a), P(i), P(c)
            for r in refl:
                if r in (a, i, c):
                    continue
                q = P(r)
                if q in (pa, pb, pc):
                    continue
                if _orient(pa, pb, q) >= 0 and _orient(pb, pc, q) >= 0 and _orient(pc, pa, q) >= 0:
                    is_ear = False
                    break
        if is_ear:
            tris.append((ring[a], ring[i], ring[c]))
            nxt[a], prev[c] = c, a
            alive -= 1
            refl.discard(i)
            for v in (a, c):
                if reflex(v):
                    refl.add(v)
                else:
                    refl.discard(v)
            i = c
            stall = 0
        else:
            i = nxt[i]
            stall += 1
            if stall > alive:
                # only degenerate (collinear) corners left: clip one of zero area to progress
                for _ in range(alive):
                    if abs(_orient(P(prev[i]), P(i), P(nxt[i]))) <= 0:
                        break
                    i = nxt[i]
                else:
                    raise SketchError("triangulation failed (self-intersecting profile?)")
                a, c = prev[i], nxt[i]
                nxt[a], prev[c] = c, a
                alive -= 1
                refl.discard(i)
                for v in (a, c):
                    if reflex(v):
                        refl.add(v)
                    else:
                        refl.discard(v)
                i = c
                stall = 0
    a = i
    tris.append((ring[prev[a]], ring[a], ring[nxt[a]]))
    return tris


def triangulate(rings: list[list[Point]]) -> tuple[list[Point], list[Tri]]:
    """Points (all rings concatenated) and counter-clockwise triangles covering the region."""
    pts: list[Point] = []
    idx: list[list[int]] = []
    for r in rings:
        idx.append(list(range(len(pts), len(pts) + len(r))))
        pts += r
    merged = idx[0]
    for hole in sorted(idx[1:], key=lambda h: -max(pts[i][0] for i in h)):
        merged = _bridge(merged, hole, pts)
    return pts, _ear_clip(merged, pts)


# ---- solids ------------------------------------------------------------------------------------


def extrude(region: Region, height: float, *, segments: int = 32, z0: float = 0.0) -> Solid:
    """Prism of the region from ``z0`` to ``z0 + height`` (holes go through)."""
    if not height > 0:
        raise SketchError("the extrusion height must be positive")
    rings = region.rings(segments)
    pts, tris = triangulate(rings)
    m = len(pts)
    pos: list[Vec] = [(x, y, z0) for x, y in pts] + [(x, y, z0 + height) for x, y in pts]
    out: list[Tri] = []
    for a, b, c in tris:
        out += [(m + a, m + b, m + c), (c, b, a)]
    start = 0
    for r in rings:
        k = len(r)
        for i in range(k):
            a, b = start + i, start + (i + 1) % k
            out += [(a, b, m + b), (a, m + b, m + a)]
        start += k
    return Solid(pos, out)


def revolve(profile: Sequence[Point], *, angle_deg: float = 360.0, segments: int = 32) -> Solid:
    """Solid of revolution of a closed (r, z) polygon about the Z axis.

    ``r`` is the distance from the axis (must be ≥ 0; points on the axis are shared by every
    angular step, so a profile touching the axis closes without a hole). A partial revolution
    (``angle_deg`` < 360) is capped by the profile at both ends."""
    pts = [(float(r), float(z)) for r, z in profile]
    if len(pts) < 3:
        raise SketchError("a revolution profile needs at least 3 points")
    if not 0 < angle_deg <= 360:
        raise SketchError("the revolution angle must be in (0, 360] degrees")
    scale = max(max(p[0] for p in pts) - min(p[0] for p in pts),
                max(p[1] for p in pts) - min(p[1] for p in pts))  # fmt: skip
    tol = 1e-9 * scale
    if any(r < -tol for r, _ in pts):
        raise SketchError("the profile crosses the axis (r < 0)")
    if max(r for r, _ in pts) <= tol:
        raise SketchError("the profile lies on the axis")
    pts = [(max(r, 0.0) if r > tol else 0.0, z) for r, z in pts]
    if abs(signed_area(pts)) <= tol * scale:
        raise SketchError("the profile has no area")
    if _edges_cross(pts, None, tol * tol):
        raise SketchError("the profile intersects itself")
    if signed_area(pts) < 0:
        pts.reverse()
    full = angle_deg >= 360 - 1e-9
    n = max(3, math.ceil(segments * angle_deg / 360 - 1e-9))
    steps = n if full else n + 1
    total = math.radians(angle_deg)
    pos: list[Vec] = []
    vid: list[list[int]] = []
    for r, z in pts:
        if r == 0.0:
            pos.append((0.0, 0.0, z))
            vid.append([len(pos) - 1] * steps)
        else:
            ids = []
            for k in range(steps):
                t = total * k / n
                pos.append((r * math.cos(t), r * math.sin(t), z))
                ids.append(len(pos) - 1)
            vid.append(ids)
    tris: list[Tri] = []
    m = len(pts)
    for i in range(m):
        j = (i + 1) % m
        on_i, on_j = pts[i][0] == 0.0, pts[j][0] == 0.0
        if on_i and on_j:
            continue
        for k in range(n):
            k1 = (k + 1) % steps
            ik, ik1, jk, jk1 = vid[i][k], vid[i][k1], vid[j][k], vid[j][k1]
            if on_i:
                tris.append((ik, jk1, jk))
            elif on_j:
                tris.append((ik, ik1, jk))
            else:
                tris += [(ik, ik1, jk1), (ik, jk1, jk)]
    if not full:
        _pts2, cap = triangulate([pts])
        for a, b, c in cap:
            tris.append((vid[a][0], vid[b][0], vid[c][0]))
            tris.append((vid[c][n], vid[b][n], vid[a][n]))
    return Solid(pos, tris)


def pappus_volume(profile: Sequence[Point], angle_deg: float = 360.0) -> float:
    """Exact volume of revolution of the polygon (Pappus: angle × area × centroid radius)."""
    a = 0.0
    mr = 0.0
    n = len(profile)
    for i in range(n):
        (x1, y1), (x2, y2) = profile[i], profile[(i + 1) % n]
        c = x1 * y2 - x2 * y1
        a += c / 2
        mr += (x1 + x2) * c / 6
    return abs(math.radians(angle_deg) * mr)
