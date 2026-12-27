"""Virtual experiments and recorded investigations (Directive #8)."""

from __future__ import annotations

import math

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("scipy")

from vector.inquiry import formula, study  # noqa: E402
from vector.inquiry.study import Factor, Output  # noqa: E402
from vector.kernel import budget  # noqa: E402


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


def _run(text, end, **k):
    from vector.inquiry.formula import Model

    return Model(text.replace(";", "\n")).run({}, end, **k)


def test_short_pulses_are_not_passed_over():
    """Review of Directive #8, B1: a solver that chooses its steps missed them all."""
    r = _run("F=100; dv/dt=F*step(t-5)*step(5.01-t); v(0)=0", 10)
    assert r["final"]["v"] == pytest.approx(1, rel=1e-9)
    for width in (0.01, 0.1, 1):
        r = _run(f"dx/dt=(1 if t>7.3 else 0)*(1 if t<7.3+{width} else 0); x(0)=0", 20)
        assert r["final"]["x"] == pytest.approx(width, rel=1e-9)
    # a dose each day: sum of the fading doses
    r = _run("dose = 50 if t%24 < 0.5 else 0; dC/dt = dose - 0.1*C; C(0) = 0", 240)
    left = sum(500 * (math.exp(-0.1 * (24 * k - 0.5)) - math.exp(-2.4 * k)) for k in range(1, 11))
    assert r["final"]["C"] == pytest.approx(left, rel=1e-7)
    assert r["most"]["C"] == pytest.approx(26.818178, rel=1e-6)
    # a narrow bell curve
    r = _run("dx/dt=exp(-((t-50)/0.05)^2); x(0)=0", 100)
    assert r["final"]["x"] == pytest.approx(0.05 * math.sqrt(math.pi), rel=1e-6)
    # pulse width control of a coil, 1000 per second: closed form of one period repeated
    i, q = 0.0, 1 / 0.25 / 1000
    for _ in range(1000):
        i = (6 + (i - 6) * math.exp(-0.3 * q)) * math.exp(-0.7 * q)
    r = _run("u=12 if (t*1000)%1<0.3 else 0; di/dt=(u-2*i)/0.5; i(0)=0", 1)
    assert r["final"]["i"] == pytest.approx(i, rel=1e-6)


def test_peaks_between_the_points_are_found():
    z, w = 0.02, 857.9
    wd = w * math.sqrt(1 - z * z)
    at = math.acos(z) / wd
    r = _run(f"z={z}; w={w}; dx/dt=v; dv/dt=-2*z*w*v-w^2*x; x(0)=0; v(0)=1", 10)
    assert r["most"]["x"] == pytest.approx(math.exp(-z * w * at) * math.sin(wd * at) / wd, rel=1e-6)
    assert _run("v=sin(2*pi*50*t); dx/dt=1; x(0)=0", 5.98)["most"]["v"] == pytest.approx(1)
    r = _run("mu=1000; dx/dt=v; dv/dt=mu*(1-x^2)*v-x; x(0)=2; v(0)=0", 2000)
    assert r["most"]["v"] == pytest.approx(1333.56, rel=1e-4)  # Radau, 1e-10
    assert max(r["line"]["v"]) == pytest.approx(1333.56, rel=1e-3)  # and it is in the graph


def test_very_small_quantities():
    r = _run("dx/dt=-2*x; x(0)=1e-11", 1)
    assert r["final"]["x"] == pytest.approx(1e-11 * math.exp(-2), rel=1e-7)
    r = _run("C=1e-12; Z=1000; dq/dt=(1-q/C)/Z; q(0)=0", 5e-9)
    assert r["final"]["q"] == pytest.approx(1e-12 * (1 - math.exp(-5)), rel=1e-7)
    r = _run("dx/dt=x*(1-x); x(0)=1e-14", 35)
    assert r["final"]["x"] == pytest.approx(1 / (1 + (1e14 - 1) * math.exp(-35)), rel=1e-6)


