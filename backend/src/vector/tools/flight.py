"""Propulsion and flight tools (``vector.flight``; Directive #6 M1). All R0, ``flight.model``.

* ``flight.propeller``: blade-element momentum theory sweep of a propeller (CT, CP, efficiency).
* ``flight.hover``: hover power, disk loading and endurance of open rotors or ducted fans.
* ``flight.turbojet``: single-spool turbojet cycle and the ideal Brayton efficiency.
* ``flight.brayton``: shaft gas-turbine cycle with component efficiencies and regeneration.
* ``flight.simulate``: 6-DoF multirotor flight with PID or LQR, motor-out, gusts, battery sag and
  an error-state Kalman filter, for any mass (reference airframe or a ``flight.design`` result).
* ``flight.vtol``: 6-DoF lift-plus-cruise VTOL mission with transition and gust.
* ``flight.design``: mass closure, sizing, structure, margins, redundancy, FMEA and test plan.

Pure computation on validated, bounded numbers: no code, files, network or processes.
"""

from __future__ import annotations

import asyncio
import importlib.util
import math
import threading
import time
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
    brayton_cycle,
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
    battery_wh: Num | None = Field(default=None, ge=0.01, le=1e6)


class TurbojetArgs(Args):
    pressure_ratio: Num = Field(default=4, gt=1, le=60)
    turbine_inlet_k: Num = Field(default=1100, gt=400, le=2300)
    flight_mach: Num = Field(default=0, ge=0, le=2.5)
    thrust_n: Num | None = Field(default=None, ge=0.01, le=1e6)
    eta_compressor: Num = Field(default=0.85, gt=0.4, le=1)
    eta_turbine: Num = Field(default=0.9, gt=0.4, le=1)


class BraytonArgs(Args):
    pressure_ratio: Num = Field(default=8, gt=1, le=60)
    inlet_k: Num = Field(default=300, ge=200, le=400)
    turbine_inlet_k: Num = Field(default=1300, gt=400, le=2300)
    eta_compressor: Num = Field(default=0.85, gt=0.4, le=1)
    eta_turbine: Num = Field(default=0.9, gt=0.4, le=1)
    regenerator: Num = Field(default=0, ge=0, le=1)
    power_w: Num | None = Field(default=None, ge=0.01, le=1e9)


Layout = Literal["alternating", "ppnnpn"]


class DesignArgs(Args):
    """Conceptual design inputs; every assumption can be replaced by a measured value."""

    payload_kg: Num = Field(ge=0.01, le=2000)
    rotors: Literal[4, 6, 8, 10, 12, 16] = 8
    layout: Layout = "alternating"
    rotor_diameter_m: Num = Field(default=1.6, ge=0.05, le=10)
    endurance_min: Num = Field(default=10, ge=0.1, le=240)
    thrust_to_weight: Num = Field(default=2.0, ge=1.2, le=6)
    battery_wh_kg: Num = Field(default=180, ge=50, le=1000)
    figure_of_merit: Num = Field(default=0.65, ge=0.2, le=0.9)
    drive_efficiency: Num = Field(default=0.85, ge=0.3, le=1)
    motor_kw_kg: Num = Field(default=3.0, ge=0.3, le=20)
    structure_fraction: Num = Field(default=0.25, ge=0.05, le=0.6)
    systems_kg: Num = Field(default=3.0, ge=0, le=500)
    safety_factor: Num = Field(default=1.5, ge=1, le=5)
    arm_material: Literal["al6061_t6", "al7075_t6", "cfrp_qi"] = "al6061_t6"
    motor_failure_per_h: Num = Field(default=1e-4, gt=0, le=0.1)

    @model_validator(mode="after")
    def _six(self) -> DesignArgs:
        if self.layout == "ppnnpn" and self.rotors != 6:
            raise ValueError("the ppnnpn layout needs 6 rotors")
        return self


Waypoint = tuple[Num, Num, Num, Num]


