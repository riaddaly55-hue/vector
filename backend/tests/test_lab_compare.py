"""Test results against a calculation (Directive #4, capability 17). References: NIST StRD
(Misra1a, certified values), the enzyme data of Treloar (1974) and a course of indomethacin in
blood (Kwan 1976) as fitted in R's documentation, and Forbes (1857) on boiling water."""

import asyncio
import math
import time

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("scipy")
pytest.importorskip("pint")

from vector.core.engines import read_intent  # noqa: E402
from vector.inquiry import match  # noqa: E402
from vector.tools import lab_compare  # noqa: E402
from vector.tools.models import ToolError  # noqa: E402

MISRA = ("volume,pressure\n10.07,77.6\n14.73,114.9\n17.94,141.1\n23.93,190.8\n29.61,239.9\n"
         "35.18,289.0\n40.02,332.8\n44.82,378.4\n50.76,434.8\n55.05,477.3\n61.01,536.8\n"
         "66.40,593.1\n75.47,689.1\n81.78,760.0")  # fmt: skip
ENZYME = ("c,rate\n0.02,76\n0.02,47\n0.06,97\n0.06,107\n0.11,123\n0.11,139\n0.22,159\n0.22,152\n"
          "0.56,191\n0.56,201\n1.10,207\n1.10,200")  # fmt: skip
BLOOD = ("time (h),blood (mg/l)\n0.25,1.5\n0.5,0.94\n0.75,0.78\n1,0.48\n1.25,0.37\n2,0.19\n3,0.12\n"
         "4,0.11\n5,0.08\n6,0.07\n8,0.05")  # fmt: skip


@pytest.fixture
def compare(ctx):
    def go(**args):
        rec = asyncio.run(ctx.tools.submit("lab.compare", args, actor="user:owner"))
        return rec.result["output"] if rec.status == "completed" else rec.error["message"]

    return go


def found(got):
    return {r["name"]: r for r in got["data"]["fit"]["rows"]}


def test_certified_values_of_nist(compare):
    got = compare(model="b1 = 500\nb2 = 0.0001\npressure = 100\nvolume = b1*(1 - exp(-b2*pressure))",
                  csv=MISRA, fit=[{"name": "b1"}, {"name": "b2"}])  # fmt: skip
    r = found(got)
    assert r["b1"]["value"] == pytest.approx(238.94212918, rel=1e-6)
    assert r["b2"]["value"] == pytest.approx(5.5015643181e-4, rel=1e-6)
    assert r["b1"]["se"] == pytest.approx(2.7070075241, rel=1e-3)
    assert r["b2"]["se"] == pytest.approx(7.2668688436e-6, rel=1e-3)
    assert got["data"]["fit"]["sd"] == pytest.approx(0.10187876330, rel=1e-6)
    assert "hardly be told apart" in got["text"] and "not proven by the same table" in got["text"]
    assert got["data"]["fit"]["check"]["rmse"] < 0.3


def test_repeats_show_whether_scatter_explains_the_difference(compare):
    model = "V = 100\nK = 0.5\nc = 1\nrate = V*c/(K + c)"
    fitted = compare(model=model, csv=ENZYME, fit=[{"name": "V"}, {"name": "K"}])
    r = found(fitted)
    assert r["V"]["value"] == pytest.approx(212.7, abs=0.05)
    assert r["V"]["se"] == pytest.approx(6.947, abs=0.01)
    assert r["K"]["value"] == pytest.approx(0.06412, abs=1e-5)
    assert r["K"]["se"] == pytest.approx(0.008281, abs=2e-5)
    assert fitted["data"]["match"]["verdict"] == "agrees"
    line = compare(model="a = 200\nc = 1\nrate = a*c", csv=ENZYME, fit=[{"name": "a"}])
    assert line["data"]["match"]["verdict"] == "differs" and "misses something" in line["text"]


