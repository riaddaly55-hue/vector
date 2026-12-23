"""Lighting models (Directive #6 M8) against published values and second calculations."""

from __future__ import annotations

import json
import math
from typing import Any

import pytest

np = pytest.importorskip("numpy")

from vector.core.engines import read_intent  # noqa: E402
from vector.kernel import budget  # noqa: E402
from vector.lighting import cooling, driver, leds, rays, room  # noqa: E402
from vector.tools import lighting as tool  # noqa: E402

RUN = {key: (args, fn) for key, _, _, args, fn, _ in tool._TOOLS}


def run(key: str, **k: Any) -> tuple[dict[str, Any], str]:
    args, fn = RUN[key]
    return fn(args(**k))


# ---- LEDs


def test_an_led_gives_its_stated_values_at_the_test_point() -> None:
    for x in leds.LEDS:
        p = leds.at(x, x.test_a, x.test_c)
        assert p.lumen == pytest.approx(x.lm) and p.volt == pytest.approx(x.vf), x.key
        assert 0 < p.heat_w < p.watt, x.key
        assert x.to_check and x.test_a <= x.max_a


def test_no_led_gives_more_light_than_its_power_allows() -> None:
    for x in leds.LEDS:
        for tj in (-40, 25, 85, x.max_c):
            amps = np.geomspace(0.0005, x.max_a, 60)
            p = [leds.at(x, float(i), tj) for i in amps if i < x.max_a or i == amps[-1]]
            assert all(q.lm_per_w <= 0.8501 * leds.ler(x) and q.heat_w > 0 for q in p), (x.key, tj)
            assert np.all(np.diff([q.lumen for q in p]) > 0), x.key
    dim, _ = run("lamp", led="lm301b", count=100, led_ma=5, optics_share=1, driver_share=1)
    assert dim["lm_per_w"] < 272 and sum(dim["flow_w"].values()) == pytest.approx(dim["watt"])
    run("cooling", led="lm301b", count=100, led_ma=5)
    with pytest.raises(ValueError, match="one fin"):
        run("cooling", fins=1)


def test_warm_white_leds_are_found_and_coloured_ones_keep_their_colour() -> None:
    d, _ = run("led", lumen=800, cct=2700)
    assert d["fitting"] >= 3 and all(r["cct"] in (2700, 3000) for r in d["leds"] if r["fits"])
    red, _ = run("lamp", led="red_xpe", led_ma=350)
    assert red["cct"] == 0 and red["colour"][1:3] == "ff" and red["colour"][3:] < "8000"


def test_more_current_gives_more_light_but_less_per_watt_and_heat_costs_light() -> None:
    x = leds.BY_KEY["xpg3"]
    a, b = leds.at(x, 0.35, 85), leds.at(x, 1.4, 85)
    assert b.lumen > a.lumen and b.lm_per_w < a.lm_per_w
    assert leds.at(x, 0.35, 120).lumen < a.lumen and leds.at(x, 0.35, 120).volt < a.volt


def test_colour_of_a_black_body_matches_published_chromaticity() -> None:
    # CIE 1931 x, y of a Planckian radiator (CIE 15): 2856 K 0.4476 0.4074, 6504 K 0.3135 0.3236
    back = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
    for t, x, y in ((2856, 0.4476, 0.4074), (6504, 0.3135, 0.3236)):
        xyz = back @ np.array(leds.planck_rgb(t))
        assert xyz[:2] / xyz.sum() == pytest.approx([x, y], abs=0.004)


def test_choice_meets_the_wishes() -> None:
    d, text = run("led", lumen=1000, cct=4000, cri=90)
    best = d["leds"][0]
    assert best["fits"] and best["cri"] >= 90 and best["cct"] == 4000
    assert best["count"] * best["lumen_each"] >= 1000 > (best["count"] - 1) * best["lumen_each"]
    assert best["name"] in text and "check" in text
    none, text = run("led", lumen=1000, cct=2000)
    assert none["fitting"] == 0 and "No LED" in text


# ---- drivers


def test_resistor_by_hand() -> None:
    r = driver.resistor(12, 9.6, 0.0, 0.02, 0.1)
    assert r["ohm"] == pytest.approx(120) and r["amp"] == pytest.approx(0.02)
    assert r["amp_high"] == pytest.approx(0.03) and r["resistor_w"] == pytest.approx(0.048)
    assert driver.e24_up(121) == pytest.approx(130) and driver.e24_up(9.2) == pytest.approx(10)
    with pytest.raises(ValueError, match="above the LED"):
        driver.resistor(9, 9.6, 0, 0.02, 0)


