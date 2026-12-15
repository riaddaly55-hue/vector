"""Indexed triangle solids: construction, welding, mass properties and validation.

A :class:`Solid` is a list of vertex positions and a list of triangles (vertex index triples,
counter-clockwise seen from outside). It is the common currency of the CAD layer: sketch
extrusions and revolutions produce one, the boolean engine (``vector.geometry.csg``) consumes
and returns them, and the exchange formats (``vector.geometry.meshio``) read and write them.

**Mass properties** use the divergence theorem on the closed surface: every triangle with the
origin spans a signed tetrahedron, whose volume, first moments and second moments (covariance
of the canonical tetrahedron) add up to the solid's exact integrals *for the polyhedron the mesh
describes* (uniform density 1 unless a density is given). Curved bodies are approximated by their
tessellation; the deviation from the smooth body is a tessellation error, not a numerical one.

**Validation** reports what a downstream tool needs to trust a mesh: finite coordinates, valid
indices, no degenerate triangles, every edge shared by exactly two triangles (watertight), every
directed edge matched by its reverse exactly once (consistently oriented 2-manifold), manifold
vertex fans, positive signed volume (outward normals), shells and the Euler characteristic.
Self-intersection between non-adjacent triangles is **not** tested (it would need an
O(n log n) spatial intersection pass that is not implemented); the report says so.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from vector.geometry import transform as tf
from vector.geometry.transform import Transform, Vec

Tri = tuple[int, int, int]
MAX_TRIANGLES = 200_000
REL_TOL = 1e-8  # weld / on-edge / plane tolerance relative to the model's size


@dataclass
class Solid:
    positions: list[Vec] = field(default_factory=list)
    triangles: list[Tri] = field(default_factory=list)

    def copy(self) -> Solid:
        return Solid(list(self.positions), list(self.triangles))

    def transformed(self, t: Transform) -> Solid:
        pos = [tf.apply(t, p) for p in self.positions]
        tris = self.triangles if tf.det(t[0]) > 0 else [(a, c, b) for a, b, c in self.triangles]
        return Solid(pos, list(tris))

    def scaled(self, k: float) -> Solid:
        return Solid([(x * k, y * k, z * k) for x, y, z in self.positions], list(self.triangles))

    def flipped(self) -> Solid:
        return Solid(list(self.positions), [(a, c, b) for a, b, c in self.triangles])

    def merged(self, other: Solid) -> Solid:
        o = len(self.positions)
        return Solid(
            self.positions + other.positions,
            self.triangles + [(a + o, b + o, c + o) for a, b, c in other.triangles],
        )

    def bbox(self) -> tuple[Vec, Vec]:
        if not self.positions:
            return (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)
        xs, ys, zs = zip(*self.positions, strict=True)
        return (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))

    def scale(self) -> float:
        lo, hi = self.bbox()
        return max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2], 1e-300)


# ---- primitives ----------------------------------------------------------------------------


def box(x: float, y: float, z: float, centre: Vec = (0.0, 0.0, 0.0)) -> Solid:
    hx, hy, hz = x / 2, y / 2, z / 2
    cx, cy, cz = centre
    v = [
        (cx + sx * hx, cy + sy * hy, cz + sz * hz)
        for sz in (-1, 1)
        for sy in (-1, 1)
        for sx in (-1, 1)
    ]
    quads = [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)]
    tris: list[Tri] = []
    for a, b, c, d in quads:
        tris += [(a, b, c), (a, c, d)]
    return Solid(v, tris)


def cylinder(
    radius: float, height: float, segments: int = 32, centre: Vec = (0.0, 0.0, 0.0)
) -> Solid:
    """A prism on a regular ``segments``-gon inscribed in the circle, axis along Z, centred."""
    n = max(3, segments)
    cx, cy, cz = centre
    h = height / 2
    ring = [
        (cx + radius * math.cos(2 * math.pi * k / n), cy + radius * math.sin(2 * math.pi * k / n))
        for k in range(n)
    ]
    v: list[Vec] = [(x, y, cz - h) for x, y in ring] + [(x, y, cz + h) for x, y in ring]
    v += [(cx, cy, cz - h), (cx, cy, cz + h)]
    cb, ct = 2 * n, 2 * n + 1
    tris: list[Tri] = []
    for k in range(n):
        k2 = (k + 1) % n
        tris += [(k, k2, n + k2), (k, n + k2, n + k), (cb, k2, k), (ct, n + k, n + k2)]
    return Solid(v, tris)


def sphere(radius: float, segments: int = 32, centre: Vec = (0.0, 0.0, 0.0)) -> Solid:
    """UV sphere with single pole vertices (vertices on the sphere, so inscribed)."""
    n = max(6, segments)
    lat = max(3, n // 2)
    cx, cy, cz = centre
    v: list[Vec] = [(cx, cy, cz + radius)]
    for i in range(1, lat):
        th = math.pi * i / lat
        for k in range(n):
            ph = 2 * math.pi * k / n
            v.append(
                (
                    cx + radius * math.sin(th) * math.cos(ph),
                    cy + radius * math.sin(th) * math.sin(ph),
                    cz + radius * math.cos(th),
                )
            )
    v.append((cx, cy, cz - radius))
    south = len(v) - 1

    def at(i: int, k: int) -> int:
        return 1 + (i - 1) * n + k % n

    tris: list[Tri] = []
    for k in range(n):
        tris.append((0, at(1, k), at(1, k + 1)))
        tris.append((south, at(lat - 1, k + 1), at(lat - 1, k)))
    for i in range(1, lat - 1):
        for k in range(n):
            a, b, c, e = at(i, k), at(i, k + 1), at(i + 1, k), at(i + 1, k + 1)
            tris += [(a, c, e), (a, e, b)]
    return Solid(v, tris)


def polygon_area_factor(segments: int) -> float:
    """Area of a regular inscribed ``segments``-gon divided by the circle's area."""
    n = segments
    return n / (2 * math.pi) * math.sin(2 * math.pi / n)


