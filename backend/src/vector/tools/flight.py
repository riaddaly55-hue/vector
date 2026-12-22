"""Propulsion and flight tools (``vector.flight``; Directive #6 M1). All R0, ``flight.model``.

* ``flight.propeller``: blade-element momentum theory sweep of a propeller (CT, CP, efficiency).
* ``flight.hover``: hover power, disk loading and endurance of open rotors or ducted fans.
* ``flight.turbojet``: single-spool turbojet cycle and the ideal Brayton efficiency.
* ``flight.simulate``: 6-DoF multirotor flight with PID or LQR, motor-out, battery sag and EKF.

Pure computation on validated, bounded numbers: no code, files, network or processes.
"""

from __future__ import annotations

import asyncio
import importlib.util
import math
from collections.abc import Awaitable, Callable
from itertools import pairwise
from typing import Annotated, Any, Literal

from pydantic import Field, model_validator

from vector.flight.propeller import (
    AIRFOILS,
    FAMILY_NOTE,
    Performance,
    Propeller,
    generic_propeller,
    sweep,
)
from vector.flight.thrusters import (
    G0,
    brayton_efficiency,
    hover_endurance_min,
    rotor_hover,
    turbojet,
)
from vector.tools.base import Args, Out, Tool, ToolContext, define
from vector.tools.models import Limits, ToolError

MODEL_CAP = "flight.model"
Family = Literal["thin_electric", "slow_flyer"]
Num = Annotated[float, Field(allow_inf_nan=False)]


class FlightOut(Out):
    tool: str
    data: dict[str, Any]
    text: str


class PropellerArgs(Args):
    diameter_in: Num = Field(gt=1, le=120)
    pitch_in: Num = Field(gt=0.5, le=120)
    blades: int = Field(default=2, ge=2, le=8)
    rpm: Num = Field(default=5000, gt=100, le=60000)
    family: Family = "thin_electric"
    # optional measured geometry: rows of (r/R, c/R, twist in degrees)
    stations: list[tuple[Num, Num, Num]] | None = Field(default=None, min_length=4, max_length=60)

    @model_validator(mode="after")
    def _stations(self) -> PropellerArgs:
        rows = self.stations or []
        if any(b[0] <= a[0] for a, b in pairwise(rows)):
            raise ValueError("stations must have increasing r/R")
        if any(not (0 < r <= 1 and 0 < c <= 1 and -20 < t < 90) for r, c, t in rows):
            raise ValueError("stations need r/R and c/R in (0, 1] and twist in (-20, 90) degrees")
        return self


class HoverArgs(Args):
    mass_kg: Num = Field(gt=0.01, le=5000)
    diameter_m: Num = Field(gt=0.02, le=20)
    rotors: int = Field(default=4, ge=1, le=32)
    figure_of_merit: Num = Field(default=0.65, gt=0.1, le=1)
    drive_efficiency: Num = Field(default=0.8, gt=0.1, le=1)
    duct_sigma: Num | None = Field(default=None, ge=0.5, le=2)
    battery_wh: Num | None = Field(default=None, gt=0, le=1e6)


class TurbojetArgs(Args):
    pressure_ratio: Num = Field(default=4, gt=1, le=60)
    turbine_inlet_k: Num = Field(default=1100, gt=400, le=2300)
    flight_mach: Num = Field(default=0, ge=0, le=2.5)
    thrust_n: Num | None = Field(default=None, gt=0, le=1e6)
    eta_compressor: Num = Field(default=0.85, gt=0.4, le=1)
    eta_turbine: Num = Field(default=0.9, gt=0.4, le=1)


