"""Linear-elastic plane frame/truss analysis by the direct stiffness method (pure Python).

Runs inside the computation worker like every catalogue operation. Elements:

* ``bar``  - two-node axial element (``EA/L``), pin-ended: no bending stiffness;
* ``beam`` - two-node Euler-Bernoulli frame element (axial ``EA/L`` and cubic Hermite bending
  ``EI``); uniform distributed loads enter as consistent (fixed-end) nodal loads, so nodal
  displacements, end forces and the internal moment along the member are exact within
  Euler-Bernoulli small-displacement theory (no shear deformation, no second-order effects).

Rotations of nodes that no beam element touches have no stiffness and are not unknowns.
The reduced stiffness matrix is ordered by reverse Cuthill-McKee, stored as a symmetric band
and factorised by Cholesky (``vector.simulation.linalg``); a non-positive pivot means the
structure is a mechanism (insufficiently supported or internally unstable).

Verification (vocabulary of ``vector.scientific.verify``):

* ``residual``  - the solved displacements satisfy ``K u = F`` at every free degree of freedom
  (full: for these element types the discrete model is the exact beam-theory solution);
* ``invariant`` - global static equilibrium: the reactions balance the applied loads in x, y
  and moment, with the load resultants computed directly from the loads (not from the
  assembled vector) (partial: one property of the solution);
* ``analytical_comparison`` - when the model is a textbook case (cantilever with a tip load or
  a uniform load, simply supported beam with a uniform load or a central point load, axial
  bar), the nodal deflections and the maximum moment against the closed-form solutions
  (full).
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from itertools import pairwise
from typing import Any

from vector.scientific.errors import ComputeError
from vector.scientific.limits import ComputeLimits
from vector.scientific.ops import OpResult
from vector.scientific.verify import Check
from vector.simulation.linalg import (
    Band,
    Cholesky,
    NotPositiveDefinite,
    factor_cost,
    rcm_order,
    solve_cost,
)
from vector.simulation.structural_spec import UNITS, StructuralSpec

SIG = 12
EQUILIBRIUM_TOL = 1e-8  # relative to the load scale
RESIDUAL_TOL = 1e-8
STRESS_SAMPLES = 41  # points along a member at which the combined stress is evaluated
DOF = ("ux", "uy", "rz")


@dataclass(frozen=True)
class Caps:
    nodes: int
    elements: int
    work: int  # multiply-adds of the factorisation


def caps(limits: ComputeLimits) -> Caps:
    if limits.profile == "low_memory":
        return Caps(nodes=150, elements=300, work=20_000_000)
    return Caps(nodes=300, elements=600, work=60_000_000)


def _r(v: float) -> float:
    return float(f"{v:.{SIG}g}") if math.isfinite(v) else v


@dataclass
class _Elem:
    id: str
    type: str
    i: int
    j: int
    length: float
    c: float
    s: float
    E: float
    A: float
    I: float  # noqa: E741 - the conventional symbol for the second moment of area
    fibre: float | None
    yield_strength: float | None
    wx: float = 0.0  # uniform local load along the member, N/m
    wy: float = 0.0  # uniform local transverse load, N/m
    k_local: list[list[float]] = field(default_factory=list)

    def transform(self, v: list[float]) -> list[float]:
        """global -> local for a 6-vector (u, v, r at both ends)."""
        c, s = self.c, self.s
        return [
            c * v[0] + s * v[1],
            -s * v[0] + c * v[1],
            v[2],
            c * v[3] + s * v[4],
            -s * v[3] + c * v[4],
            v[5],
        ]

    def to_global(self, v: list[float]) -> list[float]:
        c, s = self.c, self.s
        return [
            c * v[0] - s * v[1],
            s * v[0] + c * v[1],
            v[2],
            c * v[3] - s * v[4],
            s * v[3] + c * v[4],
            v[5],
        ]

    def equivalent_local(self) -> list[float]:
        """Consistent nodal loads of the uniform load (forces the load puts on the nodes)."""
        L, wx, wy = self.length, self.wx, self.wy
        return [wx * L / 2, wy * L / 2, wy * L * L / 12, wx * L / 2, wy * L / 2, -wy * L * L / 12]


def _local_stiffness(e: _Elem) -> list[list[float]]:
    L, E, A, I = e.length, e.E, e.A, e.I  # noqa: E741
    k = [[0.0] * 6 for _ in range(6)]
    a = E * A / L
    k[0][0] = k[3][3] = a
    k[0][3] = k[3][0] = -a
    if e.type == "beam":
        b1, b2, b3, b4 = 12 * E * I / L**3, 6 * E * I / L**2, 4 * E * I / L, 2 * E * I / L
        k[1][1] = k[4][4] = b1
        k[1][4] = k[4][1] = -b1
        k[1][2] = k[2][1] = k[1][5] = k[5][1] = b2
        k[2][4] = k[4][2] = k[4][5] = k[5][4] = -b2
        k[2][2] = k[5][5] = b3
        k[2][5] = k[5][2] = b4
    return k


def _global_stiffness(e: _Elem) -> list[list[float]]:
    kl = e.k_local
    # K = T^T k T, computed column by column
    cols = []
    for col in range(6):
        unit = [0.0] * 6
        unit[col] = 1.0
        local = e.transform(unit)
        kc = [sum(kl[r][m] * local[m] for m in range(6)) for r in range(6)]
        cols.append(e.to_global(kc))
    return [[cols[c][r] for c in range(6)] for r in range(6)]


def _matvec6(k: list[list[float]], v: list[float]) -> list[float]:
    return [sum(k[r][m] * v[m] for m in range(6)) for r in range(6)]


def _build(spec: StructuralSpec) -> tuple[list[str], dict[str, tuple[float, float]], list[_Elem]]:
    node_ids = [n.id for n in spec.nodes]
    index = {n: k for k, n in enumerate(node_ids)}
    where = {n.id: (n.x, n.y) for n in spec.nodes}
    mats = {m.id: m for m in spec.materials}
    secs = {s.id: s for s in spec.sections}
    elems: list[_Elem] = []
    for e in spec.elements:
        (x1, y1), (x2, y2) = where[e.start], where[e.end]
        L = math.hypot(x2 - x1, y2 - y1)
        m, sec = mats[e.material], secs[e.section]
        el = _Elem(
            id=e.id,
            type=e.type,
            i=index[e.start],
            j=index[e.end],
            length=L,
            c=(x2 - x1) / L,
            s=(y2 - y1) / L,
            E=m.elastic_modulus,
            A=sec.area,
            I=sec.second_moment,
            fibre=sec.extreme_fibre,
            yield_strength=m.yield_strength,
        )
        el.k_local = _local_stiffness(el)
        elems.append(el)
    by_id = {e.id: e for e in elems}
    for d in spec.distributed_loads:
        el = by_id[d.element]
        if d.direction == "local_x":
            el.wx += d.w
        elif d.direction == "local_y":
            el.wy += d.w
        elif d.direction == "global_x":
            el.wx += el.c * d.w
            el.wy += -el.s * d.w
        else:  # global_y
            el.wx += el.s * d.w
            el.wy += el.c * d.w
    return node_ids, where, elems


def _member_forces(e: _Elem, q: list[float]) -> dict[str, Any]:
    """Internal forces along a member from its local end forces ``q`` (forces the nodes
    exert on the member). Axial force tension-positive; bending moment positive when it
    compresses the member's local +y side (sagging for a member drawn left to right)."""
    L = e.length

    def axial(s: float) -> float:
        return -q[0] - e.wx * s

    def moment(s: float) -> float:
        return -q[2] + q[1] * s + e.wy * s * s / 2

    pts = [L * k / (STRESS_SAMPLES - 1) for k in range(STRESS_SAMPLES)]
    if e.wy and 0 < -q[1] / e.wy < L:
        pts.append(-q[1] / e.wy)
    moments = [moment(s) for s in pts] if e.type == "beam" else [0.0]
    axials = [axial(s) for s in pts]
    mmax = max(moments, key=abs)
    nmax = max(axials, key=abs)
    stress: float | None
    if e.type == "bar":
        stress = abs(nmax) / e.A
    elif e.fibre is not None:
        stress = max(abs(axial(s)) / e.A + abs(moment(s)) * e.fibre / e.I for s in pts)
    else:
        stress = None
    out: dict[str, Any] = {
        "type": e.type,
        "length": _r(L),
        "axial_force_start": _r(axial(0.0)),
        "axial_force_end": _r(axial(L)),
        "max_abs_axial_force": _r(abs(nmax)),
        "state": "tension" if nmax > 0 else "compression" if nmax < 0 else "unloaded",
    }
    if e.type == "beam":
        out |= {
            "shear_start": _r(q[1]),
            "shear_end": _r(-q[4]),
            "moment_start": _r(moment(0.0)),
            "moment_end": _r(moment(L)),
            "max_abs_moment": _r(abs(mmax)),
            "max_moment_at": _r(pts[moments.index(mmax)]),
        }
    out["max_stress"] = None if stress is None else _r(stress)
    sf = None
    if stress is not None and e.yield_strength is not None:
        sf = math.inf if stress == 0 else e.yield_strength / stress
    out["safety_factor"] = None if sf is None else (_r(sf) if math.isfinite(sf) else None)
    compression = min(axials)
    if compression < 0 and e.I > 0:
        pcr = math.pi**2 * e.E * e.I / L**2
        out["euler_buckling_load"] = _r(pcr)
        out["buckling_factor"] = _r(pcr / -compression)
    return out


