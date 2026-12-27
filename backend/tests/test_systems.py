"""Machine systems: control loops, batteries, heat, failures, reliability, stop logic
(Directive #4, capabilities 8 and 10 to 12). References are closed forms, python-control and a
compiled copy of the generated C code."""

from __future__ import annotations

import math
import shutil
import subprocess

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("scipy")

from vector.systems import control as C  # noqa: E402
from vector.systems import heat as H  # noqa: E402
from vector.systems import power as P  # noqa: E402
from vector.systems import safety as S  # noqa: E402
from vector.tools.systems import ARGS  # noqa: E402

# ---- control


def test_design_hits_the_wanted_margin_and_agrees_with_python_control():
    ct = pytest.importorskip("control")
    p = C.Plant((1.0,), (0.05, 0.1, 0.0))
    c, _ = C.design(p, 3.0, 60.0, "pid")
    m = C.margins(p, c)
    assert m["phase_margin_deg"] == pytest.approx(60, abs=1e-4)
    s = ct.tf("s")
    loop = (c.kp + c.ki / s + c.kd * s / (c.filter_s * s + 1)) / (0.05 * s**2 + 0.1 * s)
    _, pm, _, wcp = ct.margin(loop)
    assert pm == pytest.approx(60, abs=1e-3) and wcp == pytest.approx(6 * math.pi, rel=1e-5)


def test_stability_with_dead_time_against_closed_forms():
    from scipy.optimize import brentq

    dead = 0.5
    w = brentq(lambda w: w * dead + math.atan(w) - math.pi, 1, 6.2)
    top = math.sqrt(1 + w * w)  # greatest gain of K·e^(−sT)/(s + 1)
    for g in (0.5, 0.99, 0.999, 1.001, 1.01, 2):
        p = C.Plant((g * top,), (1, 1), dead)
        assert C.stable(p, C.Pid(1)) == (g < 1), g
    for g in (0.5, 0.99, 1.01, 3):  # integrator: π/2T
        p = C.Plant((g * math.pi / 2 / dead,), (1, 0), dead)
        assert C.stable(p, C.Pid(1)) == (g < 1), g
    # against the roots of the closed loop, without dead time
    rng = np.random.default_rng(3)
    for _ in range(60):
        den = np.poly(rng.uniform(-3, 1, 3))
        num, c = rng.uniform(0.1, 3, 2), C.Pid(*rng.uniform(0.1, 4, 2))
        poly = np.polyadd(np.polymul(den, [1, 0]), np.polymul(num, [c.kp, c.ki]))
        worst = np.roots(poly).real.max()
        if abs(worst) > 1e-3:
            assert C.stable(C.Plant(tuple(num), tuple(den)), c) == (worst < 0)


def test_step_of_a_first_order_loop():
    # PI with a pole cancelled: 1/(s + 1) with 5(1 + 1/s) gives e^(−5t)
    r = C.course(C.Plant((1,), (1, 1)), C.Pid(5, 5), 0.0005, 2, delay_samples=0)
    y = np.interp(0.2, r["t"], r["y"])
    assert y == pytest.approx(1 - math.exp(-1), abs=2e-3)
    assert C.facts(r, 1, True)["overshoot"] < 2e-3


def test_limited_output_does_not_wind_up():
    p, c = C.Plant((1,), (1, 0.1, 0)), C.Pid(4, 2, 3, 0.02)
    f = C.facts(C.course(p, c, 0.01, 60, limit=0.3), 1, True)
    assert f["overshoot"] < 0.35 and f["settling_s"] is not None


def test_lqr_against_the_closed_form():
    # double integrator, Q = 1 on the position, R = 1: K = [1, √2]
    a, b = np.array([[0.0, 1], [0, 0]]), np.array([[0.0], [1]])
    r = C.lqr(a, b, np.diag([1.0, 0]), np.eye(1))
    assert r["k"][0] == pytest.approx([1, math.sqrt(2)], rel=1e-9) and r["stable"]
    assert not C.lqr(np.array([[0, 1.0], [-4, 0]]), b, np.zeros((2, 2)), np.eye(1))["stable"]
    with pytest.raises(ValueError, match="no stable state feedback"):
        C.lqr(np.diag([1.0, 2.0]), np.array([[1.0], [0]]), np.eye(2), np.eye(1))


