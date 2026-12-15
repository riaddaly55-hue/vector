"""Spatial intelligence and AR foundations: camera calibration, planar pose, metric measurement
on a calibrated plane, geometric monocular depth estimates and persisted AR anchors.

Pure Python (no numpy), no I/O except :class:`AnchorStore`, no Guardian, no web framework.
Pixels never reach this package: it works on corner coordinates that the user's browser
extracted from a frame the user captured. See docs/spatial.md.
"""

from vector.spatial.anchors import Anchor, AnchorStore, new_anchor, project_anchor
from vector.spatial.calibration import Calibration, board_points, calibrate
from vector.spatial.camera import Camera, Pose, SpatialComputeError
from vector.spatial.depth import depth_from_ground, depth_from_size
from vector.spatial.measure import Measurement, measure, pixel_to_plane
from vector.spatial.pose import PoseEstimate, estimate_pose

TOOL_IDS = (
    "spatial.calibrate",
    "spatial.pose",
    "spatial.measure",
    "spatial.depth",
    "spatial.anchor_create",
    "spatial.anchor_list",
    "spatial.anchor_project",
)

__all__ = [
    "TOOL_IDS",
    "Anchor",
    "AnchorStore",
    "Calibration",
    "Camera",
    "Measurement",
    "Pose",
    "PoseEstimate",
    "SpatialComputeError",
    "board_points",
    "calibrate",
    "depth_from_ground",
    "depth_from_size",
    "estimate_pose",
    "measure",
    "new_anchor",
    "pixel_to_plane",
    "project_anchor",
]