def _line_case(
    spec: StructuralSpec, elems: list[_Elem], where: dict[str, tuple[float, float]]
) -> dict[str, Any] | None:
    """The member chain, if the model is a straight chain of elements along global x."""
    ys = {round(y, 12) for _, y in where.values()}
    if len(ys) != 1 or len(elems) != len(where) - 1:
        return None
    order = sorted(where, key=lambda n: where[n][0])
    pos = {n: k for k, n in enumerate(order)}
    ids = [n.id for n in spec.nodes]
    for e in elems:
        if abs(pos[ids[e.i]] - pos[ids[e.j]]) != 1:
            return None
    x0 = where[order[0]][0]
    return {"order": order, "x0": x0, "L": where[order[-1]][0] - x0}


def _textbook(
    spec: StructuralSpec,
    elems: list[_Elem],
    where: dict[str, tuple[float, float]],
    disp: dict[str, list[float]],
    members: dict[str, dict[str, Any]],
) -> list[tuple[Check, dict[str, Any]]]:
    line = _line_case(spec, elems, where)
    if line is None:
        return []
    order, x0, L = line["order"], line["x0"], line["L"]
    sup = {s.node: s for s in spec.supports}
    ends = (order[0], order[-1])
    tol = spec.analytic_tolerance
    point = [p for p in spec.point_loads if p.fx or p.fy or p.mz]
    dist = [d for d in spec.distributed_loads if d.w]
    results: list[tuple[Check, dict[str, Any]]] = []

    def compare(
        case: str, formula: str, comp: int, expected: dict[str, float], moment: float | None
    ) -> None:
        scale = max((abs(v) for v in expected.values()), default=0.0)
        err = max(abs(disp[n][comp] - v) for n, v in expected.items())
        rel = err / scale if scale else err
        ok = rel <= tol
        info: dict[str, Any] = {
            "case": case,
            "formula": formula,
            "max_abs_deflection_analytic": _r(scale),
            "max_abs_deflection_computed": _r(max(abs(disp[n][comp]) for n in expected)),
            "max_abs_difference": _r(err),
            "relative_difference": _r(rel),
            "tolerance": tol,
        }
        detail = f"{case}: max nodal deflection difference {err:.3e} ({rel:.2e} relative)"
        if moment is not None:
            mfe = max(abs(m.get("max_abs_moment") or 0.0) for m in members.values())
            mrel = abs(mfe - abs(moment)) / abs(moment) if moment else abs(mfe)
            info |= {
                "max_abs_moment_analytic": _r(abs(moment)),
                "max_abs_moment_computed": _r(mfe),
                "moment_relative_difference": _r(mrel),
            }
            ok = ok and mrel <= tol
            detail += f"; max moment {mfe:.6g} vs {abs(moment):.6g} ({mrel:.2e} relative)"
        info["outcome"] = "passed" if ok else "failed"
        results.append(
            (
                Check(
                    method="analytical_comparison",
                    kind="numerical",
                    outcome="passed" if ok else "failed",
                    coverage="full",
                    detail=detail[:1000],
                    residual=rel,
                    tolerance=tol,
                ),
                info,
            )
        )

    # --- axial bar (chain of bars/beams along x), one end held in x, axial load at the other
    if not dist and len(point) == 1 and point[0].fy == 0 and point[0].mz == 0:
        p = point[0]
        if p.node in ends:
            other = ends[1] if p.node == ends[0] else ends[0]
            held = [n for n, s in sup.items() if s.ux]
            if held == [other]:
                flex = sum(e.length / (e.E * e.A) for e in elems)
                exp: dict[str, float] = {}
                acc = 0.0
                walk = order if other == order[0] else list(reversed(order))
                exp[walk[0]] = 0.0
                for a, b in pairwise(walk):
                    e = next(
                        el for el in elems if {spec.nodes[el.i].id, spec.nodes[el.j].id} == {a, b}
                    )
                    acc += e.length / (e.E * e.A)
                    exp[b] = p.fx * acc
                compare(
                    "axial bar, end load",
                    f"delta = P * sum(L_i/(E_i A_i)) = {p.fx:.6g} * {flex:.6g}",
                    0,
                    exp,
                    None,
                )
                return results

    beams = all(e.type == "beam" for e in elems)
    if not beams or len({(e.E, e.I) for e in elems}) != 1:
        return results
    if any(p.fx or p.mz for p in point) or any(
        d.direction in ("global_x", "local_x") for d in dist
    ):
        return results
    EI = elems[0].E * elems[0].I
    # transverse intensity per element in global y (members along +x or -x)
    w_el: dict[str, float] = {e.id: 0.0 for e in elems}
    for d in dist:
        e = next(el for el in elems if el.id == d.element)
        w_el[d.element] += d.w if d.direction == "global_y" else d.w * e.c
    uniform = dist and len({round(v, 12) for v in w_el.values()}) == 1
    w = next(iter(w_el.values())) if uniform else 0.0
    supported = set(sup)

    def full(n: str) -> bool:
        s = sup.get(n)
        return s is not None and s.ux and s.uy and s.rz

    for fixed in ends:
        free = ends[1] if fixed == ends[0] else ends[0]
        if supported == {fixed} and full(fixed):
            xi = {n: abs(where[n][0] - where[fixed][0]) for n in order}
            if not dist and len(point) == 1 and point[0].node == free:
                P = point[0].fy
                exp = {n: P * x * x * (3 * L - x) / (6 * EI) for n, x in xi.items()}
                compare(
                    "cantilever, tip point load",
                    f"tip deflection P L^3/(3 E I) = {P * L**3 / (3 * EI):.6g} m",
                    1,
                    exp,
                    P * L,
                )
            elif uniform and not point:
                exp = {
                    n: w * x * x * (6 * L * L - 4 * L * x + x * x) / (24 * EI)
                    for n, x in xi.items()
                }
                compare(
                    "cantilever, uniform load",
                    f"tip deflection w L^4/(8 E I) = {w * L**4 / (8 * EI):.6g} m",
                    1,
                    exp,
                    w * L * L / 2,
                )
            return results
    a, b = ends
    sa, sb = sup.get(a), sup.get(b)
    simply = (
        supported == {a, b}
        and sa is not None
        and sb is not None
        and sa.uy
        and sb.uy
        and not sa.rz
        and not sb.rz
        and (sa.ux or sb.ux)
    )
    if simply:
        xi = {n: where[n][0] - x0 for n in order}
        if uniform and not point:
            exp = {n: w * x * (L**3 - 2 * L * x * x + x**3) / (24 * EI) for n, x in xi.items()}
            compare(
                "simply supported beam, uniform load",
                f"midspan deflection 5 w L^4/(384 E I) = {5 * w * L**4 / (384 * EI):.6g} m",
                1,
                exp,
                w * L * L / 8,
            )
        elif not dist and len(point) == 1 and abs(xi[point[0].node] - L / 2) <= 1e-9 * L:
            P = point[0].fy
            exp = {
                n: P * min(x, L - x) * (3 * L * L - 4 * min(x, L - x) ** 2) / (48 * EI)
                for n, x in xi.items()
            }
            compare(
                "simply supported beam, central point load",
                f"midspan deflection P L^3/(48 E I) = {P * L**3 / (48 * EI):.6g} m",
                1,
                exp,
                P * L / 4,
            )
    return results


