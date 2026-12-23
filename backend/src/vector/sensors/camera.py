"""Cameras: intrinsics, Brown-Conrady lens distortion, field of view, depth of field, image noise
(EMVA 1288 linear model) and calibration from views of a flat target (Zhang 2000)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray

from vector.kernel.budget import check

type Arr = NDArray[np.float64]


@dataclass(frozen=True)
class Camera:
    width: int
    height: int
    fx: float
    fy: float
    cx: float
    cy: float
    #: k1, k2, p1, p2, k3 (the order used by OpenCV)
    dist: tuple[float, ...] = (0.0, 0.0, 0.0, 0.0, 0.0)

    @property
    def k(self) -> Arr:
        return np.array([[self.fx, 0, self.cx], [0, self.fy, self.cy], [0, 0, 1.0]])


def from_lens(
    width: int, height: int, focal_mm: float, pixel_um: float, dist: tuple[float, ...] = ()
) -> Camera:
    f = focal_mm * 1000 / pixel_um
    d = (*dist, 0.0, 0.0, 0.0, 0.0, 0.0)[:5]
    return Camera(
        width, height, f, f, (width - 1) / 2, (height - 1) / 2, (d[0], d[1], d[2], d[3], d[4])
    )


def distort(xy: Arr, dist: tuple[float, ...] | Arr) -> Arr:
    """Ideal normalised image points (x/z, y/z) to where the lens puts them."""
    k1, k2, p1, p2, k3 = dist
    x, y = xy[..., 0], xy[..., 1]
    r2 = x * x + y * y
    g = 1 + r2 * (k1 + r2 * (k2 + r2 * k3))
    return np.stack(
        [
            x * g + 2 * p1 * x * y + p2 * (r2 + 2 * x * x),
            y * g + p1 * (r2 + 2 * y * y) + 2 * p2 * x * y,
        ],
        -1,
    )


def monotonic_radius(dist: tuple[float, ...]) -> float:
    """Largest ideal radius up to which the radial model still grows; beyond it the model folds
    back and has no meaning."""
    k1, k2, _, _, k3 = dist
    roots = np.roots([7 * k3, 5 * k2, 3 * k1, 1.0])
    real = [float(r.real) for r in roots if abs(r.imag) < 1e-9 and r.real > 0]
    return math.sqrt(min(real)) if real else math.inf


def undistort(uv: Arr, dist: tuple[float, ...], steps: int = 30) -> tuple[Arr, Arr]:
    """Inverse of ``distort`` by Newton steps; returns the points and which ones converged."""
    p = np.array(uv, float)
    limit = monotonic_radius(dist)
    for _ in range(steps):
        e = distort(p, dist) - uv
        h = 1e-6
        jx = (distort(p + np.array([h, 0]), dist) - distort(p - [h, 0], dist)) / (2 * h)
        jy = (distort(p + np.array([0, h]), dist) - distort(p - [0, h], dist)) / (2 * h)
        det = jx[..., 0] * jy[..., 1] - jx[..., 1] * jy[..., 0]
        det = np.where(np.abs(det) < 1e-9, 1e-9, det)
        step = np.stack(
            [
                (jy[..., 1] * e[..., 0] - jy[..., 0] * e[..., 1]) / det,
                (jx[..., 0] * e[..., 1] - jx[..., 1] * e[..., 0]) / det,
            ],
            -1,
        )
        size = np.linalg.norm(step, axis=-1, keepdims=True)
        p = p - step * np.minimum(1, 0.5 / np.maximum(size, 1e-12))
    ok = (np.linalg.norm(distort(p, dist) - uv, axis=-1) < 1e-7) & (
        np.linalg.norm(p, axis=-1) <= limit * (1 + 1e-9)
    )
    return p, ok


def project(cam: Camera, points: Arr) -> tuple[Arr, NDArray[np.bool_]]:
    """Pixels of points in camera axes (x right, y down, z ahead) and whether each is in view."""
    z = points[..., 2]
    ahead = z > 1e-9
    xy = points[..., :2] / np.where(ahead, z, 1.0)[..., None]
    uv = distort(xy, cam.dist) * [cam.fx, cam.fy] + [cam.cx, cam.cy]
    inside = (uv[..., 0] >= -0.5) & (uv[..., 0] <= cam.width - 0.5) & (uv[..., 1] >= -0.5)
    inside &= uv[..., 1] <= cam.height - 0.5
    return uv, ahead & inside & (np.linalg.norm(xy, axis=-1) <= monotonic_radius(cam.dist))


def rays(cam: Camera, uv: Arr) -> tuple[Arr, Arr]:
    """Unit rays through pixels, and which pixels the lens model can explain."""
    xy, ok = undistort((uv - [cam.cx, cam.cy]) / [cam.fx, cam.fy], cam.dist)
    d = np.concatenate([xy, np.ones((*xy.shape[:-1], 1))], -1)
    return d / np.linalg.norm(d, axis=-1, keepdims=True), ok


def field_of_view(cam: Camera) -> dict[str, float | None]:
    """Full angles in degrees between opposite image edges and corners, lens distortion included."""
    w, h = cam.width - 0.5, cam.height - 0.5
    pairs = {
        "horizontal": ((-0.5, cam.cy), (w, cam.cy)),
        "vertical": ((cam.cx, -0.5), (cam.cx, h)),
        "diagonal": ((-0.5, -0.5), (w, h)),
    }
    out: dict[str, float | None] = {}
    for name, ends in pairs.items():
        r, ok = rays(cam, np.array(ends))
        out[name] = (
            math.degrees(math.acos(float(np.clip(r[0] @ r[1], -1, 1)))) if ok.all() else None
        )
    return out


def depth_of_field(
    focal_mm: float, f_number: float, blur_um: float, distance_m: float
) -> dict[str, float | None]:
    """Thin lens: hyperfocal distance and the range that stays sharper than ``blur_um``."""
    f = focal_mm / 1000
    hyper = f * f / (f_number * blur_um * 1e-6) + f
    near = distance_m * (hyper - f) / (hyper + distance_m - 2 * f)
    far = distance_m * (hyper - f) / (hyper - distance_m) if distance_m < hyper else None
    return {"hyperfocal_m": hyper, "near_m": near, "far_m": far}


def snr(electrons: Arr | float, read_e: float, dark_e: float = 0.0, step_e: float = 0.0) -> Arr:
    """Signal to noise ratio: shot noise, dark current, read noise and quantisation (EMVA 1288)."""
    s = np.asarray(electrons, float)
    out: Arr = s / np.sqrt(s + dark_e + read_e**2 + step_e**2 / 12)
    return out


def exposure(
    cam_pixel_um: float,
    f_number: float,
    lux: float,
    time_s: float,
    qe: float,
    reflectance: float = 0.5,
    transmission: float = 0.9,
) -> float:
    """Electrons per pixel for a diffuse scene: image illuminance E = πLT/(4N²), L = ρE₀/π, and
    683 lm/W at 555 nm (photopic peak: a lower bound for a wide-band sensor in real light)."""
    image_lux = lux * reflectance * transmission / (4 * f_number**2)
    joule = image_lux / 683.0 * (cam_pixel_um * 1e-6) ** 2 * time_s
    return joule / (6.62607015e-34 * 299792458 / 555e-9) * qe


# ---- calibration


def rodrigues(v: Arr) -> Arr:
    a = float(np.linalg.norm(v))
    if a < 1e-12:
        return np.eye(3)
    x, y, z = v / a
    k = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
    out: Arr = np.eye(3) + math.sin(a) * k + (1 - math.cos(a)) * k @ k
    return out


def _vector(r: Arr) -> Arr:
    u, _, vt = np.linalg.svd(r)
    r = u @ np.diag([1, 1, np.linalg.det(u @ vt)]) @ vt
    a = math.acos(float(np.clip((np.trace(r) - 1) / 2, -1, 1)))
    w = np.array([r[2, 1] - r[1, 2], r[0, 2] - r[2, 0], r[1, 0] - r[0, 1]])
    if a < 1e-9:
        return np.zeros(3)
    if math.pi - a < 1e-5:  # half a turn: the axis is the eigenvector of 1
        vals, vecs = np.linalg.eigh((r + r.T) / 2)
        axis: Arr = vecs[:, int(np.argmax(vals))] * a
        return axis
    out: Arr = w * a / (2 * math.sin(a))
    return out


def _homography(xy: Arr, uv: Arr) -> Arr:
    def norm(p: Arr) -> tuple[Arr, Arr]:
        c, s = p.mean(0), math.sqrt(2) / np.linalg.norm(p - p.mean(0), axis=1).mean()
        t = np.array([[s, 0, -s * c[0]], [0, s, -s * c[1]], [0, 0, 1.0]])
        return (p - c) * s, t

    a, ta = norm(xy)
    b, tb = norm(uv)
    x, y = a.T
    u, v = b.T
    z, o = np.zeros_like(x), np.ones_like(x)
    m = np.vstack(
        [
            np.stack([x, y, o, z, z, z, -u * x, -u * y, -u], 1),
            np.stack([z, z, z, x, y, o, -v * x, -v * y, -v], 1),
        ]
    )
    h = np.linalg.svd(m)[2][-1].reshape(3, 3)
    out: Arr = np.linalg.solve(tb, h @ ta)
    out = out / out[2, 2]
    return np.asarray(out, float)


def calibrate(
    target: Arr, views: list[Arr], width: int, height: int, terms: int = 2, tangential: bool = True
) -> dict[str, Any]:
    """Zhang's method: homographies, closed form, then least squares on the pixel errors.
    ``target`` (n, 2) in metres, each view (n, 2) in pixels in the same order. ``terms`` radial
    coefficients (0 to 3). Gives intrinsics, distortion, their standard deviations and residuals."""
    from scipy.optimize import least_squares

    if len(views) < 3:
        raise ValueError("calibration needs at least three views of the target")
    hs = [_homography(target, v) for v in views]

    def row(h: Arr, i: int, j: int) -> Arr:
        a, b = h[:, i], h[:, j]
        return np.array(
            [
                a[0] * b[0],
                a[0] * b[1] + a[1] * b[0],
                a[1] * b[1],
                a[2] * b[0] + a[0] * b[2],
                a[2] * b[1] + a[1] * b[2],
                a[2] * b[2],
            ]
        )

    scale = np.diag([2 / width, 2 / width, 1.0]) @ np.array(
        [[1, 0, -width / 2], [0, 1, -height / 2], [0, 0, 1.0]]
    )
    v = np.vstack(
        [r for h in hs for g in [scale @ h] for r in (row(g, 0, 1), row(g, 0, 0) - row(g, 1, 1))]
    )
    # zero skew and a centred principal point make the start well posed for few or mild tilts
    q = np.linalg.lstsq(v[:, [0, 2]], -v[:, 5], rcond=None)[0]
    if np.all(q > 1e-9):
        f0 = np.sqrt(1 / q) * width / 2
    else:
        f0 = np.array([1.2 * max(width, height)] * 2)
    k0 = np.array([[f0[0], 0, width / 2], [0, f0[1], height / 2], [0, 0, 1.0]])
    poses = []
    for h in hs:
        a = np.linalg.solve(k0, h)
        s = 2 / (np.linalg.norm(a[:, 0]) + np.linalg.norm(a[:, 1]))
        if a[2, 2] * s < 0:
            s = -s
        r1, r2, t = a[:, 0] * s, a[:, 1] * s, a[:, 2] * s
        poses.append(np.concatenate([_vector(np.stack([r1, r2, np.cross(r1, r2)], 1)), t]))
    free = [0, 1, 4][:terms] + ([2, 3] if tangential else [])
    pts = np.column_stack([target, np.zeros(len(target))])
    seen = np.array(views)

    def split(x: Arr) -> tuple[Arr, Arr, Arr]:
        d = np.zeros(5)
        d[free] = x[4 : 4 + len(free)]
        return x[:4], d, x[4 + len(free) :].reshape(-1, 6)

    def image(x: Arr) -> Arr:
        check()
        k, d, ps = split(x)
        out = []
        for p in ps:
            c = pts @ rodrigues(p[:3]).T + p[3:]
            out.append(distort(c[:, :2] / c[:, 2:], d) * k[:2] + k[2:])
        return np.array(out)

    x0 = np.concatenate([f0, [width / 2, height / 2], np.zeros(len(free)), *poses])
    n = len(x0)
    sparse = np.zeros((seen.size, n), bool)
    sparse[:, : 4 + len(free)] = True
    per = 2 * len(target)
    for i in range(len(views)):
        at = 4 + len(free) + 6 * i
        sparse[i * per : (i + 1) * per, at : at + 6] = True
    fit = least_squares(
        lambda x: (image(x) - seen).ravel(),
        x0,
        x_scale="jac",
        method="trf",
        jac_sparsity=sparse,
        max_nfev=200,
    )
    k, d, ps = split(fit.x)
    e = fit.fun.reshape(len(views), -1, 2)
    j = fit.jac.toarray() if hasattr(fit.jac, "toarray") else np.asarray(fit.jac)
    dof = max(1, seen.size - n)
    cov = np.linalg.pinv(j.T @ j) * float(fit.fun @ fit.fun) / dof
    sd = np.sqrt(np.maximum(np.diag(cov), 0))
    sdd = np.zeros(5)
    sdd[free] = sd[4 : 4 + len(free)]
    return {
        "camera": Camera(
            width,
            height,
            float(k[0]),
            float(k[1]),
            float(k[2]),
            float(k[3]),
            tuple(float(a) for a in d),
        ),
        "sd": {
            "fx": float(sd[0]),
            "fy": float(sd[1]),
            "cx": float(sd[2]),
            "cy": float(sd[3]),
            "dist": sdd.tolist(),
        },
        "rms_px": float(np.sqrt(np.mean(np.sum(e * e, -1)))),
        "view_rms_px": np.sqrt(np.mean(np.sum(e * e, -1), 1)).tolist(),
        "poses": ps.tolist(),
        "converged": bool(fit.success),
    }


def target_views(
    cam: Camera, cols: int, rows: int, square_m: float, count: int, noise_px: float, seed: int = 0
) -> tuple[Arr, list[Arr]]:
    """Simulated corner positions of a flat target held at different tilts in front of a camera."""
    rng = np.random.default_rng(seed)
    gx, gy = np.meshgrid(np.arange(cols), np.arange(rows))
    xy = (np.stack([gx, gy], -1).reshape(-1, 2) - [(cols - 1) / 2, (rows - 1) / 2]) * square_m
    pts = np.column_stack([xy, np.zeros(len(xy))])
    size = max(cols - 1, rows - 1) * square_m
    views: list[Arr] = []
    for _ in range(count * 400):
        tilt = rng.uniform(-0.7, 0.7, 3) * [1, 1, 0.5]
        z = size * rng.uniform(0.9, 2.2) * cam.fx / cam.width
        at = np.array(
            [
                rng.uniform(-0.35, 0.35) * z * cam.width / cam.fx,
                rng.uniform(-0.35, 0.35) * z * cam.height / cam.fy,
                z,
            ]
        )
        uv, ok = project(cam, pts @ rodrigues(tilt).T + at)
        if ok.all():
            views.append(uv + rng.normal(0, noise_px, uv.shape) if noise_px else uv)
            if len(views) == count:
                return xy, views
    raise ValueError("the target does not fit into the image; use a smaller target")