def test_jumps_that_depend_on_the_course():
    from vector.inquiry.formula import FormulaError

    # constant force towards the middle: period 4·sqrt(2)
    r = _run("dx/dt=v; dv/dt=-sign(x); x(0)=1; v(0)=0", 4 * math.sqrt(2))
    assert r["final"]["x"] == pytest.approx(1, abs=1e-8) and r["jumps"] == 2
    r = _run("dx/dt=1; dz/dt=x%0.3; x(0)=0; z(0)=0", 1)
    assert r["final"]["z"] == pytest.approx(0.14, abs=1e-7)
    # a switch without a band flips for ever
    with pytest.raises(FormulaError, match="no band between on and off"):
        _run("heat=1 if T<20 else 0; dT/dt=heat*5-0.1*(T-10); T(0)=15", 20)
    with pytest.raises(FormulaError, match="beyond t = 2"):
        _run("dx/dt=1/(t-2); x(0)=0", 5)
    with pytest.raises(FormulaError, match="switches more than"):
        _run("dx/dt=1 if (t*1e6)%1<0.5 else 0; x(0)=0", 10)


def test_start_values_may_use_each_other():
    assert _run("dR/dt=-R; R(0)=3; dx/dt=0; x(0)=2*R", 1)["final"]["x"] == 6


def test_narrow_break_is_found_in_a_wide_range():
    def gain(w):
        return [1 / math.sqrt((1 - (w / 10) ** 2) ** 2 + (2 * 0.005 * w / 10) ** 2)]

    r = drive(study.limits([Factor("w", 1, 40, base=2)], [Output("A", most=20)], 200),
              gain)  # fmt: skip
    # (1 − r²)² + (0.01 r)² = 1/400
    q = 1 - 0.5 * 0.01**2 - math.sqrt((1 - 0.5 * 0.01**2) ** 2 - 1 + 1 / 400)
    assert r["rows"][0]["up"]["value"] == pytest.approx(10 * math.sqrt(q), rel=1e-5)


def test_best_value_of_hard_functions():
    r = drive(study.best([Factor("x", -2, 2), Factor("y", -2, 2)],
                         [Output("f"), Output("g", most=1)], 3000),
              lambda x, y: [(1 - x) ** 2 + 100 * (y - x * x) ** 2, x + y])  # fmt: skip
    assert r["outputs"]["f"] == pytest.approx(0.145607, rel=1e-4)
    assert r["setting"]["x"] == pytest.approx(0.6188, abs=1e-3)
    r = drive(study.best([Factor("x", -4, 5), Factor("y", -4, 5)], [Output("f")], 3000),
              lambda x, y: [20 + x * x + y * y - 10 * (math.cos(2 * math.pi * x)
                            + math.cos(2 * math.pi * y))])  # fmt: skip
    assert r["outputs"]["f"] < 1e-5


def test_chat_reads_the_time_and_the_prime_notation():
    from vector.core.engines import _lab

    got = _lab("simulate x' = -0.5*x, x(0) = 10 for 5e-6 s")
    assert got.arguments == {"model": "x' = -0.5*x\nx(0) = 10", "end": 5e-6}
    assert formula.Model(got.arguments["model"]).run({}, 1)["final"]["x"] == pytest.approx(
        10 * math.exp(-0.5)
    )
    got = _lab("dT/dt = -0.1*(T-20), T(0)=90 for 5 minutes")
    # rates per minute or per second? The tool calculates both, nothing is assumed
    assert got.arguments["end"] == 5 and got.arguments["unit"] == "min"
    # the gravity of the constants is in seconds, so there is no doubt
    got = _lab("dv/dt = -g0, v(0)=100, for 1 minute")
    assert got.arguments["end"] == 60 and "unit" not in got.arguments
    assert _lab("x' = -x until 5") is None  # no start value: nothing is guessed


BELL = 0.02 * math.sqrt(math.pi)  # area under exp(-((x-5)/0.02)^2)


def _grown(k, a, t0, t1, end):
    """dx/dt = k·x with a seed a between t0 and t1."""
    return a / k * (math.exp(k * (t1 - t0)) - 1) * math.exp(k * (end - t1))


