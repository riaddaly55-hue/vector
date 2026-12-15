"""Heat conduction in 1D and 2D by the vertex-centred finite-volume method (pure Python).

Runs inside the computation worker like every catalogue operation.

Discretisation: a uniform grid of nodes including the boundaries; each node owns the control
volume around it (half or quarter volumes on edges and corners). Neighbouring nodes exchange
heat through the conductance ``k * face / distance``; boundary faces receive the prescribed
heat flux or the convective flux ``h * face * (ambient - T_node)``; temperature boundaries fix
the node value. The scheme conserves energy exactly (in exact arithmetic) and, for 1D steady
problems, reproduces every quadratic temperature profile exactly, i.e. the analytic solution
of the 1D heat equation with uniform generation and any combination of the three boundary
types.

Time stepping (transient): the theta method with ``implicit_euler`` (theta = 1,
unconditionally stable, first order), ``crank_nicolson`` (theta = 1/2, second order, may
oscillate for large steps) or ``explicit_euler`` (theta = 0, first order); the explicit scheme
is refused when the step exceeds the stability (positivity) limit ``min C_i / K_ii``. Linear
systems are solved by a banded Cholesky factorisation (``vector.simulation.linalg``),
factorised once per run.

Verification (vocabulary of ``vector.scientific.verify``):

* ``residual`` - the discrete energy equations are satisfied at every unknown node (partial:
  it verifies the solve, not the discretisation error);
* ``invariant`` - global energy balance: heat in through the boundaries plus generation equals
  the change of stored energy (steady: zero) (partial);
* ``analytical_comparison`` - against closed-form solutions where the model is a classical
  case: 1D steady (linear / parabolic with generation, any boundary types), 2D steady that
  reduces to 1D, 2D steady with uniform generation in a rectangle held at one temperature
  (Fourier series), 1D transient semi-infinite solid (erfc) and finite slab (Fourier series),
  2D transient rectangle (product of slab series) (full);
* ``tolerance_refinement`` - steady: an independent solve on the grid with half the
  resolution; the difference gives a Richardson estimate of the spatial error (full).
  Transient: a run with half the time step estimates the time-discretisation error (partial:
  the spatial error is not included).
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Any

from vector.scientific.errors import ComputeError
from vector.scientific.limits import ComputeLimits
from vector.scientific.ops import OpResult
from vector.scientific.verify import Check
from vector.simulation.linalg import Band, Cholesky, NotPositiveDefinite, factor_cost
from vector.simulation.thermal_spec import Convection, Fixed, Flux, ThermalSpec

SIG = 12
EXACT_TOL = 1e-7  # relative tolerance where the discrete scheme is exact (rounding only)
RESIDUAL_TOL = 1e-8
BALANCE_TOL = 1e-7
BYTES_PER_VALUE = 22
THETA = {"implicit_euler": 1.0, "crank_nicolson": 0.5, "explicit_euler": 0.0}
ORDER = {"implicit_euler": 1, "crank_nicolson": 2, "explicit_euler": 1}
SIDES = ("left", "right", "bottom", "top")


@dataclass(frozen=True)
class Caps:
    work: int  # operation budget of one request (all runs together)


def caps(limits: ComputeLimits) -> Caps:
    return Caps(work=40_000_000 if limits.profile == "low_memory" else 120_000_000)


def _r(v: float) -> float:
    return float(f"{v:.{SIG}g}")


class Model:
    """The discrete conduction model on an ``nx`` x ``ny`` grid (``ny == 1`` for 1D)."""

    def __init__(self, spec: ThermalSpec, nx: int, ny: int) -> None:
        self.spec, self.nx, self.ny = spec, nx, ny
        two_d = spec.dimension == 2
        k = spec.material.conductivity
        self.dx = spec.length / (nx - 1)
        self.dy = (spec.height or 1.0) / (ny - 1) if two_d else 1.0
        self.x = [spec.length * i / (nx - 1) for i in range(nx)]
        self.y = [(spec.height or 0.0) * j / (ny - 1) for j in range(ny)] if two_d else [0.0]
        wx = [self.dx / 2 if i in (0, nx - 1) else self.dx for i in range(nx)]
        wy = [self.dy / 2 if j in (0, ny - 1) else self.dy for j in range(ny)] if two_d else [1.0]
        n = nx * ny
        self.n = n
        self.volume = [wx[p % nx] * wy[p // nx] for p in range(n)]
        rho_cp = (spec.material.density or 0.0) * (spec.material.specific_heat or 0.0)
        self.capacity = [rho_cp * v for v in self.volume]
        self.gen = [spec.heat_generation * v for v in self.volume]
        # conductance edges (p, q, g)
        self.edges: list[tuple[int, int, float]] = []
        for j in range(ny):
            for i in range(nx):
                p = j * nx + i
                if i + 1 < nx:
                    self.edges.append((p, p + 1, k * wy[j] / self.dx))
                if two_d and j + 1 < ny:
                    self.edges.append((p, p + nx, k * wx[i] / self.dy))
        # boundary faces: side -> list of (node, area)
        b = spec.boundaries
        self.faces: dict[str, list[tuple[int, float]]] = {
            "left": [(j * nx, wy[j]) for j in range(ny)],
            "right": [(j * nx + nx - 1, wy[j]) for j in range(ny)],
        }
        self.bc: dict[str, Fixed | Flux | Convection] = {"left": b.left, "right": b.right}
        if two_d and b.bottom is not None and b.top is not None:
            self.faces["bottom"] = [(i, wx[i]) for i in range(nx)]
            self.faces["top"] = [((ny - 1) * nx + i, wx[i]) for i in range(nx)]
            self.bc["bottom"], self.bc["top"] = b.bottom, b.top
        fixed: dict[int, list[float]] = {}
        self.fixed_sides: dict[int, list[str]] = {}
        for side, faces in self.faces.items():
            bc = self.bc[side]
            if isinstance(bc, Fixed):
                for p, _ in faces:
                    fixed.setdefault(p, []).append(bc.temperature)
                    self.fixed_sides.setdefault(p, []).append(side)
        self.fixed = {p: sum(v) / len(v) for p, v in fixed.items()}
        self.corner_conflicts = sorted(p for p, v in fixed.items() if max(v) != min(v))
        # linear source terms: diag (convection) and constant (flux, convection, generation)
        self.diag_extra = [0.0] * n
        self.const = list(self.gen)
        for side, faces in self.faces.items():
            bc = self.bc[side]
            for p, a in faces:
                if isinstance(bc, Flux):
                    self.const[p] += bc.flux * a
                elif isinstance(bc, Convection):
                    self.diag_extra[p] += bc.h * a
                    self.const[p] += bc.h * a * bc.ambient
        # unknown numbering along the shorter grid direction (smallest bandwidth)
        order = list(range(n)) if nx <= ny else [j * nx + i for i in range(nx) for j in range(ny)]
        self.unknowns = [p for p in order if p not in self.fixed]
        self.eq = {p: e for e, p in enumerate(self.unknowns)}
        self.m = len(self.unknowns)
        band = 0
        for p, q, _ in self.edges:
            if p in self.eq and q in self.eq:
                band = max(band, abs(self.eq[p] - self.eq[q]))
        self.band = band
        # K_uu rows (sparse), diagonal, and the constant right-hand side with fixed nodes
        self.rows: list[list[tuple[int, float]]] = [[] for _ in range(self.m)]
        self.kdiag = [0.0] * self.m
        self.f = [0.0] * self.m
        for e, p in enumerate(self.unknowns):
            self.kdiag[e] = self.diag_extra[p]
            self.f[e] = self.const[p]
        for p, q, g in self.edges:
            ep, eq_ = self.eq.get(p), self.eq.get(q)
            if ep is not None:
                self.kdiag[ep] += g
            if eq_ is not None:
                self.kdiag[eq_] += g
            if ep is not None and eq_ is not None:
                self.rows[ep].append((eq_, -g))
                self.rows[eq_].append((ep, -g))
            elif ep is not None:
                self.f[ep] += g * self.fixed[q]
            elif eq_ is not None:
                self.f[eq_] += g * self.fixed[p]

    # -- linear algebra ----------------------------------------------------------------------

    def band_matrix(self, shift: list[float] | None, theta: float) -> Band:
        a = Band(self.m, self.band)
        for e in range(self.m):
            a.add(e, e, theta * self.kdiag[e] + (shift[e] if shift else 0.0))
            for c, v in self.rows[e]:
                if c < e:
                    a.add(e, c, theta * v)
        return a

    def k_times(self, t: list[float]) -> list[float]:
        out = [0.0] * self.m
        kd, rows = self.kdiag, self.rows
        for e in range(self.m):
            s = kd[e] * t[e]
            for c, v in rows[e]:
                s += v * t[c]
            out[e] = s
        return out

    def full(self, tu: list[float]) -> list[float]:
        t = [0.0] * self.n
        for p, v in self.fixed.items():
            t[p] = v
        for e, p in enumerate(self.unknowns):
            t[p] = tu[e]
        return t

    # -- physics -----------------------------------------------------------------------------

    def side_flows(self, t: list[float]) -> dict[str, float]:
        """Heat entering the body through each side (W per m^2 in 1D, W per m in 2D) at the
        field ``t``. Fixed-temperature nodes take the heat that keeps them fixed."""
        flows = dict.fromkeys(self.faces, 0.0)
        for side, faces in self.faces.items():
            bc = self.bc[side]
            for p, a in faces:
                if p in self.fixed:
                    continue  # accounted for by the reaction below
                if isinstance(bc, Flux):
                    flows[side] += bc.flux * a
                elif isinstance(bc, Convection):
                    flows[side] += bc.h * a * (bc.ambient - t[p])
        # reaction at fixed nodes: conduction out of the node minus its generation and
        # minus the flux/convection entering its own non-fixed faces
        out = dict.fromkeys(self.fixed, 0.0)
        for p, q, g in self.edges:
            if p in out:
                out[p] += g * (t[p] - t[q])
            if q in out:
                out[q] += g * (t[q] - t[p])
        for p in out:
            out[p] -= self.gen[p]
        for side, faces in self.faces.items():
            bc = self.bc[side]
            for p, a in faces:
                if p in out and not isinstance(bc, Fixed):
                    inflow = bc.flux * a if isinstance(bc, Flux) else bc.h * a * (bc.ambient - t[p])
                    flows[side] += inflow
                    out[p] -= inflow
        for p, v in out.items():
            sides = self.fixed_sides[p]
            for s in sides:
                flows[s] += v / len(sides)
        return flows

    def residual(self, tu: list[float]) -> float:
        kt = self.k_times(tu)
        return max((abs(a - b) for a, b in zip(kt, self.f, strict=True)), default=0.0)

    def stability_limit(self) -> float:
        lim = math.inf
        for e, p in enumerate(self.unknowns):
            if self.kdiag[e] > 0:
                lim = min(lim, self.capacity[p] / self.kdiag[e])
        return lim

    # -- solves ------------------------------------------------------------------------------

    def steady(self) -> list[float]:
        if self.m == 0:
            return self.full([])
        chol = Cholesky(self.band_matrix(None, 1.0))
        return self.full(chol.solve(self.f))

    def transient(
        self, t0: float, dt: float, steps: int, scheme: str, record: list[int]
    ) -> tuple[list[float], list[tuple[int, list[float]]], float]:
        """Run ``steps`` steps from the uniform ``t0``. Returns the final field, the fields at
        the ``record`` step numbers, and the energy that entered (boundaries + generation),
        integrated with the scheme's own weighting."""
        theta = THETA[scheme]
        cap = [self.capacity[p] / dt for p in self.unknowns]
        tu = [t0] * self.m
        chol = Cholesky(self.band_matrix(cap, theta)) if theta > 0 and self.m else None
        wanted = set(record)
        saved: list[tuple[int, list[float]]] = []
        if 0 in wanted:
            saved.append((0, self.full(tu)))
        energy = 0.0
        prev = self.full(tu)
        for step in range(1, steps + 1):
            kt = self.k_times(tu)
            if chol is None:
                tu = [
                    tu[e] + (self.f[e] - kt[e]) / cap[e] if cap[e] else tu[e] for e in range(self.m)
                ]
            else:
                rhs = [cap[e] * tu[e] - (1 - theta) * kt[e] + self.f[e] for e in range(self.m)]
                tu = chol.solve(rhs)
            cur = self.full(tu)
            if theta == 1.0:
                weighted = cur
            elif theta == 0.0:
                weighted = prev
            else:
                weighted = [theta * a + (1 - theta) * b for a, b in zip(cur, prev, strict=True)]
            energy += dt * (sum(self.side_flows(weighted).values()) + sum(self.gen))
            prev = cur
            if step in wanted:
                saved.append((step, cur))
        return prev, saved, energy

    def node(self, x: float, y: float) -> int:
        i = min(range(self.nx), key=lambda a: abs(self.x[a] - x))
        j = min(range(self.ny), key=lambda b: abs(self.y[b] - y))
        return j * self.nx + i


