"""Spatial intelligence (WP-SPATIAL): calibration, planar pose, metric measurement, geometric
depth and AR anchors.

Every test synthesises image points from a *known* camera (intrinsics, distortion, poses),
adds Gaussian pixel noise with a fixed seed, runs the real pipeline and compares the result to
the ground truth or to an analytic reference. Nothing here touches a camera.
"""

from __future__ import annotations

import asyncio
import contextlib
import math
import random
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from vector.spatial import linalg as la
from vector.spatial.anchors import AnchorStore, new_anchor, plane_corners, project_anchor
from vector.spatial.calibration import board_points, calibrate, homography
from vector.spatial.camera import Camera, Pose, SpatialComputeError, project_points
from vector.spatial.depth import depth_from_ground, depth_from_size
from vector.spatial.measure import measure, pixel_to_plane
from vector.spatial.pose import estimate_pose
from vector.tools.base import ToolContext
from vector.tools.models import ToolError
from vector.tools.spatial import CAPABILITY_SPECS, spatial_tools

TRUE = Camera(820.0, 805.0, 330.0, 245.0, -0.21, 0.09, 640, 480)
BOARD = (9, 6, 0.025)
POSES = [
    Pose((0.30, -0.20, 0.05), (-0.10, -0.06, 0.50)),
    Pose((-0.25, 0.30, -0.10), (-0.08, -0.07, 0.45)),
    Pose((0.10, 0.40, 0.20), (-0.12, -0.05, 0.55)),
    Pose((-0.35, -0.10, 0.30), (-0.09, -0.04, 0.42)),
    Pose((0.05, -0.35, -0.25), (-0.10, -0.08, 0.60)),
    Pose((0.20, 0.15, -0.40), (-0.11, -0.06, 0.48)),
]


def views(noise: float, seed: int = 7, cam: Camera = TRUE) -> list[list[tuple[float, float]]]:
    rng = random.Random(seed)  # noqa: S311 - seeded test noise
    obj = board_points(*BOARD)
    return [
        [(u + rng.gauss(0, noise), v + rng.gauss(0, noise)) for u, v in project_points(cam, p, obj)]
        for p in POSES
    ]


# ---- linear algebra ---------------------------------------------------------------------------


def test_jacobi_eigh_reconstructs_symmetric_matrix() -> None:
    rng = random.Random(3)  # noqa: S311 - seeded test noise
    a = [[rng.uniform(-1, 1) for _ in range(6)] for _ in range(6)]
    s = la.matmul(la.transpose(a), a)
    vals, v = la.eigh(s)
    assert vals == sorted(vals)
    d = [[vals[i] if i == j else 0.0 for j in range(6)] for i in range(6)]
    back = la.matmul(la.matmul(v, d), la.transpose(v))
    assert max(abs(back[i][j] - s[i][j]) for i in range(6) for j in range(6)) < 1e-10
    vtv = la.matmul(la.transpose(v), v)
    assert max(abs(vtv[i][j] - (i == j)) for i in range(6) for j in range(6)) < 1e-10


def test_rodrigues_roundtrip_including_near_pi() -> None:
    for r in [(0.1, -0.2, 0.3), (1e-9, 0.0, 0.0), (0.0, 0.0, math.pi - 1e-6), (2.0, 1.0, -0.5)]:
        rm = la.rodrigues(r)
        assert abs(la.det3(rm) - 1.0) < 1e-12
        back = la.rodrigues(la.rotation_vector(rm))
        assert max(abs(back[i][j] - rm[i][j]) for i in range(3) for j in range(3)) < 1e-9


def test_homography_exact_for_noise_free_points() -> None:
    obj = board_points(*BOARD)
    img = project_points(Camera(800, 800, 320, 240), POSES[0], obj)
    h = homography([(p[0], p[1]) for p in obj], img)
    for p, (u, v) in zip(obj, img, strict=True):
        w = h[2][0] * p[0] + h[2][1] * p[1] + h[2][2]
        assert abs((h[0][0] * p[0] + h[0][1] * p[1] + h[0][2]) / w - u) < 1e-6
        assert abs((h[1][0] * p[0] + h[1][1] * p[1] + h[1][2]) / w - v) < 1e-6