@pytest.mark.parametrize(
    ("text", "end", "name", "right"),
    [
        # a short event that depends on a state, not on the clock
        ("dx/dt=1; dy/dt=exp(-((x-5)/0.02)^2)-0.1*y; x(0)=0; y(0)=0", 10, "y",
         BELL * math.exp(-0.5 + 0.01 * 0.02**2 / 4)),
        # on and off within one step of the solver
        ("dh/dt=v; dv/dt=-10; dc/dt=1 if h>4.9999 else 0; h(0)=0; v(0)=10; c(0)=0", 2, "c",
         2 * math.sqrt(2 * 1e-4 / 10)),
        ("dx/dt=1; dy/dt=1000 if abs(x-5)<0.0005 else 0; x(0)=0; y(0)=0", 10, "y", 1),
        ("dp/dt=w; dw/dt=-p; dc/dt=1 if abs(p)<0.003 else 0; p(0)=1; w(0)=0; c(0)=0", 20, "c",
         12 * math.asin(0.003)),
        # a small seed that arrives late and grows
        ("dx/dt=2*x+(1e-9 if (t>1)*(t<1.1) else 0); x(0)=0", 15, "x", _grown(2, 1e-9, 1, 1.1, 15)),
        ("dx/dt=3*x+(1e-13 if (t>1)*(t<2) else 0); x(0)=0", 12, "x", _grown(3, 1e-13, 1, 2, 12)),
        # exactly on the border the comparison is taken as it is written
        ("dT/dt=0; dq/dt=1 if T>20 else 0; T(0)=20; q(0)=0", 10, "q", 0),
        ("dT/dt=0; dq/dt=1 if T>=20 else 0; T(0)=20; q(0)=0", 10, "q", 10),
        ("dp/dt=0; dx/dt=1 if p<=0.5 else 0; p(0)=0.5; x(0)=0", 10, "x", 10),
        ("dp/dt=0; dx/dt=1 if p<0.5 else 0; p(0)=0.5; x(0)=0", 10, "x", 0),
        ("dx/dt=1 if x>0 else 0; x(0)=0", 10, "x", 0),
        ("dv/dt=-sign(v); v(0)=0", 10, "v", 0),  # a block at rest stays there
    ],
)  # fmt: skip
def test_events_that_the_course_itself_brings(text, end, name, right):
    got = formula.Model(text).run({}, end)["final"][name]
    assert got == pytest.approx(right, rel=2e-6, abs=1e-12)


def test_wheel_over_a_bump_against_small_steps():
    """Reference: DOP853 of SciPy with steps of at most 1 ms."""
    from scipy.integrate import solve_ivp

    m = formula.Model("u=5; ds/dt=u; bump=0.05*exp(-((s-100)/0.2)^2); dx/dt=v; "
                      "dv/dt=-400*(x-bump)-8*v; s(0)=0; x(0)=0; v(0)=0")  # fmt: skip
    for u, end in ((20, 6), (40, 3)):
        ref = solve_ivp(
            lambda t, y, u=u: [y[1], -400 * (y[0] - 0.05 * np.exp(-(((u * t - 100) / 0.2) ** 2)))
                               - 8 * y[1]],
            (0, end), [0, 0], method="DOP853", max_step=1e-3, rtol=1e-10, atol=1e-13)  # fmt: skip
        assert m.run({"u": u}, end * 5)["most"]["x"] == pytest.approx(ref.y[0].max(), rel=2e-4)


def test_peak_of_a_fast_function_of_a_state():
    r = formula.Model("dx/dt=1; x(0)=0; v=sin(300*x)*exp(-(x-5)^2)").run({}, 10)
    x = np.linspace(4.9, 5.1, 2_000_001)
    assert r["most"]["v"] == pytest.approx((np.sin(300 * x) * np.exp(-((x - 5) ** 2))).max(),
                                           rel=1e-6)  # fmt: skip


@pytest.mark.parametrize("wide", [2e-4, 0.002, 0.01, 0.1])
@pytest.mark.parametrize("tol", [1e-6, 1e-9])
def test_events_that_cancel_out_are_seen(wide, tol):
    """A push followed by an equal pull, and a pulse given over time, at every accuracy."""
    pull = f"dx/dt=1; dv/dt=-2*(x-5)/{wide}^2*exp(-((x-5)/{wide})^2); dz/dt=v^2; x(0)=0; v(0)=0"
    got = formula.Model(pull + "; z(0)=0").run({}, 10, rtol=tol)["final"]["z"]
    assert got == pytest.approx(wide * math.sqrt(math.pi / 2), rel=2e-4)
    pulse = formula.Model(f"dy/dt=exp(-((t-3.3)/{wide})^2); y(0)=0").run({}, 10, rtol=tol)
    assert pulse["final"]["y"] == pytest.approx(wide * math.sqrt(math.pi), rel=2e-4)


def test_whole_numbers_come_equally_often():
    f = study.Factor("n", 2, 4, whole=True)
    got = [f.at(u) for u in np.linspace(0, 1, 3000, endpoint=False)]
    assert [got.count(k) for k in (2, 3, 4)] == [1000, 1000, 1000]
    assert [f.at(f.share(k)) for k in (2, 3, 4)] == [2, 3, 4]


