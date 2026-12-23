"""Materials test lab (Directive #6 M7) against closed forms and published values."""

import asyncio
import csv as csvlib
import dataclasses
import io
import math
import time

import pytest

np = pytest.importorskip("numpy")

from vector.core.engines import pasted_table, read_intent  # noqa: E402
from vector.guardian.models import CAPABILITIES, Risk  # noqa: E402
from vector.kernel import budget  # noqa: E402
from vector.testlab import age, bond, flow, plan, relax, spin, table, tensile  # noqa: E402
from vector.testlab import compare as cp  # noqa: E402
from vector.tools import testlab as T  # noqa: E402


def run(tool, **args):
    fn = next(x for x in T._TOOLS if x[0] == tool)
    return fn[4](fn[3](**args))


def csv(head, *cols):
    rows = [",".join(f"{v:.8g}" for v in r) for r in zip(*cols, strict=True)]
    return "\n".join([head, *rows])


# ---- tables


@pytest.mark.parametrize(
    "text",
    [
        "strain (%),stress (MPa)\n0,0\n0.5,10\n1,20",
        "strain [%];stress [kPa]\n0;0\n0,5;10000\n1;20000",
        "strain (mm/mm)\tstress (psi)\n0\t0\n0.005\t1450.377\n0.01\t2900.755",
        "الانفعال (%),الإجهاد (MPa)\n٠,٠\n٠.٥,١٠\n١,٢٠",
        "note,stress (MPa),strain (%)\nx,0,0\ny,10,0.5\nz,20,1",
        "0 0\n0.005 10\n0.01 20",
    ],
)
def test_tables_in_many_forms(text):
    t = table.read(text, [table.STRAIN, table.SIGMA], ("strain", "stress"))
    assert t.numbers["strain"] == pytest.approx([0, 0.005, 0.01])
    assert t.numbers["stress"] == pytest.approx([0, 10, 20], rel=1e-5)


def test_tables_say_what_they_assume_and_refuse():
    t = table.read("strain,stress\n0,0\n5,10\nbad,x\n10,20", [table.STRAIN, table.SIGMA])
    assert t.numbers["strain"] == pytest.approx([0, 0.05, 0.1]) and t.skipped == 1
    assert any("percent" in n for n in t.notes) and any("1 row " in n for n in t.notes)
    for bad in ("a,b\nx,y\nz,w", "strain (furlong),stress\n1,2\n3,4", "one line", "1e999,2\n3,x"):
        with pytest.raises(ValueError):
            table.read(bad, [table.STRAIN, table.SIGMA])
    with pytest.raises(ValueError, match="rows"):
        table.read("strain,stress\n" + "1,2\n" * 20_001, [table.STRAIN, table.SIGMA])
    k = table.read("temperature (K)\n373.15\n273.15", [table.TEMP])
    assert k.numbers["temp"] == pytest.approx([100, 0])


# ---- tensile


def test_elastic_plastic_curve_by_hand():
    """E 200 GPa up to 400 MPa, then straight to 500 MPa at 10 %: every value by hand."""
    e = np.concatenate([np.linspace(0, 0.002, 60), np.linspace(0.002, 0.1, 400)[1:]])
    s = np.where(e <= 0.002, 200e3 * e, 400 + (e - 0.002) / 0.098 * 100)
    d, text = run("tensile", csv=csv("strain,stress (MPa)", e, s))
    assert d["e_mpa"] == pytest.approx(200e3, rel=1e-3) and d["strength_mpa"] == pytest.approx(500)
    k = 100 / 0.098
    x = (400 - 0.002 * k + 200e3 * 0.002) / (200e3 - k)  # line from 0.2 % meets the second part
    assert d["proof_mpa"] == pytest.approx(400 + (x - 0.002) * k, rel=1e-3)
    assert d["tough_mj"] == pytest.approx(0.4 + 450 * 0.098, rel=1e-3)
    assert d["left_strain"] == pytest.approx(0.1 - 500 / 200e3, rel=1e-3)
    assert d["kind"] == "ductile" and "calculated values" not in text


def test_toe_compensation_and_iso_modulus():
    e = np.linspace(0, 0.03, 300)
    s = 3000 * np.maximum(e - 0.004, 0) + 0.3 * np.minimum(e / 0.004, 1)
    d, _ = run("tensile", csv=csv("strain,stress (MPa)", e, s))
    assert d["toe"] == pytest.approx(0.0039, abs=2e-4) and d["e_mpa"] == pytest.approx(
        3000, rel=0.01
    )
    s = 3000 * e * (1 - 5 * e)
    d, _ = run("tensile", csv=csv("strain,stress (MPa)", e, s), method="iso")
    assert d["e_mpa"] == pytest.approx(3000 * (1 - 5 * 0.003), rel=0.002)  # chord 0.05 to 0.25 %


def test_forces_travel_specimens_and_kinds():
    x = np.linspace(0, 2, 60)
    rows = ["specimen,travel (mm),force (kN)"]
    for name, f in (("a", 1.0), ("b", 1.1), ("c", 0.9)):
        rows += [f"{name},{u:.5f},{f * u:.6f}" for u in x]
    d, text = run("tensile", csv="\n".join(rows), area_mm2=10, length_mm=100)
    assert d["count"] == 3 and d["e_mpa"] == pytest.approx(10_000, rel=1e-4)
    assert d["spread"]["e_mpa"] == pytest.approx(1000, rel=1e-3) and "too low" in text
    with pytest.raises(ValueError, match="area_mm2"):
        run("tensile", csv="\n".join(rows), length_mm=100)
    kinds = {"metal": "necked", "plastic": "drawn", "rubber": "rubber", "brittle": "brittle"}
    for show, kind in kinds.items():
        d, text = run("tensile", show=show)
        assert d["kind"] == kind and text.startswith("Example with calculated values")


def test_hardening_exponent():
    """True stress 600 ε^0.2: necking at true strain 0.2 (Considère)."""
    true = np.linspace(0.002, 0.2, 400)
    s = np.minimum(600 * true**0.2, 200e3 * true)
    e = np.expm1(true)
    r = tensile.analyse(np.append(0, e), np.append(0, s / (1 + e)))
    assert r["n"] == pytest.approx(0.2, abs=0.005) and r["k_mpa"] == pytest.approx(600, rel=0.01)


# ---- flow


