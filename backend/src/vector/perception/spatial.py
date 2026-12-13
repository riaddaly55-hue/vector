"""The four spatial levels and the only legal ways to move between them.

A position the camera pipeline reports always says how much is actually known:

``image_2d``
    A point or box in normalised image coordinates. This is all a single ordinary camera frame
    establishes. It is a place in the picture, not in the room.
``relative_3d``
    A camera-frame direction combined with a depth that was *not measured* (estimated from apparent
    size, a monocular depth model, or an assumption). Good for ordering and rough layout only; the
    uncertainty is large and is carried with the value.
``metric_3d``
    Camera-frame coordinates in metres. Requires **both** a measured depth (depth sensor, stereo,
    a known-size calibration target) **and** calibrated intrinsics. Nothing in v0 produces this; the
    type exists so a future sensor cannot be confused with an estimate.
``world_tracked``
    Metric coordinates in a world frame that a tracker (WebXR, ARCore/ARKit, visual-inertial
    odometry) keeps stable across frames. Requires a metric position and a tracker pose.

Promotion is never implicit: :func:`lift` and :func:`to_world` refuse to produce a higher level
than their inputs justify, and the reason is recorded in ``basis``.

Camera frame: x right, y down, z forward (away from the camera), metres. Mirrored frames are
un-mirrored before projection, so x always matches the physical scene.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Literal

from vector.geometry import transform as tf
from vector.perception.observation import Box, Point2

Level = Literal["image_2d", "relative_3d", "metric_3d", "world_tracked"]
LEVELS: tuple[Level, ...] = ("image_2d", "relative_3d", "metric_3d", "world_tracked")
DepthSource = Literal["measured", "estimated", "assumed"]

# a typical webcam horizontal field of view, used only when nothing is calibrated
ASSUMED_HFOV_DEG = 65.0


class SpatialError(ValueError):
    pass


@dataclass(frozen=True)
class Intrinsics:
    """Pinhole intrinsics in pixels. ``calibrated`` is False when derived from an assumed FOV."""

    fx: float
    fy: float
    cx: float
    cy: float
    width: int
    height: int
    calibrated: bool

    @staticmethod
    def assumed(width: int, height: int, hfov_deg: float = ASSUMED_HFOV_DEG) -> Intrinsics:
        if width <= 0 or height <= 0 or not (10.0 <= hfov_deg <= 170.0):
            raise SpatialError("invalid frame size or field of view")
        f = (width / 2) / math.tan(math.radians(hfov_deg) / 2)
        return Intrinsics(f, f, width / 2, height / 2, width, height, calibrated=False)


@dataclass(frozen=True)
class Depth:
    value_m: float
    sigma_m: float
    source: DepthSource

    def __post_init__(self) -> None:
        if not (0.0 < self.value_m < 1000.0) or self.sigma_m < 0.0:
            raise SpatialError("depth must be positive with a non-negative uncertainty")


@dataclass(frozen=True)
class Position:
    """A position at one of the four levels.

    ``coords`` is (x, y) for ``image_2d`` (normalised) and (x, y, z) otherwise. ``sigma`` is the
    one-standard-deviation uncertainty per axis in the same units (None when unknown);
    ``frame`` names the coordinate frame.
    """

    level: Level
    coords: tuple[float, ...]
    frame: str
    confidence: float
    sigma: tuple[float, ...] | None
    basis: tuple[str, ...] = field(default_factory=tuple)

    def as_dict(self) -> dict[str, object]:
        return {
            "level": self.level,
            "coords": [round(c, 4) for c in self.coords],
            "frame": self.frame,
            "confidence": round(self.confidence, 3),
            "sigma": None if self.sigma is None else [round(s, 4) for s in self.sigma],
            "basis": list(self.basis),
            "is_measurement": self.level in ("metric_3d", "world_tracked"),
        }


def image_point(p: Point2 | Box, *, confidence: float) -> Position:
    """The image position of a point, or of a box centre."""
    x, y = (p.cx, p.cy) if isinstance(p, Box) else (p.x, p.y)
    return Position("image_2d", (x, y), "image_normalised", confidence, None, ("2D detection",))


def ray(pos: Position, intr: Intrinsics, *, mirrored: bool = False) -> tf.Vec:
    """Unit direction in the camera frame through an image point. No depth is implied."""
    if pos.level != "image_2d":
        raise SpatialError("a ray is cast from an image_2d position")
    u, v = pos.coords
    if mirrored:
        u = 1.0 - u
    d = ((u * intr.width - intr.cx) / intr.fx, (v * intr.height - intr.cy) / intr.fy, 1.0)
    n = tf.norm(d)
    return (d[0] / n, d[1] / n, d[2] / n)


def lift(pos: Position, intr: Intrinsics, depth: Depth, *, mirrored: bool = False) -> Position:
    """Image point + depth → camera-frame point, at the level the inputs justify."""
    d = ray(pos, intr, mirrored=mirrored)
    z = depth.value_m
    p = (d[0] / d[2] * z, d[1] / d[2] * z, z)
    measured = depth.source == "measured"
    basis = [
        f"depth {depth.source}",
        "intrinsics calibrated"
        if intr.calibrated
        else "intrinsics assumed from a typical field of view",
    ]
    if measured and intr.calibrated:
        level: Level = "metric_3d"
    else:
        level = "relative_3d"
        if measured:
            basis.append("not metric: intrinsics are not calibrated")
        else:
            basis.append("not metric: depth was not measured")
    s = depth.sigma_m
    lateral = (abs(p[0]) / z * s if z else s, abs(p[1]) / z * s if z else s)
    conf = pos.confidence * (1.0 if level == "metric_3d" else min(1.0, 0.5 * z / (z + s)))
    return Position(level, p, "camera", conf, (lateral[0], lateral[1], s), tuple(basis))


def to_world(pos: Position, pose: tf.Transform | None, *, tracker: str | None) -> Position:
    """Camera-frame metric point → world-tracked point using a tracker's camera pose."""
    if pos.level != "metric_3d":
        raise SpatialError(f"only metric_3d positions can be world-tracked (got {pos.level})")
    if pose is None or not tracker:
        raise SpatialError("world tracking needs a camera pose from a tracker")
    ok, why = tf.valid(pose)
    if not ok:
        raise SpatialError(f"invalid tracker pose: {why}")
    x, y, z = pos.coords
    w = tf.apply(pose, (x, y, z))
    # a rotation mixes the axes, so the per-axis uncertainty becomes the largest one (conservative)
    sigma = None if pos.sigma is None else (max(pos.sigma),) * 3
    return Position(
        "world_tracked",
        w,
        f"world:{tracker}",
        pos.confidence,
        sigma,
        (*pos.basis, f"pose from {tracker}"),
    )


@dataclass(frozen=True)
class Anchor:
    """A named position that remembers which space it lives in. Screen anchors follow the screen;
    world anchors exist only when a tracker supplied the pose."""

    id: str
    position: Position

    @property
    def space(self) -> Literal["screen", "camera", "world"]:
        if self.position.level == "image_2d":
            return "screen"
        if self.position.level == "world_tracked":
            return "world"
        return "camera"

    def as_dict(self) -> dict[str, object]:
        return {"id": self.id, "space": self.space, "position": self.position.as_dict()}


def capabilities(
    *, depth_sensor: bool = False, calibrated: bool = False, tracker: str | None = None
) -> dict[str, object]:
    """Which levels this client can reach. v0 browsers report none of the three inputs."""
    reach: list[Level] = ["image_2d", "relative_3d"]
    if depth_sensor and calibrated:
        reach.append("metric_3d")
        if tracker:
            reach.append("world_tracked")
    return {
        "levels": reach,
        "depth_sensor": depth_sensor,
        "calibrated_intrinsics": calibrated,
        "tracker": tracker,
        "note": "relative_3d is an estimate for ordering and rough layout, never a measurement",
    }
