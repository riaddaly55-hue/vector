"""Propulsion and flight (Directive #6 M1) against measured data and independent references."""

from __future__ import annotations

import asyncio
import cmath
import math
import re
from pathlib import Path
from typing import Any

import pytest

np = pytest.importorskip("numpy", reason="numerical extra not installed")
pytest.importorskip("scipy", reason="numerical extra not installed")

from vector.flight.estimator import Eskf, Imu, SensorSpec, quat_mul, rot, rotvec_quat
from vector.flight.multirotor import (
    Scenario,
    Stopped,
    Vehicle,
    battery_ocv,
    hover_state,
    rotor_thrust_limit,
    scaled_vehicle,
    simulate,
)
from vector.flight.propeller import AIRFOILS, Propeller, analyze, generic_propeller
from vector.flight.sizing import Design, attitude_margins, close_mass, design, vehicle_from
from vector.flight.thrusters import (
    brayton_cycle,
    brayton_efficiency,
    hover_endurance_min,
    rotor_hover,
    static_thrust_n,
    turbojet,
)
from vector.flight.vtol import Mission, Quadplane, simulate_vtol
from vector.guardian import AuditLog, Guardian
from vector.guardian.models import CAPABILITIES, Risk
from vector.kernel.events import EventBus
from vector.persistence import Database
from vector.tools import ToolRegistry, ToolService, builtin_tools

UIUC = Path(__file__).parent / "fixtures" / "uiuc"
PPNNPN = (1, 1, -1, -1, 1, -1)
HOLD = [(0.0, 0.0, 0.0, 2.0)]


def _table(path: Path) -> list[list[float]]:
    lines = path.read_text().splitlines()
    return [[float(x) for x in ln.split()] for ln in lines if re.match(r"^\s*[\d.]+\s", ln)]


def _errors(
    name: str, family: str, pitch_in: float | None = None
) -> dict[str, tuple[float, float]]:
    """Mean |error| of CT and CP for every measured run (J sweeps and the static run)."""
    m = re.search(r"_(\d+(?:\.\d+)?)x", name)
    assert m
    d = float(m.group(1)) * 0.0254
    geom = _table(UIUC / f"{name}_geom.txt")
    prop = Propeller(d, 2, *[[r[i] for r in geom] for i in range(3)], airfoil=AIRFOILS[family])
    if pitch_in is not None:  # diameter and pitch only: the assumed blade shape
        prop = generic_propeller(d, pitch_in * 0.0254, 2, family)
    out = {}
    for f in sorted(UIUC.glob(f"{name}_*.txt")):
        if "geom" in f.name:
            continue
        if "static" in f.name:
            pts = [(r[0], 0.0, r[1], r[2]) for r in _table(f) if r[0] >= 1500][::3]
        else:  # relative error is meaningless as thrust crosses zero: CT <= 0.02 is left out
            rpm = float(f.stem.rsplit("_", 1)[1])
            pts = [(rpm, r[0], r[1], r[2]) for r in _table(f) if r[1] > 0.02]
        if len(pts) < 2:
            continue
        e = []
        for n, j, ct_m, cp_m in pts:
            a = analyze(prop, n, j * n / 60 * d, n_el=24)
            e.append((abs(a.CT / ct_m - 1), abs(a.CP / cp_m - 1)))
        out[f.stem] = (sum(x[0] for x in e) / len(e), sum(x[1] for x in e) / len(e))
    assert out
    return out


@pytest.mark.parametrize(
    "name", ["apce_9x4.5", "apce_10x7", "apce_11x5.5", "apce_11x8", "apce_11x8.5", "apce_17x12"]
)
def test_bemt_within_10_percent_of_uiuc_on_held_out_propellers(name: str) -> None:
    runs = _errors(name, "thin_electric")
    assert len(runs) >= 6  # every published run, not chosen ones
    for i in (0, 1):
        assert sum(r[i] for r in runs.values()) / len(runs) < 0.10
        assert max(r[i] for r in runs.values()) < 0.115, runs


def test_known_bemt_limits_are_real() -> None:
    """The documented misses: if these improve, update FAMILY_NOTE and docs/flight.md."""
    big = _errors("apce_19x12", "thin_electric")
    assert max(r[0] for r in big.values()) > 0.2
    for name in ("apcsf_9x6", "apcsf_10x4.7", "apcsf_11x4.7"):
        for run, (ct, cp) in _errors(name, "slow_flyer").items():
            assert max(ct, cp) < 0.10 if "static" in run else max(ct, cp) > 0.13


