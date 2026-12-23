"""Actuator and machine-element tools (``vector.actuators``; Directive #6 M3).

All R0, ``actuator.model``: pure computation on validated, bounded numbers. Methods, sources,
checks and what is not confirmed: docs/actuators.md.
"""

from __future__ import annotations

import asyncio
import math
from collections.abc import Awaitable, Callable
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from vector.actuators import gears, linear, mech, motor, servo
from vector.tools.base import Args, Out, Tool, ToolContext, define
from vector.tools.models import Limits, ToolError

CAP = "actuator.model"
Num = Annotated[float, Field(allow_inf_nan=False)]
Points = list[tuple[float, float]]
NOTE = "Sizing calculation, not a certified rating."


class ActuatorOut(Out):
    tool: str
    data: dict[str, Any]
    text: str


def _f(lo: float, hi: float, default: Any = ..., doc: str | None = None) -> Any:
    return Field(default, ge=lo, le=hi, description=doc)


# ---- motors and servo axes


class MotorArgs(Args):
    """Brushed or brushless DC motor, from the maker's data sheet."""

    voltage_v: Num = _f(0.5, 1000)
    resistance_ohm: Num = _f(1e-4, 1e4, doc="terminal (phase to phase) at 25 °C")
    kt_nm_a: Num = _f(1e-5, 100, doc="torque constant, N·m/A")
    no_load_a: Num = _f(1e-4, 1000)
    r_housing_ambient: Num = _f(0.01, 200, 5.0, "K/W")
    r_winding_housing: Num = _f(0.01, 200, 2.0, "K/W")
    winding_max_c: Num = _f(50, 250, 125.0)
    inertia_kg_m2: Num = _f(1e-10, 10, 1e-5)
    tau_winding_s: Num = _f(0.5, 5000, 30.0)
    tau_motor_s: Num = _f(5, 50000, 600.0)
    max_speed_rpm: Num | None = _f(10, 300000, None)

    def motor(self) -> motor.Motor:
        names = motor.Motor.__dataclass_fields__
        return motor.Motor(**{k: v for k, v in self.model_dump().items() if k in names})


class MotorRunArgs(MotorArgs):
    load_nm: Num | None = _f(0, 1e4, None, "load torque at the motor shaft")
    ambient_c: Num = _f(-40, 100, 25.0)
    heating_s: Num = _f(0, 20000, 0.0, "show the winding heating up over this time")


def _motor(a: MotorRunArgs) -> tuple[dict[str, Any], str]:
    d = motor.analyse(a.motor(), a.load_nm, a.ambient_c, a.heating_s)
    c, n = d["characteristics"], d["nominal"]
    text = (
        f"No load {c['no_load_rpm']:.0f} rpm, stall {c['stall_torque_nm']:.3g} N·m at "
        f"{c['stall_current_a']:.3g} A, best efficiency {c['max_efficiency']:.0%}; continuous "
        f"{n['torque_nm']:.3g} N·m at {n['speed_rpm']:.0f} rpm and {n['current_a']:.3g} A."
    )
    if load := d.get("load"):
        temp = load["winding_c"]
        text += (
            f" At {load['torque_nm']:g} N·m: {load['speed_rpm']:.0f} rpm, {load['current_a']:.3g} A"
            f", efficiency {load['efficiency']:.0%}, winding "
            + (f"{temp:.0f} °C" if temp is not None else "runs away")
            + (" (continuous)." if load["continuous_ok"] else " (not continuous).")
            if load["reachable"]
            else f" {load['torque_nm']:g} N·m is above the stall torque: the motor does not turn."
        )
    d["assumed"] = [
        "constant no-load current: iron loss at high speed is underestimated",
        "sinusoidal or block commutation loss and controller loss are not included",
    ]
    return d, text


class ServoArgs(Args):
    """Rotary axis: a trapezoidal move of motor + gearbox + load."""

    motor: MotorArgs
    ratio: Num = _f(1, 1000, 50.0, "motor turns per output turn")
    efficiency: Num = _f(0.2, 1, 0.8)
    gear_inertia_kg_m2: Num = _f(0, 1, 0.0, "at the motor shaft")
    load_inertia_kg_m2: Num = _f(0, 1e5, 0.1, "at the output")
    friction_nm: Num = _f(0, 1e5, 0.0, "at the output")
    gravity_nm: Num = _f(-1e5, 1e5, 0.0, "constant, at the output, against the move")
    angle_deg: Num = _f(-36000, 36000, 90.0)
    time_s: Num = _f(0.01, 60, 1.0)
    dwell_s: Num = _f(0, 60, 0.5)
    ramp: Num = _f(0.05, 0.5, 1 / 3, "share of the move spent accelerating")
    bandwidth_hz: Num = _f(0.5, 100, 8.0, "position loop")
    current_limit_a: Num | None = _f(1e-3, 1e4, None)
    ambient_c: Num = _f(-40, 100, 25.0)


