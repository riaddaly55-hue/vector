"""Momentum-theory rotors and ducted fans, and gas-turbine cycles (ideal Brayton, turbojet).

Rotors (Leishman, Principles of Helicopter Aerodynamics, ch. 2): ideal hover power of an open
rotor is P = T^1.5 / sqrt(2 rho A). A ducted fan whose exit area is A_e = sigma A carries
thrust on the duct lip as well; with ideal flow its power is P = T^1.5 / sqrt(4 rho A sigma)
(Pereira, Hover and wind-tunnel testing of shrouded rotors, PhD thesis, Univ. Maryland 2008,
eq. 2.39), so a duct with sigma = 1 needs 1/sqrt(2) of the open-rotor power for the same thrust.

Gas turbines (Mattingly, Elements of Propulsion, ch. 5 and 7): ideal Brayton thermal efficiency
1 - pi_c^-((gamma-1)/gamma); a single-spool turbojet with component efficiencies gives specific
thrust and thrust-specific fuel consumption.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

G0 = 9.80665
RHO0 = 1.225


@dataclass(frozen=True)
class RotorHover:
    thrust_n: float
    disk_area_m2: float
    disk_loading_n_m2: float
    induced_velocity_ms: float
    ideal_power_w: float
    shaft_power_w: float
    power_loading_n_w: float


def rotor_hover(
    thrust_n: float,
    diameter_m: float,
    rotors: int = 1,
    figure_of_merit: float = 0.7,
    rho: float = RHO0,
    duct_sigma: float | None = None,
) -> RotorHover:
    """Hover power of open rotors (duct_sigma None) or ducted fans with exit-area ratio sigma."""
    if thrust_n <= 0 or diameter_m <= 0 or rotors < 1 or not 0 < figure_of_merit <= 1:
        raise ValueError("thrust, diameter, rotors and figure of merit must be positive")
    area = rotors * math.pi * diameter_m**2 / 4
    t_each = thrust_n / rotors
    a_each = area / rotors
    if duct_sigma is None:
        vi = math.sqrt(t_each / (2 * rho * a_each))
        p_each = t_each**1.5 / math.sqrt(2 * rho * a_each)
    else:
        if duct_sigma <= 0:
            raise ValueError("duct exit-area ratio must be positive")
        p_each = t_each**1.5 / math.sqrt(4 * rho * a_each * duct_sigma)
        vi = p_each / t_each  # mean velocity through the fan plane
    p_ideal = p_each * rotors
    shaft = p_ideal / figure_of_merit
    return RotorHover(thrust_n, area, thrust_n / area, vi, p_ideal, shaft, thrust_n / shaft)


def brayton_efficiency(pressure_ratio: float, gamma: float = 1.4) -> float:
    if pressure_ratio < 1:
        raise ValueError("pressure ratio must be at least 1")
    return 1 - math.pow(pressure_ratio, -(gamma - 1) / gamma)


@dataclass(frozen=True)
class Turbojet:
    specific_thrust_n_s_kg: float  # N per (kg/s) of air
    tsfc_kg_n_h: float
    fuel_air_ratio: float
    exit_velocity_ms: float
    turbine_inlet_k: float
    compressor_exit_k: float
    thermal_efficiency: float
    propulsive_efficiency: float
    air_mass_flow_kg_s: float | None
    thrust_n: float | None


def turbojet(
    pressure_ratio: float,
    turbine_inlet_k: float,
    flight_mach: float = 0.0,
    ambient_k: float = 288.15,
    eta_c: float = 0.85,
    eta_t: float = 0.90,
    eta_b: float = 0.98,
    eta_n: float = 0.98,
    fuel_lhv_j_kg: float = 43.0e6,
    thrust_n: float | None = None,
    gamma: float = 1.4,
    cp: float = 1004.5,
) -> Turbojet:
    """Single-spool turbojet, fully expanded nozzle, constant gas properties (Mattingly ch. 7)."""
    if pressure_ratio <= 1 or turbine_inlet_k <= ambient_k or flight_mach < 0:
        raise ValueError("pressure ratio > 1, turbine inlet hotter than ambient, Mach >= 0")
    g1 = (gamma - 1) / gamma
    r = cp * g1
    a0 = math.sqrt(gamma * r * ambient_k)
    v0 = flight_mach * a0
    tt0 = ambient_k * (1 + (gamma - 1) / 2 * flight_mach**2)
    pt0_p0 = (tt0 / ambient_k) ** (1 / g1)
    tt3 = tt0 * (1 + (pressure_ratio**g1 - 1) / eta_c)
    f = cp * (turbine_inlet_k - tt3) / (eta_b * fuel_lhv_j_kg - cp * turbine_inlet_k)
    if f <= 0:
        raise ValueError("turbine inlet temperature is below the compressor exit temperature")
    # turbine drives the compressor: (1+f) cp (Tt4 - Tt5) = cp (Tt3 - Tt0)
    tt5 = turbine_inlet_k - (tt3 - tt0) / (1 + f)
    tt5s = turbine_inlet_k - (turbine_inlet_k - tt5) / eta_t
    if tt5s <= 0:
        raise ValueError("turbine cannot drive the compressor at these conditions")
    pt5_pt4 = (tt5s / turbine_inlet_k) ** (1 / g1)
    pt5_p0 = pt0_p0 * pressure_ratio * pt5_pt4
    if pt5_p0 <= 1:
        raise ValueError("no pressure left for the nozzle at these conditions")
    t9s = tt5 * (1 / pt5_p0) ** g1
    v9 = math.sqrt(2 * cp * eta_n * (tt5 - t9s))
    spec = (1 + f) * v9 - v0
    if spec <= 0:
        raise ValueError("no net thrust at these conditions")
    tsfc = f / spec * 3600
    ke = 0.5 * ((1 + f) * v9**2 - v0**2)
    eta_th = ke / (f * fuel_lhv_j_kg)
    eta_p = spec * v0 / ke if v0 > 0 else 0.0
    mdot = thrust_n / spec if thrust_n else None
    return Turbojet(spec, tsfc, f, v9, turbine_inlet_k, tt3, eta_th, eta_p, mdot, thrust_n)


def hover_endurance_min(
    battery_wh: float,
    mass_kg: float,
    diameter_m: float,
    rotors: int,
    figure_of_merit: float = 0.65,
    drive_efficiency: float = 0.8,
    usable: float = 0.8,
    rho: float = RHO0,
) -> float:
    """Hover time of an electric multirotor from momentum theory."""
    h = rotor_hover(mass_kg * G0, diameter_m, rotors, figure_of_merit, rho)
    return battery_wh * usable / (h.shaft_power_w / drive_efficiency) * 60