@pytest.mark.parametrize(
    ("name", "pitch_in"),
    [("apce_9x4.5", 4.5), ("apce_10x7", 7), ("apce_11x8", 8), ("apce_17x12", 12)],
)
def test_assumed_blade_shape_stays_within_the_stated_30_percent(name: str, pitch_in: float) -> None:
    runs = _errors(name, "thin_electric", pitch_in)
    assert max(max(r) for r in runs.values()) < 0.31


def test_rotor_momentum_theory_and_ducted_fan() -> None:
    # Hand: T = 100 N, D = 1 m: P = 100^1.5 / sqrt(2 * 1.225 * 0.785398) = 720.9 W
    h = rotor_hover(100, 1.0, 1, 1.0)
    assert h.ideal_power_w == pytest.approx(720.9, rel=1e-3)
    assert h.induced_velocity_ms == pytest.approx(7.209, rel=1e-3)
    d = rotor_hover(100, 1.0, 1, 1.0, duct_sigma=1.0)
    assert d.ideal_power_w / h.ideal_power_w == pytest.approx(1 / math.sqrt(2), rel=1e-9)
    # mass flow and energy, computed the other way round: T = m_dot v_e, P = m_dot v_e² / 2
    for sigma in (0.7, 1.0, 1.3):
        x = rotor_hover(100, 1.0, 1, 1.0, duct_sigma=sigma)
        m_dot = 1.225 * math.pi / 4 * x.induced_velocity_ms
        v_e = x.induced_velocity_ms / sigma
        assert m_dot * v_e == pytest.approx(100, rel=1e-9)
        assert m_dot * v_e**2 / 2 == pytest.approx(x.ideal_power_w, rel=1e-9)
    # splitting the same thrust over four rotors of half the diameter keeps the power
    assert rotor_hover(100, 0.5, 4, 1.0).ideal_power_w == pytest.approx(h.ideal_power_w)
    t = hover_endurance_min(100, 100 / 9.80665, 1.0, 1, 1.0, 1.0, 1.0)
    assert t == pytest.approx(100 / 720.9 * 60, rel=1e-3)


def test_static_thrust_of_a_duct_at_equal_power() -> None:
    # Pereira 2008, section 2.3: at equal power and diameter T_duct / T_open = (2 sigma)^(1/3)
    op = static_thrust_n(1000, 0.5, 0.7)
    assert rotor_hover(op, 0.5, 1, 0.7).shaft_power_w == pytest.approx(1000, rel=1e-9)
    assert static_thrust_n(1000, 0.5, 0.7, duct_sigma=1.0) / op == pytest.approx(2 ** (1 / 3))


def test_brayton_and_turbojet_cycle() -> None:
    assert brayton_efficiency(10) == pytest.approx(0.4821, abs=1e-4)  # 1 - 10^(-2/7)
    # With ideal components and very little heat per kg of fuel mass (huge LHV, so f -> 0), the
    # static cycle efficiency must equal the ideal Brayton value.
    ideal = turbojet(10, 1400, eta_c=1, eta_t=1, eta_b=1, eta_n=1, fuel_lhv_j_kg=1e12)
    assert ideal.thermal_efficiency == pytest.approx(brayton_efficiency(10), rel=1e-3)
    real = turbojet(10, 1400)
    assert real.thermal_efficiency < ideal.thermal_efficiency
    assert 0.08 < real.tsfc_kg_n_h < 0.14  # simple turbojets: about 0.1 kg/(N h)
    with pytest.raises(ValueError, match="turbine"):
        turbojet(40, 500)