def _servo(a: ServoArgs) -> tuple[dict[str, Any], str]:
    if a.angle_deg == 0:
        raise ValueError("the move angle must not be zero")
    m = a.motor.motor()
    ax = servo.Axis(
        a.ratio,
        a.efficiency,
        a.gear_inertia_kg_m2,
        a.load_inertia_kg_m2,
        a.friction_nm,
        a.gravity_nm,
    )
    mv = servo.Move(a.angle_deg, a.time_s, a.dwell_s, a.ramp)
    size = servo.size(m, ax, mv, a.ambient_c, a.current_limit_a)
    sim = servo.simulate(m, ax, mv, a.bandwidth_hz, a.current_limit_a)
    bad = [k for k, ok in size["checks"].items() if not ok]
    margin = size["current_margin"]
    text = (
        f"{a.angle_deg:g}° in {a.time_s:g} s through {a.ratio:g}:1: peak "
        f"{size['peak_motor_torque_nm']:.3g} N·m and {size['peak_motor_rpm']:.0f} rpm at the "
        f"motor, RMS {size['rms_current_a']:.3g} A"
        + (f" ({margin:.2f}× margin to the continuous current)" if margin else "")
        + f", {size['voltage_needed_v']:.3g} V needed. "
        + (
            f"Not feasible, limit exceeded: {', '.join(bad)}. "
            if bad
            else "Current, voltage, heat and speed are fine. "
        )
        + f"Simulated loop: largest error {sim['max_error_deg']:.3g}°, overshoot "
        f"{sim['overshoot_deg']:.2g}°"
        + (
            f"; the drive is at its limit for {sim['saturated_share']:.0%} of the time."
            if sim["saturated_share"] >= 0.01
            else "."
        )
    )
    return {
        "size": size,
        "simulation": sim,
        "assumed": [
            "voltage and energy with the winding resistance at its working temperature",
            "the simulated loop uses the cold resistance and has no gear loss in the axis itself "
            "(only in the feed-forward); play and elasticity are not included",
        ],
    }, text


# ---- gears


def _outline(
    z: int, module: float, alpha_deg: float = 20.0, x: float = 0.0, internal: bool = False
) -> Points:
    pts = gears.outline(z, module, alpha_deg, x, internal)
    return [(round(p, 4), round(q, 4)) for p, q in pts]


class GearArgs(Args):
    """External involute gear pair, ISO 6336 rating (steel), optional AGMA 2001 comparison."""

    z1: int = Field(ge=8, le=200, description="pinion teeth")
    z2: int = Field(ge=8, le=1000, description="wheel teeth")
    module_mm: Num = _f(0.3, 50, doc="normal module")
    face_width_mm: Num = _f(1, 1000)
    torque_nm: Num = _f(1e-4, 1e7, doc="at the pinion")
    rpm: Num = _f(0.1, 30000, doc="of the pinion")
    helix_deg: Num = _f(0, 40, 0.0)
    pressure_angle_deg: Num = _f(14.5, 30, 20.0)
    x1: Num = _f(-1, 1.5, 0.0, "profile shift of the pinion")
    x2: Num = _f(-1, 1.5, 0.0)
    material: Literal["case_hardened", "through_hardened", "normalized"] = "case_hardened"
    hardness: Num = _f(
        110, 800, 700.0, "case 660-800 HV, through-hardened 200-360 HV, normalized 110-210 HBW"
    )
    application_factor: Num = _f(1, 3, 1.25, "KA")
    face_load_factor: Num = _f(1, 4, 1.3, "KHβ, from shaft and housing stiffness")
    quality: int = Field(default=6, ge=3, le=12, description="ISO 1328 grade")
    life_h: Num = _f(1, 200000, 20000.0)
    oil_viscosity_40c: Num = _f(10, 1000, 220.0)
    agma_j: tuple[Num, Num] | None = Field(
        default=None, description="AGMA geometry factors J of pinion and gear, from the charts"
    )


def _gears(a: GearArgs) -> tuple[dict[str, Any], str]:
    g = gears.GearPair(
        a.z1, a.z2, a.module_mm, a.face_width_mm, a.pressure_angle_deg, a.helix_deg, a.x1, a.x2
    )
    mat = gears.GearMaterial(a.material, a.hardness)
    d = gears.iso6336(
        g,
        a.torque_nm,
        a.rpm,
        mat,
        mat,
        ka=a.application_factor,
        khb=a.face_load_factor,
        quality=a.quality,
        hours=a.life_h,
        visc40=a.oil_viscosity_40c,
    )
    geo = d["geometry"]
    if a.x1 < geo["undercut_x1"]:
        d["assumed"].append(
            f"the pinion is undercut: it needs a profile shift of {geo['undercut_x1']:.2f} or more"
        )
    mt = a.module_mm / math.cos(math.radians(a.helix_deg))
    alpha_t = geo["alpha_t"]
    d["outlines"] = {
        "pinion_mm": _outline(a.z1, mt, alpha_t, a.x1),
        "wheel_mm": _outline(a.z2, mt, alpha_t, a.x2),
    }
    p, w = d["gears"]
    text = (
        f"{a.z1}/{a.z2} teeth, module {a.module_mm:g}: centre distance "
        f"{geo['center_distance']:.3f} mm, contact ratio {geo['eps_alpha']:.2f}. Pitting safety "
        f"{p['SH']:.2f}/{w['SH']:.2f}, root bending safety {p['SF']:.2f}/{w['SF']:.2f} "
        f"(pinion/wheel, ISO 6336 method B/C, {a.life_h:g} h); weakest: {d['weakest']}."
    )
    if not d["kv_in_range"]:
        text += (
            " Warning: this speed is beyond the range of the dynamic-factor method (ISO 6336-1 "
            "method C), so the safeties need a method B analysis."
        )
    if a.agma_j:
        if a.helix_deg or a.material == "case_hardened":
            raise ValueError("the AGMA comparison covers spur gears of through-hardened steel")
        if min(a.agma_j) < 0.1 or max(a.agma_j) > 0.7:
            raise ValueError("J must be within 0.1-0.7")
        hb = a.hardness if a.material == "normalized" else 0.95 * a.hardness
        r = gears.agma(
            a.z1,
            a.z2,
            25.4 / a.module_mm,
            a.face_width_mm / 25.4,
            a.torque_nm * a.rpm * math.pi / 30 / 745.7,
            a.rpm,
            j_p=a.agma_j[0],
            j_g=a.agma_j[1],
            hb_p=hb,
            hb_g=hb,
            lewis_p=gears.lewis(a.z1),
            lewis_g=gears.lewis(a.z2),
            cycles_p=a.life_h * 60 * a.rpm,
            ko=a.application_factor,
            alpha_deg=a.pressure_angle_deg,
        )
        d["agma"] = r
        text += (
            f" AGMA 2001: SF {r['gears'][0]['SF']:.2f}/{r['gears'][1]['SF']:.2f}, "
            f"SH {r['gears'][0]['SH']:.2f}/{r['gears'][1]['SH']:.2f} (quality Qv 6, "
            "90 % reliability)."
        )
    return d, text