def test_every_law_is_found_again():
    g = np.logspace(-2, 3, 30)
    rng = np.random.default_rng(1)
    truth = {
        "newton": [math.log(5)], "power": [math.log(80), 0.4],
        "cross": [math.log(3000), math.log(0.5), 0.7],
        "carreau": [math.log(3000), math.log(2), 0.35],
        "bingham": [math.log(50), math.log(2)], "casson": [math.log(50), math.log(2)],
        "herschel": [math.log(50), math.log(10), 0.5],
    }  # fmt: skip
    for key, p in truth.items():
        eta = flow.BY_KEY[key].eta(g, np.array(p)) * (1 + rng.normal(0, 0.01, len(g)))
        best = flow.fit_all(g, eta)[0]
        assert best["key"] == key or (key == "newton" and best["rms"] < 0.012), (key, best["key"])
        again = flow.fit(flow.BY_KEY[key], g, eta)
        assert again["p"] == pytest.approx(p, abs=0.06), key


def test_temperature_shift_gives_back_the_activation_energy():
    d, text = run("rheology")
    pp = flow.P_BY_KEY["pp"]
    assert d["law"] == "cross" and d["ea_kj"] == pytest.approx(pp.ea, rel=0.03)
    assert d["asked_pa_s"] == pytest.approx(float(pp.eta(210)(np.array([100.0]))[0]), rel=0.03)
    d, text = run("rheology", temp_c=300, rate=1e6)
    assert "outside the measured range" in text
    # WLF: C1 and C2 of the reference temperature
    g, rows = np.logspace(-2, 2, 12), []
    for t in (120, 130, 140, 160):
        a = 10 ** (-10 * (t - 140) / (80 + t - 140))
        rows += [(t, x, 1e4 * a / (1 + (2 * a * x) ** 0.7)) for x in g]
    d, _ = run("rheology", csv=csv("temperature (C),shear rate (1/s),viscosity (Pa.s)",
                                   *zip(*rows, strict=True)), shift="wlf")  # fmt: skip
    assert d["c1"] == pytest.approx(10, rel=0.01) and d["c2"] == pytest.approx(80, rel=0.01)


def test_channel_flow_closed_forms():
    q, r, h, w, long = 1e-6, 1e-3, 1e-3, 0.05, 0.1
    # Newton: Hagen-Poiseuille; slit 12 η Q L/(w h³)
    d = flow.die(lambda g: np.full_like(g, 100.0), "pipe", 2 * r, long, q)
    assert d["dp"] == pytest.approx(8 * 100 * long * q / math.pi / r**4, rel=1e-4)
    assert d["speed"][0] / d["mean"] == pytest.approx(2, rel=1e-3)
    d = flow.die(lambda g: np.full_like(g, 100.0), "slit", h, long, q, w)
    assert d["dp"] == pytest.approx(12 * 100 * q * long / w / h**3, rel=1e-4)
    # power law: wall rate (3n+1)/4n times the rough one
    n, k = 0.4, 500.0
    d = flow.die(lambda g: k * g ** (n - 1), "pipe", 2 * r, long, q)
    wall = (3 * n + 1) / (4 * n) * 4 * q / math.pi / r**3
    assert d["dp"] == pytest.approx(2 * long / r * k * wall**n, rel=1e-3)
    # Bingham: Buckingham-Reiner
    d = flow.die(lambda g: 200 / g + 5, "pipe", 2 * r, long, q)
    f = 200 / d["wall"]
    back = math.pi * r**3 * d["wall"] / 4 / 5 * (1 - 4 / 3 * f + f**4 / 3)
    assert back == pytest.approx(q, rel=2e-3)


def test_cooling_time_of_a_plate():
    d, text = run("process", polymer="ps", wall_mm=2, melt_c=220)
    p = flow.P_BY_KEY["ps"]
    a = p.k / p.rho / p.cp
    want = 4e-6 / math.pi**2 / a * math.log(4 / math.pi * (220 - p.mould_c) / (p.out_c - p.mould_c))
    assert d["cool_s"] == pytest.approx(want) and "typical" in text
    # the first term alone: compare with the whole series in the middle of the plate
    k = np.arange(0, 40)
    fo = a * d["cool_s"] / 1e-6
    y = (
        4
        / math.pi
        * np.sum((-1.0) ** k / (2 * k + 1) * np.exp(-((2 * k + 1) ** 2) * math.pi**2 / 4 * fo))
    )
    assert y == pytest.approx((p.out_c - p.mould_c) / (220 - p.mould_c), rel=0.01)


# ---- spinning


def test_isothermal_thread():
    """v = v0 DR^(z/L), force 3 η Q ln(DR)/L."""
    p = flow.P_BY_KEY["pet"]
    kg_s, v = 2e-5, 5.0
    r = spin.melt(p, 285, 5e-4, kg_s, v, 2.0, cool=False, drag=False, inertia=False, eta=200.0)
    dr = v / r["v0"]
    assert r["force"][-1] == pytest.approx(3 * 200 * kg_s / p.rho * math.log(dr) / 2, rel=1e-4)
    assert r["v"] == pytest.approx(r["v0"] * dr ** (r["z"] / 2), rel=1e-3)


def test_melt_spinning_keeps_the_mass_and_cools():
    d, text = run("melt_spin")
    area = math.pi * (d["d_um"] / 2e6) ** 2
    assert area * spin.SOLID["pet"] * 1000 / 60 == pytest.approx(1.5 / 60000, rel=0.01)
    assert d["dtex"] == pytest.approx(15) and d["solid"] and 0.1 < d["freeze_m"] < 2
    assert d["line"]["c"] == sorted(d["line"]["c"], reverse=True)
    fast, _ = run("melt_spin", speed_m_min=3000)
    assert fast["stress_mpa"] > 2 * d["stress_mpa"]
    soft, text = run("melt_spin", length_m=0.1)
    assert not soft["solid"] and "too soft" in text


def test_onset_of_the_pulsing():
    """Draw resonance of a Newtonian thread (Kase; Pearson and Matovich): the linear problem
    A0(1+a), v0(1+u) has a growing mode above a draw ratio of 20.218."""
    from scipy.optimize import brentq

    n = 32
    x = np.cos(math.pi * np.arange(n + 1) / n)
    c = np.r_[2, np.ones(n - 1), 2] * (-1.0) ** np.arange(n + 1)
    gap = x[:, None] - x[None, :] + np.eye(n + 1)
    dx = np.outer(c, 1 / c) / gap
    dx = (dx - np.diag(dx.sum(axis=1)))[::-1, ::-1] * -2.0 * -1.0  # on 0 to 1
    z = (1 - x) / 2

    def growth(dr):
        b, v, i = math.log(dr), dr**z, np.eye(n + 1)
        # force u' + b u + b a = φ(t), u(0) = u(1) = 0; mass a_t = −v0 (a' + u'), a(0) = 0
        inv = np.linalg.inv((dx + b * i)[1:, 1:])
        one = inv.sum(axis=1)
        u = np.outer(one, b * inv[-1] / one[-1]) - b * inv
        m = -np.diag(v[1:]) @ dx[1:, 1:] @ (np.eye(n) + u)
        return float(max(np.linalg.eigvals(m).real))

    assert dx @ z == pytest.approx(np.ones(n + 1))
    assert brentq(growth, 15, 25) == pytest.approx(spin.RESONANCE, abs=0.01)


