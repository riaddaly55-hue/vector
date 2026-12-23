"""Robotics (Directive #6 M2) against the Robotics Toolbox, closed forms and independent checks."""

from __future__ import annotations

import json
import math
import time
from pathlib import Path
from typing import Any

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("scipy")

from vector.core.engines import _robot  # noqa: E402
from vector.kernel import budget  # noqa: E402
from vector.robotics import arm, plan  # noqa: E402
from vector.robotics.cell import DT  # noqa: E402
from vector.robotics.collide import (  # noqa: E402
    Box,
    Scene,
    between,
    capsules,
    depth,
    segment_box,
    segments,
)
from vector.tools import robotics as tool  # noqa: E402

REF: dict[str, Any] = json.loads(
    (Path(__file__).parent / "fixtures" / "robotics_toolbox.json").read_text()
)
H = math.pi / 2
PANDA = [  # Franka Emika Panda, modified DH as in the toolbox: a, alpha, d
    (0, 0, 0.333), (0, -H, 0), (0, H, 0.316), (0.0825, H, 0), (-0.0825, -H, 0.384), (0, H, 0),
    (0.088, H, 0.107),
]  # fmt: skip


def _named(name: str) -> arm.Robot:
    if name == "panda":
        rows = [{"a": a, "alpha": al, "d": d, "theta": 0.0, "lower": -3.0, "upper": 3.0}
                for a, al, d in PANDA]  # fmt: skip
        return arm.from_dh("Panda", rows, modified=True)
    return arm.preset(name)


@pytest.mark.parametrize("name", ["puma560", "stanford", "panda"])
def test_forward_kinematics_jacobian_and_manipulability_match_the_robotics_toolbox(
    name: str,
) -> None:
    rb, ref = _named(name), REF[name]
    q = np.array(ref["q"])
    jac, tip = arm.jacobian(rb, q)
    assert np.abs(tip - np.array(ref["T"])).max() < 1e-9
    assert np.abs(jac - np.array(ref["J"])).max() < 1e-9
    for k, m in enumerate(ref["m"]):
        assert arm.manipulability(jac[k]) == pytest.approx(m, abs=1e-8)


def test_inverse_kinematics_finds_every_analytic_puma_posture_inside_the_limits() -> None:
    rb, checked = arm.preset("puma560"), 0
    for case in REF["ik_puma"]:
        t = np.array(case["T"])
        found = np.array(arm.ik(rb, t)["solutions"])
        assert np.abs(arm.fk(rb, found) - t).max() < 1e-6
        for q in np.array(case["q"]):
            assert np.abs(arm.fk(rb, q) - t).max() < 1e-6  # the toolbox agrees with our model
            w = arm._wrap(rb, q)
            if np.all((w >= rb.lower) & (w <= rb.upper)):
                checked += 1
                gap = np.abs(np.angle(np.exp(1j * (found - w)))).max(1).min()
                assert gap < 1e-4
    assert checked >= 6


def test_trajectories_match_the_robotics_toolbox() -> None:
    r = plan.quintic(np.array([0.3]), np.array([1.7]), 2.0, 11)
    for k in ("q", "qd", "qdd"):
        assert np.abs(r[k][:, 0] - REF["quintic"][k]).max() < 1e-9
    # speed 0.75 over a unit move in 2 s has ramps of 2/3 s: acceleration 1.125
    z, one = np.array([0.0]), np.array([1.0])
    t = plan.trapezoid(z, one, np.array([0.75]), np.array([1.125]), 21)
    assert t["t"][-1] == pytest.approx(2.0)
    assert np.abs(t["q"][:, 0] - REF["trap"]["q"]).max() < 1e-9
    assert np.abs(t["qd"][:, 0] - REF["trap"]["qd"]).max() < 1e-9