def test_brayton_cycle_against_the_textbook_case() -> None:
    """Cengel & Boles, simple ideal cycle: pressure ratio 8, 300 K and 1300 K.

    Cold-air standard: 44.8 % and a back-work ratio of T1 r^k / T3 = 0.418. The book's
    variable-specific-heat tables give 42.6 % and 0.403.
    """
    b = brayton_cycle(8)
    assert b.efficiency == pytest.approx(0.448, abs=5e-4)
    assert b.back_work_ratio == pytest.approx(300 * 8 ** (0.4 / 1.4) / 1300, rel=1e-9)
    assert b.t2 == pytest.approx(543.4, abs=0.1) and b.t4 == pytest.approx(717.7, abs=0.1)
    # 80 % compressor, 85 % turbine: hand, w_c = 305.7, w_t = 497.4 kJ/kg, q = 699.3 kJ/kg
    r = brayton_cycle(8, eta_c=0.8, eta_t=0.85)
    assert r.compressor_work == pytest.approx(305.7e3, rel=1e-3)
    assert r.turbine_work == pytest.approx(497.4e3, rel=1e-3)
    assert r.efficiency == pytest.approx((497.4 - 305.7) / 699.3, rel=2e-3)
    # an ideal regenerator turns the ideal cycle into 1 - (T1/T3) r^k
    g = brayton_cycle(4, regenerator=1.0)
    assert g.efficiency == pytest.approx(1 - 300 / 1300 * 4 ** (0.4 / 1.4), rel=1e-9)
    with pytest.raises(ValueError, match="turbine cannot"):
        brayton_cycle(8, 300, 900, 0.6, 0.6)


def test_hover_equilibrium_and_battery_sag() -> None:
    v = Vehicle()
    h = hover_state(v)
    assert 4 * v.k_t * h["omega_rad_s"] ** 2 == pytest.approx(v.mass_kg * 9.80665)
    assert h["voltage_v"] == pytest.approx(battery_ocv(1.0, 4) - 0.06 * h["current_a"])
    assert h["voltage_v"] * h["current_a"] == pytest.approx(h["power_w"])
    r = simulate(v, Scenario(duration_s=12, waypoints=HOLD, use_estimate=False))
    late = np.array(r["log"]["thrust"])[-50:].sum(axis=1).mean()
    assert late == pytest.approx(v.mass_kg * 9.80665, rel=0.01)
    assert np.mean(r["log"]["power"][-50:]) == pytest.approx(h["power_w"], rel=0.02)
    assert r["log"]["voltage"][-1] < battery_ocv(r["log"]["soc"][-1], 4)


@pytest.mark.parametrize("controller", ["pid", "lqr"])
def test_controllers_fly_the_waypoints_on_the_estimate(controller: Any) -> None:
    s = simulate(Vehicle(), Scenario(controller=controller))["summary"]
    assert s["in_control"] and s["max_tilt_deg"] < 45
    assert s["settled_rms_m"] < 0.3
    # raw GPS has a 3-axis error of about 1.07 m; the filter must do much better
    assert s["ekf_rms_m"] < 0.3 and s["attitude_rms_deg"] < 1.5


@pytest.mark.parametrize("controller", ["pid", "lqr"])
def test_long_steps_stay_inside_the_tilt_limit(controller: Any) -> None:
    """Review of 2026-12-22: the first LQR tilted 81° on an 8 m step and crashed on 10 m."""
    way = [(0.0, 0.0, 0.0, 2.0), (4.0, 40.0, -30.0, 12.0)]
    s = simulate(Vehicle(), Scenario(controller=controller, waypoints=way, duration_s=32))[
        "summary"
    ]
    assert s["in_control"] and s["max_tilt_deg"] < 36 and s["final_error_m"] < 0.6


@pytest.mark.parametrize("controller", ["pid", "lqr"])
def test_wind_leaves_no_standing_error_and_gusts_are_recovered(controller: Any) -> None:
    wind = simulate(
        Vehicle(),
        Scenario(controller=controller, wind_ms=(8, 0, 0), waypoints=HOLD, duration_s=30),
    )
    x = np.array(wind["log"]["pos"])[-250:, 0]
    assert abs(x.mean()) < 0.25  # integral action (the first LQR stood 0.78 m off)
    s = simulate(
        Vehicle(),
        Scenario(
            controller=controller,
            wind_ms=(3, 0, 0),
            turbulence_ms=1.0,
            gust_ms=(10, 0, -3),
            gust_time=10,
            waypoints=HOLD,
        ),
    )["summary"]
    g = s["gust_response"]
    assert s["in_control"] and g["peak_deviation_m"] < 1.0
    assert g["recovery_s"] is not None and g["recovery_s"] < 4


