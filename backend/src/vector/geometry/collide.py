"""Interference, distance and containment between placed primitives.

Results always name their method and what they prove:

* ``aabb``: the exact world-aligned bounding boxes overlap or not. Boxes that do not overlap
  prove the parts are separate; boxes that overlap prove nothing about the parts.
* ``gjk``: the Gilbert-Johnson-Keerthi distance algorithm on the support functions gives a
  certified interval ``[lower, upper]`` for the distance between the convex shapes (for a
  non-convex prism, between convex hulls: the lower bound still holds for the part).
* At (near) zero distance, contact is told apart from overlap by a separating-plane search
  (complete for two boxes, so exact there) and by interior-point tests. When neither proves
  anything the outcome is ``overlap_suspected``, never a claimed collision.

Hollow boxes (enclosures) are handled exactly for convex parts: a part either lies in the
cavity (its clearance to the walls is the smallest face margin), outside the outer box, or it
intersects the wall.
"""

from __future__ import annotations

import math
from typing import Any

from vector.geometry import shapes as sh
from vector.geometry import transform as tf
from vector.geometry.shapes import Shape
from vector.geometry.transform import Vec

CONTACT = 1e-7  # metres: closer than this counts as contact (0.1 µm)
MAX_ITER = 96
REL_TOL = 1e-10


# ---- GJK ----------------------------------------------------------------------------------


def _solve(g: list[list[float]], b: list[float]) -> list[float] | None:
    n = len(b)
    m = [[*row, b[i]] for i, row in enumerate(g)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(m[r][c]))
        if abs(m[p][c]) < 1e-30:
            return None
        m[c], m[p] = m[p], m[c]
        for r in range(n):
            if r != c:
                f = m[r][c] / m[c][c]
                m[r] = [x - f * y for x, y in zip(m[r], m[c], strict=True)]
    return [m[i][n] / m[i][i] for i in range(n)]


def _affine(pts: list[Vec]) -> list[float] | None:
    """Barycentric weights of the point of the affine hull of ``pts`` nearest the origin."""
    if len(pts) == 1:
        return [1.0]
    p0 = pts[0]
    e = [tf.sub(p, p0) for p in pts[1:]]
    g = [[tf.dot(a, b) for b in e] for a in e]
    a = _solve(g, [-tf.dot(x, p0) for x in e])
    if a is None:
        return None
    return [1.0 - sum(a), *a]


def _closest(simplex: list[Vec]) -> tuple[float, Vec, list[int]]:
    best: tuple[float, Vec, list[int]] | None = None
    n = len(simplex)
    for mask in range(1, 1 << n):
        idx = [i for i in range(n) if mask >> i & 1]
        lam = _affine([simplex[i] for i in idx])
        if lam is None or min(lam) < -1e-12:
            continue
        p = (0.0, 0.0, 0.0)
        for li, i in zip(lam, idx, strict=True):
            p = tf.add(p, tf.scale(simplex[i], li))
        d = tf.dot(p, p)
        if (
            best is None
            or d < best[0] - 1e-24
            or (abs(d - best[0]) <= 1e-24 and len(idx) < len(best[2]))
        ):
            best = (d, p, idx)
    assert best is not None  # single points are always valid
    return best


def _support(a: Shape, b: Shape, d: Vec) -> Vec:
    return tf.sub(sh.support(a, d), sh.support(b, tf.scale(d, -1.0)))


def distance(a: Shape, b: Shape) -> dict[str, Any]:
    """Certified distance interval between the convex hulls of ``a`` and ``b``."""
    v = tf.sub(sh.centre(a), sh.centre(b))
    if tf.norm(v) < 1e-15:
        v = (1.0, 0.0, 0.0)
    w = _support(a, b, tf.scale(v, -1.0))
    simplex = [w]
    v = w
    lower = 0.0
    iters = 0
    converged = False
    for iters in range(1, MAX_ITER + 1):
        vv = tf.dot(v, v)
        if vv <= 1e-30:
            return {"lower": 0.0, "upper": 0.0, "iterations": iters, "converged": True}
        w = _support(a, b, tf.scale(v, -1.0))
        nv = math.sqrt(vv)
        lower = max(lower, tf.dot(v, w) / nv)
        if vv - tf.dot(v, w) <= REL_TOL * vv or any(tf.norm(tf.sub(w, s)) < 1e-15 for s in simplex):
            converged = True
            break
        simplex.append(w)
        d2, v, keep = _closest(simplex)
        simplex = [simplex[i] for i in keep]
        if len(simplex) == 4 or d2 <= 1e-30:
            return {
                "lower": 0.0,
                "upper": math.sqrt(max(d2, 0.0)),
                "iterations": iters,
                "converged": True,
            }
    return {
        "lower": max(lower, 0.0),
        "upper": tf.norm(v),
        "iterations": iters,
        "converged": converged,
    }