class SimulateArgs(Args):
    rotors: Literal[4, 6] = 4
    layout: Literal["alternating", "ppnnpn"] = "alternating"
    mass_kg: Num = Field(default=1.5, ge=0.3, le=6)
    controller: Literal["pid", "lqr"] = "pid"
    duration_s: Num = Field(default=20, ge=2, le=60)
    # (time s, x, y, z): the target changes at each time
    waypoints: list[tuple[Num, Num, Num, Num]] = Field(
        default=[(0, 0, 0, 2), (4, 2, 0, 2), (8, 2, 2, 3), (12, 0, 0, 2)],
        min_length=1,
        max_length=20,
    )
    fail_time_s: Num | None = Field(default=None, ge=0, le=60)
    fail_motor: int = Field(default=0, ge=0, le=5)
    use_estimate: bool = True
    wind_ms: tuple[Num, Num, Num] = (0, 0, 0)
    seed: int = Field(default=1, ge=0, le=2**31)

    @model_validator(mode="after")
    def _check(self) -> SimulateArgs:
        if self.layout == "ppnnpn" and self.rotors != 6:
            raise ValueError("the ppnnpn layout needs 6 rotors")
        if self.fail_motor >= self.rotors:
            raise ValueError("fail_motor must name one of the rotors")
        times = [w[0] for w in self.waypoints]
        if times[0] != 0 or any(b <= a for a, b in pairwise(times)):
            raise ValueError("waypoint times must start at 0 and increase")
        if any(max(abs(x), abs(y)) > 50 or not 0 <= z <= 50 for _t, x, y, z in self.waypoints):
            raise ValueError("waypoints must stay within 50 m, with z in [0, 50]")
        if any(abs(w) > 15 for w in self.wind_ms):
            raise ValueError("wind must stay within 15 m/s per axis")
        return self


def _point(p: Performance) -> dict[str, float]:
    return {
        "J": round(p.J, 4),
        "CT": round(p.CT, 5),
        "CP": round(p.CP, 5),
        "efficiency": round(p.eta, 4),
        "thrust_n": round(p.thrust_n, 4),
        "torque_nm": round(p.torque_nm, 5),
        "power_w": round(p.power_w, 3),
        "airspeed_ms": round(p.v_ms, 3),
    }


def _need_scipy() -> None:
    if importlib.util.find_spec("scipy") is None:
        raise ToolError("unavailable", "SciPy is not installed (backend 'numerical' extra)")


async def _propeller(a: PropellerArgs, _ctx: ToolContext) -> FlightOut:
    _need_scipy()
    d = a.diameter_in * 0.0254
    if a.stations:
        prop = Propeller(
            d,
            a.blades,
            [s[0] for s in a.stations],
            [s[1] for s in a.stations],
            [s[2] for s in a.stations],
            airfoil=AIRFOILS[a.family],
        )
        geometry = "measured stations (input)"
    else:
        prop = generic_propeller(d, a.pitch_in * 0.0254, a.blades, a.family)
        geometry = "generic: constant-pitch twist and a typical chord distribution (assumed)"
    tip = math.pi * a.rpm / 60 * d
    if tip > 250:
        raise ToolError(
            "invalid_params",
            f"tip speed {tip:.0f} m/s: the model is incompressible (limit 250 m/s)",
        )
    j_max = 1.4 * a.pitch_in / a.diameter_in
    pts = await asyncio.to_thread(sweep, prop, a.rpm, [j_max * i / 20 for i in range(21)])
    pts = [p for i, p in enumerate(pts) if i == 0 or p.CT > 0]
    static, best = pts[0], max(pts, key=lambda p: p.eta)
    text = (
        f"{a.diameter_in:g}×{a.pitch_in:g} in, {a.blades} blades at {a.rpm:g} rpm: static thrust "
        f"{static.thrust_n:.2f} N at {static.power_w:.0f} W (CT {static.CT:.4f}, CP "
        f"{static.CP:.4f}); best efficiency {best.eta:.2f} at J = {best.J:.2f} "
        f"({best.v_ms:.1f} m/s). BEMT; geometry {geometry}."
    )
    # what was actually checked against UIUC data (docs/flight.md)
    near = (
        a.family == "thin_electric"
        and a.blades == 2
        and 9 <= a.diameter_in <= 11
        and 0.45 <= a.pitch_in / a.diameter_in <= 0.8
        and 4000 <= a.rpm <= 6000
    )
    validated = near and bool(a.stations)
    if near and not validated:
        accuracy = "3-15 % mean error on five tested propellers with this assumed blade shape"
        text += f" Accuracy: {accuracy}."
    elif validated:
        accuracy = "2.5-6.5 % mean error on five held-out propellers with measured blades"
        text += f" Accuracy: {accuracy}."
    else:
        accuracy = "outside the validated range"
        text += (
            " Outside the validated range (two-blade thin-electric, 9-11 in, 4000-6000 rpm): "
            "expect errors above 10 %."
        )
    data = {
        "geometry": geometry,
        "stations": [
            {"r_R": round(r, 4), "c_R": round(c, 4), "beta_deg": round(b, 3)}
            for r, c, b in zip(prop.r_R, prop.c_R, prop.beta_deg, strict=True)
        ],
        "sweep": [_point(p) for p in pts],
        "static": _point(static),
        "best": _point(best),
        "tip_speed_ms": round(tip, 2),
        "validated_range": validated,
        "checked": near,
        "accuracy": accuracy,
        "basis": FAMILY_NOTE[a.family],
    }
    return FlightOut(tool="flight.propeller", data=data, text=text)