def test_filter_estimates_attitude_and_biases_from_sensors_only() -> None:
    """Still vehicle, wrong first attitude, constant biases: a pure estimator test."""
    rng = np.random.default_rng(3)
    spec = SensorSpec(gyro_bias=0.03)
    imu = Imu(spec, rng)
    q = rotvec_quat(np.radians([12.0, -8.0, 50.0]))
    r = rot(q)
    first = quat_mul(q, rotvec_quat(np.radians([4.0, -4.0, 9.0])))
    f = Eskf(np.zeros(3), first, spec)
    up = r.T @ np.array([0, 0, 9.80665])
    for i in range(15000):  # 60 s at 250 Hz
        f.predict(imu.gyro(np.zeros(3)), imu.accel(up), 0.004)
        if i % 25 == 0:
            f.gnss(*imu.gnss(np.zeros(3), np.zeros(3)))
        if i % 10 == 0:
            f.mag(imu.mag(r))
            f.baro(imu.baro(0.0))
    err = np.degrees(math.acos(min(1.0, (np.trace(f.r.T @ r) - 1) / 2)))
    assert err < 0.8
    # heading and bias are only observable through the magnetometer and GNSS
    assert np.abs(f.bg - imu.bg).max() < 0.002
    assert np.linalg.eigvalsh(f.cov).min() > 0
    # the filter knows how good it is: attitude error within 4 sigma
    assert err < 4 * math.degrees(math.sqrt(np.trace(f.cov[6:9, 6:9])))


@pytest.mark.parametrize(
    ("spin", "motor", "heading"), [(PPNNPN, 0, True), (PPNNPN, 4, False), (None, 0, False)]
)
def test_hexarotor_survives_a_motor_failure(spin: Any, motor: int, heading: bool) -> None:
    v = Vehicle(rotors=6, inertia=(0.04, 0.04, 0.07), spin=spin)
    r = simulate(v, Scenario(duration_s=18, waypoints=HOLD, fail_time=8, fail_motor=motor))
    s = r["summary"]
    assert s["in_control"] and s["settled_rms_m"] < 0.5
    assert s["motor_failure_response"]["peak_deviation_m"] < 0.5
    yaw = np.unwrap(np.radians(np.array(r["log"]["euler"])[:, 2]))
    drift = abs(math.degrees(yaw[-1] - yaw[400]))  # in the 10 s after the failure
    # PPNNPN stays controllable for rotors 1-4 only, the alternating layout for none
    # (Du, Quan, Yang & Cai 2015): the others must give up heading
    assert drift < 2 if heading else drift > 8


@pytest.mark.parametrize("seed", [1, 2])
def test_quadrotor_is_lost_after_a_motor_failure(seed: int) -> None:
    r = simulate(Vehicle(), Scenario(duration_s=20, waypoints=HOLD, fail_time=8, seed=seed))
    s = r["summary"]
    assert not s["in_control"] and s["lost_control_at_s"] > 8
    assert s["crashed_at_s"] is not None and r["log"]["t"][-1] <= s["crashed_at_s"]


@pytest.mark.parametrize("rotors", [4, 6])
def test_tumbling_is_reported_as_lost_and_finite(rotors: int) -> None:
    """Security audit H1: these inputs diverged to NaN and were reported as 'in control'."""
    v = Vehicle() if rotors == 4 else Vehicle(rotors=6, inertia=(0.04, 0.04, 0.07))
    far = [(0.0, 0.0, 0.0, 50.0)]
    r = simulate(v, Scenario(controller="lqr", duration_s=25, fail_time=0, waypoints=far))
    assert np.isfinite(np.array(r["log"]["pos"])).all()
    assert r["summary"]["in_control"] is (rotors == 6)
    assert math.isfinite(r["summary"]["energy_wh"])


def test_a_weak_battery_slows_the_rotors_instead_of_giving_free_power() -> None:
    v = Vehicle(r_internal_ohm=0.5)
    r = simulate(v, Scenario(duration_s=6, waypoints=[(0.0, 0.0, 0.0, 30.0)]))
    p_max = battery_ocv(1.0, 4) ** 2 / (4 * 0.5)
    assert max(r["log"]["power"]) <= p_max
    volts, amps = np.array(r["log"]["voltage"]), np.array(r["log"]["current"])
    assert np.allclose(volts * amps, r["log"]["power"], rtol=0.02, atol=0.5)