# ---- calibration ------------------------------------------------------------------------------


def test_calibration_noise_free_is_exact() -> None:
    obj = board_points(*BOARD)
    cal = calibrate([obj] * len(POSES), views(0.0), 640, 480)
    c = cal.camera
    assert abs(c.fx - TRUE.fx) < 1e-3 and abs(c.fy - TRUE.fy) < 1e-3
    assert abs(c.cx - TRUE.cx) < 1e-3 and abs(c.cy - TRUE.cy) < 1e-3
    assert abs(c.k1 - TRUE.k1) < 1e-5 and abs(c.k2 - TRUE.k2) < 1e-4
    assert cal.rms_px < 1e-5
    for est, true in zip(cal.poses, POSES, strict=True):
        assert max(abs(a - b) for a, b in zip(est.params, true.params, strict=True)) < 1e-6


@pytest.mark.parametrize("noise", [0.2, 0.5])
def test_calibration_recovers_intrinsics_under_noise(noise: float) -> None:
    obj = board_points(*BOARD)
    cal = calibrate([obj] * len(POSES), views(noise), 640, 480)
    c = cal.camera
    # within 2.5% focal and 10 px principal point (a small board at ~0.5 m with moderate tilts),
    # and within 4 sigma of the uncertainty the calibration itself reports
    assert abs(c.fx - TRUE.fx) / TRUE.fx < 0.025 and abs(c.fy - TRUE.fy) / TRUE.fy < 0.025
    assert abs(c.cx - TRUE.cx) < 10 and abs(c.cy - TRUE.cy) < 10
    assert cal.sigma["fx"] / c.fx < 0.01
    for name in ("fx", "fy", "cx", "cy", "k1"):
        assert abs(getattr(c, name) - getattr(TRUE, name)) < 4 * cal.sigma[name] + 1e-9, name
    assert abs(c.k1 - TRUE.k1) < 0.05
    # per-point RMS of 2D Gaussian noise is sqrt(2) * sigma (minus the fitted degrees of freedom)
    n = cal.points
    p = 6 + 6 * len(POSES)
    expected = math.sqrt(2) * noise * math.sqrt((2 * n - p) / (2 * n))
    assert abs(cal.rms_px - expected) / expected < 0.15
    assert cal.converged
    # the closed form alone (no distortion) is further from the truth than the refinement
    assert abs(cal.initial.fx - TRUE.fx) >= abs(c.fx - TRUE.fx) - 0.5


def test_calibration_refuses_degenerate_input() -> None:
    obj = board_points(*BOARD)
    v = views(0.0)
    with pytest.raises(SpatialComputeError):
        calibrate([obj], v[:1], 640, 480)  # one view
    with pytest.raises(SpatialComputeError):
        # the same view twice gives no new constraint on the intrinsics
        calibrate([obj, obj], [v[0], v[0]], 640, 480)


# ---- pose and measurement ---------------------------------------------------------------------


def test_planar_pose_recovery() -> None:
    obj = board_points(*BOARD)
    rng = random.Random(11)  # noqa: S311 - seeded test noise
    truth = Pose((0.25, -0.3, 0.1), (-0.1, -0.05, 0.6))
    img = [
        (u + rng.gauss(0, 0.3), v + rng.gauss(0, 0.3)) for u, v in project_points(TRUE, truth, obj)
    ]
    est = estimate_pose(TRUE, obj, img)
    rd = la.matmul(la.transpose(est.pose.rotation()), truth.rotation())
    angle = math.degrees(la.norm(la.rotation_vector(rd)))
    assert angle < 0.5
    assert la.norm([a - b for a, b in zip(est.pose.tvec, truth.tvec, strict=True)]) < 0.003
    s = est.sigma()
    assert 0 < s["tz_m"] < 0.005 and abs(est.pose.tvec[2] - truth.tvec[2]) < 5 * s["tz_m"]
    assert est.rms_px < 0.6


