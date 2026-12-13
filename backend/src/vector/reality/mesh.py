"""Triangle meshes from 2D profiles, in pure Python: extrusion, revolution, validation, buffers.

Two meshes come out of every generator:

* the **solid mesh**: unique positions and outward, counter-clockwise triangles. It is what is
  validated: every directed edge must appear exactly once and its reverse exactly once (a
  closed, consistently oriented 2-manifold), no triangle may be degenerate, the signed volume
  must be positive (outward normals) and the Euler characteristic must match the expected
  genus;
* the **render buffers**: positions, normals and indices for drawing, with smooth normals along
  curved walls and split vertices at sharp edges (a cap edge, a tooth tip corner). They are
  derived from the same rings, so they cannot drift from the validated solid.

Profiles: ``outer`` is counter-clockwise, every hole clockwise; units are metres. Cap
triangulation uses a two-pointer "zip" for annuli whose rings are star-shaped about the origin
(gear bodies: tooth profile around a bore) and ear clipping with hole bridging otherwise.
"""

from __future__ import annotations

import base64
import math
import struct
from collections.abc import Sequence
from dataclasses import dataclass, field

Point = tuple[float, float]
Vec3 = tuple[float, float, float]
Ring = tuple[Point, ...]

EPS = 1e-12
SHARP_DEG = 35.0  # adjacent wall faces meeting at more than this get split normals


class MeshError(ValueError):
    """A profile or mesh that cannot be built or is not a valid solid."""


# ---- 2D polygons ----------------------------------------------------------------------------