def test_simulation_can_be_stopped() -> None:
    calls = []

    def stop() -> bool:
        calls.append(1)
        return len(calls) > 3

    with pytest.raises(Stopped):
        simulate(Vehicle(), Scenario(), stop)
    assert len(calls) == 4


def test_scaled_vehicles_keep_thrust_to_weight_and_fly() -> None:
    small = scaled_vehicle(1.5)
    assert small.k_t == pytest.approx(Vehicle().k_t) and small.arm_m == pytest.approx(0.25)
    v = scaled_vehicle(250, 8)
    top = 8 * rotor_thrust_limit(v, battery_ocv(1.0, v.cells))
    assert top == pytest.approx(3.2 * 250 * 9.80665, rel=0.01)
    way = [(0.0, 0.0, 0.0, 3.0), (20.0, 8.0, 0.0, 5.0)]
    s = simulate(v, Scenario(duration_s=55, waypoints=way, dt=0.004))["summary"]
    assert s["in_control"] and s["final_error_m"] < 0.8


def test_design_closes_the_mass_and_matches_hand_sizing() -> None:
    d = Design(payload_kg=100)
    r = design(d)
    m = r["mass"]
    parts = ("payload_kg", "systems_kg", "battery_kg", "motors_kg", "structure_kg")
    assert sum(m[k] for k in parts) == pytest.approx(m["takeoff_kg"], rel=1e-6)
    # hand: P = W^1.5 / sqrt(2 rho A) / FM / eta with A = 8 disks of 1.6 m
    w = m["takeoff_kg"] * 9.80665
    p = w**1.5 / math.sqrt(2 * 1.225 * 8 * math.pi * 0.64) / 0.65 / 0.85
    assert m["hover_electrical_w"] == pytest.approx(p, rel=1e-6)
    assert m["battery_kg"] == pytest.approx(p / 6 / (180 * 0.8), rel=1e-6)
    # tube: sigma = M (OD/2) / I must equal yield over the safety factor
    st = r["structure"]
    od = st["outer_diameter_mm"] / 1000
    i = math.pi / 64 * (od**4 - (od * 0.9) ** 4)
    moment = st["limit_tip_load_n"] * r["geometry"]["arm_m"]
    assert moment * od / 2 / i == pytest.approx(276e6 / 1.5, rel=1e-6)
    bad = design(Design(payload_kg=100, rotor_diameter_m=0.4, endurance_min=60))
    assert bad["mass"]["closed"] is False


def test_redundancy_follows_the_published_controllability_results() -> None:
    def single(**kw: Any) -> dict[str, Any]:
        case: dict[str, Any] = design(Design(payload_kg=20, rotor_diameter_m=0.9, **kw))[
            "redundancy"
        ]["cases"][0]
        return case

    assert single(rotors=4)["hover_heading_free"] == 0
    alt, pp = single(rotors=6), single(rotors=6, spin=PPNNPN)
    # Du et al. 2015: PNPNPN is uncontrollable after any failure, PPNNPN for two of six
    assert alt["hover_with_heading"] == 0 and alt["hover_heading_free"] == 6
    assert pp["hover_with_heading"] == 4
    assert single(rotors=8)["hover_with_heading"] == 8


def test_attitude_margins_match_the_simulated_loop() -> None:
    m = attitude_margins(60, 14, 0.03)
    wc = m["crossover_rad_s"]
    loop = (14 * 1j * wc + 60) / ((1j * wc) ** 2 * (0.03j * wc + 1))
    assert abs(loop) == pytest.approx(1, rel=1e-6)
    assert m["phase_margin_deg"] == pytest.approx(180 + math.degrees(cmath.phase(loop)), abs=1e-6)
    assert attitude_margins(60, 1, 0.03)["stable"] is False  # k_w < tau k_r


def test_human_carrying_plan_puts_nobody_on_board_before_ballast_flights() -> None:
    plan = design(Design(payload_kg=100))["test_plan"]
    first = next(p["step"] for p in plan if p["person_on_board"])
    assert first > next(p["step"] for p in plan if "Fault injection" in p["stage"])
    assert "aviation-authority permission" in plan[first - 1]["gate"]