def test_wet_bulb_of_a_wet_thread():
    """Water in dry air of 40 °C cools to the wet bulb, 14 °C (psychrometric chart)."""
    r = spin.dry(spin.S_BY_KEY["water"], 0.02, 3e-4, 3.0, 40, 40, 1e-8, chi=0.3, target=0.6)
    assert float(r["t"].min()) == pytest.approx(14, abs=1.5)


def test_drying_thread_loses_what_leaves_it():
    r = spin.dry(spin.S_BY_KEY["acetone"], 0.25, 1e-4, 3.0, 80, 25, 1e-10)
    assert r["dry_s"] and r["wet"][-1] == pytest.approx(0.05, abs=2e-3)
    vol = 0.05 / 0.95 / 786 + 1 / 1300
    assert r["d"][-1] == pytest.approx(r["final_d"] * math.sqrt(vol * 1300), rel=0.01)
    slow = spin.dry(spin.S_BY_KEY["acetone"], 0.25, 2e-4, 3.0, 80, 25, 1e-10)
    assert 3 < slow["dry_s"] / r["dry_s"] < 4.2  # diffusion: the square of the thickness
    fine = spin.dry(spin.S_BY_KEY["acetone"], 0.25, 1e-4, 3.0, 80, 25, 1e-10, shells=48)
    assert fine["dry_s"] == pytest.approx(r["dry_s"], rel=0.03)


# ---- joints


def test_peel_by_hand():
    x = np.arange(0, 180, 0.5)
    f = np.where(x < 10, 5 * x, 50.0)
    d, text = run("peel", csv=csv("travel (mm),force (N)", x, f), width_mm=25)
    assert d["n_mm"] == pytest.approx(2) and d["g_j_m2"] == pytest.approx(4000)
    assert not d["sticks"] and "calculated values" not in text
    d, _ = run("peel", csv=csv("travel (mm),force (N)", x, f), angle=90)
    assert d["g_j_m2"] == pytest.approx(2000)
    saw = 30 + 40 * ((x / 12) % 1)
    d, text = run("peel", csv=csv("travel (mm),force (N)", x, saw))
    assert d["sticks"] and "sticks and slips" in text
    with pytest.raises(ValueError, match="too little"):
        run("peel", csv=csv("travel (mm),force (N)", x[:40], f[:40]))


def test_lap_joint_against_volkersen_and_goland_reissner():
    p, long, e, t, g, line = 1e5, 0.0125, 70e9, 1.6e-3, 0.8e9, 2e-4
    x, tau = bond.stresses(p, long, e, t, e, t, g, line)
    w = math.sqrt(2 * g / line / e / t)
    assert tau.max() / (p / long) == pytest.approx(w * long / 2 / math.tanh(w * long / 2), rel=1e-6)
    assert np.trapezoid(tau, x) == pytest.approx(p, rel=1e-3)
    # the softer sheet takes the higher peak at the end where the stiff one is loaded
    _, uneven = bond.stresses(p, long, e, t, 3 * e, t, g, line)
    assert abs(uneven[0] - uneven[-1]) > 0.1 * tau.max()
    assert bond.bending(1.0, long, e, t)[0] == pytest.approx(1, abs=0.02)
    assert bond.bending(5e6, 0.2, e, t)[0] == pytest.approx(0.261, abs=0.01)  # 1/(1+2√2)
    # peeling stresses hold no net force along the joint, without the end shear
    x, s = bond.opening(p, 0.05, e, t, 2.2e9, line, points=4001)
    _, v = bond.bending(p, 0.05, e, t)
    assert np.trapezoid(s, x) == pytest.approx(2 * v * p * 0.5, rel=0.03)


def test_lap_tool_answers():
    d, _ = run("lap")
    assert d["mean_mpa"] == pytest.approx(6.4) and d["weak"] in ("sheet", "glue")
    brittle, words = run("lap", glue="epoxy")
    assert brittle["holds_n"] < d["holds_n"] and "brittle" in words
    twice, _ = run("lap", double=True, t2_mm=3.2)
    assert twice["mean_mpa"] == pytest.approx(3.2) and twice["peel_mpa"] == 0
    assert "less than this load" in run("lap", load_n=50_000)[1]


# ---- time


def test_ageing_by_hand():
    rows = []
    for t in (70, 85, 100, 115):
        k = 1e-3 * math.exp(100e3 / flow.R * (1 / 373.15 - 1 / (t + 273.15)))
        rows += [(t, h, 50 * math.exp(-k * h)) for h in (0, 100, 300, 700, 1500)]
    d, text = run("ageing", csv=csv("temperature (C),time (h),strength (MPa)",
                                    *zip(*rows, strict=True)), use_c=60)  # fmt: skip
    want = math.log(2) / 1e-3 * math.exp(100e3 / flow.R * (1 / 333.15 - 1 / 373.15))
    assert d["ea_kj"] == pytest.approx(100, rel=1e-3) and d["life_h"] == pytest.approx(
        want, rel=0.01
    )
    assert d["kind"] == "first" and "25 K" not in text and "until the limit" in text


def test_ageing_range_warnings_and_courses():
    d, text = run("ageing", use_c=30)
    assert d["low_h"] < d["life_h"] < d["high_h"] and "25 K" in text
    h = np.linspace(0, 100, 7)
    for kind in ("zero", "first", "root"):
        got = age.course(kind, 0.5, 50.0, np.array([0.0, 50.0]))
        assert got == pytest.approx([1, 0.5]), kind
        k, sse = age.rates([1.0], [h], [age.course(kind, 0.5, 80.0, h)], kind)
        assert sse < 1e-10 and float(age._loss(kind, np.array([0.5]))[0]) / k[0] == pytest.approx(
            80
        )
    with pytest.raises(ValueError, match="two temperatures"):
        run("ageing", csv="temp (C),time (h),value\n80,0,1\n80,10,.9\n80,20,.8")
    with pytest.raises(ValueError, match="time 0"):
        run("ageing", csv="temp (C),time (h),value\n80,5,1\n80,10,.9\n90,5,.8\n90,10,.7")