# ---- analytic solutions --------------------------------------------------------------------


def steady_1d(
    length: float, k: float, q: float, left: Any, right: Any
) -> tuple[float, float] | None:
    """Coefficients of ``T = -q x^2/(2k) + C1 x + C2`` satisfying the two boundary
    conditions, or None when they do not determine the solution."""
    L = length

    def row(bc: Any, at_left: bool) -> tuple[float, float, float]:
        if isinstance(bc, Fixed):
            return (
                (0.0, 1.0, bc.temperature)
                if at_left
                else (L, 1.0, bc.temperature + q * L * L / (2 * k))
            )
        if isinstance(bc, Flux):
            return (-k, 0.0, bc.flux) if at_left else (k, 0.0, bc.flux + q * L)
        return (
            (-k, bc.h, bc.h * bc.ambient)
            if at_left
            else (
                k + bc.h * L,
                bc.h,
                bc.h * bc.ambient + q * L + bc.h * q * L * L / (2 * k),
            )
        )

    a1, a2, b1 = row(left, True)
    c1, c2, b2 = row(right, False)
    det = a1 * c2 - a2 * c1
    if abs(det) < 1e-300:
        return None
    return ((b1 * c2 - a2 * b2) / det, (a1 * b2 - b1 * c1) / det)


def _slab_series(x: float, L: float, alpha: float, t: float, max_terms: int = 5000) -> float:
    """Unit slab ``0..L`` at 1, ends held at 0 from t = 0: the remaining fraction at x."""
    s, n = 0.0, 1
    while n <= max_terms:
        lam = n * math.pi / L
        decay = math.exp(-lam * lam * alpha * t)
        if decay < 1e-18:
            break
        s += 4 / (n * math.pi) * math.sin(lam * x) * decay
        n += 2
    return s