def test_sized_craft_with_a_100_kg_payload_flies_through_failure_and_gust() -> None:
    d = Design(payload_kg=100)
    mass = close_mass(d)
    v = vehicle_from(d, mass)
    h = hover_state(v)
    assert h["power_w"] == pytest.approx(mass["hover_electrical_w"], rel=1e-6)
    assert 10 <= h["endurance_min"] < 12  # asked for 10 min
    sc = Scenario(
        duration_s=60,
        waypoints=[(0.0, 0.0, 0.0, 3.0)],
        fail_time=20,
        gust_ms=(8, 0, -3),
        gust_time=38,
        gust_length_s=4,
        dt=0.004,
    )
    s = simulate(v, sc)["summary"]
    assert s["in_control"]
    assert s["motor_failure_response"]["peak_deviation_m"] < 2.5
    assert s["gust_response"]["recovery_s"] is not None


@pytest.mark.parametrize("gust", [0.0, 5.0, -5.0])
def test_vtol_flies_the_mission(gust: float) -> None:
    s = simulate_vtol(Quadplane(), Mission(gust_ms=gust))["summary"]
    assert s["completed"] and s["final_x_error_m"] < 1
    assert s["max_height_error_m"] < 4  # a 5 m/s gust first gave 20 m
    if not gust:
        # simulated cruise against the closed-form drag polar; the wing must pay off
        ref = s["cruise_power_closed_form_w"]
        assert s["cruise_power_w"] == pytest.approx(ref, rel=0.05)
        assert ref < s["hover_power_w"] / 3


def test_human_scale_vtol_completes() -> None:
    v = Quadplane(mass_kg=400, rotors=8, rotor_diameter_m=1.8, stall_ms=26, motor_tau_s=0.12)
    m = Mission(cruise_ms=40, distance_m=2000, height_m=40, max_time_s=240, dt=0.005)
    s = simulate_vtol(v, m)["summary"]
    assert s["completed"] and s["max_height_error_m"] < 4


def test_api_needs_a_token_and_rejects_nan_with_422(client: Any, auth: Any) -> None:
    for name in ("hover", "simulate", "design", "vtol", "brayton", "turbojet", "propeller"):
        assert client.post(f"/api/v1/flight/{name}", json={}).status_code == 401
    r = client.post(
        "/api/v1/flight/hover",
        content='{"mass_kg": NaN, "diameter_m": 1}',
        headers={**auth, "content-type": "application/json"},
    )
    assert r.status_code == 422 and "input" not in r.json()["detail"][0]


def test_tools_are_r0_bounded_and_run_through_guardian(tmp_path: Path) -> None:
    assert CAPABILITIES["flight.model"].min_risk == Risk.R0
    ws = tmp_path / "ws"
    ws.mkdir()
    db = Database.open(tmp_path / "tools.db")
    try:
        reg = ToolRegistry(db)
        for t in builtin_tools():
            reg.register(t)
        svc = ToolService(db, reg, Guardian(AuditLog(tmp_path / "audit.db"), EventBus(), [ws]))

        async def run(tool: str, args: dict[str, Any]) -> Any:
            return await svc.submit(tool, args, actor="user:owner")

        async def go() -> None:
            ok = await run("flight.propeller", {"diameter_in": 10, "pitch_in": 7})
            assert ok.status == "completed"
            data = ok.result["output"]["data"]
            # an assumed blade shape must not claim the measured-blade accuracy
            assert data["validated_range"] is False and data["accuracy"].startswith("5-30 %")
            rows = _table(UIUC / "apce_10x7_geom.txt")
            real = await run(
                "flight.propeller",
                {"diameter_in": 10, "pitch_in": 7, "stations": [r[:3] for r in rows]},
            )
            assert real.result["output"]["data"]["validated_range"] is True
            big = await run("flight.propeller", {"diameter_in": 19, "pitch_in": 12, "rpm": 3000})
            assert "outside the validated range" in big.result["output"]["text"]
            fast = await run("flight.propeller", {"diameter_in": 20, "pitch_in": 8, "rpm": 30000})
            assert fast.status == "failed" and fast.error["code"] == "invalid_params"
            hov = await run("flight.hover", {"mass_kg": 1.5, "diameter_m": 0.25, "battery_wh": 74})
            assert hov.result["output"]["data"]["endurance_min"] > 0
            jet = await run("flight.turbojet", {"thrust_n": 400})
            assert jet.result["output"]["data"]["air_mass_flow_kg_s"] > 0
            sim = await run("flight.simulate", {"duration_s": 3, "waypoints": [[0, 0, 0, 1]]})
            assert sim.status == "completed"
            assert "not a flight test" in sim.result["output"]["text"]
            late = {"duration_s": 2, "fail_time_s": 30}
            assert (await run("flight.simulate", late)).status == "refused"
            big = {"design": {"payload_kg": 100}, "duration_s": 8}
            craft = await run("flight.simulate", big)
            assert craft.result["output"]["data"]["vehicle"]["mass_kg"] > 150
            des = await run("flight.design", {"payload_kg": 100})
            assert "not an approval to fly" in des.result["output"]["text"]
            gas = await run("flight.brayton", {"power_w": 1e5})
            assert gas.result["output"]["data"]["air_mass_flow_kg_s"] > 0
            wing = await run("flight.vtol", {"distance_m": 400})
            assert wing.result["output"]["data"]["summary"]["completed"] is True

        asyncio.run(go())
    finally:
        db.close()