def test_creep_of_a_standard_solid():
    """E∞ 100, E1 300, τ 10 s: creep time τ·E0/E∞, compliance 1/E∞ − (1/E∞ − 1/E0) e^(−t/λ)."""
    r = {"tau": np.array([10.0]), "parts": np.array([300.0]), "rest": 100.0, "start": 400.0}
    t = np.array([0.0, 1.0, 40.0, 400.0])
    want = 1 / 100 - (1 / 100 - 1 / 400) * np.exp(-t / 40)
    assert relax.creep(r, t) == pytest.approx(want, rel=1e-6)
    stored, lost = relax.swing(r, np.array([0.1]))
    assert stored[0] == pytest.approx(250) and lost[0] == pytest.approx(150)
    # several times: ∫ E(t−s) J(s) ds = t
    r = relax.fit(*np.array([[float(x) for x in q.split(",")]
                             for q in relax.example().split("\n")[1:]]).T)  # fmt: skip
    s = np.linspace(0, 1000, 40001)
    assert np.trapezoid(relax.relax(r, 1000 - s) * relax.creep(r, s), s) == pytest.approx(
        1000, rel=2e-3
    )


# ---- experiments


def test_plans():
    assert plan.aliases(5)[0] == 5 and plan.aliases(6)[0] == 4 and plan.aliases(7)[0] == 4
    assert plan.aliases(3) == (3, {"A": ["BC"], "B": ["AC"], "C": ["AB"], "AB": ["C"],
                                   "AC": ["B"], "BC": ["A"]})  # fmt: skip
    for k in range(3, 8):
        x = plan.points("fraction", k, 1, 0)
        assert np.allclose(x.T @ x, len(x) * np.eye(k)) and np.allclose(x.sum(axis=0), 0)
    # Cohen's table: d = 0.8 with 26 on each side, d = 0.5 with 64: power 0.80
    assert plan.power(26, 50, 0.8) == pytest.approx(0.807, abs=0.003)
    assert plan.power(64, 126, 0.5) == pytest.approx(0.801, abs=0.003)
    x = plan.points("curve", 3, 1, 0)
    assert np.abs(x).max() == pytest.approx(1) and len(x) == 8 + 6 + 4


def test_plan_sheet_is_complete_and_repeatable():
    d, _ = run("plan", blocks=2)
    assert d["chance"] > 0.8 and len(d["sheet"]) == d["total"] == d["settings"] * d["repeats"]
    seen = sorted((s["setting"], s["repeat"]) for s in d["sheet"])
    assert seen == sorted((i, r) for i in range(1, 9) for r in range(1, d["repeats"] + 1))
    assert d["csv"] == run("plan", blocks=2)[0]["csv"] != run("plan", blocks=2, seed=2)[0]["csv"]
    # filled in, the sheet can be read back
    rows = d["csv"].split("\n")
    filled = [rows[0]] + [
        r + str(3 * float(r.split(",")[3]) + i % 2) for i, r in enumerate(rows[1:])
    ]
    e, _ = run("effects", csv="\n".join(filled))
    assert e["rows"][0]["name"] == "temperature" and e["rows"][0]["effect"] == pytest.approx(
        120, abs=1
    )
    with pytest.raises(ValueError, match="too many"):
        run("plan", differ=0.2)


def test_pilot_plant_of_box_hunter_hunter():
    """Box, Hunter and Hunter, 2³ pilot plant: T 23, C −5, K 1.5, T×K 10."""
    y = [60, 72, 54, 68, 52, 83, 45, 80]
    rows = [(160 + 20 * (i & 1), 20 + 20 * (i >> 1 & 1), i >> 2, v) for i, v in enumerate(y)]
    d, _ = run("effects", csv=csv("T,C,K,yield", *zip(*rows, strict=True)))
    got = {r["name"]: r["effect"] for r in d["rows"]}
    assert got["T"] == pytest.approx(23) and got["C"] == pytest.approx(-5)
    assert got["K"] == pytest.approx(1.5) and got["T × K"] == pytest.approx(10)
    assert d["mean"] == pytest.approx(64.25)
    with pytest.raises(ValueError, match="never changes"):
        run("effects", csv="a,b,y\n1,2,3\n1,3,4\n1,4,5\n1,5,6")


def test_groups_against_scipy():
    from scipy import stats

    rng = np.random.default_rng(2)
    a, b = rng.normal(10, 1, 8), rng.normal(11.5, 3, 12)
    f, p = cp.welch([a, b])
    t = stats.ttest_ind(a, b, equal_var=False)
    assert f == pytest.approx(t.statistic**2) and p == pytest.approx(t.pvalue)
    q = cp.pairs([a, b])[0]
    lo, hi = t.confidence_interval()
    assert (-q["high"], -q["low"]) == pytest.approx((lo, hi)) and q["holm"] == q["p"]
    v = stats.weibull_min.rvs(8, scale=50, size=60, random_state=3)
    shape, _, scale = stats.weibull_min.fit(v, floc=0)
    w = cp.weibull(v)
    assert w["m"] == pytest.approx(shape, rel=1e-3) and w["scale"] == pytest.approx(scale, rel=1e-3)


def test_precision_after_iso_5725():
    """Three laboratories by hand: sr² mean of the variances, sL² (s_d² − sr²)/n."""
    gs = [np.array([10.0, 10.2]), np.array([10.5, 10.7]), np.array([9.9, 10.3])]
    r = cp.precision(gs)
    sr2 = (0.02 + 0.02 + 0.08) / 3
    sl2 = (2 * float(np.var([10.1, 10.6, 10.1], ddof=1)) - sr2) / 2
    assert r["sr"] == pytest.approx(math.sqrt(sr2)) and r["sl"] == pytest.approx(math.sqrt(sl2))
    assert r["big_r"] == pytest.approx(2.8 * math.sqrt(sr2 + sl2))


# ---- tools and chat


def test_every_tool_is_pure_and_marks_its_example():
    tools = T.testlab_tools()
    assert len(tools) == 12 and CAPABILITIES["testlab.model"].min_risk == Risk.R0
    assert all(t.definition.risk == 0 and t.definition.side_effect == "none" for t in tools)
    for key in ("tensile", "rheology", "peel", "ageing", "relax", "compare", "effects"):
        d, text = run(key)
        assert d["example"] and text.startswith("Example with calculated values, not measured")
    assert dataclasses.is_dataclass(flow.POLYMERS[0])


def test_names_from_the_data_are_cleaned():
    bad = "group,value\n<img src=x>\u202e![a](b),1\n<img src=x>\u202e![a](b),2\nb,3\nb,4"
    d, text = run("compare", csv=bad)
    assert not set("<>[]()!\u202e") & set(d["groups"][0]["name"]) and "<" not in text


TENSILE = "strain (%),stress (MPa)\n" + "\n".join(f"{i / 10},{2 * i}" for i in range(12))
AGE = "temperature (C),time (h),strength (MPa)\n80,0,10\n80,5,9\n80,9,8\n90,0,10\n90,5,8\n90,9,6"


