"""Multibody motion (Directive #4 capability 6) against independent references.

Benchmarks run the real MuJoCo operation (in-process for speed; one case also through the real
forge worker); the references are closed forms, a SciPy integration and hand statics.
"""

from __future__ import annotations

import asyncio
import importlib.util
import math
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

import vector.forge.catalog  # noqa: F401  (loads the operation modules in order)
from vector.forge.multibody import (
    G,
    ModelSpec,
    MultibodySpec,
    SimSpec,
    build_mjcf,
    controls_at,
    ellipk,
    mat_to_quat,
    pendulum_period_exact,
    pendulum_period_small,
    slider_crank_x,
)
from vector.forge.runner import ArtifactStore, ForgeRunner

mujoco_only = pytest.mark.skipif(
    importlib.util.find_spec("mujoco") is None, reason="forge extra (MuJoCo) not installed"
)
cad = pytest.mark.skipif(
    importlib.util.find_spec("cadquery") is None or importlib.util.find_spec("mujoco") is None,
    reason="forge extra (CadQuery, MuJoCo) not installed",
)


def run(spec: dict[str, Any]) -> dict[str, Any]:
    from vector.forge.catalog import JobContext
    from vector.forge.ops.multibody import op_multibody

    ctx = JobContext(job_dir=".", solver_timeout_s=100.0, run_solver=lambda *a, **k: "")
    return op_multibody({"multibody": spec}, ctx)


def bench(name: str, **kw: Any) -> dict[str, Any]:
    return run({"kind": "benchmark", "benchmark": {"name": name, **kw}})


def failed(res: dict[str, Any]) -> list[dict[str, Any]]:
    return [c for c in res["checks"] if c["status"] != "passed"]


# ---- specs: data only, never MJCF ----------------------------------------------------------


def two_link(**extra: Any) -> dict[str, Any]:
    return {
        "bodies": [
            {
                "name": "l1",
                "joint": {"name": "j1", "axis": [0, 1, 0], "range": [-90, 90]},
                "inertial": {"mass": 1.0, "pos": [0.25, 0, 0], "inertia": [1e-6] * 3},
                "geoms": [{"type": "capsule", "size": [0.01], "fromto": [0, 0, 0, 0.5, 0, 0]}],
            },
            {
                "name": "l2",
                "parent": "l1",
                "pos": [0.5, 0, 0],
                "joint": {"name": "j2", "axis": [0, 1, 0]},
                "inertial": {"mass": 2.0, "pos": [0.2, 0, 0], "inertia": [1e-6] * 3},
            },
        ],
        **extra,
    }


def test_specs_reject_raw_xml_and_malformed_trees() -> None:
    with pytest.raises(ValidationError):  # no field takes MJCF text
        MultibodySpec.model_validate({"kind": "model", "mjcf": "<mujoco/>", "model": two_link()})
    with pytest.raises(ValidationError):
        ModelSpec.model_validate({"bodies": [{"name": "a<b>"}]})
    bad_order = two_link()
    bad_order["bodies"].reverse()
    with pytest.raises(ValidationError, match="listed before"):
        ModelSpec.model_validate(bad_order)
    with pytest.raises(ValidationError, match="no joint"):
        ModelSpec.model_validate(two_link(actuators=[{"name": "a", "joint": "nope"}]))
    with pytest.raises(ValidationError, match="no mass"):
        ModelSpec.model_validate({"bodies": [{"name": "b", "joint": {"name": "j"}}]})
    with pytest.raises(ValidationError, match="steps"):
        MultibodySpec.model_validate(
            {
                "kind": "model",
                "model": {**two_link(), "timestep": 1e-5},
                "simulation": {"duration_s": 60},
            }
        )
    with pytest.raises(ValidationError, match="unknown actuator"):
        MultibodySpec.model_validate(
            {
                "kind": "model",
                "model": two_link(),
                "simulation": {"controls": [{"t": 0, "values": {"ghost": 1}}]},
            }
        )
    with pytest.raises(ValidationError):  # too many bodies
        ModelSpec.model_validate(
            {"bodies": [{"name": f"b{i}", "geoms": [{"type": "sphere"}]} for i in range(41)]}
        )


