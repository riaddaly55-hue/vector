"""Brushed and brushless DC motors: the linear model of the manufacturers' data sheets.

``V = R I + ke ω``; ``T = kt (I − I0)``, ``kt = ke`` in SI. Winding heat ``I² R(T)`` flows through
winding-housing and housing-ambient resistances. Iron and friction losses are the no-load current,
taken as constant, which is how the data sheets state it: at high speed the real loss is larger.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

ALPHA_CU = 0.00393  # 1/K, copper, from 20-25 °C


@dataclass(frozen=True)
class Motor:
    voltage_v: float
    resistance_ohm: float  # terminal, at 25 °C
    kt_nm_a: float
    no_load_a: float
    r_housing_ambient: float = 5.0  # K/W
    r_winding_housing: float = 2.0
    winding_max_c: float = 125.0
    inertia_kg_m2: float = 1e-5
    tau_winding_s: float = 30.0
    tau_motor_s: float = 600.0
    max_speed_rpm: float | None = None
    pole_pairs: int = 1

    def __post_init__(self) -> None:
        if self.no_load_a >= self.voltage_v / self.resistance_ohm:
            raise ValueError("the no-load current is not below the stall current")


def _rpm(w: float) -> float:
    return w * 30 / math.pi


def speed(m: Motor, torque: float, volts: float, r: float | None = None) -> float:
    """Shaft speed in rad/s at a load torque."""
    i = torque / m.kt_nm_a + m.no_load_a
    return (volts - (r or m.resistance_ohm) * i) / m.kt_nm_a


def characteristics(m: Motor) -> dict[str, float]:
    stall_a = m.voltage_v / m.resistance_ohm
    w0 = speed(m, 0, m.voltage_v)
    out = {
        "no_load_rpm": _rpm(w0),
        "stall_current_a": stall_a,
        "stall_torque_nm": m.kt_nm_a * stall_a,
        "max_efficiency": (1 - math.sqrt(m.no_load_a / stall_a)) ** 2,
        "speed_torque_gradient_rpm_mnm": _rpm(m.resistance_ohm / m.kt_nm_a**2) / 1000,
        "mechanical_time_constant_ms": 1000 * m.resistance_ohm * m.inertia_kg_m2 / m.kt_nm_a**2,
        "max_power_w": m.kt_nm_a * (stall_a - m.no_load_a) / 2 * w0 / 2,
    }
    return out


def hot_resistance(m: Motor, winding_c: float) -> float:
    return m.resistance_ohm * (1 + ALPHA_CU * (winding_c - 25))


def no_load_loss(m: Motor, w: float) -> float:
    """Friction and iron loss at a speed (W); it heats the housing, not the winding."""
    return m.kt_nm_a * m.no_load_a * abs(w)


def continuous_current(m: Motor, ambient_c: float = 25.0, w: float = 0.0) -> float:
    """Winding at its limit: I² R(T_max) (Rth1 + Rth2) = T_max − T_ambient − P0 Rth2."""
    rth = m.r_housing_ambient + m.r_winding_housing
    room = m.winding_max_c - ambient_c - no_load_loss(m, w) * m.r_housing_ambient
    return math.sqrt(max(0.0, room) / (rth * hot_resistance(m, m.winding_max_c)))


def nominal_point(m: Motor, ambient_c: float = 25.0) -> dict[str, float]:
    """Largest continuous current at the full voltage and the speed that then results."""
    limit = m.max_speed_rpm * math.pi / 30 if m.max_speed_rpm else math.inf
    w = i = torque = 0.0
    hot = hot_resistance(m, m.winding_max_c)
    for _ in range(60):  # a contraction: speed barely depends on the current
        i = continuous_current(m, ambient_c, w)
        torque = m.kt_nm_a * max(0.0, i - m.no_load_a)
        w += 0.5 * (max(0.0, min(speed(m, torque, m.voltage_v, hot), limit)) - w)
    return {"current_a": i, "torque_nm": torque, "speed_rpm": _rpm(w), "ambient_c": ambient_c}


def steady_temperature(
    m: Motor, current_a: float, ambient_c: float = 25.0, w: float = 0.0
) -> float | None:
    """Winding temperature with the copper resistance rising; None when it runs away."""
    rth = m.r_housing_ambient + m.r_winding_housing
    k = current_a**2 * m.resistance_ohm * rth
    if k * ALPHA_CU >= 1:
        return None
    base = ambient_c + no_load_loss(m, w) * m.r_housing_ambient
    return (base + k * (1 - 25 * ALPHA_CU)) / (1 - k * ALPHA_CU)


def heat_up(
    m: Motor, current_a: float, seconds: float, ambient_c: float = 25.0, w: float = 0.0
) -> dict[str, Any]:
    """Two-body heating (winding, housing) at constant current, explicit with small steps."""
    cw = m.tau_winding_s / m.r_winding_housing
    ch = m.tau_motor_s / m.r_housing_ambient
    n = min(20_000, max(200, math.ceil(seconds / (m.tau_winding_s / 50))))
    dt = seconds / n
    if dt > m.tau_winding_s / 4:
        raise ValueError("the time is too long for this motor's winding time constant")
    tw = th = ambient_c
    loss = no_load_loss(m, w)
    over: float | None = None
    t_log, w_log, h_log = [0.0], [tw], [th]
    every = max(1, n // 200)
    for k in range(1, n + 1):
        heat = current_a**2 * m.resistance_ohm * (1 + ALPHA_CU * (tw - 25))
        flow = (tw - th) / m.r_winding_housing
        tw += dt * (heat - flow) / cw
        th += dt * (flow + loss - (th - ambient_c) / m.r_housing_ambient) / ch
        if over is None and tw >= m.winding_max_c:
            over = k * dt
        if tw > 1000:
            break
        if k % every == 0:
            t_log.append(k * dt)
            w_log.append(tw)
            h_log.append(th)
    return {"t_s": t_log, "winding_c": w_log, "housing_c": h_log, "limit_reached_s": over}


def curves(m: Motor, points: int = 61) -> dict[str, list[float]]:
    top = characteristics(m)["stall_torque_nm"] - m.kt_nm_a * m.no_load_a
    out: dict[str, list[float]] = {
        k: [] for k in ("torque_nm", "speed_rpm", "current_a", "power_w", "efficiency")
    }
    for k in range(points):
        q = top * k / (points - 1)
        w = max(0.0, speed(m, q, m.voltage_v))
        i = q / m.kt_nm_a + m.no_load_a
        out["torque_nm"].append(q)
        out["speed_rpm"].append(_rpm(w))
        out["current_a"].append(i)
        out["power_w"].append(q * w)
        out["efficiency"].append(q * w / (m.voltage_v * i))
    return out


def analyse(
    m: Motor, load_nm: float | None = None, ambient_c: float = 25.0, seconds: float = 0.0
) -> dict[str, Any]:
    d: dict[str, Any] = {
        "characteristics": characteristics(m),
        "nominal": nominal_point(m, ambient_c),
        "curves": curves(m),
    }
    if load_nm is not None:
        w = speed(m, load_nm, m.voltage_v)
        i = load_nm / m.kt_nm_a + m.no_load_a
        temp = steady_temperature(m, i, ambient_c, max(0.0, w))
        d["load"] = {
            "torque_nm": load_nm,
            "current_a": i,
            "reachable": w > 0,
            "speed_rpm": _rpm(max(0.0, w)),
            "efficiency": load_nm * max(0.0, w) / (m.voltage_v * i),
            "winding_c": temp,
            "continuous_ok": temp is not None and temp <= m.winding_max_c and w > 0,
        }
        if seconds > 0:
            d["heating"] = heat_up(m, i, seconds, ambient_c, max(0.0, w))
    return d
