"""The opening panel enclosure (Directive #5 B2): panels, gaps, linkages, servos, words, twin."""

from __future__ import annotations

import itertools
import math
from dataclasses import replace

import pytest

pytest.importorskip("cadquery")

from vector.forge import ask, catalog  # noqa: F401  (registers the operations first)
from vector.forge.designs import enclosure
from vector.forge.designs.check import at_time, clashes, motion, pins_off
from vector.forge.multibody import ModelSpec, build_mjcf
from vector.forge.ops.design import (
    _driver_torque_nm,
    _linkage_checks,
    holding_torque,
    part_masses,
    part_props,
    twin_model,
)
from vector.tools.forge import DesignArgs


@pytest.fixture(scope="module")
def box():
    return enclosure.build({})


def test_the_trims_are_open_frames(box) -> None:
    """Three windows with nothing in them or in front of them, and two bars between."""
    line = enclosure._Profile({"radius": 130.0, "dome_height": 165.0, "thickness": 3.0})
    trim = next(q.shape for q in box.parts if q.name == "petal_trim_1")
    lo = line.step(line.phi_of(enclosure.HINGE_Z + 24), 5)
    hi = line.step(enclosure.CROWN_AT * 0.80, -5)
    inner = [line.step(lo, 5.0), line.step(hi, -5.0)]

    def filled(share: float, y: float = 0.0) -> list[float]:
        """Depths in front of the wall at which there is material."""
        phi = inner[0] + (inner[1] - inner[0]) * share
        out = []
        for k in range(1, 40):
            r, z = line.at(phi, -k / 10)
            if trim.isInside((math.sqrt(r * r - y * y), y, z)):
                out.append(k / 10)
        return out

    for share in (1 / 6, 1 / 2, 5 / 6):
        assert filled(share) == [] and filled(share, 6.0) == []
        assert 1.6 <= max(filled(share, 10.8)) <= 1.8
    for share in (-0.04, 1 / 3, 2 / 3, 1.04):
        assert 1.6 <= max(filled(share)) <= 1.8
    assert len(trim.Solids()) == 1


def test_it_has_the_panels_servos_and_even_gaps(box) -> None:
    panels = {p.name: p.shape for p in box.parts if p.kind.endswith("_panel")}
    servos = {p.name.split("/")[0] for p in box.parts if p.library == "servo_mg90s"}
    assert len(panels) == 24 and len(servos) == 12
    assert sum(p.kind.endswith("servo_bracket") for p in box.parts) == 12
    assert all(p.shape.isValid() for p in box.parts)
    neighbours = [
        *((f"{k}_panel_1", f"{k}_panel_2") for k in ("plinth", "skirt", "petal", "crown")),
        *itertools.pairwise(f"{k}_panel_1" for k in ("plinth", "skirt", "petal", "crown")),
    ]
    for a, b in neighbours:
        assert panels[a].distance(panels[b]) == pytest.approx(1.5, abs=0.05), (a, b)


def test_two_neighbouring_sectors_open_without_a_collision(box) -> None:
    """The six sectors are copies, so two neighbours and the middle show every pair."""
    links = {"base"} | {k for k in box.links if any(k.startswith(f"{w}{i}") for w in
                                                    ("petal", "crown") for i in (1, 2))}  # fmt: skip
    pair = replace(box, parts=[p for p in box.parts if p.link in links])
    keys = box.motions[0]["keys"]
    got = motion(pair, keys, [1.4, 3.0, 4.4])
    assert got["frames_with_clashes"] == 0, got["failures"]
    assert got["frames_with_loose_pins"] == 0 and got["pins"] == 12
    # the check sees a collision: a crown turned into its own petal
    assert clashes(pair, {"P1": 60.0, "C1": -20.0})


def test_linkages_hold_together_and_a_wrong_crank_is_noticed(box) -> None:
    keys = box.motions[0]["keys"]
    assert all(not pins_off(box, at_time(keys, t / 10)) for t in range(101))
    wrong = replace(box, joints=[replace(j, follows=("P1", 0.97)) if j.name == "P1_crank" else j
                                 for j in box.joints])  # fmt: skip
    name, off = pins_off(wrong, {"P1": 72.0})[0]
    # crank and rod then stand 3 % of 72 degrees off, turned about the shaft of the servo
    a, (n, t), (sn, st) = math.radians(-72), enclosure.LUG, enclosure.CRANK_AXIS
    arm = math.hypot(n * math.cos(a) - t * math.sin(a) - sn, n * math.sin(a) + t * math.cos(a) - st)
    want = 2 * arm * math.sin(math.radians(72 * 0.03 / 2))
    assert name == "P1_pin" and off == pytest.approx(want, abs=0.002)
    assert _linkage_checks(wrong)[0]["status"] == "failed"


