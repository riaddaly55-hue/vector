"""Protection models (Directive #6 M5) against published values and closed forms."""

import dataclasses
import math

import pytest

np = pytest.importorskip("numpy")

from vector.core.engines import read_intent  # noqa: E402
from vector.guardian.models import CAPABILITIES, Risk  # noqa: E402
from vector.protection import cushion as C  # noqa: E402
from vector.protection import laminate as L  # noqa: E402
from vector.protection import seal as E  # noqa: E402
from vector.protection import spacing as P  # noqa: E402
from vector.protection import strike as K  # noqa: E402
from vector.protection import wall as W  # noqa: E402
from vector.tools import protection as T  # noqa: E402

G = 9.80665


def run(tool, **args):
    fn = next(x for x in T._TOOLS if x[0] == tool)
    return fn[4](fn[3](**args))


# ---- cushions


def test_an_ideal_foam_stops_the_body_at_its_plateau():
    """Constant stress: crush x = m g h / (σ A - m g), deceleration σ A / m - 1 net."""
    foam = C.Foam("x", "", 20, 1e4, 0.2, 0.0, rate=0, loss=0.8)
    m, h, area = 5.0, 1.0, 0.01
    v = math.sqrt(2 * G * h)
    d = C.drop(foam, m, v, 0.1, area)
    assert d["crush"] == pytest.approx(m * G * h / (0.2e6 * area - m * G), rel=0.01)
    assert d["peak_g"] == pytest.approx(0.2e6 * area / (m * G), rel=0.02)
    assert d["rebound"] == pytest.approx(math.sqrt(0.2) * v, rel=0.03)


def test_a_cushion_keeps_the_energy_balance_and_its_least_thickness_holds():
    d, text = run("cushion", mass_kg=5, drop_m=1, thick_mm=30, foam="epp60")
    ms, g, mm = (np.array(d["pulse"][k]) for k in ("ms", "g", "mm"))
    top = int(np.argmax(mm))
    work = np.trapezoid(g[: top + 1] * 5 * G, mm[: top + 1] / 1000)
    fall = d["energy_j"]
    assert work == pytest.approx(fall + 5 * G * mm[top] / 1000, rel=0.03)
    again, _ = run("cushion", mass_kg=5, drop_m=1, foam="epp60", thick_mm=d["least_mm"] * 1.02)
    assert again["within"] and again["peak_g"] <= 100.5
    thin, _ = run("cushion", mass_kg=5, drop_m=1, foam="epp60", thick_mm=d["least_mm"] * 0.8)
    assert not thin["within"]
    assert "100 cm² under it" in text and ms[-1] > d["stop_ms"]


def test_a_pad_that_is_crushed_through_is_said_so():
    d, text = run("cushion", foam="pu30", thick_mm=10, mass_kg=20)
    assert d["bottomed"] and not d["within"] and "crushed through" in text


# ---- impact


def test_ball_on_a_plate_agrees_with_the_published_transverse_impact():
    """Karas/Goldsmith: 20 mm steel ball, 1 m/s, 200 x 200 x 8 mm steel plate: about 1.4 kN and
    73 to 90 µs of contact."""
    s = K.BY_KEY["steel"]
    r = K.strike(s, s, 0.01, 1.0, "plate", 0.2, 0.2, 0.008)
    assert r["force_n"] == pytest.approx(1390, rel=0.05)
    assert 65e-6 < r["contact_s"] < 95e-6


def test_a_ball_on_a_very_thick_plate_reaches_hertz():
    s = K.BY_KEY["steel"]
    r = K.strike(s, s, 0.002, 0.5, "plate", 0.4, 0.4, 0.08)
    es = s.e / (1 - s.nu**2) / 2 * 1e9 if s.e < 1e6 else s.e / (1 - s.nu**2) / 2
    k = 4 / 3 * es * math.sqrt(0.002)
    hertz = k**0.4 * (1.25 * r["ball_kg"] * 0.25) ** 0.6
    assert r["force_n"] == pytest.approx(hertz, rel=0.05)
    assert r["solid_force_n"] == pytest.approx(hertz, rel=0.05)