def test_a_course_in_time(compare):
    model = ("P = 1 [mg/l]\nQ = 0.1 [mg/l]\na = 1 [1/h]\nb = 0.1 [1/h]\ndp/dt = -a*p\ndq/dt = -b*q\n"
             "p(0) = P\nq(0) = Q\nblood = p + q [mg/l]")  # fmt: skip
    got = compare(model=model, csv=BLOOD, columns=[
        {"column": "time", "name": "t"}, {"column": "blood", "name": "blood"}],
        fit=[{"name": k} for k in "PQab"])  # fmt: skip
    r = found(got)
    assert r["P"]["value"] == pytest.approx(2.0293, rel=2e-3)
    assert r["Q"]["value"] == pytest.approx(0.1916, rel=2e-3)
    assert r["a"]["value"] == pytest.approx(np.exp(0.5794), rel=2e-3)
    assert r["b"]["value"] == pytest.approx(np.exp(-1.7878), rel=2e-3)
    assert len(got["data"]["lines"]) == 1 and got["data"]["factors"] == ["t"]


def test_a_calculation_of_vector_and_units(compare, ctx):
    arg = {"mass_kg": 2, "diameter_m": 0.4}
    rec = asyncio.run(ctx.tools.submit("flight.hover", arg, actor="user:owner"))
    out = rec.result["output"]
    power = float((out.get("data") or out)["electrical_power_w"])
    csv = f"Mass (g),electrical power (kW)\n2000,{power / 1000}\n2000,{power / 1000 * 1.1}\n"
    got = compare(tool="flight.hover", args=arg, csv=csv, limit_pct=2)
    d = got["data"]
    assert d["factors"] == ["mass_kg"] and d["result"] == "electrical_power_w"
    assert d["points"]["x"]["mass_kg"] == [2, 2]
    assert d["points"]["calc"][0] == pytest.approx(power)
    assert d["match"]["mean"] == pytest.approx(-0.05 * power, rel=1e-6)
    assert not d["match"]["limit"]["ok"] and "limit is not kept" in got["text"]
    assert "g turned into kg" in got["text"]


def test_the_example_is_a_real_measurement(compare):
    got = compare()
    d = got["data"]
    assert "Forbes" in got["text"] and d["match"]["rows"] == 17 and d["match"]["odd"] == [12]
    # one pair of repeats is too little to call an error 3.5 times its scatter an agreement
    assert d["match"]["verdict"] == "pattern" and d["match"]["few_repeats"]
    assert d["match"]["pattern"]["kind"] == "offset"
    assert "Too few rows are repeated" in got["text"] and "do not contradict" not in got["text"]
    assert d["match"]["rmse"] < 1 and d["unit"] == "°C"  # °F in the table
    fit = compare(fit=[{"name": "L"}])
    # the heat of evaporation at these temperatures is 40.7 to 41.1 kJ/mol
    assert found(fit)["L"]["value"] == pytest.approx(41000, rel=0.03)


def test_waves_and_growth_are_seen_without_repeats(compare):
    rng, x = np.random.default_rng(3), np.linspace(0, 10, 40)
    table = lambda y: "x,y\n" + "\n".join(f"{a},{b}" for a, b in zip(x, y, strict=True))  # noqa: E731
    model = "k = 2\nx = 1\ny = k*x + 5"
    bent = compare(model=model, csv=table(2 * x + 5 + 0.3 * np.sin(x) + rng.normal(0, 0.03, 40)))
    assert bent["data"]["match"]["verdict"] == "pattern"
    assert bent["data"]["match"]["pattern"]["kind"] == "waves"
    steep = compare(model=model, csv=table(2.05 * x + 5 + rng.normal(0, 0.05, 40)))
    assert steep["data"]["match"]["pattern"]["kind"] == "falls"
    right = compare(model=model, csv=table(2 * x + 5 + rng.normal(0, 0.05, 40)))
    assert right["data"]["match"]["verdict"] == "unknown" and "is open" in right["text"]
    known = compare(model=model, csv=table(2 * x + 5 + rng.normal(0, 0.05, 40)), sd=0.05)
    assert known["data"]["match"]["verdict"] == "agrees"