# ---- welding -------------------------------------------------------------------------------


class Welder:
    """Merges points closer than ``tol`` (grid hash, 27-cell neighbourhood)."""

    def __init__(self, tol: float) -> None:
        self.tol = tol
        self.inv = 1.0 / tol
        self.points: list[Vec] = []
        self.grid: dict[tuple[int, int, int], list[int]] = defaultdict(list)

    def add(self, p: Vec) -> int:
        k = (round(p[0] * self.inv), round(p[1] * self.inv), round(p[2] * self.inv))
        t2 = self.tol * self.tol
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    for i in self.grid.get((k[0] + dx, k[1] + dy, k[2] + dz), ()):
                        q = self.points[i]
                        if (q[0] - p[0]) ** 2 + (q[1] - p[1]) ** 2 + (q[2] - p[2]) ** 2 <= t2:
                            return i
        self.points.append(p)
        self.grid[k].append(len(self.points) - 1)
        return len(self.points) - 1


def weld(s: Solid, tol: float | None = None) -> Solid:
    """Merge coincident vertices and drop triangles that collapse."""
    w = Welder(tol if tol is not None else REL_TOL * s.scale())
    remap = [w.add(p) for p in s.positions]
    tris = []
    for a, b, c in s.triangles:
        ra, rb, rc = remap[a], remap[b], remap[c]
        if ra != rb and rb != rc and ra != rc:
            tris.append((ra, rb, rc))
    return compact(Solid(w.points, tris))


def compact(s: Solid) -> Solid:
    """Drop unused vertices (stable order)."""
    used: dict[int, int] = {}
    tris: list[Tri] = []
    pos: list[Vec] = []
    for t in s.triangles:
        out = []
        for i in t:
            j = used.get(i)
            if j is None:
                j = used[i] = len(pos)
                pos.append(s.positions[i])
            out.append(j)
        tris.append((out[0], out[1], out[2]))
    return Solid(pos, tris)


# ---- mass properties -----------------------------------------------------------------------


def _cross(a: Vec, b: Vec) -> Vec:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def triangle_area(p: Vec, q: Vec, r: Vec) -> float:
    return 0.5 * tf.norm(_cross(tf.sub(q, p), tf.sub(r, p)))


