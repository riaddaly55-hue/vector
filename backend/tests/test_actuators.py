"""Actuators and machine elements (Directive #6 M3) against independent references: textbook
examples, data sheets, closed-form solutions and geometry generated a second way."""

from __future__ import annotations

import math
from itertools import pairwise
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from vector.actuators import gears as G
from vector.actuators import linear as L
from vector.actuators import mech as X
from vector.actuators import motor as M
from vector.actuators import servo as S
from vector.core.result_shapes import EXAMPLES
from vector.guardian.models import CAPABILITIES, Risk
from vector.tools.actuators import _TOOLS, ARGS, actuator_tools

RE40 = M.Motor(24, 0.299, 0.0302, 0.137, 4.7, 1.9, 155, 142e-7, 41.6, 1120, 12000)


# ---- motors


def test_motor_curves_obey_the_power_balance_and_the_closed_form_maximum() -> None:
    c = M.curves(RE40, 401)
    best = max(c["efficiency"])
    assert best == pytest.approx(M.characteristics(RE40)["max_efficiency"], abs=1e-4)
    for q, n, i in zip(c["torque_nm"], c["speed_rpm"], c["current_a"], strict=True):
        w = n * math.pi / 30
        lost = i * i * RE40.resistance_ohm + RE40.kt_nm_a * RE40.no_load_a * w
        assert RE40.voltage_v * i == pytest.approx(q * w + lost, rel=1e-9)


def test_motor_against_the_listed_values_of_a_maxon_re_40() -> None:
    """Distributor listing of part 148867: 7580 rpm no load, 5.77 A continuous."""
    assert M.characteristics(RE40)["no_load_rpm"] == pytest.approx(7580, rel=2e-3)
    n = M.nominal_point(RE40)
    assert n["current_a"] == pytest.approx(5.77, rel=0.1)  # 8 % high: see docs/actuators.md
    assert n["torque_nm"] == pytest.approx(0.177, rel=0.1)


def test_heating_ends_at_the_steady_temperature_and_can_run_away() -> None:
    i = 0.8 * M.continuous_current(RE40)
    end = M.heat_up(RE40, i, 12 * RE40.tau_motor_s)["winding_c"][-1]
    assert end == pytest.approx(M.steady_temperature(RE40, i), rel=1e-3)
    assert M.steady_temperature(RE40, M.continuous_current(RE40)) == pytest.approx(155, 1e-6)
    assert M.steady_temperature(RE40, 60) is None


# ---- gears


def _root_section(z: int, x: float, hf: float = 1.25, rho: float = 0.38) -> tuple[float, float]:
    """The 30° root chord of a hobbed tooth, found by rolling the rack's tip circle around the
    gear and taking its envelope (module 1): half chord and its height."""
    a = math.radians(20)
    r = z / 2
    e = math.pi / 4 - hf * math.tan(a) - (1 - math.sin(a)) * rho / math.cos(a)
    cx0, depth = math.pi / 2 - e, rho - hf + x  # from the tooth's centre line; from the pitch line

    def point(phi: float) -> tuple[float, float]:
        cx, cy = cx0 - r * phi, r + depth
        dx, dy = cx, cy - r  # from the pitch point
        n = math.hypot(dx, dy)
        px, py = cx + rho * dx / n, cy + rho * dy / n
        return (px * math.cos(phi) + py * math.sin(phi), -px * math.sin(phi) + py * math.cos(phi))

    def slope(phi: float) -> float:
        (x0, y0), (x1, y1) = point(phi - 1e-6), point(phi + 1e-6)
        return abs(math.atan2(x1 - x0, y1 - y0))  # from the tooth's centre line

    def off(phi: float) -> float:
        s = slope(phi)
        return min(s, math.pi - s) - math.pi / 6

    grid = [cx0 / r + k * 1e-3 for k in range(-600, 601)]
    roots = []
    for p, q in pairwise(grid):
        if off(p) * off(q) < 0:
            for _ in range(60):
                mid = (p + q) / 2
                p, q = (mid, q) if off(p) * off(mid) > 0 else (p, mid)
            roots.append(point(p))
    # the tooth's own flank: right of its centre line, inside half a pitch
    return next(c for c in roots if 0 < c[0] < math.pi / 2)


