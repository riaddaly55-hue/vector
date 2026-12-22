"""Error-state extended Kalman filter for attitude, velocity and position.

States: position, velocity, attitude quaternion, gyro bias, accelerometer bias; the covariance is
kept on the 15 error states [δp, δv, δθ, δb_g, δb_a] with the attitude error in the body frame
(Solà 2017, "Quaternion kinematics for the error-state Kalman filter", ch. 5-6).

* Prediction integrates gyro and accelerometer samples.
* Updates: GNSS position and velocity, barometric height, magnetometer direction.

Nothing here sees the true state: attitude, rates and biases are all estimated.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

type Arr = NDArray[np.float64]
G0 = 9.80665
# unit field vector, x = magnetic north, z up; 60° inclination (mid-latitude, declination known)
MAG_WORLD: Arr = np.array([math.cos(math.radians(60)), 0.0, -math.sin(math.radians(60))])


def quat_mul(a: Arr, b: Arr) -> Arr:
    w1, x1, y1, z1 = a.tolist()
    w2, x2, y2, z2 = b.tolist()
    return np.array(
        [
            w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2,
            w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
            w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
            w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
        ]
    )


def rot(q: Arr) -> Arr:
    """Body-to-world rotation matrix."""
    w, x, y, z = q.tolist()
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
            [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
            [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)],
        ]
    )


def euler(q: Arr) -> Arr:
    w, x, y, z = q.tolist()
    roll = math.atan2(2 * (w * x + y * z), 1 - 2 * (x * x + y * y))
    pitch = math.asin(max(-1.0, min(1.0, 2 * (w * y - z * x))))
    yaw = math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))
    return np.array([roll, pitch, yaw])


def skew(v: Arr) -> Arr:
    x, y, z = v.tolist()
    return np.array([[0.0, -z, y], [z, 0.0, -x], [-y, x, 0.0]])


def rotvec_quat(r: Arr) -> Arr:
    """Quaternion of a rotation vector."""
    x, y, z = r.tolist()
    a = math.sqrt(x * x + y * y + z * z)
    k = 0.5 if a < 1e-9 else math.sin(a / 2) / a
    return np.array([math.cos(a / 2), k * x, k * y, k * z])


@dataclass(frozen=True)
class SensorSpec:
    """One-sigma noise per sample (small MEMS and single-frequency GNSS, assumed values)."""

    gyro_noise: float = 0.01  # rad/s, vibration included
    gyro_bias: float = 0.01  # rad/s, turn-on
    gyro_walk: float = 1e-4  # rad/s/sqrt(s)
    accel_noise: float = 0.3  # m/s², vibration included
    accel_bias: float = 0.05  # m/s²
    accel_walk: float = 1e-3
    mag_noise: float = 0.02  # of the unit field
    baro_noise: float = 0.15  # m
    gnss_pos: tuple[float, float, float] = (0.5, 0.5, 0.8)  # m
    gnss_vel: tuple[float, float, float] = (0.05, 0.05, 0.1)  # m/s


class Eskf:
    def __init__(self, p: Arr, q: Arr, spec: SensorSpec) -> None:
        self.p, self.v, self.q = p.copy(), np.zeros(3), q.copy()
        self.bg, self.ba = np.zeros(3), np.zeros(3)
        self.s = spec
        d = [0.5] * 3 + [0.1] * 3 + [math.radians(3)] * 2 + [math.radians(6)]
        d += [spec.gyro_bias] * 3 + [spec.accel_bias] * 3
        self.cov = np.diag(np.array(d) ** 2)
        self.r = rot(self.q)

    def rates(self, gyro: Arr) -> Arr:
        return gyro - self.bg

    def predict(self, gyro: Arr, accel: Arr, dt: float) -> None:
        r, f = self.r, accel - self.ba
        acc = r @ f
        acc[2] -= G0
        phi = np.eye(15)
        phi[0:3, 3:6] = dt * np.eye(3)
        phi[3:6, 6:9] = -dt * r @ skew(f)
        phi[3:6, 12:15] = -dt * r
        th = (gyro - self.bg) * dt
        phi[6:9, 6:9] -= skew(th)
        phi[6:9, 9:12] = -dt * np.eye(3)
        s = self.s
        noise = np.repeat(
            [
                0.0,
                (s.accel_noise * dt) ** 2,
                (s.gyro_noise * dt) ** 2,
                s.gyro_walk**2 * dt,
                s.accel_walk**2 * dt,
            ],
            3,
        )
        self.cov = phi @ self.cov @ phi.T
        self.cov[np.diag_indices(15)] += noise
        self.p = self.p + self.v * dt + 0.5 * acc * dt * dt
        self.v = self.v + acc * dt
        self.q = quat_mul(self.q, rotvec_quat(th))
        self.q /= math.sqrt(float(self.q @ self.q))
        self.r = rot(self.q)

    def _update(self, res: Arr, h: Arr, var: Arr) -> None:
        pht = self.cov @ h.T
        k = np.linalg.solve(h @ pht + np.diag(var), pht.T).T
        dx = k @ res
        j = np.eye(15) - k @ h
        self.cov = j @ self.cov @ j.T + (k * var) @ k.T  # Joseph form: stays positive definite
        self.p += dx[0:3]
        self.v += dx[3:6]
        self.q = quat_mul(self.q, rotvec_quat(dx[6:9]))
        self.q /= math.sqrt(float(self.q @ self.q))
        self.bg += dx[9:12]
        self.ba += dx[12:15]
        self.r = rot(self.q)

    def gnss(self, pos: Arr, vel: Arr) -> None:
        h = np.eye(6, 15)
        var = np.array([*self.s.gnss_pos, *self.s.gnss_vel]) ** 2
        self._update(np.concatenate([pos - self.p, vel - self.v]), h, var)

    def baro(self, height: float) -> None:
        h = np.zeros((1, 15))
        h[0, 2] = 1.0
        self._update(np.array([height - self.p[2]]), h, np.array([self.s.baro_noise**2]))

    def mag(self, field_body: Arr) -> None:
        pred = self.r.T @ MAG_WORLD
        h = np.zeros((3, 15))
        h[:, 6:9] = skew(pred)
        self._update(field_body - pred, h, np.full(3, self.s.mag_noise**2))


class Imu:
    """Simulated sensors: constant turn-on bias plus white noise per sample."""

    def __init__(self, spec: SensorSpec, rng: np.random.Generator) -> None:
        self.s, self.rng = spec, rng
        self.bg = rng.normal(0, spec.gyro_bias, 3)
        self.ba = rng.normal(0, spec.accel_bias, 3)

    def gyro(self, w: Arr) -> Arr:
        return w + self.bg + self.rng.normal(0, self.s.gyro_noise, 3)

    def accel(self, force_body: Arr) -> Arr:
        return force_body + self.ba + self.rng.normal(0, self.s.accel_noise, 3)

    def mag(self, r: Arr) -> Arr:
        return r.T @ MAG_WORLD + self.rng.normal(0, self.s.mag_noise, 3)

    def gnss(self, p: Arr, v: Arr) -> tuple[Arr, Arr]:
        return p + self.rng.normal(0, self.s.gnss_pos), v + self.rng.normal(0, self.s.gnss_vel)

    def baro(self, z: float) -> float:
        return z + float(self.rng.normal(0, self.s.baro_noise))