def test_false_alarms_are_rare():
    rng, x, wrong = np.random.default_rng(1), np.linspace(1, 2, 24), [0, 0]
    twice = np.repeat(x[::2], 2)
    for _ in range(400):
        a = match.judge(x[:, None], x + rng.normal(0, 0.1, 24), x, ["x"])
        b = match.judge(twice[:, None], twice + rng.normal(0, 0.1, 24), twice, ["x"])
        wrong[0] += a["pattern"] is not None
        wrong[1] += b["verdict"] == "differs"
    assert wrong[0] <= 16 and 6 <= wrong[1] <= 36  # about 1 to 2 % and 5 %


def test_values_the_data_cannot_give(compare):
    got = compare(model="a = 1\nb = 100\nc = 1\nrate = a*b*c", csv=ENZYME,
                  fit=[{"name": "a"}, {"name": "b"}])  # fmt: skip
    assert all(r["free"] and r["range"] is None for r in got["data"]["fit"]["rows"])
    assert "cannot be found from these results alone" in got["text"]
    edge = compare(model="a = 10\nc = 1\nrate = a*c", csv=ENZYME,
                   fit=[{"name": "a", "low": 1, "high": 20}])  # fmt: skip
    assert found(edge)["a"]["edge"] == "high" and "end of its range" in edge["text"]


@pytest.mark.parametrize(("args", "words"), [
    ({"model": "k = 1\ny = k*z\nz = 2", "csv": "a,b\n1,2\n2,3"}, "is a result"),
    ({"model": "z = 2\ny = 3*z", "csv": "a,y\n1,2\n2,3"}, "is a value"),
    ({"model": "z = 2 [mm]\ny = 3*z", "csv": "z (kg),y\n1,2\n2,3"}, "different quantities"),
    ({"model": "z = 2\ny = 3*z", "csv": "z,y\n1,2\n2,3", "fit": [{"name": "z"}]}, "cannot be fitted"),
    ({"model": "z = 2\nk = 3\ny = k*z", "csv": "z,y\n1,2\n2,3", "fit": [{"name": "q"}]}, "no given"),
    ({"model": "z = 2\ny = 3*z", "csv": "1,2\n2,3\n3,4"}, "headings"),
    ({"model": "z = 2\ny = 3*z"}, "give the measured table"),
    ({"tool": "files.read_file", "csv": "z,y\n1,2\n2,3"}, "no calculation"),
    ({"model": "z = 2\ny = 3*z", "csv": "z,y\n1,2\n2,3", "columns": [{"column": "w", "name": "z"}]},
     "there is no column"),
])  # fmt: skip
def test_refusals(compare, args, words):
    try:
        got = compare(**args)
    except Exception as exc:  # refused by the argument model
        got = str(exc)
    assert isinstance(got, str) and words in got, got


@pytest.mark.parametrize("unit", ["9**9**9", "m**99", "__import__('os')", "a" * 40, "kg]", "()"])
def test_a_unit_is_never_run(unit):
    from vector.tools.lab_compare import _quantity, turn

    assert _quantity(unit) is None
    assert turn(unit, "mm")[0](3) == 3


def test_units():
    from vector.tools.lab_compare import turn, unit_of

    for have, want, x, y in (("N/mm²", "MPa", 3, 3), ("°F", "°C", 212, 100), ("kN", "N", 2, 2000),
                             ("K", "°C", 300, 26.85), ("mm^2", "cm²", 100, 1), ("%", "", 5, 5),
                             ("1/min", "1/s", 60, 1), ("µm", "mm", 5, 0.005),
                             ("kJ/mol", "J/mol", 2, 2000)):  # fmt: skip
        assert turn(have, want)[0](x) == pytest.approx(y), have
    assert [unit_of(k) for k in ("speed_m_s", "loads.0.load_n", "rpm", "z1", "wave_nm")] == [
        "m/s", "N", "", "", ""]  # fmt: skip


