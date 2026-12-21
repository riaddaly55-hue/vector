"""Structural optimization (Directive #4 capability 3): truss sizing, 2D topology, FEA sizing.

Everything runs in the forge worker. Truss and topology problems are solved with NumPy/SciPy
(SLSQP; a sparse plane-stress Q4 finite-element model with the optimality-criteria update of
Andreassen et al., 2011). FEA sizing repeats the real gmsh + CalculiX analysis of
``vector.forge.ops.fea``.

Each result carries checks. ``verified`` is true only when every check passes:

* truss: the KKT optimality conditions at the final design, every constraint met (stress,
  displacement, area bounds), the support reactions balancing the loads, and the published
  optimum for a benchmark;
* topology: the volume constraint, convergence, a load path of solid material from every main
  load to a support (with little strain energy in void or grey material), a finite-difference
  check of the design gradient the update uses (through filter and projection) and, for the tie
  bar, the closed-form optimum C = F² L / (E h t);
* FEA sizing: the limit is met within tolerance by the final FEA run, the FEA run's own checks,
  and for the cantilever deflection limit the Timoshenko closed-form height.
"""

from __future__ import annotations

import base64
import dataclasses
import math
import time
from typing import Any

from vector.forge.catalog import JobContext, Operation, OperationError
from vector.forge.opt_spec import OptSpec, SizingSpec, TopologySpec, TrussSpec


def _check(name: str, ok: bool, detail: str) -> dict[str, Any]:
    return {"name": name, "status": "passed" if ok else "failed", "detail": detail}


# --------------------------------------------------------------------------- truss sizing


# Three-bar truss (e.g. Haftka & Gürdal, Elements of Structural Optimization): bars from
# (−L, 0), (0, 0), (L, 0) to a free node (0, −L), outer areas equal; two load cases P at ±45°
# below the horizontal; minimize volume. Optimum (L 100, P 2, σ 2): 263.8958 at A1 = A3 =
# 0.78868, A2 = 0.40825 (closed form A1 = (1 + 1/√3)/2, A2 = √(2/3)/2).
def _three_bar() -> tuple[TrussSpec, dict[str, Any]]:
    length, p = 100.0, 2.0
    c = p / math.sqrt(2.0)
    spec = TrussSpec.model_validate(
        {
            "nodes": [(-length, 0.0), (0.0, 0.0), (length, 0.0), (0.0, -length)],
            "members": [(0, 3), (1, 3), (2, 3)],
            "supports": [{"node": k, "dofs": "xy"} for k in range(3)],
            "load_cases": [
                [{"node": 3, "fx": c, "fy": -c}],
                [{"node": 3, "fx": -c, "fy": -c}],
            ],
            "youngs_modulus": 1.0,
            "density": 1.0,
            "allowable_stress": 2.0,
            "area_min": 1e-5,
            "area_max": 1.0,
            "groups": [0, 1, 0],
        }
    )
    a1 = (1 + 1 / math.sqrt(3)) / 2
    a2 = math.sqrt(2 / 3) / 2
    ref = {
        "name": "three-bar truss",
        "quantity": "minimum volume (2√2 A1 + A2) L",
        "expected": (2 * math.sqrt(2) * a1 + a2) * length,
        "expected_areas": [a1, a2, a1],
        "tolerance_pct": 0.1,
        "source": "three-bar truss, closed-form optimum (Haftka & Gürdal, 1992)",
    }
    return spec, ref


# Ten-bar truss (Venkayya, 1971): 720 × 360 in, P 100 kip down at the two free lower nodes,
# E 1e4 ksi, ρ 0.1 lb/in³, |σ| ≤ 25 ksi, A ≥ 0.1 in². With |u| ≤ 2 in the published optimum is
# 5060.85 lb at areas 30.52, 0.1, 23.20, 15.22, 0.1, 0.55, 7.46, 21.04, 21.53, 0.1 (Haftka &
# Gürdal, Elements of Structural Optimization; reproduced by the CoFE/NASTRAN 10-bar example);
# with stress limits only it is 1593.2 lb. Several methods stop at a second local optimum near
# 5076.7 lb (member 6 at its lower bound), which is why the optimizer starts from several points.
def _ten_bar() -> tuple[TrussSpec, dict[str, Any]]:
    spec = TrussSpec.model_validate(
        {
            "nodes": [(720, 360), (720, 0), (360, 360), (360, 0), (0, 360), (0, 0)],
            "members": [
                (4, 2),
                (2, 0),
                (5, 3),
                (3, 1),
                (2, 3),
                (0, 1),
                (4, 3),
                (5, 2),
                (2, 1),
                (3, 0),
            ],
            "supports": [{"node": 4, "dofs": "xy"}, {"node": 5, "dofs": "xy"}],
            "load_cases": [[{"node": 1, "fy": -100.0}, {"node": 3, "fy": -100.0}]],
            "youngs_modulus": 1e4,
            "density": 0.1,
            "allowable_stress": 25.0,
            "area_min": 0.1,
            "area_max": 50.0,
            "displacement_limit": 2.0,
        }
    )
    ref = {
        "name": "ten-bar truss (stress and displacement limits)",
        "quantity": "minimum weight (lb)",
        "expected": 5060.85,
        "expected_areas": [30.52, 0.1, 23.20, 15.22, 0.1, 0.551, 7.457, 21.04, 21.53, 0.1],
        "tolerance_pct": 0.1,
        "source": "ten-bar truss with stress and displacement limits (Venkayya, 1971); "
        "published optimum (Haftka & Gürdal, Elements of Structural Optimization)",
    }
    return spec, ref


