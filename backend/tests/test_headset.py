"""Head-mounted displays and audio (Directive #6 M6) against closed forms and published tables."""

from __future__ import annotations

import asyncio
import json
import math
from importlib.util import find_spec
from pathlib import Path
from typing import Any

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("scipy")

from vector.headset import audio as au  # noqa: E402
from vector.headset import fit, panels, radio  # noqa: E402
from vector.headset import register as reg  # noqa: E402
from vector.headset.optics_spec import GLASSES, OpticsSpec, simple_fov  # noqa: E402
from vector.sensors.camera import rodrigues  # noqa: E402
from vector.tools import headset as tool  # noqa: E402
from vector.tools.sensing import _clean  # noqa: E402

FN = {t[0]: t[4] for t in tool._TOOLS}
optics = pytest.mark.skipif(find_spec("optiland") is None, reason="forge extra not installed")


def run(name: str, **args: Any) -> tuple[dict[str, Any], str]:
    data, text = FN[name](tool.ARGS[name](**args))
    json.dumps(_clean(data), allow_nan=False)
    return data, text


# ---- optics


def trace(**args: Any) -> dict[str, Any]:
    import vector.forge.catalog  # noqa: F401 - the registry must load first
    from vector.forge.ops.optics import analyse

    return analyse(OpticsSpec(**args))


@optics
def test_a_thin_lens_gives_the_textbook_picture() -> None:
    # small lens, small picture: f, magnifier field of view and pixels per degree by hand
    r = trace(kind="singlet", focal_mm=100, lens_mm=20, glass="n-bk7", display_w_mm=8,
              display_h_mm=8, pixels_w=800, pixels_h=800, image_m=1000, pupil_mm=2)  # fmt: skip
    assert r["focal_traced_mm"][0] == pytest.approx(100, rel=2e-3)
    assert r["fov_deg"]["horizontal"] == pytest.approx(simple_fov(8, 100), rel=5e-3)
    assert r["pixels_per_degree"] == pytest.approx(math.radians(1) * 100 / 0.01, rel=2e-3)
    assert r["verified"] and r["field"]["blur_arcmin"][0] < 0.5


@optics
def test_rays_through_a_thick_lens_agree_with_snells_law_by_hand() -> None:
    # a second ray tracer, written out here: circle and line, then the law of refraction
    import vector.forge.catalog  # noqa: F401
    from vector.forge.ops.optics import System

    s = OpticsSpec(kind="singlet", focal_mm=50, lens_mm=45, glass="n-sf11", eye_relief_mm=15)
    sy = System(s)
    n, thick = GLASSES["n-sf11"][0], sy.thick
    # equal curvatures c and -c with this thickness: 1/f = (n-1)(2c - (n-1) t c²/n)
    k = (n - 1) * thick / n
    c = (1 - math.sqrt(1 - k / ((n - 1) * 50))) / k
    n = float(sy.o.surfaces[2].material_post.n(0.5461).item())  # the trace runs at the green line

    def bend(d: Any, normal: Any, ratio: float) -> Any:
        cos = -float(normal @ d)
        return ratio * d + (ratio * cos - math.sqrt(1 - ratio**2 * (1 - cos**2))) * normal

    for angle, height in [(0, 1.5), (10, 0), (20, 0), (20, 1.5), (25, -1.0)]:
        # every ray of a direction lies on a line through the virtual image 2 m ahead
        a = math.atan(math.tan(math.radians(angle)) - height / 2000)
        x, d = np.array([0.0, height]), np.array([math.cos(a), math.sin(a)])
        for middle, r, side, ratio in [(15 + 1 / c, 1 / c, -1, 1 / n),
                                       (15 + thick - 1 / c, 1 / c, 1, n)]:  # fmt: skip
            m = x - np.array([middle, 0.0])
            half = float(m @ d)
            x = x + (-half + side * math.sqrt(half**2 - float(m @ m) + r * r)) * d
            d = bend(d, -side * (x - np.array([middle, 0.0])) / r, ratio)
        lands = x[1] + (sy.focus - x[0]) * d[1] / d[0]
        got = sy.shoot(0.0, np.array([height]), 0.0, np.array([math.tan(math.radians(angle))]))
        assert float(got["v"][0]) == pytest.approx(lands, abs=1e-3), (angle, height)