@pytest.mark.parametrize(
    ("text", "tool", "args"),
    [
        (TENSILE, "tensile", {"csv": TENSILE}),
        ("Analyse this tensile test:\n" + TENSILE, "tensile", {"csv": TENSILE}),
        ("حلل بيانات اختبار الشد\n" + TENSILE, "tensile", {"csv": TENSILE}),
        ("Life at 40 °C from these ageing results\n" + AGE, "ageing", {"csv": AGE, "use_c": 40.0}),
        (
            "melt spinning of PET at 1500 m/min",
            "melt_spin",
            {"polymer": "pet", "speed_m_min": 1500.0},
        ),
        (
            "What is the cooling time of a 3 mm PP part?",
            "process",
            {"polymer": "pp", "wall_mm": 3.0},
        ),
        ("زمن تبريد قطعة PP سماكة ٣ مم", "process", {"polymer": "pp", "wall_mm": 3.0}),
    ],
)
def test_chat_requests_are_read_exactly(text, tool, args):
    got = read_intent(text)
    assert got is not None and got.tool_id == f"testlab.{tool}" and got.arguments == args
    run(tool, **args)


@pytest.mark.parametrize(
    "text",
    [
        "Why does this tensile test break early?\n" + TENSILE,
        "melt spinning of PET",
        "cooling time of a 3 mm steel part",
        "name,city\nA,B1\nC,D2\nE,F3\nG,H4\nI,J5",
        "Explain melt spinning of PET at 1500 m/min and then plan a factory",
    ],
)
def test_open_requests_go_to_the_planner(text):
    got = read_intent(text)
    assert got is None or not got.tool_id.startswith("testlab.")


# ---- found by the independent review


def test_numbers_and_names_in_quotes():
    d, _ = run("tensile", csv='strain (%),stress (MPa)\n' + "\n".join(
        f'"{q:.1f}","{400 * q:,.0f}"' for q in np.linspace(0, 5, 11)))  # fmt: skip
    assert d["strength_mpa"] == pytest.approx(2000) and d["break_pct"] == pytest.approx(5)
    german = table.read("strain (%);stress (MPa)\n0,0;0,5\n1,5;1.234,5\n2;2.000",
                        [table.STRAIN, table.SIGMA])  # fmt: skip
    assert german.numbers["stress"] == pytest.approx([0.5, 1234.5, 2000])
    with pytest.raises(ValueError, match="quotes"):
        table.read("strain (%),stress (MPa)\n0,0\n5,2,000", [table.STRAIN, table.SIGMA])
    d, _ = run("compare", csv='group,strength\n"steel, bare",1\n"steel, bare",2\nb,3\nb,5')
    assert [g["name"] for g in d["groups"]] == ["steel bare", "b"]


def test_long_and_similar_names_stay_apart():
    a, b = "aluminium sandblasted and primed", "aluminium sandblasted and etched"
    rows = [f"{a},{v}" for v in (10, 10.2, 10.1)] + [f"{b},{v}" for v in (11, 11.2, 11.1)]
    d, _ = run("compare", csv="\n".join(["group,strength", *rows, "A,1", "A,2", "A*,5", "A*,6"]))
    names = [g["name"] for g in d["groups"]]
    assert len(set(names)) == 4 and all(len(n) <= 28 for n in names)


@pytest.mark.parametrize(
    ("head", "row", "want"),
    [
        ("strain,stress_ksi", "0.001,29", {"stress": 199.95}),
        ("strain,stress ksi", "0.001,29", {"stress": 199.95}),
        ("strain_pct,stress, true", "1,5", {"strain": 0.01}),
        ("temp °F,time weeks", "212,1", {"temp": 100, "time": 604800}),
        ("temp (F),time (h)", "212,1", {"temp": 100}),
        ("temp_f,time_min", "212,1", {"temp": 100, "time": 60}),
        ("temperature_C,time", "100,1", {"temp": 100, "time": 3600}),
    ],
)
def test_units_without_brackets(head, row, want):
    cols = [table.STRAIN, table.SIGMA, table.TEMP, table.TIME]
    sep = ";"
    text = f"{head.replace(',', sep, 1)}\n{row.replace(',', sep)}\n{row.replace(',', sep)}"
    t = table.read(text, cols)
    for k, v in want.items():
        assert t.numbers[k][0] == pytest.approx(v, rel=1e-4)


@pytest.mark.parametrize("head", ["stress tsi", "stress_xyz", "stress [foo]", "stress lb/ft²"])
def test_unknown_units_are_refused(head):
    with pytest.raises(ValueError, match="known"):
        table.read(f"strain;{head}\n0;1\n1;2", [table.STRAIN, table.SIGMA])


def test_every_polymer_can_be_cooled_and_spun():
    for key, p in flow.P_BY_KEY.items():
        assert run("process", polymer=key)[0]["cool_s"] > 0 and p.mould_c < p.out_c, key
        assert key in spin.SOLID
    with pytest.raises(ValueError, match="bar"):
        run("process", size_mm=0.05, length_mm=5000, flow_cm3_s=5000)


def test_curved_effects_are_seen():
    rng, rows = np.random.default_rng(1), ["temperature,speed,strength"]
    for t in (190, 210, 230):
        for v in (20, 40, 60):
            rows += [f"{t},{v},{60 - 15 * ((t - 210) / 20) ** 2 + rng.normal(0, 0.3):.3f}"
                     for _ in range(2)]  # fmt: skip
    d, text = run("effects", csv="\n".join(rows))
    assert d["rows"][0]["name"] == "temperature²"
    assert d["rows"][0]["effect"] == pytest.approx(-15, abs=0.5)
    assert d["top"]["temperature"] == pytest.approx(210, abs=1)
    assert d["top_value"] == pytest.approx(60, abs=0.6) and d["s"] < 0.6
    assert "No effect" not in text and "Highest by this model" in text
    # corners and centre: something bends, but not which factor: no "no effect"
    rows = ["a,b,y"]
    for a, b in ((-1, -1), (-1, 1), (1, -1), (1, 1), (0, 0)):
        rows += [f"{a},{b},{50 + 9 * (a == 0) + rng.normal(0, 0.3):.3f}" for _ in range(3)]
    d, text = run("effects", csv="\n".join(rows))
    assert d["lack_p"] < 0.001 and "miss something" in text and "No effect" not in text
    assert "a²" in d["mixed"]