def test_crush_force_of_tubes():
    """Order of Alexander's P = 6 sqrt(D t) t σ0 (the newer formula used is higher); square after Abramowicz and Jones:
    52.22 (c/t)^(1/3) M0. Both without the speed factor."""
    m = K.BY_KEY["steel"]
    slow = {s: K.crush(m, s, 0.05, 0.0015, 0.2, 5, 0.01) for s in ("round", "square")}
    flow = slow["round"]["mean_n"] / slow["round"]["factor"] / (6 * 0.0015 * math.sqrt(7.5e-5))
    assert m.yield_mpa < flow / 1e6 < 2 * m.yield_mpa
    m0 = flow * 0.0015**2 / 4
    square = slow["square"]["mean_n"] / slow["square"]["factor"]
    assert square == pytest.approx(52.22 * (0.05 / 0.0015) ** (1 / 3) * m0, rel=0.15)


def test_a_short_tube_reports_the_speed_that_is_left():
    d, text = run("crush", size_mm=50, wall_mm=1.5, length_mm=60, mass_kg=900, speed=10)
    left = math.sqrt(2 * (d["energy_j"] - d["holds_j"]) / 900)
    assert not d["enough"] and d["left_speed"] == pytest.approx(left, rel=0.01)
    assert "too short" in text


def test_the_weight_goes_on_pushing_the_tube():
    d, _ = run("crush", mass_kg=3000, drop_m=0.15)
    need = d["energy_j"] / (d["mean_n"] - 3000 * G)
    assert not d["enough"] and 1000 * need > d["most_mm"]
    d, text = run("crush", mass_kg=5000, drop_m=0.09)
    assert not d["enough"] and "never stops" in text
    d, _ = run("crush")
    assert d["energy_j"] + 300 * G * d["crush_mm"] / 1000 == pytest.approx(
        d["mean_n"] * d["crush_mm"] / 1000
    )
    with pytest.raises(ValueError, match="cracks"):
        run("crush", material="steel_hard")


def test_large_thin_plate_and_slow_stress():
    """Force on an endless plate: ball on a Hertz spring and a dashpot 8 sqrt(D ρ h) (Zener 1941).
    Slow stress of a square plate after Roark: 3P/2πh² [(1+ν) ln(2b/πr') + 0.435]."""
    s, b = K.BY_KEY["steel"], K.BY_KEY["steel_hard"]
    r = K.strike(s, b, 0.01, 3.0, "plate", 1.0, 1.0, 0.002)
    d = s.e * 1e9 * 0.002**3 / 12 / (1 - s.nu**2)
    slow, kh = 8 * math.sqrt(d * s.rho * 0.002), K.hertz(b, s, 0.01)
    x = u = top = 0.0
    v, dt = 3.0, 2e-8
    for _ in range(40000):
        f = kh * max(x - u, 0.0) ** 1.5
        top = max(top, f)
        u, x, v = u + f / slow * dt, x + v * dt, v - f / r["ball_kg"] * dt
    assert r["force_n"] == pytest.approx(top, rel=0.04)
    fine = K.strike(s, b, 0.01, 3.0, "plate", 1.0, 1.0, 0.002, fine=1.6)
    assert fine["force_n"] == pytest.approx(r["force_n"], rel=0.03)
    assert fine["stress"] == pytest.approx(r["stress"], rel=0.03)
    h = 0.008
    r = K.strike(s, b, 0.01, 1.0, "plate", 0.2, 0.2, h)
    e = 1 / (2 * (1 - 0.3**2) / 206e9)
    spot = K._patch((0.75 * r["solid_force_n"] * 0.01 / e) ** (1 / 3), h)
    roark = 3 / (2 * math.pi * h * h) * (1.3 * math.log(0.4 / math.pi / spot) + 0.435)
    assert r["slow_stress"] == pytest.approx(roark, rel=0.01)
    with pytest.raises(ValueError, match="too large and thin"):
        K.strike(s, b, 0.01, 3.0, "plate", 5.0, 5.0, 0.0005)