@optics
def test_colour_error_follows_the_abbe_number() -> None:
    # transverse colour of a thin lens at the pupil: angle / V between the F and C lines
    r = trace(kind="singlet", focal_mm=100, lens_mm=40, glass="polycarbonate", display_w_mm=20,
              display_h_mm=0.1 * 20, pixels_w=2000, pixels_h=200, image_m=1000, eye_relief_mm=50,
              pupil_mm=1)  # fmt: skip
    # the chief ray crosses the lens 50 mm from the eye: half of the full axial shift shows
    shift = 0.01 * r["field"]["colour_px"][-1]
    height = math.hypot(10, 1)
    assert shift == pytest.approx(height * 50 / 100 / GLASSES["polycarbonate"][1], rel=0.15)


@optics
def test_a_concave_mirror_focuses_at_half_its_radius_without_colour() -> None:
    r = trace(kind="birdbath", focal_mm=40, lens_mm=36, display_w_mm=8, display_h_mm=4.5,
              pixels_w=1920, pixels_h=1080, image_m=1000)  # fmt: skip
    assert r["focal_traced_mm"][0] == pytest.approx(40, rel=2e-3)
    assert max(r["field"]["colour_px"]) == pytest.approx(0, abs=1e-9)
    assert r["light"]["display_share"] == pytest.approx(0.125)
    assert r["light"]["outside_share"] == pytest.approx(0.25)


@optics
def test_a_tilted_mirror_is_astigmatic_as_coddington_says() -> None:
    t = 25.0
    r = trace(kind="combiner", focal_mm=100, lens_mm=60, tilt_deg=t, eye_relief_mm=60,
              display_w_mm=4, display_h_mm=4, image_m=1000, pupil_mm=1)  # fmt: skip
    # at a display near the mean focus the chief ray scale is d(1 - e/f) + e of each plane;
    # with the pupil e in front of the mirror and the display d behind it
    radius = 4 * 100 / (math.cos(math.radians(t)) + 1 / math.cos(math.radians(t)))
    across = radius / 2 / math.cos(math.radians(t))
    within = radius / 2 * math.cos(math.radians(t))
    d, e = 100 - 100**2 / 1e6, 60.0
    want = [d * (1 - e / f) + e for f in (across, within)]
    assert r["focal_traced_mm"] == pytest.approx(want, rel=5e-3)


@optics
def test_an_aspheric_lens_is_sharper_and_its_distortion_can_be_undone() -> None:
    a, b = trace(kind="singlet", focal_mm=50), trace(kind="aspheric", focal_mm=50)
    assert b["field"]["blur_arcmin"][6] < 0.4 * a["field"]["blur_arcmin"][6]
    assert b["distortion"]["after_correction_px"] < 1 < abs(b["distortion"]["corner_percent"])


@optics
def test_glass_values_are_those_of_the_catalogue() -> None:
    from optiland.materials import Material

    for name in ("N-BK7", "N-SF11", "N-LAK22"):
        m = Material(name)
        n, v, _ = GLASSES[name.lower()]
        nd, nf, nc = (float(np.squeeze(m.n(w))) for w in (0.5876, 0.4861, 0.6563))
        assert n == pytest.approx(nd, abs=2e-4) and v == pytest.approx(
            (nd - 1) / (nf - nc), rel=3e-3
        )


@optics
def test_optics_run_in_the_isolated_worker(tmp_path: Path) -> None:
    from vector.forge.runner import ArtifactStore, ForgeRunner

    runner = ForgeRunner(ArtifactStore(tmp_path))
    spec = {"kind": "birdbath", "focal_mm": 40, "lens_mm": 36, "display_w_mm": 15.6,
            "display_h_mm": 8.7, "pixels_w": 1920, "pixels_h": 1080}  # fmt: skip
    out = asyncio.run(runner.run("optics.display", {"optics": spec}, "quick"))
    assert out["ok"], out.get("error")
    assert out["result"]["verified"] and "optiland" in out["engines"]
    text = tool._optics_text(out["result"])
    assert "against the scene behind" in text


def test_impossible_optics_are_refused() -> None:
    for bad in (
        {"focal_mm": 10, "lens_mm": 40},
        {"kind": "birdbath", "focal_mm": 10},
        {"pupil_mm": math.nan},
    ):
        with pytest.raises(ValueError):
            OpticsSpec(**bad)


# ---- displays


def test_panel_sizes_agree_with_their_names() -> None:
    for p in panels.PANELS:
        if p.key == "phone_55_fhd":
            continue  # the entry is half of the named panel
        inch = next(w for w in p.name.split() if w.replace(".", "").isdigit())
        assert p.diagonal_in == pytest.approx(float(inch), rel=0.12), p.key
        assert p.to_check