def test_mjcf_is_built_from_the_spec_with_unit_conversion() -> None:
    spec = ModelSpec.model_validate(
        two_link(actuators=[{"name": "s1", "joint": "j1", "ctrlrange": [-45, 45]}])
    )
    xml = build_mjcf(spec)
    assert 'range="-1.57079632679 1.57079632679"' in xml  # degrees → radians
    assert 'ctrlrange="-0.785398163397 0.785398163397"' in xml
    assert "<position" in xml and 'kp="50"' in xml
    assert xml.startswith("<mujoco") and "<include" not in xml


def test_closed_forms_against_scipy_and_limits() -> None:
    special = pytest.importorskip("scipy.special")  # forge extra; not in the base CI job
    sp_ellipk = special.ellipk  # parameter m = k²

    for k in (0.0, 0.1, 0.5, 0.9, 0.99):
        assert ellipk(k) == pytest.approx(float(sp_ellipk(k * k)), rel=1e-13)
    # the exact period tends to 2π√(L/g) at small amplitude; 180° is the separatrix
    assert pendulum_period_exact(1.0, 1e-6) == pytest.approx(pendulum_period_small(1.0), rel=1e-12)
    assert pendulum_period_exact(1.0, math.radians(90)) / pendulum_period_small(1.0) == (
        pytest.approx(1.18034060, rel=1e-7)  # tabulated T/T0 at 90° (2K(sin 45°)/π)
    )
    assert slider_crank_x(0.05, 0.2, 0.0) == pytest.approx(0.25)
    assert slider_crank_x(0.05, 0.2, math.pi) == pytest.approx(0.15)
    q = mat_to_quat([[1, 0, 0], [0, 0, -1], [0, 1, 0]])  # +90° about x
    assert q == pytest.approx((math.cos(math.pi / 4), math.sin(math.pi / 4), 0, 0))


def test_keyframe_controls_interpolate_and_hold() -> None:
    sim = SimSpec.model_validate(
        {"controls": [{"t": 0, "values": {"a": 0}}, {"t": 2, "values": {"a": 10, "b": 5}}]}
    )
    assert controls_at(sim, -1) == {"a": 0, "b": 5}
    assert controls_at(sim, 1) == {"a": 5, "b": 5}
    assert controls_at(sim, 9) == {"a": 10, "b": 5}
    step = sim.model_copy(update={"interpolation": "step"})
    assert controls_at(step, 1.0)["a"] == 0


# ---- benchmarks -------------------------------------------------------------------------------


@mujoco_only
def test_pendulum_period_small_angle_and_elliptic() -> None:
    res = bench("pendulum", amplitudes_deg=[2.0, 120.0, 170.0])
    assert res["verified"], failed(res)
    small, large, extreme = res["runs"]
    t0 = 2 * math.pi * math.sqrt(1.0 / G)
    # independent numbers: 2π√(L/g) = 2.00606668 s; exact 120° period 2.75408983 s
    assert small["small_angle_period_s"] == pytest.approx(2.0060666807, rel=1e-9)
    assert small["period_s"] == pytest.approx(t0, rel=1e-3)
    assert abs(small["period_s"] - small["exact_period_s"]) / small["exact_period_s"] < 1e-6
    assert large["period_s"] == pytest.approx(2.7540898, rel=1e-6)
    assert large["small_angle_error_pct"] > 30  # the small-angle formula fails at 120°
    assert extreme["period_s"] == pytest.approx(extreme["exact_period_s"], rel=1e-5)
    assert res["display"]["frames"] and res["display"]["geoms"]


@mujoco_only
def test_double_pendulum_energy_reference_and_chaos() -> None:
    res = bench("double_pendulum")
    assert res["verified"], failed(res)
    assert res["energy_drift_rel"]["mujoco"] < 1e-6
    assert res["energy_drift_rel"]["closed_form"] < 1e-6
    assert res["short_horizon_max_dev_rad"] < 1e-4
    sens = res["sensitivity"]
    assert sens["regime"] == "chaotic" and sens["lyapunov_estimate_per_s"] > 0.1
    assert sens["growth_factor"] > 1e6
    # a low-energy start is regular: no exponential separation, and it says so
    calm = bench("double_pendulum", angles_deg=[5.0, 5.0], duration_s=10, horizon_s=5)
    assert calm["verified"] and calm["sensitivity"]["regime"].startswith("regular")