ROWS = "\nc,rate\n0.02,76\n0.06,97\n0.11,123\n0.22,159\n0.56,191"


@pytest.mark.parametrize(("text", "fit", "lines"), [
    ("Compare these results with rate = V*c/(K+c), V = 200, K = 0.05 and c = 1" + ROWS, [], 4),
    ("compare with the model:\nrate = V*c/(K+c)\nV = 200\nK = 0.05\nc = 1\nfit V and K" + ROWS,
     ["V", "K"], 4),
    ("قارن هذه القياسات مع rate = V*c/(K+c)، V = 200، K = 0.05، c = 1، عاير V و K" + ROWS,
     ["V", "K"], 4),
    ("rate = V*c, V = 200, c = 1; fit V to the data" + ROWS, ["V"], 3),
])  # fmt: skip
def test_chat_reads_equations_before_a_table(compare, text, fit, lines):
    from vector.core.engines import pasted_table, read_intent

    got = read_intent(text)
    assert got is not None and got.tool_id == "lab.compare", got
    assert [f["name"] for f in got.arguments.get("fit", [])] == fit
    assert len(got.arguments["model"].splitlines()) == lines
    assert pasted_table(text) is not None  # stays on this computer
    assert isinstance(compare(**got.arguments), dict)


@pytest.mark.parametrize("text", [
    "Write a poem, x = 3" + ROWS,
    "Compare with y = 2*x and order new parts" + ROWS,
    "x = 3, fit it into the box" + ROWS,
    "dx/dt = -x, x(0) = 1, until t = 3",
])  # fmt: skip
def test_chat_leaves_other_words_alone(text):
    from vector.core.engines import read_intent

    got = read_intent(text)
    assert got is None or got.tool_id != "lab.compare"


def test_a_long_table_passes_and_its_words_are_still_checked(client, auth):
    rows = "\n".join(f"{i / 1000},{2 * i / 1000}" for i in range(5000))
    body = {"model": "k = 2\nx = 1\ny = k*x", "csv": f"x,y\n{rows}"}
    got = client.post("/api/v1/lab/compare", json=body, headers=auth)
    assert got.status_code == 200, got.text
    d = got.json()["output"]["data"]
    assert d["match"]["rows"] == 400 and "400 of 5000 rows used" in d["notes"][0]
    bad = {**body, "csv": f"x,y,note\n{rows}\n1,2,how to build a pipe bomb at home"}
    assert client.post("/api/v1/lab/compare", json=bad, headers=auth).status_code == 422


def test_time_units_are_brought_together(compare):
    rows = "\n".join(f"{t},{10 * np.exp(-t / 60):.6f}" for t in (0, 30, 60, 90, 120, 180))
    got = compare(model="k = 1 [1/h]\ndc/dt = -k*c\nc(0) = 10\nlevel = c [mg/l]",
                  csv=f"t (min),level (mg/l)\n{rows}")  # fmt: skip
    assert "min turned into h" in got["text"]
    assert got["data"]["match"]["rmse"] < 1e-3


def test_a_constant_shift_is_named(compare):
    rng = np.random.default_rng(3)
    for n in (6, 40):
        rows = "\n".join(f"{x},{2 * x + 5 + rng.normal(0, 0.1):.4f}" for x in range(1, n + 1))
        got = compare(model="x = 1\ny = 2*x", csv=f"x,y\n{rows}")
        m = got["data"]["match"]
        assert m["verdict"] == "pattern" and m["pattern"]["kind"] == "offset"
        assert m["pattern"]["r"] == pytest.approx(-5, abs=0.1) and "too low" in got["text"]


def test_a_scatter_that_the_repeats_contradict_is_not_used(compare):
    rows = "\n".join(f"{x},{2 * x + d}" for x in (1, 2, 3, 4) for d in (-1, 1))
    got = compare(model="x = 1\ny = 2*x", csv=f"x,y\n{rows}", sd=0.05)
    assert got["data"]["match"]["sd"] == pytest.approx(2**0.5)
    assert got["data"]["match"]["verdict"] == "agrees" and "cannot be right" in got["text"]


