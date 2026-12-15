"""Monocular depth *foundations*: two geometric estimates from a single image.

These are closed-form pinhole geometry, **not learned depth** and not a depth sensor. Each one
rests on a stated assumption, and the uncertainty is first-order propagation of the inputs'
one-sigma values. Neither is promoted to ``metric_3d`` unless the camera is calibrated *and* the
assumption's inputs were measured (see ``level`` in the results).

``depth_from_size``
    An object of known physical extent ``S`` (metres) spans ``s`` pixels along an image axis:
    ``Z = f * S / s`` (f = fx for a horizontal extent, fy for a vertical one). Assumes the
    measured extent is roughly fronto-parallel (perpendicular to the optical axis); a tilted
    object makes ``s`` smaller and the estimate too far.

``depth_from_ground``
    A pixel on a flat, level ground, seen by a camera at a known height ``h`` above it, pitched
    down by ``theta`` with zero roll. The pixel's ray meets the ground plane at camera depth
    ``Z = h / (y_n cos(theta) + sin(theta))`` (y_n the undistorted normalised image row). Pixels
    at or above the horizon have no ground intersection and are refused.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal

from vector.spatial.camera import Camera, SpatialComputeError

Axis = Literal["horizontal", "vertical"]


@dataclass(frozen=True)
class DepthEstimate:
    depth_m: float  # along the optical axis (camera Z)
    sigma_m: float
    point_camera_m: tuple[float, float, float]
    level: Literal["relative_3d", "metric_3d"]
    method: str
    assumptions: tuple[str, ...]
    extra: dict[str, float]

    def as_dict(self) -> dict[str, object]:
        return {
            "depth_m": self.depth_m,
            "sigma_m": self.sigma_m,
            "point_camera_m": list(self.point_camera_m),
            "level": self.level,
            "method": self.method,
            "assumptions": list(self.assumptions),
            "kind": "geometric estimate (not learned depth, not a depth sensor)",
            **self.extra,
        }


def _num_sigma(f: Callable[[list[float]], float], x: Sequence[float], s: Sequence[float]) -> float:
    var = 0.0
    for k in range(len(x)):
        if s[k] == 0:
            continue
        h = 1e-6 * max(1.0, abs(x[k]))
        a, b = list(x), list(x)
        a[k] += h
        b[k] -= h
        g = (f(a) - f(b)) / (2 * h)
        var += (g * s[k]) ** 2
    return math.sqrt(var)


def depth_from_size(
    cam: Camera,
    *,
    size_m: float,
    extent_px: float,
    axis: Axis = "horizontal",
    centre_px: tuple[float, float] | None = None,
    size_sigma_m: float = 0.0,
    extent_sigma_px: float = 1.0,
    focal_sigma_px: float = 0.0,
    calibrated: bool = True,
    size_measured: bool = False,
) -> DepthEstimate:
    if not (0.0 < size_m < 1000.0) or extent_px <= 0:
        raise SpatialComputeError("size and pixel extent must be positive")
    if min(size_sigma_m, extent_sigma_px, focal_sigma_px) < 0:
        raise SpatialComputeError("uncertainties must be non-negative")
    f = cam.fx if axis == "horizontal" else cam.fy

    def z_of(x: list[float]) -> float:
        return x[0] * x[1] / x[2]

    z = z_of([f, size_m, extent_px])
    sz = _num_sigma(z_of, [f, size_m, extent_px], [focal_sigma_px, size_sigma_m, extent_sigma_px])
    cu, cv = centre_px if centre_px is not None else (cam.cx, cam.cy)
    xn, yn = cam.undistort_pixel(cu, cv)
    metric = calibrated and size_measured
    assumptions = [
        "the measured extent is roughly perpendicular to the optical axis",
        "size measured" if size_measured else "size nominal (typical size, not measured)",
        "intrinsics calibrated" if calibrated else "intrinsics assumed",
    ]
    return DepthEstimate(
        z,
        sz,
        (xn * z, yn * z, z),
        "metric_3d" if metric else "relative_3d",
        "pinhole similar triangles: Z = f * size / extent",
        tuple(assumptions),
        {"focal_px": f, "range_m": z * math.sqrt(1 + xn * xn + yn * yn)},
    )


def _ground(cam: Camera, h: float, pitch_rad: float, u: float, v: float) -> tuple[float, ...]:
    xn, yn = cam.undistort_pixel(u, v)
    c, s = math.cos(pitch_rad), math.sin(pitch_rad)
    down = yn * c + s  # downward component (level frame) of the ray (xn, yn, 1)
    if down <= 1e-9:
        raise SpatialComputeError("the pixel is at or above the horizon: no ground intersection")
    z = h / down
    fwd = z * (-yn * s + c)
    return z, xn * z, yn * z, fwd, math.hypot(xn * z, fwd)


def depth_from_ground(
    cam: Camera,
    *,
    pixel: tuple[float, float],
    camera_height_m: float,
    pitch_deg: float,
    height_sigma_m: float = 0.0,
    pitch_sigma_deg: float = 0.0,
    pixel_sigma: float = 1.0,
    calibrated: bool = True,
    measured_mounting: bool = False,
) -> DepthEstimate:
    if not (0.0 < camera_height_m < 100.0) or not (-89.0 < pitch_deg < 89.0):
        raise SpatialComputeError("camera height must be positive and pitch within (-89, 89) deg")
    u, v = pixel
    pr = math.radians(pitch_deg)
    z, x, y, fwd, ground = _ground(cam, camera_height_m, pr, u, v)
    xs = [camera_height_m, pr, u, v]
    ss = [height_sigma_m, math.radians(pitch_sigma_deg), pixel_sigma, pixel_sigma]
    sz = _num_sigma(lambda q: _ground(cam, q[0], q[1], q[2], q[3])[0], xs, ss)
    sg = _num_sigma(lambda q: _ground(cam, q[0], q[1], q[2], q[3])[4], xs, ss)
    metric = calibrated and measured_mounting
    return DepthEstimate(
        z,
        sz,
        (x, y, z),
        "metric_3d" if metric else "relative_3d",
        "ray / ground-plane intersection from camera height and pitch",
        (
            "the point is on flat, level ground",
            "camera roll is zero",
            "height and pitch measured" if measured_mounting else "height and pitch assumed",
            "intrinsics calibrated" if calibrated else "intrinsics assumed",
        ),
        {"ground_distance_m": ground, "ground_distance_sigma_m": sg, "forward_m": fwd},
    )
