"""Rigid transforms in pure Python.

A transform ``T = (R, t)`` maps a point from a child frame to its parent frame:
``p_parent = R · p_child + t``. Composition ``compose(A, B)`` is "B inside A" (apply B, then
A): world transforms are composed from the root down. Rotations come from Euler angles in
degrees applied about the parent's fixed X, then Y, then Z axes (``R = Rz·Ry·Rx``).

Only rigid transforms exist (no scale or shear), so the inverse is exact:
``(R, t)^-1 = (Rᵀ, -Rᵀ·t)``. ``valid`` checks that a rotation is orthonormal with
determinant +1 and that every entry is finite.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

Vec = tuple[float, float, float]
Mat = tuple[Vec, Vec, Vec]  # rows
Transform = tuple[Mat, Vec]

I3: Mat = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
ZERO: Vec = (0.0, 0.0, 0.0)
IDENTITY: Transform = (I3, ZERO)
TOL = 1e-9


def add(a: Vec, b: Vec) -> Vec:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def sub(a: Vec, b: Vec) -> Vec:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def scale(a: Vec, s: float) -> Vec:
    return (a[0] * s, a[1] * s, a[2] * s)


def dot(a: Vec, b: Vec) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a: Vec, b: Vec) -> Vec:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def norm(a: Vec) -> float:
    return math.sqrt(dot(a, a))


def mat_vec(m: Mat, v: Vec) -> Vec:
    return (dot(m[0], v), dot(m[1], v), dot(m[2], v))


def transpose(m: Mat) -> Mat:
    return (
        (m[0][0], m[1][0], m[2][0]),
        (m[0][1], m[1][1], m[2][1]),
        (m[0][2], m[1][2], m[2][2]),
    )


def mat_mul(a: Mat, b: Mat) -> Mat:
    bt = transpose(b)
    return (
        (dot(a[0], bt[0]), dot(a[0], bt[1]), dot(a[0], bt[2])),
        (dot(a[1], bt[0]), dot(a[1], bt[1]), dot(a[1], bt[2])),
        (dot(a[2], bt[0]), dot(a[2], bt[1]), dot(a[2], bt[2])),
    )


def det(m: Mat) -> float:
    return dot(m[0], cross(m[1], m[2]))


def rotation(deg: Sequence[float]) -> Mat:
    """``Rz·Ry·Rx`` for angles (about X, Y, Z) in degrees."""
    rx, ry, rz = (math.radians(a) for a in deg)
    cx, sx, cy, sy, cz, sz = (
        math.cos(rx),
        math.sin(rx),
        math.cos(ry),
        math.sin(ry),
        math.cos(rz),
        math.sin(rz),
    )
    mx: Mat = ((1.0, 0.0, 0.0), (0.0, cx, -sx), (0.0, sx, cx))
    my: Mat = ((cy, 0.0, sy), (0.0, 1.0, 0.0), (-sy, 0.0, cy))
    mz: Mat = ((cz, -sz, 0.0), (sz, cz, 0.0), (0.0, 0.0, 1.0))
    return _clean(mat_mul(mz, mat_mul(my, mx)))


def _clean(m: Mat) -> Mat:
    """Snap round-off (|x| < 1e-15) to zero so exact rotations stay exact."""
    return tuple(tuple(0.0 if abs(x) < 1e-15 else x for x in row) for row in m)  # type: ignore[return-value]


def make(translation: Sequence[float], deg: Sequence[float] = (0.0, 0.0, 0.0)) -> Transform:
    t = (float(translation[0]), float(translation[1]), float(translation[2]))
    return (rotation(deg), t)


def compose(a: Transform, b: Transform) -> Transform:
    """``a ∘ b``: apply ``b`` first, then ``a``."""
    return (mat_mul(a[0], b[0]), add(mat_vec(a[0], b[1]), a[1]))


def inverse(t: Transform) -> Transform:
    rt = transpose(t[0])
    return (rt, scale(mat_vec(rt, t[1]), -1.0))


def apply(t: Transform, p: Vec) -> Vec:
    return add(mat_vec(t[0], p), t[1])


def apply_dir(t: Transform, d: Vec) -> Vec:
    return mat_vec(t[0], d)


def valid(t: Transform, tol: float = 1e-9) -> tuple[bool, str]:
    r, v = t
    if not all(math.isfinite(x) for row in r for x in row) or not all(math.isfinite(x) for x in v):
        return False, "non-finite entry"
    rrt = mat_mul(r, transpose(r))
    err = max(abs(rrt[i][j] - (1.0 if i == j else 0.0)) for i in range(3) for j in range(3))
    if err > tol:
        return False, f"rotation not orthonormal (error {err:.2e})"
    if det(r) < 0:
        return False, "rotation is a reflection (determinant -1)"
    return True, ""


def close(a: Transform, b: Transform, tol: float = 1e-9) -> bool:
    return all(
        abs(x - y) <= tol
        for ra, rb in zip(a[0], b[0], strict=True)
        for x, y in zip(ra, rb, strict=True)
    ) and all(abs(x - y) <= tol for x, y in zip(a[1], b[1], strict=True))


def quaternion(m: Mat) -> tuple[float, float, float, float]:
    """Unit quaternion ``(x, y, z, w)`` of a rotation matrix (glTF order)."""
    tr = m[0][0] + m[1][1] + m[2][2]
    if tr > 0:
        s = math.sqrt(tr + 1.0) * 2
        w, x, y, z = (
            0.25 * s,
            (m[2][1] - m[1][2]) / s,
            (m[0][2] - m[2][0]) / s,
            (m[1][0] - m[0][1]) / s,
        )
    elif m[0][0] > m[1][1] and m[0][0] > m[2][2]:
        s = math.sqrt(1.0 + m[0][0] - m[1][1] - m[2][2]) * 2
        w, x, y, z = (
            (m[2][1] - m[1][2]) / s,
            0.25 * s,
            (m[0][1] + m[1][0]) / s,
            (m[0][2] + m[2][0]) / s,
        )
    elif m[1][1] > m[2][2]:
        s = math.sqrt(1.0 + m[1][1] - m[0][0] - m[2][2]) * 2
        w, x, y, z = (
            (m[0][2] - m[2][0]) / s,
            (m[0][1] + m[1][0]) / s,
            0.25 * s,
            (m[1][2] + m[2][1]) / s,
        )
    else:
        s = math.sqrt(1.0 + m[2][2] - m[0][0] - m[1][1]) * 2
        w, x, y, z = (
            (m[1][0] - m[0][1]) / s,
            (m[0][2] + m[2][0]) / s,
            (m[1][2] + m[2][1]) / s,
            0.25 * s,
        )
    n = math.sqrt(x * x + y * y + z * z + w * w)
    q = (x / n, y / n, z / n, w / n)
    return q if q[3] >= 0 else (-q[0], -q[1], -q[2], -q[3])


def from_quaternion(q: Sequence[float]) -> Mat:
    x, y, z, w = q
    return (
        (1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)),
        (2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)),
        (2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)),
    )
