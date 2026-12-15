"""Pure-Python banded symmetric solver used by the structural and thermal domains.

The stiffness and conductance matrices of both domains are symmetric, sparse and (after the
boundary conditions are applied) positive definite. They are stored as a symmetric band (the
lower triangle within a half bandwidth ``b``) and factorised by a banded Cholesky
decomposition: ``N b^2 / 2`` multiply-adds to factorise and ``2 N b`` per solve, with no
optional package. A pivot that is not clearly positive means the matrix is singular or
indefinite; for a structure that is a mechanism (insufficient supports), for a thermal model a
problem without a fixed temperature level.
"""

from __future__ import annotations

import math
from collections.abc import Sequence


class NotPositiveDefinite(Exception):
    """The matrix has a pivot that is not clearly positive (``index`` is the equation)."""

    def __init__(self, index: int, pivot: float) -> None:
        super().__init__(f"pivot {pivot:.3e} at equation {index}")
        self.index, self.pivot = index, pivot


class Band:
    """A symmetric matrix of order ``n`` with half bandwidth ``b``: entries ``(i, j)`` with
    ``|i - j| <= b``. Row ``i`` stores ``A[i][i-b .. i]`` at positions ``0 .. b``."""

    def __init__(self, n: int, b: int) -> None:
        self.n, self.b = n, max(0, min(b, n - 1))
        self.rows = [[0.0] * (self.b + 1) for _ in range(n)]

    def add(self, i: int, j: int, v: float) -> None:
        if j > i:
            i, j = j, i
        d = i - j
        if d > self.b:
            raise IndexError(f"entry ({i}, {j}) outside the band {self.b}")
        self.rows[i][self.b - d] += v

    def get(self, i: int, j: int) -> float:
        if j > i:
            i, j = j, i
        d = i - j
        return 0.0 if d > self.b else self.rows[i][self.b - d]

    def diagonal(self) -> list[float]:
        return [r[self.b] for r in self.rows]

    def matvec(self, x: Sequence[float]) -> list[float]:
        n, b = self.n, self.b
        y = [0.0] * n
        for i in range(n):
            row = self.rows[i]
            j0 = max(0, i - b)
            s = 0.0
            xi = x[i]
            for j in range(j0, i):
                a = row[b - (i - j)]
                if a:
                    s += a * x[j]
                    y[j] += a * xi
            y[i] += s + row[b] * xi
        return y

    def copy(self) -> Band:
        out = Band.__new__(Band)
        out.n, out.b = self.n, self.b
        out.rows = [list(r) for r in self.rows]
        return out


class Cholesky:
    """``A = L L^T`` of a :class:`Band` (the band is copied, not modified)."""

    def __init__(self, a: Band, *, rel_pivot: float = 1e-11) -> None:
        n, b = a.n, a.b
        scale = max((abs(d) for d in a.diagonal()), default=1.0) or 1.0
        lo = [list(r) for r in a.rows]  # lo[i][b - (i - j)] = L[i][j]
        for i in range(n):
            li = lo[i]
            j0 = max(0, i - b)
            for j in range(j0, i):
                lj = lo[j]
                k0 = max(j0, j - b)
                s = li[b - (i - j)]
                # sum_k L[i][k] L[j][k] for k in [k0, j)
                oi, oj = b - i, b - j
                for k in range(k0, j):
                    s -= li[oi + k] * lj[oj + k]
                li[b - (i - j)] = s / lj[b]
            s = li[b]
            for k in range(j0, i):
                v = li[b - i + k]
                s -= v * v
            if not s > rel_pivot * scale or not math.isfinite(s):
                raise NotPositiveDefinite(i, s)
            li[b] = math.sqrt(s)
        self.n, self.b, self.lo = n, b, lo

    def solve(self, rhs: Sequence[float]) -> list[float]:
        n, b, lo = self.n, self.b, self.lo
        y = list(rhs)
        for i in range(n):  # L y = rhs
            li = lo[i]
            s = y[i]
            off = b - i
            for k in range(max(0, i - b), i):
                s -= li[off + k] * y[k]
            y[i] = s / li[b]
        for i in range(n - 1, -1, -1):  # L^T x = y
            yi = y[i] / lo[i][b]
            y[i] = yi
            li = lo[i]
            off = b - i
            for k in range(max(0, i - b), i):
                y[k] -= li[off + k] * yi
        return y


def factor_cost(n: int, b: int) -> int:
    """Multiply-adds of a factorisation (used for the work budget)."""
    return n * (b + 1) * (b + 2) // 2


def solve_cost(n: int, b: int) -> int:
    return 2 * n * (b + 1)


def rcm_order(n: int, adjacency: Sequence[set[int]]) -> list[int]:
    """Reverse Cuthill-McKee ordering of a graph (reduces the bandwidth)."""
    seen = [False] * n
    order: list[int] = []
    degree = [len(a) for a in adjacency]
    for start in sorted(range(n), key=lambda v: degree[v]):
        if seen[start]:
            continue
        seen[start] = True
        queue = [start]
        head = 0
        while head < len(queue):
            v = queue[head]
            head += 1
            for w in sorted(adjacency[v], key=lambda u: degree[u]):
                if not seen[w]:
                    seen[w] = True
                    queue.append(w)
        order.extend(queue)
    order.reverse()
    return order