def _two_end_series(
    x: float, L: float, alpha: float, t: float, ti: float, t0: float, tl: float
) -> float:
    """Slab with uniform initial ``ti``, ends held at ``t0`` / ``tl``: Fourier series about
    the linear steady profile."""
    s, n = 0.0, 1
    while n <= 20000:
        lam = n * math.pi / L
        decay = math.exp(-lam * lam * alpha * t)
        if decay < 1e-18:
            break
        sign = -1.0 if n % 2 else 1.0  # (-1)^n
        b = (ti - t0) * 2 * (1 - sign) / (n * math.pi) - (tl - t0) * 2 * (-sign) / (n * math.pi)
        s += b * math.sin(lam * x) * decay
        n += 1
    return t0 + (tl - t0) * x / L + s


def transient_1d(
    spec: ThermalSpec, length: float, left: Any, right: Any, xs: list[float], t: float
) -> tuple[str, list[float]] | None:
    """Closed-form 1D transient solution (no generation, uniform initial temperature)."""
    if spec.heat_generation or spec.initial_temperature is None:
        return None
    ti = spec.initial_temperature
    m = spec.material
    alpha = m.conductivity / ((m.density or 1.0) * (m.specific_heat or 1.0))
    s = 2 * math.sqrt(alpha * t)
    ends = [left, right]
    if not all(isinstance(b, Fixed) or (isinstance(b, Flux) and b.flux == 0) for b in ends):
        return None
    if not any(isinstance(b, Fixed) for b in ends):
        return None
    if math.erfc(length / s) < 1e-10:  # the two ends do not yet feel each other
        out = []
        for x in xs:
            v = ti
            if isinstance(left, Fixed):
                v += (left.temperature - ti) * math.erfc(x / s)
            if isinstance(right, Fixed):
                v += (right.temperature - ti) * math.erfc((length - x) / s)
            out.append(v)
        return "semi-infinite solid, surface temperature step (erfc)", out
    if isinstance(left, Fixed) and isinstance(right, Fixed):
        return "finite slab, both faces held (Fourier series)", [
            _two_end_series(x, length, alpha, t, ti, left.temperature, right.temperature)
            for x in xs
        ]
    fixed = left if isinstance(left, Fixed) else right
    assert isinstance(fixed, Fixed)
    ts = fixed.temperature
    dist = [x if isinstance(left, Fixed) else length - x for x in xs]
    return "finite slab, one face held, other insulated (Fourier series)", [
        ts + (ti - ts) * _slab_series(d, 2 * length, alpha, t) for d in dist
    ]