@pytest.mark.parametrize("many", [1, 2, 10, 50])
def test_every_one_of_many_short_events_counts(many):
    """Bumps of a road, by place and not by time: each has the area w·√π."""
    m = formula.Model("ds/dt=1; F=exp(-((s%20-10)/0.1)^2); dW/dt=F; s(0)=0; W(0)=0")
    got = m.run({}, 20 * many)["final"]["W"]
    assert got == pytest.approx(many * 0.1 * math.sqrt(math.pi), rel=2e-6)


@pytest.mark.parametrize("width", [0.05, 0.2, 0.5, 1])
def test_events_of_every_width_and_a_plain_sawtooth(width):
    m = formula.Model(f"dx/dt=1; p=x%10-5; dy/dt=exp(-(p/{width})^2); x(0)=0; y(0)=0")
    assert m.run({}, 600)["final"]["y"] == pytest.approx(60 * width * math.sqrt(math.pi), rel=2e-6)


def test_short_events_without_a_jump():
    from scipy.special import ive

    m = formula.Model("dx/dt=1; dy/dt=exp(500*(cos(2*pi*x/10)-1)); x(0)=5; y(0)=0")
    for end in (20, 200, 2000):
        assert m.run({}, end)["final"]["y"] == pytest.approx(end * ive(0, 500), rel=5e-6)


def test_a_surface_through_points_on_one_line():
    a = np.c_[np.ones(6), np.linspace(0, 1, 6)]
    got = study._surface(a, a[:, 1:] * 2)(np.array([[1, 0.5]]))
    assert float(got[0, 0]) == pytest.approx(1, abs=0.01)


def test_a_name_of_a_constant_that_the_owner_uses_himself():
    from vector.core.engines import _lab

    got = _lab("dc/dt = -0.1*c, c0 = 5, c(0) = c0, for 3 hours")
    assert got.arguments["end"] == 3 and got.arguments["unit"] == "h"


def test_a_value_beyond_all_numbers_says_what_to_do():
    m = formula.Model("dx/dt=1; y=exp(x); dz/dt=y; x(0)=0; z(0)=0")
    with pytest.raises(formula.FormulaError, match="limit it"):
        m.run({}, 1000)


@pytest.mark.parametrize("rtol", [1e-9, 1e-6])
@pytest.mark.parametrize(
    "pulses",
    [
        [(1, 20, 0.02), (1, 80, 2)],
        [(100, 20, 0.02), (1, 80, 0.5)],
        [(1, 20, 0.02), (1, 50, 0.2), (1, 80, 2)],
        [(0.012, 52.5, 0.042), (0.064, 37.2, 0.053), (2.998, 19.7, 7.172), (0.118, 59.5, 0.87)],
    ],
)
def test_pulses_of_different_width_all_count(pulses, rtol):
    terms = "+".join(f"{h}*exp(-((t-{c})/{w})^2)" for h, c, w in pulses)
    got = formula.Model(f"P={terms}; dQ/dt=P; Q(0)=0").run({}, 100, 20, rtol)["final"]["Q"]
    right = sum(h * w * math.sqrt(math.pi) / 2 * (math.erf((100 - c) / w) + math.erf(c / w))
                for h, c, w in pulses)  # fmt: skip
    assert got == pytest.approx(right, rel=1e-4)


def test_a_weight_is_a_calculation_and_a_change_of_unit_is_not():
    roots = formula.Model("m=80; W=m*g0; g=m*1000").roots()
    assert "W" not in roots and roots["g"] == ("m", 1000)


@pytest.mark.parametrize("beats", [20, 90, 100, 120, 1500])
@pytest.mark.parametrize("rtol", [1e-8, 1e-6])
@pytest.mark.parametrize(("rate", "part"), [("^2", 0.25), ("", 1 / math.pi)])
def test_pulses_that_are_on_half_the_time(beats: int, rtol: float, rate: str, part: float) -> None:
    text = f"q = 400\nT = 0.8\ndV/dt = q*max(0, sin(2*pi*t/T)){rate}\nV(0) = 0"
    r = formula.Model(text).run({}, beats * 0.8, 20, rtol)
    assert r["final"]["V"] == pytest.approx(400 * beats * 0.8 * part, rel=2e-3)
    assert r["sure"]


