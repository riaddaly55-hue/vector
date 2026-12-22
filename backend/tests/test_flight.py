"""Propulsion and flight (Directive #6 M1) against measured data and independent references."""

from __future__ import annotations

import asyncio
import math
import re
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from vector.flight.multirotor import Scenario, Vehicle, battery_ocv, hover_state, simulate
from vector.flight.propeller import AIRFOILS, Propeller, analyze, generic_propeller
from vector.flight.thrusters import brayton_efficiency, hover_endurance_min, rotor_hover, turbojet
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


def _errors(name: str, family: str, pitch_in: float | None = None) -> tuple[float, float]:
    """Mean |error| of CT and CP over the static points near the test rpm and the J sweep."""
    m = re.search(r"_(\d+(?:\.\d+)?)x", name)
    assert m
    d = float(m.group(1)) * 0.0254
    geom = _table(UIUC / f"{name}_geom.txt")
    prop = Propeller(d, 2, *[[r[i] for r in geom] for i in range(3)], airfoil=AIRFOILS[family])
    if pitch_in is not None:  # diameter and pitch only: the assumed blade shape
        prop = generic_propeller(d, pitch_in * 0.0254, 2, family)
    files = [p for p in UIUC.glob(f"{name}_*.txt") if not re.search("geom|static", p.name)]
    assert len(files) == 1
    rpm = float(files[0].stem.rsplit("_", 1)[1])
    static = _table(next(UIUC.glob(f"{name}_static*.txt")))
    pts = [(r[0], 0.0, r[1], r[2]) for r in static if abs(r[0] - rpm) < 700]
    # relative error is meaningless as thrust crosses zero, so points with CT <= 0.02 are left out
    pts += [(rpm, r[0], r[1], r[2]) for r in _table(files[0]) if r[1] > 0.02]
    ct = cp = 0.0
    for n, j, ct_m, cp_m in pts:
        a = analyze(prop, n, j * n / 60 * d)
        ct, cp = ct + abs(a.CT / ct_m - 1), cp + abs(a.CP / cp_m - 1)
    return ct / len(pts), cp / len(pts)


@pytest.mark.parametrize(
    "name", ["apce_9x4.5", "apce_10x7", "apce_11x5.5", "apce_11x8", "apce_11x8.5"]
)
def test_bemt_within_10_percent_of_uiuc_on_held_out_propellers(name: str) -> None:
    ct, cp = _errors(name, "thin_electric")
    assert ct < 0.10 and cp < 0.10


@pytest.mark.parametrize(
    ("name", "family"), [("apce_17x12", "thin_electric"), ("apcsf_10x4.7", "slow_flyer")]
)
def test_known_bemt_limits_are_real(name: str, family: str) -> None:
    """The documented out-of-range cases: if these improve, update FAMILY_NOTE and the docs."""
    ct, cp = _errors(name, family)
    assert 0.10 < max(ct, cp) < 0.25


@pytest.mark.parametrize(
    ("name", "pitch_in"),
    [
        ("apce_9x4.5", 4.5),
        ("apce_10x7", 7),
        ("apce_11x5.5", 5.5),
        ("apce_11x8", 8),
        ("apce_11x8.5", 8.5),
    ],
)
def test_assumed_blade_shape_stays_within_the_stated_15_percent(name: str, pitch_in: float) -> None:
    ct, cp = _errors(name, "thin_electric", pitch_in)
    assert ct < 0.15 and cp < 0.15