def run(spec: StructuralSpec, limits: ComputeLimits) -> OpResult:
    cap = caps(limits)
    if len(spec.nodes) > cap.nodes:
        raise ComputeError(
            "limit_exceeded",
            f"{len(spec.nodes)} nodes; the limit is {cap.nodes}",
            nodes=len(spec.nodes),
        )
    if len(spec.elements) > cap.elements:
        raise ComputeError(
            "limit_exceeded",
            f"{len(spec.elements)} elements; the limit is {cap.elements}",
            elements=len(spec.elements),
        )
    t_start = time.perf_counter()
    node_ids, where, elems = _build(spec)
    nn = len(node_ids)
    has_beam = [False] * nn
    for e in elems:
        if e.type == "beam":
            has_beam[e.i] = has_beam[e.j] = True
    restrained = [[False, False, not has_beam[k]] for k in range(nn)]
    unused_rotation = [node_ids[k] for k in range(nn) if not has_beam[k]]
    index = {n: k for k, n in enumerate(node_ids)}
    for s in spec.supports:
        k = index[s.node]
        restrained[k][0] |= s.ux
        restrained[k][1] |= s.uy
        restrained[k][2] |= s.rz
    for p in spec.point_loads:
        if p.mz and not has_beam[index[p.node]]:
            raise ComputeError(
                "invalid_request",
                f"a moment is applied at node {p.node!r}, which no beam element connects: "
                "pin-ended bars cannot carry it",
            )
    # load vector: point loads plus consistent loads of distributed loads
    F_point = [0.0] * (3 * nn)
    for p in spec.point_loads:
        k = index[p.node]
        F_point[3 * k] += p.fx
        F_point[3 * k + 1] += p.fy
        F_point[3 * k + 2] += p.mz
    F = list(F_point)
    eq_global: dict[str, list[float]] = {}
    for e in elems:
        if e.wx or e.wy:
            g = e.to_global(e.equivalent_local())
            eq_global[e.id] = g
            for a, d in enumerate(_dofs(e)):
                F[d] += g[a]
    # numbering: RCM over nodes, then the free dofs in that order
    adjacency: list[set[int]] = [set() for _ in range(nn)]
    for e in elems:
        adjacency[e.i].add(e.j)
        adjacency[e.j].add(e.i)
    order = rcm_order(nn, adjacency)
    eq: dict[int, int] = {}
    for k in order:
        for c in range(3):
            if not restrained[k][c]:
                eq[3 * k + c] = len(eq)
    n = len(eq)
    if n == 0:
        raise ComputeError(
            "invalid_request", "every degree of freedom is restrained; nothing to solve"
        )
    kg = {e.id: _global_stiffness(e) for e in elems}
    band = 0
    for e in elems:
        ids = [eq[d] for d in _dofs(e) if d in eq]
        if ids:
            band = max(band, max(ids) - min(ids))
    work = factor_cost(n, band)
    if work > cap.work:
        raise ComputeError(
            "limit_exceeded",
            f"the stiffness matrix ({n} unknowns, half bandwidth {band}) needs about {work} "
            f"operations to factorise; the limit is {cap.work}",
            unknowns=n,
            bandwidth=band,
        )
    K = Band(n, band)
    for e in elems:
        ds = _dofs(e)
        ke = kg[e.id]
        for a in range(6):
            ia = eq.get(ds[a])
            if ia is None:
                continue
            for b in range(a + 1):
                ib = eq.get(ds[b])
                if ib is not None and ke[a][b]:
                    K.add(ia, ib, ke[a][b])
    # each unordered pair (a, b) of the symmetric element matrix is added once; Band.add
    # stores it in the lower triangle whatever the global numbering
    rhs = [0.0] * n
    for d, i in eq.items():
        rhs[i] = F[d]
    try:
        chol = Cholesky(K)
    except NotPositiveDefinite as exc:
        d = next(dd for dd, ii in eq.items() if ii == exc.index)
        raise ComputeError(
            "invalid_request",
            "the structure is a mechanism (insufficient supports or an internally unstable "
            f"arrangement): no unique equilibrium; the stiffness vanished at node "
            f"{node_ids[d // 3]!r} ({DOF[d % 3]})",
            reason="mechanism",
            node=node_ids[d // 3],
            dof=DOF[d % 3],
        ) from None
    u_free = chol.solve(rhs)
    if not all(math.isfinite(v) for v in u_free):
        raise ComputeError("non_finite", "the solution is not finite")
    u = [0.0] * (3 * nn)
    for d, i in eq.items():
        u[d] = u_free[i]
    # internal nodal forces, reactions and the residual
    G = [0.0] * (3 * nn)
    local_q: dict[str, list[float]] = {}
    for e in elems:
        ds = _dofs(e)
        ue = [u[d] for d in ds]
        f = _matvec6(kg[e.id], ue)
        if e.id in eq_global:
            f = [a - b for a, b in zip(f, eq_global[e.id], strict=True)]
        for a, d in enumerate(ds):
            G[d] += f[a]
        local_q[e.id] = e.transform(f)
    load_scale = max(
        [abs(v) for v in F]
        + [
            abs(d.w) * next(e.length for e in elems if e.id == d.element)
            for d in spec.distributed_loads
        ]
        + [1e-300]
    )
    residual = max((abs(G[d] - F_point[d]) for d in eq), default=0.0)
    reactions: dict[str, dict[str, float]] = {}
    R = [0.0] * (3 * nn)
    for k in range(nn):
        for c in range(3):
            d = 3 * k + c
            if restrained[k][c] and not (c == 2 and not has_beam[k]):
                R[d] = G[d] - F_point[d]
        if any(restrained[k][c] and not (c == 2 and not has_beam[k]) for c in range(3)):
            reactions[node_ids[k]] = {
                DOF[c].replace("u", "f").replace("rz", "mz"): _r(R[3 * k + c])
                for c in range(3)
                if restrained[k][c] and not (c == 2 and not has_beam[k])
            }
    # independent global equilibrium: load resultants straight from the specification
    ax = sum(p.fx for p in spec.point_loads)
    ay = sum(p.fy for p in spec.point_loads)
    am = sum(where[p.node][0] * p.fy - where[p.node][1] * p.fx + p.mz for p in spec.point_loads)
    by_id = {e.id: e for e in elems}
    for dl in spec.distributed_loads:
        e = by_id[dl.element]
        (x1, y1) = where[node_ids[e.i]]
        (x2, y2) = where[node_ids[e.j]]
        total = dl.w * e.length
        if dl.direction == "global_x":
            gx, gy = total, 0.0
        elif dl.direction == "global_y":
            gx, gy = 0.0, total
        elif dl.direction == "local_x":
            gx, gy = total * e.c, total * e.s
        else:
            gx, gy = -total * e.s, total * e.c
        xm, ym = (x1 + x2) / 2, (y1 + y2) / 2
        ax += gx
        ay += gy
        am += xm * gy - ym * gx
    rx = sum(R[3 * k] for k in range(nn))
    ry = sum(R[3 * k + 1] for k in range(nn))
    rm = sum(
        where[node_ids[k]][0] * R[3 * k + 1] - where[node_ids[k]][1] * R[3 * k] + R[3 * k + 2]
        for k in range(nn)
    )
    span = max([math.hypot(x, y) for x, y in where.values()] + [1.0])
    imbalance = [abs(ax + rx), abs(ay + ry), abs(am + rm) / span]
    eq_rel = max(imbalance) / load_scale
    members = {e.id: _member_forces(e, local_q[e.id]) for e in elems}
    displacements = {
        node_ids[k]: {
            "ux": _r(u[3 * k]),
            "uy": _r(u[3 * k + 1]),
            **({"rz": _r(u[3 * k + 2])} if has_beam[k] else {}),
        }
        for k in range(nn)
    }
    disp_lists = {node_ids[k]: u[3 * k : 3 * k + 3] for k in range(nn)}
    checks: list[Check] = [
        Check(
            method="residual",
            kind="numerical",
            outcome="passed" if residual <= RESIDUAL_TOL * load_scale else "failed",
            coverage="full",
            detail=f"max |K u - F| over {n} free degrees of freedom = {residual:.3e} N "
            f"(load scale {load_scale:.3e} N)",
            residual=residual,
            tolerance=RESIDUAL_TOL * load_scale,
        ),
        Check(
            method="invariant",
            kind="numerical",
            outcome="passed" if eq_rel <= EQUILIBRIUM_TOL else "failed",
            coverage="partial",
            detail=f"global equilibrium: sum Fx {ax + rx:.3e} N, sum Fy {ay + ry:.3e} N, sum M "
            f"{am + rm:.3e} N m (relative {eq_rel:.2e}); load resultants from the "
            "specification, reactions from the solution",
            residual=eq_rel,
            tolerance=EQUILIBRIUM_TOL,
        ),
    ]
    analytic = _textbook(spec, elems, where, disp_lists, members)
    checks.extend(c for c, _ in analytic)
    # extremes
    max_disp = max(range(nn), key=lambda k: math.hypot(u[3 * k], u[3 * k + 1]))
    stressed = {i: m["max_stress"] for i, m in members.items() if m["max_stress"] is not None}
    sfs = {i: m["safety_factor"] for i, m in members.items() if m["safety_factor"] is not None}
    warnings: list[str] = []
    no_fibre = [e.id for e in elems if e.type == "beam" and e.fibre is None]
    if no_fibre:
        warnings.append(
            "bending stress not computed for beam element(s) without extreme_fibre: "
            + ", ".join(no_fibre[:10])
        )
    no_yield = [e.id for e in elems if e.yield_strength is None]
    if no_yield:
        warnings.append("no yield_strength given: no safety factor for " + ", ".join(no_yield[:10]))
    critical = [i for i, s in sfs.items() if s is not None and s < 1]
    if critical:
        warnings.append(
            "stress exceeds the yield strength (safety factor < 1) in: " + ", ".join(critical[:10])
        )
    buckle = [i for i, m in members.items() if (m.get("buckling_factor") or math.inf) < 1]
    if buckle:
        warnings.append(
            "compression exceeds the Euler buckling load (pinned-pinned) in: "
            + ", ".join(buckle[:10])
        )
    max_rot = max((abs(u[3 * k + 2]) for k in range(nn) if has_beam[k]), default=0.0)
    if max_rot > 0.05:
        warnings.append(
            f"rotations up to {max_rot:.3g} rad: the small-displacement assumption may not hold"
        )
    output = {
        "schema": "simulation.structural.result.v0",
        "name": spec.name,
        "units": UNITS,
        "displacements": displacements,
        "reactions": reactions,
        "members": members,
        "max": {
            "displacement": {
                "node": node_ids[max_disp],
                "value": _r(math.hypot(u[3 * max_disp], u[3 * max_disp + 1])),
            },
            "stress": (
                {
                    "element": max(stressed, key=lambda i: stressed[i]),
                    "value": max(stressed.values()),
                }
                if stressed
                else None
            ),
            "min_safety_factor": (
                {"element": min(sfs, key=lambda i: sfs[i]), "value": min(sfs.values())}
                if sfs
                else None
            ),
        },
        "equilibrium": {
            "applied": {"fx": _r(ax), "fy": _r(ay), "m_origin": _r(am)},
            "reactions": {"fx": _r(rx), "fy": _r(ry), "m_origin": _r(rm)},
            "relative_imbalance": _r(eq_rel),
        },
        "analytic": [info for _, info in analytic],
        "diagnostics": {
            "unknowns": n,
            "half_bandwidth": band,
            "factorisation_operations": work,
            "solve_operations": solve_cost(n, band),
            "residual": _r(residual),
            "rotation_free_nodes": unused_rotation[:50],
            "solve_ms": int((time.perf_counter() - t_start) * 1000),
        },
    }
    return OpResult(
        output=output,
        method="direct stiffness method: 2D bar and Euler-Bernoulli beam elements, consistent "
        "loads for uniform member loads, banded Cholesky factorisation (pure Python)",
        checks=checks,
        normalized={"nodes": nn, "elements": len(elems), "unknowns": n},
        assumptions=[
            "linear elastic, isotropic material; small displacements (first-order analysis)",
            "Euler-Bernoulli beams: plane sections remain plane, shear deformation neglected",
            "bars are pin-ended and carry axial force only",
            "prismatic members; loads static; supports rigid",
            "Euler buckling loads assume pinned-pinned members (effective length factor 1)",
        ],
        warnings=warnings,
        limitations=[
            "a simulation cannot independently establish that its model (geometry, supports, "
            "loads, material values) represents the real structure",
            "no second-order (P-delta) effects, plasticity, connection flexibility, local or "
            "lateral-torsional buckling, fatigue or dynamic effects",
            "maximum combined stress |N|/A + |M| c/I is evaluated at "
            f"{STRESS_SAMPLES} points along each member and at the moment extremum",
            f"output values are rounded to {SIG} significant digits",
        ],
        precision=f"direct solve in IEEE double precision; residual {residual:.2e} N",
        convergence="not_applicable",
        input_units=UNITS,
    )


def _dofs(e: _Elem) -> list[int]:
    return [3 * e.i, 3 * e.i + 1, 3 * e.i + 2, 3 * e.j, 3 * e.j + 1, 3 * e.j + 2]