class PlanetaryArgs(Args):
    sun: int = Field(ge=8, le=200, description="teeth")
    planet: int = Field(ge=8, le=200, description="teeth")
    planets: int = Field(default=3, ge=2, le=8)
    module_mm: Num = _f(0.2, 50, 1.0)
    fixed: Literal["ring", "sun", "carrier"] = "ring"
    input: Literal["sun", "ring", "carrier"] = "sun"
    torque_nm: Num = _f(1e-5, 1e7, 1.0, "at the input")
    rpm: Num = _f(0.1, 100000, 1000.0, "of the input")
    mesh_efficiency: Num = _f(0.8, 0.999, 0.985)
    load_sharing: Num = _f(1, 3, 1.15, "load on the most loaded planet / mean")


def _planetary(a: PlanetaryArgs) -> tuple[dict[str, Any], str]:
    ring = a.sun + 2 * a.planet
    d = gears.planetary(
        a.sun,
        a.planet,
        ring,
        a.planets,
        a.fixed,
        a.input,
        a.module_mm,
        a.torque_nm,
        a.rpm,
        a.mesh_efficiency,
        a.load_sharing,
    )
    m = a.module_mm
    d |= {
        "teeth": {"sun": a.sun, "planet": a.planet, "ring": ring},
        "planets": a.planets,
        "outlines": {
            "sun_mm": _outline(a.sun, m),
            "planet_mm": _outline(a.planet, m),
            "ring_mm": _outline(ring, m, internal=True),
        },
    }
    out = abs(d["torque_nm"][d["output"]])
    bad = [] if d["assembles"] else [f"(sun + ring) is not divisible by {a.planets}"]
    if not d["planets_fit"]:
        bad.append("neighbouring planets collide")
    text = (
        f"Sun {a.sun}, planets {a.planets} × {a.planet}, ring {ring}: ratio {d['ratio']:.4g} "
        f"({a.input} in, {d['output']} out, {a.fixed} fixed), efficiency {d['efficiency']:.1%}, "
        f"output {out:.4g} N·m at {d['rpm'][d['output']]:.4g} rpm, tooth force "
        f"{d['tooth_force_n']:.4g} N."
        + (f" Cannot be built: {'; '.join(bad)}." if bad else " Assembles with equal spacing.")
    )
    return d, text


class CycloidalArgs(Args):
    lobes: int = Field(ge=3, le=119, description="of the disc = reduction ratio")
    pin_circle_d_mm: Num = _f(5, 2000)
    pin_d_mm: Num = _f(0.3, 200)
    eccentricity_mm: Num = _f(0.01, 50)
    width_mm: Num = _f(0.5, 500, 8.0, "of one disc")
    discs: Literal[1, 2, 3] = 2
    torque_nm: Num = _f(1e-3, 1e7, 10.0, "at the output")
    rpm: Num = _f(0.1, 30000, 1500.0, "of the input")
    output_pins: int = Field(default=8, ge=3, le=40)
    output_circle_d_mm: Num | None = _f(1, 2000, None)


def _cycloidal(a: CycloidalArgs) -> tuple[dict[str, Any], str]:
    d = gears.cycloidal(
        a.lobes,
        a.pin_circle_d_mm,
        a.pin_d_mm,
        a.eccentricity_mm,
        a.width_mm,
        a.torque_nm,
        a.rpm,
        a.discs,
        a.output_pins,
        a.output_circle_d_mm,
    )
    d |= {"pin_circle_d_mm": a.pin_circle_d_mm, "pin_d_mm": a.pin_d_mm}
    d |= {"eccentricity_mm": a.eccentricity_mm, "lobes": a.lobes, "discs": a.discs}
    text = (
        f"{a.lobes} lobes in {d['ring_pins']} pins: ratio {a.lobes}:1, reversed; output "
        f"{abs(d['output_rpm']):.4g} rpm. {d['loaded_pins']} pins carry load, at most "
        f"{d['max_pin_force_n']:.4g} N and {d['pin_pressure_mpa']:.0f} MPa contact pressure; "
        f"largest output-pin force {d['max_output_pin_force_n']:.4g} N."
    )
    return d, text