@pytest.mark.parametrize(("kind", "vin", "vo"), [("buck", 24.0, 12.0), ("boost", 12.0, 24.0)])
def test_converters_against_ideal_formulas_and_the_circuit_in_time(
    kind: str, vin: float, vo: float
) -> None:
    ideal = driver.switching(kind, vin, vo, 1.0, 0.7, 300, 0.3, 0, 0, 0, 0, 22)
    assert ideal["duty"] == pytest.approx(0.5) and ideal["efficiency"] == pytest.approx(1)
    il = 0.7 if kind == "buck" else 1.4
    volts = vin - vo if kind == "buck" else vin
    assert ideal["inductor_uh"] == pytest.approx(volts * 0.5 / (3e5 * 0.3 * il) * 1e6)
    real = driver.switching(kind, vin, vo, 1.0, 0.7, 300, 0.3, 0.1, 0.5, 0.1, 20, 22)
    w = driver.waves(kind, real, vin, vo, 1.0, 300, 0.1, 0.5, 0.1, 22)
    assert w["mean_a"] == pytest.approx(0.7, rel=0.01)
    assert w["coil_pp_a"] == pytest.approx(real["inductor_pp_a"], rel=0.01)
    assert w["led_pp_a"] == pytest.approx(real["led_pp_a"], rel=0.1)
    assert real["efficiency"] < 1


def test_flicker_limits_of_ieee_1789() -> None:
    assert driver.flicker(100, 8.1)["state"] == "above low risk"  # 0.08 × 100 = 8 %
    assert driver.flicker(100, 5)["state"] == "low risk"
    assert driver.flicker(100, 3)["state"] == "no effect"  # 0.0333 × 100
    assert driver.flicker(3100, 100)["state"] == "no effect"
    assert driver.flicker(60, 1.0)["low_risk_percent"] == pytest.approx(1.5)


# ---- cooling


def test_air_and_plate_against_tables() -> None:
    k, nu, pr = cooling.air(27)  # Incropera, air at 300 K
    assert (k, nu, pr) == pytest.approx((0.0263, 15.89e-6, 0.707), rel=0.015)
    # Churchill and Chu, by hand at Ra 1e9, Pr 0.71 (table form): Nu = 123
    n = (0.825 + 0.387 * 1e9 ** (1 / 6) / (1 + (0.492 / 0.71) ** (9 / 16)) ** (8 / 27)) ** 2
    rise, h = 40.0, 0.5
    k, nu, pr = cooling.air(20 + rise / 2)
    ra = 9.80665 * rise / 313.15 * h**3 / nu**2 * pr
    assert cooling.flat_h(rise, 20, h) == pytest.approx(n * (ra / 1e9) ** (1 / 3) * k / h, rel=0.06)


def test_best_gap_gives_the_most_heat_and_the_limits_of_a_channel_hold() -> None:
    gap = cooling.best_gap(40, 25, 0.1)

    def per_width(s: float) -> float:  # thin fins: heat per width of the sink
        return cooling.gap_h(40, 25, s, 0.1) / s

    s = np.linspace(0.4, 2.5, 200) * gap
    assert s[int(np.argmax([per_width(x) for x in s]))] == pytest.approx(gap, rel=0.03)
    # wide channel: a free plate, Nu = 0.59 Ra^(1/4)
    k, nu, pr = cooling.air(45)
    ra = 9.80665 * 40 / 318.15 * 0.1**3 / nu**2 * pr
    assert cooling.gap_h(40, 25, 0.1, 0.1) == pytest.approx(0.59 * ra**0.25 * k / 0.1, rel=0.01)


def test_chain_adds_up() -> None:
    d, text = run("cooling", count=6, led_ma=700)
    each = d["heat_w"] / 6
    x = leds.BY_KEY["xpg3"]
    want = d["ambient_c"] + d["heat_w"] * (d["sink_k_per_w"] + 0.1) + each * (3.0 + x.rth)
    assert d["junction_c"] == pytest.approx(want, abs=0.01) and d["within_limit"]
    s = {"width": 0.1, "height": 0.1, "base": 0.004, "fin": 0.025, "thick": 0.0015, "count": 10,
         "k": 200.0, "emissivity": 0.85}  # fmt: skip
    again = cooling.sink_heat(d["sink_c"] - 30, 30, **s)["watt"]
    assert again == pytest.approx(d["heat_w"], rel=1e-6)
    hot, text = run("cooling", count=8, led_ma=1500, fins=0, fin_mm=0, width_mm=80, height_mm=80)
    assert not hot["within_limit"] and "ABOVE" in text


