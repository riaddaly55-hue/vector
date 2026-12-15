"""Spatial tools (WP-SPATIAL): calibration, planar pose, metric measurement, geometric depth and
AR anchors. See docs/spatial.md.

* ``spatial.calibrate``, ``spatial.pose``, ``spatial.measure``, ``spatial.depth`` and
  ``spatial.anchor_project`` are read-only computation on numbers the caller supplies (corner
  coordinates, never pixels) and need the R0 capability ``spatial.compute``.
* ``spatial.anchor_list`` reads the anchor store (R0, ``spatial.compute``).
* ``spatial.anchor_create`` writes one row to the application's database: low-risk local
  persistence, R1 capability ``spatial.anchor_write``. Deleting an anchor is an owner action
  on the REST API, not a tool.

Bind the anchor store with ``spatial_tools(AnchorStore(db))``; without one, the anchor tools
report themselves unavailable and the compute tools still work.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from vector.guardian.models import CapabilitySpec, Risk
from vector.spatial import anchors as AN
from vector.spatial import depth as DE
from vector.spatial.calibration import board_points, calibrate
from vector.spatial.camera import Camera, Pose, SpatialComputeError
from vector.spatial.measure import BASIS, measure, pixel_to_plane
from vector.spatial.pose import PoseEstimate, estimate_pose
from vector.tools.base import Args, Handler, Out, Tool, ToolContext, define
from vector.tools.models import Limits, ToolError

COMPUTE = "spatial.compute"
ANCHOR_WRITE = "spatial.anchor_write"
CALIBRATE, POSE, MEASURE, DEPTH = (
    "spatial.calibrate",
    "spatial.pose",
    "spatial.measure",
    "spatial.depth",
)
ANCHOR_CREATE, ANCHOR_LIST, ANCHOR_PROJECT = (
    "spatial.anchor_create",
    "spatial.anchor_list",
    "spatial.anchor_project",
)

# Guardian catalogue entries for these tools (added to vector.guardian.models.CAPABILITIES on
# integration).
CAPABILITY_SPECS = (
    CapabilitySpec(
        COMPUTE,
        Risk.R0,
        description="Camera geometry on numbers the caller supplies (calibration, planar pose, "
        "measurement on a calibrated plane, geometric depth, anchor projection) and reading "
        "stored AR anchors; no frames, no camera control, no files, network or processes",
    ),
    CapabilitySpec(
        ANCHOR_WRITE,
        Risk.R1,
        description="Store a named AR anchor (a point or plane in a calibration target's frame) "
        "in the local database; no images",
    ),
)

_DOC = (
    " Pure-Python geometry; the browser extracts corner coordinates from a frame the user "
    "captured, and no pixels reach the server. See docs/spatial.md."
)

Pt = tuple[float, float]


class CameraIn(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    fx: float = Field(gt=0, lt=1e6)
    fy: float = Field(gt=0, lt=1e6)
    cx: float = Field(ge=-1e5, le=1e5)
    cy: float = Field(ge=-1e5, le=1e5)
    k1: float = Field(default=0.0, ge=-10, le=10)
    k2: float = Field(default=0.0, ge=-100, le=100)
    width: int = Field(default=0, ge=0, le=20000)
    height: int = Field(default=0, ge=0, le=20000)
    calibrated: bool = True

    def camera(self) -> Camera:
        return Camera(self.fx, self.fy, self.cx, self.cy, self.k1, self.k2, self.width, self.height)


class BoardIn(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    cols: int = Field(ge=2, le=40, description="inner corners per row")
    rows: int = Field(ge=2, le=40, description="inner corners per column")
    square_m: float = Field(gt=0, lt=10)


class PoseIn(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    rvec: tuple[float, float, float]
    tvec: tuple[float, float, float]
    covariance: list[list[float]] | None = Field(default=None, max_length=6)

    def pose(self) -> Pose:
        return Pose(self.rvec, self.tvec)


class CalibrateArgs(Args):
    board: BoardIn
    width: int = Field(gt=0, le=20000)
    height: int = Field(gt=0, le=20000)
    views: list[list[Pt]] = Field(min_length=2, max_length=40)

    @model_validator(mode="after")
    def _counts(self) -> CalibrateArgs:
        n = self.board.cols * self.board.rows
        if any(len(v) != n for v in self.views):
            raise ValueError(f"every view needs exactly cols x rows = {n} corners, in board order")
        return self


class PoseArgs(Args):
    camera: CameraIn
    board: BoardIn
    pixels: list[Pt] = Field(min_length=4, max_length=1600)
    pixel_sigma: float | None = Field(default=None, ge=0, le=100)


class _WithPose(Args):
    camera: CameraIn
    pose: PoseIn | None = None
    board: BoardIn | None = None
    board_pixels: list[Pt] | None = Field(default=None, max_length=1600)

    @model_validator(mode="after")
    def _pose_given(self) -> _WithPose:
        if self.pose is None and (self.board is None or self.board_pixels is None):
            raise ValueError("give a pose, or a board with its corner pixels in this view")
        return self


class MeasureArgs(_WithPose):
    pixels: list[Pt] = Field(min_length=1, max_length=64)
    pixel_sigma: float = Field(default=0.5, ge=0, le=100)


class DepthArgs(Args):
    camera: CameraIn
    mode: Literal["size", "ground"]
    # size mode
    size_m: float | None = Field(default=None, gt=0, lt=1000)
    size_sigma_m: float = Field(default=0.0, ge=0)
    size_measured: bool = False
    extent_px: float | None = Field(default=None, gt=0, lt=1e5)
    extent_sigma_px: float = Field(default=1.0, ge=0)
    axis: Literal["horizontal", "vertical"] = "horizontal"
    focal_sigma_px: float = Field(default=0.0, ge=0)
    # ground mode (and the object's centre for size mode)
    pixel: Pt | None = None
    camera_height_m: float | None = Field(default=None, gt=0, lt=100)
    height_sigma_m: float = Field(default=0.0, ge=0)
    pitch_deg: float | None = Field(default=None, gt=-89, lt=89)
    pitch_sigma_deg: float = Field(default=0.0, ge=0)
    pixel_sigma: float = Field(default=1.0, ge=0)
    measured_mounting: bool = False


class AnchorCreateArgs(Args):
    name: str = Field(min_length=1, max_length=80)
    kind: Literal["point", "plane"] = "point"
    frame: str = Field(min_length=3, max_length=72, pattern=r"^[a-z]+:[A-Za-z0-9_.-]{1,64}$")
    position: tuple[float, float, float] | None = None
    # or: place the anchor where a pixel's ray meets the target plane (Z = 0)
    pixel: Pt | None = None
    camera: CameraIn | None = None
    pose: PoseIn | None = None
    normal: tuple[float, float, float] | None = None
    extent_m: float | None = Field(default=None, gt=0, le=100)
    sigma_m: float | None = Field(default=None, ge=0, lt=1000)
    note: str = Field(default="", max_length=300)


class AnchorListArgs(Args):
    frame: str | None = Field(default=None, max_length=72)
    limit: int = Field(default=200, ge=1, le=2000)


class AnchorProjectArgs(_WithPose):
    frame: str = Field(min_length=3, max_length=72)
    anchor_ids: list[str] | None = Field(default=None, max_length=500)


class SpatialOut(Out):
    data: dict[str, Any]
    text: str = ""


def _fail(exc: Exception) -> ToolError:
    return ToolError("invalid_input", str(exc), status=422)


def _pose_of(
    a: _WithPose, cam: Camera
) -> tuple[Pose, list[list[float]] | None, PoseEstimate | None]:
    if a.pose is not None:
        return a.pose.pose(), a.pose.covariance, None
    assert a.board is not None and a.board_pixels is not None
    obj = board_points(a.board.cols, a.board.rows, a.board.square_m)
    if len(a.board_pixels) != len(obj):
        raise SpatialComputeError(f"board_pixels needs {len(obj)} corners in board order")
    est = estimate_pose(cam, obj, a.board_pixels)
    return est.pose, est.covariance, est


def spatial_tools(anchors: AN.AnchorStore | None = None) -> list[Tool]:
    def store() -> AN.AnchorStore:
        if anchors is None:
            raise ToolError("unavailable", "the anchor store is not configured", status=503)
        return anchors

    async def _calibrate(a: CalibrateArgs, ctx: ToolContext) -> SpatialOut:
        obj = board_points(a.board.cols, a.board.rows, a.board.square_m)
        try:
            cal = calibrate([obj] * len(a.views), a.views, a.width, a.height)
        except SpatialComputeError as exc:
            raise _fail(exc) from exc
        c = cal.camera
        return SpatialOut(
            data=cal.as_dict(),
            text=f"fx {c.fx:.1f} fy {c.fy:.1f} cx {c.cx:.1f} cy {c.cy:.1f} k1 {c.k1:.4f} "
            f"k2 {c.k2:.4f}; reprojection RMS {cal.rms_px:.3f} px over {len(a.views)} views",
        )

    async def _pose(a: PoseArgs, ctx: ToolContext) -> SpatialOut:
        obj = board_points(a.board.cols, a.board.rows, a.board.square_m)
        if len(a.pixels) != len(obj):
            raise ToolError(
                "invalid_input", f"pixels needs {len(obj)} corners in board order", status=422
            )
        try:
            est = estimate_pose(a.camera.camera(), obj, a.pixels, pixel_sigma=a.pixel_sigma)
        except SpatialComputeError as exc:
            raise _fail(exc) from exc
        d = est.as_dict()
        d["calibrated"] = a.camera.calibrated
        return SpatialOut(
            data=d, text=f"target at {d['distance_m']:.3f} m, reprojection RMS {est.rms_px:.3f} px"
        )

    async def _measure(a: MeasureArgs, ctx: ToolContext) -> SpatialOut:
        cam = a.camera.camera()
        try:
            pose, cov, est = _pose_of(a, cam)
            sigma = a.pixel_sigma
            m = measure(cam, pose, a.pixels, pixel_sigma=sigma, pose_covariance=cov)
        except SpatialComputeError as exc:
            raise _fail(exc) from exc
        d = m.as_dict()
        if not a.camera.calibrated:
            d["level"] = "relative_3d"
            d["basis"] = [*BASIS, "not metric: intrinsics are not calibrated"]
        if est is not None:
            d["pose"] = est.as_dict()
        text = (
            f"distance {m.distance_m:.4f} m ± {m.distance_sigma_m:.4f} m (1 sigma)"
            if m.distance_m is not None and m.distance_sigma_m is not None
            else f"{len(m.points)} point(s) on the target plane"
        )
        return SpatialOut(data=d, text=text)

    async def _depth(a: DepthArgs, ctx: ToolContext) -> SpatialOut:
        cam = a.camera.camera()
        try:
            if a.mode == "size":
                if a.size_m is None or a.extent_px is None:
                    raise SpatialComputeError("size mode needs size_m and extent_px")
                est = DE.depth_from_size(
                    cam,
                    size_m=a.size_m,
                    extent_px=a.extent_px,
                    axis=a.axis,
                    centre_px=a.pixel,
                    size_sigma_m=a.size_sigma_m,
                    extent_sigma_px=a.extent_sigma_px,
                    focal_sigma_px=a.focal_sigma_px,
                    calibrated=a.camera.calibrated,
                    size_measured=a.size_measured,
                )
            else:
                if a.pixel is None or a.camera_height_m is None or a.pitch_deg is None:
                    raise SpatialComputeError("ground mode needs pixel, camera_height_m, pitch_deg")
                est = DE.depth_from_ground(
                    cam,
                    pixel=a.pixel,
                    camera_height_m=a.camera_height_m,
                    pitch_deg=a.pitch_deg,
                    height_sigma_m=a.height_sigma_m,
                    pitch_sigma_deg=a.pitch_sigma_deg,
                    pixel_sigma=a.pixel_sigma,
                    calibrated=a.camera.calibrated,
                    measured_mounting=a.measured_mounting,
                )
        except SpatialComputeError as exc:
            raise _fail(exc) from exc
        return SpatialOut(
            data=est.as_dict(),
            text=f"estimated depth {est.depth_m:.3f} m ± {est.sigma_m:.3f} m ({est.level})",
        )

    async def _anchor_create(a: AnchorCreateArgs, ctx: ToolContext) -> SpatialOut:
        st = store()
        try:
            if a.position is not None:
                pos: tuple[float, float, float] = a.position
                basis = "position given"
            elif a.pixel is not None and a.camera is not None and a.pose is not None:
                x, y = pixel_to_plane(a.camera.camera(), a.pose.pose(), *a.pixel)
                pos, basis = (x, y, 0.0), "pixel ray intersected with the target plane"
            else:
                raise SpatialComputeError("give a position, or a pixel with camera and pose")
            normal = a.normal
            if a.kind == "plane" and normal is None:
                normal = (0.0, 0.0, -1.0)  # the target plane, facing the camera side
            anchor = AN.new_anchor(
                name=a.name,
                kind=a.kind,
                frame=a.frame,
                position=pos,
                normal=normal if a.kind == "plane" else None,
                extent_m=a.extent_m if a.kind == "plane" else None,
                sigma_m=a.sigma_m,
                note=a.note,
                actor=ctx.actor,
                meta={"basis": basis, "execution_id": ctx.execution_id},
            )
            saved = st.create(anchor)
        except SpatialComputeError as exc:
            raise _fail(exc) from exc
        return SpatialOut(data=saved.as_dict(), text=f"anchor {saved.name!r} stored ({saved.id})")

    async def _anchor_list(a: AnchorListArgs, ctx: ToolContext) -> SpatialOut:
        items = store().list(frame=a.frame, limit=a.limit)
        return SpatialOut(
            data={"items": [x.as_dict() for x in items]}, text=f"{len(items)} anchor(s)"
        )

    async def _anchor_project(a: AnchorProjectArgs, ctx: ToolContext) -> SpatialOut:
        cam = a.camera.camera()
        try:
            pose, _, _ = _pose_of(a, cam)
        except SpatialComputeError as exc:
            raise _fail(exc) from exc
        items = store().list(frame=a.frame)
        if a.anchor_ids is not None:
            wanted = set(a.anchor_ids)
            items = [x for x in items if x.id in wanted]
        out = [AN.project_anchor(cam, pose, x) for x in items]
        return SpatialOut(
            data={"frame": a.frame, "pose": pose.as_dict(), "anchors": out},
            text=f"{sum(1 for o in out if o['drawable'])} of {len(out)} anchor(s) drawable",
        )

    def health_store(ctx: ToolContext) -> tuple[str, list[str]]:
        if anchors is None:
            return "unavailable", ["the anchor store is not configured"]
        return "available", []

    def health_ok(ctx: ToolContext) -> tuple[str, list[str]]:
        return "available", []

    def scopes(cap: str, tid: str) -> Callable[[Any, ToolContext], list[tuple[str, str | None]]]:
        return lambda args, ctx: [(cap, tid)]

    def sources(args: Any, out: Any) -> tuple[str, str, str | None, list[str]]:
        texts = [out.text]
        for item in out.data.get("items", []) if isinstance(out.data, dict) else []:
            if isinstance(item, dict):
                texts += [str(item.get("name", "")), str(item.get("note", ""))]
        return ("tool", "spatial", None, texts)

    defs: list[tuple[str, str, str, type[Args], Handler, str, str, int, bool]] = [
        (
            CALIBRATE,
            "Spatial Calibrate",
            "Calibrate a camera from 2+ views of a checkerboard's inner corners (Zhang's method: "
            "homographies, closed-form intrinsics, two radial distortion terms, "
            "Levenberg-Marquardt). Returns fx, fy, cx, cy, k1, k2 with one-sigma values, per-view "
            "poses and the reprojection RMS.",
            CalibrateArgs,
            _calibrate,
            COMPUTE,
            "compute",
            0,
            False,
        ),
        (
            POSE,
            "Spatial Pose",
            "Pose of a known checkerboard from one view with a calibrated camera (planar PnP), "
            "with its covariance and reprojection RMS.",
            PoseArgs,
            _pose,
            COMPUTE,
            "compute",
            0,
            False,
        ),
        (
            MEASURE,
            "Spatial Measure",
            "Points (metres) on the plane of a calibrated target for image pixels, and the "
            "distance between two pixels, with one-sigma uncertainty from pixel noise and pose.",
            MeasureArgs,
            _measure,
            COMPUTE,
            "compute",
            0,
            False,
        ),
        (
            DEPTH,
            "Spatial Depth",
            "Geometric monocular depth estimate: from an object's known size, or from a ground "
            "pixel with the camera's height and pitch. Not learned depth; assumptions stated.",
            DepthArgs,
            _depth,
            COMPUTE,
            "compute",
            0,
            False,
        ),
        (
            ANCHOR_CREATE,
            "Spatial Anchor Create",
            "Store a named AR anchor (point or plane) in a calibration target's frame, from a "
            "position or from a pixel on the target plane.",
            AnchorCreateArgs,
            _anchor_create,
            ANCHOR_WRITE,
            "local_write",
            1,
            True,
        ),
        (
            ANCHOR_LIST,
            "Spatial Anchor List",
            "List stored AR anchors, optionally in one frame.",
            AnchorListArgs,
            _anchor_list,
            COMPUTE,
            "none",
            0,
            True,
        ),
        (
            ANCHOR_PROJECT,
            "Spatial Anchor Project",
            "Project a frame's stored anchors into a camera view (pixels, depth, plane "
            "polygons) so an overlay can be drawn.",
            AnchorProjectArgs,
            _anchor_project,
            COMPUTE,
            "compute",
            0,
            True,
        ),
    ]
    tools: list[Tool] = []
    for tid, name, desc, a_model, handler, cap, side, risk, needs_store in defs:
        d = define(
            id=tid,
            name=name,
            description=desc,
            category="perception",  # ToolCategory has no "spatial" yet (see docs/spatial.md)
            input_model=a_model,
            output_model=SpatialOut,
            capabilities=(cap,),
            risk=risk,
            side_effect=side,
            status="implemented",
            timeout_s=60.0,
            limits=Limits(max_input_bytes=400_000, max_output_bytes=400_000),
            idempotent=side != "local_write",
            documentation=desc + _DOC,
        )
        tools.append(
            Tool(
                d,
                a_model,
                SpatialOut,
                handler,
                scopes(cap, tid),
                sources,
                health_store if needs_store else health_ok,
            )
        )
    return tools


__all__ = [
    "ANCHOR_WRITE",
    "CAPABILITY_SPECS",
    "COMPUTE",
    "SpatialOut",
    "spatial_tools",
]