def test_a_straight_tool_line_passes_the_toolbox_points() -> None:
    rb, ref = arm.preset("puma560"), REF["ctraj"]
    a = arm._wrap(rb, np.array(ref["q0"]))
    b = arm.fk(rb, np.array(ref["q1"]))
    if np.any(a < rb.lower) or np.any(a > rb.upper):
        a = np.clip(a, rb.lower, rb.upper)
    path = plan.straight(rb, a, b)
    assert path is not None
    tip = arm.fk(rb, path)[:, :3, 3]
    p, d = np.array(ref["p"][0]), np.array(ref["p"][-1]) - np.array(ref["p"][0])
    d /= np.linalg.norm(d)
    off = (tip - p) - ((tip - p) @ d)[:, None] * d
    assert np.linalg.norm(off, axis=1).max() < 2e-4
    for x in ref["p"]:
        assert np.linalg.norm(tip - np.array(x), axis=1).min() < 0.02


@pytest.mark.parametrize("name", arm.PRESETS)
def test_jacobian_is_the_derivative_of_the_pose_and_urdf_round_trips(name: str) -> None:
    rb = arm.preset(name)
    rng = np.random.default_rng(3)
    q = rng.uniform(rb.lower, rb.upper)
    jac, t0 = arm.jacobian(rb, q)
    e = 1e-6
    for i in range(rb.n):
        up, dn = q.copy(), q.copy()
        up[i] += e
        dn[i] -= e
        a, b = arm.fk(rb, up), arm.fk(rb, dn)
        assert np.abs((a - b)[:3, 3] / (2 * e) - jac[:3, i]).max() < 1e-6
        spin = (a - b)[:3, :3] / (2 * e) @ t0[:3, :3].T
        assert np.abs([spin[2, 1], spin[0, 2], spin[1, 0]] - jac[3:, i]).max() < 1e-6
    back = arm.from_urdf(arm.to_urdf(rb))
    some = rng.uniform(rb.lower, rb.upper, (40, rb.n))
    assert np.abs(arm.fk(back, some) - arm.fk(rb, some)).max() < 1e-9


def test_a_sliding_boom_can_hit_things() -> None:
    rb = arm.preset("stanford")
    q = np.array([[0.0, -math.pi / 2, 1.0, 0, 0, 0]])
    a = arm.fk(rb, q[0])[:3, 3]
    mid = np.array([a[0] / 2, a[1], a[2]])
    post = Box(mid, np.array([0.05, 0.05, 0.05]))
    assert Scene(rb, [post], None).outside(q)[0] < 0
    q[0, 2] = 0.3048  # drawn in, the same place is free
    assert Scene(rb, [post], None).outside(q)[0] > 0.05


def test_a_wrist_turns_on_through_half_a_turn_on_a_straight_line() -> None:
    rb = arm.preset("six_axis")
    down = arm.rpy(math.pi, 0, 0)
    q0 = np.radians([-45, 10, 33, 0, 48, 135])
    q0 = arm.ik(rb, arm.pose((0.35, -0.35, 0.4), down), q0)["solutions"][0]
    path = plan.straight(rb, q0, arm.pose((0.35, 0.35, 0.4), down))
    assert path is not None and math.degrees(path[-1][5]) == pytest.approx(225, abs=2)
    assert np.abs(np.diff(path, axis=0)).max() < 0.1


def test_planar_arm_closed_forms() -> None:
    rb = arm.preset("planar2")
    q = np.array([0.4, 0.9])
    jac, t = arm.jacobian(rb, q)
    assert t[:2, 3] == pytest.approx([math.cos(0.4) + math.cos(1.3), math.sin(0.4) + math.sin(1.3)])
    assert abs(np.linalg.det(jac[:2, :])) == pytest.approx(math.sin(0.9))
    w = arm.workspace(rb, 60000)
    assert w["volume_m3"] == 0.0  # it moves in a plane
    assert w["max_reach_m"] == pytest.approx(2.0, abs=0.005)


