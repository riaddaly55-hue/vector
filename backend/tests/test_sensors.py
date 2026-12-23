"""Sensors (Directive #6 M4) against OpenCV, allantools, standards tables and closed forms."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("scipy")

from vector.sensors import camera as cam  # noqa: E402
from vector.sensors import diagnostics as dg  # noqa: E402
from vector.sensors import environment as env  # noqa: E402
from vector.sensors import fusion, library  # noqa: E402
from vector.sensors import inertial as im  # noqa: E402
from vector.sensors import placement as pl  # noqa: E402
from vector.sensors import ranging as rg  # noqa: E402
from vector.sensors import thermal as th  # noqa: E402
from vector.tools import sensing as tool  # noqa: E402

REF: dict[str, Any] = json.loads(
    (Path(__file__).parent / "fixtures" / "sensors_reference.json").read_text()
)
FN = {t[0]: t[4] for t in tool._TOOLS}


def run(name: str, **args: Any) -> tuple[dict[str, Any], str]:
    data, text = FN[name](tool.ARGS[name](**args))
    json.dumps(tool._clean(data), allow_nan=False)
    return data, text


# ---- camera


def test_projection_and_its_inverse_match_opencv() -> None:
    c = cam.from_lens(1920, 1080, 4.0, 3.0, (-0.28, 0.09, 0.0006, -0.0004, -0.012))
    pts, ref = np.array(REF["points"]), np.array(REF["uv"])
    uv, _ = cam.project(c, pts)
    assert np.abs(uv - ref).max() < 1e-9
    back = cam.undistort((ref - [c.cx, c.cy]) / [c.fx, c.fy], c.dist)[0]
    assert np.abs(back - pts[:, :2] / pts[:, 2:]).max() < 1e-9


def test_camera_calibration_finds_the_opencv_optimum() -> None:
    data, _ = run(
        "calibrate", target_m=REF["target"], views_px=REF["views"], width=1920, height=1080
    )
    ref = REF["calib"]
    assert not data["simulated"]
    assert data["rms_px"] == pytest.approx(ref["rms"], rel=1e-4)
    assert list(data["found"].values()) == pytest.approx(ref["k"], abs=0.02)
    assert list(data["dist"]) == pytest.approx(ref["dist"], abs=2e-4)


def test_calibration_errors_lie_within_their_stated_uncertainty() -> None:
    z = []
    for seed in range(12):
        data, _ = run("calibrate", seed=seed, views=8)
        z += [(data["found"][k] - data["truth"][k]) / data["sd"][k] for k in data["found"]]
    assert 0.7 < float(np.sqrt(np.mean(np.square(z)))) < 1.4


def test_lens_formulas() -> None:
    data, _ = run("camera", part="imx219", distance_m=2)
    assert data["fov_deg"]["horizontal"] == pytest.approx(62.3, abs=0.1)
    assert data["fov_deg"]["vertical"] == pytest.approx(48.8, abs=0.1)
    assert data["gsd_mm"] == pytest.approx(2 * 1.12 / 3.04, rel=1e-9)
    d = cam.depth_of_field(50, 8, 30, 5)  # hyperfocal 10.4667 m
    assert d["near_m"] == pytest.approx(3.39, abs=0.01)
    assert d["far_m"] == pytest.approx(9.53, abs=0.01)
    # shot noise alone: the signal to noise ratio is the root of the electrons
    assert float(cam.snr(10_000, 0)) == pytest.approx(100, rel=1e-3)


def test_a_folding_distortion_is_refused() -> None:
    with pytest.raises(ValueError, match="folds the image back"):
        run("camera", part="imx219", distortion=[-0.9])


# ---- thermal


def test_planck_band_and_thermal_camera() -> None:
    whole = float(th.band_exitance(300, 0.1, 1e4)[0])
    assert whole == pytest.approx(5.670374419e-8 * 300**4, rel=1e-5)
    # a quarter of the radiation lies below the wavelength of Wien's law
    part = float(th.band_exitance(1000, 1e-3, 2.8978)[0])
    assert part / (5.670374419e-8 * 1000**4) == pytest.approx(0.2501, abs=2e-4)
    black = th.apparent(310.15, 1.0, 293.15, (8, 14))
    assert black == pytest.approx(310.15, abs=1e-6)
    data, _ = run("thermal", part="lepton35", frames=16, around_c=26.85)
    assert data["netd_mk"] == pytest.approx(50 / 4, rel=0.01)
    assert data["ranges_m"]["detection"] / data["ranges_m"]["recognition"] == pytest.approx(4)
    _, text = run("thermal", part="mlx90640a", distance_m=5)
    assert "not reliable" in text


# ---- ranging


def test_thermal_cameras_are_compared_for_the_same_target() -> None:
    data, text = run("thermal", target_m=0.5, distance_m=15)
    ranges = [r["recognition_m"] for r in data["library"]]
    assert ranges == sorted(ranges, reverse=True) and data["part"] == data["library"][0]["part"]
    able = [r["name"] for r in data["library"] if r["recognition_m"] >= 15]
    assert (f"{len(able)} of {len(ranges)}" if able else "No thermal camera") in text
    assert all(n in text for n in able)
    assert f"{len(ranges)} of {len(ranges)}" in run("thermal", target_m=0.5, distance_m=0.5)[1]
    # one part's own answer and its row agree
    one = run("thermal", part="lepton35", target_m=0.5, distance_m=15)[0]
    row = next(r for r in one["library"] if r["part"] == "lepton35")
    assert row["recognition_m"] == pytest.approx(one["ranges_m"]["recognition"])


def test_air_in_front_of_a_thermal_camera_counts_once() -> None:
    full, _ = run("thermal", part="lepton35", distance_m=6)
    for air in (0.5, 0.25):
        d, _ = run("thermal", part="lepton35", distance_m=6, air=air)
        assert d["signal_to_noise"] == pytest.approx(air * full["signal_to_noise"], rel=0.07)
        assert d["netd_mk"] == pytest.approx(full["netd_mk"])
    _, text = run("thermal", part="lepton35", target_c=20, around_c=20)
    assert "does not stand out" in text and "can recognise" not in text


def test_sound_absorption_matches_iso_9613_1() -> None:
    # table 1 of ISO 9613-1, 70 % humidity, dB per km
    assert rg.absorption(1000, 20, 70) * 1000 == pytest.approx(4.98, rel=0.02)
    assert rg.absorption(1000, 10, 70) * 1000 == pytest.approx(3.66, rel=0.02)
    assert rg.absorption(8000, 10, 70) * 1000 == pytest.approx(117, rel=0.02)
    assert rg.sound_speed(20) == pytest.approx(343.2, abs=0.2)


def test_range_sensors() -> None:
    data, text = run("range", method="tof", freq_mhz=20, distance_m=9)
    assert data["ambiguity_m"] == pytest.approx(7.4948, abs=1e-3)
    assert data["reads_m"] == pytest.approx(9 - 7.4948, abs=1e-3)
    assert "would read" in text
    data, _ = run("range", method="radar", bandwidth_mhz=1000)
    assert data["resolution"]["range_m"] == pytest.approx(0.1499, abs=1e-4)
    near, _ = run("range", method="radar", distance_m=10)
    far, _ = run("range", method="radar", distance_m=20)
    assert near["snr_db"] - far["snr_db"] == pytest.approx(40 * math.log10(2), abs=1e-6)
    data, _ = run("range", method="lidar", distance_m=100)
    again, _ = run("range", method="lidar", distance_m=data["max_range_m"])
    assert again["snr"] == pytest.approx(5, rel=0.01)


def test_time_of_flight_noise_formula_against_a_simulation() -> None:
    signal, ambient, m, f = 20_000.0, 5_000.0, 0.7, 20e6
    rng = np.random.default_rng(1)
    phase = 2.0
    k = np.arange(4) * math.pi / 2
    taps = rng.poisson((signal + ambient) / 4 + m * signal / 4 * np.cos(k - phase), (200_000, 4))
    got = np.arctan2(taps[:, 1] - taps[:, 3], taps[:, 0] - taps[:, 2])
    sd = float(np.std(got)) * 299792458 / (4 * math.pi * f)
    assert rg.cw_tof(20, signal, ambient, m, read_e=0)["sd_m"] == pytest.approx(sd, rel=0.03)


# ---- environment


def test_temperature_tables() -> None:
    assert env.rtd_ohm(100) == pytest.approx(138.5055, abs=1e-3)  # IEC 60751
    assert env.rtd_ohm(-100) == pytest.approx(60.2558, abs=1e-3)
    for t in (-150, 0, 420):
        assert env.rtd_celsius(env.rtd_ohm(t)) == pytest.approx(t, abs=1e-6)
    for t, mv in ((100, 4.096), (500, 20.644), (1000, 41.276)):  # ITS-90 table, type K
        assert env.type_k_mv(t) == pytest.approx(mv, abs=1e-3)
    data, _ = run("environment", quantity="thermocouple", mv=19.644, cold_junction_c=25)
    assert data["celsius"] == pytest.approx(500, abs=0.05)


def test_air() -> None:
    assert env.dew_point(25, 50) == pytest.approx(13.9, abs=0.1)
    assert env.absolute_humidity(20, 100) == pytest.approx(17.3, abs=0.1)
    assert env.altitude(898.75) == pytest.approx(1000, abs=1)  # ICAO standard atmosphere
    assert env.altitude(540.20) == pytest.approx(5000, abs=2)
    data, _ = run("environment", quantity="gas", ppm=1000)
    assert data["mg_m3"] == pytest.approx(1800, rel=0.005)
    data, _ = run(
        "environment", quantity="particles", counts_cm3=[100], edges_um=[1.0, 1.0001], density=1
    )
    assert data["total"] == pytest.approx(100 * math.pi / 6, rel=1e-3)  # µg/m³


def test_environment_refuses_readings_outside_the_tables() -> None:
    for bad in (
        {"quantity": "rtd", "ohm": 1000},
        {"quantity": "rtd", "temperature_c": 900},
        {"quantity": "thermocouple", "temperature_c": 1700},
        {"quantity": "humidity", "temperature_c": 200},
        {"quantity": "particles", "counts_cm3": [1, 2], "edges_um": [1, 2]},
    ):
        with pytest.raises(ValueError):
            run("environment", **bad)


# ---- inertial


def test_allan_deviation_matches_allantools() -> None:
    al = im.allan(np.array(REF["rate"]), 100)
    assert al["tau_s"].tolist() == pytest.approx(REF["tau"])
    assert al["dev"].tolist() == pytest.approx(REF["adev"], rel=1e-9)
    x = im.noise(400_000, 100, 0.01, seed=5)[:, 0]
    a = im.allan(x, 100)
    assert im.read_allan(a["tau_s"], a["dev"], a["error"])["white"] == pytest.approx(0.01, rel=0.05)


def test_accelerometer_and_magnetometer_calibration_recover_known_errors() -> None:
    rng = np.random.default_rng(3)
    way = rng.normal(size=(30, 3))
    way /= np.linalg.norm(way, axis=1, keepdims=True)
    m = np.array([[1.02, 0.01, -0.02], [0, 0.97, 0.015], [0, 0, 1.01]])
    off = np.array([0.2, -0.1, 0.3])
    raw = im.G0 * way @ np.linalg.inv(m).T + off
    fit = im.calibrate_accelerometer(raw)
    assert np.abs(fit["matrix"] - m).max() < 1e-6 and np.abs(fit["offset"] - off).max() < 1e-6
    soft = np.array([[1.1, 0.1, 0.0], [0.1, 0.9, 0.05], [0, 0.05, 1.0]])
    fit = im.calibrate_magnetometer(50 * np.vstack([way, -way]) @ soft + [12, -7, 30], 50)
    assert fit["offset"] == pytest.approx([12, -7, 30], abs=1e-6)
    assert fit["rms_after"] < 1e-6
    with pytest.raises(ValueError, match="cover"):
        im.calibrate_accelerometer(np.tile([0, 0, 9.8], (12, 1)) + rng.normal(0, 0.01, (12, 3)))


def test_accelerometer_calibration_takes_the_stated_noise_and_says_what_it_knows() -> None:
    d, _ = run("calibrate", kind="accelerometer", noise=0.2)
    assert 0.1 < d["rms_after"] < 0.25
    rng = np.random.default_rng(3)
    way = rng.normal(size=(40, 3))
    way *= 9.80665 / np.linalg.norm(way, axis=1, keepdims=True)
    raw = way + np.array([0.2, -0.1, 0.3]) + rng.normal(0, 0.05, way.shape)
    d, _ = run("calibrate", kind="accelerometer", readings=raw.tolist())
    assert np.all(np.abs(np.array(d["offset"]) - [0.2, -0.1, 0.3]) < 3 * np.array(d["offset_sd"]))
    _, text = run("calibrate", kind="accelerometer", readings=raw[:9].tolist())
    assert "says nothing" in text
    with pytest.raises(ValueError, match="in g"):
        run("calibrate", kind="accelerometer", readings=(raw / 9.80665).tolist())


def test_library_values_reach_the_models() -> None:
    d, text = run("range", method="ultrasonic", part="hcsr04", distance_m=6)
    assert d["max_range_m"] == 4 and "out of its reach" in text
    d, _ = run("range", method="radar", part="iwr6843")
    assert "freq_ghz" in d["taken_from_part"] and d["resolution"]["range_m"] < 0.05
    slow, quick = (run("imu", part=p, seconds=10)[0] for p in ("bmi088", "adis16470"))
    assert (slow["drift_dph"], quick["drift_dph"]) == (2, 8)
    assert (
        run("imu", part="mpu6050", seconds=10, gyro_drift_dph=0)[0]["bias_instability_dph"] is None
    )


def test_no_answer_where_there_is_none() -> None:
    assert (
        "No usable signal" in run("range", method="lidar", extinction_per_km=50, distance_m=900)[1]
    )
    assert "No usable signal" in run("range", method="tof", distance_m=300)[1]
    d, text = run("environment", quantity="rtd", temperature_c=800, grade="AA")
    assert d["tolerance_k"] is None and "only defined" in text
    d, _ = run("environment", quantity="particles", counts_cm3=(100, 10), edges_um=(0.3, 5, 10))
    assert 0 < d["pm1"] < d["pm2_5"] < d["pm10"]


def test_attitude_filter_is_better_than_the_simple_one_and_honest_about_its_error() -> None:
    data, text = run("imu", part="mpu6050", seconds=40, rate_hz=50)
    rms = data["rms_deg"]
    assert rms["kalman"] < 0.5 * rms["complementary"] < rms["gyro_only"]
    ratio = rms["kalman"] / float(np.median(data["sd_deg"][len(data["sd_deg"]) // 3 :]))
    assert 0.4 < ratio < 2.0
    assert data["bias_left_dps"] < 0.05
    assert "Model, not a measurement" in tool.NOTE and "RMS" in text


# ---- fusion


def test_fusion_weights_and_outlier() -> None:
    out = fusion.combine([2.0, 2.1], [0.1, 0.2])
    assert out["value"] == pytest.approx(2.02) and out["sd"] == pytest.approx(0.0894, abs=1e-4)
    out = fusion.combine([2.0, 2.02, 2.9], [0.02, 0.02, 0.03])
    assert out["left_out"] == [2] and out["agree"]
    assert not fusion.combine([1.0, 2.0], [0.02, 0.02])["agree"]


def test_track_is_better_than_every_sensor_and_consistent() -> None:
    data, _ = run("fuse")
    assert data["rms_m"] < min(s["rms_m"] for s in data["sensors"])
    clean = [{"sd": 0.05, "rate": 50, "wrong": 0.0, "near": 0, "far": 10}]
    out = fusion.track(
        lambda t: 3 + np.sin(0.6 * t), 80, clean, 0.36 / math.sqrt(2), 1 / 0.6, seed=1
    )
    assert 0.9 < out["nis"] < 1.1 and out["refused"] < 5 and out["restarts"] == 0


def test_a_false_reading_at_the_start_does_not_carry_the_track_away() -> None:
    worst = 0.0
    for seed in [*range(60), 83, 168, 178, 215, 284]:
        d, _ = run("fuse", seed=seed)
        worst = max(worst, d["rms_m"])
        assert d["refused_share"] < 0.1 and d["peak_m"] < 0.5, seed
    assert worst < 0.05


def test_every_simulated_sensor_reads_at_its_own_rate() -> None:
    d, _ = run("fuse", far_m=3.4)
    assert [s["count"] for s in d["sensors"]] == [301, 601, 401]
    two = [dict(name="a", sd_m=0.1, rate_hz=25), dict(name="b", sd_m=0.1, rate_hz=30)]
    assert [s["count"] for s in run("fuse", sensors=two)[0]["sensors"]] == [501, 601]
    assert [s["count"] for s in run("fuse", sensors=[two[0] | {"rate_hz": 1000}], seconds=2)[0][
        "sensors"]] == [2001]  # fmt: skip


def test_a_target_out_of_reach_is_said() -> None:
    _, text = run("fuse", far_m=100)
    assert "Only" in text and "guess" in text
    none, text = run("fuse", near_m=200, far_m=300)
    assert none["rms_m"] is None and "no track" in text


# ---- choice, budget, filter


def test_choice_of_a_sensor_from_its_stated_values() -> None:
    d, text = run("choose", quantity="distance", value=5, error=0.03)
    fits = {r["key"] for r in d["sensors"] if r["fits"]}
    assert {"vlp16", "mb1010"} <= fits and not {"hcsr04", "tfminiplus", "vl53l1x"} & fits
    assert "mb1010" in fits and "MB1010" in text
    assert "rplidar_a1" in {r["key"] for r in d["sensors"] if r["not_stated"] == ["error"]}
    d, _ = run("choose", quantity="temperature", error=0.1)
    assert {r["key"] for r in d["sensors"] if r["fits"]} == {"tmp117", "sht45"}
    d, text = run("choose", quantity="distance", value=500, error=0.001)
    assert d["fitting"] == 0 and "None" in text
    for q in tool.QUANTITIES:
        assert run("choose", quantity=q)[0]["sensors"], q


def test_error_budget_against_hand_calculation() -> None:
    d, _ = run("budget", parts=[dict(name="a", size=0.3), dict(name="b", size=0.4, shape="sd")])
    assert d["combined_sd"] == pytest.approx(math.sqrt(0.03 + 0.16))
    assert d["expanded"] == pytest.approx(1.96 * d["combined_sd"], rel=0.02)
    one, _ = run("budget", parts=[dict(name="a", size=1)])  # 95 % of a flat distribution
    assert one["expanded"] == pytest.approx(0.95, abs=0.005) and one["worst"] == 1
    n, text = run("budget", samples=100, allowed=0.05)
    assert n["expanded"] >= n["floor"] * 0.99 and not n["enough"] and "Above" in text
    k, _ = run("budget", kelvin=20, reading=50, parts=[
        dict(name="gain", size=0.01, per="reading"), dict(name="drift", size=0.1, per="kelvin")])  # fmt: skip
    assert k["worst"] == pytest.approx(0.5 + 2)


def test_filters_against_theory() -> None:
    d, _ = run("filter", signal_hz=20)  # Butterworth: 3 dB at the corner
    assert d["signal_gain"] == pytest.approx(math.sqrt(0.5), rel=1e-6)
    # noise bandwidth of a fourth-order Butterworth is 1.026 times its corner
    assert d["noise_left"] == pytest.approx(math.sqrt(1.026 * 20 / 500), rel=0.01)
    d, text = run("filter")
    assert d["rms_error"]["after"] < d["rms_error"]["before"] and "980 Hz" in text
    # slow signals are late by 2.613 / (2 pi f) at order 4
    late, _ = run("filter", signal_hz=0.2)
    assert late["signal_delay_ms"] == pytest.approx(2613 / (2 * math.pi * 20), rel=0.02)
    both, _ = run("filter", both_ways=True)
    assert both["signal_delay_ms"] == 0
    hum, _ = run("filter", kind="notch", cut_hz=50, signal_hz=50, quality=5)
    assert hum["signal_gain"] < 1e-6
    d, text = run("filter", values=[1.0] * 50)
    assert d["filtered_sd"] < 1e-9 and not d["simulated"]
    with pytest.raises(ValueError, match="half the sampling"):
        run("filter", cut_hz=600)


# ---- diagnostics


def test_bearing_tones_and_damage() -> None:
    f = dg.bearing_tones(9, 7.94, 39.04, 0, 60)  # deep-groove 6205, multiples of the shaft
    assert f["outer_race"] == pytest.approx(3.5848, abs=1e-3)
    assert f["inner_race"] == pytest.approx(5.4152, abs=1e-3)
    assert f["cage"] == pytest.approx(0.39828, abs=1e-4)
    for seed in range(3):
        for fault in ("outer_race", "inner_race", "ball", "cage"):
            assert run("diagnostics", kind="bearing", fault=fault, seed=seed)[0]["found"] == fault
        assert run("diagnostics", kind="bearing", fault="none", seed=seed)[0]["found"] is None


def test_knocks_of_the_shaft_and_clean_tones_are_not_called_damage() -> None:
    rate, n = 12000, 48000
    t = np.arange(n) / rate
    for seed in range(4):
        rng = np.random.default_rng(seed)
        x = rng.normal(0, 0.4, n)
        for k in range(120):  # once per turn at 1800 rpm
            i = int(k / 30 * rate)
            s = t[: len(x[i : i + 48])]
            x[i : i + 48] += 4 * np.exp(-1500 * s) * np.sin(2 * math.pi * 2800 * s)
        d, _ = run("diagnostics", kind="bearing", acceleration=x.tolist())
        assert d["found"] is None, (seed, d["score"])
    d, _ = run("diagnostics", kind="bearing", acceleration=np.sin(2 * math.pi * 3000 * t).tolist())
    assert d["found"] is None


def test_very_fast_and_very_slow_bearings() -> None:
    d, text = run("diagnostics", kind="bearing", fault="inner_race", rpm=30000)
    assert d["score"]["inner_race"] is None and d["found"] is None and "too narrow" in text
    assert run("diagnostics", kind="bearing", fault="outer_race", rpm=100)[0]["found"] == (
        "outer_race"
    )


def test_vibration_velocity_and_zone() -> None:
    t = np.arange(8000) / 8000
    acc = 2 * math.pi * 100 * 0.004 * math.sqrt(2) * np.sin(2 * math.pi * 100 * t)  # 4 mm/s RMS
    data, _ = run("diagnostics", kind="vibration", acceleration=acc.tolist(), rate_hz=8000)
    assert data["velocity_rms_mm_s"] == pytest.approx(4, rel=1e-3)
    assert data["zone"] == "C" and not data["simulated"]


def test_current_and_voltage() -> None:
    data, text = run("diagnostics", shunt_mohm=10, gain=50, full_a=10, vref=3.3, bits=12)
    assert data["range_a"] == pytest.approx(6.6) and data["saturates"] and "saturates" in text
    assert data["loss_w"] == pytest.approx(1.0)
    data, text = run("diagnostics", kind="voltage", max_v=33, tolerance=0)
    assert data["at_pin_v"] == pytest.approx(3.0) and data["source_ohm"] == pytest.approx(
        9090.9, abs=0.1
    )
    assert "overloaded" in run("diagnostics", kind="voltage", max_v=60)[1]


# ---- placement


def _brute(e: pl.Eye, p: Any, boxes: list[pl.Block]) -> bool:
    """March along the line of sight."""
    at = np.array(e.at)
    for s in np.linspace(0, 1, 2001)[1:-1]:
        q = at + s * (p - at)
        for b in boxes:
            a = math.radians(b.yaw_deg)
            d = q - np.array(b.centre)
            u = [
                d[0] * math.cos(a) + d[1] * math.sin(a),
                -d[0] * math.sin(a) + d[1] * math.cos(a),
                d[2],
            ]
            if all(abs(x) < h / 2 for x, h in zip(u, b.size, strict=True)):
                return True
    return False


def test_line_of_sight_against_marching_along_the_line() -> None:
    rng = np.random.default_rng(4)
    boxes = [pl.Block((2, 1, 0.5), (1, 0.5, 1), 30), pl.Block((3, -1, 1), (0.4, 1.5, 2), -15)]
    e = pl.Eye("e", (0, 0, 2), 0, -20, 90, 60, 10)
    pts = np.column_stack(
        [rng.uniform(1, 6, 150), rng.uniform(-3, 3, 150), rng.uniform(0, 1.5, 150)]
    )
    got = pl.blocked(np.array(e.at), pts, boxes)
    assert int(np.sum(got != [_brute(e, p, boxes) for p in pts])) <= 1  # grazing rays


def test_seen_area_matches_the_closed_forms() -> None:
    # looking straight down from 3 m: the footprint is a rectangle
    data, _ = run(
        "coverage", area_m=(10, 10), step_m=0.05, boxes=[],
        sensors=[{"name": "c", "at": (5, 5, 3), "pitch_deg": -90, "h_fov_deg": 60, "v_fov_deg": 40}],
    )  # fmt: skip
    want = 4 * 9 * math.tan(math.radians(30)) * math.tan(math.radians(20))
    assert data["share"] * data["free_m2"] == pytest.approx(want, rel=0.03)
    # a cone gives a circle
    data, _ = run(
        "coverage", area_m=(10, 10), step_m=0.05, boxes=[],
        sensors=[{"name": "u", "at": (5, 5, 3), "pitch_deg": -90, "h_fov_deg": 40, "shape": "cone"}],
    )  # fmt: skip
    want = math.pi * (3 * math.tan(math.radians(20))) ** 2
    assert data["share"] * data["free_m2"] == pytest.approx(want, rel=0.03)


def test_chosen_places_are_near_the_best_possible() -> None:
    rng = np.random.default_rng(2)
    for _ in range(10):
        seen = rng.random((12, 200)) < rng.uniform(0.1, 0.5)
        mine = seen[pl.choose(seen, np.ones(12), 3)].any(0).sum()
        best = seen[pl.best_cover(seen, 3)].any(0).sum()
        assert mine >= (1 - 1 / math.e) * best
    one, _ = run("coverage", count=1)
    three, text = run("coverage", count=3)
    assert three["share"] > one["share"] and "not proven" in text


# ---- library, tools and chat


def test_library_is_consistent_and_says_what_it_is() -> None:
    assert len(library.SENSORS) >= 40 and len(library.BY_KEY) == len(library.SENSORS)
    assert library.problems() == []
    data, text = run("library", kind="lidar")
    assert {p["kind"] for p in data["parts"]} == {"lidar"} and "check before" in text
    with pytest.raises(ValueError, match="there are: imx219"):
        run("camera", part="vlp16")
    with pytest.raises(ValueError, match="give focal_mm"):
        run("camera", part="imx477")


@pytest.mark.parametrize(
    ("text", "tool_id", "args"),
    [
        ("field of view of the IMX219 at 2 m", "sensor.camera", {"part": "imx219", "distance_m": 2}),
        ("مجال رؤية كاميرا IMX219 على بعد 2 م", "sensor.camera", {"part": "imx219", "distance_m": 2}),
        ("dew point at 25 °C and 60 %", "sensor.environment",
         {"quantity": "humidity", "temperature_c": 25, "humidity": 60}),
        ("نقطة الندى عند 25 درجة ورطوبة 60%", "sensor.environment",
         {"quantity": "humidity", "temperature_c": 25, "humidity": 60}),
        ("what temperature is 138.5 ohm on a Pt100", "sensor.environment",
         {"quantity": "rtd", "ohm": 138.5}),
        ("place 3 cameras in an 8 x 6 m room", "sensor.coverage",
         {"count": 3, "area_m": [8, 6], "boxes": [], "step_m": 0.1}),
        ("place 3 cameras in an 8 x 6 m room with a pillar", None, None),
        ("which camera should I buy", None, None),
        ("Which sensor can measure 5 m with 1 cm accuracy?", "sensor.choose",
         {"quantity": "distance", "value": 5, "error": 0.01}),
        ("أي مستشعر يمكنه قياس مسافة 5 م بدقة 1 سم؟", "sensor.choose",
         {"quantity": "distance", "value": 5, "error": 0.01}),
        ("What is the range of the HC-SR04?", "sensor.range",
         {"method": "ultrasonic", "part": "hcsr04"}),
        ("which sensor can smell coffee at 5 m", None, None),
    ],
)  # fmt: skip
def test_chat_requests_are_read_exactly_or_left_to_the_planner(
    text: str, tool_id: str | None, args: dict[str, Any] | None
) -> None:
    from vector.core.engines import read_intent

    got = read_intent(text)
    assert (got.tool_id if got else None) == tool_id
    if got and args is not None:
        assert got.arguments == args
        FN[got.tool_id.split(".")[1]](tool.ARGS[got.tool_id.split(".")[1]](**got.arguments))


def test_examples_and_shapes_are_valid_for_the_tools() -> None:
    from vector.core.result_shapes import EXAMPLES, RESULT_SHAPES

    for key in tool.ARGS:
        data, text = run(key, **EXAMPLES[f"sensor.{key}"])
        out = {"data": json.loads(json.dumps(tool._clean(data))), "text": text}
        for path, _ in RESULT_SHAPES[f"sensor.{key}"]:
            x: Any = out
            for part in path.replace("]", "").replace("[", ".").split("."):
                x = x[int(part)] if part.isdigit() else x[part]
            assert x is not None, path


def test_limits_on_the_size_of_a_request() -> None:
    from pydantic import ValidationError

    for key, bad in (
        ("coverage", {"area_m": (1000, 1000), "step_m": 0.02}),
        ("coverage", {"height_m": float("nan")}),
        ("imu", {"part": "bmi088", "seconds": 10_000}),
        ("diagnostics", {"acceleration": [1.0] * 100}),
        ("calibrate", {"target_m": [(0, 0)] * 6}),
    ):
        with pytest.raises(ValidationError):
            tool.ARGS[key](**bad)


def test_a_calculation_ends_by_itself() -> None:
    from vector.kernel import budget

    with budget.limit(-1), pytest.raises(budget.TooLong):
        run("imu", seconds=30, gyro_noise_dps=0.01, acc_noise_ug=100)
    with budget.limit(60, lambda: True), pytest.raises(budget.TooLong, match="cancelled"):
        run("calibrate", kind="camera")
    # a damage tone far above the sampling rate made one step per impact, millions of them
    with pytest.raises(ValueError, match="sampling rate"):
        run("diagnostics", kind="bearing", fault="ball", ball_mm=0.3, pitch_mm=5000, rpm=60000)


def test_inputs_without_a_single_step_are_refused() -> None:
    with pytest.raises(ValueError):
        run("environment", quantity="particles", counts_cm3=[], edges_um=[1.0])
    with pytest.raises(ValueError, match="time step"):
        run("fuse", sensors=[{"name": "a", "sd_m": 0.1, "rate_hz": 0.1}], seconds=1)


# ---- second review of M4


def _sent(client: Any, auth: Any, tool: str, body: dict[str, Any]) -> dict[str, Any]:
    r = client.post(f"/api/v1/sensors/{tool}", json=body, headers=auth)
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()["output"]["data"]
    return out


def test_library_values_reach_the_models_through_the_api(client: Any, auth: Any) -> None:
    """The route used to send every default as if the owner had typed it."""
    d = _sent(client, auth, "range", {"method": "radar", "part": "iwr6843"})
    assert d["resolution"]["range_m"] == pytest.approx(0.0375, rel=0.01)
    assert "bandwidth_mhz" in d["taken_from_part"] and "antennas" in d["taken_from_part"]
    own = _sent(client, auth, "range", {"method": "radar", "part": "iwr6843", "bandwidth_mhz": 500})
    assert own["resolution"]["range_m"] == pytest.approx(0.3, rel=0.01)


@pytest.mark.parametrize(
    ("ask", "fits"),
    [
        ({"quantity": "temperature", "value": 1000, "error": 0.5}, []),
        ({"quantity": "temperature", "value": 45, "least": -15, "error": 0.2}, ["tmp117"]),
        ({"quantity": "particles", "value": 5000, "error": 10}, []),
        ({"quantity": "particles", "value": 80, "error": 10}, ["pms5003", "sps30"]),
        ({"quantity": "gas", "value": 2000, "error": 70}, []),
        ({"quantity": "gas", "value": 2000, "error": 90}, ["scd30"]),
        ({"quantity": "humidity", "value": 95}, []),
        ({"quantity": "distance", "value": 0.005}, []),
        ({"quantity": "temperature", "value": -30}, []),
        ({"quantity": "gas", "value": 100, "error": 50}, []),
        ({"quantity": "rotation", "value": 500, "error": 1}, []),
    ],
)
def test_a_sensor_fits_only_when_everything_asked_is_known(ask: Any, fits: list[str]) -> None:
    d, _ = run("choose", **ask)
    assert [r["key"] for r in d["sensors"] if r["fits"]] == fits


def test_noise_alone_is_not_called_the_error() -> None:
    d, text = run("choose", quantity="rotation", value=500, error=1)
    assert (d["maybe"] > 0 and "noise alone" in text) or "offset" in d["sensors"][0]["not_stated"]


@pytest.mark.parametrize(
    ("kind", "cut", "hz", "order"),
    [("highpass", 1, 5, 4), ("lowpass", 20, 20, 4), ("lowpass", 20, 5, 4), ("notch", 50, 5, 2),
     ("bandpass", 5, 8, 2)],
)  # fmt: skip
def test_the_delay_of_a_sine_is_the_one_a_long_sine_shows(
    kind: str, cut: float, hz: float, order: int
) -> None:
    import numpy as np

    from vector.sensors import filters as fl

    rate = 1000.0
    d, text = run("filter", kind=kind, rate_hz=rate, cut_hz=cut, signal_hz=hz, order=order,
                   **({"top_hz": 20} if kind == "bandpass" else {}))  # fmt: skip
    sos = fl.design(kind, rate, cut, 20 if kind == "bandpass" else None, order, 30)
    t = np.arange(20000) / rate
    out = fl.run(sos, np.sin(2 * np.pi * hz * t), False)[10000:]
    t = t[10000:]
    turn = np.angle(np.sum(out * np.exp(-2j * np.pi * hz * t)) * 1j)
    late = -turn / (2 * np.pi * hz)
    period = 1 / hz
    off = (d["signal_delay_ms"] / 1000 - late + period / 2) % period - period / 2
    assert abs(off) < 2e-4
    assert ("early" in text) == (d["signal_delay_ms"] < 0)


def test_a_highpass_does_not_make_a_clean_signal_late() -> None:
    d, _ = run("filter", kind="highpass", cut_hz=1, signal_hz=5)
    assert d["signal_delay_ms"] == pytest.approx(-16.7, abs=0.3)
    assert d["rms_error"]["after"] < 1.05 * d["rms_error"]["before"]


def test_too_few_readings_for_both_ways_are_explained() -> None:
    with pytest.raises(ValueError, match="at least 52 readings"):
        run("filter", kind="bandpass", cut_hz=5, top_hz=20, order=8, both_ways=True,
             values=[0.0, 1.0] * 20)  # fmt: skip


def test_damage_on_a_shaft_line_is_not_cleared() -> None:
    args = {"kind": "bearing", "balls": 8, "ball_mm": 10, "pitch_mm": 40}
    d, text = run("diagnostics", fault="outer_race", **args)
    assert d["found"] is None and "outer_race" in d["on_shaft_line"]
    assert "cannot be judged" in text and "no damage pattern" not in text


def test_a_track_seen_by_one_sensor_all_the_time_is_not_a_guess() -> None:
    d, text = run("fuse")
    assert d["seen_share"] == 1 and "guess" not in text


def test_a_span_is_not_read_as_an_accuracy() -> None:
    from vector.core.engines import read_intent

    assert read_intent("Which sensor can measure 1 cm to 5 m?") is None
    got = read_intent("ما مدى المستشعر HC-SR04؟")
    assert got is not None and got.arguments["part"] == "hcsr04"