def _cosh_ratio(a: float, b: float) -> float:
    a = abs(a)
    return math.exp(a - b) * (1 + math.exp(-2 * a)) / (1 + math.exp(-2 * b))


def poisson_rectangle(
    lx: float,
    ly: float,
    k: float,
    q: float,
    tb: float,
    xs: list[float],
    ys: list[float],
    terms: int = 399,
) -> list[list[float]]:
    """Rectangle held at ``tb`` on all sides, uniform generation ``q`` (Fourier series)."""
    ns = list(range(1, terms + 1, 2))
    sx = [[math.sin(n * math.pi * x / lx) for n in ns] for x in xs]
    cy = [
        [_cosh_ratio(n * math.pi * (y - ly / 2) / lx, n * math.pi * ly / (2 * lx)) for n in ns]
        for y in ys
    ]
    coef = [4 * q * lx * lx / (k * math.pi**3 * n**3) for n in ns]
    out = []
    for j, _ in enumerate(ys):
        row = []
        for i, x in enumerate(xs):
            s = sum(c * a * b for c, a, b in zip(coef, sx[i], cy[j], strict=True))
            row.append(tb + q / (2 * k) * x * (lx - x) - s)
        out.append(row)
    return out


def _insulated(bc: Any) -> bool:
    return isinstance(bc, Flux) and bc.flux == 0