def test_servo_load_against_the_lever_arm(box) -> None:
    """Closed crown: the torque is weight times the horizontal way from the hinge."""
    crown = next(j for j in box.joints if j.name == "C1")
    carried = [(p, g) for p, g in part_masses(box) if p.link == "crown1"]
    x = sum(g * part_props(p)[1][0] for p, g in carried) - crown.origin[0] * sum(
        g for _, g in carried
    )
    by_hand = abs(x) * 1e-6 * 9.80665
    still = replace(box, motions=[{"keys": [{"t": 0.0, "angles": {}}, {"t": 1.0, "angles": {}}]}])
    got = holding_torque(still)["C1"]
    # crank and rod hang on the same servo; they weigh a few grams
    assert got == pytest.approx(by_hand, abs=0.001) and by_hand > 0.003
    worst = max(holding_torque(box).values())
    assert worst < 0.5 * (_driver_torque_nm("servo_mg90s") or 0)


def test_the_twin_opens_through_its_linkages(box) -> None:
    mujoco = pytest.importorskip("mujoco")
    file = twin_model(box)
    rows = {r["joint"]: r for r in file["links"] if r["joint"]}
    model = file["model"]
    assert len(model["connects"]) == 12 and len(model["actuators"]) == 12
    for b in model["bodies"]:
        j = b.get("joint")
        if j and rows[j["name"]]["driver"]:  # as the studio does
            j["armature"] = rows[j["name"]]["drive_inertia_kg_m2"]
    for a in model["actuators"]:
        r = rows[a["joint"]]
        a["kv"] = 2 * math.sqrt(a["kp"] * (r["axis_inertia_kg_m2"] + r["drive_inertia_kg_m2"]))
    m = mujoco.MjModel.from_xml_string(build_mjcf(ModelSpec.model_validate(model)))
    d = mujoco.MjData(m)
    keys = box.motions[0]["keys"]
    at = {n: m.jnt_qposadr[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, n)] for n in rows}
    worst = 0.0
    while d.time < 5.0:
        want = at_time(keys, d.time)
        d.ctrl[:] = [math.radians(want[a["joint"].split("_")[0]]) for a in model["actuators"]]
        mujoco.mj_step(m, d)
        # the panels have no drive of their own: only the push rods move them
        worst = max(worst, *(abs(math.degrees(d.qpos[at[n]]) - want[n]) for n in want))
    assert math.degrees(d.qpos[at["P1"]]) == pytest.approx(72.0, abs=1.0)
    assert worst < 3.0


OPEN = {"design": "enclosure", "params": {}, "added": []}


@pytest.mark.parametrize(
    ("text", "studio", "want"),
    [
        ("Design a transforming panel enclosure", None, {}),
        ("open the panel enclosure in the studio", None, {}),
        ("build a motorised enclosure with curved panels that open", None, {}),
        ("صمم حاوية بألواح متحركة", None, {}),
        ("افتح الحاوية ذات الألواح في الاستوديو", None, {}),
        ("I need a panel enclosure with a radius of 150 mm", None, {"radius": 150}),
        ("design a transforming panel enclosure", {"design": "arm6"}, {}),
        ("open the petals to 60 degrees", OPEN, {"petal_angle": 60}),
        ("make the gap 1.2 mm", OPEN, {"gap": 1.2}),
        ("make the dome 20 mm taller", OPEN, {"dome_height": 185}),
        ("make the dome 20 mm higher", OPEN, {"dome_height": 185}),
        ("make the dome 20 mm lower", OPEN, {"dome_height": 145}),
        ("اجعل القبة أخفض بمقدار 10 مم", OPEN, {"dome_height": 155}),
        ("اجعل القبة أعلى بمقدار 20 مم", OPEN, {"dome_height": 185}),
        ("make it silver and gold", OPEN, {"finish": 1}),
        ("اجعل الفراغ 1.2 مم", OPEN, {"gap": 1.2}),
    ],
)
def test_words_build_it(text: str, studio, want: dict[str, float]) -> None:
    got = ask.read(text, studio)
    assert got is not None and got.arguments is not None, got
    DesignArgs(**got.arguments)
    base = {k: v[0] for k, v in enclosure.PARAMS.items()}
    assert got.arguments["design"] == "enclosure" and got.arguments["params"] == base | want


@pytest.mark.parametrize(
    ("text", "studio"),
    [
        ("design an enclosure with a fan for 40 W", None),
        ("design a transforming panel enclosure of steel", None),
        ("design an opening panel enclosure with 30 panels", None),
        ("do not build the panel enclosure", None),
        ("what is a panel enclosure?", None),
        ("add 4 more panels", OPEN),
        ("make the forearm 230 mm", OPEN),
        ("set the petal angle to 40 mm", OPEN),  # asked again, nothing built
        ("make the panels 2 mm thick", OPEN),  # outside the range
        ("open the panels", OPEN),  # its motion, not a build
        ("close the panels", OPEN),
        ("how wide is the gap?", OPEN),
        ("how thick are the panels?", OPEN),
    ],
)
def test_words_that_build_nothing(text: str, studio) -> None:
    got = ask.read(text, studio)
    assert got is None or got.arguments is None, got


def test_the_planner_is_told_which_design_is_open() -> None:
    line = ask.context(OPEN)
    assert line is not None and "enclosure, with ALL params" in line and "petal_angle=72" in line