class SimulateArgs(Args):
    rotors: Literal[4, 6, 8, 10, 12, 16] = 4
    layout: Layout = "alternating"
    mass_kg: Num = Field(default=1.5, ge=0.3, le=2000)
    # fly a sized design instead of the scaled reference airframe
    design: DesignArgs | None = None
    controller: Literal["pid", "lqr"] = "pid"
    duration_s: Num | None = Field(default=None, ge=2, le=120)
    # (time s, x, y, z): the target changes at each time; empty = a short tour at the
    # vehicle's own pace
    waypoints: list[Waypoint] = Field(
        default=[], max_length=20, description="rows [t_s, x_m, y_m, z_m]; omit for a short tour"
    )
    fail_time_s: Num | None = Field(default=None, ge=0, le=120)
    fail_motor: int = Field(
        default=0, ge=0, le=15, description="counted from 0: motor 1 is 0; needs fail_time_s"
    )
    use_estimate: bool = True
    wind_ms: tuple[Num, Num, Num] = (0, 0, 0)
    turbulence_ms: Num = Field(default=0, ge=0, le=5)
    gust_ms: tuple[Num, Num, Num] = (0, 0, 0)
    gust_time_s: Num = Field(default=8, ge=0, le=120)
    seed: int = Field(default=1, ge=0, le=2**31)

    @model_validator(mode="after")
    def _check(self) -> SimulateArgs:
        rotors = self.design.rotors if self.design else self.rotors
        if self.layout == "ppnnpn" and self.rotors != 6:
            raise ValueError("the ppnnpn layout needs 6 rotors")
        if self.fail_motor >= rotors:
            raise ValueError("fail_motor must name one of the rotors")
        times = [w[0] for w in self.waypoints]
        if times and (times[0] != 0 or any(b <= a for a, b in pairwise(times))):
            raise ValueError("waypoint times must start at 0 and increase")
        if any(max(abs(x), abs(y)) > 200 or not 0 <= z <= 100 for _t, x, y, z in self.waypoints):
            raise ValueError("waypoints must stay within 200 m, with z in [0, 100]")
        if any(abs(w) > 15 for w in (*self.wind_ms, *self.gust_ms)):
            raise ValueError("wind and gust must stay within 15 m/s per axis")
        if self.duration_s is not None:
            if self.fail_time_s is not None and self.fail_time_s >= self.duration_s:
                raise ValueError("fail_time_s must be earlier than duration_s")
            if any(self.gust_ms) and self.gust_time_s >= self.duration_s:
                raise ValueError("gust_time_s must be earlier than duration_s")
        return self


class VtolArgs(Args):
    mass_kg: Num = Field(default=12, ge=1, le=2000)
    rotors: Literal[4, 6, 8, 12] = 4
    rotor_diameter_m: Num = Field(default=0.55, ge=0.1, le=5)
    stall_ms: Num = Field(default=13, ge=6, le=60)
    aspect_ratio: Num = Field(default=9, ge=4, le=25)
    lift_thrust_to_weight: Num = Field(default=1.6, ge=1.2, le=4)
    pusher_thrust_to_weight: Num = Field(default=0.35, ge=0.1, le=1)
    height_m: Num = Field(default=30, ge=10, le=200)
    cruise_ms: Num = Field(default=20, ge=8, le=100)
    distance_m: Num = Field(default=500, ge=100, le=5000)
    gust_ms: Num = Field(default=0, ge=-10, le=10)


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
        and 9 <= a.diameter_in <= 17
        and 0.45 <= a.pitch_in / a.diameter_in <= 0.8
        and 2000 <= a.rpm <= 7000
    )
    validated = near and bool(a.stations)
    if validated:
        accuracy = "1-10 % mean error on six held-out propellers with measured blades"
    elif near:
        accuracy = (
            "5-30 % error on tested propellers with this assumed blade shape; enter measured "
            "stations for better"
        )
    else:
        accuracy = (
            "outside the validated range (two-blade thin-electric, 9-17 in, pitch/diameter "
            "0.45-0.8, 2000-7000 rpm): errors of 25 % and more are possible"
        )
    text += f" Accuracy: {accuracy}."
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


