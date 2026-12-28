"""Detailed designs (Directive #5 B1): the desktop 6-axis arm, its checks and the tool."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("cadquery")

from vector.forge.designs import arm6, bounded
from vector.forge.designs.check import clashes, sweep


@pytest.fixture(scope="module")
def arm():
    return arm6.build({})


@pytest.mark.parametrize("name", ["arm6", "enclosure", "walker"])
def test_only_equal_solids_share_a_mesh(name: str) -> None:
    """The studio draws the first solid of a key for every part with that key."""
    import importlib

    design = importlib.import_module(f"vector.forge.designs.{name}").build({})
    first: dict[str, tuple[Any, float, Any]] = {}
    for p in design.parts:
        if p.local is None or not p.mesh_key:
            continue
        kept = first.get(p.mesh_key)
        if kept is None:
            first[p.mesh_key] = (p.local, p.local.Volume(), p.local.Center())
        elif not kept[0].isSame(p.local):
            assert p.local.Volume() == pytest.approx(kept[1], rel=1e-9), p.name
            assert (p.local.Center() - kept[2]).Length < 1e-6, p.name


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


@pytest.mark.parametrize(
    "size",
    [
        {},
        {"upper_arm_length": 160, "forearm_length": 185, "arm_width": 30},
        {"upper_arm_length": 320, "forearm_length": 315, "arm_width": 56},
    ],
)
def test_parts_of_one_link_of_the_arm_do_not_cut_each_other(size: dict[str, float]) -> None:
    """The sweep compares links that move against each other; this one the rest, screws too:
    each has its hole. Cables lie 0.1 mm deep in the link, their clips 1 mm."""
    import itertools

    design = arm6.build(size)
    parts = [
        (p, p.shape.BoundingBox()) for p in design.parts if not p.name.startswith("cable_clip")
    ]
    for (p, a), (q, b) in itertools.combinations(parts, 2):
        if p.link != q.link or p.name.split("/")[0] == q.name.split("/")[0]:
            continue
        if all(
            getattr(a, f"{k}min") < getattr(b, f"{k}max")
            and getattr(b, f"{k}min") < getattr(a, f"{k}max")
            for k in "xyz"
        ):
            seat = 30.0 if "cable" in p.name + q.name or "hose" in p.name + q.name else 1.0
            assert p.shape.intersect(q.shape).Volume() < seat, (p.name, q.name)


def test_every_joint_of_the_arm_has_an_axle_from_link_to_link(arm) -> None:
    solid = {p.name: p.shape for p in arm.parts}
    for axle, holds, motor in (
        ("J1_axle", "turret", "J1_motor"), ("J2_axle", "upper_arm", "J2_motor"),
        ("J3_axle", "forearm", "J3_motor"), ("J4_axle", "wrist_yoke", "J4_motor"),
        ("wrist_body", "wrist_body", "J5_motor"),
    ):  # fmt: skip
        assert solid[axle].distance(solid[holds]) < 0.06, axle
        shaft = next(p for p in arm.parts if p.name.startswith(motor) and "shaft" in p.name)
        assert solid[axle].distance(shaft.shape) < 0.11, axle


def test_every_cable_of_the_arm_ends_in_a_gland_on_a_solid(arm) -> None:
    solid = {p.name: p for p in arm.parts}
    for n in (1, 2, 3, 4):
        for end in (1, 2):
            gland = solid[f"link{n}_cable_gland_{end}"]
            gap = min(
                gland.shape.distance(p.shape)
                for p in arm.parts
                if p.link == gland.link and "cable" not in p.name
            )
            assert gap < 0.05, gland.name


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


def test_library_instances_mesh_once_and_match_their_placed_solids() -> None:
    import vector.forge.catalog  # noqa: F401  (loads the op modules in the right order)
    from vector.forge.library.build import face_mesh
    from vector.forge.ops.design import _transform_mesh

    design = arm6.build({})
    inst = [p for p in design.parts if p.local is not None]
    assert len(inst) >= 60
    assert len({p.mesh_key for p in inst}) < len(inst) / 2  # copies share one tessellation
    for p in inst:
        pos, _, _ = _transform_mesh(face_mesh(p.local, 0.12, 0.35), p.placement)
        bb = p.shape.BoundingBox()
        xs, ys, zs = pos[0::3], pos[1::3], pos[2::3]
        for lo, hi, vals in (
            (bb.xmin, bb.xmax, xs),
            (bb.ymin, bb.ymax, ys),
            (bb.zmin, bb.zmax, zs),
        ):
            assert abs(min(vals) - lo) < 0.6, p.name
            assert abs(max(vals) - hi) < 0.6, p.name


def test_background_render_job_runs_once_and_reports(tmp_path: Path) -> None:
    import asyncio

    asyncio.run(_background(tmp_path))


async def _background(tmp_path: Path) -> None:
    import asyncio

    from vector.tools.forge import ForgeService
    from vector.tools.models import ToolError

    svc = ForgeService(tmp_path)
    if svc.runner is None:
        pytest.skip("the forge extra is not installed")
    gate = asyncio.Event()

    class FakeRunner:
        async def run(self, op: str, args: dict, profile: str, job: str | None = None) -> dict:
            assert (op, profile) == ("design.render", "render_long")
            await gate.wait()
            return {
                "ok": True,
                "job": job,
                "result": {"render": {"frames": 2}},
                "artifacts": [{"name": "arm6_turntable.mp4"}],
            }

    svc.runner = FakeRunner()  # type: ignore[assignment]
    job = svc.start_background("design.render", {"mode": "turntable"}, "render_long")
    assert svc.background[job]["status"] == "running"
    with pytest.raises(ToolError):
        svc.start_background("design.render", {}, "render_long")
    gate.set()
    for _ in range(50):
        await asyncio.sleep(0.01)
        if svc.background[job]["status"] != "running":
            break
    entry = svc.background[job]
    assert entry["status"] == "succeeded"
    assert entry["artifacts"] == ["arm6_turntable.mp4"]


def test_warm_spare_worker_is_used_isolated_and_stopped(tmp_path: Path) -> None:
    """A warm runner starts one spare after a job; the next job uses it; the spare still applies
    the job's limits after reading the request (the probe reports them); close stops it."""
    import vector.forge.catalog  # noqa: F401 - registers the operations before the runner
    from vector.forge.runner import ArtifactStore, ForgeRunner
    from vector.scientific.executor import WorkerExecutor

    async def go() -> None:
        runner = ForgeRunner(ArtifactStore(tmp_path / "a"), warm=True)
        ex = runner.executor
        first = await runner.run("_probe", {}, "standard")
        assert first["ok"] and ex.spares_used == 0
        for _ in range(100):  # the spare is started in the background after the job
            if len(ex._spares) == ex.spare_count:
                break
            await asyncio.sleep(0.05)
        assert len(ex._spares) == ex.spare_count
        spare_pid = ex._spares[0].proc.pid
        second = await runner.run("_probe", {}, "standard")
        assert second["ok"] and ex.spares_used == 1
        assert "address space" in second["isolation"]["memory"]
        assert "audit_hook" in second["isolation"]
        assert spare_pid not in WorkerExecutor.live_workers()
        for _ in range(100):
            if len(ex._spares) == ex.spare_count:
                break
            await asyncio.sleep(0.05)
        ex.warm()  # full already: nothing more is started
        assert not ex._tasks
        await ex.aclose()
        assert not ex._spares
        assert not WorkerExecutor.live_workers()

    asyncio.run(go())