def _truss_fem(
    spec: TrussSpec, areas: Any, *, check_rank: bool = False
) -> tuple[Any, Any, list[tuple[Any, Any, Any]]]:
    """Member lengths, direction cosines and, per load case, (displacements, stresses,
    reactions-residual)."""
    import numpy as np

    x = np.asarray(spec.nodes, dtype=float)
    n = len(x)
    ij = np.asarray(spec.members, dtype=int)
    d = x[ij[:, 1]] - x[ij[:, 0]]
    lengths = np.hypot(d[:, 0], d[:, 1])
    if np.any(lengths <= 0):
        raise OperationError("invalid_spec", "a member has zero length")
    cs = d / lengths[:, None]
    k = np.zeros((2 * n, 2 * n))
    dofs = np.stack([2 * ij[:, 0], 2 * ij[:, 0] + 1, 2 * ij[:, 1], 2 * ij[:, 1] + 1], axis=1)
    t = np.stack([-cs[:, 0], -cs[:, 1], cs[:, 0], cs[:, 1]], axis=1)
    for e in range(len(ij)):
        ke = spec.youngs_modulus * areas[e] / lengths[e] * np.outer(t[e], t[e])
        k[np.ix_(dofs[e], dofs[e])] += ke
    fixed = sorted({2 * s.node + (0 if a == "x" else 1) for s in spec.supports for a in s.dofs})
    free = np.setdiff1d(np.arange(2 * n), fixed)
    kff = k[np.ix_(free, free)]
    if check_rank and np.linalg.matrix_rank(kff) < len(free):
        raise OperationError(
            "unstable", "the truss is a mechanism (not enough members or supports)"
        )
    out = []
    for case in spec.load_cases:
        f = np.zeros(2 * n)
        for ld in case:
            f[2 * ld.node] += ld.fx
            f[2 * ld.node + 1] += ld.fy
        u = np.zeros(2 * n)
        u[free] = np.linalg.solve(kff, f[free])
        s = spec.youngs_modulus / lengths * np.einsum("ij,ij->i", t, u[dofs])
        if not (np.all(np.isfinite(u)) and np.all(np.isfinite(s))):
            raise OperationError(
                "ill_conditioned", "the truss response is not finite (check units and bounds)"
            )
        residual = k @ u - f  # nonzero only at supports (the reactions)
        out.append((u, s, residual))
    return lengths, cs, out


def _kkt_residual(f: Any, g: Any, x: Any, lo: float, hi: float) -> float:
    """Relative residual of ∇f = Σ λ ∇g_active, λ ≥ 0 (non-negative least squares), with
    constraint and bound gradients by central differences."""
    import numpy as np
    from scipy.optimize import nnls

    n = len(x)

    def grad(fun: Any) -> Any:
        cols = []
        for i in range(n):
            # never step through zero: a non-positive area is not a truss
            h = min(1e-6 * max(1.0, abs(x[i])), 0.5 * abs(x[i]))
            xp, xm = x.copy(), x.copy()
            xp[i] += h
            xm[i] -= h
            cols.append((np.atleast_1d(fun(xp)) - np.atleast_1d(fun(xm))) / (2 * h))
        return np.stack(cols, axis=-1)  # (m, n)

    gf = grad(f).reshape(-1)
    gc = grad(g)
    act = np.where(g(x) <= 1e-6)[0]
    rows = [gc[k] for k in act]
    rows += [np.eye(n)[i] for i in range(n) if x[i] <= lo * (1 + 1e-6)]
    rows += [-np.eye(n)[i] for i in range(n) if x[i] >= hi * (1 - 1e-6)]
    if not rows:
        return float(np.linalg.norm(gf) / max(np.linalg.norm(gf), 1e-12))
    _, r = nnls(np.stack(rows, axis=1), gf)
    return float(r / max(np.linalg.norm(gf), 1e-12))


