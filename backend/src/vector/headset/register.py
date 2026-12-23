"""Placing drawings over the real world: transforms, display calibration, tracking and errors.

Axes: the world has z up. The head looks along its x axis, y to the left, z up. The display uses
the camera convention: x right, y down, z ahead."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from numpy.typing import NDArray

from vector.kernel.budget import check
from vector.sensors.camera import rodrigues
from vector.sensors.inertial import G0, _skew, matrix, motion, qexp, qmul

type Arr = NDArray[np.float64]
#: head axes to viewing axes
VIEW = np.array([[0.0, -1, 0], [0, 0, -1], [1, 0, 0]])


def rigid(r: Arr, t: Arr) -> Arr:
    """4×4 transform from a rotation and a place."""
    m = np.eye(4)
    m[:3, :3], m[:3, 3] = r, t
    return m


def view_matrix(fov_deg: tuple[float, float], px: tuple[int, int]) -> Arr:
    """Pixels from viewing axes for a display centred on the line of sight."""
    f = [px[i] / 2 / math.tan(math.radians(fov_deg[i]) / 2) for i in (0, 1)]
    return np.array([[f[0], 0, px[0] / 2], [0, f[1], px[1] / 2], [0, 0, 1.0]])


def to_display(k: Arr, head: Arr, eye: Arr, points: Arr) -> tuple[Arr, Arr]:
    """World points to display pixels for a head pose (4×4) and the eye's place on the head.
    The second value: distance ahead of the eye (negative: behind)."""
    local = (points - head[:3, 3]) @ head[:3, :3] - eye
    v = local @ VIEW.T
    p = v @ k.T
    z = np.where(np.abs(p[:, 2:]) < 1e-9, 1e-9, p[:, 2:])
    return p[:, :2] / z, v[:, 2]


def align(points: Arr, uv: Arr) -> tuple[Arr, Arr]:
    """Single point active alignment (Tuceryan and Navab 2000): the 3×4 matrix that takes points
    in head axes to the pixels at which the wearer saw them. Gives it and the pixel errors."""
    if len(points) < 6:
        raise ValueError("the alignment needs at least 6 points")
    mp, sp = points.mean(0), math.sqrt(3) / max(float(np.std(points)), 1e-12)
    mu, su = uv.mean(0), math.sqrt(2) / max(float(np.std(uv)), 1e-12)
    ph = np.column_stack([(points - mp) * sp, np.ones(len(points))])
    q = (uv - mu) * su
    a = np.zeros((2 * len(points), 12))
    a[0::2, 0:4], a[0::2, 8:12] = ph, -q[:, :1] * ph
    a[1::2, 4:8], a[1::2, 8:12] = ph, -q[:, 1:] * ph
    _, s, vt = np.linalg.svd(a)
    if s[-2] < 1e-6 * s[0]:
        raise ValueError("the points lie in one plane: choose points at different distances")
    norm_p = np.diag([sp, sp, sp, 1.0]) @ rigid(np.eye(3), -mp)
    back = np.array([[1 / su, 0, mu[0]], [0, 1 / su, mu[1]], [0, 0, 1]])
    p = back @ vt[-1].reshape(3, 4) @ norm_p
    p /= np.linalg.norm(p[2, :3]) * np.sign(float(p[2] @ np.append(points.mean(0), 1)))
    return p, apply(p, points) - uv


def apply(p: Arr, points: Arr) -> Arr:
    h = np.column_stack([points, np.ones(len(points))]) @ p.T
    out: Arr = h[:, :2] / h[:, 2:]
    return out


def error_budget(
    *,
    focal_px: float,
    object_m: float,
    image_m: float,
    angle_sd_deg: float,
    place_sd_mm: float,
    eye_sd_mm: float,
    latency_ms: float,
    head_dps: float,
    predicted: float,
    distortion_px: float,
) -> dict[str, Any]:
    """Parts of the misplacement of a drawing, pixels, and their root sum of squares.
    ``predicted``: share of the head's turn during the delay that prediction removes."""
    lag = math.radians(head_dps * latency_ms / 1000 * (1 - predicted))
    parts = {
        "delay": focal_px * lag,
        "head_angle": focal_px * math.radians(angle_sd_deg),
        "head_place": focal_px * place_sd_mm / 1000 / object_m,
        # an eye away from its assumed place sees image and object shift differently
        "eye_place": focal_px * eye_sd_mm / 1000 * abs(1 / object_m - 1 / image_m),
        "distortion_left": distortion_px,
    }
    total = math.sqrt(sum(v * v for v in parts.values()))
    return {
        "parts_px": parts,
        "total_px": total,
        "total_deg": math.degrees(math.atan(total / focal_px)),
        "total_mm": total / focal_px * object_m * 1000,
        "depth_conflict_dioptres": abs(1 / object_m - 1 / image_m),
    }