# ---- light through things


def test_slab_against_van_de_hulst() -> None:
    # van de Hulst 1980 table 35: matched index, g 0.75, albedo 0.9, optical depth 2
    r = rays.slab(2.0, 0.75, 0.9, 1.0, False, 100_000, 1)
    assert r["back"] == pytest.approx(0.09739, abs=0.003)
    assert r["passed"] == pytest.approx(0.66096, abs=0.004)
    assert r["straight"] == pytest.approx(math.exp(-2), abs=0.004)
    assert r["back"] + r["passed"] + r["kept"] == pytest.approx(1, abs=0.002)
    # thick, isotropic, albedo 0.9, index 1.5: 0.2600 (Giovanelli 1955)
    thick = rays.slab(60.0, 0.0, 0.9, 1.5, False, 30_000, 1)
    assert thick["back"] == pytest.approx(0.26, abs=0.008)


def test_clear_and_opal_sheets() -> None:
    clear = rays.slab(1e-5, 0.0, 0.0, 1.5, False, 2000, 0)
    r = 0.04
    assert clear["passed"] == pytest.approx((1 - r) / (1 + r), abs=1e-3) and clear["haze"] == 0
    opal = rays.slab(20.0, 0.9, 1.0, 1.49, False, 10_000, 0)
    assert opal["haze"] > 0.98
    c = opal["cos"]  # nearly a Lambertian source: brightness changes little with the angle
    lum = opal["per_sr"] / c
    assert lum[c > 0.4].min() > 0.6 * lum[c > 0.4].max()


def test_grid_of_leds_against_a_sum_by_hand() -> None:
    flat = {"cos": np.linspace(0.01, 1, 45), "per_sr": np.linspace(0.01, 1, 45) / math.pi,
            "passed": 1.0, "back": 0.0}  # fmt: skip
    g = rays.led_grid(30, 20, 100, 60, flat, flat, 0.0)
    e = sum(100 / math.pi * 20**2 / ((30 * i) ** 2 + (30 * j) ** 2 + 400) ** 2
            for i in range(-60, 61) for j in range(-60, 61))  # fmt: skip
    mid = g["bare"][20, 20]
    assert mid == pytest.approx(e * 1e6, rel=0.01)  # under an LED
    assert g["bare"][:-1, :-1].mean() == pytest.approx(100 / 900 * 1e6, rel=1e-3)
    # a Lambertian sheet: brightness is illuminance over pi
    assert g["map"][20, 20] == pytest.approx(mid / math.pi, rel=0.01)
    far = run("diffuser", gap_mm=60)[0]
    near = run("diffuser", gap_mm=8)[0]
    assert far["uniformity"] > 0.95 > 0.6 > near["uniformity"]


def test_plate_keeps_its_books_and_grading_makes_it_even() -> None:
    d, text = run("plate")
    assert d["balance"] == pytest.approx(1, abs=0.005)
    assert d["uniformity"] > 0.75 > 0.5 > d["uniformity_even_dots"]
    assert "graded" in text
    none = rays.plate(100, 50, 3, 1.49, 0, np.zeros(10), 2, False, 0, 0, 0, 4000, 0)
    # without dots light only leaves through the edges: entering light is always trapped at 1.49
    assert none["out"] < 1e-9


def test_pipe_against_its_closed_forms() -> None:
    # straight on average, narrow cone, wide bend: only the two end faces take their share
    r = rays.pipe(3, 20, 30, 90, 20, 1.49, 0, 1, 5000, 0)
    assert r["through"] == pytest.approx((1 - (0.49 / 2.49) ** 2) ** 2, abs=2e-3)
    # rays along the pipe: safe from R = w/(n-1); at half of it the innermost ones escape
    safe = r["safe_radius_mm"]
    assert safe == pytest.approx(3 / 0.49)

    def lost(radius: float) -> float:
        out = rays.pipe(3, 5, radius, 90, 5, 1.49, 0, 1, 4000, 0)
        exits = out["through"] * (0.49 / 2.49) ** 2 / (1 - (0.49 / 2.49) ** 2)
        return float(out["walls"] - exits)

    assert lost(safe * 1.05) < 2e-3 and lost(safe * 0.5) > 0.05