def test_a_spare_still_starting_at_shutdown_is_stopped(tmp_path: Path) -> None:
    import vector.forge.catalog  # noqa: F401
    from vector.forge.runner import ArtifactStore, ForgeRunner
    from vector.scientific.executor import WorkerExecutor

    async def go() -> None:
        ex = ForgeRunner(ArtifactStore(tmp_path / "a"), warm=True).executor
        ex.warm()
        await ex.aclose()
        assert not ex._spares and ex._warming == 0 and not WorkerExecutor.live_workers()

    asyncio.run(go())


def test_cold_runner_keeps_no_spare(tmp_path: Path) -> None:
    import vector.forge.catalog  # noqa: F401
    from vector.forge.runner import ArtifactStore, ForgeRunner

    async def go() -> None:
        runner = ForgeRunner(ArtifactStore(tmp_path / "a"))
        assert (await runner.run("_probe", {}, "standard"))["ok"]
        await asyncio.sleep(0.2)
        assert not runner.executor._spares and not runner.executor._tasks

    asyncio.run(go())


def test_twin_model_carries_the_design_mass_and_saturates_without_a_gearbox(arm) -> None:
    """The studio's physics twin is this build: link masses sum to the design mass, servo torque
    limits come from the datasheets, and MuJoCo shows a bare stepper cannot hold the arm."""
    import numpy as np

    from vector.forge import catalog  # noqa: F401  (registers the operations first)
    from vector.forge.multibody import ModelSpec, build_mjcf
    from vector.forge.ops.design import part_masses, twin_model
    from vector.forge.ops.multibody import statics

    mujoco = pytest.importorskip("mujoco")
    tm = twin_model(arm)
    spec = ModelSpec.model_validate(tm["model"])
    total = sum(m for _, m in part_masses(arm)) / 1000
    assert sum(b.inertial.mass for b in spec.bodies if b.inertial) == pytest.approx(total, 1e-4)
    assert [a.joint for a in spec.actuators] == [j.name for j in arm.joints]
    j1 = next(a for a in spec.actuators if a.joint == "J1")
    assert j1.forcerange == pytest.approx((-0.55, 0.55))  # NEMA 17 holding torque, 55 N·cm
    # the inertia each joint carries, against MuJoCo's own inverse dynamics (unit acceleration)
    free = mujoco.MjModel.from_xml_string(build_mjcf(spec))
    fd = mujoco.MjData(free)
    mujoco.mj_forward(free, fd)
    rows = {row["joint"]: row for row in tm["links"] if row["joint"]}
    for k, name in enumerate(rows):
        with_acc, still = np.zeros(free.nv), np.zeros(free.nv)
        fd.qacc[:] = 0
        mujoco.mj_rne(free, fd, 1, still)
        fd.qacc[k] = 1
        mujoco.mj_rne(free, fd, 1, with_acc)
        carried = (with_acc - still)[k]
        assert rows[name]["axis_inertia_kg_m2"] == pytest.approx(carried, rel=1e-3)
    assert rows["J6"]["drive_has_gears"] and not rows["J1"]["drive_has_gears"]
    pose = {"J2": 45.0, "J3": -30.0}
    hold = statics(spec, pose)
    assert abs(hold["J2"]) > 1.0  # gravity torque well above one bare motor

    def settle(gear: float) -> tuple[float, float]:
        m = tm["model"] | {
            "actuators": [
                a
                | ({"forcerange": [x * gear for x in a["forcerange"]]} if "forcerange" in a else {})
                for a in tm["model"]["actuators"]
            ]
        }
        s = ModelSpec.model_validate(m)
        mm = mujoco.MjModel.from_xml_string(build_mjcf(s))
        d = mujoco.MjData(mm)
        for i, a in enumerate(s.actuators):
            d.ctrl[i] = np.radians(pose.get(a.joint, 0.0))
        for j, v in pose.items():
            d.qpos[mm.joint(j).qposadr[0]] = np.radians(v)
        for _ in range(2000):
            mujoco.mj_step(mm, d)
        k = mm.joint("J2").qposadr[0]
        return float(np.degrees(d.qpos[k]) - pose["J2"]), float(d.actuator_force[1])

    sag, tau = settle(1.0)
    assert abs(sag) > 10 and abs(tau) == pytest.approx(0.55, 1e-3)  # saturated: it falls
    sag, tau = settle(40.0)
    assert abs(sag) < 2 and tau == pytest.approx(hold["J2"], rel=0.05)  # held, τ = statics