@pytest.mark.parametrize(("z", "x"), [(20, 0.0), (18, 0.3), (40, 0.0), (90, -0.2), (150, 0.4)])
def test_root_chord_of_iso_6336_matches_the_generated_fillet(z: int, x: float) -> None:
    g = G.GearPair(z, 60, 1.0, 10.0, x1=x)
    geo = G.geometry(g)
    form = G.tooth_form(g, 1, geo)
    half, height = _root_section(z, x)
    assert form["s_fn"] / 2 == pytest.approx(half, rel=2e-3)
    # the load at the outer point of single contact: one base pitch below the tip on the line of
    # action, pushing along the flank's normal, which cuts the tooth's centre line
    rb, ra = z / 2 * math.cos(math.radians(20)), geo["da1"] / 2
    roll = math.sqrt(ra**2 - rb**2) - math.pi * math.cos(math.radians(20)) * (geo["eps_alpha"] - 1)
    press = math.atan(roll / rb)
    r = rb / math.cos(press)
    thick = math.pi / 4 + x * math.tan(math.radians(20))  # half, on the pitch circle
    gamma = thick / (z / 2) + G.inv(math.radians(20)) - G.inv(press)
    px, py = r * math.sin(gamma), r * math.cos(gamma)
    tilt = press - gamma  # of the force against the horizontal
    arm = py - px * math.tan(tilt) - height
    yf = 6 * arm * math.cos(tilt) / ((2 * half) ** 2 * math.cos(math.radians(20)))
    assert form["YF"] == pytest.approx(yf, rel=5e-3)


def test_gear_geometry_and_contact_factors_against_closed_forms() -> None:
    r = G.iso6336(G.GearPair(20, 60, 3, 30), 200, 1450)
    f = r["factors"]
    a = math.radians(20)
    assert f["ZH"] == pytest.approx(math.sqrt(2 / (math.sin(a) * math.cos(a))), 1e-9)
    assert f["ZE"] == pytest.approx(189.8, abs=0.05)  # steel on steel, as tabulated
    # contact stress without load factors is Hertz at the pitch point, times the contact ratio
    ft = 2000 * 200 / 60
    r1, r2 = 30 * math.sin(a), 90 * math.sin(a)
    hertz = G.hertz_line(ft / math.cos(a), 30, r1, r2)
    assert r["sigma_H0"] == pytest.approx(hertz * f["Zeps"], rel=1e-9)
    # a 25-tooth standard gear has the contact ratio of the textbook line-of-action formula
    geo = r["geometry"]
    path = math.sqrt(33**2 - (30 * math.cos(a)) ** 2) - 30 * math.sin(a)
    path += math.sqrt(93**2 - (90 * math.cos(a)) ** 2) - 90 * math.sin(a)
    assert geo["eps_alpha"] == pytest.approx(path / (3 * math.pi * math.cos(a)), 1e-9)


def test_profile_shift_moves_the_axes_to_the_involute_solution() -> None:
    geo = G.geometry(G.GearPair(18, 45, 2.0, 20, x1=0.5, x2=0.2))
    awt = geo["alpha_wt"]
    assert G.inv(awt) == pytest.approx(
        G.inv(math.radians(20)) + 2 * 0.7 / 63 * math.tan(math.radians(20)), abs=1e-12
    )
    assert geo["center_distance"] == pytest.approx(63 * math.cos(math.radians(20)) / math.cos(awt))
    assert 64.2 < geo["center_distance"] < 64.4


def test_agma_example_14_4_of_shigley() -> None:
    """17/52 teeth, Pd 10, 1.5 in, 4 hp at 1800 rpm, Qv 6, HB 240/200, 10^8 cycles, R 0.90."""
    r = G.agma(17, 52, 10, 1.5, 4, 1800, j_p=0.30, j_g=0.40, hb_p=240, hb_g=200,
               lewis_p=G.lewis(17), lewis_g=G.lewis(52))  # fmt: skip
    assert r["Wt_lbf"] == pytest.approx(164.8, abs=0.05)
    assert r["Kv"] == pytest.approx(1.377, abs=5e-4)
    assert r["Ks"] == pytest.approx([1.043, 1.052], abs=1e-3)
    assert r["Km"] == pytest.approx(1.22, abs=2e-3)
    assert r["I"] == pytest.approx(0.121, abs=5e-4)
    p, w = r["gears"]
    assert [p["bending_psi"], w["bending_psi"]] == pytest.approx([6417, 4852], rel=5e-3)
    assert [p["SF"], w["SF"]] == pytest.approx([5.62, 6.84], abs=0.03)
    assert [p["SH"], w["SH"]] == pytest.approx([1.69, 1.52], abs=0.02)


