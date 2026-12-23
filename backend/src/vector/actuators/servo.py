"""Servo axis: a motion profile on motor + gearbox + load, and its closed loop.

``size``: quasi-static torque, speed, voltage and heat over one cycle (RMS method).
``simulate``: position P, speed PI and current limit against a sampled motor with voltage
saturation, viscous-free Coulomb friction and gravity.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from vector.actuators.motor import (
    Motor,
    continuous_current,
    hot_resistance,
    steady_temperature,
)


@dataclass(frozen=True)
class Axis:
    ratio: float = 50.0
    efficiency: float = 0.8
    gear_inertia_kg_m2: float = 0.0  # at the motor shaft
    load_inertia_kg_m2: float = 0.1
    friction_nm: float = 0.0  # at the output
    gravity_nm: float = 0.0  # constant torque at the output, against positive motion


@dataclass(frozen=True)
class Move:
    angle_deg: float = 90.0
    time_s: float = 1.0
    dwell_s: float = 0.5
    ramp: float = 1 / 3  # share of the move spent accelerating (and again braking)


def profile(m: Move, t: float) -> tuple[float, float, float]:
    """Angle, speed, acceleration (rad) of the trapezoidal move; holds afterwards."""
    a, ta = math.radians(m.angle_deg), m.ramp * m.time_s
    vmax = a / (m.time_s - ta)
    acc = vmax / ta
    if t <= 0:
        return 0.0, 0.0, 0.0
    if t < ta:
        return acc * t * t / 2, acc * t, acc
    if t < m.time_s - ta:
        return vmax * (t - ta / 2), vmax, 0.0
    if t < m.time_s:
        r = m.time_s - t
        return a - acc * r * r / 2, acc * r, -acc
    return a, 0.0, 0.0


def _motor_torque(motor: Motor, ax: Axis, speed: float, acc: float) -> float:
    """At the shaft, without the no-load torque. Gear loss opposes the power flow."""
    load = (
        ax.load_inertia_kg_m2 * acc
        + ax.gravity_nm
        + math.copysign(ax.friction_nm, speed) * (speed != 0)
    )
    drives = load * speed >= 0
    out = load / ax.ratio / ax.efficiency if drives else load / ax.ratio * ax.efficiency
    return out + (motor.inertia_kg_m2 + ax.gear_inertia_kg_m2) * acc * ax.ratio


def size(
    motor: Motor,
    ax: Axis,
    mv: Move,
    ambient_c: float = 25.0,
    current_limit_a: float | None = None,
) -> dict[str, Any]:
    if not 0 < mv.ramp <= 0.5:
        raise ValueError("the ramp share must be above 0 and at most 0.5")
    n = 600
    total = mv.time_s + mv.dwell_s
    dt = total / n
    log: dict[str, list[float]] = {k: [] for k in ("t_s", "speed_rpm", "torque_nm", "current_a")}
    drive: list[tuple[float, float]] = []
    sq = peak = i_peak = 0.0
    top = 0.0
    for i in range(n):
        t = (i + 0.5) * dt
        _, w, a = profile(mv, t)
        q = _motor_torque(motor, ax, w, a)
        wm = w * ax.ratio
        cur = q / motor.kt_nm_a + math.copysign(motor.no_load_a, wm) * (wm != 0)
        sq += cur * cur * dt
        drive.append((cur, motor.kt_nm_a * wm))
        peak, top = max(peak, abs(q)), max(top, abs(wm))
        i_peak = max(i_peak, abs(cur))
        for k, x in zip(log, (t, wm * 30 / math.pi, q, cur), strict=True):
            log[k].append(x)
    i_rms = math.sqrt(sq / total)
    mean_w = abs(math.radians(mv.angle_deg)) * ax.ratio / total
    limit = continuous_current(motor, ambient_c, mean_w)
    temp = steady_temperature(motor, i_rms, ambient_c, mean_w)
    # voltage and energy with the winding at its working temperature
    hot = hot_resistance(motor, motor.winding_max_c if temp is None else max(25.0, temp))
    volts = [(hot * c + back, c) for c, back in drive]
    v_need = max(abs(v) for v, _ in volts)
    energy = sum(max(0.0, v * c) for v, c in volts) * dt
    jm = motor.inertia_kg_m2 + ax.gear_inertia_kg_m2
    checks = {
        "current": current_limit_a is None or i_peak <= current_limit_a,
        "voltage": v_need <= motor.voltage_v,
        "heat": temp is not None and temp <= motor.winding_max_c,
        "speed": motor.max_speed_rpm is None or top * 30 / math.pi <= motor.max_speed_rpm,
    }
    return {
        "peak_motor_torque_nm": peak, "peak_motor_rpm": top * 30 / math.pi,
        "peak_current_a": i_peak, "rms_current_a": i_rms, "continuous_current_a": limit,
        "current_margin": limit / i_rms if i_rms else None, "winding_c": temp,
        "voltage_needed_v": v_need, "hot_resistance_ohm": hot, "energy_per_cycle_j": energy,
        "inertia_ratio": ax.load_inertia_kg_m2 / ax.ratio**2 / jm,
        "best_ratio_for_acceleration": math.sqrt(ax.load_inertia_kg_m2 / (jm * ax.efficiency)),
        "checks": checks, "ok": all(checks.values()), "log": log,
    }  # fmt: skip


def simulate(
    motor: Motor,
    ax: Axis,
    mv: Move,
    bandwidth_hz: float = 8.0,
    current_limit_a: float | None = None,
) -> dict[str, Any]:
    """Position loop at ``bandwidth_hz``; speed loop four times faster; the current loop is taken
    as ideal inside the voltage and current limits."""
    jm = motor.inertia_kg_m2 + ax.gear_inertia_kg_m2
    j = jm + ax.load_inertia_kg_m2 / ax.ratio**2
    kp = 2 * math.pi * bandwidth_hz
    kv, ti = 4 * kp * j / motor.kt_nm_a, 4 / (4 * kp)
    top = current_limit_a or motor.voltage_v / motor.resistance_ohm
    total = mv.time_s + mv.dwell_s
    dt = min(1e-3, 1 / (2 * math.pi * bandwidth_hz * 4 * 20))
    n = math.ceil(total / dt)
    if n > 400_000:
        raise ValueError(
            f"move plus dwell of {total:g} s is too long to simulate at {bandwidth_hz:g} Hz: "
            f"use at most {400_000 * dt:.0f} s or a lower bandwidth"
        )
    every = max(1, n // 400)
    th = w = integ = 0.0
    # the loop starts holding the gravity load
    integ = ax.gravity_nm / ax.ratio / motor.kt_nm_a
    err_max = over = 0.0
    sat = 0
    goal = math.radians(mv.angle_deg)
    log: dict[str, list[float]] = {
        k: [] for k in ("t_s", "angle_deg", "target_deg", "current_a", "error_deg")
    }
    for i in range(n):
        t = i * dt
        rt, rw, ra = profile(mv, t)
        out = th / ax.ratio
        ff = (_motor_torque(motor, ax, rw, ra) - ax.gravity_nm / ax.ratio) / motor.kt_nm_a
        ev = kp * (rt - out) * ax.ratio + rw * ax.ratio - w
        want = kv * ev + integ + ff
        lo = max(-top, (-motor.voltage_v - motor.kt_nm_a * w) / motor.resistance_ohm)
        hi = min(top, (motor.voltage_v - motor.kt_nm_a * w) / motor.resistance_ohm)
        cur = min(max(want, lo), hi)
        if cur == want:
            integ += kv / ti * ev * dt
        else:
            sat += 1
        drag = motor.no_load_a * motor.kt_nm_a + ax.friction_nm / ax.ratio
        drive = cur * motor.kt_nm_a - ax.gravity_nm / ax.ratio
        # Coulomb friction, smoothed over a very small speed
        w += dt * (drive - drag * math.tanh(w / 0.5)) / j
        th += dt * w
        e = rt - th / ax.ratio
        err_max = max(err_max, abs(e))
        over = max(over, (th / ax.ratio - goal) * math.copysign(1, goal))
        if i % every == 0:
            for k, x in zip(
                log, (t, math.degrees(th / ax.ratio), math.degrees(rt), cur, math.degrees(e)),
                strict=True,
            ):  # fmt: skip
                log[k].append(x)
    return {
        "max_error_deg": math.degrees(err_max), "overshoot_deg": math.degrees(max(0.0, over)),
        "final_error_deg": math.degrees(goal - th / ax.ratio), "saturated_share": sat / n,
        "bandwidth_hz": bandwidth_hz, "log": log,
    }  # fmt: skip
