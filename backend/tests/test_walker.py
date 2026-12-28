"""The four-legged showcase machine (Directive #5 B3): parts, struts, stance, motion, words."""

from __future__ import annotations

import itertools
import json
import math
from dataclasses import replace
from pathlib import Path

import pytest

pytest.importorskip("cadquery")

from vector.forge import ask, catalog  # noqa: F401  (registers the operations first)
from vector.forge.designs import Joint, walker
from vector.forge.designs.check import (
    at_time,
    clashes,
    link_poses,
    motion,
    pins_off,
    strut_lengths,
    struts_off,
)
from vector.forge.ops.design import twin_model
from vector.tools.forge import DesignArgs

LEGS = ("FL", "FR", "RL", "RR")


@pytest.fixture(scope="module")
def machine():
    return walker.build({})


def _all(side: float, swing: float, knee: float) -> dict[str, float]:
    return {f"{leg}{k}": v for leg in LEGS for k, v in ((1, side), (2, swing), (3, knee))}


def test_it_has_the_dense_hardware(machine) -> None:
    assert all(p.shape.isValid() for p in machine.parts)
    kinds = [p.kind for p in machine.parts]
    for word, least in (("spring", 4), ("vent", 8), ("rod", 4)):
        assert sum(word in k for k in kinds) >= least, word
    # body, horn and screws of a servo are parts of one instance
    assert len({p.name.split("/")[0] for p in machine.parts if p.library == "servo_rds3235"}) == 12
    assert len(machine.parts) > 400 and len(machine.struts) == 4


def test_struts_and_linkages_stay_together_over_the_motion(machine) -> None:
    keys = machine.motions[0]["keys"]
    for t in range(101):
        angles = at_time(keys, t / 10)
        assert not pins_off(machine, angles) and not struts_off(machine, angles)
    # the check does see a strut pulled out
    short = replace(machine, struts=[replace(s, longest=90.0) for s in machine.struts])
    assert len(struts_off(short, {})) == 4


def test_it_stands_on_four_feet(machine) -> None:
    from vector.forge.designs.kit import point

    assert len(machine.feet) == 4
    # each point is the middle of its rubber ball, and all four are equally high
    balls = {q.link: q.shape.BoundingBox() for q in machine.parts if q.kind.endswith("foot")}
    for link, at, r in machine.feet:
        box = balls[link]
        assert (box.zmin, (box.ymin + box.ymax) / 2) == pytest.approx((at[2] - r, at[1]), abs=0.1)
    assert max(q[1][2] for q in machine.feet) == pytest.approx(min(q[1][2] for q in machine.feet))

    def low(angles: dict[str, float]) -> list[float]:
        poses = link_poses(machine, angles)
        return sorted(point(poses[k], at)[2] for k, at, _ in machine.feet)

    crouch, step = low(_all(0, 15, 30)), low({"FL2": 14, "FL3": 30, "RR2": 14, "RR3": 30})
    assert crouch[3] - crouch[0] < 1e-6 and crouch[0] > low({})[0] + 20  # the body sinks by this
    assert step[1] == pytest.approx(low({})[0]) and step[2] > step[1] + 20  # two feet stay down


def test_standing_feet_keep_their_place(machine) -> None:
    """Crouching, rising and leaning: the body moves, the feet neither slide nor lift."""
    from vector.forge.designs.kit import point

    def feet(t: float) -> list[tuple[float, float, float]]:
        poses = link_poses(machine, at_time(machine.motions[0]["keys"], t))
        return [point(poses[link], at) for link, at, _ in machine.feet]

    start = feet(0.0)
    for t in (0.6, 1.2, 2.1, 2.6, 3.0, 8.5, 8.8, 9.4, 9.7):
        now = feet(t)
        shifts = [
            [a - b for a, b in zip(q, p, strict=True)] for q, p in zip(now, start, strict=True)
        ]
        for axis in range(3):  # all four alike: only the body moves
            values = [s[axis] for s in shifts]
            assert max(values) - min(values) < 0.6, (t, axis, values)
        assert max(abs(s[0]) for s in shifts) < 0.5


def test_the_motion_stays_inside_the_joints_at_every_size() -> None:
    limits = {"1": walker.OUTWARD, "2": walker.SWING, "3": walker.KNEE}
    base = {k: v[0] for k, v in walker.PARAMS.items()}
    for up in range(120, 151, 5):
        for low in range(135, 181, 5):
            size = {**base, "upper_leg": float(up), "lower_leg": float(low)}
            for key in walker.sequence(size)[0]["keys"]:
                for joint, angle in key["angles"].items():
                    lo, hi = limits[joint[-1]]
                    assert lo <= angle <= hi, (up, low, key["t"], joint, angle)


def test_parts_of_one_link_do_not_cut_each_other(machine) -> None:
    """The collision check compares links that move against each other; this one the rest."""
    screws = ("screw", "nut_", "washer")
    for link in ("base", "FL_hip", "FL_upper", "FL_lower"):
        parts = [
            (p, p.shape.BoundingBox())
            for p in machine.parts
            if p.link == link and not p.name.startswith(screws)
        ]
        for (p, a), (q, b) in itertools.combinations(parts, 2):
            if p.name.split("/")[0] == q.name.split("/")[0]:
                continue
            if all(
                getattr(a, f"{k}min") < getattr(b, f"{k}max")
                and getattr(b, f"{k}min") < getattr(a, f"{k}max")
                for k in "xyz"
            ):
                assert p.shape.intersect(q.shape).Volume() < 1.0, (p.name, q.name)


