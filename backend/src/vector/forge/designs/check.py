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


def posed(design: Design, angles: dict[str, float]) -> list[tuple[Any, Any, Any]]:
    """(part, posed shape, bounding box) for every part at the given joint angles (degrees)."""
    import cadquery as cq

    chains = _chains(design)
    out = []
    for p in design.parts:
        s = p.shape
        for j in chains[p.link]:
            a = angles.get(j.name, 0.0)
            if a:
                o = cq.Vector(*j.origin)
                s = s.rotate(o, o + cq.Vector(*j.axis), a)
        out.append((p, s, s.BoundingBox()))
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
) -> list[tuple[str, str, float]]:
    found = []
    for (p, s, bb), (q, t, cc) in itertools.combinations(posed(design, angles), 2):
        if p.link == q.link or not _overlap(bb, cc):
            continue
        try:
            v = s.intersect(t).Volume()
        except Exception:  # a failed boolean is reported, never silently passed
            v = math.inf
        if v > tol_mm3:
            found.append((p.name, q.name, round(v, 1) if math.isfinite(v) else -1.0))
    return found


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