async def _brayton(a: BraytonArgs, _ctx: ToolContext) -> FlightOut:
    try:
        b = brayton_cycle(
            a.pressure_ratio,
            a.inlet_k,
            a.turbine_inlet_k,
            a.eta_compressor,
            a.eta_turbine,
            a.regenerator,
            a.power_w,
        )
    except ValueError as exc:
        raise ToolError("invalid_params", str(exc)) from exc
    data = {
        **vars(b),
        "ideal_efficiency": brayton_efficiency(a.pressure_ratio),
        "basis": "cold-air standard: constant cp 1005 J/(kg K), gamma 1.4, no pressure losses",
    }
    text = (
        f"Brayton cycle, pressure ratio {a.pressure_ratio:g}, {a.inlet_k:g} K to "
        f"{a.turbine_inlet_k:g} K: thermal efficiency {b.efficiency:.3f}, net work "
        f"{b.net_work / 1000:.0f} kJ/kg, back-work ratio {b.back_work_ratio:.2f}."
    )
    if b.air_mass_flow_kg_s is not None:
        text += f" {a.power_w:g} W needs {b.air_mass_flow_kg_s:.3g} kg/s of air."
    return FlightOut(tool="flight.brayton", data=data, text=text)


async def _run_bounded(
    fn: Callable[[Callable[[], bool]], dict[str, Any]], seconds: float
) -> dict[str, Any]:
    """Run a simulation in a thread that really ends: at the deadline, or when the call does."""
    from vector.flight.multirotor import Stopped

    stop, end = threading.Event(), time.monotonic() + seconds
    try:
        return await asyncio.to_thread(fn, lambda: stop.is_set() or time.monotonic() > end)
    except Stopped as exc:
        raise ToolError("timeout", f"the simulation passed its {seconds:g} s limit") from exc
    except ValueError as exc:
        raise ToolError("invalid_params", str(exc)) from exc
    finally:
        stop.set()  # also on cancellation and tool timeout


def _finite(x: Any) -> bool:
    if isinstance(x, float):
        return math.isfinite(x)
    if isinstance(x, dict):
        return all(_finite(v) for v in x.values())
    if isinstance(x, (list, tuple)):
        return all(_finite(v) for v in x)
    return True


def _must_be_finite(data: dict[str, Any]) -> None:
    if not _finite(data):
        raise ToolError("diverged", "the simulation diverged: no result is reported")


def _to_design(a: DesignArgs) -> Any:
    from vector.flight.sizing import Design

    d = a.model_dump()
    layout = d.pop("layout")
    return Design(**d, spin=(1, 1, -1, -1, 1, -1) if layout == "ppnnpn" else None)


def _kg(x: float) -> str:
    """Three significant figures at any size: 230 kg, 1.24 kg, 85 g."""
    return f"{x:.0f} kg" if x >= 100 else f"{x:.3g} kg" if x >= 1 else f"{x * 1000:.3g} g"


def _watts(x: float) -> str:
    return f"{x / 1000:.3g} kW" if x >= 1000 else f"{x:.3g} W"