def test_display_choice_names_what_is_missing() -> None:
    d, text = run("display", fov_deg=100, pixels_per_degree=60)
    assert d["fitting"] == 0 and "sharpness" in text
    d, _ = run("display", fov_deg=30, pixels_per_degree=40, light_share=0.125, nits_at_eye=100)
    best = d["displays"][0]
    assert best["fits"] and best["nits_at_eye"] == pytest.approx(best["nits"] / 8)


# ---- overlay


def test_alignment_recovers_an_exact_projection() -> None:
    rng = np.random.default_rng(3)
    k = reg.view_matrix((40, 25), (1920, 1080))
    head = reg.rigid(rodrigues(np.array([0.1, -0.2, 0.3])), np.array([0.4, 0.1, 1.6]))
    eye = np.array([0.05, 0.03, -0.02])
    local = np.column_stack([rng.uniform(0.5, 3, 12), rng.uniform(-0.3, 0.3, (12, 2))])
    world = local @ head[:3, :3].T + head[:3, 3]
    uv, ahead = reg.to_display(k, head, eye, world)
    assert np.all(ahead > 0)
    m, e = reg.align(local, uv)
    assert np.abs(e).max() < 1e-6
    new = np.array([[1.0, 0.1, 0.05], [2.5, -0.4, 0.2]])
    there, _ = reg.to_display(k, np.eye(4), eye, new)
    assert reg.apply(m, new) == pytest.approx(there, abs=1e-6)


def test_points_in_one_plane_or_too_few_are_refused() -> None:
    flat = [(1.0, 0.1 * i, 0.05 * i * i, 100.0 * i, 50.0 * i) for i in range(8)]
    with pytest.raises(ValueError, match="plane"):
        run("overlay", points=flat)
    with pytest.raises(ValueError, match="6 points"):
        run("overlay", points=flat[:4])


def test_delay_moves_the_drawing_by_speed_times_time() -> None:
    d, _ = run("overlay", prediction=False, latency_ms=50, head_dps=100, angle_sd_deg=0,
                  place_sd_mm=0, eye_sd_mm=0, distortion_px=0)  # fmt: skip
    focal = 1920 / 2 / math.tan(math.radians(20))
    assert d["budget"]["total_px"] == pytest.approx(focal * math.radians(5), rel=1e-6)
    ahead, _ = run("overlay", prediction=True, latency_ms=50)
    late, _ = run("overlay", prediction=False, latency_ms=50)
    assert ahead["view"]["rms_px"] < 0.2 * late["view"]["rms_px"]
    # an eye 3 mm off, image at 2 m, thing at 1 m: 3 mm × (1/1 − 1/2) per metre
    d, _ = run("overlay", eye_sd_mm=3, angle_sd_deg=0, place_sd_mm=0, latency_ms=0, distortion_px=0)
    assert d["budget"]["total_px"] == pytest.approx(focal * 0.0015, rel=1e-6)


# ---- head tracking


def test_marker_pose_finds_the_camera() -> None:
    k = reg.view_matrix((90, 67.5), (640, 480))
    r = rodrigues(np.array([0.05, 0.1, -0.2]))
    t = np.array([0.1, -0.05, 1.65])
    wall = reg.room_markers(30, 1)
    uv, ahead = reg.to_display(k, reg.rigid(r, t), np.zeros(3), wall)
    ok = ahead > 0.3
    gr, gt, cov = reg.marker_pose(k, wall[ok], uv[ok], np.eye(3), np.array([0, 0, 1.6]), 0.5)
    assert gr == pytest.approx(r, abs=1e-8) and gt == pytest.approx(t, abs=1e-8)
    # the stated covariance is that of repeated noisy measurements
    rng = np.random.default_rng(0)
    got = [
        reg.marker_pose(k, wall[ok], uv[ok] + rng.normal(0, 0.5, uv[ok].shape), r, t, 0.5)[1]
        for _ in range(300)
    ]
    assert np.std(got, 0) == pytest.approx(np.sqrt(np.diag(cov))[3:], rel=0.15)


def test_both_sensors_together_beat_each_alone_and_state_their_error() -> None:
    for seed in (1, 5):
        d, _ = run("track", seed=seed)
        r = d["rms_deg"]
        assert r["fused"] < 0.3 * r["camera_only"] < 0.1 * r["gyro_only"]
        assert 0.6 < r["fused"] / d["stated_sd_deg"] < 1.6
        assert d["place_rms_mm"]["fused"] < d["place_rms_mm"]["camera_only"]
        assert d["late_deg"]["predicted"] < 0.1 * d["late_deg"]["as_is"]