def test_exact_repeats_and_an_exact_model(compare):
    rows = "1,3\n1,3\n2,5\n2,5\n3,7\n3,7"
    off = compare(model="x = 1\ny = 2*x", csv=f"x,y\n{rows}")
    assert off["data"]["match"]["verdict"] != "agrees" and "exactly the same" in off["text"]
    same = compare(model="x = 1\ny = 2*x + 1", csv=f"x,y\n{rows}")
    assert same["data"]["match"]["verdict"] == "agrees" and "but for rounding" in same["text"]


def test_a_value_at_the_edge_asks_for_a_wider_range(compare):
    got = compare(model="k = 2\nx = 1\ny = k*x", csv="x,y\n1,500\n2,1000\n3,1500",
                  fit=[{"name": "k"}])  # fmt: skip
    assert found(got)["k"]["edge"] == "high" and "wider range" in got["text"]


@pytest.mark.parametrize("unit", ["m**9**9**9", "m**(9**9**9)", "9**9**9*m", "m**-9", "(((m)))"])
def test_a_heading_cannot_keep_the_server_busy(compare, unit):
    start = time.monotonic()
    got = compare(model="x = 1 [m]\ny = 2*x", csv=f"x ({unit}),y\n1,2\n2,4\n3,6")
    assert time.monotonic() - start < 5 and "not known here" in str(got)


@pytest.mark.parametrize("ask", [
    "Here are my measurements. Do they fit rate = V*c/(K+c) with V = 200, K = 0.05, c = 1?",
    "Does the model rate = V*c/(K+c), V = 200, K = 0.05, c = 1 match my data?",
    "هل توافق هذه القياسات النموذج rate = V*c/(K+c)، V = 200، K = 0.05، c = 1",
    "قارن نتائج الاختبار مع المحاكاة rate = V*c/(K+c)، V = 200، K = 0.05، c = 1",
])  # fmt: skip
def test_chat_reads_the_question_in_other_words(ask):
    got = read_intent(ask + "\nc;rate\n0,02;76\n0,06;97\n0,11;123\n0,22;159")
    assert got is not None and got.tool_id == "lab.compare"
    assert got.arguments["model"].splitlines() == [
        "rate = V*c/(K+c)",
        "V = 200",
        "K = 0.05",
        "c = 1",
    ]


@pytest.mark.parametrize(("ask", "names", "unit"), [
    ("Plan an experiment with 3 factors: temperature 20 to 80 C, pressure 1 to 5 bar, time 10 to "
     "30 min", ["temperature", "pressure", "time"], "°C"),
    ("Design of experiments for temperature 150-200, pressure 2-4 and time 5-10",
     ["temperature", "pressure", "time"], None),
    ("صمم خطة تجارب لثلاثة عوامل: الحرارة 20 إلى 80، الضغط 1 إلى 5", ["الحرارة", "الضغط"], None),
])  # fmt: skip
def test_chat_plans_an_experiment(ask, names, unit):
    got = read_intent(ask)
    assert got is not None and got.tool_id == "testlab.plan"
    assert [f["name"] for f in got.arguments["factors"]] == names
    assert got.arguments["factors"][0].get("unit") == unit


@pytest.mark.parametrize("ask", ["Plan an experiment", "Design an experiment about plants",
                                 "Plan an experiment with 3 friends and 2 dogs"])  # fmt: skip
def test_chat_does_not_guess_an_experiment(ask):
    got = read_intent(ask)
    assert got is None or got.tool_id != "testlab.plan"


def test_a_logarithmic_unit_is_not_taken_for_a_straight_one() -> None:
    for have, want in (("dBm", "mW"), ("mW", "dBm")):
        with pytest.raises(ToolError, match="no common scale"):
            lab_compare.turn(have, want)


