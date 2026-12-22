"""Six-degree-of-freedom multirotor simulation.

Rigid body (Newton-Euler, quaternion attitude), first-order motors, rotor thrust k_T Ω² and drag
torque k_Q Ω², and a battery with an open-circuit-voltage curve and internal resistance. The
voltage sag under load caps the motor speed (Ω_max = K_v·V). Two controllers:

* ``pid``: cascaded position → velocity → attitude → rate loops (the common flight-stack layout);
* ``lqr``: a 12-state LQR designed on the hover linearisation (Bouabdallah 2007, Beard & McLain
  2012), gains from the continuous algebraic Riccati equation.

Control allocation uses the pseudo-inverse of the mixer matrix, clipped to the available thrust.
A motor failure is injected at ``fail_time``. The controller is told about the
failure (perfect fault detection, labelled as an assumption) and re-allocates over the
remaining rotors by bounded least squares with yaw last. A hexarotor keeps its position with one
motor out; the alternating (PNPNPN) layout then yaws slowly, while PPNNPN holds heading for four
of its six rotors, in line with the controllability analysis of Du, Quan, Yang & Cai (2015).
A quadrotor cannot hold yaw and loses control (Mueller & D'Andrea 2014 show a reduced-attitude
strategy; it is not implemented here).

State estimation: an extended Kalman filter fuses the accelerometer (rotated by the attitude
from the attitude and heading reference, assumed known to 1°) with GPS position at 10 Hz and a
barometer at 25 Hz. The controller can fly on the estimate or on the true state.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np
from numpy.typing import NDArray
from scipy.linalg import solve_continuous_are
from scipy.optimize import lsq_linear

G0 = 9.80665
Arr = NDArray[np.float64]


@dataclass(frozen=True)
class Vehicle:
    mass_kg: float = 1.5
    arm_m: float = 0.25
    rotors: int = 4  # 4 (quad X) or 6 (hex)
    inertia: tuple[float, float, float] = (0.0347, 0.0347, 0.0577)
    k_t: float = 1.5e-5  # N/(rad/s)²
    k_q: float = 2.4e-7  # N·m/(rad/s)²
    motor_tau_s: float = 0.03
    kv_rad_s_per_v: float = 920 * 2 * math.pi / 60  # 920 rpm/V
    drag_coeff: float = 0.25  # linear body drag, N/(m/s)
    cells: int = 4
    capacity_ah: float = 5.0
    r_internal_ohm: float = 0.06  # pack
    esc_efficiency: float = 0.85
    spin: tuple[int, ...] | None = None  # +1/-1 per rotor; default alternating (PNPN...)


@dataclass(frozen=True)
class Scenario:
    duration_s: float = 20.0
    waypoints: list[tuple[float, float, float, float]] = field(
        default_factory=lambda: [(0, 0, 0, 2.0), (4, 2, 0, 2.0), (8, 2, 2, 3.0), (12, 0, 0, 2.0)]
    )  # (time, x, y, z): the target switches at each time
    controller: Literal["pid", "lqr"] = "pid"
    fail_time: float | None = None
    fail_motor: int = 0
    use_estimate: bool = True
    wind_ms: tuple[float, float, float] = (0.0, 0.0, 0.0)
    seed: int = 1
    dt: float = 0.002
    log_hz: float = 50.0
    start_soc: float = 1.0


def _quat_mul(a: Arr, b: Arr) -> Arr:
    w1, x1, y1, z1 = a
    w2, x2, y2, z2 = b
    return np.array(
        [
            w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2,
            w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
            w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
            w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
        ]
    )


def _rot(q: Arr) -> Arr:
    w, x, y, z = q
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
            [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
            [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)],
        ]
    )


def _euler(q: Arr) -> Arr:
    w, x, y, z = q
    roll = math.atan2(2 * (w * x + y * z), 1 - 2 * (x * x + y * y))
    pitch = math.asin(max(-1.0, min(1.0, 2 * (w * y - z * x))))
    yaw = math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))
    return np.array([roll, pitch, yaw])


def mixer(v: Vehicle) -> Arr:
    """Map rotor thrusts f (N) to [T, τx, τy, τz]; X layout, alternating spin."""
    cols = []
    for i in range(v.rotors):
        ang = math.pi / v.rotors + 2 * math.pi * i / v.rotors
        spin = v.spin[i] if v.spin else (1 if i % 2 == 0 else -1)
        x, y = v.arm_m * math.cos(ang), v.arm_m * math.sin(ang)
        cols.append([1.0, y, -x, spin * v.k_q / v.k_t])
    return np.array(cols).T


def battery_ocv(soc: float, cells: int) -> float:
    """Open-circuit voltage of a Li-ion/LiPo pack: a smooth fit of a typical discharge curve."""
    s = max(0.0, min(1.0, soc))
    per_cell = 3.3 + 0.6 * s + 0.3 * s**4 - 0.25 * math.exp(-20 * s)
    return cells * per_cell


def lqr_gain(v: Vehicle) -> Arr:
    """12-state hover LQR: x = [p, v, (roll, pitch, yaw), (p, q, r)], u = [δT, τx, τy, τz]."""
    jx, jy, jz = v.inertia
    a = np.zeros((12, 12))
    a[0:3, 3:6] = np.eye(3)
    a[3, 7] = G0  # ẍ = g·pitch
    a[4, 6] = -G0  # ÿ = -g·roll
    a[6:9, 9:12] = np.eye(3)
    b = np.zeros((12, 4))
    b[5, 0] = 1 / v.mass_kg
    b[9, 1], b[10, 2], b[11, 3] = 1 / jx, 1 / jy, 1 / jz
    q = np.diag([6, 6, 10, 3, 3, 4, 8, 8, 4, 0.5, 0.5, 0.3])
    r = np.diag([0.08, 40, 40, 20])
    p = solve_continuous_are(a, b, q, r)
    return np.asarray(np.linalg.solve(r, b.T @ p))


@dataclass
class _Ekf:
    """Position/velocity EKF with accelerometer input and GPS/baro updates."""

    x: Arr
    p: Arr
    q_acc: float = 0.35**2
    r_gps: float = 0.5**2
    r_baro: float = 0.15**2

    def predict(self, acc_world: Arr, dt: float) -> None:
        f = np.eye(6)
        f[0:3, 3:6] = dt * np.eye(3)
        self.x = f @ self.x + np.concatenate([0.5 * dt * dt * acc_world, dt * acc_world])
        g = np.vstack([0.5 * dt * dt * np.eye(3), dt * np.eye(3)])
        self.p = f @ self.p @ f.T + g @ g.T * self.q_acc

    def update(self, z: Arr, h: Arr, r: float) -> None:
        s = h @ self.p @ h.T + r * np.eye(len(z))
        k = self.p @ h.T @ np.linalg.inv(s)
        self.x = self.x + k @ (z - h @ self.x)
        self.p = (np.eye(6) - k @ h) @ self.p


def simulate(v: Vehicle | None = None, sc: Scenario | None = None) -> dict[str, Any]:
    v = v or Vehicle()
    sc = sc or Scenario()
    if v.rotors not in (4, 6):
        raise ValueError("rotors must be 4 or 6")
    if not 0 < sc.duration_s <= 120:
        raise ValueError("duration must be in (0, 120] s")
    rng = np.random.default_rng(sc.seed)
    jvec = np.array(v.inertia)
    mix = mixer(v)
    k_lqr = lqr_gain(v) if sc.controller == "lqr" else None
    n = v.rotors
    # state
    pos = np.array([sc.waypoints[0][1], sc.waypoints[0][2], 0.0])
    vel = np.zeros(3)
    q = np.array([1.0, 0, 0, 0])
    w = np.zeros(3)
    omega = np.zeros(n)
    soc = sc.start_soc
    ekf = _Ekf(np.concatenate([pos, vel]), np.eye(6) * 0.1)
    # PID integrators
    i_pos = np.zeros(3)
    alive = np.ones(n, dtype=bool)
    log: dict[str, list[Any]] = {
        k: []
        for k in (
            "t",
            "pos",
            "vel",
            "euler",
            "target",
            "est",
            "thrust",
            "omega",
            "voltage",
            "current",
            "soc",
            "power",
        )
    }
    steps = int(sc.duration_s / sc.dt)
    log_every = max(1, int(1 / (sc.log_hz * sc.dt)))
    hover_f = v.mass_kg * G0 / n
    energy_j = 0.0
    crashed_at: float | None = None
    f_hold: Arr | None = None  # the last allocation after a failure
    v_bus = battery_ocv(soc, v.cells)
    current = 0.0
    for step in range(steps):
        t = step * sc.dt
        target = np.array(
            next((wp[1:] for wp in reversed(sc.waypoints) if t >= wp[0]), sc.waypoints[0][1:])
        )
        if sc.fail_time is not None and t >= sc.fail_time and alive[sc.fail_motor]:
            alive[sc.fail_motor] = False
        # ---- sensing
        rot = _rot(q)
        if step % 5 == 0:  # 100 Hz IMU-driven EKF prediction
            acc_true = rot @ np.array(
                [0, 0, (v.k_t * omega**2 * alive).sum()]
            ) / v.mass_kg - v.drag_coeff / v.mass_kg * (vel - np.array(sc.wind_ms))
            acc_meas = acc_true + rng.normal(0, 0.3, 3)
            ekf.predict(acc_meas - np.array([0.0, 0.0, G0]), sc.dt * 5)
        if step % 50 == 0:
            ekf.update(
                pos + rng.normal(0, 0.5, 3), np.hstack([np.eye(3), np.zeros((3, 3))]), ekf.r_gps
            )
        if step % 20 == 10:
            ekf.update(
                np.array([pos[2] + rng.normal(0, 0.15)]),
                np.array([[0, 0, 1, 0, 0, 0.0]]),
                ekf.r_baro,
            )
        p_c, v_c = (ekf.x[0:3], ekf.x[3:6]) if sc.use_estimate else (pos, vel)
        eul = _euler(q)
        # ---- control → u = [T, τx, τy, τz]
        if k_lqr is not None:
            err = np.concatenate([p_c - target, v_c, eul, w])
            err[8] = math.atan2(math.sin(err[8]), math.cos(err[8]))
            du = -k_lqr @ err
            u = np.array([v.mass_kg * G0 + du[0], du[1], du[2], du[3]])
            u[0] /= max(0.5, math.cos(eul[0]) * math.cos(eul[1]))
        else:
            e = target - p_c
            i_pos = np.clip(i_pos + e * sc.dt, -2, 2)
            v_des = np.clip(1.2 * e, -3, 3)
            a_des = 3.0 * (v_des - v_c) + 0.4 * i_pos
            a_des[2] += G0
            thrust = v.mass_kg * float(np.linalg.norm(a_des))
            zb = a_des / max(np.linalg.norm(a_des), 1e-6)
            xc = np.array([math.cos(0.0), math.sin(0.0), 0])
            yb = np.cross(zb, xc)
            yb /= max(np.linalg.norm(yb), 1e-6)
            xb = np.cross(yb, zb)
            r_des = np.column_stack([xb, yb, zb])
            e_r_m = 0.5 * (r_des.T @ rot - rot.T @ r_des)
            e_r = np.array([e_r_m[2, 1], e_r_m[0, 2], e_r_m[1, 0]])
            tau = jvec * (-np.array([60.0, 60.0, 20.0]) * e_r - np.array([14.0, 14.0, 7.0]) * w)
            u = np.concatenate([[thrust * max(0.0, float(zb @ rot[:, 2]))], tau])
        # ---- allocation over healthy rotors, clipped to available thrust
        f_max = v.k_t * (v.kv_rad_s_per_v * v_bus) ** 2
        cols = mix[:, alive]
        if cols.shape[1] < n:
            # after a failure: bounded weighted least squares, yaw last (a quad cannot
            # balance yaw at all with three rotors)
            wts = np.diag([1.0, 1.0, 1.0, 0.0 if n == 4 else 0.05])
            if f_hold is None or step % 4 == 0:  # 125 Hz: well above the motor bandwidth
                f_hold = lsq_linear(wts @ cols, wts @ u, bounds=(0.0, f_max)).x
            f_alive = f_hold
        else:
            f_alive = np.linalg.pinv(cols) @ u
        f_cmd = np.zeros(n)
        f_cmd[alive] = np.clip(f_alive, 0, f_max)
        omega_cmd = np.sqrt(f_cmd / v.k_t)
        # ---- dynamics (semi-implicit Euler at dt; motor lag exact)
        omega = omega_cmd + (omega - omega_cmd) * math.exp(-sc.dt / v.motor_tau_s)
        omega[~alive] = 0.0
        f = v.k_t * omega**2
        tq = mix @ f
        tz = tq[3]
        body_t = np.array([tq[1], tq[2], tz])
        acc = (
            (rot @ np.array([0, 0, tq[0]])) / v.mass_kg
            - np.array([0, 0, G0])
            - v.drag_coeff / v.mass_kg * (vel - np.array(sc.wind_ms))
        )
        wdot = (body_t - np.cross(w, jvec * w)) / jvec
        vel = vel + acc * sc.dt
        pos = pos + vel * sc.dt
        if pos[2] < 0:
            if t > 1.0 and vel[2] < -2 and crashed_at is None:
                crashed_at = t
            pos[2], vel[2] = 0.0, max(vel[2], 0.0)
        w = w + wdot * sc.dt
        dq = np.concatenate([[0.0], w])
        q = q + 0.5 * _quat_mul(q, dq) * sc.dt
        q /= np.linalg.norm(q)
        # ---- battery: mechanical power k_q Ω³ per rotor through the ESC
        p_mech = float((v.k_q * omega**3).sum())
        ocv = battery_ocv(soc, v.cells)
        p_elec = p_mech / v.esc_efficiency
        disc = ocv * ocv - 4 * v.r_internal_ohm * p_elec
        current = (ocv - math.sqrt(max(disc, 0.0))) / (2 * v.r_internal_ohm)
        v_bus = ocv - current * v.r_internal_ohm
        soc -= current * sc.dt / (v.capacity_ah * 3600)
        energy_j += p_elec * sc.dt
        if step % log_every == 0:
            log["t"].append(round(t, 4))
            log["pos"].append([round(float(x), 4) for x in pos])
            log["vel"].append([round(float(x), 4) for x in vel])
            log["euler"].append([round(math.degrees(float(x)), 3) for x in _euler(q)])
            log["target"].append([float(x) for x in target])
            log["est"].append([round(float(x), 4) for x in ekf.x[0:3]])
            log["thrust"].append([round(float(x), 3) for x in f])
            log["omega"].append([round(float(x), 1) for x in omega])
            log["voltage"].append(round(v_bus, 3))
            log["current"].append(round(current, 3))
            log["soc"].append(round(soc, 5))
            log["power"].append(round(p_elec, 2))
        if crashed_at is not None:
            break  # impact is not modelled: the run ends at ground contact
    pos_arr = np.array(log["pos"])
    est_arr = np.array(log["est"])
    tgt_arr = np.array(log["target"])
    t_arr = np.array(log["t"])
    settle = t_arr > (sc.waypoints[-1][0] + 4)
    return {
        "log": log,
        "summary": {
            "controller": sc.controller,
            "rotors": n,
            "hover_thrust_per_rotor_n": hover_f,
            "final_error_m": float(np.linalg.norm(pos_arr[-1] - tgt_arr[-1])),
            "settled_rms_m": float(
                np.sqrt(((pos_arr[settle] - tgt_arr[settle]) ** 2).sum(1).mean())
            )
            if settle.any()
            else None,
            "ekf_rms_m": float(np.sqrt(((est_arr - pos_arr) ** 2).sum(1).mean())),
            "gps_sigma_m": 0.5,
            "energy_wh": energy_j / 3600,
            "min_voltage_v": float(min(log["voltage"])),
            "open_circuit_start_v": battery_ocv(sc.start_soc, v.cells),
            "max_tilt_deg": float(np.abs(np.array(log["euler"])[:, :2]).max()),
            "crashed_at_s": crashed_at,
            "motor_failed": sc.fail_time is not None,
            "assumptions": [
                "perfect fault detection at the failure instant",
                "attitude from the attitude and heading reference is known to the EKF",
                "linear body drag; no ground effect; rigid rotors",
                "impact is not modelled: a run ends when the vehicle hits the ground",
            ],
        },
    }


def hover_state(v: Vehicle) -> dict[str, float]:
    """Steady hover: rotor speed, electrical power and current (momentum-free rotor model)."""
    f = v.mass_kg * G0 / v.rotors
    om = math.sqrt(f / v.k_t)
    p = v.rotors * v.k_q * om**3 / v.esc_efficiency
    ocv = battery_ocv(1.0, v.cells)
    i = (ocv - math.sqrt(ocv * ocv - 4 * v.r_internal_ohm * p)) / (2 * v.r_internal_ohm)
    return {
        "thrust_per_rotor_n": f,
        "omega_rad_s": om,
        "power_w": p,
        "current_a": i,
        "voltage_v": ocv - i * v.r_internal_ohm,
    }