def test_top_of_a_surface():
    """y = 5 + 2a − 3a² + ab − b²: by hand a = 0.3636, b = 0.1818."""
    z = np.array([[a, b] for a in (-1, 0, 1) for b in (-1, 0, 1)], dtype=float)
    y = 5 + 2 * z[:, 0] - 3 * z[:, 0] ** 2 + z[:, 0] * z[:, 1] - z[:, 1] ** 2
    r = cp.effects(["a", "b"], z, y)
    assert r["top"] == pytest.approx({"a": 4 / 11, "b": 2 / 11}, abs=1e-6)
    assert r["top_value"] == pytest.approx(5 + 4 / 11)


def test_blocks_are_taken_out():
    rng, rows = np.random.default_rng(2), ["block,run,a,y"]
    for day in range(3):
        rows += [f"{day + 1},{i},{a},{50 + 5 * a + 20 * day + rng.normal(0, 0.3):.3f}"
                 for i, a in enumerate((-1, 1, -1, 1))]  # fmt: skip
    d, text = run("effects", csv="\n".join(rows))
    q = d["rows"][0]
    assert q["effect"] == pytest.approx(10, abs=0.5) and q["range"] < 1 and d["blocks"] == 3
    assert d["block_range"] == pytest.approx(40, abs=1) and "taken out" in text
    assert "not used: run" in text
    # one day for each setting: cannot be separated, and it says so
    _, text = run("effects", csv="day,a,y\nx,-1,1\nx,-1,2\ny,1,5\ny,1,6")
    assert "cannot be separated" in text


def test_plans_keep_to_their_limits():
    for low, high in ((100010, 100040), (12000, 12004), (293.15, 298.15), (1e-6, 3e-6)):
        for kind in ("three", "curve", "latin"):
            d, _ = run("plan", design=kind, factors=[{"name": "a", "low": low, "high": high},
                                                     {"name": "b", "low": 0, "high": 1}])  # fmt: skip
            v = {s["values"][0] for s in d["sheet"]}
            assert min(v) >= low and max(v) <= high and len(v) >= 3
            if kind != "latin":
                assert {low, high} <= v
            read = [float(x.split(",")[3]) for x in d["csv"].splitlines()[1:]]
            assert read == [s["values"][0] for s in d["sheet"]]
    two = [{"name": n, "low": 0, "high": 1} for n in "ab"]
    d, _ = run("plan", factors=two, repeats=4, blocks=7)
    sizes = [sum(s["block"] == b for s in d["sheet"]) for b in range(1, 8)]
    assert sorted(sizes) == [2, 2, 2, 2, 2, 3, 3]
    five = [{"name": n, "low": 0, "high": 1} for n in "abcde"]
    d, text = run("plan", factors=five, design="fraction")
    assert d["resolution"] == 5 and not d["mixed"] and "told apart" in text


def test_no_life_without_a_loss():
    for sign in (1, 0):
        rows = ["temp (C),time (h),strength"]
        for t in (70, 90, 110):
            k = 0.002 * math.exp(90e3 / 8.314 * (1 / 363.15 - 1 / (t + 273.15)))
            rows += [f"{t},{h},{40 * (1 + sign * 0.4 * (1 - math.exp(-k * h))):.3f}"
                     for h in (0, 50, 200, 800)]  # fmt: skip
        with pytest.raises(ValueError, match="does not fall"):
            run("ageing", csv="\n".join(rows))
    assert "hotter than every test" in run("ageing", use_c=200)[1]


@pytest.mark.parametrize("end", [0.5, 0.8, 0.99, 1.01, 3])
def test_a_rubber_is_a_rubber_at_any_strain(end):
    e = np.linspace(0, end, 200)
    s = 2 * (1 + e - 1 / (1 + e) ** 2)
    d, text = run("tensile", csv=csv("strain (-),stress (MPa)", e, s))
    assert d["kind"] == "rubber" and "proof" not in text


def test_a_slack_thread_is_named():
    d, text = run("melt_spin", g_min=10, hole_mm=1, speed_m_min=200, length_m=5)
    assert d["slack"] and "slack" in text and "pulled with" not in text
    assert not run("melt_spin")[0]["slack"]


@pytest.mark.parametrize("tau", [100, 178, 300, 560, 1000])
def test_standard_solid_from_its_data_at_any_time_constant(tau):
    t = np.logspace(0, 5, 60)
    e = 200 + 800 * np.exp(-t / tau)
    d, text = run("relax", csv=csv("time (s),modulus (MPa)", t, e), hours=tau / 3600, stress_mpa=1)
    assert d["at_mpa"] == pytest.approx(200 + 800 / math.e, rel=1e-3)
    # creep: 1/J0 = 1000, 1/J∞ = 200, time constant τ·1000/200
    j = 1 / 200 - (1 / 200 - 1 / 1000) * math.exp(-1 / 5)
    assert d["creep_pct"] == pytest.approx(100 * j, rel=1e-3)
    assert d["damping"] == pytest.approx(800 / 2 / math.sqrt(200 * 1000), rel=3e-3)
    w = math.sqrt(200 / 1000) / tau
    assert d["damping_hz"] == pytest.approx(w / 2 / math.pi, rel=0.08)
    assert "badly" not in text


def test_relaxation_refuses_what_rises():
    t = np.logspace(0, 4, 20)
    with pytest.raises(ValueError, match="rises"):
        run("relax", csv=csv("time (s),modulus (MPa)", t, 200 + 100 * np.log10(t)))


def test_stiffness_with_noise_and_few_points():
    rng, found = np.random.default_rng(3), []
    for _ in range(30):
        e = np.concatenate([np.linspace(0, 0.002, 60), np.linspace(0.002, 0.1, 300)[1:]])
        s = np.where(e <= 0.002, 200e3 * e, 400 + (e - 0.002) * 1000)
        d, _ = run("tensile", csv=csv("strain (-),stress (MPa)", e, s + rng.normal(0, 5, len(e))))
        found.append(d["e_mpa"] / 200e3)
    assert np.mean(found) == pytest.approx(1, abs=0.03)
    e = np.arange(0, 0.1, 0.002)
    s = np.where(e <= 0.002, 200e3 * e, 400 + (e - 0.002) * 1000)
    d, text = run("tensile", csv=csv("strain (-),stress (MPa)", e, s))
    assert d["coarse"] and "come out too low" in text


def test_percent_without_a_unit_is_guessed_from_the_stiffness():
    e = np.linspace(0, 1.2, 60)
    d, text = run("tensile", csv=csv("strain,stress (MPa)", e, 700 * e))
    assert d["e_mpa"] == pytest.approx(70e3, rel=1e-3) and "read as percent" in text


def test_strain_rate_column_does_not_make_it_rheology():
    rows = "\n".join(f"{i / 10},{i * 10},0.001" for i in range(8))
    got = read_intent(f"strain (%),stress (MPa),strain rate (1/s)\n{rows}")
    assert got.tool_id == "testlab.tensile"


# ---- found by the security audit