def test_two_thousand_smooth_pulses() -> None:
    text = "dQ/dt = exp(8*(cos(2*pi*(t + 0.5)) - 1))\nQ(0) = 0"
    r = formula.Model(text).run({}, 2000, 20, 1e-6)
    assert r["final"]["Q"] == pytest.approx(286.9, rel=2e-3)


def test_a_course_that_missed_something_says_so() -> None:
    # each pulse is on for less than 1/20,000 of the time
    r = formula.Model("dQ/dt = exp(5000*(cos(2*pi*(t + 0.5)) - 1))\nQ(0) = 0").run(
        {}, 650, 20, 1e-6
    )
    assert not r["sure"]


@pytest.mark.parametrize(("rate", "value"), [
    ("max(0, 1 - abs(t - 30)/0.9) + exp(-((t - 74)/2)^2)", 4.4449),
    ("0.1*max(0, t - 40) + exp(-((t - 80)/2)^2)", 183.545),
])  # fmt: skip
def test_a_corner_before_a_wide_bell_is_followed(rate: str, value: float) -> None:
    r = formula.Model(f"dQ/dt = {rate}\nQ(0) = 0").run({}, 100, 20)
    assert r["final"]["Q"] == pytest.approx(value, rel=1e-4)


@pytest.mark.parametrize("rtol", [1e-9, 1e-8, 1e-7])
@pytest.mark.parametrize(
    ("text", "end", "name", "right"),
    [
        ("m=2\nc=460\nP=8\nT=0.8\ndK/dt=P*max(0,sin(2*pi*t/T))^2/(m*c)\nK(0)=293.15\nr=K-293.15",
         100, "r", 200 / 920),
        ("q=0.2\nT=0.8\ndM/dt=-q*max(0,sin(2*pi*t/T))^2\nM(0)=5000\nr=5000-M", 80, "r", 4),
        ("a=3\nT=1\ndp/dt=a*max(0,sin(2*pi*t/T))^2\np(0)=101325\nr=p-101325", 100, "r", 75),
        ("a=3\nT=1\ndp/dt=a*max(0,sin(2*pi*t/T))^2\np(0)=101325\nr=p-101325", 20, "r", 15),
        # steep fronts narrower than the looks of the check: right, and said to be
        ("dx/dt=v\ndv/dt=1000*(1-x^2)*v-x\nx(0)=2\nv(0)=0", 3000, "x", -1.5106069),
        ("k=1e7\ndx/dt=-k*x*y^2\ndy/dt=k*x*y^2-0.5*y\nx(0)=1\ny(0)=1e-6", 10, "y", 0.00709258),
        ("dx/dt=-0.04*x+1e4*y*z\ndy/dt=0.04*x-1e4*y*z-3e7*y^2\ndz/dt=3e7*y^2\nx(0)=1\ny(0)=0\nz(0)=0",
         1e5, "x", 0.01786592),
    ],
    ids=["steel", "tank", "vessel", "vessel-short", "van-der-pol", "autocatalysis", "robertson"],
)  # fmt: skip
def test_small_changes_of_large_values_and_steep_fronts(
    text: str, end: float, name: str, right: float, rtol: float
) -> None:
    got = formula.Model(text).run({}, end=end, rtol=rtol)
    assert got["sure"] and got["final"][name] == pytest.approx(right, rel=4e-3)


@pytest.mark.parametrize("tol", [1e-9, 1e-7])
@pytest.mark.parametrize(
    ("text", "end", "name", "right"),
    [  # very fast rates in balance from the start: only rounding tells the solver that it is stiff
        ("k=1e6; dA/dt=-k*A+k*B; dB/dt=k*A-k*B-0.01*B; A(0)=1; B(0)=1", 100, "A", math.exp(-0.5)),
        ("dp/dt=(1e5+50*sin(2*pi*t)-p)/1e-6; p(0)=1e5; r=p-1e5", 10.25, "r", 50),
        ("dp/dt=(1e5+0.01*sin(2*pi*t)-p)/1e-4; p(0)=1e5; r=p-1e5", 10.25, "r", 0.01),
    ],
)
def test_stiff_models_that_start_in_balance(text, end, name, right, tol):
    with budget.limit(20):
        got = formula.Model(text).run({}, end, rtol=tol)
    assert got["sure"] and got["final"][name] == pytest.approx(right, rel=1e-5)