# ---- separating planes and interior points ----------------------------------------------------


def _axes(s: Shape) -> list[Vec]:
    r = s.T[0]
    return [(r[0][i], r[1][i], r[2][i]) for i in range(3)]


def _gap(a: Shape, b: Shape, n: Vec) -> float:
    """Largest separation along ±n (positive: a plane normal to n separates them)."""
    ln = tf.norm(n)
    if ln < 1e-12:
        return -math.inf
    n = tf.scale(n, 1 / ln)
    max_a = tf.dot(n, sh.support(a, n))
    min_a = tf.dot(n, sh.support(a, tf.scale(n, -1.0)))
    max_b = tf.dot(n, sh.support(b, n))
    min_b = tf.dot(n, sh.support(b, tf.scale(n, -1.0)))
    return max(min_b - max_a, min_a - max_b)


def _boxlike(s: Shape) -> bool:
    return s.kind in ("box", "hollow_box")


def separating_axis(a: Shape, b: Shape, extra: list[Vec] | None = None) -> tuple[float, bool]:
    """(best gap over candidate axes, whether the candidate set is complete for this pair)."""
    axes = _axes(a) + _axes(b) + list(extra or [])
    complete = _boxlike(a) and _boxlike(b)
    round_ = ("cylinder", "cone", "prism")
    if complete or a.kind in round_ or b.kind in round_:
        axes += [tf.cross(x, y) for x in _axes(a) for y in _axes(b)]
    return max(_gap(a, b, n) for n in axes), complete


def _contains_centre(a: Shape, b: Shape) -> bool:
    return sh.contains(b, sh.centre(a), CONTACT) or sh.contains(a, sh.centre(b), CONTACT)


_LATTICE = [
    (float(i), float(j), float(k))
    for i in (-1, 0, 1)
    for j in (-1, 0, 1)
    for k in (-1, 0, 1)
    if (i, j, k) > (0, 0, 0)
]


def witness(a: Shape, b: Shape) -> Vec | None:
    """A point strictly inside both solids (at least CONTACT from each boundary), searched on
    the segment between their centres and on a grid over their bounding-box intersection. A
    point found proves interpenetration; none found proves nothing."""
    ca, cb = sh.centre(a), sh.centre(b)
    pts = [tf.add(ca, tf.scale(tf.sub(cb, ca), t / 32)) for t in range(33)]
    (alo, ahi), (blo, bhi) = sh.aabb(a), sh.aabb(b)
    lo = [max(alo[i], blo[i]) for i in range(3)]
    hi = [min(ahi[i], bhi[i]) for i in range(3)]
    if all(lo[i] < hi[i] for i in range(3)):
        steps = (0.5, 0.25, 0.75, 0.1, 0.9)
        pts += [
            (lo[0] + (hi[0] - lo[0]) * u, lo[1] + (hi[1] - lo[1]) * v, lo[2] + (hi[2] - lo[2]) * w)
            for u in steps
            for v in steps
            for w in steps
        ]
    # midpoints of each solid's deepest point towards the other (thin, lens-shaped overlaps)
    dirs = [tf.sub(cb, ca), *_axes(a), *_axes(b), *_LATTICE]
    dirs += [tf.cross(x, y) for x in _axes(a) for y in _axes(b)]
    for n in dirs:
        if tf.norm(n) > 1e-12:
            for m in (n, tf.scale(n, -1.0)):
                pa, pb = sh.support(a, m), sh.support(b, tf.scale(m, -1.0))
                pts.append(tf.scale(tf.add(pa, pb), 0.5))
    for p in pts:
        if sh.contains(a, p, CONTACT) and sh.contains(b, p, CONTACT):
            return p
    return None