class HarmonicArgs(Args):
    """Strain-wave (harmonic) gear from the maker's rated values."""

    flex_teeth: int = Field(ge=20, le=700, description="even; ratio = teeth / 2")
    rated_torque_nm: Num = _f(0.01, 1e5)
    rated_rpm: Num = _f(100, 10000, 2000.0, "input speed of the rating")
    rated_life_h: Num = _f(100, 100000, 7000.0)
    segments: list[tuple[Num, Num, Num]] = Field(
        min_length=1, max_length=40, description="[output N·m, output rpm, seconds] of one cycle"
    )
    average_torque_limit_nm: Num | None = _f(0.01, 1e5, None)
    peak_torque_limit_nm: Num | None = _f(0.01, 1e5, None)
    stiffness: tuple[Num, Num, Num, Num, Num] | None = Field(
        default=None, description="K1, K2, K3 in N·m/rad and break torques T1, T2 in N·m"
    )
    torque_nm: Num | None = _f(0, 1e5, None, "for the wind-up angle; needs stiffness")

    @model_validator(mode="after")
    def _ok(self) -> HarmonicArgs:
        if self.flex_teeth % 2:
            raise ValueError("flex_teeth must be even (two waves)")
        if any(abs(q) > 1e6 or abs(n) > 1e4 or not 0 < t <= 1e6 for q, n, t in self.segments):
            raise ValueError("segments need torque, output rpm and a positive time in range")
        s = self.stiffness
        if s and (min(s) <= 0 or s[4] < s[3]):
            raise ValueError("stiffness needs positive K1-K3 and T1 <= T2")
        return self


def _harmonic(a: HarmonicArgs) -> tuple[dict[str, Any], str]:
    torque = a.torque_nm if a.torque_nm is not None else max(abs(s[0]) for s in a.segments)
    d = gears.harmonic(
        a.flex_teeth,
        a.rated_torque_nm,
        a.rated_rpm,
        a.rated_life_h,
        list(a.segments),
        a.average_torque_limit_nm,
        a.peak_torque_limit_nm,
        a.stiffness,
        torque,
    )
    life = d["life_h"]
    text = (
        f"{a.flex_teeth}/{a.flex_teeth + 2} teeth: ratio {-d['ratio']:.4g}:1, reversed. Cubic mean "
        f"torque {d['average_torque_nm']:.4g} N·m, mean input {d['average_input_rpm']:.0f} rpm, "
        + (f"wave-generator bearing life {life:.0f} h" if life else "no load, no life limit")
    )
    if "windup_arcmin" in d:
        text += f", wind-up {d['windup_arcmin']:.2f}′ at {torque:g} N·m"
    bad = [
        n for n, k in (("mean torque", "average_ok"), ("peak torque", "peak_ok")) if d[k] is False
    ]
    return d, text + (f". Above the limit: {', '.join(bad)}." if bad else ".")


# ---- linear and elastic drives

Mount = Literal["fixed-fixed", "fixed-supported", "supported-supported", "fixed-free"]


class BallScrewArgs(Args):
    diameter_mm: Num = _f(2, 300)
    lead_mm: Num = _f(0.5, 200)
    root_mm: Num = _f(1, 300)
    dynamic_load_n: Num = _f(10, 1e7, doc="basic dynamic load rating Ca")
    force_n: Num = _f(0.1, 1e7)
    speed_m_s: Num = _f(0.0001, 10)
    length_mm: Num = _f(10, 20000, doc="unsupported")
    mount: Mount = "fixed-supported"
    ball_circle_mm: Num | None = _f(2, 320, None)
    load_factor: Num = _f(1, 5, 1.2)
    preload_n: Num = _f(0, 1e6, 0.0)

    @model_validator(mode="after")
    def _ok(self) -> BallScrewArgs:
        if self.root_mm >= self.diameter_mm:
            raise ValueError("root_mm must be below diameter_mm")
        return self


def _ball_screw(a: BallScrewArgs) -> tuple[dict[str, Any], str]:
    d = linear.ball_screw(
        a.diameter_mm,
        a.lead_mm,
        a.root_mm,
        a.dynamic_load_n,
        a.force_n,
        a.speed_m_s,
        a.length_mm,
        a.mount,
        a.ball_circle_mm,
        load_factor=a.load_factor,
        preload_n=a.preload_n,
    )
    bad = [k.replace("_", " ") for k, ok in d["checks"].items() if not ok]
    text = (
        f"{d['torque_nm']:.4g} N·m at {d['rpm']:.0f} rpm, efficiency {d['efficiency']:.0%}, life "
        f"{d['life_h']:.0f} h ({d['life_km']:.0f} km). Permissible: {d['permissible_axial_n']:.0f} "
        f"N axial, {d['permissible_rpm']:.0f} rpm. "
        + (f"Not permissible: {', '.join(bad)}." if bad else "Within its limits.")
    )
    d |= {"diameter_mm": a.diameter_mm, "lead_mm": a.lead_mm, "length_mm": a.length_mm}
    return d, text