def analytic(spec: ThermalSpec, model: Model, t_end: float) -> tuple[str, list[float], bool] | None:
    """The closed-form field at the grid nodes when the model is a classical case: (case,
    values in node order, whether the scheme is exact for it)."""
    nx = model.nx
    k, q = spec.material.conductivity, spec.heat_generation
    b = spec.boundaries
    xs, ys = model.x, model.y

    def along_x() -> tuple[str, list[float], bool] | None:
        if spec.analysis == "steady":
            c = steady_1d(spec.length, k, q, b.left, b.right)
            if c is None:
                return None
            vals = [-q * x * x / (2 * k) + c[0] * x + c[1] for x in xs]
            name = "1D steady, " + (
                "parabolic profile (uniform generation)" if q else "linear profile"
            )
            return name, [vals[p % nx] for p in range(model.n)], True
        res = transient_1d(spec, spec.length, b.left, b.right, xs, t_end)
        if res is None:
            return None
        return "1D transient, " + res[0], [res[1][p % nx] for p in range(model.n)], False

    if spec.dimension == 1:
        return along_x()
    assert b.bottom is not None and b.top is not None and spec.height is not None
    if _insulated(b.bottom) and _insulated(b.top):
        r = along_x()
        return None if r is None else ("2D reducing to " + r[0], r[1], r[2])
    if _insulated(b.left) and _insulated(b.right):
        if spec.analysis == "steady":
            c = steady_1d(spec.height, k, q, b.bottom, b.top)
            if c is None:
                return None
            vals = [-q * y * y / (2 * k) + c[0] * y + c[1] for y in ys]
            return "2D reducing to 1D steady along y", [vals[p // nx] for p in range(model.n)], True
        res = transient_1d(spec, spec.height, b.bottom, b.top, ys, t_end)
        if res is None:
            return None
        return (
            "2D reducing to 1D transient along y, " + res[0],
            [res[1][p // nx] for p in range(model.n)],
            False,
        )
    sides = [b.left, b.right, b.bottom, b.top]
    if not all(isinstance(s, Fixed) for s in sides):
        return None
    temps = {s.temperature for s in sides if isinstance(s, Fixed)}
    if len(temps) != 1:
        return None
    tb = temps.pop()
    if spec.analysis == "steady":
        if not q:
            return None  # trivially uniform; nothing to compare
        grid = poisson_rectangle(spec.length, spec.height, k, q, tb, xs, ys)
        return (
            "2D steady rectangle, uniform generation, all sides held (Fourier series)",
            [grid[p // nx][p % nx] for p in range(model.n)],
            False,
        )
    if q or spec.initial_temperature is None:
        return None
    m = spec.material
    alpha = k / ((m.density or 1.0) * (m.specific_heat or 1.0))
    ti = spec.initial_temperature

    def factor(z: float, length: float) -> float:
        s = 2 * math.sqrt(alpha * t_end)
        if math.erfc(length / s) < 1e-10:
            return math.erf(z / s) + math.erf((length - z) / s) - 1
        return _slab_series(z, length, alpha, t_end)

    fx = [factor(x, spec.length) for x in xs]
    fy = [factor(y, spec.height) for y in ys]
    return (
        "2D transient rectangle, all sides held (product of slab solutions)",
        [tb + (ti - tb) * fx[p % nx] * fy[p // nx] for p in range(model.n)],
        False,
    )


# ---- the operation ---------------------------------------------------------------------------


def _cost(model: Model, spec: ThermalSpec, steps: int) -> int:
    m, b = model.m, model.band
    nnz = m + sum(len(r) for r in model.rows)
    if spec.analysis == "steady":
        return factor_cost(m, b) + 2 * m * (b + 1)
    per_step = 2 * nnz + 4 * model.n + len(model.edges) + 2 * m
    if THETA[spec.scheme] > 0:
        per_step += 2 * m * (b + 1)
        return factor_cost(m, b) + steps * per_step
    return steps * per_step


def _record_steps(steps: int, points: int) -> list[int]:
    if steps + 1 <= points:
        return list(range(steps + 1))
    return sorted({round(steps * k / (points - 1)) for k in range(points)})


def _stats(model: Model, t: list[float]) -> dict[str, float]:
    vol = sum(model.volume)
    return {
        "min": _r(min(t)),
        "max": _r(max(t)),
        "mean": _r(sum(a * v for a, v in zip(t, model.volume, strict=True)) / vol),
    }


def _field(model: Model, t: list[float], stride: int) -> Any:
    if model.ny == 1:
        return [_r(t[i]) for i in range(0, model.nx, stride)]
    return [
        [_r(t[j * model.nx + i]) for i in range(0, model.nx, stride)]
        for j in range(0, model.ny, stride)
    ]


def run(spec: ThermalSpec, limits: ComputeLimits) -> OpResult:
    t_start = time.perf_counter()
    cap = caps(limits)
    nx, ny = spec.nx, (spec.ny or 1)
    model = Model(spec, nx, ny)
    steps = spec.steps or 0
    cost = _cost(model, spec, steps)
    if cost > cap.work:
        raise ComputeError(
            "limit_exceeded",
            f"the model ({model.n} nodes, {model.m} unknowns, half bandwidth {model.band}"
            + (f", {steps} steps" if steps else "")
            + f") needs about {cost} operations; the limit is {cap.work}: use fewer nodes"
            + (" or steps" if steps else ""),
            operations=cost,
        )
    warnings: list[str] = []
    if model.corner_conflicts:
        warnings.append(
            f"{len(model.corner_conflicts)} corner node(s) lie on two temperature boundaries "
            "with different values; they are held at the mean (a singular corner)"
        )
    checks: list[Check] = []
    stability: dict[str, Any] | None = None
    history: list[dict[str, Any]] = []
    probes_at = [model.node(p.x, p.y) for p in spec.probes]
    energy_in = 0.0
    stored = 0.0
    try:
        if spec.analysis == "steady":
            field = model.steady()
        else:
            dt = spec.time_step or 0.0
            lim = model.stability_limit()
            theta = THETA[spec.scheme]
            stability = {
                "scheme": spec.scheme,
                "theta": theta,
                "time_step": dt,
                "explicit_limit": None if math.isinf(lim) else _r(lim),
                "ratio": None if math.isinf(lim) else _r(dt / lim),
                "unconditionally_stable": theta >= 0.5,
            }
            if theta == 0.0 and dt > lim:
                raise ComputeError(
                    "invalid_request",
                    f"explicit_euler is unstable for time_step {dt:g} s: the stability limit "
                    f"of this grid is {lim:.6g} s; use a smaller step or implicit_euler",
                    stability_limit=lim,
                )
            if theta == 0.5 and dt > 2 * lim:
                warnings.append(
                    f"Crank-Nicolson with time_step {dt:g} s > {2 * lim:.3g} s may produce "
                    "non-physical oscillations; implicit_euler does not"
                )
            record = _record_steps(steps, spec.history_points)
            field, saved, energy_in = model.transient(
                spec.initial_temperature or 0.0, dt, steps, spec.scheme, record
            )
            init = model.full([spec.initial_temperature or 0.0] * model.m)
            stored = sum(c * (a - b) for c, a, b in zip(model.capacity, field, init, strict=True))
            for step, t in saved:
                history.append(
                    {
                        "t": _r(step * dt),
                        **_stats(model, t),
                        **({"probes": [_r(t[p]) for p in probes_at]} if probes_at else {}),
                    }
                )
    except NotPositiveDefinite:
        raise ComputeError(
            "numerical_error",
            "the conduction matrix is not positive definite: the model does not determine "
            "the temperature",
        ) from None
    if not all(math.isfinite(v) for v in field):
        raise ComputeError("non_finite", "the temperature field is not finite")
    t_end = spec.total_time
    temps_scale = [*field]
    for s in model.bc.values():
        if isinstance(s, Fixed):
            temps_scale.append(s.temperature)
        elif isinstance(s, Convection):
            temps_scale.append(s.ambient)
    if spec.initial_temperature is not None:
        temps_scale.append(spec.initial_temperature)
    scale = max(temps_scale) - min(temps_scale)
    scale = max(scale, 1e-9 * max(1.0, *(abs(v) for v in temps_scale)))

    flows = model.side_flows(field)
    gen_total = sum(model.gen)
    flow_scale = max([abs(v) for v in flows.values()] + [abs(gen_total), 1e-300])
    if spec.analysis == "steady":
        tu = [field[p] for p in model.unknowns]
        res = model.residual(tu)
        res_scale = max([abs(v) for v in model.f] + [flow_scale])
        checks.append(
            Check(
                method="residual",
                kind="numerical",
                outcome="passed" if res <= RESIDUAL_TOL * res_scale else "failed",
                coverage="partial",
                detail=f"max discrete energy-equation residual {res:.3e} over {model.m} unknown "
                "nodes (verifies the solve, not the discretisation error)",
                residual=res,
                tolerance=RESIDUAL_TOL * res_scale,
            )
        )
        imbalance = sum(flows.values()) + gen_total
        rel = abs(imbalance) / flow_scale
        balance = {
            "boundary_inflow": _r(sum(flows.values())),
            "generation": _r(gen_total),
            "imbalance": _r(imbalance),
            "relative_imbalance": _r(rel),
        }
        detail = (
            f"steady energy balance: boundary inflow {sum(flows.values()):.6g} + generation "
            f"{gen_total:.6g} = {imbalance:.3e} (relative {rel:.2e})"
        )
    else:
        imbalance = energy_in - stored
        e_scale = max(abs(energy_in), abs(stored), 1e-300)
        rel = abs(imbalance) / e_scale
        balance = {
            "energy_in": _r(energy_in),
            "energy_stored": _r(stored),
            "imbalance": _r(imbalance),
            "relative_imbalance": _r(rel),
        }
        detail = (
            f"transient energy balance over {t_end:g} s: energy in {energy_in:.6g}, change of "
            f"stored energy {stored:.6g}, difference {imbalance:.3e} (relative {rel:.2e})"
        )
    checks.append(
        Check(
            method="invariant",
            kind="numerical",
            outcome="passed" if rel <= BALANCE_TOL else "failed",
            coverage="partial",
            detail=detail,
            residual=rel,
            tolerance=BALANCE_TOL,
        )
    )
    # analytic comparison
    analytic_out: dict[str, Any] | None = None
    ref = analytic(spec, model, t_end)
    if ref is not None:
        case, values, exact = ref
        err = max(abs(a - b) for a, b in zip(field, values, strict=True))
        tol = EXACT_TOL if exact else spec.check_tolerance
        relerr = err / scale
        ok = relerr <= tol
        analytic_out = {
            "case": case,
            "max_abs_difference": _r(err),
            "relative_difference": _r(relerr),
            "tolerance": tol,
            "tolerance_basis": (
                "rounding only: the scheme reproduces this solution exactly"
                if exact
                else "check_tolerance x temperature range (discretisation error expected)"
            ),
            "outcome": "passed" if ok else "failed",
        }
        if spec.analysis == "transient":
            analytic_out["at_time"] = _r(t_end)
        checks.append(
            Check(
                method="analytical_comparison",
                kind="numerical",
                outcome="passed" if ok else "failed",
                coverage="full",
                detail=f"{case}: max difference {err:.3e} ({relerr:.2e} of the temperature "
                f"range; bound {tol:g})",
                residual=relerr,
                tolerance=tol,
            )
        )
    # refinement
    refinement: dict[str, Any] | None = None
    if spec.refinement_check:
        refinement = _refine(spec, model, field, scale, cap.work - cost, checks)
    # output
    stride = 1
    budget = int(limits.max_output_bytes * 0.6)
    while (len(range(0, nx, stride)) * len(range(0, ny, stride))) * BYTES_PER_VALUE > budget:
        stride += 1
    if stride > 1:
        warnings.append(
            f"the temperature field is reported at a stride of {stride} nodes to fit the "
            "output limit; statistics, checks and probes use the full grid"
        )
    hot = max(range(model.n), key=lambda p: field[p])
    output = {
        "schema": "simulation.thermal.result.v0",
        "name": spec.name,
        "dimension": spec.dimension,
        "analysis": spec.analysis,
        "units": {
            "length": "m",
            "time": "s",
            "temperature": spec.temperature_unit,
            "heat_flow": "W/m^2" if spec.dimension == 1 else "W/m",
            "energy": "J/m^2" if spec.dimension == 1 else "J/m",
        },
        "grid": {
            "nx": nx,
            "ny": ny if spec.dimension == 2 else None,
            "dx": _r(model.dx),
            "dy": _r(model.dy) if spec.dimension == 2 else None,
            "field_stride": stride,
            "x": [_r(v) for v in model.x[::stride]],
            **({"y": [_r(v) for v in model.y[::stride]]} if spec.dimension == 2 else {}),
        },
        "temperature": _field(model, field, stride),
        "summary": {
            **_stats(model, field),
            "max_at": {"x": _r(model.x[hot % nx]), "y": _r(model.y[hot // nx])},
        },
        "heat_flows": {s: _r(v) for s, v in flows.items()} | {"generation": _r(gen_total)},
        "energy_balance": balance,
        "probes": [
            {
                "requested": {"x": p.x, "y": p.y},
                "node": {"x": _r(model.x[n % nx]), "y": _r(model.y[n // nx])},
                "temperature": _r(field[n]),
            }
            for p, n in zip(spec.probes, probes_at, strict=True)
        ],
        **({"history": history, "time": _r(t_end)} if spec.analysis == "transient" else {}),
        "analytic": analytic_out,
        "refinement": refinement,
        "diagnostics": {
            "nodes": model.n,
            "unknowns": model.m,
            "half_bandwidth": model.band,
            "estimated_operations": cost,
            "operation_budget": cap.work,
            **({"stability": stability} if stability else {}),
            "solve_ms": int((time.perf_counter() - t_start) * 1000),
        },
    }
    scheme = (
        "steady" if spec.analysis == "steady" else f"{spec.scheme.replace('_', ' ')} time stepping"
    )
    return OpResult(
        output=output,
        method=f"vertex-centred finite volume ({spec.dimension}D, {nx}"
        + (f" x {ny}" if spec.dimension == 2 else "")
        + f" nodes), {scheme}, banded Cholesky (pure Python)",
        checks=checks,
        normalized={"nodes": model.n, "unknowns": model.m},
        assumptions=[
            "constant, isotropic conductivity, density and specific heat",
            "uniform heat generation; boundary conditions constant in time",
            "conduction only inside the body (no radiation, no phase change, no motion)"
            + ("; 2D: no heat flow along the depth" if spec.dimension == 2 else ""),
        ],
        warnings=warnings,
        limitations=[
            "a simulation cannot independently establish that its model (geometry, material "
            "values, boundary conditions) represents the real object",
            "the discretisation error is estimated (refinement, analytic cases), not bounded "
            "rigorously, except for the 1D steady cases the scheme reproduces exactly",
            f"output values are rounded to {SIG} significant digits",
        ],
        precision=(
            f"grid dx={model.dx:.4g} m"
            + (f", dy={model.dy:.4g} m" if spec.dimension == 2 else "")
            + (f", dt={spec.time_step:g} s" if spec.time_step else "")
            + (
                f"; estimated discretisation error {refinement['estimated_error']:.2e}"
                if refinement and refinement.get("estimated_error") is not None
                else ""
            )
        ),
        convergence="not_applicable",
        input_units={
            "length": "m",
            "conductivity": "W/(m*K)",
            "density": "kg/m^3",
            "specific_heat": "J/(kg*K)",
            "heat_flux": "W/m^2",
            "h": "W/(m^2*K)",
            "heat_generation": "W/m^3",
            "time_step": "s",
            "temperature": spec.temperature_unit,
        },
    )


def _refine(
    spec: ThermalSpec,
    model: Model,
    field: list[float],
    scale: float,
    budget: int,
    checks: list[Check],
) -> dict[str, Any] | None:
    tol = spec.check_tolerance
    if spec.analysis == "steady":
        nx, ny = model.nx, model.ny
        two_d = spec.dimension == 2
        if (nx - 1) % 2 or nx < 5 or (two_d and ((ny - 1) % 2 or ny < 5)):
            checks.append(
                Check(
                    method="tolerance_refinement",
                    kind="numerical",
                    outcome="inconclusive",
                    coverage="full",
                    detail="grid refinement needs an odd number of nodes (>= 5) per direction",
                )
            )
            return None
        coarse = Model(spec, (nx + 1) // 2, (ny + 1) // 2 if two_d else 1)
        if _cost(coarse, spec, 0) > budget:
            _no_budget(checks, "the coarse-grid solve")
            return None
        tc = coarse.steady()
        diff = 0.0
        for jc in range(coarse.ny):
            for ic in range(coarse.nx):
                j = 2 * jc if two_d else 0
                diff = max(diff, abs(tc[jc * coarse.nx + ic] - field[j * nx + 2 * ic]))
        est = diff / 3  # second order in space: e_fine ~ (T_fine - T_coarse) / (2^2 - 1)
        ok = est <= tol * scale
        checks.append(
            Check(
                method="tolerance_refinement",
                kind="numerical",
                outcome="passed" if ok else "failed",
                coverage="full",
                detail=f"grid with half the resolution differs by up to {diff:.3e}; estimated "
                f"spatial error {est:.3e} ({est / scale:.2e} of the range; bound {tol:g})",
                residual=est / scale,
                tolerance=tol,
            )
        )
        return {
            "kind": "grid",
            "coarse_grid": [coarse.nx, coarse.ny],
            "max_difference": _r(diff),
            "estimated_error": est,
            "order": 2,
        }
    steps = 2 * (spec.steps or 0)
    if _cost(model, spec, steps) > budget:
        _no_budget(checks, "the half-time-step run")
        return None
    dt = (spec.time_step or 0.0) / 2
    fine, _, _ = model.transient(spec.initial_temperature or 0.0, dt, steps, spec.scheme, [])
    diff = max(abs(a - b) for a, b in zip(fine, field, strict=True))
    p = ORDER[spec.scheme]
    est = diff * 2**p / (2**p - 1)
    ok = est <= tol * scale
    checks.append(
        Check(
            method="tolerance_refinement",
            kind="numerical",
            outcome="passed" if ok else "failed",
            coverage="partial",
            detail=f"a run with half the time step differs by up to {diff:.3e}; estimated "
            f"time-discretisation error {est:.3e} ({est / scale:.2e} of the range; bound "
            f"{tol:g}); the spatial error is not included",
            residual=est / scale,
            tolerance=tol,
        )
    )
    return {
        "kind": "time_step",
        "half_step": dt,
        "max_difference": _r(diff),
        "estimated_error": est,
        "order": p,
    }


def _no_budget(checks: list[Check], what: str) -> None:
    checks.append(
        Check(
            method="tolerance_refinement",
            kind="numerical",
            outcome="inconclusive",
            coverage="full",
            detail=f"{what} would exceed the operation budget; not run",
        )
    )