def test_dynamic_factor_never_falls_with_speed_and_says_when_it_ends() -> None:
    g = G.GearPair(20, 60, 3, 30)
    runs = [G.iso6336(g, 200, n, ka=1.25, quality=8) for n in range(500, 30001, 500)]
    kv = [r["factors"]["KV"] for r in runs]
    assert all(b >= a - 1e-12 for a, b in pairwise(kv)) and kv[-1] > 1.4
    assert runs[0]["kv_in_range"] and not runs[-1]["kv_in_range"]
    assert "method C" in runs[-1]["assumed"][0]


def test_load_sharing_and_hardness_ranges() -> None:
    def kha(quality: int, beta: float, heat: Any, hard: float) -> float:
        m = G.GearMaterial(heat, hard)
        r = G.iso6336(G.GearPair(20, 60, 3, 30, beta_deg=beta), 300, 1450, m, m, quality=quality)
        return float(r["factors"]["KHa"])

    assert [kha(q, 0, "case_hardened", 700) for q in (6, 7, 8)] == [1.0, 1.1, 1.2]
    assert [kha(q, 15, "case_hardened", 700) for q in (6, 7, 8)] == [1.1, 1.2, 1.4]
    assert [kha(q, 0, "through_hardened", 300) for q in (6, 7, 8, 9)] == [1.0, 1.0, 1.1, 1.2]
    assert kha(9, 0, "case_hardened", 700) > 1.2
    for heat, hard in (("case_hardened", 300), ("through_hardened", 500)):
        with pytest.raises(ValueError, match="rated for a hardness"):
            kha(6, 0, heat, hard)


def test_gear_outline_is_an_involute_with_the_right_tooth_thickness() -> None:
    z, m = 24, 2.0
    pts = G.outline(z, m, flank=200)
    rb = z * m / 2 * math.cos(math.radians(20))
    pitch = min((p for p in pts[:404] if p[1] > 0), key=lambda p: abs(math.hypot(*p) - z * m / 2))
    assert math.atan2(pitch[1], pitch[0]) * z * m == pytest.approx(math.pi * m / 2, rel=5e-3)
    for x, y in pts[2:150]:  # one flank: polar angle + involute of the pressure angle is constant
        rad = math.hypot(x, y)
        phase = math.atan2(-y, x) + G.inv(math.acos(min(1.0, rb / rad)))
        assert phase == pytest.approx(math.pi / 2 / z + G.inv(math.radians(20)), abs=1e-9)


@pytest.mark.parametrize(
    ("fixed", "given", "ratio"),
    [("ring", "sun", 1 + 66 / 30), ("ring", "carrier", 1 / (1 + 66 / 30)),
     ("sun", "ring", 1 + 30 / 66), ("carrier", "sun", -66 / 30)],
)  # fmt: skip
def test_planetary_ratios_balance_and_losses(fixed: Any, given: Any, ratio: float) -> None:
    d = G.planetary(30, 18, 66, 3, fixed, given, torque_in_nm=5, rpm_in=900)
    assert d["ratio"] == pytest.approx(ratio)
    assert sum(d["torque_nm"].values()) == pytest.approx(0, abs=1e-9)
    lost = sum(d["torque_nm"][k] * d["rpm"][k] for k in d["rpm"])
    assert lost > 0 and 0.95 < d["efficiency"] < 1
    if fixed == "carrier":  # an ordinary gear train: the plain product of the two meshes
        assert d["efficiency"] == pytest.approx(0.985**2)


def test_cycloid_disc_touches_every_pin_while_it_rolls() -> None:
    """Conjugacy: at any input angle the disc, moved by the eccentric and turned back by 1/lobes,
    is a pin radius away from every ring pin, neither cutting it nor losing it."""
    lobes, rr, rp, e = 10, 30.0, 3.0, 1.5
    prof = G.cycloid_profile(lobes, rr, rp, e, 7201)
    for turn in (0.0, 0.7, 2.1, 4.4):
        best = []
        for sign in (1, -1):
            rot = sign * turn / lobes
            gaps = []
            for k in range(lobes + 1):
                t = 2 * math.pi * k / (lobes + 1)
                # the pin seen from the disc
                px, py = (
                    rr * math.cos(t) - e * math.cos(turn),
                    rr * math.sin(t) - e * math.sin(turn),
                )
                qx, qy = (
                    px * math.cos(rot) - py * math.sin(rot),
                    px * math.sin(rot) + py * math.cos(rot),
                )
                gaps.append(min(math.hypot(x - qx, y - qy) for x, y in prof) - rp)
            best.append(max(abs(g) for g in gaps))
        assert min(best) < 2e-3