class LeadScrewArgs(Args):
    major_mm: Num = _f(1, 300)
    pitch_mm: Num = _f(0.2, 100)
    starts: int = Field(default=1, ge=1, le=12)
    force_n: Num = _f(0.01, 1e7)
    friction: Num = _f(0.01, 0.6, 0.12)
    thread_half_angle_deg: Num = _f(0, 30, 15.0, "0 square, 15 ISO trapezoidal, 14.5 Acme")
    collar_mm: Num = _f(0, 500, 0.0, "mean collar diameter")
    collar_friction: Num = _f(0, 0.6, 0.0)
    speed_m_s: Num = _f(0, 5, 0.0)
    nut_length_mm: Num | None = _f(1, 1000, None)
    pv_limit_mpa_m_s: Num | None = _f(0.001, 100, None)

    @model_validator(mode="after")
    def _ok(self) -> LeadScrewArgs:
        if self.pitch_mm >= self.major_mm:
            raise ValueError("pitch_mm must be below major_mm")
        return self


def _lead_screw(a: LeadScrewArgs) -> tuple[dict[str, Any], str]:
    d = linear.lead_screw(**a.model_dump())
    d |= {"diameter_mm": a.major_mm, "length_mm": 12 * a.major_mm}
    text = (
        f"Raise {d['raise_nm']:.4g} N·m, lower {d['lower_nm']:.4g} N·m, efficiency "
        f"{d['efficiency']:.1%}; the thread is {'' if d['self_locking'] else 'not '}self-locking."
    )
    if "pv" in d:
        text += f" Thread pressure {d['thread_pressure_mpa']:.3g} MPa, PV {d['pv']:.3g} MPa·m/s."
    return d, text


class BeltArgs(Args):
    pitch_mm: Num = _f(1, 50)
    z1: int = Field(ge=6, le=400, description="teeth of the driving pulley")
    z2: int = Field(ge=6, le=400)
    center_mm: Num = _f(5, 20000)
    torque_nm: Num = _f(1e-4, 1e5, doc="at the driving pulley")
    rpm: Num = _f(0.1, 50000)
    width_mm: Num = _f(1, 500)
    allowable_n_per_mm: Num = _f(0.1, 1000, doc="the maker's effective tension per mm of width")
    mass_kg_m: Num = _f(0.001, 10, 0.03, "per metre and 10 mm of width")
    stiffness_n: Num | None = _f(1, 1e9, None, "force per unit strain")
    service_factor: Num = _f(1, 5, 1.5)


def _belt(a: BeltArgs) -> tuple[dict[str, Any], str]:
    d = linear.timing_belt(
        a.pitch_mm,
        a.z1,
        a.z2,
        a.center_mm,
        a.torque_nm,
        a.rpm,
        a.width_mm,
        a.allowable_n_per_mm,
        a.mass_kg_m,
        a.stiffness_n,
        a.service_factor,
    )
    d |= {"d1_mm": a.z1 * a.pitch_mm / math.pi, "d2_mm": a.z2 * a.pitch_mm / math.pi}
    d["center_mm"] = a.center_mm
    text = (
        f"Belt {d['belt_length_mm']:.1f} mm ({d['belt_teeth']:.1f} teeth), {d['teeth_in_mesh']} "
        f"teeth in mesh on the small pulley, {d['effective_tension_n']:.4g} N effective tension, "
        f"safety {d['safety']:.2f} with service factor {a.service_factor:g}; output "
        f"{d['output_torque_nm']:.4g} N·m at {d['output_rpm']:.4g} rpm."
    )
    if abs(d["belt_teeth"] - round(d["belt_teeth"])) > 0.05:
        text += " Belts come in whole teeth: adjust the centre distance."
    return d, text


class SeaArgs(Args):
    """Series-elastic actuator: motor and gearbox behind a torsion spring."""

    stiffness_nm_rad: Num = _f(0.01, 1e6)
    motor_inertia_kg_m2: Num = _f(1e-9, 1)
    ratio: Num = _f(1, 1000)
    motor_torque_nm: Num = _f(1e-5, 1e4, doc="peak")
    motor_rpm: Num = _f(1, 200000)
    load_inertia_kg_m2: Num | None = _f(1e-7, 1e5, None)
    torque_nm: Num | None = _f(1e-4, 1e6, None, "output amplitude for the bandwidth")
    efficiency: Num = _f(0.2, 1, 0.9)
    encoder_counts: int = Field(default=16384, ge=100, le=2**27)


def _sea(a: SeaArgs) -> tuple[dict[str, Any], str]:
    d = linear.series_elastic(**a.model_dump())
    text = (
        f"At most {d['max_torque_nm']:.4g} N·m; at {d['torque_nm']:.4g} N·m the spring "
        f"turns {d['deflection_deg']:.3g}° and stores {d['spring_energy_j']:.3g} J. "
        f"Torque bandwidth {d['torque_bandwidth_hz']:.3g} Hz, "
        f"resolution {d['torque_resolution_nm']:.3g} N·m."
    )
    return d, text