def depth_lower_bound(a: Shape, b: Shape, depth_upper: float) -> float:
    """A certified lower bound on the penetration depth of two convex solids (0 when none
    was established). ``b`` shifted by ``t`` meets ``a`` exactly when ``t`` lies in the
    Minkowski difference ``A - B``; when GJK certifies that the six shifts ``±tau`` along x, y
    and z all meet ``a``, the octahedron they span lies in ``A - B`` (it is convex), so the
    ball of radius ``tau / sqrt(3)`` does: the depth is at least that."""
    tau = depth_upper / 2
    floor = 2 * math.sqrt(3) * CONTACT
    while tau >= floor:
        ok = True
        for axis in range(3):
            for sign in (1.0, -1.0):
                t = [0.0, 0.0, 0.0]
                t[axis] = sign * tau
                moved = b.at((b.T[0], tf.add(b.T[1], (t[0], t[1], t[2]))))
                if distance(a, moved)["upper"] > 1e-12:
                    ok = False
                    break
            if not ok:
                break
        if ok:
            return tau / math.sqrt(3)
        tau /= 4
    return 0.0


def depth_upper_bound(a: Shape, b: Shape, normals: list[Vec] | None = None) -> float:
    """An upper bound on the penetration depth of two convex solids: the smallest projected
    overlap over sampled directions (the true depth is the minimum over all directions)."""
    axes = _axes(a) + _axes(b) + list(normals or []) + _LATTICE
    axes += [tf.cross(x, y) for x in _axes(a) for y in _axes(b)]
    axes.append(tf.sub(sh.centre(b), sh.centre(a)))
    return max(0.0, min(-_gap(a, b, n) for n in axes if tf.norm(n) > 1e-12))


# ---- enclosures and containment -------------------------------------------------------------


def box_margin(part: Shape, box: Shape, cavity: bool) -> float:
    """Smallest distance from the convex hull of ``part`` to the faces of ``box`` (its cavity
    when ``cavity``), positive when the part lies inside. Exact for convex parts."""
    inv = tf.inverse(box.T)
    w = box.d.get("wall", 0.0) if cavity else 0.0
    half = (box.d["x"] / 2 - w, box.d["y"] / 2 - w, box.d["z"] / 2 - w)
    margin = math.inf
    for i, ax in enumerate(_axes(box)):
        for s in (1.0, -1.0):
            p = tf.apply(inv, sh.support(part, tf.scale(ax, s)))
            margin = min(margin, half[i] - s * p[i])
    return margin


def _outer(h: Shape) -> Shape:
    return Shape(h.part_id, "box", h.d, (), h.T)


def _vs_hollow(p: Shape, h: Shape) -> dict[str, Any]:
    m = box_margin(p, h, cavity=True)
    exact = p.exact_convex or p.kind == "hollow_box"
    if m >= -CONTACT:
        return {
            "outcome": "touching" if m <= CONTACT else "separated",
            "relation": "inside_cavity",
            "method": "cavity_margin",
            "distance": [max(m, 0.0), max(m, 0.0) if exact else None],
            "exact": exact,
        }
    d = distance(p, _outer(h))
    if d["lower"] > CONTACT:
        return {
            "outcome": "separated",
            "relation": "outside",
            "method": "gjk",
            "distance": [d["lower"], d["upper"] if exact else None],
            "exact": exact,
        }
    if max(_gap(p, h, ax) for ax in _axes(h)) >= -CONTACT:
        return {
            "outcome": "touching",
            "relation": "outside",
            "method": "separating_plane",
            "distance": [0.0, 0.0],
            "exact": True,
        }
    # A convex part that reaches into the outer box's interior but is not contained in the
    # cavity crosses the wall: from a point inside the outer box to a point outside the cavity,
    # its segment passes through the wall's interior.
    outer = _outer(h)
    reaches_in = (_boxlike(p) and separating_axis(p, outer)[0] < -CONTACT) or sh.contains(
        outer, sh.centre(p), CONTACT
    )
    proven = p.exact_convex and reaches_in
    return {
        "outcome": "overlapping" if proven else "overlap_suspected",
        "relation": "wall",
        "method": "cavity_margin+interior_reach" if proven else "gjk_hulls",
        "distance": [0.0, 0.0],
        "exact": proven,
        "beyond_cavity": -m,
    }


def _point(s: Shape) -> Shape:
    return Shape(s.part_id, "sphere", {"radius": 0.0}, (), s.T)