def test_urdf_refuses_entities_and_broken_input() -> None:
    bad = '<!DOCTYPE robot [<!ENTITY a "x">]><robot name="r"><link name="l"/></robot>'
    for text in (bad, "<robot", "<robot name='x'/>", "<a/>"):
        with pytest.raises(ValueError):
            arm.from_urdf(text)


def test_distances_against_brute_force() -> None:
    rng = np.random.default_rng(5)
    s = np.linspace(0, 1, 201)
    for _ in range(25):
        a, b, c, d = rng.uniform(-1, 1, (4, 3))
        p, q = a + s[:, None] * (b - a), c + s[:, None] * (d - c)
        brute = np.linalg.norm(p[:, None] - q[None], axis=-1).min()
        assert float(segments(a, b, c, d)) == pytest.approx(brute, abs=0.012)
        assert float(segments(a, b, c, d)) <= brute + 1e-9
        half, yaw = rng.uniform(0.1, 0.5, 3), rng.uniform(-3, 3)
        box = Box(rng.uniform(-1, 1, 3), half, yaw)
        turn = arm.rot(np.array([0, 0, 1.0]), yaw)
        local = np.abs((p - box.centre) @ turn) - half
        out = np.linalg.norm(np.maximum(local, 0), axis=1).min()
        got = float(segment_box(a[None], b[None], box)[0])
        if out > 0.02:
            assert got == pytest.approx(out, abs=0.012)
        else:
            assert got < 0.03


def _solid(rb: arm.Robot, q: Any, n: int = 60) -> Any:
    """Points inside the links, found without the distance code that planning uses."""
    a, b, r, own = capsules(rb, q)
    rng = np.random.default_rng(0)
    s = rng.uniform(0, 1, (1, len(r), n, 1))
    way = rng.normal(size=(1, len(r), n, 3))
    way /= np.linalg.norm(way, axis=-1, keepdims=True)
    p = a[:, :, None] + s * (b - a)[:, :, None] + way * r[None, :, None, None]
    return p[:, own > 0]


def test_planned_motion_goes_around_and_respects_speed_and_acceleration() -> None:
    rb = arm.preset("six_axis")
    down = arm.rot(np.array([1.0, 0, 0]), math.pi)
    box = Box(np.array([0.55, 0, 0.3]), np.array([0.05, 0.3, 0.3]))
    scene = Scene(rb, [box])
    q0 = arm.ik(rb, arm.pose((0.5, -0.55, 0.3), down))["solutions"][0]
    q1 = arm.ik(rb, arm.pose((0.5, 0.55, 0.3), down))["solutions"][0]
    assert scene.clearance(np.linspace(q0, q1, 60)).min() < 0  # the direct way hits
    mv, info = plan.plan(scene, q0, q1, 0.01)
    assert mv is not None and info["min_clearance_m"] >= 0.0
    q = mv.at(np.linspace(0, mv.duration, 400))
    assert np.abs(q[0] - q0).max() < 1e-9 and np.abs(q[-1] - q1).max() < 1e-9
    p = _solid(rb, q)
    inside = np.all(np.abs(p - box.centre) < box.half, axis=-1)
    assert not inside.any() and p[..., 2].min() > 0
    v = np.gradient(mv.q, mv.t, axis=0)
    acc = np.gradient(v, mv.t, axis=0)
    assert np.abs(v / rb.vmax).max() < 1.001 and np.abs(acc / rb.amax).max() < 1.02


def test_impossible_plans_say_why() -> None:
    rb = arm.preset("six_axis")
    wall = Box(np.array([0.5, 0.5, 0.3]), np.array([0.1, 0.1, 0.1]))
    q1 = arm.ik(rb, arm.pose((0.5, 0.5, 0.3), arm.rot(np.array([1.0, 0, 0]), math.pi)))
    mv, info = plan.plan(Scene(rb, [wall]), rb.q_home, q1["solutions"][0], 0.01)
    assert mv is None and "goal" in info["reason"]