async def _design(a: DesignArgs, _ctx: ToolContext) -> FlightOut:
    _need_scipy()
    from vector.flight.sizing import design

    r = await asyncio.to_thread(design, _to_design(a))
    m = r["mass"]
    if not m["closed"]:
        text = (
            f"{a.payload_kg:g} kg payload on {a.rotors} × {a.rotor_diameter_m:g} m rotors for "
            f"{a.endurance_min:g} min: {m['reason']}."
        )
        return FlightOut(tool="flight.design", data=r, text=text)
    one, two = r["redundancy"]["cases"][:2]
    c = r["control"]
    text = (
        f"{a.payload_kg:g} kg payload on {a.rotors} × {a.rotor_diameter_m:g} m rotors, "
        f"{a.endurance_min:g} min: take-off mass {_kg(m['takeoff_kg'])} (battery "
        f"{_kg(m['battery_kg'])}, motors {_kg(m['motors_kg'])}, structure "
        f"{_kg(m['structure_kg'])}), hover {_watts(m['hover_electrical_w'])}. Hover is held "
        f"in {one['hover_heading_free']} of {one['combinations']} single and "
        f"{two['hover_heading_free']} of {two['combinations']} double motor failures. Attitude "
        f"phase margin {c['phase_margin_deg']:.0f}°, first arm bending "
        f"{r['structure']['first_bending_hz']:.1f} Hz"
        + ("" if c["structure_separated"] else " (too close to the control bandwidth)")
        + f"; the arm tip bends {r['structure']['tip_deflection_mm']:.3g} mm at limit load"
        + f". FMEA with {len(r['fmea'])} rows and a {len(r['test_plan'])}-step test plan; nobody "
        "on board before the same envelope is flown with ballast. Conceptual design, not an "
        "approval to fly."
    )
    _must_be_finite(r)
    return FlightOut(tool="flight.design", data=r, text=text)


async def _simulate(a: SimulateArgs, _ctx: ToolContext) -> FlightOut:
    _need_scipy()
    from vector.flight.multirotor import (
        Scenario,
        hover_state,
        scaled_vehicle,
        simulate,
        time_scale,
    )

    if a.design is not None:
        from vector.flight.sizing import close_mass, vehicle_from

        d = _to_design(a.design)
        mass = close_mass(d)
        if not mass["closed"]:
            raise ToolError("invalid_params", str(mass["reason"]))
        v = vehicle_from(d, mass)
        layout = a.design.layout
    else:
        v = scaled_vehicle(a.mass_kg, a.rotors, a.layout)
        layout = a.layout
    s = time_scale(v)
    pace = min(4.0, max(1.0, s**0.7))
    way = [(float(t), float(x), float(y), float(z)) for t, x, y, z in a.waypoints]
    if not way:
        tour = [(0, 0, 0, 2), (6, 4, 0, 2), (12, 4, 4, 4), (18, 0, 0, 3)]
        way = [(t * pace, x * pace, y * pace, z * pace) for t, x, y, z in tour]
    lasts = max(way[-1][0], a.fail_time_s or 0, a.gust_time_s if any(a.gust_ms) else 0)
    length = a.duration_s or min(120.0, lasts + 8 * pace)
    if a.fail_time_s is not None and a.fail_time_s >= length:
        raise ToolError("invalid_params", "the motor failure is later than the end of the run")
    if any(a.gust_ms) and a.gust_time_s >= length:
        raise ToolError("invalid_params", "the gust is later than the end of the run")
    if a.waypoints and way[-1][0] >= length:
        raise ToolError("invalid_params", "the last waypoint is later than the end of the run")
    sc = Scenario(
        duration_s=length,
        waypoints=way,
        controller=a.controller,
        fail_time=a.fail_time_s,
        fail_motor=a.fail_motor,
        use_estimate=a.use_estimate,
        wind_ms=a.wind_ms,
        turbulence_ms=a.turbulence_ms,
        gust_ms=a.gust_ms,
        gust_time=a.gust_time_s,
        gust_length_s=2.0 * pace,
        seed=a.seed,
        dt=0.002 if s < 2 else 0.004,
        log_hz=min(25.0, 1250 / length),
    )
    r = await _run_bounded(lambda stop: simulate(v, sc, stop), 100.0)
    _must_be_finite(r)
    m: dict[str, Any] = r["summary"]
    if m["on_target"]:
        fate = f"stayed in control, final position error {m['final_error_m']:.2f} m"
    elif m["in_control"]:
        fate = (
            f"flew stably but did not reach its target: {m['final_error_m']:.1f} m away at the "
            f"end (tolerance {m['target_tolerance_m']:.1f} m)"
        )
    elif m["crashed_at_s"] is not None:
        fate = f"lost control and hit the ground at {m['crashed_at_s']:.1f} s"
    elif m["lost_control_at_s"] is not None:
        fate = f"lost control at {m['lost_control_at_s']:.1f} s"
    elif not m["hover_possible"]:
        fate = "not in control: it can no longer hold its weight, and the run ends before the fall"
    else:
        fate = "control not shown: the run ends while it is falling or strongly tilted"
    if m["battery_empty_at_s"] is not None:
        fate = f"battery empty at {m['battery_empty_at_s']:.1f} s, {fate}"
    event = f", motor {a.fail_motor + 1} failed at {a.fail_time_s:g} s" if m["motor_failed"] else ""
    text = (
        f"{v.rotors}-rotor, {v.mass_kg:.3g} kg, {a.controller.upper()}{event}: {fate}. Maximum "
        f"tilt {m['max_tilt_deg']:.0f}°, energy {m['energy_wh']:.3g} Wh, minimum voltage "
        f"{m['min_voltage_v']:.1f} V, estimate error {m['ekf_rms_m']:.2f} m and "
        f"{m['attitude_rms_deg']:.1f}° RMS."
    )
    for key, label in (("motor_failure_response", "motor failure"), ("gust_response", "gust")):
        if key in m and m["in_control"]:
            x = m[key]
            back = (
                f"not back within {x['band_m']:.1f} m in the {x['window_s']:.0f} s before the "
                "next event"
                if x["recovery_s"] is None
                else f"back within {x['band_m']:.1f} m after {x['recovery_s']:.1f} s"
                if x["peak_deviation_m"] > x["band_m"]
                else f"never beyond the {x['band_m']:.1f} m band"
            )
            text += f" After the {label}: {x['peak_deviation_m']:.2f} m deviation, {back}."
    text += " Simulation, not a flight test."
    data = {
        "vehicle": {
            "rotors": v.rotors,
            "layout": layout,
            "mass_kg": v.mass_kg,
            "arm_m": v.arm_m,
            "rotor_diameter_m": a.design.rotor_diameter_m
            if a.design
            else min(
                1.7 * v.arm_m * math.sin(math.pi / v.rotors),
                0.254 * math.sqrt(v.mass_kg / 1.5 * 4 / v.rotors),
            ),
            "spin": list(v.spin) if v.spin else [1 if i % 2 == 0 else -1 for i in range(v.rotors)],
            "hover": hover_state(v),
        },
        **r,
    }
    return FlightOut(tool="flight.simulate", data=data, text=text)