# ---- shafts, bearings and small elements


class ShaftArgs(Args):
    """Stepped shaft on two bearings; positions in mm from the left end."""

    segments: list[tuple[Num, Num]] = Field(
        min_length=1, max_length=20, description="[length, diameter] in mm, left to right"
    )
    bearings: tuple[Num, Num]
    loads: list[tuple[Num, Num, Num]] = Field(
        min_length=1, max_length=20, description="[x mm, Fy N, Fz N]"
    )
    torque_nm: Num = _f(0, 1e6, 0.0)
    torque_span: tuple[Num, Num] | None = Field(default=None, description="mm; default: all")
    fillet_mm: Num = _f(0.05, 50, 1.0)
    sut_mpa: Num = _f(200, 2000, 700.0)
    sy_mpa: Num = _f(100, 1900, 500.0)
    finish: Literal["ground", "machined", "hot_rolled", "forged"] = "machined"
    reliability: Num = _f(0.5, 0.9999, 0.99, "0.5, 0.9, 0.95, 0.99, 0.999 or 0.9999")

    @model_validator(mode="after")
    def _ok(self) -> ShaftArgs:
        if any(not (0.1 <= s <= 5000 and 0.5 <= d <= 1000) for s, d in self.segments):
            raise ValueError("segments need a length of 0.1-5000 mm and a diameter of 0.5-1000 mm")
        if any(abs(v) > 1e7 for row in self.loads for v in row):
            raise ValueError("a load is out of range")
        length = sum(s for s, _ in self.segments)
        if self.bearings[1] - self.bearings[0] < length / 200:
            raise ValueError("the bearings need a distance of at least 0.5 % of the shaft length")
        if self.reliability not in (0.5, 0.9, 0.95, 0.99, 0.999, 0.9999):
            raise ValueError("reliability must be 0.5, 0.9, 0.95, 0.99, 0.999 or 0.9999")
        if self.sy_mpa >= self.sut_mpa:
            raise ValueError("the yield strength must be below the ultimate strength")
        return self


def _shaft(a: ShaftArgs) -> tuple[dict[str, Any], str]:
    d = mech.shaft(
        list(a.segments),
        a.bearings,
        list(a.loads),
        a.torque_nm,
        a.torque_span,
        a.fillet_mm,
        a.sut_mpa,
        a.sy_mpa,
        a.finish,
        a.reliability,
    )
    d |= {"segments": a.segments, "bearings_mm": a.bearings, "loads": a.loads}
    if d["min_goodman"] is None:
        raise ValueError("the shaft carries no bending moment and no torque")
    r = d["reactions_n"]
    crit = d["critical_speed_rpm"]
    text = (
        f"Bearing loads {r[0]:.4g} N and {r[1]:.4g} N; largest moment {d['max_moment_nm']:.4g} "
        f"N·m, deflection {d['max_deflection_mm']:.3g} mm. Fatigue safety (Goodman) "
        f"{d['min_goodman']:.2f}, yield safety {d['min_yield']:.2f}"
        + (f"; first critical speed about {crit:.0f} rpm." if crit else ".")
    )
    d["assumed"] = [
        "rotating shaft with fully reversed bending and steady torque",
        "keyways, press fits and threads are not included: add their notch factors",
        "critical speed: first bending mode, loads counted as masses, rigid bearings",
        "keep plain sections that are only checked for the highest stress free of notches",
    ]
    return d, text


class BearingArgs(Args):
    """Rolling bearing life, ISO 281, from the catalogue ratings."""

    kind: Literal["ball", "roller"] = "ball"
    dynamic_load_n: Num = _f(10, 1e8, doc="C")
    static_load_n: Num = _f(10, 1e8, doc="C0")
    radial_n: Num = _f(0, 1e8)
    axial_n: Num = _f(0, 1e8, 0.0)
    rpm: Num = _f(0.1, 200000, 1000.0)
    f0: Num = _f(5, 20, 14.0, "calculation factor of the bearing, from the catalogue")
    reliability: Literal[90, 95, 96, 97, 98, 99] = 90
    mean_diameter_mm: Num | None = _f(1, 5000, None)
    viscosity_mm2_s: Num | None = _f(0.5, 5000, None, "of the oil at operating temperature")
    contamination: Num = _f(0.01, 1, 0.5, "eC: 1 very clean, 0.5 normal, 0.1 dirty")
    target_h: Num | None = _f(1, 1e7, None)


def _bearing(a: BearingArgs) -> tuple[dict[str, Any], str]:
    d = mech.bearing(
        a.dynamic_load_n,
        a.static_load_n,
        a.radial_n,
        a.axial_n,
        a.rpm,
        kind=a.kind,
        f0=a.f0,
        reliability=a.reliability,
        mean_diameter_mm=a.mean_diameter_mm,
        visc_mm2_s=a.viscosity_mm2_s,
        ec=a.contamination,
        target_h=a.target_h,
    )
    text = (
        f"Equivalent load {d['equivalent_load_n']:.4g} N, L10 {d['L10_mrev']:.4g} million turns = "
        f"{d['L10_h']:.4g} h at {a.rpm:g} rpm; at {a.reliability} % reliability "
        + ("with lubrication " if d["aISO"] else "")
        + f"{d['life_h']:.4g} h. Static safety {d['static_safety']:.2f}."
    )
    if a.target_h:
        text += f" For {a.target_h:g} h: C of at least {d['needed_C_n']:.4g} N."
    if "warning" in d:
        text += f" {d['warning']}."
    return d, text