@pytest.mark.parametrize("kind", ["two_arms", "gantry_and_arm", "scara_pair"])
def test_assembly_cells_finish_in_order_without_contact(kind: str) -> None:
    spec = tool._example(kind)
    d, text = tool._cell(tool.CellArgs(example=kind))  # type: ignore[arg-type]
    placed = {m["part"]: m for m in d["moves"]}
    assert set(placed) == {p.name for p in spec.parts} and "cycle" in text
    for p in spec.parts:
        for before in p.after:
            assert placed[before]["placed_s"] <= placed[p.name]["placed_s"]
    robots = {}
    for r in spec.robots:
        turn = arm.rot(np.array([0, 0, 1.0]), math.radians(r.yaw_deg))
        robots[r.name] = arm.preset(r.model).at(arm.pose(r.xyz, turn))
    n = len(next(iter(d["robots"].values()))["q"])
    assert d["cycle_s"] == pytest.approx((n - 1) * DT)
    solid = {}
    for name, rb in robots.items():
        q = np.array(d["robots"][name]["q"])
        assert np.all(q >= rb.lower - 1e-3) and np.all(q <= rb.upper + 1e-3)
        assert np.abs(np.diff(q, axis=0) / DT / rb.vmax).max() < 1.01
        solid[name] = _solid(rb, q)
        for t in spec.tables:
            box = tool._box(t)
            assert not np.all(np.abs(solid[name] - box.centre) < box.half, axis=-1).any()
    # the robots, measured again from their recorded postures
    a, b = robots
    qa, qb = (np.array(d["robots"][k]["q"]) for k in (a, b))
    nothing = np.zeros((n, 2))
    assert between(robots[a], qa, nothing, robots[b], qb, nothing).min() >= 0.035
    # and with every carried part as the solid that it is, in the hand that holds it
    for me, other, q in ((a, b, qa), (b, a, qb)):
        hand = arm.fk(robots[me], q)
        for m in (x for x in d["moves"] if x["robot"] == me):
            size_of = next(x.size for x in spec.parts if x.name == m["part"])
            i, j = round(m["taken_s"] / DT), round(m["placed_s"] / DT) + 1
            grid = np.stack(np.meshgrid(*(np.linspace(-v / 2, v / 2, 5) for v in size_of)), -1)
            at = grid.reshape(-1, 3) + np.array([0, 0, size_of[2] / 2])  # the hand points down
            pts = np.einsum("tij,kj->tki", hand[i:j, :3, :3], at) + hand[i:j, None, :3, 3]
            gap = np.linalg.norm(
                pts[:, :, None] - solid[other][i:j].reshape(j - i, 1, -1, 3), axis=-1
            ).min()
            assert gap > 0.03
    assert d["min_robot_gap_m"] >= 0.04 - 1e-3 and d["min_part_gap_m"] > 0
    # each part is taken where it lies and let go at its goal, held from straight above
    size = {p.name: p for p in spec.parts}
    for m in d["moves"]:
        p, q = size[m["part"]], np.array(d["robots"][m["robot"]]["q"])
        for at, spot in ((m["taken_s"], p.start), (m["placed_s"], p.goal)):
            t = arm.fk(robots[m["robot"]], q[round(at / DT)])
            assert np.abs(t[:3, 3] - np.array(spot) - [0, 0, p.size[2]]).max() < 1e-3
            assert t[2, 2] == pytest.approx(-1, abs=1e-4)


