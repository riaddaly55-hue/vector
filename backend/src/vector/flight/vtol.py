"""Six-degree-of-freedom lift-plus-cruise VTOL (quadplane) simulation.

Four or more lift rotors hold the vehicle in hover, a pusher propeller accelerates it, and a wing
takes over the weight as airspeed builds up. One continuous control law covers hover, transition
and cruise: the pitch angle asks the wing for as much of the needed lift as its angle-of-attack
limits allow, and the rotors supply only what is missing. Attitude moments come from the control
surfaces first (their authority grows with dynamic pressure) and from the rotors for the rest.

Wing: lift slope from Helmbold's low-aspect-ratio formula, parabolic drag polar, flat-plate
behaviour beyond stall. The controller flies on the true state and
the true airflow angle (no sensor models here).
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np

from vector.flight.multirotor import Stopped, _euler, _quat_mul, _rot
from vector.flight.sizing import arm_length
from vector.flight.thrusters import G0, RHO0, rotor_hover


@dataclass(frozen=True)
class Quadplane:
    mass_kg: float = 12.0
    rotors: int = 4
    rotor_diameter_m: float = 0.55
    lift_thrust_to_weight: float = 1.6
    figure_of_merit: float = 0.65
    aspect_ratio: float = 9.0
    stall_ms: float = 13.0
    cl_max: float = 1.4
    cd0: float = 0.04
    oswald: float = 0.8
    pusher_thrust_to_weight: float = 0.35
    pusher_efficiency: float = 0.65
    drive_efficiency: float = 0.85
    motor_tau_s: float = 0.05


@dataclass(frozen=True)
class Mission:
    height_m: float = 30.0
    cruise_ms: float = 20.0
    distance_m: float = 500.0
    gust_ms: float = 0.0  # vertical 1-cos gust in mid-cruise
    max_time_s: float = 150.0
    dt: float = 0.004
    log_hz: float = 20.0


def wing_area(v: Quadplane) -> float:
    return 2 * v.mass_kg * G0 / (RHO0 * v.stall_ms**2 * v.cl_max)


def lift_slope(ar: float) -> float:
    """Helmbold: 2π AR / (2 + sqrt(AR² + 4)), per radian."""
    return 2 * math.pi * ar / (2 + math.sqrt(ar * ar + 4))


def lift_drag(v: Quadplane, alpha: float) -> tuple[float, float]:
    """CL and CD of the aircraft; attached up to CL_max, blending to a flat plate after it."""
    a = lift_slope(v.aspect_ratio)
    stall = v.cl_max / a
    flat_l, flat_d = math.sin(2 * alpha), v.cd0 + 2 * math.sin(alpha) ** 2
    cl = a * alpha
    cd = v.cd0 + cl * cl / (math.pi * v.aspect_ratio * v.oswald)
    x = (abs(alpha) - stall) / 0.1
    if x <= 0:
        return cl, cd
    k = min(1.0, x)
    k = k * k * (3 - 2 * k)
    edge = math.copysign(v.cl_max, alpha)
    cd_edge = v.cd0 + v.cl_max**2 / (math.pi * v.aspect_ratio * v.oswald)
    return edge * (1 - k) + flat_l * k, cd_edge * (1 - k) + flat_d * k


def cruise_power_w(v: Quadplane, speed: float) -> float:
    """Closed form: level flight at C_L = 2W/(ρV²S); electrical power into the pusher drive."""
    s = wing_area(v)
    q = 0.5 * RHO0 * speed**2
    cl = v.mass_kg * G0 / (q * s)
    drag = q * s * (v.cd0 + cl * cl / (math.pi * v.aspect_ratio * v.oswald))
    return drag * speed / v.pusher_efficiency / v.drive_efficiency


def hover_power_w(v: Quadplane) -> float:
    h = rotor_hover(v.mass_kg * G0, v.rotor_diameter_m, v.rotors, v.figure_of_merit)
    return h.shaft_power_w / v.drive_efficiency


def simulate_vtol(
    v: Quadplane | None = None,
    m: Mission | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    v, m = v or Quadplane(), m or Mission()
    if v.rotors < 4 or v.rotors % 2:
        raise ValueError("an even number of lift rotors, at least 4")
    if m.cruise_ms < 1.15 * v.stall_ms:
        raise ValueError(
            f"cruise speed must be at least 1.15 × stall ({1.15 * v.stall_ms:.1f} m/s)"
        )
    top = v.pusher_thrust_to_weight * v.mass_kg * G0
    s_w = wing_area(v)
    q_c = 0.5 * RHO0 * m.cruise_ms**2
    cl_c = v.mass_kg * G0 / (q_c * s_w)
    drag_c = q_c * s_w * (v.cd0 + cl_c**2 / (math.pi * v.aspect_ratio * v.oswald))
    if drag_c > 0.9 * top:
        raise ValueError("the pusher cannot hold this cruise speed")
    mg = v.mass_kg * G0
    span = math.sqrt(s_w * v.aspect_ratio)
    chord = s_w / span
    arm = arm_length(v.rotors, v.rotor_diameter_m)
    # inertia: a uniform fuselage-and-wing body plus rotors on their arms (first-order)
    r_m = 0.2 * v.mass_kg * arm**2 / 2
    jvec = np.array(
        [
            0.6 * v.mass_kg * span**2 / 24 + r_m,
            0.6 * v.mass_kg * (0.6 * span) ** 2 / 12 + r_m,
            0.6 * v.mass_kg * (span**2 / 24 + (0.6 * span) ** 2 / 12) + 2 * r_m,
        ]
    )
    n = v.rotors
    ang = np.pi / n + 2 * np.pi * np.arange(n) / n
    # yaw torque per thrust, from hover torque at a 100 m/s tip speed
    hov = rotor_hover(mg, v.rotor_diameter_m, n, v.figure_of_merit)
    c_q = hov.shaft_power_w / (100.0 / (v.rotor_diameter_m / 2)) / mg
    spin = np.where(np.arange(n) % 2 == 0, 1.0, -1.0)
    mix = np.vstack([np.ones(n), arm * np.sin(ang), -arm * np.cos(ang), spin * c_q])
    pinv = np.linalg.pinv(mix)
    f_max = mg * v.lift_thrust_to_weight / n
    om_hover = 100.0 / (v.rotor_diameter_m / 2)
    s_t = v.motor_tau_s / 0.03  # controller time scale (see multirotor)
    k_r, k_w = np.array([60.0, 60.0, 20.0]) / s_t**2, np.array([14.0, 14.0, 7.0]) / s_t

    pos, vel, w = np.zeros(3), np.zeros(3), np.zeros(3)
    q = np.array([1.0, 0, 0, 0])
    f, push = np.zeros(n), 0.0
    slope = lift_slope(v.aspect_ratio)
    a_hi, a_lo = 0.85 * v.cl_max / slope, -0.6 * v.cl_max / slope
    i_z = 0.0
    climb = min(3.0, m.height_m / 4)
    keys = (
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
        "airspeed",
        "wing_lift_n",
        "rotor_lift_n",
        "pusher_n",
        "phase",
    )
    log: dict[str, list[Any]] = {k: [] for k in keys}
    energy = 0.0
    phase, t_phase = "climb", 0.0
    e_phase = {"climb": 0.0, "transition": 0.0, "cruise": 0.0, "braking": 0.0, "landing": 0.0}
    gust_at: float | None = None
    crashed: float | None = None
    done = False
    cruise_p: list[float] = []
    log_every = max(1, int(1 / (m.log_hz * m.dt)))
    decel = 0.9
    for step in range(int(m.max_time_s / m.dt)):
        t = step * m.dt
        if should_stop is not None and step % 250 == 0 and should_stop():
            raise Stopped("the simulation was stopped")
        rot = _rot(q)
        wind = np.zeros(3)
        if gust_at is not None and 0 <= t - gust_at <= 2.0:
            wind[2] = m.gust_ms / 2 * (1 - math.cos(math.pi * (t - gust_at)))
        va = vel - wind
        vb = rot.T @ va
        speed = float(math.hypot(vb[0], vb[2]))
        alpha = math.atan2(-vb[2], vb[0]) if speed > 0.5 else 0.0
        qbar = 0.5 * RHO0 * speed**2
        # ---- mission phase
        stop = vel[0] ** 2 / (2 * decel) + 2 * max(vel[0], 0.0)
        old = phase
        if phase == "climb" and pos[2] > m.height_m - 0.5 and abs(vel[2]) < 0.5:
            phase = "transition"
        elif phase == "transition" and vel[0] > 0.97 * m.cruise_ms:
            phase, gust_at = "cruise", (t + 3.0 if m.gust_ms else None)
        if phase in ("transition", "cruise") and m.distance_m - pos[0] < stop:
            phase = "braking"
        if phase == "braking" and abs(vel[0]) < 0.5 and abs(m.distance_m - pos[0]) < 2:
            phase = "landing"
        if phase != old:
            t_phase = t
        # ---- outer loop: desired world acceleration
        z_t = m.height_m if phase != "landing" else 0.0
        if phase == "climb":
            z_t = min(m.height_m, climb * t)
        ez = z_t - pos[2]
        i_z = float(np.clip(i_z + ez * m.dt, -3, 3)) if phase != "landing" else 0.0
        sink = -1.2 if pos[2] < 6 or phase == "braking" else -2.5
        vz_t = float(np.clip(ez / s_t**0.5, sink, climb))
        az = float(np.clip(1.8 * (vz_t - vel[2]) + 0.15 * i_z, -4, 4))
        dx = m.distance_m - pos[0]
        if phase in ("transition", "cruise"):
            vx_t = m.cruise_ms
        elif phase == "climb":
            vx_t = -0.4 * pos[0]
        else:
            vx_t = math.copysign(min(math.sqrt(2 * decel * abs(dx)), 0.5 * abs(dx)), dx)
        ax = float(np.clip(0.8 * (vx_t - vel[0]), -2.0, 2.5))
        ay = float(np.clip(-0.5 * pos[1] - 1.2 * vel[1], -2, 2))
        # ---- wing first, rotors for the rest
        need = v.mass_kg * (G0 + az)
        # path angle through the air, so that a vertical gust is met with pitch at once
        gamma = math.atan2(va[2], max(va[0], 1.0)) if va[0] > 3 else 0.0
        a_cmd = float(np.clip(need / max(qbar * s_w * slope, 1e-6), a_lo, a_hi))
        # the wing law needs forward airflow: it fades out at low or reversed airspeed
        blend = float(np.clip((max(vb[0], 0.0) / v.stall_ms - 0.3) / 0.5, 0, 1))
        cl, cd = lift_drag(v, alpha)
        lift, drag = qbar * s_w * cl, qbar * s_w * cd
        # airframe drag and lift act against and across the airflow in the body x-z plane
        if speed > 0.5:
            ux, uz = vb[0] / speed, vb[2] / speed
        else:
            ux, uz = 1.0, 0.0
        aero_b = np.array(
            [
                -drag * ux - lift * uz,
                -0.5 * RHO0 * 0.3 * s_w * vb[1] * abs(vb[1]),
                -drag * uz + lift * ux,
            ]
        )
        aero_w = rot @ aero_b
        t_vert = max(0.0, need - float(aero_w[2]))
        # horizontal force: pusher forwards; rotor tilt only at low speed and for braking
        push_cmd = float(np.clip(v.mass_kg * ax - float(aero_w[0]), 0.0, top))
        if phase == "climb" or phase == "landing":
            push_cmd = 0.0
        ax_tilt = ax if phase in ("climb", "landing", "braking") else 0.0
        pitch_hover = float(np.clip(math.atan2(ax_tilt, G0), -0.2, 0.2))
        pitch_wing = -(a_cmd + gamma)  # nose up is negative pitch in z-up axes
        pitch = (1 - blend) * pitch_hover + blend * pitch_wing
        roll = float(np.clip(-ay / G0, -0.25, 0.25))
        cr, sr, cp_, sp = math.cos(roll), math.sin(roll), math.cos(pitch), math.sin(pitch)
        r_des = np.array([[cp_, sp * sr, sp * cr], [0, cr, -sr], [-sp, cp_ * sr, cp_ * cr]])
        e_m = 0.5 * (r_des.T @ rot - rot.T @ r_des)
        e_r = np.array([e_m[2, 1], e_m[0, 2], e_m[1, 0]])
        tau = jvec * (-k_r * e_r - k_w * w)
        # ---- control surfaces take what dynamic pressure allows
        lim = qbar * s_w * np.array([span * 0.04, chord * 0.5, span * 0.02])
        surf = np.clip(tau, -lim, lim)
        u = np.concatenate([[t_vert / max(0.6, rot[2, 2])], tau - surf])
        f_cmd = np.clip(pinv @ u, 0, f_max)
        k = 1 - math.exp(-m.dt / v.motor_tau_s)
        f = f + (f_cmd - f) * k
        push += (push_cmd - push) * k
        # ---- dynamics
        tq = mix @ f
        force = rot @ (np.array([push, 0, tq[0]]) + aero_b)
        acc = force / v.mass_kg - np.array([0, 0, G0])
        damp = (
            -qbar
            * s_w
            * np.array([span**2, chord * span, span**2 * 0.3])
            * 0.4
            * w
            / (2 * max(speed, 1.0))
        )
        wdot = (tq[1:4] + surf + damp - np.cross(w, jvec * w)) / jvec
        vel = vel + acc * m.dt
        pos = pos + vel * m.dt
        if pos[2] <= 0:
            if vel[2] < -2.5:
                crashed = t
            if phase == "landing":
                done = True
            pos[2], vel[2] = 0.0, max(vel[2], 0.0)
        w = w + wdot * m.dt
        q = q + 0.5 * _quat_mul(q, np.concatenate([[0.0], w])) * m.dt
        q /= np.linalg.norm(q)
        # ---- power: momentum theory per lift rotor; pusher as thrust times airspeed, with the
        # static value T^1.5/sqrt(2ρA) as its floor (pusher disk = one lift-rotor disk)
        disk = math.pi * v.rotor_diameter_m**2 / 4
        p_lift = float((f**1.5).sum()) / math.sqrt(2 * RHO0 * disk) / v.figure_of_merit
        p_push = max(push * speed / v.pusher_efficiency, push**1.5 / math.sqrt(2 * RHO0 * disk))
        p = (p_lift + p_push) / v.drive_efficiency
        energy += p * m.dt
        e_phase[phase] += p * m.dt
        if phase == "cruise" and t - t_phase > 6 and gust_at is None:
            cruise_p.append(p)
        if step % log_every == 0 or done or crashed is not None:
            log["t"].append(round(t, 4))
            log["pos"].append([round(float(x), 3) for x in pos])
            log["vel"].append([round(float(x), 3) for x in vel])
            log["euler"].append([round(math.degrees(float(x)), 3) for x in _euler(q)])
            log["target"].append(
                [
                    m.distance_m if phase in ("braking", "landing") else round(float(pos[0]), 3),
                    0.0,
                    round(z_t, 3),
                ]
            )
            log["est"].append([round(float(x), 3) for x in pos])
            log["thrust"].append([round(float(x), 2) for x in f])
            log["omega"].append(
                [round(om_hover * math.sqrt(max(0.0, float(x)) * n / mg), 1) for x in f]
            )
            log["power"].append(round(p, 1))
            log["airspeed"].append(round(speed, 2))
            log["wing_lift_n"].append(round(float(aero_w[2]), 2))
            log["rotor_lift_n"].append(round(float(tq[0]), 2))
            log["pusher_n"].append(round(push, 2))
            log["phase"].append(phase)
        if done or crashed is not None:
            break
    for key in ("voltage", "current", "soc"):
        del log[key]
    z = np.array([x[2] for x in log["pos"]])
    fly = np.array([x in ("transition", "cruise", "braking") for x in log["phase"]])
    return {
        "log": log,
        "summary": {
            "completed": done and crashed is None,
            "crashed_at_s": crashed,
            "last_phase": phase,
            "duration_s": log["t"][-1],
            "energy_wh": energy / 3600,
            "energy_by_phase_wh": {k: x / 3600 for k, x in e_phase.items()},
            "hover_power_w": hover_power_w(v),
            "cruise_power_w": float(np.mean(cruise_p)) if cruise_p else None,
            "cruise_power_closed_form_w": cruise_power_w(v, m.cruise_ms),
            "max_height_error_m": float(np.abs(z[fly] - m.height_m).max()) if fly.any() else None,
            "wing_area_m2": s_w,
            "wing_span_m": span,
            "final_x_error_m": float(abs(pos[0] - m.distance_m)),
            "assumptions": [
                "controller uses the true state and airflow angle (no sensor noise)",
                "no aerodynamic interaction between rotors, pusher and wing",
                "stopped lift rotors add no drag beyond the zero-lift drag",
                "battery voltage sag is not modelled in this configuration",
            ],
        },
    }