def pair(a: Shape, b: Shape, normals: list[Vec] | None = None) -> dict[str, Any]:
    """Classify the spatial relation of two placed parts."""
    (alo, ahi), (blo, bhi) = sh.aabb(a), sh.aabb(b)
    gaps = [max(blo[i] - ahi[i], alo[i] - bhi[i]) for i in range(3)]
    box_gap = max(gaps)
    out: dict[str, Any] = {"aabb_overlap": box_gap < -CONTACT, "aabb_gap": box_gap}
    if b.kind == "hollow_box" and a.kind != "hollow_box":
        return {**out, **_vs_hollow(a, b)}
    if a.kind == "hollow_box" and b.kind != "hollow_box":
        return {**out, **_vs_hollow(b, a)}
    exact = a.exact_convex and b.exact_convex
    if a.kind == "hollow_box" and b.kind == "hollow_box":
        for x, y in ((a, b), (b, a)):
            m = box_margin(_outer(x), y, cavity=True)
            if m >= -CONTACT:
                return {
                    **out,
                    "outcome": "touching" if m <= CONTACT else "separated",
                    "relation": "inside_cavity",
                    "method": "cavity_margin",
                    "distance": [max(m, 0.0), max(m, 0.0)],
                    "exact": True,
                }
        a, b, exact = _outer(a), _outer(b), False
    d = distance(a, b)
    if d["lower"] > CONTACT:
        return {
            **out,
            "outcome": "separated",
            "relation": "apart",
            "method": "gjk",
            "distance": [d["lower"], d["upper"] if exact else None],
            "exact": exact,
            "iterations": d["iterations"],
        }
    gap, complete = separating_axis(a, b, normals)
    if gap >= -CONTACT:
        return {
            **out,
            "outcome": "touching",
            "relation": "contact",
            "method": "separating_plane",
            "distance": [0.0, 0.0],
            "exact": True,
        }
    if exact and (complete or _contains_centre(a, b)):
        return {
            **out,
            "outcome": "overlapping",
            "relation": "interference",
            "method": "separating_axis_theorem" if complete else "interior_point",
            "distance": [0.0, 0.0],
            "exact": True,
            "penetration_lower_bound": -gap if complete else None,
        }
    p = witness(a, b)
    if p is not None:
        return {
            **out,
            "outcome": "overlapping",
            "relation": "interference",
            "method": "interior_point",
            "distance": [0.0, 0.0],
            "exact": True,
            "witness_m": list(p),
        }
    if a.kind == "sphere" or b.kind == "sphere":
        s, o = (a, b) if a.kind == "sphere" else (b, a)
        dc = distance(_point(s), o)
        if o.exact_convex and dc["upper"] < s.d["radius"] - CONTACT:
            return {
                **out,
                "outcome": "overlapping",
                "relation": "interference",
                "method": "sphere_centre_distance",
                "distance": [0.0, 0.0],
                "exact": True,
                "penetration_lower_bound": s.d["radius"] - dc["upper"],
            }
    if exact:
        depth = depth_upper_bound(a, b, normals)
        proven = depth_lower_bound(a, b, depth) if depth > CONTACT else 0.0
        if proven > CONTACT:
            return {
                **out,
                "outcome": "overlapping",
                "relation": "interference",
                "method": "gjk_minkowski_octahedron",
                "distance": [0.0, 0.0],
                "exact": True,
                "penetration_lower_bound": proven,
                "penetration_upper_bound": depth,
            }
        if depth <= CONTACT:  # the true depth is no larger: they touch within tolerance
            return {
                **out,
                "outcome": "touching",
                "relation": "contact",
                "method": "gjk+depth_bound",
                "distance": [0.0, 0.0],
                "exact": True,
                "penetration_upper_bound": depth,
            }
        return {
            **out,
            "outcome": "overlap_suspected",
            "relation": "unresolved",
            "method": "gjk",
            "distance": [0.0, 0.0],
            "exact": False,
            "penetration_upper_bound": depth,
            "note": "the shapes are not apart, and no interior point was found; their "
            "penetration is at most the bound given",
        }
    return {
        **out,
        "outcome": "overlap_suspected",
        "relation": "unresolved",
        "method": "gjk_hulls",
        "distance": [0.0, 0.0],
        "exact": False,
        "note": "the convex hulls intersect; exact interference was not established",
    }


def contained(part: Shape, env: Shape) -> dict[str, Any]:
    """Whether ``part`` lies inside ``env`` (a box, or a hollow box's cavity)."""
    if env.kind not in ("box", "hollow_box"):
        return {
            "status": "not_checkable",
            "reason": f"containment in a {env.kind} is not supported",
        }
    m = box_margin(part, env, cavity=env.kind == "hollow_box")
    return {
        "status": "inside" if m >= -CONTACT else "outside",
        "margin": m,
        "exact": part.exact_convex or part.kind == "hollow_box",
        "method": "support_function_margin",
    }