async def _vtol(a: VtolArgs, _ctx: ToolContext) -> FlightOut:
    _need_scipy()
    from vector.flight.sizing import arm_length
    from vector.flight.vtol import Mission, Quadplane, simulate_vtol

    span = max(1.0, a.rotor_diameter_m / 0.55)
    v = Quadplane(
        mass_kg=a.mass_kg,
        rotors=a.rotors,
        rotor_diameter_m=a.rotor_diameter_m,
        stall_ms=a.stall_ms,
        aspect_ratio=a.aspect_ratio,
        lift_thrust_to_weight=a.lift_thrust_to_weight,
        pusher_thrust_to_weight=a.pusher_thrust_to_weight,
        motor_tau_s=0.05 * span**0.75,
    )
    longest = 60 + a.distance_m / a.cruise_ms * 1.5 + a.height_m + 3 * a.cruise_ms
    m = Mission(
        height_m=a.height_m,
        cruise_ms=a.cruise_ms,
        distance_m=a.distance_m,
        gust_ms=a.gust_ms,
        max_time_s=min(600.0, longest),
        log_hz=min(20.0, 1500 / min(600.0, longest)),
    )
    r = await _run_bounded(lambda stop: simulate_vtol(v, m, stop), 100.0)
    _must_be_finite(r)
    s = r["summary"]
    fate = (
        f"mission completed in {s['duration_s']:.0f} s"
        if s["completed"]
        else f"hit the ground at {s['crashed_at_s']:.1f} s"
        if s["crashed_at_s"] is not None
        else f"not finished: still {s['last_phase']} at {s['duration_s']:.0f} s"
    )
    text = (
        f"Lift-plus-cruise VTOL, {a.mass_kg:g} kg, {a.rotors} lift rotors: {fate}. Hover needs "
        f"{s['hover_power_w'] / 1000:.2f} kW, cruise at {a.cruise_ms:g} m/s "
        f"{s['cruise_power_closed_form_w'] / 1000:.2f} kW; energy {s['energy_wh']:.3g} Wh. "
    )
    if s["max_height_error_m"] is not None:
        text += f"Largest height error {s['max_height_error_m']:.1f} m"
        text += f" with a {a.gust_ms:g} m/s vertical gust. " if a.gust_ms else ". "
    text += "Simulation, not a flight test."
    data = {
        "vehicle": {
            "kind": "vtol",
            "rotors": a.rotors,
            "layout": "alternating",
            "mass_kg": a.mass_kg,
            "arm_m": arm_length(a.rotors, a.rotor_diameter_m),
            "rotor_diameter_m": a.rotor_diameter_m,
            "wing_span_m": s["wing_span_m"],
            "wing_area_m2": s["wing_area_m2"],
            "spin": [1 if i % 2 == 0 else -1 for i in range(a.rotors)],
        },
        **r,
    }
    return FlightOut(tool="flight.vtol", data=data, text=text)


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