def test_heavy_ball_on_a_thin_part():
    """Close to a slow load; the ball comes back and nothing gains energy (second review)."""
    s, b, pc = K.BY_KEY["steel"], K.BY_KEY["steel_hard"], K.BY_KEY["pc"]
    cases = [  # force and deflection of the reviewer's own solver
        (s, 0.2, 0.001, 2.0, 1138, 19.9), (s, 0.1, 0.001, 1.0, 958, 5.01),
        (pc, 0.1, 0.001, 1.0, 95, 45.8), (pc, 0.2, 0.003, 2.0, 576, 35.1),
        (K.BY_KEY["al6061"], 0.2, 0.001, 1.0, 296, 17.1),
    ]  # fmt: skip
    for m, side, h, v, force, mm in cases:
        r = K.strike(m, b, 0.05, v, "plate", side, side, h)
        assert r["force_n"] == pytest.approx(force, rel=0.06), (m.key, side, h)
        assert 1000 * r["deflection"] == pytest.approx(mm, rel=0.05)
        assert r["force_n"] == pytest.approx(r["slow_force_n"], rel=0.45)
        assert 0 < r["rebound"] <= v * 1.001
    r = K.strike(s, b, 0.05, 1.0, "beam", 0.2, 0.02, 0.005)
    # 25 modes integrated with LSODA: 3.94 mm; the ball chatters, so its force peaks scatter
    assert 1000 * r["deflection"] == pytest.approx(3.94, rel=0.01) and 0 < r["rebound"] <= 1
    assert r["slow_force_n"] < r["force_n"] < 5000
    # third review: followed to the turning point of the ball, not to the end of the empty swing
    r = K.strike(K.BY_KEY["steel"], b, 0.05, 1, "beam", 0.5, 0.03, 0.003)
    assert r["rebound"] == pytest.approx(0.95, abs=0.08)  # fourth review
    for m, size, ball, v, mm, mpa in (
        ("steel", (0.15, 0.02, 0.001), 0.05, 0.2, 5.79, 318),
        ("steel", (0.2, 0.03, 0.001), 0.08, 0.2, 14.7, 455),
        ("stainless", (0.1, 0.01, 0.0005), 0.05, 0.1, 6.52, 377),
    ):
        r = K.strike(K.BY_KEY[m], b, ball, v, "beam", *size)
        assert 1000 * r["deflection"] == pytest.approx(mm, rel=0.03)
        assert r["stress"] / 1e6 > 0.95 * mpa and r["rebound"] >= 0


def test_random_heavy_balls_move_the_part_as_a_spring_would():
    rng, b = np.random.default_rng(6), K.BY_KEY["steel_hard"]
    for _ in range(40):
        long, thick = rng.uniform(0.1, 0.4), rng.uniform(0.0008, 0.004)
        shape = "beam" if rng.random() < 0.5 else "plate"
        wide = 0.15 * long if shape == "beam" else long
        r = K.strike(K.BY_KEY["steel"], b, rng.uniform(0.02, 0.08), rng.uniform(0.1, 2), shape,
                     long, wide, thick)  # fmt: skip
        assert r["rebound"] >= 0
        if r["ball_kg"] > 5 * r["target_kg"]:
            assert r["rebound"] > 0.75 * (2 * r["energy_j"] / r["ball_kg"]) ** 0.5
            slow = r["slow_force_n"] * r["deflection"] / 2  # energy of the spring
            assert slow == pytest.approx(r["energy_j"], rel=0.12)


def test_long_calculations_can_be_stopped():
    from vector.kernel import budget

    slow = {"mass_kg": 2000, "speed": 0.01, "thick_mm": 1000, "area_cm2": 40000, "limit_g": 1}
    many = {"angles": [k * 1.7 - 85 for k in range(100)], "nx": 0, "mx": 1e6, "ply": "eglass"}
    for tool, args in (("cushion", slow), ("laminate", many)):
        with budget.limit(0.05), pytest.raises(budget.TooLong):
            run(tool, **args)


# ---- laminates


def test_abd_of_the_textbook_stack():
    """Kaw, Mechanics of Composite Materials, example 4.2: graphite/epoxy [0/30/-45], 5 mm plies."""
    p = L.Ply("k", "", 181, 10.3, 7.17, 0.28, 1500, 1500, 40, 246, 68, 0.02, 22.5, 1600, 5)
    k, _ = L.abd([L.stiffness(p)] * 3, [0, 30, -45], 0.005)
    a = [[1.739e9, 3.884e8, 5.663e7], [3.884e8, 4.533e8, -1.141e8], [5.663e7, -1.141e8, 4.525e8]]
    b = [[-3.129e6, 9.855e5, -1.072e6], [9.855e5, 1.158e6, -1.072e6], [-1.072e6, -1.072e6, 9.855e5]]
    d = [[3.343e4, 6.461e3, -5.240e3], [6.461e3, 9.320e3, -5.596e3], [-5.240e3, -5.596e3, 7.663e3]]
    assert np.abs(k[:3, :3] - a).max() < 3e6
    assert np.abs(k[:3, 3:] - b).max() < 3e3
    assert np.abs(k[3:, 3:] - d).max() < 40