@pytest.mark.parametrize(
    "sizes",
    [
        {"forearm_length": 185, "upper_arm_length": 160, "base_diameter": 104, "arm_width": 30},
        {"forearm_length": 185, "upper_arm_length": 320, "base_diameter": 170, "arm_width": 56},
        {"forearm_length": 315, "upper_arm_length": 160, "base_diameter": 170, "arm_width": 30},
    ],
)
def test_the_smallest_and_largest_arms_do_not_touch_themselves_at_rest(sizes) -> None:
    assert clashes(arm6.build(sizes), {}) == []


def test_the_ready_made_motion_is_cut_with_the_added_parts_in_place(tmp_path: Path) -> None:
    from vector.forge.catalog import JobContext
    from vector.forge.ops.design import op_motion
    from vector.tools.studio import _mounted

    ctx = JobContext(str(tmp_path), 60, lambda *_a, **_k: "")
    size = {"plate_size": 260}
    beside = _mounted(["rpi4"])
    got = op_motion({"params": size, "added": beside, "poses": 2}, ctx)
    assert got["motion"] == "pick_and_place" and got["frames"] == 2 and got["verified"]
    # beside the turning column, where the upper arm stands
    aside = {"host": "turret", "normal": (0, 0, 1), "centre": (0, 0, 215), "offset": (-40, -100, 0)}
    in_the_way = [{**beside[0], "mate": aside}]
    got = op_motion({"params": size, "added": in_the_way, "poses": 2}, ctx)
    assert not got["verified"] and got["checks"][0]["status"] == "failed"