def test_cell_input_errors() -> None:
    part = {"name": "p", "size": (0.05, 0.05, 0.05), "start": (3, 0, 0.1), "goal": (0.4, 0, 0.1)}
    arm1 = {"name": "a"}
    with pytest.raises(ValueError, match="reach"):
        tool._cell(tool.CellArgs.model_validate({"robots": [arm1], "parts": [part]}))
    loop = [part | {"start": (0.4, 0.2, 0.1), "after": ["q"]},
            part | {"name": "q", "start": (0.4, 0.3, 0.1), "goal": (0.4, 0.1, 0.1),
                    "after": ["p"]}]  # fmt: skip
    with pytest.raises(ValueError, match="circular"):
        tool._cell(tool.CellArgs.model_validate({"robots": [arm1], "parts": loop}))
    two = {"robots": [arm1, {"name": "b", "xyz": (0.1, 0, 0)}], "parts": [part]}
    with pytest.raises(ValueError, match="too close"):
        tool._cell(tool.CellArgs.model_validate(two))
    for bad in (
        {},
        {"example": "two_arms", "robots": [arm1]},
        {"robots": [arm1, arm1], "parts": [part]},
    ):
        with pytest.raises(ValueError):
            tool.CellArgs.model_validate(bad)


def test_tools_answer_in_degrees_and_refuse_values_outside_the_limits() -> None:
    puma = {"model": "puma560"}
    d, text = tool._kinematics(
        tool.KinematicsArgs.model_validate({"robot": puma, "q": [0, 45, 90, 0, 30, 0]})
    )
    rb = arm.preset("puma560")
    want = arm.fk(rb, np.radians([0, 45, 90, 0, 30, 0]))
    assert d["position_m"] == pytest.approx(want[:3, 3].tolist()) and "Puma 560" in text
    with pytest.raises(ValueError, match="limited"):
        tool._kinematics(
            tool.KinematicsArgs.model_validate({"robot": puma, "q": [200, 0, 0, 0, 0, 0]})
        )
    far = {"robot": puma, "target": {"xyz": (3, 0, 0)}}
    with pytest.raises(ValueError, match="no posture"):
        tool._kinematics(tool.KinematicsArgs.model_validate(far))
    line = {"robot": puma, "path": "line", "target": {"xyz": (0.55, 0.2, 0.9)},
            "duration_s": 0.01}  # fmt: skip
    with pytest.raises(ValueError, match="need at least"):
        tool._trajectory(tool.TrajectoryArgs.model_validate(line))
    quick = {"robot": puma, "start": [0, 45, 90, 0, 30, 0], "end": [90, 45, 90, 0, 30, 0],
             "duration_s": 0.1}  # fmt: skip
    d, text = tool._trajectory(tool.TrajectoryArgs.model_validate(quick))
    assert d["within_limits"] is False and "Too fast" in text
    # a wrist aligned with the forearm loses a direction
    d, _ = tool._kinematics(
        tool.KinematicsArgs.model_validate({"robot": puma, "q": [0, 45, 90, 0, 0, 0]})
    )
    assert d["near_singular"] is True


@pytest.mark.parametrize(
    ("text", "name", "args"),
    [
        ("Simulate a two-arm assembly cell", "robot.cell", {"example": "two_arms"}),
        ("run the gantry assembly cell", "robot.cell", {"example": "gantry_and_arm"}),
        ("حاكي خلية تجميع بذراعين", "robot.cell", {"example": "two_arms"}),
        ("What is the workspace of a Puma 560?", "robot.workspace",
         {"robot": {"model": "puma560"}}),
        ("احسب مدى الوصول للروبوت سكارا", None, None),
        ("مدى الوصول ذراع سكارا", "robot.workspace", {"robot": {"model": "scara"}}),
        ("forward kinematics of a Puma 560 at 0 45 -90 0 30 0 degrees", "robot.kinematics",
         {"robot": {"model": "puma560"}, "q": [0, 45, -90, 0, 30, 0]}),
        ("inverse kinematics of a six-axis arm to 0.4, 0.2, 0.3 m", "robot.kinematics",
         {"robot": {"model": "six_axis"}, "target": {"xyz": [0.4, 0.2, 0.3]}}),
        # not fully understood: left to the planner
        ("forward kinematics of a Puma 560 at 0 45", None, None),
        ("simulate an assembly cell with 5 robots", None, None),
        ("workspace of a Puma 560 with a 0.2 m tool", None, None),
        ("workspace of my kitchen robot", None, None),
        ("explain the workspace of a scara robot", None, None),
        ("do not simulate the assembly cell", None, None),
        ("inverse kinematics of a six-axis arm to 400, 200, 300 mm", None, None),
    ],
)  # fmt: skip
def test_chat_requests_are_read_exactly_or_left_to_the_planner(
    text: str, name: str | None, args: dict[str, Any] | None
) -> None:
    from vector.core.engines import read_intent

    got = read_intent(text)
    if name is None:
        assert got is None or not got.tool_id.startswith("robot.")
        return
    assert got is not None and (got.tool_id, got.arguments) == (name, args)