def mass_properties(s: Solid, density: float = 1.0) -> dict[str, Any]:
    """Volume, surface area, centroid and inertia tensor (about the centroid and about the
    origin, density-weighted) by the divergence theorem. Lengths in the solid's units."""
    vol = 0.0
    area = 0.0
    m1 = [0.0, 0.0, 0.0]
    cov = [[0.0] * 3 for _ in range(3)]
    for ia, ib, ic in s.triangles:
        a, b, c = s.positions[ia], s.positions[ib], s.positions[ic]
        area += triangle_area(a, b, c)
        d = tf.dot(a, _cross(b, c))  # 6 × signed tetra volume
        vol += d / 6
        for k in range(3):
            m1[k] += d / 24 * (a[k] + b[k] + c[k])
        # covariance of tetra (0,a,b,c): d/120 * (sum_i v_i v_i^T + (sum v)(sum v)^T)
        sx = (a[0] + b[0] + c[0], a[1] + b[1] + c[1], a[2] + b[2] + c[2])
        for i in range(3):
            for j in range(i, 3):
                v = a[i] * a[j] + b[i] * b[j] + c[i] * c[j] + sx[i] * sx[j]
                cov[i][j] += d / 120 * v
    for i in range(3):
        for j in range(i):
            cov[i][j] = cov[j][i]
    centroid = tuple(m / vol for m in m1) if abs(vol) > 0 else (0.0, 0.0, 0.0)
    tr = cov[0][0] + cov[1][1] + cov[2][2]
    origin = [[density * ((tr if i == j else 0.0) - cov[i][j]) for j in range(3)] for i in range(3)]
    cc = [[cov[i][j] - vol * centroid[i] * centroid[j] for j in range(3)] for i in range(3)]
    trc = cc[0][0] + cc[1][1] + cc[2][2]
    about_c = [
        [density * ((trc if i == j else 0.0) - cc[i][j]) for j in range(3)] for i in range(3)
    ]
    return {
        "volume": vol,
        "surface_area": area,
        "centroid": list(centroid),
        "mass": density * vol,
        "density": density,
        "inertia_centroid": about_c,
        "inertia_origin": origin,
        "principal_moments": principal_moments(about_c),
    }


def principal_moments(m: list[list[float]]) -> list[float]:
    """Eigenvalues of a symmetric 3×3 matrix (closed form, ascending)."""
    p1 = m[0][1] ** 2 + m[0][2] ** 2 + m[1][2] ** 2
    q = (m[0][0] + m[1][1] + m[2][2]) / 3
    if p1 <= 1e-30 * max(1e-300, q * q):
        return sorted([m[0][0], m[1][1], m[2][2]])
    p2 = (m[0][0] - q) ** 2 + (m[1][1] - q) ** 2 + (m[2][2] - q) ** 2 + 2 * p1
    p = math.sqrt(p2 / 6)
    b = [[(m[i][j] - (q if i == j else 0.0)) / p for j in range(3)] for i in range(3)]
    r = tf.det((tuple(b[0]), tuple(b[1]), tuple(b[2]))) / 2  # type: ignore[arg-type]
    phi = math.acos(max(-1.0, min(1.0, r))) / 3
    e1 = q + 2 * p * math.cos(phi)
    e3 = q + 2 * p * math.cos(phi + 2 * math.pi / 3)
    return sorted([e1, 3 * q - e1 - e3, e3])


# ---- validation ----------------------------------------------------------------------------


def _components(n_vertices: int, tris: Sequence[Tri]) -> int:
    parent = list(range(n_vertices))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b, c in tris:
        ra, rb, rc = find(a), find(b), find(c)
        parent[rb] = ra
        parent[find(rc)] = ra
    used = {v for t in tris for v in t}
    return len({find(v) for v in used})