@mujoco_only
def test_slider_crank_matches_closed_form_kinematics() -> None:
    res = bench("slider_crank")
    assert res["verified"], failed(res)
    assert res["max_position_error_m"] < 1e-5  # 0.01 mm on a 100 mm stroke
    assert res["revolutions"] >= 2.0
    fast = bench("slider_crank", crank_m=0.03, rod_m=0.1, rpm=600)
    assert fast["verified"], failed(fast)


@mujoco_only
def test_explicit_two_link_arm_statics_equal_hand_numbers() -> None:
    """Both links horizontal: τ1 = m1 g 0.25 + m2 g (0.5 + 0.2), τ2 = m2 g 0.2 (hand)."""
    res = run({"kind": "model", "analysis": "statics", "model": two_link()})
    tau = res["holding_torques"]
    # MuJoCo's hinge about +y: a mass at +x has a negative gravity moment; the holding torque
    # opposes it. Sign: positive about +y.
    assert tau["j1"] == pytest.approx(-(1.0 * G * 0.25 + 2.0 * G * 0.7), rel=1e-9)
    assert tau["j2"] == pytest.approx(-(2.0 * G * 0.2), rel=1e-9)


@cad
def test_robot_arm_template_holding_torques_vs_hand_statics() -> None:
    res = bench("arm_statics")
    assert res["verified"], failed(res)
    assert res["model_mass_kg"] == pytest.approx(res["cad_mass_kg"], rel=1e-9)
    rows = res["torques"]
    assert len(rows) == 12
    for r in rows:
        assert r["mujoco_nm"] == pytest.approx(r["hand_nm"], abs=1e-9)
        if r["joint"] == "turret":  # a vertical axis carries no gravity torque
            assert abs(r["mujoco_nm"]) < 1e-9
    # the hand sum written out for one row: Σ m g x
    row = next(r for r in rows if r["joint"] == "upper_arm")
    assert row["hand_nm"] == pytest.approx(sum(t["mass_kg"] * G * t["x_m"] for t in row["terms"]))


@cad
def test_assembly_export_and_simulation_follow_the_servos() -> None:
    out = run({"kind": "assembly", "analysis": "export", "assembly": {"template": "robot_arm"}})
    assert out["verified"] and out["dof"] == 3 and out["actuators"] == 3
    model = ModelSpec.model_validate(out["model"])  # the twin can load it as is
    assert [a.name for a in model.actuators] == ["servo_turret", "servo_upper_arm", "servo_forearm"]
    sim = run(
        {
            "kind": "assembly",
            "assembly": {"template": "robot_arm"},
            "simulation": {
                "duration_s": 3.0,
                "controls": [{"t": 0, "values": {"servo_turret": 45, "servo_forearm": 30}}],
            },
        }
    )
    assert sim["verified"], failed(sim)
    assert sim["final_q"]["turret"] == pytest.approx(45, abs=0.5)
    assert sim["final_q"]["forearm"] == pytest.approx(30, abs=1.5)  # P-servo sag under gravity


@mujoco_only
def test_conservative_model_reports_energy_drift() -> None:
    from vector.forge.multibody import double_pendulum_model

    m = double_pendulum_model(1, 1, 1, 1, 1.0, 0.5, dt=1e-3)
    res = run({"kind": "model", "model": m, "simulation": {"duration_s": 3}})
    assert res["verified"] and res["energy_drift_rel"] < 1e-4
    assert "numerical only" in res["evidence"]


@mujoco_only
def test_runs_in_the_real_forge_worker(tmp_path: Path) -> None:
    runner = ForgeRunner(ArtifactStore(tmp_path / "artifacts"))
    out = asyncio.run(
        runner.run(
            "multibody.run",
            {"multibody": {"kind": "benchmark", "benchmark": {"name": "slider_crank"}}},
            "quick",
        )
    )
    assert out["ok"], out.get("error")
    assert out["result"]["verified"]
    assert out["engines"]["mujoco"]
    assert "audit_hook" in out["isolation"]