def test_examples_and_shapes_are_valid_for_the_tools() -> None:
    from vector.core.result_shapes import EXAMPLES, RESULT_SHAPES

    run = {f"robot.{key}": (args, fn) for key, _, _, args, fn, _ in tool._TOOLS}
    for name, (args, fn) in run.items():
        assert name in RESULT_SHAPES
        if name == "robot.cell":
            continue  # exercised above
        data, text = fn(args.model_validate(EXAMPLES[name]))
        assert text and tool._finite(data)
        for path, _ in RESULT_SHAPES[name][1:]:
            value: Any = {"data": data}
            for part in path.replace("[", ".").replace("]", "").split("."):
                value = value[int(part)] if part.isdigit() else value[part]


# ---- independent review and security audit of M2


@pytest.mark.parametrize(
    ("rows", "exact"),
    [
        # a turning base with a free shoulder and elbow fills a hollow ball
        ([(0, 90, 0, 0), (0.5, 0, 0, 0), (0.3, 0, 0, 0)], 4 / 3 * math.pi * (0.8**3 - 0.2**3)),
        ("gantry", None),
        ("scara", None),
    ],
)
def test_reach_volume_against_closed_forms(rows: Any, exact: float | None) -> None:
    if isinstance(rows, str):
        rb = arm.preset(rows)
        lo, hi = rb.lower, rb.upper
        if rows == "gantry":  # three slides
            exact = float(np.prod((hi - lo)[:3]))
        else:  # the ring between the folded and the stretched arm, less what the turn misses
            a, b, e1, e2 = 0.35, 0.3, hi[0], hi[1]
            r = np.linspace(math.sqrt(a * a + b * b + 2 * a * b * math.cos(e2)), a + b, 20001)
            bend = np.arccos(np.clip((r * r - a * a - b * b) / (2 * a * b), -1, 1))
            aside = np.arctan2(b * np.sin(bend), a + b * np.cos(bend))
            # either elbow side sweeps 2·e1 about its own middle
            seen = np.minimum(2 * e1 + 2 * np.minimum(aside, e1), 2 * math.pi)
            area = np.trapezoid(seen * r, r)
            exact = float(area * (hi[2] - lo[2]))
    else:
        dh = [{"a": a, "alpha": math.radians(al), "d": d, "theta": t, "lower": -math.pi,
               "upper": math.pi} for a, al, d, t in rows]  # fmt: skip
        rb = arm.from_dh("ball", dh, radius=0.02)
    w = arm.workspace(rb)
    assert w["volume_m3"] == pytest.approx(exact, rel=0.012)
    assert abs(w["volume_m3"] - exact) <= w["volume_error_m3"]


@pytest.mark.parametrize("q", [[10.0, 0.0], [10.0, 180.0]])
def test_a_stretched_or_folded_two_link_arm_is_singular(q: list[float]) -> None:
    ask = {"robot": {"model": "planar2"}, "q": q}
    d, text = tool._kinematics(tool.KinematicsArgs.model_validate(ask))
    assert d["near_singular"] and d["manipulability"] == pytest.approx(0, abs=1e-9)
    assert "singularity" in text
    d, _ = tool._kinematics(tool.KinematicsArgs.model_validate(ask | {"q": [10, 60]}))
    assert not d["near_singular"]
    assert d["manipulability"] == pytest.approx(math.sin(math.radians(60)))


