"""Metric measurement on a calibrated plane.

With calibrated intrinsics and the pose of a plane (the target's Z = 0 plane, from
:mod:`vector.spatial.pose`), every pixel that sees the plane corresponds to exactly one point
on it: undistort the pixel, cast the ray from the camera centre and intersect it with the
plane. Distances between such points are metric.

Uncertainty is first-order (linearised) propagation of two sources, taken as independent:

* pixel noise, isotropic with ``pixel_sigma`` per coordinate (use the reprojection RMS of the
  calibration or of the pose fit, or the user's clicking accuracy);
* the pose covariance from the pose fit.

The intrinsics are treated as exact (their one-sigma values are reported by the calibration and
are normally much smaller in effect). The result is only valid for points that really lie on
the plane: a point above or below it is measured where its ray meets the plane.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from vector.spatial import linalg as la
from vector.spatial.camera import Camera, Point2, Pose, SpatialComputeError

PlanePoint = tuple[float, float]
BASIS = (
    "calibrated intrinsics",
    "plane pose from a known-size target",
    "valid only for points on that plane",
    "first-order uncertainty from pixel noise and pose covariance",
)


def pixel_to_plane(cam: Camera, pose: Pose, u: float, v: float) -> PlanePoint:
    """The target-plane point (X, Y) seen at pixel (u, v)."""
    x, y = cam.undistort_pixel(u, v)
    rt = la.transpose(pose.rotation())
    c = pose.camera_centre()
    d = la.matvec(rt, [x, y, 1.0])
    if abs(d[2]) < 1e-12:
        raise SpatialComputeError("the ray is parallel to the plane")
    lam = -c[2] / d[2]
    if lam <= 0:
        raise SpatialComputeError("the plane is not visible at this pixel (behind the camera)")
    return c[0] + lam * d[0], c[1] + lam * d[1]


def _jac(f: Callable[[list[float]], list[float]], x: Sequence[float]) -> la.Mat:
    """Rows = outputs, columns = inputs (central differences)."""
    cols: list[list[float]] = []
    for k in range(len(x)):
        h = 1e-6 * max(1.0, abs(x[k]))
        a, b = list(x), list(x)
        a[k] += h
        b[k] -= h
        fa, fb = f(a), f(b)
        cols.append([(p - q) / (2 * h) for p, q in zip(fa, fb, strict=True)])
    return la.transpose(cols)


def _propagate(j: la.Mat, cov: Sequence[Sequence[float]]) -> la.Mat:
    return la.matmul(la.matmul(j, cov), la.transpose(j))


@dataclass(frozen=True)
class Measurement:
    points: list[PlanePoint]
    point_sigma: list[tuple[float, float]]  # one-sigma per axis, metres
    distance_m: float | None
    distance_sigma_m: float | None
    pixel_sigma: float

    def as_dict(self) -> dict[str, object]:
        return {
            "points_m": [list(p) for p in self.points],
            "point_sigma_m": [list(s) for s in self.point_sigma],
            "distance_m": self.distance_m,
            "distance_sigma_m": self.distance_sigma_m,
            "pixel_sigma": self.pixel_sigma,
            "frame": "target plane (Z = 0), metres",
            "level": "metric_3d",
            "basis": list(BASIS),
        }


def measure(
    cam: Camera,
    pose: Pose,
    pixels: Sequence[Point2],
    *,
    pixel_sigma: float,
    pose_covariance: Sequence[Sequence[float]] | None = None,
) -> Measurement:
    """Plane points for 1..n pixels; with exactly two pixels also their distance."""
    if not pixels:
        raise SpatialComputeError("no pixels to measure")
    if pixel_sigma < 0 or not math.isfinite(pixel_sigma):
        raise SpatialComputeError("pixel_sigma must be a non-negative number")
    cov_pose = pose_covariance or la.zeros(6, 6)
    if len(cov_pose) != 6 or any(len(r) != 6 for r in cov_pose):
        raise SpatialComputeError("pose covariance must be 6x6")
    pts = [pixel_to_plane(cam, pose, u, v) for u, v in pixels]
    p0 = pose.params

    sig: list[tuple[float, float]] = []
    for u, v in pixels:

        def at_pixel(q: list[float]) -> list[float]:
            return list(pixel_to_plane(cam, pose, q[0], q[1]))

        def at_pose(q: list[float], u: float = u, v: float = v) -> list[float]:
            return list(pixel_to_plane(cam, Pose.from_params(q), u, v))

        jp = _jac(at_pixel, [u, v])
        jq = _jac(at_pose, p0)
        c = _propagate(jp, [[pixel_sigma**2, 0.0], [0.0, pixel_sigma**2]])
        c2 = _propagate(jq, cov_pose)
        sig.append((math.sqrt(c[0][0] + c2[0][0]), math.sqrt(c[1][1] + c2[1][1])))

    dist = dsig = None
    if len(pixels) == 2:
        (ua, va), (ub, vb) = pixels

        def dist_of(px: list[float], q: Sequence[float]) -> list[float]:
            ps = Pose.from_params(q)
            a = pixel_to_plane(cam, ps, px[0], px[1])
            b = pixel_to_plane(cam, ps, px[2], px[3])
            return [math.hypot(a[0] - b[0], a[1] - b[1])]

        dist = dist_of([ua, va, ub, vb], p0)[0]
        jp = _jac(lambda x: dist_of(x, p0), [ua, va, ub, vb])
        jq = _jac(lambda q: dist_of([ua, va, ub, vb], q), p0)
        var = pixel_sigma**2 * sum(x * x for x in jp[0]) + _propagate(jq, cov_pose)[0][0]
        dsig = math.sqrt(max(var, 0.0))
    return Measurement(pts, sig, dist, dsig, pixel_sigma)