_NUMERIC = {"flight.propeller", "flight.simulate", "flight.vtol", "flight.design"}


def _tool(
    tid: str,
    name: str,
    description: str,
    args: type[Args],
    handler: Callable[[Any, ToolContext], Awaitable[Any]],
    timeout_s: float = 20.0,
    version: str = "0.1.0",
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
            version=version,
            limits=Limits(max_output_bytes=2_000_000),
            documentation="Pure computation; methods, sources and validation in docs/flight.md.",
        ),
        args,
        FlightOut,
        handler,
        _scope,
        _sources,
        _numeric_health if tid in _NUMERIC else _health,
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
            version="0.2.0",
        ),
        _tool(
            "flight.turbojet",
            "Turbojet cycle",
            "Specific thrust, fuel consumption and efficiency of a single-spool turbojet, plus "
            "the ideal Brayton efficiency.",
            TurbojetArgs,
            _turbojet,
            version="0.2.0",
        ),
        _tool(
            "flight.brayton",
            "Gas-turbine (Brayton) cycle",
            "Shaft gas-turbine cycle: state temperatures, net work, back-work ratio, efficiency "
            "and air flow, with compressor and turbine efficiencies and a regenerator.",
            BraytonArgs,
            _brayton,
            version="0.2.0",
        ),
        _tool(
            "flight.design",
            "Multirotor conceptual design",
            "Size an electric multirotor for any payload, including a person: mass closure, "
            "thrust and hover power, battery, arm structure, control margins, motor-failure "
            "redundancy, FMEA and a staged test plan.",
            DesignArgs,
            _design,
            timeout_s=60.0,
            version="0.3.0",
        ),
        _tool(
            "flight.vtol",
            "VTOL mission simulation",
            "Simulate a winged lift-plus-cruise VTOL in six degrees of freedom: climb, "
            "transition, cruise, braking and landing, with an optional vertical gust.",
            VtolArgs,
            _vtol,
            timeout_s=120.0,
        ),
        _tool(
            "flight.simulate",
            "Multirotor flight simulation",
            "Simulate a multirotor of any mass (4-16 rotors, or a flight.design input) in six "
            "degrees of freedom: waypoints, PID or LQR control on an attitude and position "
            "filter, motor failure, gusts, turbulence, wind and battery sag.",
            SimulateArgs,
            _simulate,
            timeout_s=120.0,
            version="0.5.0",
        ),
    ]