def test_without_a_camera_the_error_is_the_gyro_bias() -> None:
    d, _ = run("track", gyro_noise_dps=0.0005, gyro_bias_dps=0.5, swing_deg=2, seconds=20)
    size = 0.5 * math.sqrt(1 + 0.7**2 + 0.5**2)
    assert d["gyro_only_end_deg"] == pytest.approx(size * 20, rel=0.03)


# ---- audio


def test_closed_box_follows_small() -> None:
    b = au.closed_box(40, 0.4, 0.45, 50, 50 / ((0.7071 / 0.4) ** 2 - 1), 130, 5)
    assert b["q"] == pytest.approx(0.7071, rel=1e-4)
    assert b["f3_hz"] == pytest.approx(b["resonance_hz"], rel=1e-3)  # Butterworth
    r = au.box_response(np.array([b["f3_hz"], b["resonance_hz"], 1e6]), b["resonance_hz"], b["q"])
    assert r == pytest.approx([-3.01, 20 * math.log10(b["q"]), 0], abs=0.01)
    # 1 % efficient drivers give 92 dB for 1 W at 1 m
    assert b["sensitivity_db"] - 10 * math.log10(b["efficiency"]) == pytest.approx(112.1, abs=0.1)


def test_safe_listening_time_is_niosh() -> None:
    assert [au.safe_hours(x) for x in (85, 88, 100)] == pytest.approx([8, 4, 0.25])


def test_array_gain_has_its_known_limits() -> None:
    half = au.C / 2000 / 2
    p = au.layout("broadside", 8, half)
    assert au.directivity(au.weights(p, 2000, "sum"), p, 2000) == pytest.approx(
        10 * math.log10(8), abs=1e-6
    )
    # a dense end-fire array tends to N² against noise from everywhere
    q = au.layout("endfire", 3, 0.01)
    w = au.weights(q, 500, "super", self_noise_db=-200)
    assert au.directivity(w, q, 500) == pytest.approx(20 * math.log10(3), abs=0.1)
    # the bound on microphone noise holds, the talker passes unchanged
    w = au.weights(q, 300, "super")
    assert np.sum(np.abs(w) ** 2) <= 10 * (1 + 1e-6)
    assert np.vdot(w, au.steering(q, 300, 0.0)) == pytest.approx(1)


def test_noise_suppression_improves_the_voice() -> None:
    d, _ = run("microphones", snr_db=0, seed=4)
    assert d["one_mic_db"] == pytest.approx(0, abs=0.5)
    assert d["gain_db"] > 4 and d["total_gain_db"] > 7
    clean, _ = run("microphones", snr_db=30)
    assert clean["both_db"] > 20  # little is lost when there is little noise


def test_the_sound_can_be_heard() -> None:
    import base64
    import io
    import wave

    d, _ = run("microphones", listen=True, seconds=1)
    for k in ("before", "after"):
        with wave.open(io.BytesIO(base64.b64decode(d["wav"][k]))) as w:
            assert w.getframerate() == 16000 and w.getnframes() == 16000


# ---- radio


def test_path_loss_and_sensitivity() -> None:
    assert radio.free_space_db(1000, 2400) == pytest.approx(32.45 + 20 * math.log10(2400), abs=0.01)
    assert radio.path_db(100, 868, "office") - radio.path_db(10, 868, "office") == pytest.approx(30)
    # Semtech SX1276 data sheet, 125 kHz: −123, −126, −129, −132, −133, −136 dBm
    got = [radio.lora_sensitivity(sf, 125) for sf in range(7, 13)]
    assert got == pytest.approx([-123, -126, -129, -132, -133, -136], abs=2.1)


def test_lora_airtime_is_that_of_the_semtech_calculator() -> None:
    # 20 bytes, 125 kHz, 4/5, 8 symbols, header and CRC
    for sf, ms in ((7, 56.576), (9, 185.344), (10, 370.688), (12, 1318.912)):
        assert radio.lora_airtime(20, sf, 125)["airtime_ms"] == pytest.approx(ms, abs=0.001)


