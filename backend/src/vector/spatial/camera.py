"""Pinhole camera with two radial distortion coefficients, and rigid poses.

Conventions (the same as ``vector.perception.spatial``): camera frame x right, y down, z
forward, metres; pixel coordinates (u, v) with v growing downwards and the *centre* of the
top-left pixel at (0, 0) (the OpenCV convention; the browser's corner detector uses it too).
A :class:`Pose` maps *world* (target) coordinates to camera coordinates:
``X_cam = R X_world + t`` with ``R = rodrigues(rvec)``.

Distortion model (Brown, radial only): for normalised coordinates (x, y) = (X/Z, Y/Z) and
r^2 = x^2 + y^2, the distorted point is (x, y) * (1 + k1 r^2 + k2 r^4); then
u = fx * x_d + cx, v = fy * y_d + cy. Zero skew is assumed.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from vector.spatial import linalg as la

Point2 = tuple[float, float]
Point3 = tuple[float, float, float]


class SpatialComputeError(ValueError):
    """Bad input or a degenerate configuration; the message says which."""


@dataclass(frozen=True)
class Camera:
    fx: float
    fy: float
    cx: float
    cy: float
    k1: float = 0.0
    k2: float = 0.0
    width: int = 0
    height: int = 0

    def __post_init__(self) -> None:
        vals = (self.fx, self.fy, self.cx, self.cy, self.k1, self.k2)
        if not all(math.isfinite(v) for v in vals) or self.fx <= 0 or self.fy <= 0:
            raise SpatialComputeError("focal lengths must be positive and all values finite")

    @property
    def params(self) -> list[float]:
        return [self.fx, self.fy, self.cx, self.cy, self.k1, self.k2]

    @staticmethod
    def from_params(p: Sequence[float], width: int = 0, height: int = 0) -> Camera:
        return Camera(p[0], p[1], p[2], p[3], p[4], p[5], width, height)

    def matrix(self) -> la.Mat:
        return [[self.fx, 0.0, self.cx], [0.0, self.fy, self.cy], [0.0, 0.0, 1.0]]

    def as_dict(self) -> dict[str, float | int]:
        return {
            "fx": self.fx,
            "fy": self.fy,
            "cx": self.cx,
            "cy": self.cy,
            "k1": self.k1,
            "k2": self.k2,
            "width": self.width,
            "height": self.height,
        }

    # ---- normalised <-> pixel -------------------------------------------------------------

    def distort(self, x: float, y: float) -> Point2:
        r2 = x * x + y * y
        d = 1.0 + self.k1 * r2 + self.k2 * r2 * r2
        return x * d, y * d

    def to_pixel(self, x: float, y: float) -> Point2:
        xd, yd = self.distort(x, y)
        return self.fx * xd + self.cx, self.fy * yd + self.cy

    def undistort_pixel(self, u: float, v: float, *, iterations: int = 30) -> Point2:
        """Pixel -> undistorted normalised coordinates (fixed-point inversion of the radial
        model; converges for the moderate distortion of ordinary webcams and phones)."""
        xd, yd = (u - self.cx) / self.fx, (v - self.cy) / self.fy
        x, y = xd, yd
        for _ in range(iterations):
            r2 = x * x + y * y
            d = 1.0 + self.k1 * r2 + self.k2 * r2 * r2
            if d <= 0.1:
                raise SpatialComputeError(
                    "pixel is outside the valid range of the distortion model"
                )
            nx, ny = xd / d, yd / d
            if abs(nx - x) < 1e-14 and abs(ny - y) < 1e-14:
                x, y = nx, ny
                break
            x, y = nx, ny
        return x, y

    def project(self, pose: Pose, p: Sequence[float]) -> tuple[Point2, float]:
        """World point -> (pixel, camera-frame depth Z). Depth <= 0 means behind the camera
        and the pixel is then meaningless."""
        xc = pose.apply(p)
        z = xc[2]
        if abs(z) < 1e-12:
            return (math.nan, math.nan), z
        return self.to_pixel(xc[0] / z, xc[1] / z), z


@dataclass(frozen=True)
class Pose:
    rvec: tuple[float, float, float]
    tvec: tuple[float, float, float]

    @staticmethod
    def from_params(p: Sequence[float]) -> Pose:
        return Pose((p[0], p[1], p[2]), (p[3], p[4], p[5]))

    @staticmethod
    def from_matrix(r: la.Mat, t: Sequence[float]) -> Pose:
        rv = la.rotation_vector(r)
        return Pose((rv[0], rv[1], rv[2]), (t[0], t[1], t[2]))

    @property
    def params(self) -> list[float]:
        return [*self.rvec, *self.tvec]

    def rotation(self) -> la.Mat:
        return la.rodrigues(self.rvec)

    def apply(self, p: Sequence[float]) -> Point3:
        r = self.rotation()
        x = la.matvec(r, p)
        return x[0] + self.tvec[0], x[1] + self.tvec[1], x[2] + self.tvec[2]

    def camera_centre(self) -> Point3:
        """The camera position in world coordinates, ``-R^T t``."""
        rt = la.transpose(self.rotation())
        c = la.matvec(rt, self.tvec)
        return -c[0], -c[1], -c[2]

    def as_dict(self) -> dict[str, object]:
        c = self.camera_centre()
        return {
            "rvec": list(self.rvec),
            "tvec": list(self.tvec),
            "rotation": self.rotation(),
            "camera_position": list(c),
            "angle_deg": math.degrees(la.norm(self.rvec)),
        }


def project_points(cam: Camera, pose: Pose, pts: Sequence[Sequence[float]]) -> list[Point2]:
    r = pose.rotation()
    t = pose.tvec
    out: list[Point2] = []
    for p in pts:
        x = r[0][0] * p[0] + r[0][1] * p[1] + r[0][2] * p[2] + t[0]
        y = r[1][0] * p[0] + r[1][1] * p[1] + r[1][2] * p[2] + t[1]
        z = r[2][0] * p[0] + r[2][1] * p[1] + r[2][2] * p[2] + t[2]
        out.append(cam.to_pixel(x / z, y / z))
    return out
