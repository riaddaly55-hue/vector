"""Camera calibration from a planar target (Zhang, "A flexible new technique for camera
calibration", IEEE TPAMI 22(11), 2000).

Steps, all in pure Python:

1. one homography per view, target plane -> image, by the normalised DLT (Hartley);
2. the intrinsics in closed form from the image of the absolute conic ``B = K^-T K^-1``
   (two constraints per view, plus a zero-skew constraint so two views already suffice);
3. each view's pose from ``K^-1 H`` (orthonormalised to the nearest rotation);
4. two radial distortion coefficients by linear least squares (Zhang, section 3.3);
5. Levenberg–Marquardt over fx, fy, cx, cy, k1, k2 and every view's pose, minimising the
   reprojection error. The reprojection RMS, per-view RMS and one-sigma parameter
   uncertainties from ``s^2 (J^T J)^-1`` are reported.

The target is a checkerboard's inner-corner grid (``cols`` x ``rows`` corners, square size in
metres) or any planar point set with Z = 0.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from vector.spatial import linalg as la
from vector.spatial.camera import Camera, Point2, Pose, SpatialComputeError, project_points
from vector.spatial.optimize import Block, BlockFn, levenberg_marquardt

MIN_POINTS = 6
MIN_VIEWS = 2


def board_points(cols: int, rows: int, square_m: float) -> list[tuple[float, float, float]]:
    """Inner-corner coordinates of a checkerboard on Z = 0, row by row (x along a row)."""
    if cols < 2 or rows < 2 or not (0.0 < square_m < 10.0):
        raise SpatialComputeError("a board needs at least 2x2 inner corners and a positive square")
    return [(i * square_m, j * square_m, 0.0) for j in range(rows) for i in range(cols)]


def _normaliser(pts: Sequence[Point2]) -> la.Mat:
    n = len(pts)
    mx = sum(p[0] for p in pts) / n
    my = sum(p[1] for p in pts) / n
    d = sum(math.hypot(p[0] - mx, p[1] - my) for p in pts) / n
    if d <= 1e-15:
        raise SpatialComputeError("points are coincident")
    s = math.sqrt(2.0) / d
    return [[s, 0.0, -s * mx], [0.0, s, -s * my], [0.0, 0.0, 1.0]]


def _apply_h(h: la.Mat, p: Sequence[float]) -> Point2:
    x = h[0][0] * p[0] + h[0][1] * p[1] + h[0][2]
    y = h[1][0] * p[0] + h[1][1] * p[1] + h[1][2]
    w = h[2][0] * p[0] + h[2][1] * p[1] + h[2][2]
    return x / w, y / w


def homography(src: Sequence[Point2], dst: Sequence[Point2]) -> la.Mat:
    """``H`` with ``dst ~ H src`` (normalised DLT, ``H[2][2] = 1`` when possible)."""
    if len(src) != len(dst) or len(src) < 4:
        raise SpatialComputeError("a homography needs at least 4 point pairs")
    ts, td = _normaliser(src), _normaliser(dst)
    rows: la.Mat = []
    for p, q in zip(src, dst, strict=True):
        x, y = _apply_h(ts, p)
        u, v = _apply_h(td, q)
        rows.append([x, y, 1.0, 0.0, 0.0, 0.0, -u * x, -u * y, -u])
        rows.append([0.0, 0.0, 0.0, x, y, 1.0, -v * x, -v * y, -v])
    h = la.null_vector(rows)
    hn = [h[0:3], h[3:6], h[6:9]]
    out = la.matmul(la.matmul(la.inverse(td), hn), ts)
    s = out[2][2] if abs(out[2][2]) > 1e-12 else la.norm([x for r in out for x in r])
    return [[x / s for x in r] for r in out]


def _v(h: la.Mat, i: int, j: int) -> list[float]:
    hi = [h[0][i], h[1][i], h[2][i]]
    hj = [h[0][j], h[1][j], h[2][j]]
    return [
        hi[0] * hj[0],
        hi[0] * hj[1] + hi[1] * hj[0],
        hi[1] * hj[1],
        hi[2] * hj[0] + hi[0] * hj[2],
        hi[2] * hj[1] + hi[1] * hj[2],
        hi[2] * hj[2],
    ]


def intrinsics_from_homographies(hs: Sequence[la.Mat], width: int, height: int) -> la.Mat:
    """Closed-form K (zero skew). The homographies are first expressed in a normalised image
    frame (centre at the image centre, unit ~ half the image size) for conditioning, and K is
    mapped back to pixels."""
    a = 2.0 / (width + height)
    nrm = [[a, 0.0, -a * width / 2.0], [0.0, a, -a * height / 2.0], [0.0, 0.0, 1.0]]
    rows: la.Mat = []
    for h in hs:
        hn = la.matmul(nrm, h)
        s = la.norm([x for r in hn for x in r])
        hn = [[x / s for x in r] for r in hn]
        v12 = _v(hn, 0, 1)
        v11, v22 = _v(hn, 0, 0), _v(hn, 1, 1)
        rows.append(v12)
        rows.append([x - y for x, y in zip(v11, v22, strict=True)])
    rows.append([0.0, 1.0, 0.0, 0.0, 0.0, 0.0])  # zero skew: B12 = 0
    b = la.null_vector(rows)
    b11, b12, b22, b13, b23, b33 = b
    if b11 < 0:
        b11, b12, b22, b13, b23, b33 = (-x for x in b)
    den = b11 * b22 - b12 * b12
    if b11 <= 0 or den <= 0:
        raise SpatialComputeError(
            "the views do not constrain the intrinsics (tilt the target more between views)"
        )
    v0 = (b12 * b13 - b11 * b23) / den
    lam = b33 - (b13 * b13 + v0 * (b12 * b13 - b11 * b23)) / b11
    if lam / b11 <= 0 or lam * b11 / den <= 0:
        raise SpatialComputeError(
            "degenerate views: the closed-form intrinsics are not real (vary the target tilt)"
        )
    alpha = math.sqrt(lam / b11)
    beta = math.sqrt(lam * b11 / den)
    u0 = -b13 * alpha * alpha / lam  # gamma = 0
    kn = [[alpha, 0.0, u0], [0.0, beta, v0], [0.0, 0.0, 1.0]]
    return la.matmul(la.inverse(nrm), kn)


def pose_from_homography(k: la.Mat, h: la.Mat) -> Pose:
    """Target pose from ``H ~ K [r1 r2 t]``; the target is put in front of the camera."""
    m = la.matmul(la.inverse(k), h)
    c1 = [m[0][0], m[1][0], m[2][0]]
    c2 = [m[0][1], m[1][1], m[2][1]]
    c3 = [m[0][2], m[1][2], m[2][2]]
    lam = 2.0 / (la.norm(c1) + la.norm(c2))
    if c3[2] * lam < 0:
        lam = -lam
    r1 = [x * lam for x in c1]
    r2 = [x * lam for x in c2]
    r3 = la.cross(r1, r2)
    t = [x * lam for x in c3]
    r = la.nearest_rotation([[r1[i], r2[i], r3[i]] for i in range(3)])
    return Pose.from_matrix(r, t)


def _initial_distortion(
    k: la.Mat,
    poses: Sequence[Pose],
    objects: Sequence[Sequence[tuple[float, float, float]]],
    images: Sequence[Sequence[Point2]],
) -> tuple[float, float]:
    cam = Camera(k[0][0], k[1][1], k[0][2], k[1][2])
    a11 = a12 = a22 = b1 = b2 = 0.0
    for pose, obj, img in zip(poses, objects, images, strict=True):
        for p, (uo, vo) in zip(obj, img, strict=True):
            xc = pose.apply(p)
            if xc[2] <= 0:
                continue
            x, y = xc[0] / xc[2], xc[1] / xc[2]
            u, v = cam.to_pixel(x, y)
            r2 = x * x + y * y
            for d, res in ((u - cam.cx, uo - u), (v - cam.cy, vo - v)):
                c1, c2 = d * r2, d * r2 * r2
                a11 += c1 * c1
                a12 += c1 * c2
                a22 += c2 * c2
                b1 += c1 * res
                b2 += c2 * res
    try:
        k1, k2 = la.solve([[a11, a12], [a12, a22]], [b1, b2])
    except la.LinAlgError:
        return 0.0, 0.0
    if not (math.isfinite(k1) and math.isfinite(k2)) or abs(k1) > 5 or abs(k2) > 50:
        return 0.0, 0.0
    return k1, k2


@dataclass(frozen=True)
class Calibration:
    camera: Camera
    poses: list[Pose]
    rms_px: float
    per_view_rms_px: list[float]
    sigma: dict[str, float]  # one-sigma uncertainty of fx, fy, cx, cy, k1, k2
    initial: Camera  # closed-form estimate before refinement
    iterations: int
    converged: bool
    points: int

    def as_dict(self) -> dict[str, object]:
        return {
            "camera": self.camera.as_dict(),
            "sigma": self.sigma,
            "rms_px": self.rms_px,
            "per_view_rms_px": self.per_view_rms_px,
            "poses": [p.as_dict() for p in self.poses],
            "closed_form": self.initial.as_dict(),
            "iterations": self.iterations,
            "converged": self.converged,
            "views": len(self.poses),
            "points": self.points,
            "method": "Zhang 2000: normalised DLT homographies, closed-form intrinsics (zero "
            "skew), linear radial distortion, Levenberg-Marquardt refinement",
        }


def calibrate(
    objects: Sequence[Sequence[tuple[float, float, float]]],
    images: Sequence[Sequence[Point2]],
    width: int,
    height: int,
    *,
    max_iterations: int = 100,
) -> Calibration:
    """Calibrate from several views of a planar target (object Z must be 0)."""
    if len(objects) != len(images) or len(images) < MIN_VIEWS:
        raise SpatialComputeError(f"calibration needs at least {MIN_VIEWS} views")
    if width <= 0 or height <= 0:
        raise SpatialComputeError("image size must be positive")
    for obj, img in zip(objects, images, strict=True):
        if len(obj) != len(img) or len(img) < MIN_POINTS:
            raise SpatialComputeError(f"each view needs at least {MIN_POINTS} matched points")
        if any(abs(p[2]) > 1e-12 for p in obj):
            raise SpatialComputeError("object points must lie on the plane Z = 0")
        if not all(math.isfinite(c) for q in img for c in q):
            raise SpatialComputeError("image points must be finite")
    hs = [
        homography([(p[0], p[1]) for p in obj], list(img))
        for obj, img in zip(objects, images, strict=True)
    ]
    k = intrinsics_from_homographies(hs, width, height)
    poses = [pose_from_homography(k, h) for h in hs]
    k1, k2 = _initial_distortion(k, poses, objects, images)
    initial = Camera(k[0][0], k[1][1], k[0][2], k[1][2], 0.0, 0.0, width, height)

    p0: list[float] = [k[0][0], k[1][1], k[0][2], k[1][2], k1, k2]
    blocks: list[Block] = []
    for vi, (obj, img) in enumerate(zip(objects, images, strict=True)):
        p0.extend(poses[vi].params)
        base = 6 + 6 * vi
        blocks.append(Block((0, 1, 2, 3, 4, 5, *range(base, base + 6)), _block(obj, img)))
    res = levenberg_marquardt(p0, blocks, max_iterations=max_iterations)
    cam = Camera.from_params(res.params[:6], width, height)
    poses = [Pose.from_params(res.params[6 + 6 * i : 12 + 6 * i]) for i in range(len(objects))]
    per_view: list[float] = []
    off = 0
    for img in images:
        n = 2 * len(img)
        seg = res.residuals[off : off + n]
        off += n
        per_view.append(math.sqrt(sum(x * x for x in seg) / len(img)))
    total_pts = sum(len(i) for i in images)
    try:
        cov = res.covariance()
        sig = {
            name: math.sqrt(max(cov[i][i], 0.0))
            for i, name in enumerate(("fx", "fy", "cx", "cy", "k1", "k2"))
        }
    except la.LinAlgError:
        sig = {name: math.inf for name in ("fx", "fy", "cx", "cy", "k1", "k2")}
    return Calibration(
        camera=cam,
        poses=poses,
        rms_px=math.sqrt(res.cost / total_pts),
        per_view_rms_px=per_view,
        sigma=sig,
        initial=initial,
        iterations=res.iterations,
        converged=res.converged,
        points=total_pts,
    )


def _block(obj: Sequence[tuple[float, float, float]], img: Sequence[Point2]) -> BlockFn:
    def fn(q: list[float]) -> list[float]:
        cam = Camera.from_params(q[:6])
        proj = project_points(cam, Pose.from_params(q[6:12]), obj)
        out: list[float] = []
        for (u, v), (uo, vo) in zip(proj, img, strict=True):
            out.append(u - uo)
            out.append(v - vo)
        return out

    return fn