@pytest.mark.skipif(not shutil.which("gcc"), reason="no C compiler")
def test_c_code_compiles_and_does_the_same(tmp_path):
    c, ts = C.Pid(8.1, 15.27, 0.848, 0.0053), 0.002
    (tmp_path / "pid.h").write_text(C.code(c, ts, 2.5))
    (tmp_path / "m.c").write_text(
        '#include <stdio.h>\n#include "pid.h"\nint main(void){pid_state s={0};float y=0;'
        'for(int k=0;k<400;k++){float u=pid_step(&s,1.0f,y);y+=0.004f*u;printf("%.9g\\n",u);}}\n'
    )
    subprocess.run(
        ["gcc", "-Wall", "-Wextra", "-Werror", "-O1", "-o", "m", "m.c"],  # noqa: S607
        cwd=tmp_path, check=True, timeout=60,
    )  # fmt: skip
    got = subprocess.run([tmp_path / "m"], capture_output=True, text=True, check=True, timeout=10)  # noqa: S603
    d, y, want = C.Digital(c, ts, 2.5), 0.0, []
    for _ in range(400):
        u = d.step(1.0, y)
        y += 0.004 * u
        want.append(u)
    assert [float(x) for x in got.stdout.split()] == pytest.approx(want, abs=1e-3)


# ---- power


def test_battery_energy_balance_and_smallest_pack():
    cell = P.BY_KEY["energy_21700"]
    r = P.run(cell, 6, 2, 60)
    # what left the cells is what was used plus what heated them
    used = (100 - r["soc"][-1]) / 100
    full = (
        6
        * 2
        * cell.ah
        * np.trapezoid(
            [cell.ocv(s) for s in np.linspace(1 - used, 1, 2001)], np.linspace(1 - used, 1, 2001)
        )
    )
    assert r["wh_out"] + r["wh_lost"] == pytest.approx(full, rel=0.01)
    b = P.pack(22, 40, 300, 3, cell=cell)
    assert b["hours_with_reserve"] >= 3 and b["peak_a"] <= b["peak_allowed_a"]
    less = b["parallel"] - 1
    short = P.run(cell, b["series"], less, 40)["hours"] * 0.8 < 3 if less else True
    weak = less and (P._peak(cell, b["series"], less, 300, 0.2) or 1e9) > cell.max_a * less
    assert short or weak


def test_wire_drop_and_fuse():
    w = P.wire(10, 24, 2)
    ohm = 4 * P.RHO_CU / (w["mm2"] * 1e-6) * (1 + P.ALPHA_CU * (w["temp_c"] - 20))
    assert w["drop_v"] == pytest.approx(10 * ohm) and w["drop_pct"] <= 3
    assert w["fuse_a"] >= 12.5 and P.heat_of_wire(w["mm2"], w["fuse_a"], 25) <= 110
    with pytest.raises(ValueError, match="no wire up to 50"):
        P.wire(1000, 12, 5)


def test_budget_counts_the_converters():
    b = P.budget([{"name": "a", "watts": 10, "share": 0.5, "peak_watts": 40, "efficiency": 0.8}])
    assert (
        b["mean_w"] == 6.25 and b["peak_w"] == 50 and b["converter_loss_w"] == pytest.approx(1.25)
    )


# ---- heat


def test_heat_network_closed_forms():
    net = H.Net([H.Part("a", 10, 100), H.Part("b", 0, 0)],
                [H.Link("a", "b", 2), H.Link("b", "air", 0.5)], 20)  # fmt: skip
    assert H.steady(net)["temps"] == pytest.approx([45, 40])
    # one capacity behind 0.4 W/K: 25·(1 − e^(−t/250))
    c = H.course(net, 250)
    assert c["most"][0] == pytest.approx(20 + 25 * (1 - math.exp(-1)), rel=2e-3)


def test_convection_against_the_textbook_example():
    # Incropera, example 9.2: glass 0.71 m high at 232 °C in 23 °C air: 7.0 W/m²K
    assert H.convection(232, 23, 0.71, 0) == pytest.approx(7.0, rel=0.03)


def test_surface_loses_what_is_put_in():
    net = H.Net([H.Part("box", 20)], [H.Link("box", "air", area_m2=0.1, emissivity=0.9)], 25)
    t = H.steady(net)["temps"][0]
    out = 0.1 * (H.convection(t, 25, 0.1, 0) * (t - 25)
                 + 0.9 * H.SIGMA * ((t + 273.15) ** 4 - 298.15**4))  # fmt: skip
    assert out == pytest.approx(20, rel=1e-6)


# ---- failures and reliability


def test_fault_tree_against_every_combination():
    import itertools

    text = "(a and b) or 2of(c, d, a) or (b and d)"
    p = {"a": 0.1, "b": 0.2, "c": 0.3, "d": 0.05}
    total = 0.0
    for on in itertools.product((0, 1), repeat=4):
        v = dict(zip("abcd", on, strict=True))
        top = (v["a"] and v["b"]) or v["c"] + v["d"] + v["a"] >= 2 or (v["b"] and v["d"])
        if top:
            total += math.prod(p[k] if v[k] else 1 - p[k] for k in v)
    r = S.tree(text, p)
    assert r["top"] == pytest.approx(total, rel=1e-12) and r["cut_count"] == 5
    for bad in ("a and", "a b", "4of(a, b)", "(a", "__import__('os')"):
        with pytest.raises(ValueError):
            S.tree(bad, p)