# ---- head tracking


def marker_pose(
    k: Arr, markers: Arr, uv: Arr, r: Arr, t: Arr, sd_px: float
) -> tuple[Arr, Arr, Arr]:
    """Head pose from markers at known places, starting near (r, t): Gauss-Newton on the pixel
    errors. Error states: a turn in head axes and a shift in world axes. Gives their covariance."""
    h = np.eye(6)
    for _ in range(12):
        local = (markers - t) @ r
        v = local @ VIEW.T
        z = v[:, 2:]
        e = uv - (v @ k.T)[:, :2] / z
        n = len(markers)
        # d(pixel)/d(view)
        g = np.zeros((n, 2, 3))
        g[:, 0, 0], g[:, 1, 1] = k[0, 0] / z[:, 0], k[1, 1] / z[:, 0]
        g[:, 0, 2] = -k[0, 0] * v[:, 0] / z[:, 0] ** 2
        g[:, 1, 2] = -k[1, 1] * v[:, 1] / z[:, 0] ** 2
        gl = g @ VIEW
        cross = np.zeros((n, 3, 3))
        x, y, w = local.T
        cross[:, 0, 1], cross[:, 0, 2] = -w, y
        cross[:, 1, 0], cross[:, 1, 2] = w, -x
        cross[:, 2, 0], cross[:, 2, 1] = -y, x
        j = np.concatenate([gl @ cross, -gl @ r.T], 2).reshape(-1, 6)
        h = j.T @ j
        d = np.linalg.solve(h + 1e-9 * np.eye(6), j.T @ e.ravel())
        r, t = r @ rodrigues(d[:3]), t + d[3:]
        if np.linalg.norm(d) < 1e-9:
            break
    return r, t, np.linalg.inv(h + 1e-9 * np.eye(6)) * sd_px**2


def room_markers(count: int, seed: int) -> Arr:
    """Markers on the wall ahead and beside the wearer, 1.5 to 3 m away."""
    rng = np.random.default_rng(seed)
    a = np.radians(np.linspace(-75, 75, count))
    d = rng.uniform(1.5, 3.0, count)
    return np.column_stack([d * np.cos(a), d * np.sin(a), 1.6 + rng.uniform(-0.8, 0.8, count)])


