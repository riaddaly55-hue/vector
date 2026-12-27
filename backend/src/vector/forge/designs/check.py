"""Interference checks for detailed designs: exact B-rep intersections between parts of
different links at joint poses (OpenCascade boolean common, bounding-box prefilter).

Parts of the same link are one rigid body and are not compared (a screw seated in its housing is
intended contact). A pair counts as interfering when the common volume exceeds ``tol_mm3``.
Contact with the base plate below the table top is reported separately as a workspace limit.
"""

from __future__ import annotations

import itertools
import math
import random
from dataclasses import dataclass
from typing import Any

from vector.forge.designs import Design


def _chains(design: Design) -> dict[str, list[Any]]:
    by_child = {j.child: j for j in design.joints}
    chains: dict[str, list[Any]] = {}
    for link in design.links:
        chain, x = [], link
        while x in by_child:
            chain.append(by_child[x])
            x = by_child[x].parent
        chains[link] = chain  # own joint first, then towards the base
    return chains


Mat = tuple[float, ...]  # row-major 3x4
_ONE: Mat = (1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0)


@dataclass(frozen=True)
class Box:
    """A box around a posed part; it may be larger than the part, never smaller."""

    xmin: float
    xmax: float
    ymin: float
    ymax: float
    zmin: float
    zmax: float


def _mul(a: Mat, b: Mat) -> Mat:
    out: list[float] = []
    for i in range(3):
        r = a[4 * i : 4 * i + 4]
        out += [sum(r[k] * b[4 * k + j] for k in range(3)) for j in range(3)]
        out.append(sum(r[k] * b[4 * k + 3] for k in range(3)) + r[3])
    return tuple(out)


def _about(origin: tuple[float, ...], axis: tuple[float, ...], deg: float) -> Mat:
    """Rotation about the line through ``origin`` along ``axis``."""
    n = math.sqrt(sum(v * v for v in axis))
    x, y, z = (v / n for v in axis)
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    k = 1 - c
    r = (
        (c + x * x * k, x * y * k - z * s, x * z * k + y * s),
        (y * x * k + z * s, c + y * y * k, y * z * k - x * s),
        (z * x * k - y * s, z * y * k + x * s, c + z * z * k),
    )
    out: list[float] = []
    for i in range(3):
        out += [*r[i], origin[i] - sum(r[i][q] * origin[q] for q in range(3))]
    return tuple(out)


def link_poses(design: Design, angles: dict[str, float]) -> dict[str, Mat]:
    """Where each link stands, as a transform from its place at the zero pose."""
    angles = design.pose(angles)
    out: dict[str, Mat] = {}
    for link, chain in _chains(design).items():
        m = _ONE
        for j in chain:  # own joint first, then towards the base
            m = _mul(_about(j.origin, j.axis, angles.get(j.name, 0.0)), m)
        out[link] = m
    return out


def _box(b: Any, m: Mat) -> Box:
    """The box around a box that was moved."""
    v: list[float] = []
    for i in range(3):
        ends = [
            sorted((m[4 * i + k] * lo, m[4 * i + k] * hi))
            for k, (lo, hi) in enumerate(((b.xmin, b.xmax), (b.ymin, b.ymax), (b.zmin, b.zmax)))
        ]
        v += [m[4 * i + 3] + sum(e[0] for e in ends), m[4 * i + 3] + sum(e[1] for e in ends)]
    return Box(*v)


def posed(design: Design, angles: dict[str, float]) -> list[tuple[Any, Any, Any]]:
    """(part, posed shape, box around it) for every part at the given joint angles (degrees)."""
    import cadquery as cq
    from OCP.gp import gp_Trsf

    where = link_poses(design, angles)
    places = {}
    for link, m in where.items():
        t = gp_Trsf()
        t.SetValues(*m)
        places[link] = cq.Location(t)
    boxes: dict[str, Any] = {}
    out = []
    for p in design.parts:
        m = where[p.link]
        if p.local is not None and p.placement is not None and p.mesh_key:
            if p.mesh_key not in boxes:
                boxes[p.mesh_key] = p.local.BoundingBox()
            box = _box(boxes[p.mesh_key], _mul(m, p.placement))
        else:
            box = _box(p.shape.BoundingBox(), m)
        out.append((p, p.shape.moved(places[p.link]), box))
    return out


def _overlap(a: Any, b: Any) -> bool:
    return bool(
        a.xmin < b.xmax
        and b.xmin < a.xmax
        and a.ymin < b.ymax
        and b.ymin < a.ymax
        and a.zmin < b.zmax
        and b.zmin < a.zmax
    )


def clashes(
    design: Design,
    angles: dict[str, float],
    tol_mm3: float = 0.5,
    known: dict[Any, float] | None = None,
) -> list[tuple[str, str, float]]:
    """Pairs of parts that share volume. ``known`` keeps results between the frames of a motion:
    two parts that stand to each other as in an earlier frame are not cut again."""
    found = []
    where = link_poses(design, angles)
    for (p, s, bb), (q, t, cc) in itertools.combinations(posed(design, angles), 2):
        if p.link == q.link or not _overlap(bb, cc):
            continue
        key = None
        if known is not None:
            key = (p.name, q.name, _relative(where[p.link], where[q.link]))
            if key in known:
                if known[key] > tol_mm3:
                    found.append((p.name, q.name, known[key]))
                continue
        try:
            v = s.intersect(t).Volume()
        except Exception:  # a failed boolean is reported, never silently passed
            v = math.inf
        v = round(v, 1) if math.isfinite(v) and v > tol_mm3 else (0.0 if v <= tol_mm3 else -1.0)
        if key is not None and known is not None:
            known[key] = v if v >= 0 else math.inf
        if v:
            found.append((p.name, q.name, v))
    return found


