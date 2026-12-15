"""Levenberg–Marquardt least squares over residual *blocks*.

A block is a function of a subset of the parameters (e.g. one view of a calibration target
depends on the shared intrinsics and on that view's pose only). The Jacobian of each block is
taken by central differences on that subset, and ``J^T J`` is accumulated block by block, so
the cost is proportional to the number of residuals, not residuals x parameters.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from vector.spatial import linalg as la

BlockFn = Callable[[list[float]], list[float]]


@dataclass(frozen=True)
class Block:
    indices: tuple[int, ...]
    fn: BlockFn


@dataclass(frozen=True)
class LMResult:
    params: list[float]
    residuals: list[float]
    cost: float  # sum of squared residuals
    jtj: la.Mat  # at the solution (no damping)
    iterations: int
    converged: bool

    @property
    def rms(self) -> float:
        return math.sqrt(self.cost / max(1, len(self.residuals)))

    def covariance(self, sigma2: float | None = None) -> la.Mat:
        """Parameter covariance ``s^2 (J^T J)^-1``; ``s^2`` defaults to the residual variance
        ``cost / (m - n)``."""
        m, n = len(self.residuals), len(self.params)
        s2 = sigma2 if sigma2 is not None else self.cost / max(1, m - n)
        inv = la.inverse(self.jtj)
        return [[s2 * x for x in row] for row in inv]


def _eval(blocks: Sequence[Block], p: list[float]) -> list[list[float]]:
    return [b.fn([p[i] for i in b.indices]) for b in blocks]


def _jacobian(block: Block, p: list[float]) -> list[list[float]]:
    """Columns of the block Jacobian (one per index), central differences."""
    sub = [p[i] for i in block.indices]
    cols: list[list[float]] = []
    for k in range(len(sub)):
        h = 1e-6 * max(1.0, abs(sub[k]))
        a = list(sub)
        b = list(sub)
        a[k] += h
        b[k] -= h
        ra, rb = block.fn(a), block.fn(b)
        cols.append([(x - y) / (2 * h) for x, y in zip(ra, rb, strict=True)])
    return cols


def _normal(
    blocks: Sequence[Block], p: list[float], res: list[list[float]]
) -> tuple[la.Mat, la.Vec]:
    n = len(p)
    jtj = la.zeros(n, n)
    jtr = [0.0] * n
    for b, r in zip(blocks, res, strict=True):
        cols = _jacobian(b, p)
        idx = b.indices
        for a_, ia in enumerate(idx):
            ca = cols[a_]
            jtr[ia] += sum(x * y for x, y in zip(ca, r, strict=True))
            for b_ in range(a_, len(idx)):
                ib = idx[b_]
                v = sum(x * y for x, y in zip(ca, cols[b_], strict=True))
                jtj[ia][ib] += v
                if ib != ia:
                    jtj[ib][ia] += v
    return jtj, jtr


def levenberg_marquardt(
    p0: Sequence[float],
    blocks: Sequence[Block],
    *,
    max_iterations: int = 100,
    tol: float = 1e-12,
) -> LMResult:
    p = list(map(float, p0))
    res = _eval(blocks, p)
    cost = sum(x * x for r in res for x in r)
    mu = 1e-3
    converged = False
    it = 0
    jtj, jtr = _normal(blocks, p, res)
    for it in range(1, max_iterations + 1):  # noqa: B007 - reported after the loop
        accepted = False
        for _ in range(12):
            a = [row[:] for row in jtj]
            for i in range(len(p)):
                a[i][i] += mu * max(jtj[i][i], 1e-12)
            try:
                step = la.solve(a, [-x for x in jtr])
            except la.LinAlgError:
                mu *= 10.0
                continue
            cand = [x + d for x, d in zip(p, step, strict=True)]
            try:
                cres = _eval(blocks, cand)
                ccost = sum(x * x for r in cres for x in r)
            except (ValueError, ZeroDivisionError, OverflowError):
                ccost = math.inf
                cres = res
            if math.isfinite(ccost) and ccost < cost:
                small = math.sqrt(sum(d * d for d in step)) <= tol * (
                    math.sqrt(sum(x * x for x in p)) + tol
                )
                rel = (cost - ccost) <= tol * max(cost, 1e-300)
                p, res, cost = cand, cres, ccost
                mu = max(mu / 10.0, 1e-12)
                accepted = True
                if small or rel:
                    converged = True
                break
            mu *= 10.0
        if not accepted:
            converged = True  # no descent direction left: at a (local) minimum
            break
        if converged:
            break
        jtj, jtr = _normal(blocks, p, res)
    jtj, _ = _normal(blocks, p, res)
    flat = [x for r in res for x in r]
    return LMResult(p, flat, cost, jtj, it, converged)
