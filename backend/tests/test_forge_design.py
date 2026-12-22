"""Detailed designs (Directive #5 B1): the desktop 6-axis arm, its checks and the tool."""

from __future__ import annotations

import pytest

pytest.importorskip("cadquery")

from vector.forge.designs import arm6, bounded
from vector.forge.designs.check import clashes, sweep


@pytest.fixture(scope="module")
def arm():
    return arm6.build({})


def test_the_arm_meets_the_b1_minimums(arm) -> None:
    instances = {p.name.split("/")[0] for p in arm.parts}
    fasteners = {
        p.name.split("/")[0]
        for p in arm.parts
        if p.library and p.library.startswith(("screw", "nut", "washer"))
    }
    motors = {
        p.name.split("/")[0]
        for p in arm.parts
        if p.library and p.library.split("_")[0] in ("nema14", "nema17", "servo")
    }
    assert len(arm.joints) == 6 and all(j.kind == "revolute" for j in arm.joints)
    assert len(instances) >= 40
    assert len(motors) == 6
    assert len(fasteners) >= 24
    assert all(p.shape.isValid() for p in arm.parts)
    names = {p.name for p in arm.parts}
    assert {"base_plate", "suction_bellows", "link2_cable"} <= names
    # every joint driven by a library actuator
    assert all(j.driver for j in arm.joints)


def test_parameters_are_bounded_and_rebuild_the_geometry() -> None:
    with pytest.raises(ValueError, match="upper_arm_length"):
        bounded({"upper_arm_length": 999}, arm6.PARAMS)
    with pytest.raises(ValueError, match="unknown parameter"):
        bounded({"nope": 1}, arm6.PARAMS)
    short = arm6.build({"upper_arm_length": 180})
    long = arm6.build({"upper_arm_length": 260})
    top = [max(p.shape.BoundingBox().zmax for p in d.parts) for d in (short, long)]
    assert top[1] - top[0] == pytest.approx(80.0, abs=0.5)


def test_zero_pose_and_joint_limits_are_interference_free(arm) -> None:
    assert clashes(arm, {}) == []
    for j in arm.joints:
        for a in (j.lower, j.upper):
            pose = {j.name: a}
            if arm.allowed(pose):
                assert clashes(arm, pose) == [], (j.name, a)


def test_coupled_limit_guards_the_folded_pose(arm) -> None:
    folded = {"J2": -80.0, "J3": -40.0}
    assert not arm.allowed(folded)
    assert clashes(arm, folded)  # the reason the coupled limit exists


def test_full_sweep_has_no_self_collision(arm) -> None:
    result = sweep(arm, step_deg=45.0, random_poses=3, corners=True)
    assert result["self_collisions"] == 0, result["failures"]
    assert result["poses"] > 25