def test_the_reach_is_where_the_reserve_ends() -> None:
    d, _ = run("radio", link="ble", distance_m=10, fade_db=12)
    far = next(r for r in d["rates"] if r["name"] == "1m")["range_m"]
    d, _ = run("radio", link="ble", distance_m=far, fade_db=12)
    row = next(r for r in d["rates"] if r["name"] == "1m")
    assert row["margin_db"] == pytest.approx(12, abs=1e-6)
    d, text = run("radio", link="lora", distance_m=100, interval_s=60)
    assert "SF12" in text and "1 %" in text
    with pytest.raises(ValueError, match="5 GHz"):
        run("radio", link="wifi", bandwidth_mhz=80)


# ---- fit and surroundings


def test_fit_counts_people_and_neck_load() -> None:
    d, _ = run(
        "fit",
        ipd_mm=(64, 64),
        eyebox_mm=3.4,
        circumference_mm=(0, 1000),
        mass_g=500,
        forward_mm=100,
    )
    assert d["people"]["men"]["eyes"] == pytest.approx(0.6827, abs=1e-3)  # one standard deviation
    assert d["torque_nm"] == pytest.approx(0.5 * 9.80665 * 0.1)
    assert d["counterweight_g_at_100mm"] == pytest.approx(500)
    with pytest.raises(ValueError, match="smaller"):
        run("fit", ipd_mm=(70, 60))


def test_heat_index_is_the_weather_service_table() -> None:
    f = lambda t, rh: fit.heat_index((t - 32) / 1.8, rh) * 1.8 + 32  # noqa: E731
    for t, rh, want in ((80, 40, 80), (90, 70, 105), (100, 40, 109), (90, 50, 95), (86, 90, 105)):
        assert f(t, rh) == pytest.approx(want, abs=1.3)


def test_surroundings_flag_low_oxygen_and_high_gas() -> None:
    d, text = run("surroundings", oxygen_percent=19, co_ppm=50, pm25_ug_m3=5)
    assert {r["key"]: r["state"] for r in d["readings"]} == {
        "oxygen_percent": "alarm", "co_ppm": "caution", "pm25_ug_m3": "ok"}  # fmt: skip
    assert "Not a certified" in text
    for bad in ({}, {"temperature_c": 30}):
        with pytest.raises(ValueError):
            run("surroundings", **bad)


def test_calculations_end_by_themselves() -> None:
    from vector.kernel import budget

    for name in ("track", "microphones"):
        with budget.limit(-1), pytest.raises(budget.TooLong):
            run(name)


def test_indoor_reach_stops_where_the_loss_figures_stop() -> None:
    from vector.tools.headset import RadioArgs, _radio

    d, text = _radio(RadioArgs(link="lora", place="office"))
    assert d["longest_m"] == 100 and all(r["beyond"] for r in d["rates"])
    assert "more than 100 m (SF12)" in text
    assert "a guess" in _radio(RadioArgs(link="lora", place="office", distance_m=300))[1]
    d, text = _radio(RadioArgs(link="ble", place="office"))
    assert d["longest_m"] < 100 and "more than" not in text


@pytest.mark.parametrize(
    ("said", "tool", "args"),
    [
        ("BLE link budget at 30 m in an office", "radio",
         {"link": "ble", "distance_m": 30.0, "place": "office"}),
        ("How far does LoRa reach outdoors?", "radio", {"link": "lora", "place": "outdoor"}),
        ("heat index at 35 °C and 60 % humidity", "surroundings",
         {"temperature_c": 35.0, "humidity": 60.0}),
        ("Neck torque of a 350 g headset 60 mm ahead of the ear", "fit",
         {"mass_g": 350.0, "forward_mm": 60.0}),
        ("Which micro display for a 40° field of view at 30 pixels per degree?", "display",
         {"fov_deg": 40.0, "pixels_per_degree": 30.0}),
        ("مؤشر الحرارة عند ٣٥ درجة مئوية ورطوبة ٦٠٪", "surroundings",
         {"temperature_c": 35.0, "humidity": 60.0}),
        ("مدى بلوتوث على بعد 30 متر في مكتب", "radio",
         {"link": "ble", "distance_m": 30.0, "place": "office"}),
    ],
)  # fmt: skip
def test_stated_questions_reach_the_tool(said: str, tool: str, args: dict[str, object]) -> None:
    from vector.core.engines import read_intent

    got = read_intent(said)
    assert got and (got.tool_id, got.arguments) == (f"headset.{tool}", args)


@pytest.mark.parametrize(
    "said",
    [
        "What is Bluetooth?",
        "buy me a BLE module with 30 m range",
        "design a display stand 40 mm wide",
        "how far can I throw a ball at 30 m",
        "heat index",
        "my neck hurts after 350 g headset 60 mm",
    ],
)
def test_other_sentences_are_left_alone(said: str) -> None:
    from vector.core.engines import read_intent

    got = read_intent(said)
    assert got is None or not got.tool_id.startswith("headset.")