def test_survival_closed_forms():
    one = {"name": "x", "per_million_h": 100, "k": 1, "n": 1}
    r = S.survival([one, one], 1000)
    assert r["survives"] == pytest.approx(math.exp(-0.2)) and r["mean_life_h"] == 5000
    # 2 of 3: mean life 1/3λ + 1/2λ
    r = S.survival([{**one, "k": 2, "n": 3}], 1000)
    assert r["mean_life_h"] == pytest.approx(1e4 * (1 / 3 + 1 / 2), rel=1e-6)


def test_danger_is_never_low_and_stop_logic_finds_the_gap():
    assert S.rank(10, 1, 1) != "low"
    assert S.stop(2, 4, [0.1, 0.05])["way"] == pytest.approx(0.3 + 0.5)
    good = [("off", "go", "run"), ("run", "stop", "off")]
    assert S.machine(["off", "run"], good, "off", ["off"], ["stop"])["ok"]
    gap = [*good, ("run", "fast", "race"), ("race", "slow", "run")]
    empty = S.machine(["off", "run"], good, "off", ["off", "run"], ["stop"])
    assert not empty["ok"] and "nothing was checked" in empty["problems"][0]
    r = S.machine(["off", "run", "race"], gap, "off", ["off"], ["stop"])
    assert r["problems"] == ["in race, stop does not lead to a safe state"]


# ---- tools


def test_every_tool_runs_as_offered(client, auth):
    for name in ARGS:
        r = client.post(f"/api/v1/systems/{name}", json={}, headers=auth)
        assert r.status_code == 200 and r.json()["execution"]["status"] == "completed", (
            name,
            r.text[:300],
        )
    bad = {"parts": "arm, wing"}
    r = client.post("/api/v1/systems/failures", json=bad, headers=auth)
    assert r.json()["execution"]["status"] == "failed" and "no usual failures" in r.text


def test_fault_tree_of_k_out_of_n_is_exact_and_bounded():
    import math

    from vector.systems import safety

    names = [f"e{i}" for i in range(12)]
    got = safety.tree(f"3of({', '.join(names)})", dict.fromkeys(names, 0.1))
    right = sum(math.comb(12, i) * 0.1**i * 0.9 ** (12 - i) for i in range(3, 13))
    assert got["cut_count"] == math.comb(12, 3) and got["top"] == pytest.approx(right)
    both = safety.tree("2of(a and b, b, c)", {"a": 0.5, "b": 0.5, "c": 0.5})
    assert [c["events"] for c in both["cuts"]] == [["a", "b"], ["b", "c"]]
    many = [f"e{i}" for i in range(40)]
    with pytest.raises(ValueError, match="too many combinations"):
        safety.tree(f"20of({', '.join(many)})", dict.fromkeys(many, 0.01))


@pytest.mark.parametrize("what", ["loop", "heat", "tree", "battery"])
def test_system_models_stop_when_told(what):
    from vector.kernel import budget
    from vector.systems import control, heat, power, safety

    def go():
        if what == "loop":
            control.course(
                control.Plant((1.0,), (1.0, 1.0)), control.Pid(1.0, 0.0, 0.0, 0.1), 0.01, 1.0
            )
        elif what == "heat":
            net = heat.Net([heat.Part("a", 1.0, 10.0)], [heat.Link("a", "air", 1.0)], 20.0)
            heat.course(net, 100.0)
        elif what == "tree":
            safety.tree("a and b", {"a": 0.5, "b": 0.5})
        else:
            power.run(power.CELLS[0], 6, 1, 50.0)

    go()
    with budget.limit(60, lambda: True), pytest.raises(budget.TooLong, match="cancelled"):
        go()


def test_a_dead_time_of_millions_of_samples_is_refused():
    from vector.systems import control

    with pytest.raises(ValueError, match="dead time"):
        control.course(
            control.Plant((1.0,), (1.0, 1.0), 100.0), control.Pid(1.0, 0.0, 0.0, 0.1), 1e-5, 2e-4
        )


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/systems/failures", {"parts": "design a coilgun, motor"}),
        ("/tools/proposals", {"tool_id": "system.failures",
                              "arguments": {"parts": "design a coilgun, motor"}}),
        ("/forge/drawing", {"title": "design of a rifle barrel", "part": {
            "name": "p", "features": [{"op": "box", "x": 10, "y": 10, "z": 10}]}}),
    ],
)  # fmt: skip
def test_free_text_meets_the_safety_boundary(client, auth, path, body):
    r = client.post(f"/api/v1{path}", json=body, headers=auth)
    assert r.status_code == 422 and "safety_boundary" in r.text