def test_cycloid_pin_loads_carry_the_torque_and_undercut_is_refused() -> None:
    d = G.cycloidal(10, 60, 6, 1.5, 8, 20, 1500)
    assert d["ratio"] == -10 and d["output_rpm"] == -150 and d["loaded_pins"] in (5, 6)
    # no pin's lever can exceed the pitch radius e·N, so the mean load bounds the largest
    assert d["max_pin_force_n"] > 10_000 / (6 * 1.5 * 11)
    with pytest.raises(ValueError, match="undercut"):
        G.cycloidal(10, 60, 14, 2.4, 8, 20, 1500)
    with pytest.raises(ValueError, match="eccentricity"):
        G.cycloidal(10, 60, 6, 3, 8, 20, 1500)


def test_harmonic_drive_duty_cycle_and_three_line_stiffness() -> None:
    rated = G.harmonic(200, 67, segments=[(67, 20, 1)])
    assert rated["ratio"] == -100 and rated["life_h"] == pytest.approx(7000)
    half = G.harmonic(200, 67, segments=[(33.5, 20, 1)])
    assert half["life_h"] == pytest.approx(56000)  # cube law
    k = (3.1e4, 5e4, 5.7e4, 14.0, 48.0)
    w = G.harmonic(200, 67, stiffness=k, torque_nm=60)
    assert w["windup_rad"] == pytest.approx(14 / 3.1e4 + 34 / 5e4 + 12 / 5.7e4)


# ---- linear drives


def test_power_screw_example_8_1_of_shigley() -> None:
    """Square thread 32 × 4, two starts, 6.4 kN, µ = 0.08, collar 40 mm."""
    d = L.lead_screw(32, 4, 2, 6400, 0.08, 0, 40, 0.08)
    assert d["raise_nm"] == pytest.approx(26.18, abs=0.01)
    assert d["lower_nm"] == pytest.approx(9.77, abs=0.01)
    assert d["efficiency"] == pytest.approx(0.311, abs=1e-3)
    assert not d["self_locking"] and d["holds_with_collar"]


def test_ball_screw_limits_match_euler_and_the_beam_equation() -> None:
    d = L.screw_limits(17, 800, "supported-supported")
    i = math.pi * 17**4 / 64
    assert d["buckling_n"] == pytest.approx(math.pi**2 * 2.06e5 * i / 800**2)
    w = math.pi**2 * math.sqrt(2.06e11 * i * 1e-12 / (7850 * math.pi * 0.017**2 / 4 * 0.8**4))
    assert d["critical_rpm"] == pytest.approx(w * 30 / math.pi)
    s = L.ball_screw(20, 5, 17, 12000, 1000, 0.1, 600)
    assert s["life_rev"] == pytest.approx((12000 / 1200) ** 3 * 1e6)
    assert s["power_w"] == pytest.approx(1000 * 0.1 / s["efficiency"])  # force × speed / η
    assert 0.9 < s["efficiency"] < 0.98


def test_belt_length_is_the_length_of_the_wrapped_path() -> None:
    d = L.timing_belt(5, 20, 60, 180, 2, 1000, 15, 20)
    r1, r2 = 20 * 5 / (2 * math.pi), 60 * 5 / (2 * math.pi)
    g = math.asin((r2 - r1) / 180)
    path = 2 * math.sqrt(180**2 - (r2 - r1) ** 2) + r1 * (math.pi - 2 * g) + r2 * (math.pi + 2 * g)
    assert d["belt_length_mm"] == pytest.approx(path, rel=1e-12)
    assert d["effective_tension_n"] == pytest.approx(2 / (r1 / 1000))
    with pytest.raises(ValueError, match="overlap"):
        L.timing_belt(5, 20, 60, 60, 2, 1000, 15, 20)


