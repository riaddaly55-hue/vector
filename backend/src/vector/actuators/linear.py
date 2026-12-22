"""Linear drives: ball screws, lead screws, timing belts, series-elastic actuators."""

from __future__ import annotations

import math
from typing import Any, Literal

G0 = 9.80665
Mount = Literal["fixed-fixed", "fixed-supported", "supported-supported", "fixed-free"]
# end-fixity: Euler buckling factor n (P = n π² E I / L²) and first bending mode λ
FIXITY: dict[str, tuple[float, float]] = {
    "fixed-fixed": (4.0, 4.730),
    "fixed-supported": (2.0, 3.927),
    "supported-supported": (1.0, math.pi),
    "fixed-free": (0.25, 1.875),
}
E_STEEL, RHO_STEEL = 2.06e5, 7850.0  # MPa, kg/m³


def screw_limits(root_mm: float, length_mm: float, mount: Mount) -> dict[str, float]:
    """Permissible axial load (0.5 × Euler) and speed (0.8 × critical), as screw catalogues do."""
    n, lam = FIXITY[mount]
    inertia = math.pi * root_mm**4 / 64
    euler = n * math.pi**2 * E_STEEL * inertia / length_mm**2
    c = math.sqrt(E_STEEL * 1e6 / RHO_STEEL) * root_mm / 4000  # sqrt(EI/ρA), m²/s
    critical = 60 / (2 * math.pi) * lam**2 / (length_mm / 1000) ** 2 * c
    return {"buckling_n": euler, "permissible_axial_n": 0.5 * euler,
            "critical_rpm": critical, "permissible_rpm": 0.8 * critical}  # fmt: skip


def ball_screw(
    diameter_mm: float,
    lead_mm: float,
    root_mm: float,
    ca_n: float,
    force_n: float,
    speed_m_s: float,
    length_mm: float,
    mount: Mount = "fixed-supported",
    ball_circle_mm: float | None = None,
    friction: float = 0.003,
    load_factor: float = 1.2,
    preload_n: float = 0.0,
    dn_limit: float = 70000.0,
) -> dict[str, Any]:
    dp = ball_circle_mm or diameter_mm * 1.03
    beta = math.atan(lead_mm / (math.pi * dp))
    fwd = (1 - friction * math.tan(beta)) / (1 + friction / math.tan(beta))
    back = (1 - friction / math.tan(beta)) / (1 + friction * math.tan(beta))
    rpm = speed_m_s * 60000 / lead_mm
    torque = force_n * lead_mm / (2000 * math.pi * fwd)
    drag = 0.05 / math.sqrt(math.tan(beta)) * preload_n * lead_mm / (2000 * math.pi)
    lim = screw_limits(root_mm, length_mm, mount)
    turns = (ca_n / (load_factor * max(force_n, 1e-9))) ** 3 * 1e6
    checks = {
        "buckling": force_n <= lim["permissible_axial_n"],
        "critical_speed": rpm <= lim["permissible_rpm"],
        "ball_speed": dp * rpm <= dn_limit,
    }
    return {
        "lead_angle_deg": math.degrees(beta), "efficiency": fwd, "back_efficiency": max(0.0, back),
        "back_drivable": back > 0, "rpm": rpm, "torque_nm": torque + drag,
        "preload_torque_nm": drag, "power_w": (torque + drag) * rpm * math.pi / 30,
        "life_rev": turns, "life_h": turns / (60 * rpm) if rpm else None,
        "life_km": turns * lead_mm / 1e6, "dn": dp * rpm, **lim, "checks": checks,
        "axial_stiffness_n_um": math.pi * root_mm**2 / 4 * E_STEEL / length_mm / 1000,
    }  # fmt: skip


def lead_screw(
    major_mm: float,
    pitch_mm: float,
    starts: int,
    force_n: float,
    friction: float = 0.12,
    thread_half_angle_deg: float = 15.0,
    collar_mm: float = 0.0,
    collar_friction: float = 0.0,
    speed_m_s: float = 0.0,
    nut_length_mm: float | None = None,
    pv_limit_mpa_m_s: float | None = None,
) -> dict[str, Any]:
    """Square (half angle 0) or trapezoidal thread; half angle 15° is ISO Tr, 14.5° is Acme."""
    lead = pitch_mm * starts
    dm = major_mm - pitch_mm / 2
    lam = math.atan(lead / (math.pi * dm))
    # the thread flank is inclined in the normal plane
    an = math.atan(math.tan(math.radians(thread_half_angle_deg)) * math.cos(lam))
    f = friction / math.cos(an)
    up = force_n * dm / 2000 * (math.tan(lam) + f) / (1 - f * math.tan(lam))
    down = force_n * dm / 2000 * (f - math.tan(lam)) / (1 + f * math.tan(lam))
    collar = force_n * collar_friction * collar_mm / 2000
    ideal = force_n * lead / (2000 * math.pi)
    out: dict[str, Any] = {
        "lead_mm": lead, "mean_diameter_mm": dm, "lead_angle_deg": math.degrees(lam),
        "raise_nm": up + collar, "lower_nm": down + collar, "thread_raise_nm": up,
        "thread_lower_nm": down, "collar_nm": collar, "efficiency": ideal / (up + collar),
        "self_locking": down > 0, "holds_with_collar": down + collar > 0,
        "rpm": speed_m_s * 60000 / lead,
    }  # fmt: skip
    if nut_length_mm:
        area = math.pi * dm * pitch_mm / 2 * nut_length_mm / pitch_mm
        p = force_n / area
        slide = speed_m_s / math.sin(lam)
        ok = None if pv_limit_mpa_m_s is None else p * slide <= pv_limit_mpa_m_s
        out |= {"thread_pressure_mpa": p, "sliding_m_s": slide, "pv": p * slide, "pv_ok": ok}
    return out


