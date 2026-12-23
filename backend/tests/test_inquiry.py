"""Virtual experiments and recorded investigations (Directive #8)."""

from __future__ import annotations

import math

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("scipy")

from vector.inquiry import formula, study  # noqa: E402
from vector.inquiry.study import Factor, Output  # noqa: E402


def drive(gen, fn, runs=None):
    """Runs a study on a Python function that returns a list, or raises ValueError."""
    got = None
    while True:
        try:
            batch = gen.send(got)
        except StopIteration as stop:
            return stop.value
        got = []
        for x in batch:
            if runs is not None:
                runs.append(x)
            try:
                got.append(list(fn(*x)))
            except ValueError:
                got.append(None)


# ---- equations


def test_equations_in_any_order():
    m = formula.Model("F = k * x [N]\nk = 200 # spring\nx = 0.05\nE = k*x^2/2")
    assert m.given() == {"k": 200, "x": 0.05} and m.units == {"F": "N"}
    assert m.run({})["values"] == pytest.approx({"F": 10, "k": 200, "x": 0.05, "E": 0.25})
    assert m.run({"x": 0.1})["values"]["E"] == pytest.approx(1)


def test_damped_oscillator_against_its_closed_form():
    m = formula.Model("m = 2; c = 0.8; k = 50\ndx/dt = v\nv' = -(c*v + k*x)/m\nx(0)=0.1\nv(0)=0\n"
                      "E = m*v^2/2 + k*x^2/2")  # fmt: skip
    r = m.run({}, end=5)
    d, w0 = 0.8 / 4, math.sqrt(25)
    w = math.sqrt(w0**2 - d**2)
    t = np.array(r["line"]["t"])
    want = 0.1 * np.exp(-d * t) * (np.cos(w * t) + d / w * np.sin(w * t))
    assert np.array(r["line"]["x"]) == pytest.approx(want, abs=1e-7)
    assert r["line"]["E"][0] == pytest.approx(0.25) and "E" in r["final"]


@pytest.mark.parametrize(
    "text",
    [
        "a = __import__('os')", "a = (1).real", "a = b", "a = b\nb = a", "a = [1][0]", "a = 'x'",
        "a = lambda: 1", "a = f(1)", "a = sqrt(1, 2)", "sin = 3", "a = 1\na = 2", "x' = 1", "a",
        "x(0) = 1\na = 1", "a = True", "a = 1 if 1 else (yield)", "t = 3", "a = " + "(" * 200,
        "a = " + "-" * 90 + "1", "", "a = 1 < 2 < 3", "a.b = 1",
    ],
)  # fmt: skip
def test_equations_refuse_what_is_no_arithmetic(text):
    with pytest.raises(formula.FormulaError):
        formula.Model(text)


@pytest.mark.parametrize("text", ["a = 1/0", "a = 9^9^9^9", "a = log(0)", "a = sqrt(0-1)",
                                  "x' = x^2\nx(0) = 1"])  # fmt: skip
def test_equations_say_what_cannot_be_calculated(text):
    with pytest.raises(formula.FormulaError):
        formula.Model(text).run({})


# ---- experiments


def test_sweep_finds_powers_and_puts_points_where_it_bends():
    r = drive(study.sweep(Factor("x", 1, 10), [Output("y")], 21), lambda x: [3 * x**2.5])
    assert r["facts"][0]["power"] == pytest.approx(2.5) and r["facts"][0]["course"] == "rises"
    r = drive(
        study.sweep(Factor("x", 0, 1), [Output("y")], 40), lambda x: [math.tanh(80 * (x - 0.3))]
    )
    x = np.array(r["x"])
    assert ((x > 0.2) & (x < 0.4)).sum() > 15 and len(x) == 40
    assert r["facts"][0]["power"] is None

    def part(x):
        if x > 0.6:
            raise ValueError
        return [x]

    r = drive(study.sweep(Factor("x", 0, 1), [Output("y")], 15), part)
    assert r["refused"] and min(r["refused"]) > 0.6 and None in r["y"]["y"]


def test_sensitivity_of_ishigami():
    """Ishigami function: shares 0.3139, 0.4424, 0 alone; 0.5576, 0.4424, 0.2437 in all."""
    fs = [Factor(n, -math.pi, math.pi) for n in "abc"]

    def f(a, b, c):
        return [math.sin(a) + 7 * math.sin(b) ** 2 + 0.1 * c**4 * math.sin(a)]

    r = drive(study.sensitivity(fs, [Output("y")], 5 * 1024), f)
    got = {q["factor"]: q for q in r["tables"][0]["rows"]}
    for name, alone, whole in (("a", 0.3139, 0.5576), ("b", 0.4424, 0.4424), ("c", 0, 0.2437)):
        assert got[name]["alone"] == pytest.approx(alone, abs=0.04), name
        assert got[name]["whole"] == pytest.approx(whole, abs=0.04), name
        assert abs(got[name]["whole"] - whole) < 2.5 * got[name]["whole_err"], name