def test_hostile_headings_and_names_are_quick():
    start = time.perf_counter()
    for head in ("strain [" + " " * 150_000 + "x", "strain " + "( " * 70_000, "strain [" * 20_000):
        with pytest.raises(ValueError):
            run("tensile", csv=f"{head},stress\n1,2")
    with pytest.raises(ValueError):
        run("tensile", csv="strain [" + " " * 180 + "x,stress\n1,2")
    names = table.distinct(["<" * (i + 1) for i in range(3000)])
    assert len(set(names)) == 3000
    assert time.perf_counter() - start < 2


def test_melt_spinning_keeps_to_its_time():
    start = time.perf_counter()
    with budget.limit(1), pytest.raises(budget.TooLong):
        run("melt_spin", polymer="tpu", melt_c=420, hole_mm=5, g_min=0.0001, length_m=20,
            air_c=-10.15, cross_m_s=0)  # fmt: skip
    assert time.perf_counter() - start < 3


def test_sheet_holds_no_formulas():
    names = ["=1+1", " @SUM(A1:A9)", '"x', "-a,b"]
    d, _ = run("plan", factors=[{"name": n, "low": 0, "high": 1} for n in names])
    rows = list(csvlib.reader(io.StringIO(d["csv"])))
    assert rows[0][3:7] == ["'=1+1", "'@SUM(A1:A9)", '"x', "'-a,b"]
    assert {len(r) for r in rows} == {8}
    with pytest.raises(ValueError):
        run("plan", factors=[{"name": "<>", "low": 0, "high": 1}])


def test_absolute_zero_is_refused():
    with pytest.raises(ValueError, match="absolute zero"):
        run("ageing", csv="temp (C),time (h),value\n-273.15,0,1\n-273.15,1,0.5\n20,0,1\n20,1,0.4")


def test_a_recognised_table_is_not_sent_to_a_planner():
    head = "specimen,strain (%),stress (MPa)\n"
    for name in ("then cured", "next", "جثم"):
        text = head + "\n".join(f"{name},{i},{10 * i}" for i in range(8))
        assert pasted_table(text).tool_id == "testlab.tensile"


def test_the_core_calculates_a_pasted_table_itself(ctx):
    from tests.test_toolplan import Router, Sink
    from vector.core.orchestrator import ChatCommand
    from vector.core.toolplanner import ToolPlanner

    router = Router([])  # any question to a model fails the test
    ctx.core.toolplanner = ToolPlanner(router, ctx.core.engines)
    rows = "\n".join(f"next then cured,{i / 10},{10 * i}" for i in range(12))
    text = f"analyse this tensile test\nspecimen,strain (%),stress (MPa)\n{rows}"
    out = asyncio.run(ctx.core.handle(ChatCommand(request_id="testlab-1", content=text), Sink()))
    assert not router.requests and "strength 110 MPa" in out.text


def test_a_flat_curve_shows_its_scatter():
    v = (100.61, 98.81, 96.97, 102.64, 106.94, 101.05, 101.29, 103.29)
    d, text = run("relax", csv=csv("time (s),modulus (MPa)", np.logspace(0, 3.5, 8), v))
    assert 0.02 < d["rms"] < 0.04 and "No relaxation can be seen" in text
    with pytest.raises(ValueError, match="more than any test"):
        run("relax", csv=csv("time (s),modulus (MPa)", np.logspace(-200, 20, 8), v))


# ---- found by the second review


def test_a_row_of_units_belongs_to_the_headings():
    x = np.linspace(0, 10, 21)
    rows = "\n".join(f"{a:.3g},{0.8 * a:.4g}" for a in x)
    for units in ("(mm),(kN)", "mm,kN", "[mm],[kN]"):
        d, _ = run("tensile", csv=f"Extension,Load\n{units}\n{rows}", area_mm2=40, length_mm=50)
        assert d["strength_mpa"] == pytest.approx(200) and d["break_pct"] == pytest.approx(20)
    t = table.read("strain,stress\n(%),(GPa)\n0,0\n1,2", [table.STRAIN, table.SIGMA])
    assert t.numbers["stress"] == [0, 2000] and not t.skipped
    with pytest.raises(ValueError, match="furlong"):
        table.read("strain,stress\n(furlong),(MPa)\n0,0\n1,2", [table.STRAIN, table.SIGMA])
    # a first row that only lacks a value is no row of units
    t = table.read("strain (%),stress (MPa)\n0,-\n1,2\n2,4", [table.STRAIN, table.SIGMA])
    assert t.numbers["stress"] == [2, 4] and t.skipped == 1
    got = pasted_table("Tensile strain,Tensile stress\n(%),(MPa)\n" + rows)
    assert got.tool_id == "testlab.tensile"


def test_commas_that_may_be_thousands():
    rows = "\n".join(f"{i}\t{100 * i:,}" for i in range(21))
    d, _ = run("tensile", csv="strain (%)\tstress (MPa)\n" + rows)
    assert d["strength_mpa"] == 2000 and d["break_pct"] == pytest.approx(20)
    rows = "\n".join(["a\t950", "a\t1,020", "a\t1,050", "b\t1,300", "b\t1,250", "b\t1,280"])
    d, _ = run("compare", csv="group\tstrength\n" + rows)
    assert d["groups"][0]["mean"] == pytest.approx(1006.67, rel=1e-4)
    with pytest.raises(ValueError, match="thousands"):
        table.read("strain;stress\n1;0\n2;1,250\n3;2,500", [table.STRAIN, table.SIGMA])
    with pytest.raises(ValueError, match="thousands"):
        run("compare", csv="group;strength\na;1,250\na;1,260\nb;1,350\nb;1,360")


@pytest.mark.parametrize(
    ("f", "peak"),
    [
        (lambda t: 620 + 980 * np.exp(-((t / 900) ** 0.32)), 0.191),
        (lambda t: 50 + 2000 / (1 + (t / 100) ** 0.4), 0.477),
    ],
)
@pytest.mark.parametrize("noise", [0, 0.005, 0.02])
def test_broad_relaxation(f, peak, noise):
    t = np.logspace(-1, 5, 49)
    e = f(t) * (1 + noise * np.random.default_rng(1).normal(size=49))
    d, _ = run("relax", csv=csv("time (s),modulus (MPa)", t, e))
    assert d["damping"] == pytest.approx(peak, rel=0.05 + 6 * noise)
    assert d["rms"] < 0.01 + 1.2 * noise


def test_relaxation_never_goes_round_in_circles():
    rng = np.random.default_rng(4)
    for _ in range(60):
        t = np.logspace(-3, rng.uniform(1, 6), 60)
        e = rng.uniform(1, 100) + sum(
            rng.uniform(10, 900) * np.exp(-t / 10 ** rng.uniform(-3, 6)) for _ in range(4)
        )
        assert relax.fit(t, e)["rms"] < 0.02