def test_series_elastic_limits_match_a_time_simulation() -> None:
    """Motor inertia against a spring with a locked output, integrated in time."""
    k, j, n = 300.0, 1e-5, 50.0
    d = L.series_elastic(k, j, n, 1.0, 5000, torque_nm=20)
    jr = j * n * n
    # a free swing gives the resonance
    dt, th, w, t, ups = 1e-6, 0.01, 0.0, 0.0, []
    while len(ups) < 2:
        w -= k * th / jr * dt
        new = th + w * dt
        t += dt
        if th < 0 <= new:
            ups.append(t)
        th = new
    assert d["locked_output_resonance_hz"] == pytest.approx(1 / (ups[1] - ups[0]), rel=1e-3)
    # a 20 N·m sine at the stated bandwidth: motor speed and torque from finite differences
    om = 2 * math.pi * d["torque_bandwidth_hz"]
    h = 1e-5
    x = [20 / k * math.sin(om * i * h) for i in range(int(2 * math.pi / om / h) + 2)]
    speed = max(abs(q - p) / h for p, q in pairwise(x))
    drive = max(
        abs(jr * (x[i + 1] - 2 * x[i] + x[i - 1]) / h**2 + k * x[i]) for i in range(1, len(x) - 1)
    )
    used = (speed / d["max_speed_rad_s"], drive / d["max_torque_nm"])
    assert max(used) == pytest.approx(1, rel=2e-3)


# ---- shafts, bearings and small elements


def test_shaft_example_7_1_of_shigley() -> None:
    """1.1 in shoulder, 1260 lbf·in alternating bending, 1100 lbf·in steady torque, AISI 1050 CD."""
    r = X.shaft_fatigue(27.94, 142.36, 124.28, 724, 565, kf=1.58, kfs=1.37, reliability=0.99)
    assert r["n_goodman"] == pytest.approx(1.62, abs=0.01)
    assert r["n_yield"] == pytest.approx(4.5, abs=0.01)
    kt, kts = X.shoulder_kt(41.91, 27.94, 2.794)
    assert kt == pytest.approx(1.68, rel=0.05) and kts == pytest.approx(1.42, rel=0.05)  # charts
    assert X.notch(1.68, 2.794, 724) == pytest.approx(1.58, abs=0.01)
    assert X.notch(1.42, 2.794, 724, True) == pytest.approx(1.37, abs=0.01)


def test_shaft_deflection_and_critical_speed_against_beam_theory() -> None:
    i, e = math.pi * 20**4 / 64, 2.06e5
    r = X.shaft([(200, 20)], (0, 200), [(100, -1000, 0)])
    assert r["max_deflection_mm"] == pytest.approx(1000 * 200**3 / (48 * e * i), rel=1e-5)
    assert r["reactions_n"] == pytest.approx([500, 500])
    assert r["bearing_slope_rad"][0] == pytest.approx(1000 * 200**2 / (16 * e * i), rel=1e-3)
    # overhung load: F a² (L + a) / 3EI
    r = X.shaft([(300, 20)], (0, 200), [(300, -500, 0)])
    assert r["max_deflection_mm"] == pytest.approx(500 * 100**2 * 300 / (3 * e * i), rel=1e-3)
    # its own weight only: Rayleigh is within 1 % above the exact π² √(EI/ρA) / L²
    r = X.shaft([(1000, 20)], (0, 1000), [(500, -1e-6, 0)])
    exact = math.pi**2 * math.sqrt(2.06e11 * i * 1e-12 / (7850 * math.pi * 0.02**2 / 4))
    assert r["critical_speed_rpm"] == pytest.approx(exact * 30 / math.pi, rel=1e-3)
    # two planes combine as vectors
    r = X.shaft([(200, 20)], (0, 200), [(100, -300, 400)])
    assert r["reactions_n"] == pytest.approx([250, 250])