def test_the_render_tool_can_be_the_first_thing_a_fresh_server_uses() -> None:
    import subprocess
    import sys

    subprocess.run(
        [sys.executable, "-c", "from vector.tools.forge import RenderArgs; RenderArgs()"],
        check=True,
        timeout=60,
    )


def test_parts_beside_the_tower_stand_on_the_plate_without_reaching_over_it() -> None:
    from vector.forge.added import AddedSpec, add_parts
    from vector.tools.studio import _mounted

    wide = ["rpi4", "nema17_34", "pack_4s_21700", "nema23_76"]
    design = arm6.build({"plate_size": 260})
    rows = add_parts(design, [AddedSpec.model_validate(x) for x in _mounted(wide)])
    assert [(r["status"], r["over_edge_mm"], r["overlaps"]) for r in rows] == [
        ("mated", 0.0, [])
    ] * 4
    assert all(r["mate"]["beside"] is None for r in rows)  # from here on an ordinary mate
    # on a small plate the board does reach over, and the build says how far
    small = arm6.build({"plate_size": 190})
    row = add_parts(small, [AddedSpec.model_validate(_mounted(["rpi4"])[0])])[0]
    assert row["over_edge_mm"] > 0 or row["overlaps"]


def test_a_warm_worker_builds_the_same_as_a_fresh_one(tmp_path) -> None:
    """Kept shapes and meshes must not change what a second build gives, whatever came between."""
    import vector.forge.catalog as catalog
    from vector.forge.ops.design import op_build

    def build(name: str, quality: str, **params: float) -> tuple[bytes, float]:
        folder = tmp_path / name
        folder.mkdir()
        ctx = catalog.JobContext(str(folder), 60.0, lambda *a, **k: "")
        out = op_build({"design": "arm6", "params": params, "quality": quality}, ctx)
        return (folder / out["files"]["glb"]).read_bytes(), out["mass_g"]

    first = build("first", "draft")
    build("other", "standard", upper_arm_length=250.0)
    assert build("again", "draft") == first


def test_no_cable_of_the_arm_is_bent_tighter_than_its_own_radius() -> None:
    from vector.forge.designs import arm6

    for params in ({}, {"upper_arm_length": 170.0, "arm_width": 56.0}):
        cables = [p for p in arm6.build(params).parts if p.name.endswith("_cable")]
        assert len(cables) == 4
        for p in cables:
            # a tube swept round too tight a bend loses volume against area times length
            ends = [f for f in p.shape.Faces() if f.geomType() == "PLANE"]
            sides = sum(f.Area() for f in p.shape.Faces() if f.geomType() != "PLANE")
            r = (ends[0].Area() / 3.141592653589793) ** 0.5
            assert p.shape.Volume() == pytest.approx(sides * r / 2, rel=1e-3), p.name


def test_a_spare_prepares_the_design_in_use_and_stops_when_it_is_needed(tmp_path: Path) -> None:

    from vector.forge import designs
    from vector.forge.ops import design as ops
    from vector.forge.runner import ArtifactStore, ForgeRunner

    asked = iter([False, False, False, True])
    ops._MESHES.clear()
    designs.warm("arm6", lambda: next(asked))
    assert len(ops._MESHES) <= 2  # it stopped after a few parts
    designs.warm("no_such_design")  # nothing to do, and nothing is imported by that name

    async def go() -> tuple[str, ...] | None:
        runner = ForgeRunner(ArtifactStore(tmp_path / "a"), warm=True)
        runner.executor.spare_count = 0
        await runner.run("design.build", {"design": "nope"})
        assert runner.executor.warm_args == ("--warm", "arm6")
        await runner.run("design.build", {"design": "enclosure", "params": {"no_such": 1}})
        return runner.executor.warm_args

    assert asyncio.run(go()) == ("--warm", "enclosure")