@pytest.mark.parametrize(("mass_kg", "controller"), [(1.5, "pid"), (1.5, "lqr"), (200, "pid")])
def test_steps_do_not_overshoot_or_ring(mass_kg: float, controller: Any) -> None:
    v = scaled_vehicle(mass_kg, 4)
    k = 1.0 if mass_kg < 10 else 2.5
    way = [(0.0, 0.0, 0.0, 3.0), (6 * k, 4 * k, 0.0, 3.0)]
    r = simulate(
        v, Scenario(duration_s=16 * k, waypoints=way, controller=controller, dt=0.002 * min(k, 2))
    )
    x, ref = np.array(r["log"]["pos"])[:, 0], np.array(r["log"]["ref"])[:, 0]
    assert ref.max() <= 4 * k + 1e-3  # the reference itself never passes the target
    assert x.max() < 4 * k * 1.06 and abs(x[-1] - 4 * k) < 0.4


def test_disturbance_window_ends_at_the_next_manoeuvre() -> None:
    way = [(0.0, 0.0, 0.0, 2.0), (12.0, 6.0, 0.0, 2.0)]
    sc = Scenario(duration_s=20, waypoints=way, fail_time=8)
    m = simulate(Vehicle(rotors=6, inertia=(0.04, 0.04, 0.07)), sc)["summary"]
    assert m["motor_failure_response"]["window_s"] < 4.01
    assert m["motor_failure_response"]["peak_deviation_m"] < 0.5


def test_an_empty_battery_ends_the_flight() -> None:
    d = Design(payload_kg=5, endurance_min=0.05)
    r = simulate(vehicle_from(d, close_mass(d)), Scenario(duration_s=20, waypoints=HOLD))
    s = r["summary"]
    assert s["battery_empty_at_s"] is not None and not s["in_control"]
    assert r["log"]["soc"][-1] > -0.05


@pytest.mark.parametrize("duration", [4.0, 5.0, 6.0, 7.0])
def test_a_run_cut_off_before_the_fall_is_not_in_control(duration: float) -> None:
    sc = Scenario(duration_s=duration, waypoints=HOLD, controller="lqr", fail_time=2)
    s = simulate(Vehicle(), sc)["summary"]
    assert not s["hover_possible"] and not s["in_control"]


def test_stable_flight_far_from_the_target_is_not_reported_as_success() -> None:
    from vector.flight.multirotor import Scenario, simulate

    far = [(0.0, 0.0, 0.0, 2.0), (5.0, 200.0, 200.0, 50.0)]
    s = simulate(scaled_vehicle(1.5), Scenario(duration_s=8, waypoints=far))["summary"]
    assert s["in_control"] and not s["on_target"] and s["final_error_m"] > 100
    s = simulate(scaled_vehicle(1.5), Scenario(duration_s=8, waypoints=HOLD))["summary"]
    assert s["on_target"]


def test_masses_and_powers_read_well_at_any_size() -> None:
    from vector.tools.flight import _kg, _watts

    assert [_kg(x) for x in (0.0123, 1.234, 230.4)] == ["12.3 g", "1.23 kg", "230 kg"]
    assert [_watts(x) for x in (8.123, 45600)] == ["8.12 W", "45.6 kW"]