def signed_area(ring: Sequence[Point]) -> float:
    s = 0.0
    n = len(ring)
    for i in range(n):
        x1, y1 = ring[i]
        x2, y2 = ring[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return s / 2.0


def circle(r: float, n: int, cx: float = 0.0, cy: float = 0.0, start: float = 0.0) -> Ring:
    """A counter-clockwise regular polygon inscribed in the circle."""
    return tuple(
        (
            cx + r * math.cos(start + 2 * math.pi * i / n),
            cy + r * math.sin(start + 2 * math.pi * i / n),
        )
        for i in range(n)
    )


def rectangle(w: float, h: float, cx: float = 0.0, cy: float = 0.0) -> Ring:
    return (
        (cx - w / 2, cy - h / 2),
        (cx + w / 2, cy - h / 2),
        (cx + w / 2, cy + h / 2),
        (cx - w / 2, cy + h / 2),
    )


def reverse(ring: Sequence[Point]) -> Ring:
    return tuple(reversed(tuple(ring)))


def _cross(o: Point, a: Point, b: Point) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _segments_cross(p1: Point, p2: Point, q1: Point, q2: Point) -> bool:
    """Proper crossing of two segments (shared endpoints do not count)."""
    d1 = _cross(q1, q2, p1)
    d2 = _cross(q1, q2, p2)
    d3 = _cross(p1, p2, q1)
    d4 = _cross(p1, p2, q2)
    return ((d1 > EPS and d2 < -EPS) or (d1 < -EPS and d2 > EPS)) and (
        (d3 > EPS and d4 < -EPS) or (d3 < -EPS and d4 > EPS)
    )


def simple(ring: Sequence[Point]) -> bool:
    """True when no two non-adjacent edges of the ring cross (O(n²), for validation)."""
    n = len(ring)
    if n < 3:
        return False
    for i in range(n):
        a1, a2 = ring[i], ring[(i + 1) % n]
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            if _segments_cross(a1, a2, ring[j], ring[(j + 1) % n]):
                return False
    return True


def point_in_ring(p: Point, ring: Sequence[Point]) -> bool:
    inside = False
    n = len(ring)
    x, y = p
    for i in range(n):
        x1, y1 = ring[i]
        x2, y2 = ring[(i + 1) % n]
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside


@dataclass(frozen=True)
class Profile:
    """A planar region: one counter-clockwise outer ring and clockwise holes (metres)."""

    outer: Ring
    holes: tuple[Ring, ...] = ()
    star_shaped: bool = False  # every ring is star-shaped about the origin (enables the zip)

    def area(self) -> float:
        return signed_area(self.outer) + sum(signed_area(h) for h in self.holes)

    def check(self) -> list[str]:
        problems: list[str] = []
        if len(self.outer) < 3 or signed_area(self.outer) <= EPS:
            problems.append("outer ring must be counter-clockwise with positive area")
        for i, h in enumerate(self.holes):
            if len(h) < 3 or signed_area(h) >= -EPS:
                problems.append(f"hole {i} must be clockwise with positive area")
            elif not all(point_in_ring(p, self.outer) for p in h):
                problems.append(f"hole {i} is not inside the outer ring")
            for j in range(i):
                if any(point_in_ring(p, reverse(self.holes[j])) for p in h):
                    problems.append(f"holes {j} and {i} overlap")
        return problems


# ---- cap triangulation ----------------------------------------------------------------------


def _zip(outer: list[int], inner: list[int], pts: Sequence[Point]) -> list[tuple[int, int, int]]:
    """Triangulate the annulus between two rings that are star-shaped about the origin."""

    def ang(i: int) -> float:
        return math.atan2(pts[i][1], pts[i][0])

    def unwrap(ring: list[int]) -> list[tuple[float, int]]:
        k = min(range(len(ring)), key=lambda j: ang(ring[j]) % (2 * math.pi))
        ordered = ring[k:] + ring[:k]
        out: list[tuple[float, int]] = []
        prev = None
        for idx in ordered:
            a = ang(idx) % (2 * math.pi)
            if prev is not None:
                while a < prev - 1e-12:
                    a += 2 * math.pi
            out.append((a, idx))
            prev = a
        return out

    o = unwrap(outer)
    n_ = unwrap(inner)
    o.append((o[0][0] + 2 * math.pi, o[0][1]))
    n_.append((n_[0][0] + 2 * math.pi, n_[0][1]))
    tris: list[tuple[int, int, int]] = []
    i = j = 0
    while i < len(o) - 1 or j < len(n_) - 1:
        adv_outer = j >= len(n_) - 1 or (i < len(o) - 1 and o[i + 1][0] <= n_[j + 1][0])
        if adv_outer:
            tris.append((o[i][1], o[i + 1][1], n_[j][1]))
            i += 1
        else:
            tris.append((o[i][1], n_[j + 1][1], n_[j][1]))
            j += 1
    return tris


def _ear_clip(ring: list[int], pts: Sequence[Point]) -> list[tuple[int, int, int]]:
    """Ear clipping of one counter-clockwise ring (holes already bridged in)."""
    idx = list(ring)
    tris: list[tuple[int, int, int]] = []
    guard = 0
    while len(idx) > 3:
        guard += 1
        if guard > 10 * len(ring) * len(ring):
            raise MeshError("triangulation did not converge (self-intersecting profile?)")
        n = len(idx)
        clipped = False
        for k in range(n):
            a, b, c = idx[(k - 1) % n], idx[k], idx[(k + 1) % n]
            if _cross(pts[a], pts[b], pts[c]) <= EPS:
                continue  # reflex or degenerate corner
            blocked = False
            for m in idx:
                if m in (a, b, c) or pts[m] in (pts[a], pts[b], pts[c]):
                    continue
                p = pts[m]
                if (
                    _cross(pts[a], pts[b], p) >= -EPS
                    and _cross(pts[b], pts[c], p) >= -EPS
                    and _cross(pts[c], pts[a], p) >= -EPS
                ):
                    blocked = True
                    break
            if not blocked:
                tris.append((a, b, c))
                del idx[k]
                clipped = True
                break
        if not clipped:
            raise MeshError("no ear found (self-intersecting or degenerate profile)")
    tris.append((idx[0], idx[1], idx[2]))
    return tris


def _bridge(outer: list[int], hole: list[int], pts: Sequence[Point]) -> list[int]:
    """Join a hole to the outer ring through a mutually visible pair (Eberly's method)."""
    h = max(range(len(hole)), key=lambda k: (pts[hole[k]][0], -pts[hole[k]][1]))
    hp = pts[hole[h]]
    best = None
    best_d = math.inf
    for k, o in enumerate(outer):
        op = pts[o]
        if op[0] < hp[0] - EPS:
            continue
        d = (op[0] - hp[0]) ** 2 + (op[1] - hp[1]) ** 2
        if d >= best_d:
            continue
        seg_ok = True
        n = len(outer)
        for m in range(n):
            q1, q2 = pts[outer[m]], pts[outer[(m + 1) % n]]
            if _segments_cross(hp, op, q1, q2):
                seg_ok = False
                break
        if seg_ok:
            nh = len(hole)
            for m in range(nh):
                if _segments_cross(hp, op, pts[hole[m]], pts[hole[(m + 1) % nh]]):
                    seg_ok = False
                    break
        if seg_ok:
            best, best_d = k, d
    if best is None:
        raise MeshError("cannot bridge a hole to the outer ring")
    hole_seq = hole[h:] + hole[:h] + [hole[h]]
    return outer[: best + 1] + hole_seq + [outer[best]] + outer[best + 1 :]


def triangulate(
    profile: Profile, pts: Sequence[Point], rings: list[list[int]]
) -> list[tuple[int, int, int]]:
    """Triangles (counter-clockwise, indices into ``pts``) covering the profile's region."""
    outer, holes = rings[0], rings[1:]
    if profile.star_shaped and len(holes) == 1:
        return _zip(outer, list(reversed(holes[0])), pts)
    if profile.star_shaped and not holes:
        # fan from the centroid would need a new vertex; ear clipping handles a star polygon
        return _ear_clip(outer, pts)
    merged = list(outer)
    for hole in sorted(holes, key=lambda r: -max(pts[i][0] for i in r)):
        merged = _bridge(merged, hole, pts)
    return _ear_clip(merged, pts)


# ---- solids ---------------------------------------------------------------------------------


@dataclass
class Mesh:
    """An indexed solid mesh plus render buffers derived from the same rings."""

    positions: list[Vec3] = field(default_factory=list)
    triangles: list[tuple[int, int, int]] = field(default_factory=list)
    r_positions: list[Vec3] = field(default_factory=list)
    r_normals: list[Vec3] = field(default_factory=list)
    r_indices: list[int] = field(default_factory=list)
    expected_genus: int = 0

    def _r_vertex(self, p: Vec3, n: Vec3) -> int:
        self.r_positions.append(p)
        self.r_normals.append(n)
        return len(self.r_positions) - 1

    def extend(self, other: Mesh) -> None:
        """Add another shell (disjoint solids in one component, e.g. a split part)."""
        o = len(self.positions)
        self.positions += other.positions
        self.triangles += [(a + o, b + o, c + o) for a, b, c in other.triangles]
        ro = len(self.r_positions)
        self.r_positions += other.r_positions
        self.r_normals += other.r_normals
        self.r_indices += [i + ro for i in other.r_indices]
        self.expected_genus += other.expected_genus


def _norm2(v: tuple[float, float]) -> tuple[float, float]:
    d = math.hypot(v[0], v[1])
    return (v[0] / d, v[1] / d) if d > EPS else (0.0, 0.0)


def extrude(profile: Profile, height: float) -> Mesh:
    """Extrude a profile along +Z, centred: from z = -height/2 to +height/2."""
    problems = profile.check()
    if problems:
        raise MeshError("; ".join(problems))
    if not height > 0 or not math.isfinite(height):
        raise MeshError("extrusion height must be positive")
    rings2d = [list(profile.outer)] + [list(h) for h in profile.holes]
    pts: list[Point] = []
    rings: list[list[int]] = []
    for r in rings2d:
        rings.append(list(range(len(pts), len(pts) + len(r))))
        pts += r
    n = len(pts)
    z0, z1 = -height / 2, height / 2
    m = Mesh(expected_genus=len(profile.holes))
    m.positions = [(x, y, z0) for x, y in pts] + [(x, y, z1) for x, y in pts]
    cap = triangulate(profile, pts, rings)
    for a, b, c in cap:
        m.triangles.append((a + n, b + n, c + n))  # top, counter-clockwise seen from +Z
        m.triangles.append((a, c, b))  # bottom, reversed
    for ring in rings:
        k = len(ring)
        for i in range(k):
            a, b = ring[i], ring[(i + 1) % k]
            m.triangles.append((a, b, b + n))
            m.triangles.append((a, b + n, a + n))

    # render buffers: caps with flat normals, walls with smooth or split normals
    top = [m._r_vertex((x, y, z1), (0.0, 0.0, 1.0)) for x, y in pts]
    bot = [m._r_vertex((x, y, z0), (0.0, 0.0, -1.0)) for x, y in pts]
    for a, b, c in cap:
        m.r_indices += [top[a], top[b], top[c], bot[a], bot[c], bot[b]]
    cos_sharp = math.cos(math.radians(SHARP_DEG))
    for ring in rings:
        k = len(ring)
        # outward edge normal of edge i (from point i to i+1): rings run with the solid on the left
        en = []
        for i in range(k):
            p, q = pts[ring[i]], pts[ring[(i + 1) % k]]
            en.append(_norm2((q[1] - p[1], -(q[0] - p[0]))))
        for i in range(k):
            ia, ib = i, (i + 1) % k
            pa, pb = pts[ring[ia]], pts[ring[ib]]
            # normal at the start of edge i (shared with edge i-1 when smooth), and at its end
            prev_e, next_e = en[(i - 1) % k], en[ib]
            e = en[i]
            na = (
                _norm2((e[0] + prev_e[0], e[1] + prev_e[1]))
                if e[0] * prev_e[0] + e[1] * prev_e[1] > cos_sharp
                else e
            )
            nb = (
                _norm2((e[0] + next_e[0], e[1] + next_e[1]))
                if e[0] * next_e[0] + e[1] * next_e[1] > cos_sharp
                else e
            )
            v0 = m._r_vertex((pa[0], pa[1], z0), (na[0], na[1], 0.0))
            v1 = m._r_vertex((pb[0], pb[1], z0), (nb[0], nb[1], 0.0))
            v2 = m._r_vertex((pb[0], pb[1], z1), (nb[0], nb[1], 0.0))
            v3 = m._r_vertex((pa[0], pa[1], z1), (na[0], na[1], 0.0))
            m.r_indices += [v0, v1, v2, v0, v2, v3]
    return m


def revolve(profile: Sequence[Point], segments: int) -> Mesh:
    """Revolve an open (r, z) polyline about the Z axis into a closed solid.

    The polyline must start and end on the axis (r = 0) and run with the material on its left
    when seen in the (r, z) half-plane (for example (0, -h/2) → (R, -h/2) → (R, h/2) → (0, h/2)).
    Interior points must have r > 0. The result is a closed solid of genus 0.
    """
    pts = list(profile)
    if len(pts) < 3 or abs(pts[0][0]) > EPS or abs(pts[-1][0]) > EPS:
        raise MeshError("a revolution profile must start and end on the axis")
    if any(p[0] <= EPS for p in pts[1:-1]):
        raise MeshError("interior profile points must lie off the axis")
    if segments < 8:
        raise MeshError("at least 8 segments")
    if signed_area(pts) <= EPS:
        raise MeshError(
            "the revolution profile must run with the material on its left (counter-clockwise)"
        )
    m = Mesh(expected_genus=0)
    south = 0
    m.positions.append((0.0, 0.0, pts[0][1]))
    ring_start: list[int] = []
    for r, z in pts[1:-1]:
        ring_start.append(len(m.positions))
        for s in range(segments):
            t = 2 * math.pi * s / segments
            m.positions.append((r * math.cos(t), r * math.sin(t), z))
    north = len(m.positions)
    m.positions.append((0.0, 0.0, pts[-1][1]))

    def v(ring: int, s: int) -> int:
        return ring_start[ring] + s % segments

    rings = len(ring_start)
    for s in range(segments):
        m.triangles.append((south, v(0, s + 1), v(0, s)))
        m.triangles.append((north, v(rings - 1, s), v(rings - 1, s + 1)))
        for k in range(rings - 1):
            a, b = v(k, s), v(k, s + 1)
            c, d = v(k + 1, s + 1), v(k + 1, s)
            m.triangles.append((a, b, c))
            m.triangles.append((a, c, d))
    # orientation follows the profile direction: fix it once by the signed volume
    if signed_volume(m.positions, m.triangles) < 0:
        m.triangles = [(a, c, b) for a, b, c in m.triangles]

    # render buffers: each profile edge is a band with its own normal (sharp profile corners)
    for k in range(len(pts) - 1):
        (r0, z0), (r1, z1) = pts[k], pts[k + 1]
        dr, dz = r1 - r0, z1 - z0
        nr, nz = _norm2((dz, -dr))  # the right-hand side of the edge is outside the material
        for s in range(segments):
            t0 = 2 * math.pi * s / segments
            t1 = 2 * math.pi * (s + 1) / segments
            quad = []
            for (r, z), t in (((r0, z0), t0), ((r0, z0), t1), ((r1, z1), t1), ((r1, z1), t0)):
                quad.append(
                    m._r_vertex(
                        (r * math.cos(t), r * math.sin(t), z),
                        (nr * math.cos(t), nr * math.sin(t), nz),
                    )
                )
            m.r_indices += [quad[0], quad[1], quad[2], quad[0], quad[2], quad[3]]
    return m


# ---- validation -----------------------------------------------------------------------------


def signed_volume(positions: Sequence[Vec3], triangles: Sequence[tuple[int, int, int]]) -> float:
    v = 0.0
    for a, b, c in triangles:
        (x1, y1, z1), (x2, y2, z2), (x3, y3, z3) = positions[a], positions[b], positions[c]
        v += x1 * (y2 * z3 - y3 * z2) - x2 * (y1 * z3 - y3 * z1) + x3 * (y1 * z2 - y2 * z1)
    return v / 6.0


def _tri_area(p: Vec3, q: Vec3, r: Vec3) -> float:
    ux, uy, uz = q[0] - p[0], q[1] - p[1], q[2] - p[2]
    vx, vy, vz = r[0] - p[0], r[1] - p[1], r[2] - p[2]
    cx, cy, cz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
    return 0.5 * math.sqrt(cx * cx + cy * cy + cz * cz)


@dataclass(frozen=True)
class MeshReport:
    vertices: int
    triangles: int
    closed: bool
    oriented: bool
    degenerate: int
    volume_m3: float
    area_m2: float
    euler: int
    shells_genus: int
    bbox_min: Vec3
    bbox_max: Vec3
    problems: tuple[str, ...]

    @property
    def valid(self) -> bool:
        return not self.problems

    def as_dict(self) -> dict[str, object]:
        return {
            "vertices": self.vertices,
            "triangles": self.triangles,
            "closed_2_manifold": self.closed,
            "consistently_oriented": self.oriented,
            "degenerate_triangles": self.degenerate,
            "volume_m3": self.volume_m3,
            "surface_area_m2": self.area_m2,
            "euler_characteristic": self.euler,
            "expected_genus": self.shells_genus,
            "bbox_min_m": list(self.bbox_min),
            "bbox_max_m": list(self.bbox_max),
            "valid": self.valid,
            "problems": list(self.problems),
        }


def validate(mesh: Mesh, *, shells: int = 1) -> MeshReport:
    """Check that the solid mesh is a closed, outward, non-degenerate 2-manifold."""
    pos, tris = mesh.positions, mesh.triangles
    problems: list[str] = []
    for p in pos:
        if not all(math.isfinite(c) for c in p):
            problems.append("non-finite vertex coordinate")
            break
    edges: dict[tuple[int, int], int] = {}
    degenerate = 0
    area = 0.0
    for a, b, c in tris:
        if len({a, b, c}) < 3:
            degenerate += 1
            continue
        ta = _tri_area(pos[a], pos[b], pos[c])
        area += ta
        if ta <= 1e-16:
            degenerate += 1
        for e in ((a, b), (b, c), (c, a)):
            edges[e] = edges.get(e, 0) + 1
    closed = all(edges.get((b, a), 0) == 1 for (a, b) in edges)
    oriented = all(n == 1 for n in edges.values())
    if not closed:
        problems.append("open or non-manifold edges")
    if not oriented:
        problems.append(
            "inconsistent triangle orientation (an edge is used twice in one direction)"
        )
    if degenerate:
        problems.append(f"{degenerate} degenerate triangles")
    vol = signed_volume(pos, tris)
    if vol <= 0:
        problems.append("non-positive volume (normals point inward)")
    used = {i for t in tris for i in t}
    unique_edges = {(min(a, b), max(a, b)) for (a, b) in edges}
    euler = len(used) - len(unique_edges) + len(tris)
    expected = 2 * shells - 2 * mesh.expected_genus
    if closed and euler != expected:
        problems.append(
            f"Euler characteristic {euler}, expected {expected} (genus {mesh.expected_genus})"
        )
    if len(used) != len(pos):
        problems.append(f"{len(pos) - len(used)} unused vertices")
    xs = [p[0] for p in pos] or [0.0]
    ys = [p[1] for p in pos] or [0.0]
    zs = [p[2] for p in pos] or [0.0]
    return MeshReport(
        vertices=len(pos),
        triangles=len(tris),
        closed=closed,
        oriented=oriented,
        degenerate=degenerate,
        volume_m3=vol,
        area_m2=area,
        euler=euler,
        shells_genus=mesh.expected_genus,
        bbox_min=(min(xs), min(ys), min(zs)),
        bbox_max=(max(xs), max(ys), max(zs)),
        problems=tuple(problems),
    )


def buffers(mesh: Mesh) -> dict[str, object]:
    """Render buffers as base64 little-endian float32 / uint32 (the glTF buffer layout)."""
    pos = struct.pack(f"<{3 * len(mesh.r_positions)}f", *(c for p in mesh.r_positions for c in p))
    nor = struct.pack(f"<{3 * len(mesh.r_normals)}f", *(c for p in mesh.r_normals for c in p))
    idx = struct.pack(f"<{len(mesh.r_indices)}I", *mesh.r_indices)
    return {
        "encoding": "base64-le",
        "vertex_count": len(mesh.r_positions),
        "index_count": len(mesh.r_indices),
        "positions": base64.b64encode(pos).decode("ascii"),
        "normals": base64.b64encode(nor).decode("ascii"),
        "indices": base64.b64encode(idx).decode("ascii"),
    }
