"""Helpers shared by the detailed designs: placements and the list of placed parts."""

from __future__ import annotations

import hashlib
import math
from typing import Any

from vector.forge.designs import DesignPart
from vector.forge.library import get as component
from vector.forge.library.build import build_shared

Mat = tuple[float, ...]  # row-major 3x4
ONE: Mat = (1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0)


def mul(a: Mat, b: Mat) -> Mat:
    out: list[float] = []
    for i in range(3):
        r = a[4 * i : 4 * i + 4]
        out += [sum(r[k] * b[4 * k + j] for k in range(3)) for j in range(3)]
        out.append(sum(r[k] * b[4 * k + 3] for k in range(3)) + r[3])
    return tuple(out)


def turn_z(deg: float) -> Mat:
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return (c, -s, 0.0, 0.0, s, c, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0)


def turn_y(deg: float) -> Mat:
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return (c, 0.0, s, 0.0, 0.0, 1.0, 0.0, 0.0, -s, 0.0, c, 0.0)


def shift(x: float, y: float, z: float) -> Mat:
    return (1.0, 0.0, 0.0, x, 0.0, 1.0, 0.0, y, 0.0, 0.0, 1.0, z)


def point(m: Mat, p: tuple[float, float, float]) -> tuple[float, float, float]:
    x, y, z = (sum(m[4 * i + k] * p[k] for k in range(3)) + m[4 * i + 3] for i in range(3))
    return x, y, z


def moved(cq: Any, shape: Any, m: Mat) -> Any:
    from OCP.gp import gp_Trsf

    t = gp_Trsf()
    t.SetValues(*m)
    return shape.moved(cq.Location(t))


class Builder:
    """The placed parts of one design; copies share their solid, mesh and mass properties."""

    def __init__(self, name: str, p: dict[str, float]) -> None:
        import cadquery as cq

        self.cq, self.p = cq, p
        self.parts: list[DesignPart] = []
        self.n: dict[str, int] = {}
        text = ";".join(f"{k}={p[k]:.6g}" for k in sorted(p))
        self.shapes: dict[str, list[Any]] = {}
        self.key = f"{name}-" + hashlib.sha256(text.encode()).hexdigest()[:12]

    def put(
        self, kind: str, link: str, shape: Any, material: str, m: Mat, density: float, name: str
    ) -> None:
        """One copy of a part of our own. Copies of the same solid share their mesh and mass
        properties; another solid under the same ``kind`` gets its own."""
        known = self.shapes.setdefault(kind, [])
        n = next((i for i, q in enumerate(known) if q is shape), len(known))
        if n == len(known):
            known.append(shape)
        self.parts.append(
            DesignPart(name, link, moved(self.cq, shape, m), material, kind, density,
                       local=shape, placement=m, mesh_key=f"{self.key}/{kind}/{n}")
        )  # fmt: skip

    def lib(self, cid: str, m: Mat, links: dict[str, str], link: str, **over: float) -> None:
        """One library component; ``links`` gives a piece (the horn of a servo) another link."""
        comp = component(cid)
        self.n[cid] = k = self.n.get(cid, 0) + 1
        key = cid + "".join(f";{a}={over[a]:g}" for a in sorted(over))
        for sub, shape, mat in build_shared(cid, **over):
            self.parts.append(
                DesignPart(f"{cid}_{k}/{sub}", links.get(sub, link), moved(self.cq, shape, m),
                           mat, cid, None, comp.mass_g, cid,
                           local=shape, placement=m, mesh_key=f"{key}/{sub}")
            )  # fmt: skip
