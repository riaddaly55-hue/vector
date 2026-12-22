"""Six-degree-of-freedom multirotor simulation, from a small quadrotor to a human-carrying craft.

Rigid body (Newton-Euler, quaternion attitude), first-order motors, rotor thrust k_T Ω² and drag
torque k_Q Ω², and a battery with an open-circuit-voltage curve and internal resistance. Motor
speed is limited by the sagging bus voltage and by the motor current; when the pack cannot give
the power asked for, the rotors slow down.

Both controllers follow the same speed- and acceleration-limited reference:

* ``pid``: cascaded position → velocity → attitude → rate loops (the common flight-stack layout)
  with geometric attitude error (Lee, Leok & McClamroch 2010);
* ``lqr``: a state-feedback gain from the Riccati equation on the hover linearisation with
  integral action on position (Bouabdallah 2007; Beard & McLain 2012). It is arranged as a
  commanded attitude, which is limited to ``MAX_TILT``: inside the limit this is exactly the LQR.

Gains are designed once for a 30 ms motor and carried to other sizes by time scaling: with motor
lag s times longer, every closed-loop time constant is s times longer (gravity does not scale).

Allocation uses the pseudo-inverse of the mixer, and bounded least squares with yaw last when that
would exceed a rotor limit or a motor is out. Fault detection is perfect (an assumption). When the
remaining rotors cannot hold heading, the controller gives heading up and keeps tilt and position
(the idea of Mueller & D'Andrea 2014, for vehicles that still have roll and pitch control). A
quadrotor cannot keep both roll and pitch on three rotors and is lost.

The controller flies on the error-state filter in ``estimator`` (attitude included) or, for
comparison, on the true state.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from functools import lru_cache
from typing import Any, Literal

import numpy as np
from numpy.typing import NDArray
from scipy.linalg import solve_continuous_are
from scipy.optimize import lsq_linear

from vector.flight.estimator import Eskf, Imu, SensorSpec, euler, quat_mul, rot, rotvec_quat

G0 = 9.80665
RHO0 = 1.225
MAX_TILT = math.radians(35)
type Arr = NDArray[np.float64]


@dataclass(frozen=True)
class Vehicle:
    mass_kg: float = 1.5
    arm_m: float = 0.25
    rotors: int = 4
    inertia: tuple[float, float, float] = (0.0347, 0.0347, 0.0577)
    k_t: float = 1.5e-5  # N/(rad/s)²
    k_q: float = 2.4e-7  # N·m/(rad/s)²
    motor_tau_s: float = 0.03
    kv_rad_s_per_v: float = 920 * 2 * math.pi / 60  # 920 rpm/V
    motor_i_max_a: float = 18.0  # per motor; gives a thrust-to-weight ratio of 3.2 here
    drag_coeff: float = 0.25  # linear drag of rotors and frame, N/(m/s)
    cda_m2: float = 0.0  # quadratic body drag area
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
    turbulence_ms: float = 0.0  # one-sigma gust speed per axis
    gust_ms: tuple[float, float, float] = (0.0, 0.0, 0.0)  # one 1-cosine gust
    gust_time: float = 8.0
    gust_length_s: float = 2.0
    seed: int = 1
    dt: float = 0.002
    log_hz: float = 50.0
    start_soc: float = 1.0
    sensors: SensorSpec = field(default_factory=SensorSpec)


# kept for the VTOL model, which shares the rigid-body helpers
_quat_mul, _rot, _euler = quat_mul, rot, euler


def time_scale(v: Vehicle) -> float:
    return max(1.0, v.motor_tau_s / 0.03)


def mixer(v: Vehicle) -> Arr:
    """Map rotor thrusts f (N) to [T, τx, τy, τz]; X layout, alternating spin by default."""
    cols = []
    for i in range(v.rotors):
        ang = math.pi / v.rotors + 2 * math.pi * i / v.rotors
        spin = v.spin[i] if v.spin else (1 if i % 2 == 0 else -1)
        x, y = v.arm_m * math.cos(ang), v.arm_m * math.sin(ang)
        cols.append([1.0, y, -x, spin * v.k_q / v.k_t])
    return np.array(cols, dtype=np.float64).T


def battery_ocv(soc: float, cells: int) -> float:
    """Open-circuit voltage of a Li-ion/LiPo pack: a smooth fit of a typical discharge curve."""
    s = max(0.0, min(1.0, soc))
    per_cell = 3.3 + 0.6 * s + 0.3 * s**4 - 0.25 * math.exp(-20 * s)
    return cells * per_cell


def rotor_thrust_limit(v: Vehicle, bus_v: float) -> float:
    """Largest thrust of one rotor at a bus voltage: speed limit K_v·V, torque limit I_max/K_v."""
    om2_i = v.motor_i_max_a / v.kv_rad_s_per_v / v.k_q
    return v.k_t * min((v.kv_rad_s_per_v * bus_v) ** 2, om2_i)


@lru_cache(maxsize=1)
def _lqr_unit() -> tuple[Arr, Arr, Arr]:
    """Gains for unit mass and inertia at time scale 1: (vertical, lateral, yaw).

    Lateral axis: states [∫p, p, v, θ, ω], ṗ = v, v̇ = g θ, θ̇ = ω, ω̇ = u.
    """

    def care(a: Arr, b: Arr, q: list[float], r: float) -> Arr:
        p = solve_continuous_are(a, b, np.diag(q), np.array([[r]]))
        gain: Arr = np.asarray(b.T @ p / r, dtype=np.float64)[0]
        return gain

    a = np.zeros((3, 3))
    a[0, 1] = a[1, 2] = 1
    vert = care(a, np.array([[0], [0], [1.0]]), [1.5, 10, 4], 0.35)
    a = np.zeros((5, 5))
    a[0, 1] = a[1, 2] = a[3, 4] = 1
    a[2, 3] = G0
    lat = care(a, np.array([[0], [0], [0], [0], [1.0]]), [1.2, 6, 4, 60, 1], 0.04)
    a = np.array([[0, 1.0], [0, 0]])
    yaw = care(a, np.array([[0], [1.0]]), [8, 1], 0.1)
    return vert, lat, yaw


def lqr_gains(s: float) -> tuple[Arr, Arr, Arr]:
    """Unit gains carried to time scale s (states scale as s³, s², s, 1, 1/s; inputs by axis)."""
    vert, lat, yaw = _lqr_unit()
    return (
        vert / np.array([s**3, s**2, s]),
        lat / np.array([s**5, s**4, s**3, s**2, s]),
        yaw / np.array([s**2, s]),
    )


def holds_hover(mix: Arr, alive: Arr, f_max: float, weight: float, heading: bool) -> bool:
    """Can the healthy rotors carry the weight with a small moment left in every direction?"""
    cols = mix[:, alive]
    axes = 3 if heading else 2
    arm = float(np.abs(mix[1:3]).max())
    eps = [0.02 * weight * arm, 0.02 * weight * arm, 0.02 * weight * float(abs(mix[3, 0]))]
    scale = np.array([1.0, 1 / arm, 1 / arm, 1 / float(abs(mix[3, 0]))])[: axes + 1]
    a = cols[: axes + 1] * scale[:, None]
    for ax in range(axes):
        for sign in (1.0, -1.0):
            b = np.zeros(axes + 1)
            b[0], b[ax + 1] = weight, sign * eps[ax]
            sol = lsq_linear(a, b * scale, bounds=(0.0, f_max), tol=1e-12)
            if float(np.abs(sol.fun).max()) > 1e-4 * weight:
                return False
    return True


class _Reference:
    """Waypoint smoothing: a point moves to the target at limited speed and a third-order filter
    with three equal real poles follows it, so position, speed and acceleration are continuous
    and the reference itself never overshoots."""

    def __init__(self, p: Arr, s: float) -> None:
        self.p, self.v, self.a, self.jerk = p.copy(), np.zeros(3), np.zeros(3), np.zeros(3)
        self.point = p.copy()
        self.w = 2.2 / s
        self.v_max = np.array([min(3 * s, 8.0)] * 2 + [min(2 * s, 4.0)])

    def step(self, target: Arr, dt: float) -> None:
        self.point = self.point + np.clip(target - self.point, -self.v_max * dt, self.v_max * dt)
        w = self.w
        self.jerk = w**3 * (self.point - self.p) - 3 * w * w * self.v - 3 * w * self.a
        self.a = self.a + self.jerk * dt
        self.v = self.v + self.a * dt
        self.p = self.p + self.v * dt


class _Turbulence:
    """First-order Gauss-Markov gusts, 100 m length scale: a simple stand-in for Dryden."""

    def __init__(self, sigma: float, mean: Arr, rng: np.random.Generator) -> None:
        self.sigma, self.rng = sigma, rng
        self.tau = 100.0 / max(3.0, float(np.linalg.norm(mean)))
        self.w = rng.normal(0, sigma, 3) if sigma else np.zeros(3)

    def step(self, dt: float) -> Arr:
        if self.sigma:
            k = math.exp(-dt / self.tau)
            self.w = k * self.w + self.rng.normal(0, self.sigma * math.sqrt(1 - k * k), 3)
        return self.w


def _limit_tilt(a: Arr) -> Arr:
    """Limit a desired acceleration (gravity included in z) to the allowed tilt."""
    out = a.copy()
    out[2] = max(out[2], 0.3 * G0)
    lat = math.hypot(out[0], out[1])
    top = out[2] * math.tan(MAX_TILT)
    if lat > top:
        out[:2] *= top / lat
    return out


def _attitude_for(zb: Arr, yaw: float) -> Arr:
    xc = np.array([math.cos(yaw), math.sin(yaw), 0.0])
    yb = np.cross(zb, xc)
    yb /= max(float(np.linalg.norm(yb)), 1e-6)
    return np.column_stack([np.cross(yb, zb), yb, zb])


def _wrap(a: float) -> float:
    return math.atan2(math.sin(a), math.cos(a))


class Stopped(RuntimeError):
    """The caller asked the running simulation to stop."""


def simulate(
    v: Vehicle | None = None,
    sc: Scenario | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    v, sc = v or Vehicle(), sc or Scenario()
    if v.rotors < 4 or v.rotors % 2 or (v.spin and len(v.spin) != v.rotors):
        raise ValueError("an even number of rotors, at least 4, with one spin sign each")
    if not 0 < sc.duration_s <= 300:
        raise ValueError("duration must be in (0, 300] s")
    if sc.fail_time is not None and not 0 <= sc.fail_motor < v.rotors:
        raise ValueError("fail_motor must name one of the rotors")
    n, dt, mass = v.rotors, sc.dt, v.mass_kg
    mg = mass * G0
    if n * rotor_thrust_limit(v, battery_ocv(sc.start_soc, v.cells)) < 1.05 * mg:
        raise ValueError("the rotors cannot lift this mass")
    rng = np.random.default_rng(sc.seed)
    jvec = np.array(v.inertia)
    mix = mixer(v)
    pinv = np.linalg.pinv(mix)
    s = time_scale(v)
    kz, kl, ky = lqr_gains(s)
    k_r, k_w = np.array([60.0, 60.0, 20.0]) / s**2, np.array([14.0, 14.0, 7.0]) / s
    # true state
    pos = np.array([sc.waypoints[0][1], sc.waypoints[0][2], 0.0])
    vel, w = np.zeros(3), np.zeros(3)
    q = np.array([1.0, 0, 0, 0])
    omega = np.zeros(n)
    soc = sc.start_soc
    force_b = np.array([0.0, 0.0, G0])  # specific force at rest on the ground
    # sensors and filter: the first attitude guess is wrong by a few degrees
    imu = Imu(sc.sensors, rng)
    tilt0 = rng.normal(0, np.radians([2.0, 2.0, 4.0]))
    ekf = Eskf(pos + rng.normal(0, 0.3, 3), rotvec_quat(tilt0), sc.sensors)
    ref = _Reference(pos, s)
    slow = float(kl[4] / kl[3] if sc.controller == "lqr" else k_w[0] / k_r[0])
    lead = np.array([slow + v.motor_tau_s, slow + v.motor_tau_s, v.motor_tau_s])
    air = _Turbulence(sc.turbulence_ms, np.array(sc.wind_ms), rng)
    integ = np.zeros(3)
    alive = np.ones(n, dtype=bool)
    heading_ok = tilt_ok = True
    empty_at: float | None = None
    names = (
        "t pos vel euler euler_cmd target ref est est_euler thrust omega voltage current soc "
        "power wind"
    )
    log: dict[str, list[Any]] = {k: [] for k in names.split()}
    att_err: list[float] = []
    log_every = max(1, round(1 / (sc.log_hz * dt)))
    pred_every = max(1, round(0.004 / dt))  # filter prediction at 250 Hz
    n_gnss, n_slow = max(1, round(0.1 / dt)), max(2, round(0.04 / dt))  # 10 Hz and 25 Hz
    n_alloc = max(1, round(0.008 / dt))
    energy_j, saturated = 0.0, 0
    crashed_at: float | None = None
    lost_at: float | None = None
    airborne = False
    f_opt: Arr | None = None
    v_bus = battery_ocv(soc, v.cells)
    gyro = imu.gyro(w)
    acc_sum, gyro_sum = np.zeros(3), np.zeros(3)
    steps = round(sc.duration_s / dt)
    wind0, gust = np.array(sc.wind_ms), np.array(sc.gust_ms)
    decay = math.exp(-dt / v.motor_tau_s)
    wts = np.diag([1.0, 1.0 / v.arm_m, 1.0 / v.arm_m, 0.05 / v.arm_m])
    for step in range(steps):
        t = step * dt
        if should_stop is not None and step % 250 == 0 and should_stop():
            raise Stopped("the simulation was stopped")
        target = np.array(
            next((wp[1:] for wp in reversed(sc.waypoints) if t >= wp[0]), sc.waypoints[0][1:])
        )
        if sc.fail_time is not None and t >= sc.fail_time and alive[sc.fail_motor]:
            alive[sc.fail_motor] = False
            top = rotor_thrust_limit(v, v_bus)
            tilt_ok = holds_hover(mix, alive, top, mg, heading=False)
            heading_ok = tilt_ok and holds_hover(mix, alive, top, mg, heading=True)
        r_true = rot(q)
        # ---- sensing and estimation
        gyro = imu.gyro(w)
        gyro_sum += gyro
        acc_sum += imu.accel(force_b)
        if (step + 1) % pred_every == 0:
            ekf.predict(gyro_sum / pred_every, acc_sum / pred_every, dt * pred_every)
            gyro_sum[:], acc_sum[:] = 0.0, 0.0
        if step % n_gnss == 0:
            ekf.gnss(*imu.gnss(pos, vel))
        if step % n_slow == n_slow // 2:
            ekf.baro(imu.baro(float(pos[2])))
        if step % n_slow == 0:
            ekf.mag(imu.mag(r_true))
        if sc.use_estimate:
            p_c, v_c, r_c, w_c = ekf.p, ekf.v, ekf.r, ekf.rates(gyro)
            yaw = math.atan2(r_c[1, 0], r_c[0, 0])
        else:
            p_c, v_c, r_c, w_c = pos, vel, r_true, w
            yaw = math.atan2(r_c[1, 0], r_c[0, 0])
        # ---- control → u = [T, τx, τy, τz]
        ref.step(target, dt)
        a_ref = ref.a + lead * ref.jerk  # ahead by the attitude and motor lag
        e, ev = ref.p - p_c, ref.v - v_c
        if airborne:
            integ = np.clip(integ + e * dt, -2 * s**3, 2 * s**3)
        yaw_cmd = 0.0 if heading_ok else yaw
        if sc.controller == "lqr":
            # attitude command that makes the state feedback vanish, limited in tilt
            c, sn = math.cos(yaw), math.sin(yaw)
            tilt = (kl[0] * integ[:2] + kl[1] * e[:2] + kl[2] * ev[:2]) / kl[3]
            a_cmd = np.array([*(G0 * tilt + a_ref[:2]), G0 + a_ref[2]])
            a_cmd[2] += kz[0] * integ[2] + kz[1] * e[2] + kz[2] * ev[2]
            a_cmd = _limit_tilt(a_cmd)
            zb = a_cmd / float(np.linalg.norm(a_cmd))
            pitch_c = math.atan2(c * zb[0] + sn * zb[1], zb[2])
            roll_c = math.atan2(sn * zb[0] - c * zb[1], zb[2])
            zc = r_c[:, 2]
            pitch = math.atan2(c * zc[0] + sn * zc[1], zc[2])
            roll = math.atan2(sn * zc[0] - c * zc[1], zc[2])
            alpha = np.array(
                [
                    kl[3] * _wrap(roll_c - roll) - kl[4] * w_c[0],
                    kl[3] * _wrap(pitch_c - pitch) - kl[4] * w_c[1],
                    ky[0] * _wrap(yaw_cmd - yaw) - ky[1] * w_c[2],
                ]
            )
            cmd = (roll_c, pitch_c, yaw_cmd)
        else:
            v_des = np.clip(1.2 / s * e + ref.v, -3 * s, 3 * s)
            a_cmd = 3.0 / s * (v_des - v_c) + 0.4 / s**3 * integ + a_ref
            a_cmd[2] += G0
            a_cmd = _limit_tilt(a_cmd)
            zb = a_cmd / float(np.linalg.norm(a_cmd))
            r_des = _attitude_for(zb, yaw_cmd)
            m = 0.5 * (r_des.T @ r_c - r_c.T @ r_des)
            alpha = -k_r * np.array([m[2, 1], m[0, 2], m[1, 0]]) - k_w * w_c
            cmd = (
                math.atan2(r_des[2, 1], r_des[2, 2]),
                math.asin(max(-1.0, min(1.0, -r_des[2, 0]))),
                yaw_cmd,
            )
        thrust = mass * float(a_cmd @ r_c[:, 2])
        if not heading_ok:
            alpha[2] = -k_w[2] * w_c[2]  # heading is given up; only the spin rate is damped
        u = np.array([max(0.0, thrust), *(jvec * alpha)])
        # ---- allocation inside the rotor limits
        f_max = rotor_thrust_limit(v, v_bus)
        if alive.all():
            f_cmd = pinv @ u
            bad = f_cmd.min() < 0 or f_cmd.max() > f_max
        else:
            f_cmd, bad = np.zeros(n), True
        if bad:
            saturated += bool(alive.all())
            if f_opt is None or step % n_alloc == 0:  # 125 Hz: well above the motor bandwidth
                f_opt = np.zeros(n)
                f_opt[alive] = lsq_linear(
                    wts @ mix[:, alive],
                    wts @ u,
                    bounds=(0.0, f_max),
                ).x
            f_cmd = f_opt
        else:
            f_opt = None
        if empty_at is None and soc <= 0:
            empty_at = t
        if empty_at is not None:
            f_cmd = np.zeros(v.rotors)  # no energy left: the rotors run down and it falls
        # ---- dynamics (semi-implicit Euler; motor lag exact)
        om_cmd = np.sqrt(np.clip(f_cmd, 0, f_max) / v.k_t)
        omega = om_cmd + (omega - om_cmd) * decay
        omega[~alive] = 0.0
        # ---- battery: rotor power k_q Ω³ through the drive; a pack gives at most V²/4R
        ocv = battery_ocv(soc, v.cells)
        p_elec = v.k_q * float((omega**3).sum()) / v.esc_efficiency
        p_top = 0.95 * ocv * ocv / (4 * v.r_internal_ohm)
        if p_elec > p_top:
            omega = omega * (p_top / p_elec) ** (1 / 3)
            p_elec = p_top
        current = (ocv - math.sqrt(ocv * ocv - 4 * v.r_internal_ohm * p_elec)) / (
            2 * v.r_internal_ohm
        )
        v_bus = ocv - current * v.r_internal_ohm
        soc -= current * dt / (v.capacity_ah * 3600)
        energy_j += p_elec * dt
        f = v.k_t * omega**2
        tq = mix @ f
        wind = wind0 + air.step(dt)
        if 0 <= t - sc.gust_time <= sc.gust_length_s:
            wind = wind + gust * 0.5 * (
                1 - math.cos(2 * math.pi * (t - sc.gust_time) / sc.gust_length_s)
            )
        rel = vel - wind
        drag = v.drag_coeff + 0.5 * RHO0 * v.cda_m2 * float(np.linalg.norm(rel))
        acc = r_true[:, 2] * (tq[0] / mass) - drag / mass * rel
        acc[2] -= G0
        wdot = (tq[1:4] - np.cross(w, jvec * w)) / jvec
        # spinning rotors resist fast yaw (blade drag seen from the body): bounds a free spin
        wdot[2] -= 2 * v.k_q * float(omega.sum()) * w[2] / jvec[2]
        vel = vel + acc * dt
        w = w + wdot * dt
        pos = pos + vel * dt
        if pos[2] <= 0:
            if airborne and (vel[2] < -2 or r_true[2, 2] < 0.7):
                crashed_at = t
            pos[2] = 0.0
            if vel[2] < 0:  # standing on the ground: friction holds it
                vel, w, acc = np.zeros(3), np.zeros(3), np.zeros(3)
        elif pos[2] > 0.3:
            airborne = True
        # Tumbling: control is lost for good. The run goes on for a moment so that the fall can be
        # seen, and ends early if the spin leaves the range where the model means anything.
        spin = math.sqrt(float(w @ w))
        if lost_at is None and airborne and (r_true[2, 2] < -0.17 or not spin < 40):
            lost_at = t
        if not spin < 60 or not np.isfinite(pos).all():
            break
        q = quat_mul(q, rotvec_quat(w * dt))
        q /= math.sqrt(float(q @ q))
        r_new = rot(q)
        force_b = r_new.T @ (acc + np.array([0, 0, G0]))
        if step % log_every == 0 or crashed_at is not None:
            log["t"].append(round(t, 4))
            for key, arr, nd in (
                ("pos", pos, 4),
                ("vel", vel, 4),
                ("euler", np.degrees(euler(q)), 3),
                ("euler_cmd", np.degrees(cmd), 3),
                ("target", target, 3),
                ("ref", ref.p, 4),
                ("est", ekf.p, 4),
                ("est_euler", np.degrees(euler(ekf.q)), 3),
                ("thrust", f, 3),
                ("omega", omega, 1),
                ("wind", wind, 3),
            ):
                log[key].append([round(float(x), nd) for x in arr])
            log["voltage"].append(round(v_bus, 3))
            log["current"].append(round(current, 3))
            log["soc"].append(round(soc, 5))
            log["power"].append(round(p_elec, 2))
            cosang = (float(np.trace(ekf.r.T @ r_new)) - 1) / 2
            att_err.append(math.degrees(math.acos(max(-1.0, min(1.0, cosang)))))
        if crashed_at is not None:
            break  # impact is not modelled: the run ends at ground contact
    if lost_at is None:
        lost_at = crashed_at
    out = _summary(v, sc, log, att_err, crashed_at, energy_j, saturated)
    out["lost_control_at_s"] = lost_at
    out["battery_empty_at_s"] = empty_at
    out["hover_possible"] = bool(tilt_ok and empty_at is None)
    # positive evidence only: the whole flight was simulated, finite, without tumbling or impact,
    # the remaining rotors can hold the weight, and the run did not end in the middle of a fall
    ran = log["t"][-1] >= sc.duration_s - 2 / sc.log_hz
    upright = max(abs(x) for x in log["euler"][-1][:2]) < 45 and log["vel"][-1][2] > -5
    out["in_control"] = bool(
        lost_at is None
        and ran
        and upright
        and out["hover_possible"]
        and math.isfinite(out["final_error_m"])
    )
    # controlled flight is one question, being where it was sent is another
    out["target_tolerance_m"] = max(1.0, 0.5 * v.arm_m)
    out["on_target"] = bool(out["in_control"] and out["final_error_m"] <= out["target_tolerance_m"])
    return {"log": log, "summary": out}


def _summary(
    v: Vehicle,
    sc: Scenario,
    log: dict[str, list[Any]],
    att_err: list[float],
    crashed_at: float | None,
    energy_j: float,
    saturated: int,
) -> dict[str, Any]:
    pos, est, tgt, ref = (np.array(log[k]) for k in ("pos", "est", "target", "ref"))
    t = np.array(log["t"])
    s = time_scale(v)
    settle = t > sc.waypoints[-1][0] + 4 * s
    err = np.linalg.norm(pos - tgt, axis=1)
    # deviation from the smoothed reference: the disturbance response without the manoeuvre
    dev = np.linalg.norm(pos - ref, axis=1)
    out: dict[str, Any] = {
        "controller": sc.controller,
        "rotors": v.rotors,
        "time_scale": s,
        "hover_thrust_per_rotor_n": v.mass_kg * G0 / v.rotors,
        "thrust_to_weight": v.rotors
        * rotor_thrust_limit(v, battery_ocv(sc.start_soc, v.cells))
        / (v.mass_kg * G0),
        "final_error_m": float(err[-1]),
        "settled_rms_m": float(np.sqrt((err[settle] ** 2).mean())) if settle.any() else None,
        "max_deviation_m": float(dev.max()),
        "ekf_rms_m": float(np.sqrt(((est - pos) ** 2).sum(1).mean())),
        "attitude_rms_deg": float(np.sqrt(np.mean(np.square(att_err)))),
        "gps_sigma_m": sc.sensors.gnss_pos[0],
        "energy_wh": energy_j / 3600,
        "min_voltage_v": float(min(log["voltage"])),
        "open_circuit_start_v": battery_ocv(sc.start_soc, v.cells),
        "max_tilt_deg": float(np.abs(np.array(log["euler"])[:, :2]).max()),
        "saturated_share": saturated * sc.dt / max(float(t[-1]), sc.dt),
        "crashed_at_s": crashed_at,
        "motor_failed": sc.fail_time is not None and float(t[-1]) >= sc.fail_time,
        "assumptions": [
            "perfect fault detection at the failure instant",
            "sensor noise and bias levels are typical assumed values, magnetic declination known",
            "rotor and body drag without ground effect or blade flapping; rigid rotors and arms",
            "turbulence is a first-order Gauss-Markov model",
            "impact is not modelled: a run ends when the vehicle hits the ground",
        ],
    }
    events = [("motor_failure", sc.fail_time, 0.0)]
    if any(sc.gust_ms):
        events.append(("gust", sc.gust_time, sc.gust_length_s))
    for name, start, length in events:
        if start is None or not (t > start).any():
            continue
        # measured until the next waypoint or the other event, so that a later manoeuvre is not
        # counted as an effect of this one
        later = [w[0] for w in sc.waypoints] + [x for _n, x, _l in events if x is not None]
        end = min((x for x in later if x > start), default=math.inf)
        after = (t >= start) & (t < end)
        if not after.any():
            continue
        peak = float(dev[after].max())
        limit = 0.3 * max(1.0, math.sqrt(v.arm_m / 0.25))  # recovered: back inside this distance
        late = np.flatnonzero(after & (dev > limit))
        back = 0.0 if not len(late) else float(t[late[-1]]) - start - length
        final = int(np.flatnonzero(after)[-1])
        done = crashed_at is None and (not len(late) or late[-1] < final)
        out[f"{name}_response"] = {
            "peak_deviation_m": peak,
            "recovery_s": max(0.0, back) if done else None,
            "band_m": limit,
            "window_s": float(t[final] - start),
        }
    return out


def scaled_vehicle(mass_kg: float, rotors: int = 4, layout: str = "alternating") -> Vehicle:
    """The reference quadrotor carried to another mass with the same disk loading and voltage
    per cell: lengths grow with sqrt(m)."""
    k = mass_kg / 1.5
    le = math.sqrt(k)
    per = k * 4 / rotors  # thrust per rotor relative to the reference
    r_scale = math.sqrt(per)
    ring = max(0.25 * le, 0.127 * 2 * r_scale * 1.08 / (2 * math.sin(math.pi / rotors)))
    ix = 0.0347 * k * (ring / 0.25) ** 2
    cells = min(200, max(4, 2 * round(2 * k**0.45)))
    # same tip speed: Ω ∝ 1/R, k_t ∝ R⁴·..., so k_t Ω² ∝ R² and the torque arm grows with R
    k_t = 1.5e-5 * r_scale**4
    v = Vehicle(
        mass_kg=mass_kg,
        arm_m=ring,
        rotors=rotors,
        inertia=(ix, ix, 0.0577 / 0.0347 * ix),
        k_t=k_t,
        k_q=k_t * 0.016 * r_scale,
        motor_tau_s=0.03 * max(1.0, r_scale) ** 0.75,  # assumed: grows with rotor inertia
        drag_coeff=0.25 * k ** (2 / 3),
        cells=cells,
        kv_rad_s_per_v=920 * 2 * math.pi / 60 * 4 / cells / r_scale,
        capacity_ah=5.0 * k * 4 / cells,
        r_internal_ohm=0.06 / k * (cells / 4) ** 2,
        spin=(1, 1, -1, -1, 1, -1) if layout == "ppnnpn" else None,
    )
    # the same thrust-to-weight ratio as the reference
    f_max = 3.2 * mass_kg * G0 / rotors
    return replace(v, motor_i_max_a=f_max / v.k_t * v.k_q * v.kv_rad_s_per_v)


def hover_state(v: Vehicle) -> dict[str, float]:
    """Steady hover: rotor speed, electrical power and current (rotor constants k_T and k_Q)."""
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
        "endurance_min": 0.8 * v.capacity_ah / i * 60,
    }