def test_plies_carry_the_load_and_a_single_ply_fails_at_its_strength():
    d, _ = run("laminate", angles=[0, 45, -45, 90, 90, -45, 45, 0], nx=100)
    assert d["ex"] == pytest.approx(d["ey"]) and d["balanced"]
    q = L.BY_KEY["t300"]
    for rule in ("tsai_wu", "max_stress", "hashin"):
        one, _ = run("laminate", angles=[0], nx=100, rule=rule)
        assert one["first_factor"] == pytest.approx(q.xt * q.thick / 100, rel=1e-3), rule
        across, _ = run("laminate", angles=[90], nx=10, rule=rule)
        assert across["first_factor"] == pytest.approx(q.yt * q.thick / 10, rel=1e-3), rule


def test_an_unsymmetric_stack_warps():
    d, text = run("laminate", angles=[0, 90], cooled_k=100)
    assert not d["balanced"] and "warps" in text and abs(d["curve_1_m"][0]) > 0.1


# ---- insulation


def test_last_failure_is_that_of_the_fibres():
    d, _ = run("laminate", angles=[0, 90, 90, 0], nx=100, ny=100)
    # after the matrix has cracked, the fibres of two plies carry each load
    p = L.BY_KEY["t300"]
    assert d["last_factor"] == pytest.approx(p.xt * 2 * p.thick / 100, rel=0.05)
    hot, _ = run("laminate", angles=[0, 90, 90, 0], nx=100, cooled_k=150)
    assert hot["last_factor"] == pytest.approx(d["last_factor"], rel=0.05)
    assert "Buckling" in run("laminate", nx=-100)[1]


def test_water_inside_a_layer_with_dry_faces():
    d, text = run("wall", layers=[("mineral_wool", 200)], hot_humid=0.7)
    assert d["wet"] == [] and d["wet_inside"][0]["at"] == pytest.approx(0.74, abs=0.03)
    assert d["wet_inside"][0]["ratio"] == pytest.approx(1.14, abs=0.02) and "inside layer 1" in text
    assert "No condensation" in run("wall", layers=[("mineral_wool", 200)], hot_humid=0.3)[0:2][1]


def test_layers_in_series_and_condensation():
    d, _ = run("wall", layers=[("gypsum", 12.5), ("eps", 100), ("brick", 100)])
    r = 1 / 7.7 + 1 / 25 + sum(x["r"] for x in d["layers"])
    assert d["u"] == pytest.approx(1 / r) and d["flux"] == pytest.approx(30 / r)
    assert d["faces_c"][0] == pytest.approx(20 - 30 / r / 7.7, abs=0.01)
    assert d["dew_c"] == pytest.approx(9.3, abs=0.1)  # 20 °C at 50 %
    barrier, _ = run("wall", layers=[("gypsum", 12.5), ("foil", 0.2), ("mineral_wool", 100),
                                     ("brick", 100)])  # fmt: skip
    assert run("wall")[0]["wet"] and not barrier["wet"]


def test_warming_of_a_thick_wall_follows_the_error_function():
    al = 1.8 / 2300 / 900
    w = W.warm_up([("concrete", 0.5)], 0, 100, 0, 1e6, 1e-9, 3600, 1)
    want = np.array([100 * math.erfc(x / 2 / math.sqrt(al * 3600)) for x in w["x"]])
    assert np.abs(want - w["fields"][-1]).max() < 0.5


def test_foils_between_equal_walls():
    """n foils of the same emissivity: σ (T1⁴ - T2⁴) ε / (2 - ε) / (n + 1)."""
    want = 5.670374e-8 * (293.15**4 - 77.15**4) * 0.03 / 1.97 / 11
    assert W.blanket(20, -196, 10, 0.03, 0.03, 0, 0)["flux"] == pytest.approx(want, rel=1e-3)


# ---- live parts


def test_spacing_of_iec_60664():
    """230 V mains, category II, FR-4: 2.5 kV impulse, 1.5 mm; creepage 2.5 mm at 250 V, group
    III, degree 2; reinforced: next impulse step and twice the creepage; 3000 m: factor 1.14."""
    d, _ = run("spacing", working_v=250, mains_v=230)
    assert (d["impulse_v"], d["clearance_mm"], d["creepage_mm"]) == (2500, 1.5, 2.5)
    r, _ = run("spacing", working_v=250, mains_v=230, reinforced=True)
    assert r["designed_impulse_v"] == 4000 and r["clearance_mm"] == 3.0
    assert r["creepage_mm"] == 5.0
    h, _ = run("spacing", working_v=250, mains_v=230, altitude_m=3000)
    assert h["clearance_mm"] == pytest.approx(1.71, abs=0.01)