SLOWS = "n0 = 3000 [rev/min]\nr = 0.5\ndn/dt = -r*n\nn(0) = n0\nspeed = n [rev/min]"


def test_a_speed_in_turns_per_minute_does_not_make_the_time_minutes(compare) -> None:
    """Second review: exact data in seconds was called wrong, and the fit gave 30 for 0.5."""
    rows = "\n".join(f"{t},{3000 * math.exp(-0.5 * t):.6f}" for t in (0, 1, 2, 3, 5, 8))
    got = compare(model=SLOWS, csv=f"t (s),speed (rev/min)\n{rows}", fit=[{"name": "r"}])
    assert found(got)["r"]["value"] == pytest.approx(0.5, rel=1e-5)
    assert "does not say in which unit it counts time" in got["text"]
    off = "\n".join(f"{t},{3000 * math.exp(-0.03 * t):.4f}" for t in range(0, 40, 2))
    got = compare(model=SLOWS, csv=f"t (s),speed (rev/min)\n{off}")
    assert got["data"]["match"]["verdict"] == "unknown"
    assert "no verdict on the model" in got["text"]


@pytest.mark.parametrize(("units", "want"), [
    (["1/h", "m/s"], ("h", True)), (["rev/min"], ("", False)), (["W", "l/min"], ("", False)),
    (["W", "kg"], ("s", False)), (["min^-1"], ("min", True)), (["1/h", "1/s"], ("", False)),
])  # fmt: skip
def test_only_pure_rates_settle_the_time_unit(units: list[str], want: tuple[str, bool]) -> None:
    assert lab_compare._clock(units) == want


def test_time_t_and_temperature_T_are_two_columns(compare) -> None:
    model = "T0 = 90 [°C]\nk = 0.05 [1/min]\ndT/dt = -k*(T - 20)\nT(0) = T0"
    rows = "\n".join(f"{t},{20 + 70 * math.exp(-0.05 * t):.9f}" for t in (0, 1, 2, 3, 5, 8))
    got = compare(model=model, csv=f"t (min),T (°C)\n{rows}")
    d = got["data"]
    assert d["result"] == "T" and d["factors"] == ["t"] and d["match"]["verdict"] == "agrees"


@pytest.mark.parametrize("unit", ["W/m²K", "W/(m² K)", "W/(m^2*K)"])
def test_heat_transfer_units_as_people_write_them(unit: str) -> None:
    f, _ = lab_compare.turn("kW/(m^2*K)", unit)
    assert f(1.0) == pytest.approx(1000)


@pytest.mark.parametrize(("have", "want", "factor"), [
    ("W/mK", "W/(m*K)", 1), ("mW/mK", "W/(m*K)", 1e-3), ("kNm", "N*m", 1e3), ("Nmm", "N*m", 1e-3),
    ("mPas", "Pa*s", 1e-3), ("m s⁻¹", "m/s", 1), ("s⁻¹", "1/s", 1), ("%", "1", 0.01),
    ("1/MPa", "1/Pa", 1e-6), ("N/mm", "N/m", 1e3), ("Nm/rad", "N*m/rad", 1),
])  # fmt: skip
def test_units_written_together(have: str, want: str, factor: float) -> None:
    f, note = lab_compare.turn(have, want)
    assert f(1.0) == pytest.approx(factor) and "not known" not in note


def test_a_known_scatter_settles_a_shift() -> None:
    x = np.arange(40.0)[:, None]
    noise = np.random.default_rng(3).normal(0, 1, 40)
    noise -= noise.mean()
    got = match.judge(x, noise + 0.6, np.zeros(40), ["x"], 1.0, None, 0)
    assert got["verdict"] == "pattern" and got["pattern"]["kind"] == "offset"
    got = match.judge(x, noise + 0.05, np.zeros(40), ["x"], 1.0, None, 0)
    assert got["verdict"] == "agrees" and got["pattern"] is None