def validate(s: Solid, *, expect_shells: int | None = None) -> dict[str, Any]:
    """Structural report on a triangle solid (see the module docstring)."""
    problems: list[str] = []
    n = len(s.positions)
    finite = all(math.isfinite(c) for p in s.positions for c in p)
    if not finite:
        problems.append("non-finite coordinates")
    bad_index = sum(1 for t in s.triangles for i in t if not 0 <= i < n)
    if bad_index:
        problems.append(f"{bad_index} triangle indices out of range")
        return {"valid": False, "problems": problems, "triangles": len(s.triangles)}
    scale = s.scale()
    min_area = (REL_TOL * scale) ** 2 * 1e-2
    degenerate = 0
    repeated_index = 0
    for a, b, c in s.triangles:
        if a in (b, c) or b == c:
            repeated_index += 1
        elif triangle_area(s.positions[a], s.positions[b], s.positions[c]) <= min_area:
            degenerate += 1
    directed: dict[tuple[int, int], int] = defaultdict(int)
    for a, b, c in s.triangles:
        directed[(a, b)] += 1
        directed[(b, c)] += 1
        directed[(c, a)] += 1
    undirected: dict[tuple[int, int], int] = defaultdict(int)
    for (a, b), k in directed.items():
        undirected[(min(a, b), max(a, b))] += k
    boundary = sum(1 for k in undirected.values() if k == 1)
    non_manifold = sum(1 for k in undirected.values() if k > 2)
    misoriented = sum(1 for (a, b), k in directed.items() if k != 1 or directed.get((b, a), 0) != 1)
    watertight = boundary == 0 and non_manifold == 0 and bool(s.triangles)
    oriented = misoriented == 0 and bool(s.triangles)
    # vertex fans: the link of every vertex must be one cycle
    link: dict[int, dict[int, int]] = defaultdict(dict)
    bad_fans = 0
    for a, b, c in s.triangles:
        for v, p, q in ((a, b, c), (b, c, a), (c, a, b)):
            if p in link[v]:
                bad_fans += 1  # two triangles leave v through the same edge
            link[v][p] = q
    if oriented:
        for _v, nxt in link.items():
            start = next(iter(nxt))
            cur, steps = start, 0
            while True:
                cur = nxt.get(cur, -1)
                steps += 1
                if cur == start or cur == -1 or steps > len(nxt):
                    break
            if cur != start or steps != len(nxt):
                bad_fans += 1
    used = {v for t in s.triangles for v in t}
    edges = len(undirected)
    euler = len(used) - edges + len(s.triangles)
    shells = _components(n, s.triangles) if s.triangles else 0
    vol = 0.0
    for ia, ib, ic in s.triangles:
        vol += tf.dot(s.positions[ia], _cross(s.positions[ib], s.positions[ic])) / 6
    if degenerate or repeated_index:
        problems.append(f"{degenerate + repeated_index} degenerate triangle(s)")
    if boundary:
        problems.append(f"{boundary} boundary (open) edge(s): not watertight")
    if non_manifold:
        problems.append(f"{non_manifold} edge(s) shared by more than two triangles")
    if watertight and not oriented:
        problems.append(f"{misoriented} directed edge(s) without a single matching reverse")
    if bad_fans:
        problems.append(f"{bad_fans} non-manifold vertex fan(s)")
    if s.triangles and vol <= 0:
        problems.append("signed volume is not positive (normals point inward)")
    if expect_shells is not None and shells != expect_shells:
        problems.append(f"{shells} shell(s), expected {expect_shells}")
    if len(s.triangles) > MAX_TRIANGLES:
        problems.append(f"more than {MAX_TRIANGLES} triangles")
    if not s.triangles:
        problems.append("empty mesh")
    genus = (2 * shells - euler) // 2 if watertight and oriented and shells else None
    return {
        "valid": not problems,
        "watertight": watertight,
        "consistently_oriented": oriented,
        "outward": vol > 0,
        "manifold_vertices": bad_fans == 0,
        "finite": finite,
        "vertices": len(used),
        "unused_vertices": n - len(used),
        "triangles": len(s.triangles),
        "edges": edges,
        "boundary_edges": boundary,
        "non_manifold_edges": non_manifold,
        "degenerate_triangles": degenerate + repeated_index,
        "shells": shells,
        "euler_characteristic": euler,
        "genus": genus,
        "signed_volume": vol,
        "self_intersection": "not tested",
        "problems": problems,
    }


def flat_buffers(s: Solid) -> tuple[list[Vec], list[Vec], list[int]]:
    """Per-face (flat-shaded) positions, normals and indices for rendering."""
    pos: list[Vec] = []
    nor: list[Vec] = []
    for a, b, c in s.triangles:
        p, q, r = s.positions[a], s.positions[b], s.positions[c]
        nrm = _cross(tf.sub(q, p), tf.sub(r, p))
        ln = tf.norm(nrm) or 1.0
        nn = (nrm[0] / ln, nrm[1] / ln, nrm[2] / ln)
        pos += [p, q, r]
        nor += [nn, nn, nn]
    return pos, nor, list(range(len(pos)))


def from_arrays(positions: Iterable[Sequence[float]], triangles: Iterable[Sequence[int]]) -> Solid:
    pos = [(float(p[0]), float(p[1]), float(p[2])) for p in positions]
    tris = [(int(t[0]), int(t[1]), int(t[2])) for t in triangles]
    return Solid(pos, tris)