def test_breakdown_of_air():
    assert P.paschen(1, 1.013) == pytest.approx(4500, rel=0.05)  # 1 mm: 4.5 kV peak
    assert P.paschen(10, 1.013) == pytest.approx(30300, rel=0.03)  # 1 cm: 30 kV peak
    low = min(P.paschen(g, 1.013) for g in np.geomspace(0.002, 0.1, 200))
    assert low == pytest.approx(327, rel=0.08)  # Paschen minimum of air


# ---- seals


def test_o_ring_geometry_by_hand():
    d, _ = run("seal", bore_mm=50, cord_mm=3.53, inner_mm=43.8, depth_mm=2.8, width_mm=4.7)
    seat = 50 - 2 * (2.8 + 0.05)
    stretch = seat / 43.8 - 1
    thin = 3.53 * math.sqrt((43.8 + 3.53) / (seat + 3.53))
    assert d["stretch"] == pytest.approx(stretch, abs=1e-6)
    assert d["thin_cord"] == pytest.approx(thin, rel=0.005)
    assert d["squeeze"] == pytest.approx(1 - 2.85 / d["thin_cord"], abs=0.005)
    assert d["good"]


def test_seals_that_do_not_fit_are_named():
    assert "gap_wide" in run("seal", bar=400, gap_mm=0.2)[0]["wrong"]
    assert "too_cold" in run("seal", rubber="fkm", low_c=-50)[0]["wrong"]


def test_ip_codes_and_screws():
    d, text = run("enclosure")
    assert d["code"] == "IP67" and d["tight"] and "IEC 60529" in text
    assert d["bar"] == pytest.approx(0.0981, rel=0.01)
    assert d["count"] * d["each_n"] == pytest.approx(d["total_n"], rel=1e-6)
    # water outside presses the cover on: the screws load the seal only
    assert d["total_n"] == pytest.approx(520 * 2)
    soft, words = run("enclosure", cover_gpa=2.3, cover_mm=2, pitch_mm=150)
    assert not soft["tight"] and "closer" in words


def test_meaning_of_a_code_without_screws_and_jets_without_pressure():
    d, text = run("enclosure", solid="X", water="7", code_only=True)
    assert d["code"] == "IPX7" and "screws" not in text
    d, _ = run("enclosure", water="9")
    assert d["each_n"] == pytest.approx(1040 / 9) and d["press_mm"] == 0
    deep, words = run("enclosure", water="8", depth_m=50, length_mm=100, width_mm=100)
    # square plate held at its edge: w = 0.0444 p a⁴/(E t³), stress 0.287 p a²/t² (ν = 0.3)
    p = 0.0981 * 50 * 0.1
    assert deep["press_mm"] == pytest.approx(0.0444 * p * 1e8 / (69000 * 64), rel=0.04)
    assert deep["press_mpa"] == pytest.approx(0.287 * p * 1e4 / 16, rel=0.04)
    assert "inwards" in words


def test_face_and_rod_rings():
    for args in ({}, {"bore_mm": 15}, {"bore_mm": 30}):
        d, text = run("seal", kind="face", **args)
        assert d["good"] and d["stretch"] == pytest.approx(0, abs=1e-3), text
        assert d["thin_cord"] == pytest.approx(3.53)
    d, _ = run("seal", kind="face", depth_mm=2.3, width_mm=5.6)
    assert d["squeeze"] == pytest.approx(1 - 2.3 / 3.53, abs=1e-3) and "squeeze_high" in d["wrong"]
    d, _ = run("seal", kind="rod", bore_mm=20, inner_mm=40)
    assert "ring_loose" in d["wrong"]
    assert run("seal", kind="rod", bore_mm=20)[0]["good"]
    assert run("seal", cord_mm=0.5, bore_mm=10)[0]["good"]
    assert "gap_wide" in run("seal", rubber="vmq", bar=100)[0]["wrong"]