class _El(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class KeySpec(_El):
    """Parallel key, DIN 6885 size from the shaft."""

    kind: Literal["key"]
    shaft_mm: Num = _f(6.01, 110)
    torque_nm: Num = _f(0.001, 1e6)
    length_mm: Num = _f(3, 500)
    yield_mpa: Num = _f(50, 2000, 235.0, "of the weakest of key, shaft and hub")


class CouplingSpec(_El):
    """Coupling check against the maker's limits."""

    kind: Literal["coupling"]
    torque_nm: Num = _f(1e-4, 1e7)
    rated_nm: Num = _f(1e-4, 1e7)
    service_factor: Num = _f(1, 6, 1.5)
    stiffness_nm_rad: Num | None = _f(0.01, 1e9, None)
    j1: Num | None = _f(1e-9, 1e5, None, "inertia kg·m² before the coupling")
    j2: Num | None = _f(1e-9, 1e5, None)
    parallel_mm: Num = _f(0, 50, 0.0)
    allowed_parallel_mm: Num | None = _f(0.001, 50, None)
    angular_deg: Num = _f(0, 45, 0.0)
    allowed_angular_deg: Num | None = _f(0.01, 45, None)


class JointSpec(_El):
    """Universal (Cardan) joint."""

    kind: Literal["universal_joint"]
    angle_deg: Num = _f(0, 60)
    rpm: Num = _f(0.1, 20000, 1000.0)


class CableSpec(_El):
    """Cable over guides or in a Bowden sheath."""

    kind: Literal["cable"]
    diameter_mm: Num = _f(0.1, 100)
    tension_n: Num = _f(0.01, 1e7)
    length_mm: Num = _f(1, 1e6)
    wrap_deg: Num = _f(0, 3600, 90.0, "sum of all bends")
    friction: Num = _f(0, 0.8, 0.1)
    pulley_mm: Num | None = _f(1, 5000, None)
    wire_mm: Num | None = _f(0.01, 20, None)
    breaking_n: Num | None = _f(0.1, 1e8, None)
    pretension_n: Num = _f(0, 1e6, 0.0)


class BellowsSpec(_El):
    """Folding protective bellows (geometry only)."""

    kind: Literal["bellows"]
    inner_mm: Num = _f(1, 5000)
    outer_mm: Num = _f(2, 6000)
    stroke_mm: Num = _f(0.5, 20000)
    wall_mm: Num = _f(0.05, 20, 1.0)
    max_fold_angle_deg: Num = _f(5, 150, 70.0)
    compressed_length_mm: Num | None = _f(1, 20000, None)


class ElementArgs(Args):
    element: Annotated[
        KeySpec | CouplingSpec | JointSpec | CableSpec | BellowsSpec, Field(discriminator="kind")
    ]


def _element(a: ElementArgs) -> tuple[dict[str, Any], str]:
    e = a.element
    d: dict[str, Any]
    if isinstance(e, KeySpec):
        d = {**mech.key(e.shaft_mm, e.torque_nm, e.length_mm, e.yield_mpa)}
        text = (
            f"Key {d['width_mm']:g}×{d['height_mm']:g}×{e.length_mm:g} mm: shear safety "
            f"{d['n_shear']:.2f}, bearing safety {d['n_bearing']:.2f}."
        )
    elif isinstance(e, CouplingSpec):
        d = mech.coupling(**e.model_dump(exclude={"kind"}))
        ok, used = d["torque_ok"] and d["misalignment_ok"] is not False, d["misalignment_used"]
        part = "misalignment not checked (no limit given)"
        if used is not None:
            part = f"misalignment {used:.0%} used"
        text = (
            f"Design torque {d['design_torque_nm']:.4g} N·m = {d['utilisation']:.0%} of the "
            f"rating, {part}: {'suitable' if ok else 'not suitable'}."
        )
    elif isinstance(e, JointSpec):
        d = mech.universal_joint(e.angle_deg, e.rpm)
        text = (
            f"At {e.angle_deg:g}° the output speed swings between {d['min_ratio']:.4f} and "
            f"{d['max_ratio']:.4f} of the input twice per turn; largest angle error "
            f"{d['max_angle_error_deg']:.2f}°."
        )
    elif isinstance(e, CableSpec):
        d = mech.cable_drive(**e.model_dump(exclude={"kind"}))
        text = (
            f"{e.tension_n:g} N in gives {d['output_tension_n']:.4g} N out ({d['efficiency']:.0%}) "
            f"after {e.wrap_deg:g}° of bends; the cable stretches {d['stretch_mm']:.3g} mm"
            + (f", breaking safety {d['safety']:.1f}." if "safety" in d else ".")
        )
    else:
        if e.outer_mm <= e.inner_mm:
            raise ValueError("outer_mm must be above inner_mm")
        d = mech.bellows(**e.model_dump(exclude={"kind"}))
        text = (
            f"{d['folds']} folds: {d['closed_length_mm']:.4g} mm closed, {d['open_length_mm']:.4g} "
            f"mm open, moving {d['air_moved_l']:.3g} l of air."
        )
        if d["fits"] is not None:
            text += " It fits." if d["fits"] else " It does not fit when compressed."
    return {"kind": e.kind, **d}, text


# ---- registration


def _finite(x: Any) -> bool:
    if isinstance(x, float):
        return math.isfinite(x)
    if isinstance(x, dict):
        return all(map(_finite, x.values()))
    if isinstance(x, list | tuple):
        return all(map(_finite, x))
    return True


Model = Callable[[Any], tuple[dict[str, Any], str]]


def _handler(tid: str, fn: Model) -> Callable[[Any, ToolContext], Awaitable[Any]]:
    async def handle(a: Any, _ctx: ToolContext) -> ActuatorOut:
        try:
            data, text = await asyncio.to_thread(fn, a)
        except (ValueError, OverflowError, ZeroDivisionError) as exc:
            raise ToolError("invalid_params", str(exc) or "outside the model") from exc
        if not _finite(data):
            raise ToolError("invalid_params", "these values give no finite result")
        return ActuatorOut(tool=tid, data=data, text=f"{text} {NOTE}")

    return handle


_TOOLS: list[tuple[str, str, str, type[Args], Model]] = [
    ("motor", "DC motor analysis",
     "Brushed or brushless DC motor from data-sheet values: torque, speed, current, power and "
     "efficiency curves, continuous torque and winding temperature.", MotorRunArgs, _motor),
    ("servo", "Servo axis sizing",
     "Size a rotary servo axis (motor, gearbox, load) for a move: peak and RMS torque, voltage, "
     "heat, inertia match, and a simulated closed loop.", ServoArgs, _servo),
    ("gear_pair", "Gear strength (ISO 6336 / AGMA)",
     "Spur or helical involute gear pair: geometry, contact ratio, pitting and root-bending "
     "safety to ISO 6336, optionally compared with AGMA 2001.", GearArgs, _gears),
    ("planetary", "Planetary gearbox",
     "Planetary gear set: ratio, speeds, torques, efficiency, tooth force and whether it can be "
     "assembled. The ring has sun + 2 × planet teeth.", PlanetaryArgs, _planetary),
    ("cycloidal", "Cycloidal drive",
     "Cycloidal reducer: disc profile, ratio, pin forces, contact pressure and undercut check.",
     CycloidalArgs, _cycloidal),
    ("harmonic", "Harmonic (strain-wave) drive",
     "Strain-wave gear: ratio, mean torque of a duty cycle, life and wind-up from the maker's "
     "rated values.", HarmonicArgs, _harmonic),
    ("ball_screw", "Ball screw",
     "Ball screw: drive torque, efficiency, life, buckling load and critical speed.",
     BallScrewArgs, _ball_screw),
    ("lead_screw", "Lead screw",
     "Square, trapezoidal or Acme screw: torque to raise and lower, efficiency, self-locking.",
     LeadScrewArgs, _lead_screw),
    ("belt", "Timing-belt drive",
     "Synchronous belt on two pulleys: length, teeth in mesh, tensions, safety and stiffness.",
     BeltArgs, _belt),
    ("series_elastic", "Series-elastic actuator",
     "Series-elastic actuator: spring deflection, torque bandwidth, resonance and resolution.",
     SeaArgs, _sea),
    ("shaft", "Shaft analysis",
     "Stepped shaft on two bearings: reactions, moment, deflection, critical speed, notch and "
     "fatigue safety.", ShaftArgs, _shaft),
    ("bearing", "Rolling-bearing life (ISO 281)",
     "Rolling bearing: equivalent load, L10 and modified life, static safety, needed rating.",
     BearingArgs, _bearing),
    ("element", "Keys, couplings, joints, cables, bellows",
     "Check a parallel key, a coupling, a universal joint, a cable or Bowden drive, or a "
     "protective bellows.", ElementArgs, _element),
]  # fmt: skip


def _scope(_a: Any, _ctx: ToolContext) -> list[tuple[str, str | None]]:
    return [(CAP, None)]


def _sources(_a: Any, out: Any) -> tuple[str, str, str | None, list[str]]:
    return "tool", out.tool.replace(".", ":"), None, [out.text]


def _health(_ctx: ToolContext) -> tuple[str, list[str]]:
    return "available", []


ARGS: dict[str, type[Args]] = {key: args for key, _, _, args, _ in _TOOLS}


def actuator_tools() -> list[Tool]:
    return [
        Tool(
            define(
                id=f"actuator.{key}",
                name=name,
                category="engineering",
                description=description,
                input_model=args,
                output_model=ActuatorOut,
                capabilities=(CAP,),
                risk=0,
                side_effect="none",
                status="implemented",
                timeout_s=20.0,
                version="0.2.0",
                limits=Limits(max_output_bytes=2_000_000),
                documentation="Pure computation; methods, sources and checks in docs/actuators.md.",
            ),
            args,
            ActuatorOut,
            _handler(f"actuator.{key}", fn),
            _scope,
            _sources,
            _health,
        )
        for key, name, description, args, fn in _TOOLS
    ]
