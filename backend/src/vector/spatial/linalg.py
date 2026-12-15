"""Small dense linear algebra in pure Python, sized for camera geometry (at most a few dozen
unknowns). Matrices are lists of rows. Nothing here allocates more than O(n^2) memory.

* :func:`eigh` — cyclic Jacobi eigen-decomposition of a symmetric matrix.
* :func:`null_vector` — the right singular vector of the smallest singular value (the
  minimiser of ``|A x|`` with ``|x| = 1``), via the eigenvector of ``A^T A``.
* :func:`solve` / :func:`inverse` — Gaussian elimination with partial pivoting.
* Rotations: Rodrigues vectors, nearest rotation (polar decomposition).
"""

from __future__ import annotations

import math
from collections.abc import Sequence

Mat = list[list[float]]
Vec = list[float]


class LinAlgError(ValueError):
    pass


def zeros(n: int, m: int) -> Mat:
    return [[0.0] * m for _ in range(n)]


def eye(n: int) -> Mat:
    return [[1.0 if i == j else 0.0 for j in range(n)] for i in range(n)]


def transpose(a: Sequence[Sequence[float]]) -> Mat:
    return [list(col) for col in zip(*a, strict=True)]


def matmul(a: Sequence[Sequence[float]], b: Sequence[Sequence[float]]) -> Mat:
    bt = transpose(b)
    return [[sum(x * y for x, y in zip(row, col, strict=True)) for col in bt] for row in a]


def matvec(a: Sequence[Sequence[float]], v: Sequence[float]) -> Vec:
    return [sum(x * y for x, y in zip(row, v, strict=True)) for row in a]


def gram(a: Sequence[Sequence[float]]) -> Mat:
    """``A^T A`` without forming the transpose of a tall matrix."""
    n = len(a[0])
    g = zeros(n, n)
    for row in a:
        for i in range(n):
            ri = row[i]
            if ri == 0.0:
                continue
            gi = g[i]
            for j in range(i, n):
                gi[j] += ri * row[j]
    for i in range(n):
        for j in range(i):
            g[i][j] = g[j][i]
    return g


def eigh(s: Sequence[Sequence[float]], *, sweeps: int = 100, tol: float = 1e-15) -> tuple[Vec, Mat]:
    """Eigenvalues (ascending) and eigenvectors (as *columns* of the returned matrix) of a
    symmetric matrix by the cyclic Jacobi method."""
    n = len(s)
    a = [list(map(float, r)) for r in s]
    v = eye(n)
    for _ in range(sweeps):
        off = sum(a[i][j] ** 2 for i in range(n) for j in range(i + 1, n))
        scale = sum(a[i][i] ** 2 for i in range(n)) or 1.0
        if off <= tol * tol * scale:
            break
        for p in range(n - 1):
            for q in range(p + 1, n):
                apq = a[p][q]
                if abs(apq) < 1e-300:
                    continue
                theta = (a[q][q] - a[p][p]) / (2.0 * apq)
                t = math.copysign(1.0, theta) / (abs(theta) + math.sqrt(theta * theta + 1.0))
                c = 1.0 / math.sqrt(t * t + 1.0)
                sn = t * c
                for k in range(n):  # columns p, q
                    akp, akq = a[k][p], a[k][q]
                    a[k][p] = c * akp - sn * akq
                    a[k][q] = sn * akp + c * akq
                for k in range(n):  # rows p, q
                    apk, aqk = a[p][k], a[q][k]
                    a[p][k] = c * apk - sn * aqk
                    a[q][k] = sn * apk + c * aqk
                for k in range(n):
                    vkp, vkq = v[k][p], v[k][q]
                    v[k][p] = c * vkp - sn * vkq
                    v[k][q] = sn * vkp + c * vkq
    order = sorted(range(n), key=lambda i: a[i][i])
    vals = [a[i][i] for i in order]
    vecs = [[v[r][i] for i in order] for r in range(n)]
    return vals, vecs


def null_vector(a: Sequence[Sequence[float]]) -> Vec:
    """Unit ``x`` minimising ``|A x|`` (the smallest right singular vector)."""
    _, vecs = eigh(gram(a))
    return [row[0] for row in vecs]