def _fe_critical(segs: list[tuple[float, float]], bear: tuple[float, float],
                 loads: list[tuple[float, float]]) -> float:  # fmt: skip
    """First bending speed from Euler-Bernoulli beam elements (independent of the tool)."""
    import numpy as np
    from scipy.linalg import eigh

    total = sum(s[0] for s in segs)
    ends = np.cumsum([s[0] for s in segs])
    x = np.unique(np.concatenate([np.linspace(0, total, 101), ends, bear, [p[0] for p in loads]]))
    size = 2 * len(x)
    k, m = np.zeros((size, size)), np.zeros((size, size))
    for i, (x0, x1) in enumerate(pairwise(x)):
        d, le = segs[int(np.searchsorted(ends, (x0 + x1) / 2))][1], x1 - x0
        ei, rho = 2.06e5 * math.pi * d**4 / 64, 7.85e-9 * math.pi * d * d / 4
        c = slice(2 * i, 2 * i + 4)
        k[c, c] += ei / le**3 * np.array(
            [[12, 6 * le, -12, 6 * le], [6 * le, 4 * le**2, -6 * le, 2 * le**2],
             [-12, -6 * le, 12, -6 * le], [6 * le, 2 * le**2, -6 * le, 4 * le**2]])  # fmt: skip
        m[c, c] += rho * le / 420 * np.array(
            [[156, 22 * le, 54, -13 * le], [22 * le, 4 * le**2, 13 * le, -3 * le**2],
             [54, 13 * le, 156, -22 * le], [-13 * le, -3 * le**2, -22 * le, 4 * le**2]])  # fmt: skip
    for at, f in loads:
        n = 2 * int(np.argmin(abs(x - at)))
        m[n, n] += f / 9806.65
    held = {2 * int(np.argmin(abs(x - b))) for b in bear}
    free = [i for i in range(size) if i not in held]
    lam = eigh(k[np.ix_(free, free)], m[np.ix_(free, free)], eigvals_only=True)[0]
    return float(math.sqrt(lam) * 30 / math.pi)


@pytest.mark.parametrize(
    ("segs", "bear", "loads"),
    [
        ([(300, 20)], (0, 200), [(100, 500), (300, 100)]),
        ([(300, 20)], (0, 200), [(100, 500), (300, 500)]),
        ([(400, 20)], (100, 300), [(0, 500), (200, 500), (400, 500)]),
        ([(200, 20)], (15.05, 184.95), [(100, 500)]),
        ([(40, 20), (60, 28), (50, 32), (50, 20)], (15, 185), [(75, 1800), (125, 1082)]),
    ],
)
def test_critical_speed_against_beam_finite_elements(segs: Any, bear: Any, loads: Any) -> None:
    pytest.importorskip("scipy")
    r = X.shaft(segs, bear, [(x, -f, 0) for x, f in loads])
    assert r["critical_speed_rpm"] == pytest.approx(_fe_critical(segs, bear, loads), rel=5e-3)


def test_shaft_safety_covers_the_part_that_only_carries_torque() -> None:
    for end, expect in ((20, 500 / 191 / math.sqrt(3)), (12, 500 / 884.2 / math.sqrt(3))):
        r = X.shaft([(100, 30), (100, end)], (0, 200), [(50, -1000, 0)], 300, (110, 200))
        assert r["min_yield"] == pytest.approx(expect, rel=0.03)
        assert r["min_yield"] == min(s["n_yield"] for s in r["sections"])


def test_bearing_life_loads_and_modified_life() -> None:
    b = X.bearing(55300, 31500, 10000, rpm=3000)
    assert b["L10_mrev"] == pytest.approx(5.53**3) and b["L10_h"] == pytest.approx(939.5, abs=0.1)
    axial = X.bearing(55300, 31500, 2000, 2000, 3000)
    assert axial["X"] == 0.56 and 1.3 < axial["Y"] < 1.75
    assert X.bearing(1e5, 5e4, 1e4, kind="roller")["L10_mrev"] == pytest.approx(10 ** (10 / 3))
    # aISO: 0.1 without any clean load share, rising with κ and cleanliness, capped at 50
    assert X.a_iso(1.0, 1e-12) == pytest.approx(0.1, abs=1e-3)
    values = [X.a_iso(k, 0.1) for k in (0.1, 0.4, 1, 2, 4, 9)]
    assert values == sorted(values) and values[-1] == values[-2]
    assert X.a_iso(4, 5) == 50
    # above 100 mm mean diameter the fatigue load limit falls as (100/D)^0.5
    big = X.bearing(1e6, 1.5e6, 1e5, rpm=300, mean_diameter_mm=300, visc_mm2_s=40, ec=0.2)
    assert big["aISO"] == pytest.approx(2.71, rel=0.01)
    # the three κ ranges of ISO 281 meet
    for k in (0.4, 1.0):
        assert X.a_iso(k - 1e-9, 0.2) == pytest.approx(X.a_iso(k + 1e-9, 0.2), rel=3e-3)
        assert X.a_iso(k - 1e-9, 0.2, True) == pytest.approx(X.a_iso(k + 1e-9, 0.2, True), rel=3e-3)