def test_ring_gasket_by_hand():
    """b0 = N/2 = 7.5 mm, b = 2.52 sqrt(b0); Wm2 = π b G y; Wm1 = π/4 G² P + 2 b π G m P."""
    d, text = run("gasket", material="fibre", inner_mm=100, outer_mm=130, bar=10)
    b = 2.52 * math.sqrt(7.5)
    g = 130 - 2 * b
    assert d["seat_n"] == pytest.approx(math.pi * b * g * 25.5, rel=1e-6)
    assert d["lift_n"] + d["grip_n"] == pytest.approx(
        math.pi / 4 * g * g + 2 * b * math.pi * g * 2.75, rel=1e-6
    )
    assert d["thread"] == 10 and "ASME" in text and not d["crushed"] and not d["no_room"]
    assert "crushes it" in run("gasket", material="rubber", bar=400)[1]
    assert "Too cold" in run("gasket", material="rubber", temp_c=-200)[1]
    assert "side by side" in run("gasket", bar=100, screws=24)[1]


# ---- tools and chat


def test_every_tool_is_pure_and_bounded():
    tools = T.protection_tools()
    assert len(tools) == 10 and CAPABILITIES["protect.model"].min_risk == Risk.R0
    assert all(t.definition.risk == 0 and t.definition.side_effect == "none" for t in tools)


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("cushion", {"foam": "nothing"}),
        ("strike", {"thick_mm": 100}),
        ("crush", {"wall_mm": 20}),
        ("crush", {"material": "glass"}),
        ("laminate", {"nx": 0}),
        ("wall", {"layers": [("wool", 100)]}),
        ("wall", {"hot_c": -20}),
        ("blanket", {"hot_c": -200}),
        ("seal", {"width_mm": 1}),
        ("spacing", {"material": "paper"}),
    ],
)
def test_wrong_input_is_refused(tool, args):
    with pytest.raises(ValueError):
        run(tool, **args)


@pytest.mark.parametrize(
    ("text", "tool", "args"),
    [
        ("What does IP67 mean?", "enclosure", {"solid": "6", "water": "7", "code_only": True}),
        ("ماذا يعني IP54؟", "enclosure", {"solid": "5", "water": "4", "code_only": True}),
        ("creepage and clearance for 230 V", "spacing", {"working_v": 230.0}),
        ("reinforced clearance for 400 V, pollution degree 3", "spacing",
         {"working_v": 400.0, "degree": 3, "reinforced": True}),
        ("مسافة الزحف والخلوص لجهد 230 فولت", "spacing", {"working_v": 230.0}),
        ("drop 5 kg from 1 m on 30 mm of EPP foam", "cushion",
         {"mass_kg": 5.0, "drop_m": 1.0, "foam": "epp60", "thick_mm": 30.0}),
        ("سقوط 5 كغ من 1 متر على رغوة بوليسترين سماكة 40 مم", "cushion",
         {"mass_kg": 5.0, "drop_m": 1.0, "foam": "eps40", "thick_mm": 40.0}),
        ("How thick must polyethylene foam be for 2 kg dropped from 0.8 m under 60 g?", "cushion",
         {"mass_kg": 2.0, "drop_m": 0.8, "foam": "pe35", "limit_g": 60.0}),
        ("O-ring for a 50 mm bore at 100 bar", "seal",
         {"kind": "piston", "bore_mm": 50.0, "bar": 100.0}),
        ("groove for an o-ring on a 20 mm rod", "seal", {"kind": "rod", "bore_mm": 20.0}),
    ],
)  # fmt: skip
def test_chat_requests_are_read_exactly(text, tool, args):
    got = read_intent(text)
    assert got is not None and got.tool_id == f"protect.{tool}" and got.arguments == args
    next(x for x in T._TOOLS if x[0] == tool)[3](**args)


@pytest.mark.parametrize(
    "text",
    [
        "drop 5 kg on foam",
        "drop 5 kg from 30 mm onto 1 m of EPP foam",
        "drop 5 kg from 1 m on 30 mm of EPP foam with a velcro strap",
        "What does IP99 mean?",
        "clearance for a 12 mm hole",
        "clearance for 5000 V",
        "Why does foam absorb energy?",
    ],
)
def test_open_requests_go_to_the_planner(text):
    got = read_intent(text)
    assert got is None or not got.tool_id.startswith("protect.")


def test_materials_are_marked_as_typical():
    assert all(dataclasses.is_dataclass(f) for f in C.FOAMS)
    for tool in ("cushion", "strike", "crush", "laminate", "wall", "seal"):
        assert "from memory" in run(tool)[1]
    assert E.RUBBERS["nbr"][1] == 70