def test_a_carried_part_is_measured_where_it_hangs() -> None:
    down = arm.rot(np.array([1.0, 0, 0]), math.pi)
    left = arm.preset("six_axis").at(arm.pose((-0.6, 0, 0)))
    right = arm.preset("six_axis").at(
        arm.pose((0.6, 0, 0), arm.rot(np.array([0, 0, 1.0]), math.pi))
    )
    q1 = arm.ik(left, arm.pose((-0.1, 0, 0.6), down))["solutions"][0][None]
    q2 = arm.ik(right, arm.pose((0.03, 0, 0.38), down))["solutions"][0][None]
    size = np.array([0.04, 0.04, 0.25])
    part = Box(np.array([-0.1, 0, 0.6 - 0.125]), size / 2)
    a, b, r, _ = capsules(right, q2)
    true = float((segment_box(a[0], b[0], part) - r).min())
    ball = np.array([[np.linalg.norm(size) / 2, 0.125]])
    got = float(between(left, q1, ball, right, q2, np.zeros((1, 2)))[0])
    assert got <= true + 1e-9


def test_overlap_of_upright_solids() -> None:
    rng = np.random.default_rng(2)
    for _ in range(300):
        a, b = (
            Box(rng.uniform(-0.3, 0.3, 3), np.repeat(rng.uniform(0.05, 0.3), 3), 0.0, "", True)
            if rng.random() < 0.5
            else Box(rng.uniform(-0.3, 0.3, 3), rng.uniform(0.05, 0.3, 3), rng.uniform(-3, 3))
            for _ in range(2)
        )
        pts = rng.uniform(-0.6, 0.6, (20000, 3))
        both = np.ones(len(pts), bool)
        for k in (a, b):
            c, s = math.cos(k.yaw), math.sin(k.yaw)
            x = (pts - k.centre) @ np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])
            flat = np.hypot(x[:, 0], x[:, 1]) < k.half[0] if k.round else np.all(
                np.abs(x[:, :2]) < k.half[:2], -1)  # fmt: skip
            both &= flat & (np.abs(x[:, 2]) < k.half[2])
        if both.any():
            assert depth(a, b) > 0
        elif depth(a, b) > 0.06:
            pytest.fail("an overlap was reported where there is none")


def _changed(name: str, **more: Any) -> tool.CellArgs:
    raw = tool._example("two_arms").model_dump(mode="json", exclude={"example"})
    for p in raw["parts"]:
        if p["name"] == name:
            p.update(more)
    return tool.CellArgs.model_validate(raw)


@pytest.mark.parametrize(
    ("name", "more", "why"),
    [
        ("column A", {"goal": [-0.07, 0, 0.30]}, "base plate"),
        ("pin 1", {"start": [-0.6, 0.75, 0.17]}, "left tray"),
        ("pin 1", {"goal": [0, 0.3, 0.26]}, "table"),
        ("pin 1", {"goal": [0, 0.9, -0.04]}, "below the floor"),
    ],
)
def test_impossible_layouts_are_refused_by_name(name: str, more: Any, why: str) -> None:
    with pytest.raises(ValueError, match=why):
        tool._cell(_changed(name, **more))


def test_a_part_left_in_mid_air_is_noted() -> None:
    d, text = tool._cell(_changed("pin 1", goal=[0, 0.30, 0.42]))
    assert any("pin 1" in n and "120 mm" in n for n in d["notes"]) and "Note: " in text
    d, _ = tool._cell(tool.CellArgs(example="scara_pair"))
    assert d["notes"] == []