def test_pixel_to_plane_inverts_projection() -> None:
    pose = Pose((0.4, 0.1, -0.2), (-0.05, 0.02, 0.7))
    for x, y in [(0.0, 0.0), (0.1, 0.05), (-0.03, 0.12)]:
        (u, v), z = TRUE.project(pose, (x, y, 0.0))
        assert z > 0
        bx, by = pixel_to_plane(TRUE, pose, u, v)
        assert abs(bx - x) < 1e-9 and abs(by - y) < 1e-9


def test_metric_distance_accuracy_and_uncertainty() -> None:
    """Measure a 0.15 m segment on the target plane in a view whose pose was estimated from
    noisy corners; repeat over noise draws and check the reported sigma is honest."""
    obj = board_points(*BOARD)
    truth = Pose((0.3, -0.25, 0.05), (-0.1, -0.06, 0.55))
    a, b = (0.02, 0.03, 0.0), (0.17, 0.03, 0.0)  # 0.15 m apart, both on the plane
    errors: list[float] = []
    sigmas: list[float] = []
    for seed in range(12):
        rng = random.Random(100 + seed)  # noqa: S311 - seeded test noise
        noise = 0.4
        img = [
            (u + rng.gauss(0, noise), v + rng.gauss(0, noise))
            for u, v in project_points(TRUE, truth, obj)
        ]
        est = estimate_pose(TRUE, obj, img, pixel_sigma=noise)
        pa, _ = TRUE.project(truth, a)
        pb, _ = TRUE.project(truth, b)
        px = [
            (pa[0] + rng.gauss(0, noise), pa[1] + rng.gauss(0, noise)),
            (pb[0] + rng.gauss(0, noise), pb[1] + rng.gauss(0, noise)),
        ]
        m = measure(TRUE, est.pose, px, pixel_sigma=noise, pose_covariance=est.covariance)
        assert m.distance_m is not None and m.distance_sigma_m is not None
        errors.append(m.distance_m - 0.15)
        sigmas.append(m.distance_sigma_m)
    rms_err = math.sqrt(sum(e * e for e in errors) / len(errors))
    mean_sigma = sum(sigmas) / len(sigmas)
    assert rms_err < 0.002  # better than 2 mm on 15 cm at ~0.55 m
    assert max(abs(e) for e in errors) < 4 * mean_sigma
    assert 0.3 < rms_err / mean_sigma < 3.0  # the reported sigma has the right magnitude


# ---- depth ------------------------------------------------------------------------------------


def test_depth_from_known_size_matches_pinhole() -> None:
    cam = Camera(800.0, 800.0, 320.0, 240.0, 0.0, 0.0, 640, 480)
    # a 0.30 m wide object at 2.0 m spans 800 * 0.3 / 2 = 120 px
    est = depth_from_size(cam, size_m=0.30, extent_px=120.0, extent_sigma_px=2.0)
    assert abs(est.depth_m - 2.0) < 1e-9
    assert abs(est.sigma_m - 2.0 * 2.0 / 120.0) < 1e-6  # dZ = Z * ds / s
    assert est.level == "relative_3d"  # nominal size is not a measurement
    measured = depth_from_size(cam, size_m=0.30, extent_px=120.0, size_measured=True)
    assert measured.level == "metric_3d"
    uncal = depth_from_size(cam, size_m=0.3, extent_px=120.0, size_measured=True, calibrated=False)
    assert uncal.level == "relative_3d"