def head_tracking(
    *,
    seconds: float,
    rate_hz: float,
    camera_hz: float,
    swing_deg: float,
    gyro_noise_dps: float,
    gyro_bias_dps: float,
    pixel_sd: float,
    camera_fov_deg: float,
    camera_px: int,
    markers: int,
    blind_s: tuple[float, float] | None,
    latency_ms: float,
    seed: int = 0,
) -> dict[str, Any]:
    """Simulated head movement followed by gyro alone, by the camera alone and by a Kalman filter
    with both and an accelerometer (error state: turn, gyro bias, place, speed, accelerometer
    bias)."""
    rng = np.random.default_rng(seed)
    m = motion(seconds, rate_hz, swing_deg, seed)
    t, q = m["t"], m["q"]
    n, dt = len(t), 1 / rate_hz
    f = rng.uniform(0.1, 0.5, 3)
    place = np.array([0, 0, 1.6]) + 0.12 * np.sin(2 * math.pi * f * t[:, None])
    place = place - 0.12 * np.sin(2 * math.pi * f * t[0])
    white = math.radians(gyro_noise_dps) * math.sqrt(rate_hz / 2)
    bias = math.radians(gyro_bias_dps) * np.array([1, -0.7, 0.5])
    away = 2 * math.pi * f
    push = -0.12 * away**2 * np.sin(away * t[:, None])
    bias_a, white_a = np.array([0.04, -0.03, 0.05]), 0.02
    acc = np.einsum("nji,nj->ni", matrix(q), push + np.array([0, 0, G0])) + bias_a
    acc = acc + rng.normal(0, white_a, acc.shape)
    gyro = m["gyro"] + bias + rng.normal(0, white, m["gyro"].shape)
    k = view_matrix((camera_fov_deg, camera_fov_deg * 0.75), (camera_px, int(camera_px * 0.75)))
    size = np.array([camera_px, int(camera_px * 0.75)])
    wall = room_markers(markers, seed)
    every = max(1, round(rate_hz / camera_hz))

    fq, only = q[0].copy(), q[0].copy()
    b, x, v, c = np.zeros(3), place[0].copy(), np.zeros(3), np.zeros(3)
    start = [1e-3] * 3 + [math.radians(2)] * 3 + [1e-3] * 3 + [0.4] * 3 + [0.05] * 3
    p = np.diag(start) ** 2
    grow = [(white * dt) ** 2] * 3 + [1e-10 * dt] * 3 + [0.0] * 3 + [(white_a * dt) ** 2] * 3
    noise = np.diag([*grow, *[1e-8 * dt] * 3])
    down = np.array([0, 0, G0])
    est, alone, pos, rate = np.zeros((n, 4)), np.zeros((n, 4)), np.zeros((n, 3)), np.zeros((n, 3))
    sd = np.zeros(n)
    cam_t, cam_a, cam_p, seen_n = [], [], [], []
    for i in range(n):
        if i % 128 == 0:
            check()
        w = gyro[i] - b
        only = qmul(only, qexp(gyro[i] * dt))
        fq = qmul(fq, qexp(w * dt))
        rot, felt = matrix(fq), acc[i] - c
        x = x + v * dt
        v = v + (rot @ felt - down) * dt
        a = np.eye(15)
        a[:3, :3] = matrix(qexp(-w * dt))
        a[:3, 3:6] = -np.eye(3) * dt
        a[6:9, 9:12] = np.eye(3) * dt
        a[9:12, :3], a[9:12, 12:] = -rot @ _skew(felt) * dt, -rot * dt
        p = a @ p @ a.T + noise
        dark = blind_s is not None and blind_s[0] <= t[i] < blind_s[1]
        if i % every == 0 and not dark:
            r = matrix(q[i])
            local = (wall - place[i]) @ r @ VIEW.T
            with np.errstate(divide="ignore", invalid="ignore"):
                uv = (local @ k.T)[:, :2] / local[:, 2:]
            ok = (local[:, 2] > 0.2) & np.all((uv >= 0) & (uv < size), 1)
            seen_n.append(int(ok.sum()))
            if ok.sum() >= 4:
                got = uv[ok] + rng.normal(0, pixel_sd, (int(ok.sum()), 2))
                cr, ct, cov = marker_pose(k, wall[ok], got, matrix(fq), x, pixel_sd)
                dr = matrix(fq).T @ cr
                turn = 0.5 * np.array([(dr - dr.T)[at] for at in ((2, 1), (0, 2), (1, 0))])
                z = np.concatenate([turn, ct - x])
                hm = np.zeros((6, 15))
                hm[:3, :3] = hm[3:, 6:9] = np.eye(3)
                g = np.linalg.solve(hm @ p @ hm.T + cov, hm @ p).T
                d = g @ z
                ikh = np.eye(15) - g @ hm
                p = ikh @ p @ ikh.T + g @ cov @ g.T
                fq = qmul(fq, qexp(d[:3]))
                b, x, v, c = b + d[3:6], x + d[6:9], v + d[9:12], c + d[12:]
                cam_t.append(float(t[i]))
                cam_a.append(_angle(cr, r))
                cam_p.append(float(np.linalg.norm(ct - place[i])) * 1000)
        fq = fq / np.linalg.norm(fq)
        est[i], alone[i], pos[i], rate[i] = fq, only, x, gyro[i] - b
        sd[i] = math.degrees(math.sqrt(float(np.trace(p[:3, :3]))))
    truth = matrix(q)
    er = _angles(matrix(est), truth)
    al = _angles(matrix(alone), truth)
    # what the wearer sees is late: compare the pose shown with the pose at that moment
    late = max(0, round(latency_ms / 1000 * rate_hz))
    shown = est[: n - late]
    ahead = qmul(shown, qexp(rate[: n - late] * latency_ms / 1000))
    raw = _angles(matrix(shown), truth[late:])
    pre = _angles(matrix(ahead), truth[late:])
    from_start = t > 1.0

    def rms(e: Arr) -> float:
        return float(np.sqrt(np.mean(e**2)))

    step = max(1, n // 400)
    return {
        "rms_deg": {
            "gyro_only": rms(al[from_start]),
            "camera_only": rms(np.array(cam_a)) if cam_a else None,
            "fused": rms(er[from_start]),
        },
        "gyro_only_end_deg": float(al[-1]),
        "place_rms_mm": {
            "camera_only": rms(np.array(cam_p)) if cam_p else None,
            "fused": rms(np.linalg.norm(pos - place, axis=1)[from_start]) * 1000,
        },
        "largest_deg": float(np.max(er[from_start])) if from_start.any() else float(np.max(er)),
        "late_deg": {"as_is": rms(raw), "predicted": rms(pre)},
        "markers_seen": float(np.mean(seen_n)) if seen_n else 0.0,
        "camera_fixes": len(cam_t),
        "stated_sd_deg": float(np.mean(sd[from_start])) if from_start.any() else float(np.mean(sd)),
        "t": t[::step],
        "error_deg": {"gyro_only": al[::step], "fused": er[::step]},
        "camera": {"t": np.array(cam_t), "deg": np.array(cam_a)},
        "yaw_pitch_deg": _look(truth)[::step],
        "shown_deg": _look(matrix(est))[::step],
        "markers": wall,
    }


def _angle(a: Arr, b: Arr) -> float:
    return float(_angles(a[None], b[None])[0])


def _angles(a: Arr, b: Arr) -> Arr:
    """Degrees between rotations; from the difference, exact for tiny angles."""
    d = np.linalg.norm(a - b, axis=(-2, -1)) / math.sqrt(8)
    return np.degrees(2 * np.arcsin(np.minimum(d, 1.0)))


def _look(r: Arr) -> Arr:
    """Yaw and pitch of the line of sight."""
    x = r[..., :, 0]
    return np.degrees(
        np.stack([np.arctan2(x[..., 1], x[..., 0]), np.arcsin(np.clip(x[..., 2], -1, 1))], -1)
    )


def overlay_view(
    *, latency_ms: float, predicted: bool, seconds: float, swing_deg: float, k: Arr,
    points: Arr, eye: Arr, seed: int, marked: int | None = None,
) -> dict[str, Any]:  # fmt: skip
    """Where world points stand in the view and where a late display draws them, at 30 pictures a
    second. Errors count over the first ``marked`` points."""
    rate = 240.0
    m = motion(seconds + latency_ms / 1000 + 0.1, rate, swing_deg, seed)
    late = round(latency_ms / 1000 * rate)
    n = int(seconds * 30)
    real: list[Arr] = []
    drawn: list[Arr] = []
    err: list[float] = []
    for j in range(n):
        i = late + j * 8
        q0 = m["q"][i - late]
        if predicted:
            q0 = qmul(q0, qexp(m["gyro"][i - late] * latency_ms / 1000))
        a, za = to_display(k, rigid(matrix(m["q"][i]), np.array([0, 0, 1.6])), eye, points)
        b, _ = to_display(k, rigid(matrix(q0), np.array([0, 0, 1.6])), eye, points)
        front = za > 0.1
        real.append(np.where(front[:, None], a, np.nan))
        drawn.append(np.where(front[:, None], b, np.nan))
        inside = front & np.all((a >= 0) & (a <= 2 * k[:2, 2]), 1)
        inside[marked:] = False
        if inside.any():
            err.extend(np.linalg.norm((a - b)[inside], axis=1))
    e = np.array(err) if err else np.zeros(1)
    return {
        "real": np.array(real),
        "drawn": np.array(drawn),
        "rms_px": float(np.sqrt(np.mean(e**2))),
        "largest_px": float(np.max(e)),
        "rate": 30,
    }