def test_the_first_link_counts_except_where_it_is_bolted_down() -> None:
    rb = arm.preset("six_axis")
    q = np.radians([[0, -20, 40, 0, 40, 0]])
    bar = Box(np.array([0, 0, 0.3]), np.array([0.025, 1.5, 0.025]))
    assert Scene(rb, [bar]).outside(q)[0] < 0
    under = Box(np.array([0, 0, -0.1]), np.array([0.4, 0.4, 0.1]))
    assert Scene(rb, [under]).outside(q)[0] > 0
    ask = {"robot": {"model": "six_axis"}, "start": [0, -20, 40, 0, 40, 0],
           "end": [60, -20, 40, 0, 40, 0],
           "obstacles": [{"centre": [0, 0, 0.3], "size": [0.05, 3, 0.05]}]}  # fmt: skip
    with pytest.raises(ValueError, match="start"):
        tool._plan(tool.PlanArgs.model_validate(ask))


def _slide(more: str) -> str:
    return (
        '<robot name="r"><link name="a"/><link name="b"/><link name="c"/>'
        f'<joint name="s" type="prismatic"><parent link="a"/><child link="b"/>{more}</joint>'
        '<joint name="t" type="revolute"><origin xyz="0.3 0 0"/><parent link="b"/>'
        '<child link="c"/><limit lower="-1" upper="1" velocity="1"/></joint></robot>'
    )


def test_huge_input_is_refused_before_it_is_calculated() -> None:
    with pytest.raises(ValueError, match="too far"):
        arm.from_urdf(_slide('<limit lower="-1e5" upper="1e5" velocity="1"/>'))
    slow = {"robot": {"dh": [{"a": 0.5, "speed": 0.001}, {"a": 0.5, "speed": 0.001}]},
            "start": [-60, 0], "end": [60, 30], "floor": False}  # fmt: skip
    with pytest.raises(ValueError, match="too long to calculate"):
        tool._plan(tool.PlanArgs.model_validate(slow))
    far = {"robot": {"dh": [{"kind": "prismatic", "lower": -1000, "upper": 1000, "a": 0.1}]},
           "end": [1000]}  # fmt: skip
    with pytest.raises(ValueError, match="20 m"):
        tool._trajectory(tool.TrajectoryArgs.model_validate(far))
    bare = {"robot": {"dh": [{"kind": "revolute"}]}, "end": [30]}
    with pytest.raises(ValueError, match="no length"):
        tool._plan(tool.PlanArgs.model_validate(bare))


def test_a_calculation_ends_at_its_limit_and_when_it_is_cancelled() -> None:
    t = time.monotonic()
    with pytest.raises(budget.TooLong, match="too long"), budget.limit(0.5):
        tool._cell(tool.CellArgs(example="two_arms"))
    assert time.monotonic() - t < 2
    with pytest.raises(budget.TooLong, match="cancelled"), budget.limit(60, lambda: True):
        arm.workspace(arm.preset("scara"))
    budget.check()  # nothing is left behind


@pytest.mark.parametrize(
    "text",
    [
        "inverse kinematics of puma at 0.5 0.2 0.4 degrees",
        "forward kinematics of a puma at 1 2 3 4 5 6 m",
        "assembly cell with two gantry robots",
    ],
)
def test_units_that_do_not_fit_go_to_the_planner(text: str) -> None:
    assert _robot(text) is None


def test_a_flat_arm_can_be_given_by_its_link_lengths() -> None:
    from vector.tools import robotics as T

    spec = T.RobotSpec(planar_links_m=[0.3, 0.25])
    d, _ = T._kinematics(T.KinematicsArgs(robot=spec, q=[30, 45]))
    a, b = math.radians(30), math.radians(75)
    want = [0.3 * math.cos(a) + 0.25 * math.cos(b), 0.3 * math.sin(a) + 0.25 * math.sin(b)]
    assert list(d["position_m"])[:2] == pytest.approx(want, abs=1e-9)
    reach, _ = T._workspace(T.WorkspaceArgs(robot=spec))
    assert reach["max_reach_m"] == pytest.approx(0.55, abs=0.01)
    with pytest.raises(ValueError, match="exactly one"):
        T.RobotSpec(model="planar2", planar_links_m=[0.3, 0.25])