async def _hover(a: HoverArgs, _ctx: ToolContext) -> FlightOut:
    h = rotor_hover(
        a.mass_kg * G0, a.diameter_m, a.rotors, a.figure_of_merit, duct_sigma=a.duct_sigma
    )
    elec = h.shaft_power_w / a.drive_efficiency
    data: dict[str, Any] = {
        "thrust_n": h.thrust_n,
        "disk_area_m2": h.disk_area_m2,
        "disk_loading_n_m2": h.disk_loading_n_m2,
        "induced_velocity_ms": h.induced_velocity_ms,
        "ideal_power_w": h.ideal_power_w,
        "shaft_power_w": h.shaft_power_w,
        "electrical_power_w": elec,
        "ducted": a.duct_sigma is not None,
        "basis": "momentum theory; figure of merit and drive efficiency are inputs",
    }
    text = (
        f"Hover at {a.mass_kg:g} kg on {a.rotors} × {a.diameter_m:g} m "
        f"{'ducted fans' if a.duct_sigma else 'rotors'}: ideal {h.ideal_power_w:.0f} W, "
        f"electrical {elec:.0f} W, disk loading {h.disk_loading_n_m2:.0f} N/m²."
    )
    if a.battery_wh:
        usable = a.battery_wh * 0.8
        data["endurance_min"] = (
            hover_endurance_min(
                a.battery_wh,
                a.mass_kg,
                a.diameter_m,
                a.rotors,
                a.figure_of_merit,
                a.drive_efficiency,
            )
            if a.duct_sigma is None
            else usable / elec * 60
        )
        text += f" Endurance {data['endurance_min']:.1f} min on {a.battery_wh:g} Wh (80 % usable)."
    return FlightOut(tool="flight.hover", data=data, text=text)


async def _turbojet(a: TurbojetArgs, _ctx: ToolContext) -> FlightOut:
    try:
        t = turbojet(
            a.pressure_ratio,
            a.turbine_inlet_k,
            a.flight_mach,
            eta_c=a.eta_compressor,
            eta_t=a.eta_turbine,
            thrust_n=a.thrust_n,
        )
    except ValueError as exc:
        raise ToolError("invalid_params", str(exc)) from exc
    data = {
        **{k: v for k, v in vars(t).items()},
        "ideal_brayton_efficiency": brayton_efficiency(a.pressure_ratio),
        "basis": "single spool, constant gas properties (gamma 1.4, cp 1004.5 J/(kg K)), "
        "fully expanded nozzle, 43 MJ/kg fuel",
    }
    text = (
        f"Turbojet, pressure ratio {a.pressure_ratio:g}, turbine inlet {a.turbine_inlet_k:g} K, "
        f"Mach {a.flight_mach:g}: specific thrust {t.specific_thrust_n_s_kg:.0f} N·s/kg, TSFC "
        f"{t.tsfc_kg_n_h:.3f} kg/(N·h), thermal efficiency {t.thermal_efficiency:.3f}."
    )
    if t.air_mass_flow_kg_s is not None:
        text += f" {a.thrust_n:g} N needs {t.air_mass_flow_kg_s:.2f} kg/s of air."
    return FlightOut(tool="flight.turbojet", data=data, text=text)


