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
    t = np.arange(4000) / 50
    truth = 3 + np.sin(0.6 * t)
    clean = [{"sd": 0.05, "every": 1, "wrong": 0.0, "near": 0, "far": 10}]
    out = fusion.track(t, truth, clean, 0.36 / math.sqrt(2), 1 / 0.6, seed=1)
    assert 0.9 < out["nis"] < 1.1 and out["refused"] < 5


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