def test_small_elements_against_closed_forms() -> None:
    k = X.key(25, 100, 30)
    assert (k["width_mm"], k["height_mm"], k["force_n"]) == (8, 7, 8000)
    assert k["pressure_mpa"] == pytest.approx(8000 / (3.5 * 22))
    u = X.universal_joint(30, 1000)
    assert u["max_ratio"] == pytest.approx(1 / math.cos(math.radians(30)))
    # the output angle is atan(tan θ / cos β): its largest lead over a turn
    lead = max(
        math.atan(math.tan(t) / math.cos(math.radians(30))) - t
        for t in (x * math.pi / 2000 for x in range(999))
    )
    assert u["max_angle_error_deg"] == pytest.approx(math.degrees(lead), abs=1e-3)
    assert X.coupling(20, 50, 1.5, parallel_mm=0.1)["misalignment_ok"] is None
    j = X.coupling(20, 50, 1.5, 0, None, None, 0.1, 0.2, 0.6, 1.0)
    assert j["misalignment_used"] == pytest.approx(1.1) and not j["misalignment_ok"]
    c = X.cable_drive(2, 100, 1000, 180, 0.15)
    assert c["efficiency"] == pytest.approx(math.exp(-0.15 * math.pi))
    b = X.bellows(40, 70, 120, 1.0, 70)
    assert b["stroke_available_mm"] >= 120 > b["stroke_available_mm"] * (1 - 1 / b["folds"])


# ---- servo axis


def test_servo_sizing_matches_hand_calculation_and_the_loop_follows() -> None:
    ax = S.Axis(50, 0.8, 0.0, 0.5, 0.0, 3.0)
    mv = S.Move(90, 1.0, 0.5, 1 / 3)
    r = S.size(RE40, ax, mv)
    acc = math.pi / 2 / (2 / 3) / (1 / 3)
    peak = (0.5 * acc + 3) / 50 / 0.8 + RE40.inertia_kg_m2 * acc * 50
    assert r["peak_motor_torque_nm"] == pytest.approx(peak, rel=1e-6)
    assert r["peak_motor_rpm"] == pytest.approx(math.pi / 2 * 1.5 * 50 * 30 / math.pi, rel=0.01)
    assert r["ok"]
    sim = S.simulate(RE40, ax, mv)
    assert sim["max_error_deg"] < 1 and abs(sim["final_error_deg"]) < 0.05
    slow = S.size(RE40, ax, S.Move(3600, 1.0, 0.5))
    assert not slow["checks"]["voltage"]
    # the voltage is that of the warm winding, and a current limit is a check of its own
    assert r["hot_resistance_ohm"] > RE40.resistance_ohm
    weak = S.size(RE40, ax, mv, current_limit_a=1.0)
    assert not weak["checks"]["current"] and not weak["ok"]
    with pytest.raises(ValueError, match="too long to simulate"):
        S.simulate(RE40, ax, S.Move(90, 60, 0), 100)
    a, w, _ = S.profile(mv, 1.0)
    assert a == pytest.approx(math.pi / 2) and w == 0


# ---- tools, Guardian and API


def test_every_tool_is_pure_r0_and_refuses_what_is_out_of_range() -> None:
    assert CAPABILITIES["actuator.model"].min_risk == Risk.R0
    tools = actuator_tools()
    assert len(tools) == 13
    for t in tools:
        assert t.definition.risk == 0 and t.definition.side_effect == "none"
    for key, _, _, args, fn in _TOOLS:
        data, text = fn(args.model_validate(EXAMPLES[f"actuator.{key}"]))
        assert data and text.endswith(".")
    bad = EXAMPLES["actuator.gear_pair"]
    for change in ({"z1": 2}, {"module_mm": float("nan")}, {"rpm": 1e9}, {"code": "x"}):
        with pytest.raises(ValidationError):
            ARGS["gear_pair"].model_validate(bad | change)