async def _simulate(a: SimulateArgs, _ctx: ToolContext) -> FlightOut:
    _need_scipy()
    from vector.flight.multirotor import Scenario, Vehicle, hover_state, simulate

    k = a.mass_kg / 1.5  # inertia and rotor constants scale with the reference airframe
    base = (0.0347, 0.0347, 0.0577) if a.rotors == 4 else (0.04, 0.04, 0.07)
    v = Vehicle(
        mass_kg=a.mass_kg,
        rotors=a.rotors,
        inertia=(base[0] * k, base[1] * k, base[2] * k),
        k_t=1.5e-5 * k,
        k_q=2.4e-7 * k,
        capacity_ah=5.0 * k,
        r_internal_ohm=0.06 / k,
        spin=(1, 1, -1, -1, 1, -1) if a.layout == "ppnnpn" else None,
    )
    sc = Scenario(
        duration_s=a.duration_s,
        waypoints=[(float(t), float(x), float(y), float(z)) for t, x, y, z in a.waypoints],
        controller=a.controller,
        fail_time=a.fail_time_s,
        fail_motor=a.fail_motor,
        use_estimate=a.use_estimate,
        wind_ms=a.wind_ms,
        seed=a.seed,
        log_hz=25.0,
    )
    r = await asyncio.to_thread(simulate, v, sc)
    s: dict[str, Any] = r["summary"]
    fate = (
        f"lost control and hit the ground at {s['crashed_at_s']:.1f} s"
        if s["crashed_at_s"] is not None
        else "lost control (tilt beyond 80°)"
        if s["max_tilt_deg"] > 80
        else f"stayed in control, final position error {s['final_error_m']:.2f} m"
    )
    event = (
        f", motor {a.fail_motor + 1} failed at {a.fail_time_s:g} s"
        if a.fail_time_s is not None
        else ""
    )
    text = (
        f"{a.rotors}-rotor, {a.mass_kg:g} kg, {a.controller.upper()}{event}: {fate}. Maximum "
        f"tilt {s['max_tilt_deg']:.0f}°, energy {s['energy_wh']:.2f} Wh, minimum voltage "
        f"{s['min_voltage_v']:.1f} V, position-estimate error {s['ekf_rms_m']:.2f} m RMS. "
        "Simulation, not a flight test."
    )
    data = {
        "vehicle": {
            "rotors": a.rotors,
            "layout": a.layout,
            "mass_kg": a.mass_kg,
            "arm_m": v.arm_m,
            "hover": hover_state(v),
        },
        **r,
    }
    return FlightOut(tool="flight.simulate", data=data, text=text)


def _scope(_a: Any, _ctx: ToolContext) -> list[tuple[str, str | None]]:
    return [(MODEL_CAP, None)]


def _sources(_a: Any, out: Any) -> tuple[str, str, str | None, list[str]]:
    return "tool", out.tool.replace(".", ":"), None, [out.text]


def _health(_ctx: ToolContext) -> tuple[str, list[str]]:
    return "available", []


def _numeric_health(_ctx: ToolContext) -> tuple[str, list[str]]:
    if importlib.util.find_spec("scipy") is None:
        return "unavailable", ["SciPy not installed (backend 'numerical' extra)"]
    return "available", []


def _tool(
    tid: str,
    name: str,
    description: str,
    args: type[Args],
    handler: Callable[[Any, ToolContext], Awaitable[Any]],
    timeout_s: float = 20.0,
) -> Tool:
    return Tool(
        define(
            id=tid,
            name=name,
            category="engineering",
            description=description,
            input_model=args,
            output_model=FlightOut,
            capabilities=(MODEL_CAP,),
            risk=0,
            side_effect="none",
            status="implemented",
            timeout_s=timeout_s,
            limits=Limits(max_output_bytes=2_000_000),
            documentation="Pure computation; methods, sources and validation in docs/flight.md.",
        ),
        args,
        FlightOut,
        handler,
        _scope,
        _sources,
        _numeric_health if tid in {"flight.propeller", "flight.simulate"} else _health,
    )


def flight_tools() -> list[Tool]:
    return [
        _tool(
            "flight.propeller",
            "Propeller performance (BEMT)",
            "Thrust, torque, power and efficiency of a propeller from diameter, pitch, blades "
            "and rpm (or measured blade stations), by blade-element momentum theory.",
            PropellerArgs,
            _propeller,
        ),
        _tool(
            "flight.hover",
            "Hover power and endurance",
            "Hover power, disk loading, induced velocity and battery endurance of open rotors "
            "or ducted fans from momentum theory.",
            HoverArgs,
            _hover,
        ),
        _tool(
            "flight.turbojet",
            "Turbojet cycle",
            "Specific thrust, fuel consumption and efficiency of a single-spool turbojet, plus "
            "the ideal Brayton efficiency.",
            TurbojetArgs,
            _turbojet,
        ),
        _tool(
            "flight.simulate",
            "Multirotor flight simulation",
            "Simulate a quadrotor or hexarotor in six degrees of freedom: waypoints, PID or "
            "LQR control, a motor failure, battery sag, wind and an EKF position estimate.",
            SimulateArgs,
            _simulate,
            timeout_s=120.0,
        ),
    ]