def timing_belt(
    pitch_mm: float,
    z1: int,
    z2: int,
    center_mm: float,
    torque1_nm: float,
    rpm1: float,
    width_mm: float,
    allowable_n_per_mm: float,
    mass_kg_m: float = 0.1,
    stiffness_n: float | None = None,
    service_factor: float = 1.5,
) -> dict[str, Any]:
    """Synchronous belt on two pulleys. ``allowable_n_per_mm``: the maker's effective tension per
    mm of width with at least six teeth in mesh. ``stiffness_n``: force per unit strain."""
    d1, d2 = z1 * pitch_mm / math.pi, z2 * pitch_mm / math.pi
    if center_mm <= (d1 + d2) / 2:
        raise ValueError("the pulleys overlap")
    gamma = math.asin((d2 - d1) / (2 * center_mm))
    wrap = math.pi - 2 * gamma  # pulley 1
    length = 2 * center_mm * math.cos(gamma) + math.pi * (d1 + d2) / 2 + gamma * (d2 - d1)
    v = math.pi * d1 * rpm1 / 60000
    fe = 2000 * torque1_nm / d1
    small_wrap, zs = (wrap, z1) if z1 <= z2 else (2 * math.pi - wrap, z2)
    mesh = math.floor(zs * small_wrap / (2 * math.pi))
    tooth = min(1.0, max(0.2, 1 - 0.2 * (6 - mesh)))
    fc = mass_kg_m * width_mm / 10 * v * v  # mass is per 10 mm of width
    allow = allowable_n_per_mm * width_mm * tooth - fc
    pre = fe / 2 + fc
    out: dict[str, Any] = {
        "ratio": z2 / z1, "belt_length_mm": length, "belt_teeth": length / pitch_mm,
        "wrap_deg": math.degrees(wrap), "teeth_in_mesh": mesh, "belt_speed_m_s": v,
        "effective_tension_n": fe, "pretension_n": pre, "shaft_load_n": 2 * pre * math.cos(gamma),
        "allowable_n": allow, "safety": allow / (fe * service_factor) if fe else None,
        "output_rpm": rpm1 * z1 / z2, "output_torque_nm": torque1_nm * z2 / z1,
    }  # fmt: skip
    if stiffness_n:
        span = center_mm * math.cos(gamma)
        k = 2 * stiffness_n / span  # both spans act while neither is slack
        out |= {"span_stiffness_n_mm": k, "windup_deg": math.degrees(fe / k / (d2 / 2))}
    return out


def friction_belt(mu: float, wrap_deg: float, groove_deg: float = 180.0) -> dict[str, float]:
    """Capstan: largest tension ratio of a flat belt, or a V belt with its groove angle."""
    mu_eff = mu / math.sin(math.radians(groove_deg / 2))
    r = math.exp(mu_eff * math.radians(wrap_deg))
    return {"tension_ratio": r, "largest_share_transmitted": 1 - 1 / r}


def series_elastic(
    stiffness_nm_rad: float,
    motor_inertia_kg_m2: float,
    ratio: float,
    motor_torque_nm: float,
    motor_rpm: float,
    load_inertia_kg_m2: float | None = None,
    torque_nm: float | None = None,
    efficiency: float = 0.9,
    encoder_counts: int = 16384,
) -> dict[str, Any]:
    """Motor and gearbox behind a spring. All limits are at the output, with the output locked.

    A torque ``T sin ωt`` needs a spring rate ``Tω/k`` from the motor and a drive torque
    ``T |1 − ω² J/k|``; the frequency where either reaches its limit is the torque bandwidth.
    """
    j = motor_inertia_kg_m2 * ratio**2
    t_max = motor_torque_nm * ratio * efficiency
    w_max = motor_rpm * math.pi / 30 / ratio
    t = torque_nm if torque_nm is not None else t_max / 2
    if not 0 < t <= t_max:
        raise ValueError(f"the torque must be up to {t_max:.4g} N·m, the most the drive gives")
    f_speed = w_max * stiffness_nm_rad / t / (2 * math.pi)
    f_torque = math.sqrt((t_max / t + 1) * stiffness_nm_rad / j) / (2 * math.pi)
    out: dict[str, Any] = {
        "reflected_inertia_kg_m2": j, "max_torque_nm": t_max, "max_speed_rad_s": w_max,
        "locked_output_resonance_hz": math.sqrt(stiffness_nm_rad / j) / (2 * math.pi),
        "torque_nm": t, "deflection_deg": math.degrees(t / stiffness_nm_rad),
        "spring_energy_j": t * t / (2 * stiffness_nm_rad),
        "bandwidth_speed_limit_hz": f_speed, "bandwidth_torque_limit_hz": f_torque,
        "torque_bandwidth_hz": min(f_speed, f_torque),
        "torque_resolution_nm": stiffness_nm_rad * 2 * math.pi / encoder_counts,
    }  # fmt: skip
    if load_inertia_kg_m2:
        both = 1 / (1 / j + 1 / load_inertia_kg_m2)
        out["free_resonance_hz"] = math.sqrt(stiffness_nm_rad / both) / (2 * math.pi)
        # stopping the load against a rigid drive or through the spring, per rad/s of speed
        out["impact_torque_per_rad_s"] = math.sqrt(stiffness_nm_rad * load_inertia_kg_m2)
    return out