def test_depth_from_known_size_against_projected_object() -> None:
    pose = Pose((0.0, 0.0, 0.0), (0.0, 0.0, 1.7))
    (ua, _), _ = TRUE.project(pose, (-0.1, 0.0, 0.0))
    (ub, _), _ = TRUE.project(pose, (0.1, 0.0, 0.0))
    est = depth_from_size(TRUE, size_m=0.2, extent_px=ub - ua)
    assert abs(est.depth_m - 1.7) / 1.7 < 0.01  # near the centre, distortion is small


def test_ground_plane_depth() -> None:
    cam = Camera(800.0, 800.0, 320.0, 240.0, 0.0, 0.0, 640, 480)
    h, pitch = 1.5, 20.0
    # optical axis hits the ground at h / sin(pitch) along the axis
    est = depth_from_ground(cam, pixel=(320.0, 240.0), camera_height_m=h, pitch_deg=pitch)
    assert abs(est.depth_m - h / math.sin(math.radians(pitch))) < 1e-9
    assert abs(est.extra["ground_distance_m"] - h / math.tan(math.radians(pitch))) < 1e-9
    # a ground point at a known position projects to a pixel that gives it back
    th = math.radians(pitch)
    gx, gfwd = 0.4, 3.0  # metres right and forward on the ground
    # level frame (x right, y down, z forward) -> camera frame (pitched down by theta)
    yl, zl = h, gfwd
    xc, yc, zc = gx, yl * math.cos(th) - zl * math.sin(th), yl * math.sin(th) + zl * math.cos(th)
    u, v = cam.to_pixel(xc / zc, yc / zc)
    g = depth_from_ground(cam, pixel=(u, v), camera_height_m=h, pitch_deg=pitch, pixel_sigma=0)
    assert abs(g.extra["forward_m"] - gfwd) < 1e-9
    assert abs(g.extra["ground_distance_m"] - math.hypot(gx, gfwd)) < 1e-9
    with pytest.raises(SpatialComputeError):
        depth_from_ground(cam, pixel=(320.0, 0.0), camera_height_m=h, pitch_deg=5.0)
    noisy = depth_from_ground(
        cam, pixel=(u, v), camera_height_m=h, pitch_deg=pitch, height_sigma_m=0.05, pixel_sigma=0
    )
    assert abs(noisy.sigma_m - zc * 0.05 / h) < 1e-6  # Z is proportional to h


# ---- anchors ----------------------------------------------------------------------------------


def migration_sql() -> str:
    d = Path(__file__).resolve().parents[1] / "src" / "vector" / "persistence" / "migrations"
    (up,) = sorted(d.glob("*_spatial.up.sql"))
    return up.read_text(encoding="utf-8")


class SqliteStore:
    """The two context managers AnchorStore needs, over a plain SQLite connection with the
    spatial migration applied (the application passes its Database, which has the same API)."""

    def __init__(self) -> None:
        self.conn = sqlite3.connect(":memory:", isolation_level=None)
        self.conn.executescript(migration_sql())

    @contextlib.contextmanager
    def transaction(self) -> Iterator[Any]:
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield SimpleNamespace(conn=self.conn)
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        self.conn.execute("COMMIT")

    read = transaction