def test_strut_length_by_hand(machine) -> None:
    """Hip turn alone changes nothing; the knee turns one pin about the knee axis."""
    rest = strut_lengths(machine, {})
    assert strut_lengths(machine, _all(5, 10, 0)) == pytest.approx(rest)
    s = next(s for s in machine.struts if s.name.startswith("FL"))
    knee = next(j for j in machine.joints if j.name == "FL3")
    reach_a = math.dist((s.a[0], s.a[2]), (knee.origin[0], knee.origin[2]))
    reach_b = math.dist((s.b[0], s.b[2]), (knee.origin[0], knee.origin[2]))
    apart = math.hypot(s.a[0] - s.b[0], s.a[2] - s.b[2])
    between = math.acos((reach_a**2 + reach_b**2 - apart**2) / (2 * reach_a * reach_b))
    got = {strut_lengths(machine, {"FL3": v})[s.name] for v in (20.0, -20.0)}
    want = {
        math.hypot(
            math.sqrt(reach_a**2 + reach_b**2 - 2 * reach_a * reach_b * math.cos(between + v)),
            s.a[1] - s.b[1],
        )
        for v in (math.radians(20), math.radians(-20))
    }
    assert sorted(got) == pytest.approx(sorted(want), abs=1e-6)


def test_no_collision_at_the_ends_of_the_joints(machine) -> None:
    lo = {j.name: j.lower for j in machine.joints if not j.follows}
    hi = {j.name: j.upper for j in machine.joints if not j.follows}
    # both left legs and the body: the right side is a mirror image
    half = replace(machine, parts=[p for p in machine.parts if p.link[:2] not in ("FR", "RR")],
                   struts=[s for s in machine.struts if s.name[1] == "L"])  # fmt: skip
    for angles in (lo, hi):
        assert clashes(half, angles) == []
    got = motion(half, machine.motions[0]["keys"], [2.0, 5.0, 7.5])
    assert got["frames_with_clashes"] == 0, got["failures"]


def test_servos_hold_the_machine(machine) -> None:
    checks = walker.checks({k: v[0] for k, v in walker.PARAMS.items()}, 4600.0)
    assert checks and all(c["status"] == "passed" for c in checks), checks
    heavy = walker.checks({k: v[0] for k, v in walker.PARAMS.items()}, 12000.0)
    assert any(c["status"] == "failed" for c in heavy)


def test_the_twin_keeps_the_mass_of_the_struts(machine) -> None:
    file = twin_model(machine)
    names = {b["name"] for b in file["model"]["bodies"]}
    assert not any("spring" in n or "barrel" in n or "strutrod" in n for n in names)
    assert len(file["model"]["actuators"]) == 12


RIG = Path(__file__).parents[2] / "frontend/src/render3d/strutRig.json"


def test_the_browser_moves_struts_the_same_way(machine) -> None:
    """The file is read by the browser's test too: both must give these matrices."""
    joints = [j for j in machine.joints if j.name.startswith("FL")]
    strut = next(s for s in machine.struts if s.name.startswith("FL"))
    angles = {"FL1": 12.0, "FL2": -14.0, "FL3": 21.0}
    poses = link_poses(machine, angles)

    def joint(j: Joint) -> dict[str, object]:
        out = {"name": j.name, "parent": j.parent, "child": j.child, "origin": list(j.origin),
               "axis": list(j.axis), "lower_deg": j.lower, "upper_deg": j.upper}  # fmt: skip
        return out | ({"follows": {"joint": j.follows[0], "ratio": j.follows[1]}}
                      if j.follows else {})  # fmt: skip

    links = [strut.barrel, strut.rod, strut.spring]
    now = {
        "joints": [joint(j) for j in joints],
        "strut": {k: getattr(strut, k) for k in
                  ("name", "link_a", "link_b", "a", "b", "barrel", "rod", "spring", "seat_a",
                   "seat_b")},
        "angles": angles,
        "matrices": {k: [round(v, 9) for v in poses[k]] for k in links},
    }  # fmt: skip
    if not RIG.exists():
        RIG.write_text(json.dumps(now, indent=1) + "\n")
    kept = json.loads(RIG.read_text())
    assert kept["angles"] == angles
    for k in links:
        assert kept["matrices"][k] == pytest.approx(now["matrices"][k], abs=1e-6)


OPEN = {"design": "walker", "params": {}, "added": []}


@pytest.mark.parametrize(
    ("text", "studio", "want"),
    [
        ("Design a four-legged inspection machine", None, {}),
        ("صمم آلة بأربع أرجل", None, {}),
        ("make the upper legs 10 mm longer", OPEN, {"upper_leg": 140}),
        ("set the spring coils to 7", OPEN, {"spring_coils": 7}),
    ],
)
def test_words_build_it(text: str, studio, want: dict[str, float]) -> None:
    got = ask.read(text, studio)
    assert got is not None and got.arguments is not None, got
    DesignArgs(**got.arguments)
    base = {k: v[0] for k, v in walker.PARAMS.items()}
    assert got.arguments["design"] == "walker" and got.arguments["params"] == base | want