def test_rotor_momentum_theory_and_ducted_fan() -> None:
    # Hand: T = 100 N, D = 1 m: P = 100^1.5 / sqrt(2 * 1.225 * 0.785398) = 720.9 W
    h = rotor_hover(100, 1.0, 1, 1.0)
    assert h.ideal_power_w == pytest.approx(720.9, rel=1e-3)
    assert h.induced_velocity_ms == pytest.approx(7.209, rel=1e-3)
    d = rotor_hover(100, 1.0, 1, 1.0, duct_sigma=1.0)
    assert d.ideal_power_w / h.ideal_power_w == pytest.approx(1 / math.sqrt(2), rel=1e-9)
    # splitting the same thrust over four rotors of half the diameter keeps the power
    assert rotor_hover(100, 0.5, 4, 1.0).ideal_power_w == pytest.approx(h.ideal_power_w)
    t = hover_endurance_min(100, 100 / 9.80665, 1.0, 1, 1.0, 1.0, 1.0)
    assert t == pytest.approx(100 / 720.9 * 60, rel=1e-3)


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
    assert s["crashed_at_s"] is None and s["max_tilt_deg"] < 50
    assert s["settled_rms_m"] < 0.5
    # raw GPS has a 3-axis error of 0.5 * sqrt(3) = 0.87 m; the filter must do much better
    assert s["ekf_rms_m"] < 0.3


@pytest.mark.parametrize("motor", [0, 4])
def test_hexarotor_survives_a_motor_failure(motor: int) -> None:
    v = Vehicle(rotors=6, inertia=(0.04, 0.04, 0.07), spin=PPNNPN)
    r = simulate(v, Scenario(duration_s=18, waypoints=HOLD, fail_time=8, fail_motor=motor))
    assert r["summary"]["crashed_at_s"] is None and r["summary"]["settled_rms_m"] < 0.5
    yaw = np.unwrap(np.radians(np.array(r["log"]["euler"])[-200:, 2]))
    rate = abs(math.degrees(yaw[-1] - yaw[0])) / 4
    # PPNNPN stays controllable for rotors 1-4 only (Du, Quan, Yang & Cai 2015)
    assert rate < 0.5 if motor == 0 else rate > 2


@pytest.mark.parametrize("seed", [1, 2])
def test_quadrotor_spins_up_and_crashes_after_a_motor_failure(seed: int) -> None:
    r = simulate(Vehicle(), Scenario(duration_s=20, waypoints=HOLD, fail_time=8, seed=seed))
    crash = r["summary"]["crashed_at_s"]
    assert crash is not None and crash > 8
    assert r["log"]["t"][-1] <= crash  # the run ends at impact
    # three rotors cannot balance the yaw torque, so the vehicle spins up
    t = np.array(r["log"]["t"])
    yaw = np.unwrap(np.radians(np.array(r["log"]["euler"])[:, 2]))
    m = (t > 9.5) & (t < 10)
    assert abs(np.polyfit(t[m], yaw[m], 1)[0]) > 5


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
            assert data["validated_range"] is False and data["accuracy"].startswith("3-15 %")
            rows = _table(UIUC / "apce_10x7_geom.txt")
            real = await run(
                "flight.propeller",
                {"diameter_in": 10, "pitch_in": 7, "stations": [r[:3] for r in rows]},
            )
            assert real.result["output"]["data"]["validated_range"] is True
            big = await run("flight.propeller", {"diameter_in": 17, "pitch_in": 12, "rpm": 3400})
            assert "Outside the validated range" in big.result["output"]["text"]
            fast = await run("flight.propeller", {"diameter_in": 20, "pitch_in": 8, "rpm": 30000})
            assert fast.status == "failed" and fast.error["code"] == "invalid_params"
            hov = await run("flight.hover", {"mass_kg": 1.5, "diameter_m": 0.25, "battery_wh": 74})
            assert hov.result["output"]["data"]["endurance_min"] > 0
            jet = await run("flight.turbojet", {"thrust_n": 400})
            assert jet.result["output"]["data"]["air_mass_flow_kg_s"] > 0
            sim = await run("flight.simulate", {"duration_s": 3, "waypoints": [[0, 0, 0, 1]]})
            assert sim.status == "completed"
            assert "not a flight test" in sim.result["output"]["text"]

        asyncio.run(go())
    finally:
        db.close()