def test_anchor_store_roundtrip_and_projection() -> None:
    st = AnchorStore(SqliteStore())
    p = st.create(
        new_anchor(name="cup", kind="point", frame="target:desk", position=(0.1, 0.05, 0))
    )
    pl = st.create(
        new_anchor(
            name="mat",
            kind="plane",
            frame="target:desk",
            position=(0.1, 0.06, 0.0),
            normal=(0, 0, -2),
            extent_m=0.05,
        )
    )
    st.create(new_anchor(name="other", kind="point", frame="target:wall", position=(0, 0, 0)))
    assert [a.name for a in st.list(frame="target:desk")] == ["cup", "mat"]
    got = st.get(pl.id)
    assert got is not None and got.normal == (0.0, 0.0, -1.0) and got.extent_m == 0.05
    pose = Pose((0.3, -0.2, 0.1), (-0.1, -0.05, 0.6))
    proj = project_anchor(TRUE, pose, p)
    (u, v), z = TRUE.project(pose, (0.1, 0.05, 0.0))
    assert proj["pixel"] == [u, v] and proj["depth_m"] == z and proj["in_image"]
    pp = project_anchor(TRUE, pose, pl)
    assert pp["drawable"] and pp["facing_camera"] and len(pp["corners"]) == 4
    corners = plane_corners(pl)
    for c in corners:  # square of side 2 * extent in the plane through the origin
        assert abs(c[2]) < 1e-12
        assert abs(math.hypot(c[0] - 0.1, c[1] - 0.06) - 0.05 * math.sqrt(2)) < 1e-12
    behind = project_anchor(
        TRUE, pose, new_anchor(name="b", kind="point", frame="target:desk", position=(0, 0, -5))
    )
    assert behind["pixel"] is None and not behind["drawable"]
    assert st.delete(p.id) and not st.delete(p.id)
    assert [a.name for a in st.list(frame="target:desk")] == ["mat"]


def test_anchor_validation() -> None:
    with pytest.raises(SpatialComputeError):
        new_anchor(name="x", kind="plane", frame="target:a", position=(0, 0, 0))
    with pytest.raises(SpatialComputeError):
        new_anchor(name="x", kind="point", frame="bad frame", position=(0, 0, 0))
    with pytest.raises(SpatialComputeError):
        new_anchor(name="x", kind="point", frame="target:a", position=(math.inf, 0, 0))


# ---- tools ------------------------------------------------------------------------------------


def _run(tool: Any, args: dict[str, Any], ctx: ToolContext | None = None) -> Any:
    a = tool.input_model.model_validate(args)
    return asyncio.run(tool.handler(a, ctx or ToolContext()))


def test_tools_definitions_and_capabilities() -> None:
    tools = {t.definition.id: t for t in spatial_tools(None)}
    caps = {c.name: c for c in CAPABILITY_SPECS}
    assert set(caps) == {"spatial.compute", "spatial.anchor_write"}
    for t in tools.values():
        d = t.definition
        assert d.input_schema == t.input_model.model_json_schema()
        (cap,) = d.required_capabilities
        assert d.risk >= int(caps[cap].min_risk)
        assert t.input_model.model_config.get("extra") == "forbid"
    assert tools["spatial.anchor_create"].definition.side_effect == "local_write"
    assert tools["spatial.anchor_create"].definition.risk == 1
    assert tools["spatial.calibrate"].definition.risk == 0
    assert tools["spatial.anchor_list"].health(ToolContext())[0] == "unavailable"
    assert tools["spatial.measure"].health(ToolContext())[0] == "available"