def _fraction(blocks, seed, effect):
    names = ["temperature", "speed", "layer", "fan", "fill"]
    five = [{"name": n, "low": 0, "high": 1} for n in names]
    d, text = run("plan", factors=five, design="fraction", repeats=1, blocks=blocks, seed=seed)
    assert "only when it is large" in text
    head, *rows = d["csv"].splitlines()
    rng = np.random.default_rng(seed)
    out = [head]
    for line, run_ in zip(rows, d["sheet"], strict=True):
        z = [2 * v - 1 for v in run_["values"]]
        y = 50 + 2 * z[0] + effect / 2 * z[3] * z[4] + rng.normal(0, 0.3)
        out.append(f"{line}{y:.3f}")
    return run("effects", csv="\n".join(out))


@pytest.mark.parametrize("blocks", [1, 2])
@pytest.mark.parametrize("seed", [1, 2, 3, 4])
def test_a_plan_without_repeats_finds_its_large_pair(blocks, seed):
    d, text = _fraction(blocks, seed, 10)
    first = d["rows"][0]
    assert first["name"] == "fan × fill" and first["effect"] == pytest.approx(10, abs=0.7)
    second = next(q for q in d["rows"] if q["name"] == "temperature")
    assert second["effect"] == pytest.approx(4, abs=0.8) and second["p"] < 0.001
    assert "Too few runs to test every pair" in text and d["s"] < 0.8
    d, text = _fraction(blocks, seed, 0)
    assert "No effect" not in text and d["searched"]


@pytest.mark.parametrize("noise", [0.005, 0.01])
def test_a_noisy_rubber_stays_a_rubber(noise):
    e = np.linspace(0, 3, 300)
    s = 2 * (1 + e - 1 / (1 + e) ** 2)
    for seed in range(8):
        n = np.random.default_rng(seed).normal(0, noise * s.max(), 300)
        assert run("tensile", csv=csv("strain (-),stress (MPa)", e, s + n))[0]["kind"] == "rubber"


@pytest.mark.parametrize(
    ("col", "head", "want"),
    [
        (table.STRAIN, "Tensile strain (Extension) (mm/mm)", 1), (table.SIGMA, "Stress (true) (MPa)", 1),
        (table.SIGMA, "stress (N / mm²)", 1), (table.STRAIN, "strain (mm / mm)", 1),
        (table.LOAD, "Load (lbs)", 4.44822), (table.LOAD, "Load (daN)", 10), (table.LOAD, "Force (MN)", 1e6),
        (table.LOAD, "Force (mN)", 1e-3), (table.LOAD, "Load cell", 1), (table.LOAD, "Force F", 1),
        (table.SIGMA, "peel stress", 1), (table.SIGMA, "stress ch1", 1), (table.TRAVEL, "Displacement x", 1),
        (table.TEMP, "Temperature T", 1), (table.TEMP, "temp degC", 1), (table.TEMP, "temp (deg C)", 1),
        (table.TEMP, "temp [ºC]", 1), (table.TIME, "Time t", 3600), (table.TIME, "t (min)", 60),
        (table.STRAIN, "ε (%)", 0.01), (table.RATE, "rate (sec-1)", 1), (table.VISCOSITY, "eta (Pa*s)", 1),
        (table.VISCOSITY, "viscosity (Pa-s)", 1), (table.VISCOSITY, "viscosity (mPa s)", 1e-3),
        (table.VISCOSITY, "viscosity (cPs)", 1e-3), (table.VISCOSITY, "viscosity (mPa.s)", 1e-3),
    ],
)  # fmt: skip
def test_ordinary_headings_are_read(col, head, want):
    t = table.read(f"{head};note\n1;a\n1;b", [col])
    assert t.numbers[col.key][0] == pytest.approx(want)


def test_time_and_temperature_by_letter():
    t = table.read("t (h),T (°C),value\n1,80,3\n2,80,2", [table.TEMP, table.TIME, table.PROPERTY])
    assert t.numbers["temp"] == [80, 80] and t.numbers["time"] == [3600, 7200]


def test_top_names_only_what_matters():
    rng, rows = np.random.default_rng(6), ["a,b,y"]
    for a in (-1, 0, 1):
        rows += [
            f"{a},{b},{50 - 9 * a * a + rng.normal(0, 0.3):.3f}" for b in (-1, 0, 1) for _ in "xy"
        ]
    _, text = run("effects", csv="\n".join(rows))
    assert "Highest by this model: a " in text and ", b " not in text


# ---- small points of the third review


def test_slips_and_machine_exports_are_read():
    e = np.linspace(0, 5, 26)
    rows = "\n".join(f"{x:.3g},{10 * x:.4g}" for x in e)
    d, text = run("tensile", csv="strain (%),stress (mPa)\n" + rows)
    assert d["strength_mpa"] == pytest.approx(50) and "mPa read as MPa" in text
    above = "Specimen;PA6 no 4\nWidth;10\nOperator;-\n"
    machine = above + "strain;stress\n(%);(MPa)\n" + rows.replace(",", ";")
    assert run("tensile", csv=machine)[0]["strength_mpa"] == pytest.approx(50)
    t = table.read("viscosity (MPa·s)\tnote\n5\ta\n6\tb", [table.VISCOSITY])
    assert t.numbers["viscosity"][0] == 5e6 and "megapascal" in t.notes[0]


def test_an_oven_that_drifts_is_one_temperature():
    rng = np.random.default_rng(2)
    rows = [
        f"{level + rng.normal(0, 0.05):.2f},{h},{300 * math.exp(-h * k):.1f}"
        for level, k in ((100, 1e-3), (120, 4e-3))
        for h in (0, 200, 500, 900)
    ]
    d, _ = run("ageing", csv="temp (°C),time (h),elongation at break (%)\n" + "\n".join(rows))
    assert d["levels"] == pytest.approx([100, 120], abs=0.2)


def test_exact_data_has_no_phantom_effects():
    rows = [f"{a},{b},{10 + 3 * a}" for a in (-1, 1) for b in (-1, 1) for _ in "xy"]
    _, text = run("effects", csv="a,b,y\n" + "\n".join(rows))
    assert "a +6" in text and "b +" not in text and "b -" not in text


def test_scatter_is_not_called_damping():
    t = np.logspace(0, 4, 40)
    e = 1000 * (1 + 0.01 * np.random.default_rng(3).normal(size=40))
    _, text = run("relax", csv=csv("time (s),modulus (MPa)", t, e))
    assert "relaxation" in text and ("Hardly" in text or "No relaxation" in text)