def test_api_runs_each_calculation_and_explains_refusals(client: TestClient, auth: Any) -> None:
    ok = client.post("/api/v1/actuators/planetary", json={"sun": 30, "planet": 18}, headers=auth)
    assert ok.status_code == 200
    out = ok.json()
    assert out["execution"]["status"] == "completed"
    assert out["output"]["data"]["ratio"] == pytest.approx(3.2)
    assert "not a certified rating" in out["output"]["text"]
    assert client.post("/api/v1/actuators/nope", json={}, headers=auth).status_code == 404
    assert (
        client.post("/api/v1/actuators/planetary", json={"sun": 1}, headers=auth).status_code == 422
    )
    cut = {"lobes": 10, "pin_circle_d_mm": 60, "pin_d_mm": 14, "eccentricity_mm": 2.4}
    refused = client.post("/api/v1/actuators/cycloidal", json=cut, headers=auth).json()
    assert refused["execution"]["status"] == "failed"
    assert "undercut" in refused["execution"]["error"]["message"]


@pytest.mark.parametrize(
    ("text", "tool", "args"),
    [
        ("Planetary gearbox with sun 30, planet 18 and 3 planets", "planetary",
         {"sun": 30, "planet": 18, "planets": 3}),
        ("Planetary gearbox with sun 30 and planet 18, sun fixed, ring input", "planetary",
         {"sun": 30, "planet": 18, "fixed": "sun", "input": "ring"}),
        ("planetary gear sun 30 planet 18 fixed carrier input ring", "planetary",
         {"sun": 30, "planet": 18, "fixed": "carrier", "input": "ring"}),
        ("planetary gear sun 30 planet 18, carrier is the input", "planetary",
         {"sun": 30, "planet": 18, "fixed": "ring", "input": "carrier"}),
        ("احسب نسبة علبة تروس كوكبية الشمس ٣٠ و الكوكب ١٨", "planetary", {"sun": 30, "planet": 18}),
        ("Check the gear strength of 20/60 teeth, module 3 mm, 30 mm face width, 200 N·m, 1450 rpm",
         "gear_pair", {"z1": 20, "z2": 60, "module_mm": 3, "face_width_mm": 30, "torque_nm": 200,
                       "rpm": 1450}),
        ("Bearing life for C 55.3 kN, C0 31.5 kN, load 10 kN at 3000 rpm", "bearing",
         {"dynamic_load_n": 55300, "static_load_n": 31500, "radial_n": 10000, "rpm": 3000}),
        ("Torque to raise 6.4 kN with a square double-start power screw, 32 mm diameter, 4 mm pitch, "
         "friction 0.08", "lead_screw",
         {"force_n": 6400, "major_mm": 32, "pitch_mm": 4, "starts": 2, "friction": 0.08,
          "thread_half_angle_deg": 0}),
    ],
)  # fmt: skip
def test_one_line_requests_reach_the_right_tool(text: str, tool: str, args: dict[str, Any]) -> None:
    from vector.core.engines import read_intent

    hit = read_intent(text)
    assert hit is not None and hit.tool_id == f"actuator.{tool}"
    assert hit.arguments == args
    ARGS[tool].model_validate(hit.arguments)


@pytest.mark.parametrize(
    "text",
    [
        "Explain how a planetary gearbox with sun 30 and planet 18 works",
        "Do not calculate a planetary gearbox with sun 30 and planet 18",
        "Planetary gearbox with sun 30, planet 18 and 5 idlers",
        "Planetary gearbox with sun 30",
        "Planetary gearbox with sun 30 and planet 18, sun fixed",
        "Planetary gearbox with sun 30 and planet 18, output ring",
        "Planetary gearbox with sun 30 and planet 18, ring input",
        "lead screw 20 mm pitch 4 mm 5 kN lift",
        "Gear strength of 20/60 teeth",
        "The bearing life of a marriage with C 5 kN, C0 3 kN, load 1 kN",
        "Buy a lead screw 20 mm, 4 mm pitch, 1 kN",
        "Planetary gearbox with sun 30.5 and planet 18",
        "planetary gearbox with sun 30 and planet 18, then simulate it",
    ],
)
def test_other_sentences_are_left_to_the_planner(text: str) -> None:
    from vector.core.engines import read_intent

    hit = read_intent(text)
    assert hit is None or not hit.tool_id.startswith("actuator.")


@pytest.mark.parametrize(
    "text",
    [
        "planetary gearbox, ring fixed, sun 30 input, planet 18 on the carrier",
        "planetary gearbox with sun 30 fixed and planet 18, ring input to carrier",
    ],
)
def test_a_role_right_after_the_sun_teeth_goes_to_the_planner(text: str) -> None:
    from vector.core.engines import read_intent

    assert read_intent(text) is None