def solve(a: Sequence[Sequence[float]], b: Sequence[float]) -> Vec:
    n = len(a)
    m = [[*map(float, a[i]), float(b[i])] for i in range(n)]
    for c in range(n):
        piv = max(range(c, n), key=lambda r: abs(m[r][c]))
        if abs(m[piv][c]) < 1e-300:
            raise LinAlgError("singular matrix")
        m[c], m[piv] = m[piv], m[c]
        pc = m[c]
        for r in range(c + 1, n):
            f = m[r][c] / pc[c]
            if f != 0.0:
                mr = m[r]
                for k in range(c, n + 1):
                    mr[k] -= f * pc[k]
    x = [0.0] * n
    for r in range(n - 1, -1, -1):
        x[r] = (m[r][n] - sum(m[r][k] * x[k] for k in range(r + 1, n))) / m[r][r]
    return x


def inverse(a: Sequence[Sequence[float]]) -> Mat:
    n = len(a)
    cols = [solve(a, [1.0 if i == j else 0.0 for i in range(n)]) for j in range(n)]
    return transpose(cols)


def inv3(m: Sequence[Sequence[float]]) -> Mat:
    return inverse(m)


# ---- 3-vectors and rotations -------------------------------------------------------------------


def cross(a: Sequence[float], b: Sequence[float]) -> Vec:
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def norm(a: Sequence[float]) -> float:
    return math.sqrt(sum(x * x for x in a))


def det3(m: Sequence[Sequence[float]]) -> float:
    return (
        m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1])
        - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
        + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0])
    )


def rodrigues(r: Sequence[float]) -> Mat:
    """Rotation matrix of a rotation vector (axis times angle in radians)."""
    th = norm(r)
    kx, ky, kz = r
    k = [[0.0, -kz, ky], [kz, 0.0, -kx], [-ky, kx, 0.0]]
    k2 = matmul(k, k)
    if th < 1e-8:
        a, b = 1.0 - th * th / 6.0, 0.5 - th * th / 24.0
    else:
        a, b = math.sin(th) / th, (1.0 - math.cos(th)) / (th * th)
    return [
        [(1.0 if i == j else 0.0) + a * k[i][j] + b * k2[i][j] for j in range(3)] for i in range(3)
    ]


def rotation_vector(rm: Sequence[Sequence[float]]) -> Vec:
    """Inverse of :func:`rodrigues` (angle in [0, pi])."""
    tr = rm[0][0] + rm[1][1] + rm[2][2]
    c = max(-1.0, min(1.0, (tr - 1.0) / 2.0))
    th = math.acos(c)
    w = [rm[2][1] - rm[1][2], rm[0][2] - rm[2][0], rm[1][0] - rm[0][1]]
    if th < 1e-6:
        return [x / 2.0 for x in w]
    if math.pi - th > 1e-4:
        f = th / (2.0 * math.sin(th))
        return [x * f for x in w]
    # near pi: axis from the largest diagonal of (R + I) / 2 = n n^T
    d = [(rm[i][i] + 1.0) / 2.0 for i in range(3)]
    i = max(range(3), key=lambda j: d[j])
    n = [0.0, 0.0, 0.0]
    n[i] = math.sqrt(max(d[i], 0.0))
    for j in range(3):
        if j != i:
            n[j] = (rm[i][j] + rm[j][i]) / (4.0 * n[i])
    if sum(n[k] * w[k] for k in range(3)) < 0:
        n = [-x for x in n]
    nn = norm(n)
    return [x / nn * th for x in n]


def nearest_rotation(m: Sequence[Sequence[float]]) -> Mat:
    """The rotation closest to ``m`` in the Frobenius norm (polar decomposition via the
    eigenvectors of ``M^T M``); the determinant is forced to +1."""
    vals, v = eigh(matmul(transpose(m), m))
    if vals[0] <= 1e-18:
        raise LinAlgError("cannot orthonormalise a rank-deficient matrix")
    vt = transpose(v)
    s_inv = [[(1.0 / math.sqrt(vals[i]) if i == j else 0.0) for j in range(3)] for i in range(3)]
    r = matmul(matmul(matmul(m, v), s_inv), vt)
    if det3(r) < 0:
        # flip the direction of the smallest singular value
        u = matmul(matmul(m, v), s_inv)
        for row in u:
            row[0] = -row[0]
        r = matmul(u, vt)
    return r
