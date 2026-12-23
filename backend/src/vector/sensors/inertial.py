"""Inertial and magnetic sensors: noise simulation, Allan deviation, calibration and attitude."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from numpy.typing import NDArray

from vector.kernel.budget import check

type Arr = NDArray[np.float64]
G0 = 9.80665


def noise(
    n: int,
    rate_hz: float,
    white: float,
    bias: float = 0.0,
    walk: float = 0.0,
    tau_s: float = 300.0,
    seed: int = 0,
    axes: int = 1,
) -> Arr:
    """Sensor error with white noise density ``white`` (unit/√Hz), a bias that wanders with
    standard deviation ``bias`` and correlation time ``tau_s`` (first-order Gauss-Markov), and a
    random walk ``walk`` (unit·√Hz, IEEE 952: K = density of the rate of change)."""
    from scipy.signal import lfilter

    rng = np.random.default_rng(seed)
    out = rng.normal(0, white * math.sqrt(rate_hz), (n, axes))
    if bias > 0:
        a = math.exp(-1 / (rate_hz * tau_s))
        start = rng.normal(0, bias, axes)
        kick = rng.normal(0, bias * math.sqrt(1 - a * a), (n, axes))
        kick[0] = start
        out += lfilter([1.0], [1.0, -a], kick, axis=0)
    if walk > 0:
        out += np.cumsum(rng.normal(0, walk / math.sqrt(rate_hz), (n, axes)), 0)
    return out


def allan(x: Arr, rate_hz: float, points: int = 40) -> dict[str, Arr]:
    """Overlapping Allan deviation of a rate signal, with the relative 1σ error of each point."""
    x = np.asarray(x, float).ravel()
    if len(x) < 30:
        raise ValueError("an Allan deviation needs at least 30 samples")
    theta = np.concatenate([[0.0], np.cumsum(x - x.mean())]) / rate_hz
    top = (len(x) - 1) // 2
    ms = np.unique(np.round(np.geomspace(1, max(1, top // 4), points)).astype(int))
    tau = ms / rate_hz
    dev = [
        math.sqrt(np.mean((theta[2 * m :] - 2 * theta[m:-m] + theta[: -2 * m]) ** 2) / 2) / t
        for m, t in zip(ms, tau, strict=True)
    ]
    return {"tau_s": tau, "dev": np.array(dev), "error": 1 / np.sqrt(2 * (len(x) / ms - 1))}


def read_allan(tau: Arr, dev: Arr, error: Arr | None = None) -> dict[str, float]:
    """White noise N, bias instability B and random walk K by non-negative least squares on the
    variance σ² = N²/τ + (2 ln2/π)·B² + K²τ/3 (IEEE 952)."""
    from scipy.optimize import nnls

    m = np.stack([1 / tau, np.full_like(tau, 2 * math.log(2) / math.pi), tau / 3], 1)
    w = 1 / dev**2 / (2 * (np.full_like(tau, 0.05) if error is None else error))
    scale = np.linalg.norm(m * w[:, None], axis=0)
    c = nnls(m * w[:, None] / scale, dev**2 * w)[0] / scale
    return {k: float(math.sqrt(v)) for k, v in zip(("white", "bias", "walk"), c, strict=True)}


# ---- calibration


def calibrate_accelerometer(still: Arr, g: float = G0) -> dict[str, Any]:
    """Offset, scale and axis misalignment from still readings in many orientations, no turntable
    (Frosio 2009, Tedaldi 2014): the calibrated length must be g. ``still`` (n, 3), n ≥ 9."""
    from scipy.optimize import least_squares

    still = np.asarray(still, float)
    if len(still) < 9:
        raise ValueError("nine or more still orientations are needed")
    if 0.5 < float(np.median(np.linalg.norm(still, axis=1))) < 2:
        raise ValueError("these look like readings in g: multiply them by 9.80665 for m/s²")
    spread = np.linalg.svd(still - still.mean(0), compute_uv=False)
    if spread[-1] < 0.15 * max(spread[0], g * math.sqrt(len(still)) / 2):
        raise ValueError("the orientations do not cover all directions; turn the sensor over")

    def full(p: Arr) -> tuple[Arr, Arr]:
        return np.array([[p[3], p[6], p[7]], [0, p[4], p[8]], [0, 0, p[5]]]), p[:3]

    def err(p: Arr) -> Arr:
        check()
        m, b = full(p)
        out: Arr = np.linalg.norm((still - b) @ m.T, axis=1) - g
        return out

    fit = least_squares(
        err, np.array([0, 0, 0, 1, 1, 1, 0, 0, 0.0]), x_scale=[g / 10] * 3 + [0.1] * 6
    )
    m, b = full(fit.x)
    before = np.linalg.norm(still, axis=1) - g
    spare = len(still) - 9  # readings beyond the nine unknowns
    sd = None
    if spare > 0:
        cov = np.linalg.pinv(fit.jac.T @ fit.jac) * float(np.sum(fit.fun**2)) / spare
        sd = np.sqrt(np.diag(cov))[:3]
    return {
        "spare": spare,
        "offset_sd": sd,
        "matrix": m,
        "offset": b,
        "rms_before": float(np.sqrt(np.mean(before**2))),
        "rms_after": float(np.sqrt(np.mean(fit.fun**2))),
    }


def calibrate_magnetometer(raw: Arr, field: float = 1.0) -> dict[str, Any]:
    """Hard and soft iron: least-squares ellipsoid through the readings, mapped to a sphere of
    radius ``field``. The rotation common to all axes cannot be seen this way."""
    raw = np.asarray(raw, float)
    if len(raw) < 12:
        raise ValueError("at least 12 readings in different directions are needed")
    c0, s = raw.mean(0), float(np.std(raw))
    x, y, z = ((raw - c0) / s).T
    m = np.stack([x * x, y * y, z * z, 2 * x * y, 2 * x * z, 2 * y * z, 2 * x, 2 * y, 2 * z], 1)
    sv = np.linalg.svd(m, compute_uv=False)
    if sv[-1] < 1e-3 * sv[0]:
        raise ValueError("the readings do not cover the sphere; turn the sensor about every axis")
    p = np.linalg.lstsq(m, np.ones(len(x)), rcond=None)[0]
    a = np.array([[p[0], p[3], p[4]], [p[3], p[1], p[5]], [p[4], p[5], p[2]]])
    c = -np.linalg.solve(a, p[6:9])
    a = a / (1 + c @ a @ c)
    w, v = np.linalg.eigh(a)
    if w.min() <= 0:
        raise ValueError("the readings do not lie on an ellipsoid")
    half: Arr = v @ np.diag(np.sqrt(w)) @ v.T * field / s
    centre = c * s + c0
    fixed = (raw - centre) @ half.T
    return {
        "matrix": half,
        "offset": centre,
        "rms_after": float(np.sqrt(np.mean((np.linalg.norm(fixed, axis=1) - field) ** 2))),
        "rms_before": float(np.sqrt(np.mean((np.linalg.norm(raw, axis=1) - field) ** 2))),
    }


# ---- attitude


def qmul(a: Arr, b: Arr) -> Arr:
    w, x, y, z = np.moveaxis(a, -1, 0)
    s, t, u, v = np.moveaxis(b, -1, 0)
    return np.stack(
        [
            w * s - x * t - y * u - z * v,
            w * t + x * s + y * v - z * u,
            w * u - x * v + y * s + z * t,
            w * v + x * u - y * t + z * s,
        ],
        -1,
    )


def qexp(v: Arr) -> Arr:
    a = np.linalg.norm(v, axis=-1, keepdims=True)
    k = np.where(a > 1e-9, np.sin(a / 2) / np.maximum(a, 1e-12), 0.5)
    return np.concatenate([np.cos(a / 2), v * k], -1)


def matrix(q: Arr) -> Arr:
    """Body to world."""
    w, x, y, z = np.moveaxis(q, -1, 0)
    return np.stack(
        [
            np.stack([1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)], -1),
            np.stack([2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)], -1),
            np.stack([2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)], -1),
        ],
        -2,
    )


def angle_between(a: Arr, b: Arr) -> Arr:
    """Degrees between two attitudes."""
    d = np.abs(np.sum(a * b, -1))
    out: Arr = np.degrees(2 * np.arccos(np.clip(d, 0, 1)))
    return out


def _skew(v: Arr) -> Arr:
    return np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])


#: magnetic field in world axes (x north, y west, z up), unit length, 60° dip
FIELD = np.array([math.cos(math.radians(60)), 0.0, -math.sin(math.radians(60))])


def attitude_filter(
    gyro: Arr,
    acc: Arr,
    mag: Arr | None,
    rate_hz: float,
    *,
    gyro_white: float,
    gyro_walk: float,
    acc_sd: float,
    mag_sd: float,
    move_sd: float = 0.0,
    move_tau_s: float = 0.3,
    bias_sd: float = 0.009,
    q0: Arr | None = None,
) -> dict[str, Arr]:
    """Multiplicative extended Kalman filter (Markley 2003): attitude and gyro bias. The error is
    a small body rotation. Accelerations of the carrier look like tilt: ``move_sd`` (m/s²) with
    correlation time ``move_tau_s`` is counted as slow noise (white noise of the same density at
    low frequency), and readings whose length is not g weigh less."""
    n, dt = len(gyro), 1 / rate_hz
    q = triad(acc[0], None if mag is None else mag[0]) if q0 is None else np.array(q0, float)
    b = np.zeros(3)
    p = np.diag([0.05] * 2 + [0.3 if mag is None else 0.05] + [bias_sd] * 3) ** 2
    qs, bs, sds = np.zeros((n, 4)), np.zeros((n, 3)), np.zeros((n, 3))
    up = np.array([0, 0, 1.0])
    noise_q = np.diag([gyro_white**2 * dt] * 3 + [gyro_walk**2 * dt] * 3)
    eye = np.eye(6)
    still = (acc_sd**2 + move_sd**2 * max(1.0, 2 * move_tau_s * rate_hz)) / G0**2
    for i in range(n):
        if i % 256 == 0:
            check()
        w = gyro[i] - b
        q = qmul(q, qexp(w * dt))
        q /= np.linalg.norm(q)
        f = np.eye(6)
        f[:3, :3] = matrix(qexp(-w * dt))
        f[:3, 3:] = -np.eye(3) * dt
        p = f @ p @ f.T + noise_q
        r = matrix(q).T
        size = float(np.linalg.norm(acc[i]))
        v = r @ up
        hm = np.zeros((3 if mag is None else 4, 6))
        hm[:3, :3] = _skew(v)
        z = list(acc[i] / G0 - v)
        var = [still + (size / G0 - 1) ** 2] * 3
        if mag is not None:
            # one number, the turn about the vertical: a field error cannot tilt the horizon much
            u = r @ FIELD
            flat = float(np.sum(np.cross(u, v) ** 2))
            z.append(float(np.cross(u, mag[i]) @ v) / flat)
            hm[3, :3] = ((u @ v) * u - (u @ u) * v) / flat
            var.append(mag_sd**2 / flat)
        s = hm @ p @ hm.T + np.diag(var)
        k = np.linalg.solve(s, hm @ p).T
        x = k @ np.array(z)
        ikh = eye - k @ hm
        p = ikh @ p @ ikh.T + (k * var) @ k.T
        q = qmul(q, qexp(x[:3]))
        q /= np.linalg.norm(q)
        b = b + x[3:]
        qs[i], bs[i], sds[i] = q, b, np.sqrt(np.diag(p)[:3])
    return {"q": qs, "bias": bs, "sd": sds}


def triad(acc: Arr, mag: Arr | None) -> Arr:
    """Attitude from one reading of gravity and, if given, the magnetic field."""
    up = acc / np.linalg.norm(acc)
    lead = np.array([1.0, 0, 0]) if mag is None else mag
    if np.linalg.norm(np.cross(up, lead)) < 1e-6:
        lead = np.array([0, 1.0, 0])
    west = np.cross(up, lead)
    west /= np.linalg.norm(west)
    r = np.stack([np.cross(west, up), west, up])  # world axes seen in the body, as rows
    return to_quaternion(r)


def to_quaternion(r: Arr) -> Arr:
    k = (
        np.array(
            [
                [r[0, 0] - r[1, 1] - r[2, 2], 0, 0, 0],
                [r[0, 1] + r[1, 0], r[1, 1] - r[0, 0] - r[2, 2], 0, 0],
                [r[0, 2] + r[2, 0], r[1, 2] + r[2, 1], r[2, 2] - r[0, 0] - r[1, 1], 0],
                [r[2, 1] - r[1, 2], r[0, 2] - r[2, 0], r[1, 0] - r[0, 1], np.trace(r)],
            ]
        )
        / 3
    )
    _, v = np.linalg.eigh(k)
    q: Arr = v[[3, 0, 1, 2], -1]
    return q if q[0] >= 0 else -q


def complementary(gyro: Arr, acc: Arr, mag: Arr | None, rate_hz: float, tau_s: float = 2.0) -> Arr:
    """Gyro integration pulled towards gravity (and north) with time constant ``tau_s``."""
    k = 1 / (rate_hz * tau_s)
    q = triad(acc[0], None if mag is None else mag[0])
    out = np.zeros((len(gyro), 4))
    for i in range(len(gyro)):
        if i % 256 == 0:
            check()
        q = qmul(q, qexp(gyro[i] / rate_hz))
        r = matrix(q).T
        v = r @ np.array([0, 0, 1.0])
        e = np.cross(acc[i] / np.linalg.norm(acc[i]), v)
        if mag is not None:
            e = e + v * float(np.cross(mag[i], r @ FIELD) @ v)
        q = qmul(q, qexp(k * e))
        q /= np.linalg.norm(q)
        out[i] = q
    return out


def motion(
    seconds: float, rate_hz: float, swing_deg: float = 35.0, seed: int = 0, push: float = 0.5
) -> dict[str, Arr]:
    """A smooth generic tumbling motion with known attitude and the ideal sensor signals."""
    rng = np.random.default_rng(seed)
    n = int(seconds * rate_hz)
    t = np.arange(n + 1) / rate_hz
    f = rng.uniform(0.05, 0.4, (3, 3))
    ph = rng.uniform(0, 2 * math.pi, (3, 3))
    fade = np.clip(t / 2, 0, 1) ** 2 * (3 - 2 * np.clip(t / 2, 0, 1))
    ang = (
        fade[:, None]
        * np.radians(swing_deg)
        * np.sum(np.sin(2 * math.pi * f[None] * t[:, None, None] + ph[None]), -1)
        / 1.7
    )
    q = np.zeros((n + 1, 4))
    q[:, 0] = 1
    for a, axis in enumerate(np.eye(3)):
        q = qmul(q, qexp(ang[:, a : a + 1] * axis))
    step = qmul(q[:-1] * [1, -1, -1, -1], q[1:])
    step *= np.sign(step[:, :1])
    half = np.linalg.norm(step[:, 1:], axis=1, keepdims=True)
    gyro = 2 * np.arctan2(half, step[:, :1]) * step[:, 1:] / np.maximum(half, 1e-15) * rate_hz
    r = matrix(q[1:])
    fa = rng.uniform(0.2, 0.8, 3)
    lin = push * fade[1:, None] * np.sin(2 * math.pi * fa * t[1:, None] + ph[0])
    acc = np.einsum("nji,nj->ni", r, lin + np.array([0, 0, G0]))
    mag = np.einsum("nji,j->ni", r, FIELD)
    return {"t": t[1:], "q": q[1:], "gyro": gyro, "acc": acc, "mag": mag}