def test_pipe_with_a_wide_cone_agrees_with_an_independent_trace() -> None:
    # a separate three-dimensional trace of a square section, made in the review of this module
    for radius, want in ((3, 0.611), (6, 0.806), (12, 0.841)):
        r = rays.pipe(3, 20, radius, 90, 20, 1.49, 0.5, 60, 30000, 1)
        assert r["through"] == pytest.approx(want, abs=0.012), radius
        total = r["through"] + r["walls"] + r["entrance"] + r["material"]
        assert total == pytest.approx(1, abs=1e-6)


# ---- rooms and lamps


def test_narrow_spots_in_a_large_room_give_no_more_light_than_the_lamps() -> None:
    d, text = run("room", length_m=60, width_m=60, height_m=3, lamps_x=1, lamps_y=1, beam_deg=10)
    assert float(np.mean(d["direct"])) == pytest.approx(2400 / 3600, rel=0.02)
    assert "narrow" in text and d["mean"] < 1
    # traced photon by photon in the review: 117 lx, 96 of them direct
    many = dict(length_m=40, width_m=20, height_m=3, lamps_x=8, lamps_y=4, beam_deg=15)
    d, _ = run("room", **many)
    assert d["mean"] == pytest.approx(117, rel=0.04)
    assert float(np.mean(d["direct"])) == pytest.approx(96, rel=0.02)
    # both ways of laying out the light agree where both hold
    lamp = np.array([[2.0, 2.0, 3.0]])
    flux = room._lay(lamp, 1.0, 4, 4, 9, 9, 5.0) * 1000 / (4 / 9) ** 2
    point = room.light(4, 4, 3.0, 1.0, lamp, 1000, 5.0, (0, 0, 0), 1.0)["direct"]
    assert flux.mean() == pytest.approx(point.mean(), rel=0.02)


def test_room_against_point_formula_and_energy_balance() -> None:
    lamp = np.array([[2.0, 2.0, 3.0]])
    r = room.light(4, 4, 3.0, 1.0, lamp, 1000, 1.0, (0, 0, 0), 1.0)
    assert r["lux"].max() == pytest.approx(1000 / math.pi / 4, rel=0.01)  # I/h² under the lamp
    assert r["balance"] == pytest.approx(1, abs=0.01)
    # a cube with one reflectance: mean light on its surfaces is flux / (area (1 - rho))
    c = room.light(3, 3, 3, 1.5, np.array([[1.5, 1.5, 2.999]]), 1000, 1.0, (0.5, 0.5, 0.5), 1.0)
    s = c["surfaces"]
    mean = (s["floor"] * 9 + s["ceiling"] * 9 + s["walls"] * 36) / 54
    assert mean == pytest.approx(1000 / (54 * 0.5), rel=0.02)


def test_room_reports_the_need_and_a_readable_ies_file() -> None:
    d, text = run("room")
    assert not d["enough"] and "not met" in text and d["lamps_for_need"] > 6
    more, _ = run("room", lamps_x=4, lamps_y=3)
    assert more["enough"]
    lines = d["ies"].split("\r\n")
    assert lines[0] == "IESNA:LM-63-2002" and "TILT=NONE" in lines
    k = lines.index("TILT=NONE")
    count = int(lines[k + 1].split()[3])
    v = [float(x) for x in " ".join(lines[k + 3 :]).split()]
    ang, cd = v[:count], np.array(v[count + 1 :])
    assert len(ang) == len(cd) == count and ang[-1] == 90
    a = np.radians(np.linspace(0, 90, 901))
    flux = np.interp(np.degrees(a), ang, cd) * np.sin(a) * 2 * math.pi
    total = float(((flux[1:] + flux[:-1]) / 2 * np.diff(a)).sum())
    assert total == pytest.approx(3000, rel=0.01)
    assert "W/m²" not in text and "Taken" in text and "110°" in text
    assert "W/m²" in run("room", lamp_watt=25)[1]


@pytest.mark.parametrize("beam", [5, 10, 24, 60, 120, 160])
def test_ies_file_holds_the_stated_lumens(beam: float) -> None:
    lines = room.ies("x", 1000, 10, room.order(beam / 2), 0.1).split("\r\n")
    k = lines.index("TILT=NONE")
    n = int(lines[k + 1].split()[3])
    v = [float(x) for x in " ".join(lines[k + 3 :]).split()]
    a = np.radians(np.linspace(0, 90, 9001))
    f = np.interp(np.degrees(a), v[:n], v[n + 1 :]) * np.sin(a) * 2 * math.pi
    assert float(((f[1:] + f[:-1]) / 2 * np.diff(a)).sum()) == pytest.approx(1000, rel=0.015)


