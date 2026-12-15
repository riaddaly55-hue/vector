"""Pose of a known planar target from one view (planar PnP), with its uncertainty.

The observed pixels are undistorted with the calibrated camera, a homography from the target
plane to normalised image coordinates gives an initial pose (``H ~ [r1 r2 t]``), and
Levenberg–Marquardt refines the six pose parameters against the reprojection error. The pose
covariance is ``s^2 (J^T J)^-1`` with ``s`` the given pixel noise, or the residual estimate.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from vector.spatial import linalg as la
from vector.spatial.calibration import homography, pose_from_homography
from vector.spatial.camera import Camera, Point2, Pose, SpatialComputeError, project_points
from vector.spatial.optimize import Block, levenberg_marquardt

MIN_POINTS = 4


@dataclass(frozen=True)
class PoseEstimate:
    pose: Pose
    rms_px: float
    covariance: la.Mat  # 6x6 over (rvec, tvec)
    pixel_sigma: float
    points: int

    def sigma(self) -> dict[str, float]:
        d = [math.sqrt(max(self.covariance[i][i], 0.0)) for i in range(6)]
        return {
            "rotation_deg": math.degrees(math.sqrt(d[0] ** 2 + d[1] ** 2 + d[2] ** 2)),
            "tx_m": d[3],
            "ty_m": d[4],
            "tz_m": d[5],
        }

    def as_dict(self) -> dict[str, object]:
        return {
            "pose": self.pose.as_dict(),
            "rms_px": self.rms_px,
            "pixel_sigma": self.pixel_sigma,
            "sigma": self.sigma(),
            "covariance": self.covariance,
            "points": self.points,
            "distance_m": la.norm(self.pose.tvec),
            "method": "planar homography initialisation + Levenberg-Marquardt on reprojection",
        }


def estimate_pose(
    cam: Camera,
    objects: Sequence[tuple[float, float, float]],
    pixels: Sequence[Point2],
    *,
    pixel_sigma: float | None = None,
) -> PoseEstimate:
    if len(objects) != len(pixels) or len(pixels) < MIN_POINTS:
        raise SpatialComputeError(f"pose needs at least {MIN_POINTS} matched points")
    if any(abs(p[2]) > 1e-12 for p in objects):
        raise SpatialComputeError("object points must lie on the target plane Z = 0")
    norm_pts = [cam.undistort_pixel(u, v) for u, v in pixels]
    h = homography([(p[0], p[1]) for p in objects], norm_pts)
    init = pose_from_homography(la.eye(3), h)

    def fn(q: list[float]) -> list[float]:
        proj = project_points(cam, Pose.from_params(q), objects)
        out: list[float] = []
        for (u, v), (uo, vo) in zip(proj, pixels, strict=True):
            out.append(u - uo)
            out.append(v - vo)
        return out

    res = levenberg_marquardt(init.params, [Block(tuple(range(6)), fn)])
    n = len(pixels)
    rms = math.sqrt(res.cost / n)
    s2 = pixel_sigma**2 if pixel_sigma is not None else res.cost / max(1, 2 * n - 6)
    try:
        cov = res.covariance(s2)
    except la.LinAlgError as exc:
        raise SpatialComputeError("the pose is not determined by these points") from exc
    pose = Pose.from_params(res.params)
    if pose.tvec[2] <= 0:
        raise SpatialComputeError("the target would be behind the camera")
    return PoseEstimate(pose, rms, cov, math.sqrt(s2), n)