@optics
def test_the_eyebox_ends_where_the_display_ends() -> None:
    # the edge found by shooting the corner rays of the whole pupil again, without a grid
    import vector.forge.catalog  # noqa: F401
    from vector.forge.ops.optics import System

    args = dict(kind="combiner", focal_mm=100, lens_mm=80, eye_relief_mm=60, display_w_mm=40,
                display_h_mm=20, pixels_w=1280, pixels_h=640)  # fmt: skip
    r = trace(**args)
    assert 24 < r["eyebox"]["wide_mm"] < 30 and 14 < r["eyebox"]["high_mm"] < 20
    sy = System(OpticsSpec(**args))  # type: ignore[arg-type]
    # directions of the display's edges; up and down differ for a tilted mirror
    from vector.forge.ops.optics import _edge

    across = [0.9 * _edge(sy, True, u)[0] for u in (20.0, -20.0)]
    upward = [0.9 * _edge(sy, False, v)[0] for v in (10.0, -10.0)]
    a = np.linspace(0, 2 * math.pi, 40, endpoint=False)
    dx = np.concatenate([q * np.cos(a) for q in (0.5, 1.5)])
    dy = np.concatenate([q * np.sin(a) for q in (0.5, 1.5)])

    def seen(x: float) -> float:
        shares = []
        for tx in across:
            for ty in upward:
                got = sy.shoot(x + dx, dy, tx, ty)
                on = got["ok"] & (np.abs(got["u"]) <= 20) & (np.abs(got["v"]) <= 10)
                shares.append(float(on.mean()))
        return min(shares)

    edge = r["eyebox"]["wide_mm"] / 2
    assert seen(edge - 2) > 0.5 > seen(edge + 3)


@optics
def test_a_combiner_shows_its_stretch_and_a_display_in_the_face_is_not_verified() -> None:
    r = trace(kind="combiner", focal_mm=100, lens_mm=80, eye_relief_mm=60, display_w_mm=40,
              display_h_mm=20, pixels_w=1280, pixels_h=640)  # fmt: skip
    # r cos/2 in the plane of the tilt against r/(2 cos) across: 1/cos² = 1.217 near the axis for a
    # distant image, less with the display moved in for an image at 2 m
    assert 8 < abs(r["distortion"]["stretch_percent"]) < 22
    assert abs(r["distortion"]["largest_radial_percent"]) > 4
    assert not r["verified"]  # this display would sit in the forehead
    assert [c["name"] for c in r["checks"] if c["status"] != "passed"] == [
        "the display is clear of the face"
    ]
    assert abs(trace(kind="aspheric", focal_mm=50)["distortion"]["stretch_percent"]) < 0.01


def test_outdoor_reach_ends_with_the_reflection_from_the_ground() -> None:
    assert radio.path_db(10_000, 868, "outdoor") == pytest.approx(150.8, abs=0.1)
    d, text = run("radio", link="lora", place="outdoor")
    assert 3500 < d["longest_m"] < 5000 and not d["beyond"] and "1.7 m above flat" in text
    high, _ = run("radio", link="lora", place="outdoor", tx_h_m=30)
    assert high["longest_m"] > 2 * d["longest_m"]


def test_heat_levels_are_those_of_the_weather_service() -> None:
    def state(t: float, rh: float) -> str:
        return str(run("surroundings", temperature_c=t, humidity=rh)[0]["readings"][0]["state"])

    # chart: 90 °F at 70 % reads 105 °F, danger; 84 °F at 60 % reads 88 °F, caution
    assert [state(20, 50), state(28.9, 60), state(32.2, 70)] == ["ok", "caution", "alarm"]


def test_panels_state_the_sharpness_of_the_middle() -> None:
    from vector.headset.panels import BY_KEY, centre_ppd, suits

    assert centre_ppd(1000, 1) == pytest.approx(1000, rel=1e-3)
    phone = suits(BY_KEY["phone_55_fhd"], 40, 30, 0.125, 100)
    assert phone["pixels_per_degree"] == pytest.approx(23.0, abs=0.1)
    with pytest.raises(ValueError, match="qts"):
        run("speaker", qts=0.9, qes=0.5)


def test_head_mass_can_come_from_the_body_model() -> None:
    d, _ = run("fit", body_kg=80)
    assert d["head_kg"] == pytest.approx(0.081 * 80)