def test_whole_lamp_adds_up() -> None:
    d, text = run("lamp", battery_wh=50)
    assert sum(d["flow_w"].values()) == pytest.approx(d["watt"], rel=1e-9)
    assert d["battery_hours"] == pytest.approx(50 / d["watt"]) and "battery lasts" in text
    assert d["lux"] == pytest.approx(d["candela"] / 4)
    with pytest.raises(ValueError, match="at most"):
        run("lamp", led_ma=4000)
    with pytest.raises(ValueError, match="no LED"):
        run("lamp", led="nothing")


@pytest.mark.parametrize(
    ("key", "k"),
    [
        ("diffuser", dict(thick_mm=10, scatter_per_mm=12, forward=0, absorb_per_m=0, index=2.5)),
        ("diffuser", dict(scatter_per_mm=0, absorb_per_m=0, index=2.5)),
        ("pipe", dict(before_mm=50, after_mm=50, width_mm=0.2, absorb_per_m=0)),
        ("driver", dict(kind="boost", series=12, supply_v=12, khz=20, out_uf=0.01)),
        ("room", dict(length_m=60, width_m=60, height_m=20, lamps_x=20, lamps_y=20)),
    ],
)
def test_heavy_inputs_end_in_time(key: str, k: dict[str, Any]) -> None:
    with budget.limit(35, lambda: False):
        d, _ = run(key, **k)
    from vector.tools.sensing import _clean

    assert len(json.dumps(_clean(d))) < 500_000


@pytest.mark.parametrize(
    ("said", "tool_id", "want"),
    [
        (
            "Light level in a 6 x 4 m office with 8 lamps of 3000 lm",
            "room",
            {"length_m": 6, "width_m": 4, "lamps_x": 4, "lamps_y": 2, "use": "office"},
        ),
        (
            "Series resistor for 3 white LEDs at 20 mA on 12 V",
            "driver",
            {"kind": "resistor", "series": 3, "led_ma": 20, "supply_v": 12},
        ),
        ("Which LEDs give 1000 lm at 4000 K?", "led", {"lumen": 1000, "cct": 4000}),
        ("أي ليد أحتاج لإعطاء 1000 لومن عند 4000 كلفن؟", "led", {"lumen": 1000, "cct": 4000}),
        ("إضاءة غرفة 6 × 4 م مع 8 مصابيح 3000 لومن", "room", {"lamps_x": 4, "lamp_lumen": 3000}),
        ("Light level in a 6 x 4 m office with 8 lamps of 3,000 lm", "room", {"lamp_lumen": 3000}),
        ("مقاومة على التوالي لـ 3 ليد عند 20 مللي أمبير على 12 فولت", "driver", {"series": 3}),
    ],
)
def test_stated_questions_reach_the_tool(said: str, tool_id: str, want: dict[str, Any]) -> None:
    got = read_intent(said)
    assert got is not None and got.tool_id == f"light.{tool_id}"
    assert {k: got.arguments[k] for k in want} == want
    RUN[tool_id][0](**got.arguments)


@pytest.mark.parametrize(
    "said",
    ["Turn on the office lamps", "Which LEDs are nice?", "Why do LEDs need a resistor?",
     "Light a 6 x 4 m room with 8 lamps of 3000 lm and send me an email",
     "light level in a 6 x 4 m office with 0 lamps of 3000 lm",
     "light level in a -6 x 4 m office with 8 lamps of 3000 lm",
     "إضاءة غرفة ٦ × ٤ متر مع ٠ مصابيح ٣٠٠٠ لومن"],
)  # fmt: skip
def test_other_sentences_do_not(said: str) -> None:
    got = read_intent(said)
    assert got is None or not got.tool_id.startswith("light.")


def test_coloured_leds_are_not_judged_by_colour_temperature() -> None:
    rows = leds.choose(500, 60, 4000, 80, "colour", 0.5)
    assert rows and all(r["fits"] for r in rows)


@pytest.mark.parametrize(
    ("size", "grid", "beam", "lux"),
    [((30, 15), (6, 3), 24, 118.9), ((40, 30), (8, 6), 36, 115.4)],
)
def test_mean_light_from_narrow_spots(size: Any, grid: Any, beam: float, lux: float) -> None:
    """Values of two separate ray traces, one made in the second review; were 5 to 6 % too high."""
    d, _ = run("room", length_m=size[0], width_m=size[1], height_m=3, lamps_x=grid[0],
                lamps_y=grid[1], beam_deg=beam)  # fmt: skip
    assert d["mean"] == pytest.approx(lux, rel=0.01)