def _truss(spec: TrussSpec) -> dict[str, Any]:
    import numpy as np
    from scipy.optimize import minimize

    ref: dict[str, Any] | None = None
    if spec.benchmark == "three_bar":
        spec, ref = _three_bar()
    elif spec.benchmark == "ten_bar":
        spec, ref = _ten_bar()
    elif spec.benchmark == "ten_bar_stress":
        spec, ref = _ten_bar()
        spec = spec.model_copy(update={"displacement_limit": None})
        ref = {
            **ref,
            "name": "ten-bar truss (stress limits only)",
            "expected": 1593.2,
            "expected_areas": [7.94, 0.1, 8.06, 3.94, 0.1, 0.1, 5.74, 5.57, 5.57, 0.1],
            "source": "ten-bar truss with stress limits only (Venkayya, 1971); published "
            "optimum (Haftka & Gürdal, Elements of Structural Optimization)",
        }
    m = len(spec.members)
    groups = np.asarray(spec.groups if spec.groups is not None else range(m), dtype=int)
    nvar = int(groups.max()) + 1
    if sorted(set(groups.tolist())) != list(range(nvar)):
        raise OperationError("invalid_spec", "groups must use every index from 0 upwards")
    sig_t = spec.allowable_stress
    sig_c = spec.allowable_compression or sig_t
    # a mechanism is refused once, with unit areas (the rank does not depend on the areas)
    lengths, _, _ = _truss_fem(spec, np.ones(m), check_rank=True)
    nfix = {2 * s.node + (0 if a == "x" else 1) for s in spec.supports for a in s.dofs}
    free = np.asarray([d for d in range(2 * len(spec.nodes)) if d not in nfix])

    def areas(v: Any) -> Any:
        return np.asarray(v)[groups]

    def weight(v: Any) -> float:
        return float(spec.density * lengths @ areas(v))

    def cons(v: Any) -> Any:
        _, _, res = _truss_fem(spec, areas(v))
        parts = []
        for u, s, _ in res:
            parts += [1 - s / sig_t, 1 + s / sig_c]
            if spec.displacement_limit is not None:
                ud = u[free] / spec.displacement_limit
                parts += [1 - ud, 1 + ud]
        return np.concatenate(parts)

    def sl(x0: Any) -> Any:
        return minimize(
            weight,
            x0,
            method="SLSQP",
            bounds=[(spec.area_min, spec.area_max)] * nvar,
            constraints=[{"type": "ineq", "fun": cons}],
            options={"maxiter": 1000, "ftol": 1e-12},
        )

    # several starts (sizing problems have local optima), keep the lightest feasible design,
    # then restart SLSQP from it: a clean termination there is the optimality evidence
    span = spec.area_max - spec.area_min
    starts = [spec.area_min + span * f for f in (0.05, 0.25, 0.5)]
    tries = [sl(np.full(nvar, x)) for x in starts]
    feasible = [t for t in tries if float(cons(t.x).min()) >= -1e-6] or tries
    best = min(feasible, key=lambda t: weight(t.x))
    run = sl(best.x)
    if weight(run.x) > weight(best.x) + 1e-9 * max(1.0, weight(best.x)) or float(
        cons(run.x).min()
    ) < -1e-6 <= float(cons(best.x).min()):
        run = best
    a = areas(run.x)
    _, _, res = _truss_fem(spec, a)
    worst = float(cons(run.x).min())
    kkt = _kkt_residual(weight, cons, run.x, spec.area_min, spec.area_max)
    checks = [
        _check(
            "optimality",
            kkt < 1e-4,
            f"KKT: weight gradient matched by non-negative multipliers of the active "
            f"constraints and bounds, relative residual {kkt:.1e} (< 1e-4); SLSQP restarted "
            f"from the best of {len(starts)} starts: {run.message} ({run.nit} iterations)",
        ),
        _check(
            "constraints",
            worst >= -1e-6,
            f"smallest constraint margin {worst:.3g} (stress"
            + (", displacement" if spec.displacement_limit is not None else "")
            + " limits as fractions; ≥ −1e-6)",
        ),
    ]
    # equilibrium of the solved model: no out-of-balance force at a free node, and the support
    # reactions cancel the applied loads in x and y (a consistency check of the linear solve
    # and the support bookkeeping, not an independent analysis)
    eq = 0.0
    for case, (_, _, r) in zip(spec.load_cases, res, strict=True):
        fx, fy = sum(ld.fx for ld in case), sum(ld.fy for ld in case)
        rx, ry = float(r[0::2].sum()), float(r[1::2].sum())  # residual = reactions
        scale = max(sum(abs(ld.fx) + abs(ld.fy) for ld in case), 1e-12)
        eq = max(eq, math.hypot(rx + fx, ry + fy) / scale, float(np.abs(r[free]).max()) / scale)
    checks.append(
        _check(
            "equilibrium",
            eq < 1e-8,
            f"free-node residual and support reactions vs applied loads: {eq:.2e} of the load",
        )
    )
    reference = None
    w = weight(run.x)
    if ref is not None:
        diff = 100 * (w - ref["expected"]) / ref["expected"]
        reference = {**ref, "computed": w, "difference_pct": diff, "computed_areas": a.tolist()}
        checks.append(
            _check(
                "reference",
                abs(diff) <= ref["tolerance_pct"],
                f"{ref['quantity']}: computed {w:.6g}, published {ref['expected']:.6g} "
                f"({diff:+.3f} %, tolerance {ref['tolerance_pct']} %) — {ref['source']}",
            )
        )
    stresses = [r[1].tolist() for r in res]
    return {
        "kind": "truss",
        "benchmark": ref["name"] if ref is not None else None,
        "objective": {"name": "weight", "value": w},
        "areas": a.tolist(),
        "members": [list(p) for p in spec.members],
        "nodes": [list(p) for p in spec.nodes],
        "supports": [s.model_dump() for s in spec.supports],
        "load_cases": [[ld.model_dump() for ld in c] for c in spec.load_cases],
        "stresses": stresses,
        "stress_ratio": [
            [float(s / sig_t if s >= 0 else -s / sig_c) for s in case] for case in stresses
        ],
        "displacements": [r[0].reshape(-1, 2).tolist() for r in res],
        "iterations": int(run.nit),
        "reference": reference,
        "checks": checks,
        "verified": all(c["status"] == "passed" for c in checks),
        "method": "SLSQP on member areas; linear-elastic pin-jointed truss stiffness method",
    }