def test_screening_with_few_runs():
    fs = [Factor(n, 0, 1) for n in "abcd"]
    r = drive(
        study.sensitivity(fs, [Output("y")], 60),
        lambda a, b, c, d: [10 * a - 3 * b + 0 * c + a * d],
    )
    assert r["method"] == "morris"
    rows = {q["factor"]: q for q in r["tables"][0]["rows"]}
    assert rows["b"]["signed"] == pytest.approx(-3) and rows["b"]["spread"] == pytest.approx(
        0, abs=1e-9
    )
    assert rows["c"]["effect"] == 0 and r["tables"][0]["rows"][0]["factor"] == "a"


def test_scatter_and_chance_of_a_broken_limit():
    fs = [Factor("a", -1.959964, 1.959964, normal=True), Factor("b", 4.02002, 7.93998, normal=True)]
    r = drive(study.scatter(fs, [Output("y", most=8)], 4000), lambda a, b: [a + b])
    row = r["rows"][0]
    # sum of N(0,1) and N(5.98,1): sd √2, chance above 8
    assert row["sd"] == pytest.approx(math.sqrt(2), rel=0.03)
    want = 0.5 * math.erfc((8 - 5.98) / 2)
    assert row["breaks_low"] < want < row["breaks_high"]
    assert row["breaks"] == pytest.approx(want, rel=0.12)
    assert study.wilson(0, 100)[1] == pytest.approx(0.0370, abs=1e-3)


def test_limits_are_where_they_should_be():
    fs = [Factor("f", 10, 1000, base=100), Factor("d", 0.005, 0.05, base=0.02)]
    r = drive(
        study.limits(fs, [Output("s", most=1.0)], 120), lambda f, d: [4 * f / math.pi / d**2 / 1e6]
    )
    load, wide = r["rows"]
    assert load["up"]["value"] == pytest.approx(math.pi * 0.02**2 * 1e6 / 4, rel=0.005)
    assert load["down"] is None and wide["up"] is None
    assert wide["down"]["value"] == pytest.approx(math.sqrt(4 * 100 / math.pi / 1e6), rel=0.005)
    assert wide["down"]["breaks"] == "s"


def test_best_values():
    """Rosenbrock's valley, and a beam of least mass that keeps its stress and its bend."""
    fs = [Factor("x", -2, 2), Factor("y", -1, 3)]
    r = drive(
        study.best(fs, [Output("f")], 160), lambda x, y: [(1 - x) ** 2 + 100 * (y - x * x) ** 2]
    )
    assert r["outputs"]["f"] < 0.05

    def beam(b, h):  # 1 m cantilever, 1 kN, steel
        return [7850 * b * h, 6 * 1000 / b / h**2 / 1e6, 4 * 1000 / 210e9 / b / h**3 * 1000]

    fs = [Factor("b", 0.01, 0.1), Factor("h", 0.02, 0.2)]
    outs = [Output("kg"), Output("mpa", most=150), Output("mm", most=5)]
    runs: list = []
    r = drive(study.best(fs, outs, 120), beam, runs)
    # b at its least; height from the bend: h³ = 4F/(E b δ)
    h = max((4 * 1000 / 210e9 / 0.01 / 0.005) ** (1 / 3), math.sqrt(6 * 1000 / 0.01 / 150e6))
    assert r["found"] and r["outputs"]["kg"] == pytest.approx(7850 * 0.01 * h, rel=0.01)
    assert r["edge"] == ["b"] and len(runs) == r["runs"] == 120
    assert list(r["setting"].values()) in runs  # really run, not guessed
    none = drive(
        study.best(fs, [Output("kg"), Output("mpa", most=1e-6)], 40), lambda b, h: beam(b, h)[:2]
    )
    assert not none["found"]


def test_reduced_model_and_its_honest_error():
    fs = [Factor("l", 0.5, 2, log=True), Factor("h", 0.01, 0.04, log=True)]
    r = drive(study.reduced(fs, [Output("mm")], 60), lambda x, h: [4e-5 * x**3 / h**3])
    m = r["models"][0]
    assert m["chosen"]["kind"] == "power" and m["chosen"]["share"] < 1e-6
    assert m["chosen"]["coef"][1:] == pytest.approx([3, -3])
    assert study.small(m, fs, [1.3, 0.021]) == pytest.approx(4e-5 * 1.3**3 / 0.021**3, rel=1e-6)
    r = drive(study.reduced([Factor("x", 0, 20)], [Output("y")], 24), lambda x: [math.sin(x)])
    assert min(q["share"] for q in r["models"][0]["others"]) > 0.05  # cannot be described: said


def test_refused_ranges_are_reported():
    def no(*_x):
        raise ValueError

    for kind, k in (("sweep", 1), ("map", 2), ("sensitivity", 2), ("scatter", 2), ("best", 2),
                    ("limits", 2), ("reduced", 2)):  # fmt: skip
        fs = [Factor(f"f{i}", 0, 1) for i in range(k)]
        gen = study.make(kind, fs, [Output("y", most=1)], 40)
        with pytest.raises(ValueError, match=r"refuse|answered"):
            drive(gen, no)
