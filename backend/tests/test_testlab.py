"""Materials test lab (Directive #6 M7) against closed forms and published values."""

import dataclasses
import math

import pytest

np = pytest.importorskip("numpy")

from vector.core.engines import read_intent  # noqa: E402
from vector.guardian.models import CAPABILITIES, Risk  # noqa: E402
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
    assert any("percent" in n for n in t.notes) and any("1 rows" in n for n in t.notes)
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
    assert area * 1180 * 1000 / 60 == pytest.approx(1.5 / 60000, rel=0.01)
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
    assert "does not hold" in run("lap", load_n=50_000)[1]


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