# --------------------------------------------------------------------------- 2D topology


def _ke(nu: float) -> Any:
    import numpy as np

    k = [
        1 / 2 - nu / 6,
        1 / 8 + nu / 8,
        -1 / 4 - nu / 12,
        -1 / 8 + 3 * nu / 8,
        -1 / 4 + nu / 12,
        -1 / 8 - nu / 8,
        nu / 6,
        1 / 8 - 3 * nu / 8,
    ]
    idx = [
        [0, 1, 2, 3, 4, 5, 6, 7],
        [1, 0, 7, 6, 5, 4, 3, 2],
        [2, 7, 0, 5, 6, 3, 4, 1],
        [3, 6, 5, 0, 7, 2, 1, 4],
        [4, 5, 6, 7, 0, 1, 2, 3],
        [5, 4, 3, 2, 1, 0, 7, 6],
        [6, 3, 4, 1, 2, 7, 0, 5],
        [7, 2, 1, 4, 3, 6, 5, 0],
    ]
    return np.array([[k[j] for j in row] for row in idx]) / (1 - nu**2)


def _topology(spec: TopologySpec, budget_s: float = 1e9) -> dict[str, Any]:
    import numpy as np
    import scipy.sparse as sp
    import scipy.sparse.linalg as spl

    nelx, nely, vf = spec.nelx, spec.nely, spec.volume_fraction
    e0, emin, nu, penal = 1.0, 1e-9, 0.3, spec.penal
    ke = _ke(nu)
    nodenrs = np.arange((nelx + 1) * (nely + 1)).reshape(nelx + 1, nely + 1).T
    edofvec = (2 * nodenrs[:-1, :-1] + 2).T.reshape(-1)
    edof = edofvec[:, None] + np.array(
        [0, 1, 2 * nely + 2, 2 * nely + 3, 2 * nely, 2 * nely + 1, -2, -1]
    )
    ik = np.kron(edof, np.ones((8, 1), dtype=int)).ravel()
    jk = np.kron(edof, np.ones((1, 8), dtype=int)).ravel()
    ndof = 2 * (nelx + 1) * (nely + 1)

    def dof(ix: int, iy: int, d: int) -> int:  # iy = 0 at the top edge
        return 2 * (ix * (nely + 1) + iy) + d

    f = np.zeros(ndof)
    ref: dict[str, Any] | None = None
    if spec.problem == "mbb":
        # half MBB beam: symmetry on the left edge, roller at the bottom right, load top left
        f[dof(0, 0, 1)] = -1.0
        fixed = np.union1d([dof(0, iy, 0) for iy in range(nely + 1)], [dof(nelx, nely, 1)])
    elif spec.problem == "cantilever":
        f[dof(nelx, nely // 2, 1)] = -1.0
        fixed = np.array([dof(0, iy, d) for iy in range(nely + 1) for d in (0, 1)])
    else:
        # tie bar: clamped left edge, unit axial load spread over a band of height h = vf·H
        # on the right edge; the stiffest design is a straight bar of that height, with
        # compliance F² L / (E h t) (unit thickness)
        h = round(vf * nely)  # whole by validation (TopologySpec)
        y0 = (nely - h) // 2
        band = list(range(y0, y0 + h + 1))
        w = np.ones(len(band))
        w[0] = w[-1] = 0.5
        for wk, iy in zip(w / w.sum(), band, strict=True):
            f[dof(nelx, iy, 0)] = wk
        fixed = np.array([dof(0, iy, d) for iy in range(nely + 1) for d in (0, 1)])
        ref = {
            "quantity": "compliance of the optimum (unit load, E = 1, t = 1)",
            "formula": "C = F² L / (E h t), h = volume_fraction × height",
            "expected": nelx / (e0 * h),
            "tolerance_pct": 2.0,
            "note": "the clamped edge restrains lateral contraction, so the FE optimum can be "
            "slightly stiffer than bar theory",
        }
    free = np.setdiff1d(np.arange(ndof), fixed)
    # density filter (linear hat, radius in elements)
    r = math.ceil(spec.filter_radius) - 1
    rows, cols, vals = [], [], []
    for i in range(nelx):
        for j in range(nely):
            for k2 in range(max(i - r, 0), min(i + r + 1, nelx)):
                for l2 in range(max(j - r, 0), min(j + r + 1, nely)):
                    wgt = spec.filter_radius - math.hypot(i - k2, j - l2)
                    if wgt > 0:
                        rows.append(i * nely + j)
                        cols.append(k2 * nely + l2)
                        vals.append(wgt)
    hmat = sp.csr_matrix((vals, (rows, cols)), shape=(nelx * nely, nelx * nely))
    hs = np.asarray(hmat.sum(axis=1)).ravel()
    eta = 0.5
    beta = 1.0

    def project(xt: Any) -> tuple[Any, Any]:
        if not spec.projection:
            return xt, np.ones_like(xt)
        a, b = math.tanh(beta * eta), math.tanh(beta * (1 - eta))
        th = np.tanh(beta * (xt - eta))
        return (a + th) / (a + b), beta * (1 - th**2) / (a + b)

    def solve(xp: Any) -> tuple[float, Any, Any]:
        sk = (ke.ravel()[None, :] * (emin + xp[:, None] ** penal * (e0 - emin))).ravel()
        kmat = sp.coo_matrix((sk, (ik, jk)), shape=(ndof, ndof)).tocsc()
        u = np.zeros(ndof)
        u[free] = spl.spsolve(kmat[free][:, free], f[free])
        ce = np.einsum("ij,jk,ik->i", u[edof], ke, u[edof])
        c = float(((emin + xp**penal * (e0 - emin)) * ce).sum())
        if not math.isfinite(c):
            raise OperationError("ill_conditioned", "the compliance is not finite")
        return c, ce, u

    x = np.full(nelx * nely, vf)
    xt = x.copy()
    xp, _ = project(xt)
    history: list[float] = []
    loop, change, it = 0, 1.0, 0
    converged = False
    stopped = ""
    start = time.monotonic()
    for step in range(1, spec.max_iterations + 1):
        if time.monotonic() - start > budget_s:
            stopped = f"stopped by the time budget ({budget_s:.0f} s)"
            break
        it = step
        c, ce, _ = solve(xp)
        history.append(c)
        dc = -penal * (e0 - emin) * xp ** (penal - 1) * ce
        _, dp = project(xt)
        dc = hmat @ (dc * dp / hs)
        dv = hmat @ (dp / hs)
        lo, hi = 0.0, 1e9
        move = 0.2 if beta < 8 else 0.05  # smaller steps once the projection is sharp
        # bisection on the volume multiplier; bounded, so an unreachable volume cannot loop
        # down to hi = 0 (it shows as a failed volume check instead)
        for _ in range(200):
            if hi - lo <= 1e-3 * (lo + hi) or hi < 1e-30:
                break
            lm = 0.5 * (lo + hi)
            xn = np.clip(
                x * np.sqrt(np.maximum(-dc, 0) / dv / lm),
                np.maximum(0.0, x - move),
                np.minimum(1.0, x + move),
            )
            xtn = (hmat @ xn) / hs
            xpn, _ = project(xtn)
            if xpn.mean() > vf:
                lo = lm
            else:
                hi = lm
        change = float(np.abs(xn - x).max())
        x, xt, xp = xn, xtn, xpn
        loop += 1
        if spec.projection and beta < 32 and (loop >= 50 or change < 0.01):
            beta *= 2
            loop = 0
            xp, _ = project(xt)  # the next solve uses the new projection
            continue
        tail = history[-10:]
        settled = loop >= 10 and (max(tail) - min(tail)) <= 1e-3 * abs(tail[-1])
        if (change < 0.01 or settled) and (not spec.projection or beta >= 32):
            converged = True
            break
    c_final, ce, _ = solve(xp)
    history.append(c_final)
    vol = float(xp.mean())
    grey = float(((xp > 0.1) & (xp < 0.9)).mean())
    checks = [
        _check(
            "volume",
            abs(vol - vf) <= 0.005,
            f"material fraction {vol:.4f} vs limit {vf:g} (± 0.005)",
        ),
        _check(
            "convergence",
            converged,
            f"largest design change {change:.3g} after {it} iterations (< 0.01, or compliance "
            "steady to 0.1 % over 10 iterations"
            + (", projection β = 32" if spec.projection else "")
            + ")",
        ),
    ]
    if stopped:
        checks[1] = _check("convergence", False, f"{stopped} after {it} iterations")
    # load path: every main load reaches a support through solid elements (ρ > 0.5), and void
    # or grey material carries little of the strain energy. Volume, convergence and gradient
    # checks cannot see a design that has lost its load path
    from scipy.sparse.csgraph import connected_components

    solid = xp > 0.5
    en = edof[solid][:, [0, 2, 4, 6]] // 2
    nn = (nelx + 1) * (nely + 1)
    pairs = np.concatenate([en[:, [0, 1]], en[:, [1, 2]], en[:, [2, 3]], en[:, [3, 0]]])
    graph = sp.coo_matrix((np.ones(len(pairs)), (pairs[:, 0], pairs[:, 1])), shape=(nn, nn))
    _, label = connected_components(graph, directed=False)
    fnode = np.abs(f).reshape(-1, 2).max(axis=1)
    loaded = np.where(fnode >= 0.5 * fnode.max())[0]
    held = {int(label[d // 2]) for d in fixed.tolist()}
    reach = all(int(label[n]) in held and solid.any() for n in loaded)
    energy = (emin + xp**penal * (e0 - emin)) * ce
    weak = float(energy[xp < 0.5].sum() / max(energy.sum(), 1e-300))
    checks.append(
        _check(
            "load_path",
            reach and weak < 0.05,
            f"main loads {'reach' if reach else 'do NOT reach'} a support through solid "
            f"elements (ρ > 0.5); strain energy in elements with ρ < 0.5: {100 * weak:.2f} % "
            "(< 5 %)",
        )
    )
    # gradient check: the update uses dC/dx through the density filter and the projection;
    # compare it with central differences in x at elements with a large gradient. A converged
    # design at β = 32 is black and white, so its gradients sit below finite-difference
    # resolution; the same chain-rule code is therefore checked at β = 2 on the final design
    beta = min(beta, 2.0)
    xpc, dp = project(xt)
    _, cec, _ = solve(xpc)
    dcp = -penal * (e0 - emin) * xpc ** (penal - 1) * cec
    dcx = hmat @ (dcp * dp / hs)
    big = np.where(np.abs(dcx) >= 0.1 * np.abs(dcx).max())[0]
    rng = np.random.default_rng(0)
    probe = rng.choice(big, size=min(3, len(big)), replace=False)
    worst = 0.0
    for e in probe.tolist():
        dx = 1e-4
        vals = []
        for sgn in (1.0, -1.0):
            x2 = x.copy()
            x2[e] += sgn * dx
            xp2, _ = project((hmat @ x2) / hs)
            vals.append(solve(xp2)[0])
        fd = (vals[0] - vals[1]) / (2 * dx)
        worst = max(worst, abs(fd - dcx[e]) / max(abs(dcx[e]), 1e-300))
    checks.append(
        _check(
            "sensitivity",
            worst < 1e-2,
            "design gradient dC/dx (through filter"
            + (" and projection, at β = 2" if spec.projection else "")
            + f") vs central differences at {len(probe)} elements with large gradients: "
            f"largest relative gap {worst:.2e} (< 1e-2)",
        )
    )
    reference = None
    if ref is not None:
        diff = 100 * (c_final - ref["expected"]) / ref["expected"]
        reference = {**ref, "computed": c_final, "difference_pct": diff}
        checks.append(
            _check(
                "reference",
                abs(diff) <= ref["tolerance_pct"],
                f"{ref['quantity']}: computed {c_final:.6g}, closed form {ref['expected']:.6g} "
                f"({diff:+.2f} %, tolerance {ref['tolerance_pct']} %)",
            )
        )
    grid = xp.reshape(nelx, nely).T.astype("float32")  # rows from the top edge
    return {
        "kind": "topology",
        "problem": spec.problem,
        "objective": {"name": "compliance", "value": c_final},
        "volume_fraction": vol,
        "grey_fraction": grey,
        "iterations": it,
        "history": history,
        "density": {
            "nelx": nelx,
            "nely": nely,
            "b64": base64.b64encode(grid.tobytes()).decode("ascii"),
            "dtype": "float32",
            "order": "row-major, row 0 = top edge",
        },
        "reference": reference,
        "checks": checks,
        "verified": all(c["status"] == "passed" for c in checks),
        "method": "SIMP (p = {:g}), density filter r = {:g} elements{}, optimality criteria; "
        "plane-stress bilinear quads, E = 1, ν = 0.3, unit thickness".format(
            penal,
            spec.filter_radius,
            ", Heaviside projection (β 1→32)" if spec.projection else "",
        ),
    }


# --------------------------------------------------------------------------- FEA sizing


def _sizing(spec: SizingSpec, ctx: JobContext) -> dict[str, Any]:
    from vector.forge.fea_spec import CantileverParams
    from vector.forge.ops import fea

    base = CantileverParams.model_validate(spec.params).model_dump()
    runs: list[dict[str, Any]] = []
    # every FEA run shares one time budget (the solver allowance of the job), so the sizing
    # fails with a clear message instead of being killed at the job's wall-clock limit
    start, budget = time.monotonic(), ctx.solver_timeout_s

    def evaluate(v: float) -> float:
        left = budget - (time.monotonic() - start)
        if left < 2.0:
            raise OperationError(
                "time_budget",
                f"the FEA runs used the {budget:g} s budget after {len(runs)} runs; "
                "widen the tolerance or narrow the bounds",
                runs=runs,
            )
        params = {**base, spec.variable: v}
        fspec: dict[str, Any] = {
            "template": spec.template,
            "params": params,
            "convergence": False,
        }
        if spec.material:
            fspec["material"] = spec.material
        res = fea.op_solve({"fea": fspec}, dataclasses.replace(ctx, solver_timeout_s=left))
        q = float(res[spec.quantity])
        runs.append(
            {
                spec.variable: v,
                spec.quantity: q,
                "verified": bool(res["verified"]),
                "nodes": res["mesh"]["nodes"],
                "material": res["material"],
            }
        )
        return q

    lo, hi = spec.lower, spec.upper
    q_lo, q_hi = evaluate(lo), evaluate(hi)
    # stiffer/stronger with a larger section: q falls as the variable grows
    if not (q_hi <= spec.limit <= q_lo):
        raise OperationError(
            "infeasible",
            f"the limit {spec.limit:g} is not between {q_hi:.4g} (at {hi:g} mm) and "
            f"{q_lo:.4g} (at {lo:g} mm); widen the bounds",
            runs=runs,
        )
    # Illinois (modified regula falsi) in log-log space, q ∝ v^-n for a beam: the bracket
    # always holds the limit, and an end kept twice has its weight halved so it cannot stall
    ln_l = math.log(spec.limit)
    fa, fb = math.log(q_lo) - ln_l, math.log(q_hi) - ln_l  # fa ≥ 0 ≥ fb
    kept = ""
    tol = spec.tolerance_pct / 100
    for _ in range(spec.max_runs - 2):
        if fa - fb <= 0:
            break
        v = math.exp((math.log(lo) * fb - math.log(hi) * fa) / (fb - fa))
        if not (lo < v < hi):
            v = math.sqrt(lo * hi)
        q = evaluate(v)
        fv = math.log(q) - ln_l
        if q <= spec.limit:
            hi, fb = v, fv
            if kept == "hi":
                fa /= 2
            kept = "hi"
        else:
            lo, fa = v, fv
            if kept == "lo":
                fb /= 2
            kept = "lo"
        if abs(q - spec.limit) <= tol * spec.limit:
            break
    # the answer is the smallest size whose run meets the limit, or exceeds it by no more than
    # the tolerance (labelled, since that design is not conservative)
    ok = [r for r in runs if r[spec.quantity] <= spec.limit * (1 + tol)]
    best = min(r[spec.variable] for r in ok)
    # the job keeps no deck: the files of the last FEA run need not be the chosen design's
    ctx.outputs[:] = [o for o in ctx.outputs if o not in ("fea.inp", "fea.frd")]
    final = next(r for r in reversed(runs) if r[spec.variable] == best)
    gap = 100 * (final[spec.quantity] - spec.limit) / spec.limit
    checks = [
        _check(
            "limit",
            abs(gap) <= spec.tolerance_pct,
            f"{spec.quantity} {final[spec.quantity]:.5g} vs limit {spec.limit:g} "
            f"({gap:+.2f} %, tolerance {spec.tolerance_pct} %)",
        ),
        _check("fea_checks", final["verified"], "the final FEA run passed its own checks"),
    ]
    conservative = final[spec.quantity] <= spec.limit
    reference = None
    if spec.quantity == "max_displacement_mm" and spec.variable == "height":
        mat = final["material"]
        e, nu = mat["youngs_modulus_mpa"], mat["poisson"]
        g = e / (2 * (1 + nu))
        length, b, p = base["length"], base["width"], base["load_n"]

        def tip(h: float) -> float:
            return float(p * length**3 / (3 * e * b * h**3 / 12) + p * length / (5 / 6 * g * b * h))

        from scipy.optimize import brentq

        try:
            h_ref = float(brentq(lambda h: tip(h) - spec.limit, 1e-3, 1e4))
        except ValueError as exc:
            raise OperationError(
                "invalid_spec", "the deflection limit is outside the closed form's range"
            ) from exc
        diff = 100 * (best - h_ref) / h_ref
        reference = {
            "quantity": "section height meeting the tip-deflection limit (mm)",
            "formula": "Timoshenko δ(h) = PL³/(3E·bh³/12) + PL/(κ G b h) = limit, κ = 5/6",
            "expected": h_ref,
            "computed": best,
            "difference_pct": diff,
            "tolerance_pct": 2.0,
        }
        checks.append(
            _check(
                "reference",
                abs(diff) <= 2.0,
                f"height {best:.5g} mm vs closed form {h_ref:.5g} mm "
                f"({diff:+.2f} %, tolerance 2 %)",
            )
        )
    return {
        "kind": "fea_sizing",
        "template": spec.template,
        "variable": spec.variable,
        "quantity": spec.quantity,
        "limit": spec.limit,
        "objective": {"name": f"smallest {spec.variable} (mm)", "value": best},
        "conservative": conservative,
        "tolerance_pct": spec.tolerance_pct,
        "note": "meets the limit"
        if conservative
        else f"exceeds the limit by {gap:.2f} % (within the {spec.tolerance_pct:g} % tolerance; "
        "not conservative)",
        "runs": [{k: v for k, v in r.items() if k != "material"} for r in runs],
        "reference": reference,
        "checks": checks,
        "verified": all(c["status"] == "passed" for c in checks),
        "method": "Illinois (modified regula falsi) iterations in log space on 3D FEA runs "
        "(gmsh tet10 + "
        "CalculiX); the limit is assumed monotonic in the variable",
    }


def op_optimize(args: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
    spec = OptSpec.model_validate(args.get("opt", {}))
    import numpy as np
    import scipy

    ctx.engines["numpy"] = np.__version__
    ctx.engines["scipy"] = scipy.__version__
    if spec.kind == "truss":
        assert spec.truss is not None
        return _truss(spec.truss)
    if spec.kind == "topology":
        assert spec.topology is not None
        # stop with an honest "not converged" before the worker's wall-clock kill
        return _topology(spec.topology, budget_s=0.8 * ctx.solver_timeout_s)
    assert spec.sizing is not None
    return _sizing(spec.sizing, ctx)


OPS = [
    Operation(
        "opt.solve",
        op_optimize,
        preload=("numpy", "scipy", "scipy.optimize", "scipy.sparse.linalg", "cadquery", "gmsh"),
        summary="structural optimization: truss sizing, 2D topology, FEA sizing",
    ),
]