def pins_off(design: Design, angles: dict[str, float]) -> list[tuple[str, float]]:
    """Pins that would be out of their hole: name and distance of the axes, mm."""
    where = link_poses(design, angles)
    out = []
    for p in design.pins:
        a, b = (_apply(where[k], p.at) for k in (p.link_a, p.link_b))
        off = math.dist(a, b)
        if off > p.play:
            out.append((p.name, round(off, 3)))
    return out


def _apply(m: Mat, p: tuple[float, float, float]) -> tuple[float, ...]:
    return tuple(sum(m[4 * i + k] * p[k] for k in range(3)) + m[4 * i + 3] for i in range(3))


def _relative(a: Mat, b: Mat) -> tuple[float, ...]:
    """Where b stands as seen from a."""
    r = [a[4 * i + k] for k in range(3) for i in range(3)]  # transposed
    d = [b[4 * i + 3] - a[4 * i + 3] for i in range(3)]
    out: list[float] = []
    for i in range(3):
        row = r[3 * i : 3 * i + 3]
        out += [sum(row[k] * b[4 * k + j] for k in range(3)) for j in range(3)]
        out.append(sum(row[k] * d[k] for k in range(3)))
    return tuple(round(v, 6) + 0.0 for v in out)


def at_time(keys: list[dict[str, Any]], t: float) -> dict[str, float]:
    """The pose of a keyed motion at time t, eased between keys as the studio plays it."""
    if t <= keys[0]["t"]:
        return dict(keys[0]["angles"])
    for a, b in itertools.pairwise(keys):
        if t <= b["t"]:
            u = 0.5 - 0.5 * math.cos(math.pi * (t - a["t"]) / max(b["t"] - a["t"], 1e-9))
            names = a["angles"].keys() | b["angles"].keys()
            return {n: a["angles"].get(n, 0.0) * (1 - u) + b["angles"].get(n, 0.0) * u
                    for n in names}  # fmt: skip
    return dict(keys[-1]["angles"])


def motion(design: Design, keys: list[dict[str, Any]], times: list[float]) -> dict[str, Any]:
    """The frames of a motion in which parts of different links share volume, or the pin of a
    linkage is out of its hole."""
    known: dict[Any, float] = {}
    hits, loose = [], []
    for t in times:
        angles = at_time(keys, t)
        if pairs := clashes(design, angles, known=known):
            hits.append({"t": round(t, 3), "pairs": pairs[:5]})
        if off := pins_off(design, angles):
            loose.append({"t": round(t, 3), "pins": off[:5]})
    return {"pins": len(design.pins), "frames_with_loose_pins": len(loose), "loose": loose[:5],
            "frames": len(times), "frames_with_clashes": len(hits), "failures": hits[:5],
            "pairs_cut": len(known)}  # fmt: skip


def sweep(
    design: Design,
    *,
    step_deg: float = 15.0,
    random_poses: int = 0,
    seed: int = 5,
    corners: bool = False,
) -> dict[str, Any]:
    """Each joint through its whole range (others at zero), optional corner combinations of the
    coupled joints and random allowed poses. Returns counts and the first failures."""
    poses: list[dict[str, float]] = [{}]
    for j in design.joints:
        n = max(2, int((j.upper - j.lower) / step_deg) + 1)
        poses += [{j.name: j.lower + (j.upper - j.lower) * k / (n - 1)} for k in range(n)]
    if corners:
        coupled = sorted(
            {n for names, _, _ in design.coupled for n in names}
            | {j.name for j in design.joints if j.name in ("J5",)}
        )
        js = {j.name: j for j in design.joints}
        for combo in itertools.product(*[(js[n].lower, 0.0, js[n].upper) for n in coupled]):
            poses.append(dict(zip(coupled, combo, strict=True)))
    rng = random.Random(seed)  # noqa: S311 - reproducible sampling, not cryptography
    tries = 0
    while random_poses and tries < random_poses * 20:
        tries += 1
        a = {j.name: rng.uniform(j.lower, j.upper) for j in design.joints}
        if design.allowed(a):
            poses.append(a)
            random_poses -= 1
    poses = [p for p in poses if design.allowed(p)]
    self_hits, floor_hits = [], []
    for a in poses:
        hits = clashes(design, a)
        self_ = [h for h in hits if "base_plate" not in (h[0], h[1])]
        if self_:
            self_hits.append({"angles": {k: round(v, 1) for k, v in a.items()}, "pairs": self_[:3]})
        elif hits:
            floor_hits.append({"angles": {k: round(v, 1) for k, v in a.items()}})
    return {
        "poses": len(poses),
        "self_collisions": len(self_hits),
        "below_table": len(floor_hits),
        "failures": self_hits[:5],
        "method": "exact OpenCascade boolean common between parts of different links, "
        f"tolerance 0.5 mm3, joint steps {step_deg:g} deg",
    }