def test_tool_pipeline_calibrate_measure_anchor() -> None:
    st = AnchorStore(SqliteStore())
    tools = {t.definition.id: t for t in spatial_tools(st)}
    cols, rows, sq = BOARD
    board = {"cols": cols, "rows": rows, "square_m": sq}
    cal = _run(
        tools["spatial.calibrate"],
        {"board": board, "width": 640, "height": 480, "views": views(0.3)},
    )
    cam = {
        k: cal.data["camera"][k] for k in ("fx", "fy", "cx", "cy", "k1", "k2", "width", "height")
    }
    assert abs(cam["fx"] - TRUE.fx) / TRUE.fx < 0.02
    obj = board_points(*BOARD)
    truth = POSES[2]
    board_px = project_points(TRUE, truth, obj)
    pa, _ = TRUE.project(truth, obj[0])
    pb, _ = TRUE.project(truth, obj[cols - 1])  # the first row: (cols - 1) squares long
    out = _run(
        tools["spatial.measure"],
        {"camera": cam, "board": board, "board_pixels": board_px, "pixels": [pa, pb]},
    )
    assert abs(out.data["distance_m"] - (cols - 1) * sq) < 0.003
    assert out.data["level"] == "metric_3d"
    pose = out.data["pose"]["pose"]
    made = _run(
        tools["spatial.anchor_create"],
        {
            "name": "corner",
            "frame": "target:board",
            "pixel": pb,
            "camera": cam,
            "pose": {"rvec": pose["rvec"], "tvec": pose["tvec"]},
        },
    )
    assert math.dist(made.data["position"][:2], obj[cols - 1][:2]) < 0.002
    proj = _run(
        tools["spatial.anchor_project"],
        {"camera": cam, "frame": "target:board", "board": board, "board_pixels": board_px},
    )
    (item,) = proj.data["anchors"]
    assert math.dist(item["pixel"], pb) < 0.5
    listed = _run(tools["spatial.anchor_list"], {"frame": "target:board"})
    assert [a["name"] for a in listed.data["items"]] == ["corner"]
    with pytest.raises(ToolError):
        _run(tools["spatial.depth"], {"camera": cam, "mode": "ground", "pixel": [320, 240]})
    d = _run(
        tools["spatial.depth"],
        {"camera": cam, "mode": "size", "size_m": 0.2, "extent_px": 82.0},
    )
    assert abs(d.data["depth_m"] - cam["fx"] * 0.2 / 82.0) < 1e-9
    with pytest.raises(ValueError):  # wrong corner count is refused by the schema
        tools["spatial.calibrate"].input_model.model_validate(
            {"board": board, "width": 640, "height": 480, "views": [[(0, 0)] * 3] * 2}
        )


def test_uncalibrated_measure_is_not_metric() -> None:
    tools = {t.definition.id: t for t in spatial_tools(None)}
    obj = board_points(*BOARD)
    board = {"cols": BOARD[0], "rows": BOARD[1], "square_m": BOARD[2]}
    cam = {"fx": 800, "fy": 800, "cx": 320, "cy": 240, "calibrated": False}
    ideal = Camera(800, 800, 320, 240)
    px = project_points(ideal, POSES[0], obj)
    out = _run(
        tools["spatial.measure"],
        {"camera": cam, "board": board, "board_pixels": px, "pixels": [px[0]]},
    )
    assert out.data["level"] == "relative_3d"


# ---- REST (runs once the integrator has wired the router and renumbered the migration) -------


def _integrated() -> bool:
    try:
        from vector.persistence.migrator import discover

        names = [m.name for m in discover()]
    except Exception:
        return False
    from vector.api import app as app_module

    return "spatial" in names and "spatial_routes" in vars(app_module)


@pytest.mark.skipif(not _integrated(), reason="spatial router/migration not wired into the app yet")
def test_rest_calibrate_and_anchor_flow(client: Any, auth: dict[str, str]) -> None:
    cols, rows, sq = BOARD
    board = {"cols": cols, "rows": rows, "square_m": sq}
    r = client.post(
        "/api/v1/spatial/calibrate",
        json={"board": board, "width": 640, "height": 480, "views": views(0.3)},
        headers=auth,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["execution"]["status"] == "completed", body
    data = body["output"]["data"]
    assert abs(data["camera"]["fx"] - TRUE.fx) / TRUE.fx < 0.02
    r = client.post(
        "/api/v1/spatial/anchors",
        json={"name": "mug", "frame": "target:desk", "position": [0.1, 0.0, 0.0]},
        headers=auth,
    )
    assert r.status_code == 200, r.text
    created = r.json()
    assert created["execution"]["status"] == "completed", created
    aid = created["output"]["data"]["id"]
    r = client.get("/api/v1/spatial/anchors?frame=target:desk", headers=auth)
    assert [a["id"] for a in r.json()["items"]] == [aid]
    assert client.delete(f"/api/v1/spatial/anchors/{aid}", headers=auth).status_code == 200
    assert client.get("/api/v1/spatial/anchors", headers=auth).json()["items"] == []
