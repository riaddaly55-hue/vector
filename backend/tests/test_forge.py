"""Forge foundation, materials database and parametric CAD (Directive #4, capabilities 1 and 7).

CAD tests run the real OpenCascade kernel in the isolated forge worker; they are skipped when
the ``forge`` extra is not installed (the base CI image).
"""

from __future__ import annotations

import asyncio
import importlib.util
import math
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from vector.forge import materials
from vector.forge.cad_spec import AssemblySpec, PartSpec
from vector.forge.runner import ArtifactStore, ForgeRunner
from vector.forge.templates import robot_arm, two_bar_linkage

HAS_CAD = importlib.util.find_spec("cadquery") is not None
cad = pytest.mark.skipif(not HAS_CAD, reason="forge extra (CadQuery) not installed")


def run(runner: ForgeRunner, op: str, args: dict[str, Any], profile: str = "standard") -> Any:
    return asyncio.run(runner.run(op, args, profile))  # type: ignore[arg-type]


@pytest.fixture
def runner(tmp_path: Path) -> ForgeRunner:
    return ForgeRunner(ArtifactStore(tmp_path / "artifacts"))


# ---- materials ------------------------------------------------------------------------------


def test_every_material_names_a_known_source_and_has_sane_values() -> None:
    mats = materials.all_materials()
    assert len(mats) >= 45
    assert len({m.id for m in mats}) == len(mats)
    for m in mats:
        assert m.source in materials.SOURCES, m.id
        assert 50 <= m.density_kg_m3 <= 20_000, m.id
        if m.yield_strength_mpa and m.ultimate_strength_mpa:
            assert m.yield_strength_mpa <= m.ultimate_strength_mpa * 1.0001, m.id
        if m.poisson is not None:
            assert 0 < m.poisson < 0.5, m.id
    assert materials.get("Titanium").id == "ti6al4v"  # type: ignore[union-attr]
    assert materials.get("nope") is None


def test_ashby_ranking_matches_the_textbook_order_for_a_light_stiff_beam() -> None:
    """Ashby: for a light, stiff beam (E^1/2/rho) CFRP beats aluminium, which beats steel."""
    r = materials.select("stiff_light_beam", categories=["metal", "composite"], limit=50)
    order = [x["id"] for x in r["ranked"]]
    assert order.index("cfrp-qi") < order.index("al6061-t6") < order.index("steel-4130")
    al = next(x for x in r["ranked"] if x["id"] == "al6061-t6")
    assert al["index"] == pytest.approx(math.sqrt(68.9) / 2700)


def test_selection_screens_by_limits_and_says_why() -> None:
    r = materials.select("strong_light_tie", minimum={"max_service_c": 300}, limit=50)
    assert all(materials.get(x["id"]).max_service_c >= 300 for x in r["ranked"])  # type: ignore[union-attr,operator]
    assert any("max_service_c" in x["reason"] for x in r["screened_out"])


# ---- specs ----------------------------------------------------------------------------------


def test_specs_reject_code_like_selectors_and_bad_trees() -> None:
    with pytest.raises(ValidationError):
        PartSpec.model_validate(
            {
                "features": [
                    {"op": "box", "x": 1, "y": 1, "z": 1},
                    {"op": "fillet", "radius": 0.1, "edges": "__import__('os')"},
                ]
            }
        )
    base = two_bar_linkage()
    base["instances"].append(dict(base["instances"][1], name="extra", parent="missing"))
    with pytest.raises(ValidationError):
        AssemblySpec.model_validate(base)
    AssemblySpec.model_validate(two_bar_linkage())  # the templates themselves are valid
    AssemblySpec.model_validate(robot_arm())


# ---- worker ---------------------------------------------------------------------------------


def test_a_solver_out_of_time_is_ended_and_says_so(tmp_path: Path) -> None:
    code = """
import os
from vector.forge import worker as w
w._JOB_DIR[0] = os.getcwd()
w.arm((), {})
w._SOLVER_PATHS["sleep"] = os.path.realpath("/bin/sleep")
w._SOLVER_REAL.add(w._SOLVER_PATHS["sleep"])
try:
    w.run_solver("sleep", ["30"], 0.3)
except w.SolverError as exc:
    print(exc.code)
try:
    os.kill(os.getppid(), 0)
except PermissionError:
    print("refused")
"""
    done = subprocess.run(  # noqa: S603 - fixed code
        [sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True, timeout=20
    )
    assert done.stdout.split() == ["solver_timeout", "refused"], done.stderr


def test_worker_isolation_probe(runner: ForgeRunner) -> None:
    out = run(runner, "_probe", {}, "quick")
    assert out["ok"], out
    probe = out["result"]["probe"]
    assert probe["socket"].startswith("refused")
    assert probe["write_outside_job"].startswith("refused")
    assert probe["write_inside_job"] == "allowed"
    assert probe["other_process"].startswith("refused")


def test_unknown_operation_is_refused(runner: ForgeRunner) -> None:
    out = run(runner, "os.system", {}, "quick")
    assert not out["ok"] and out["error"]["code"] == "unknown_operation"


@cad
def test_box_and_cylinder_match_closed_forms(runner: ForgeRunner) -> None:
    box = {
        "name": "b",
        "density_kg_m3": 1000,
        "features": [{"op": "box", "x": 40, "y": 20, "z": 10}],
    }
    out = run(runner, "cad.part", {"part": box, "exports": []})
    mp = out["result"]["mass_properties"]
    assert mp["volume_mm3"] == pytest.approx(8000, rel=1e-9)
    m = 8000e-9 * 1000
    ixx = m * ((20e-3) ** 2 + (10e-3) ** 2) / 12  # box about its centroid
    assert mp["inertia_kg_m2_about_com"][0][0] == pytest.approx(ixx, rel=1e-6)
    cyl = {
        "name": "c",
        "material": "steel-4130",
        "features": [{"op": "cylinder", "radius": 10, "height": 50}],
    }
    out = run(runner, "cad.part", {"part": cyl, "exports": []})
    mp = out["result"]["mass_properties"]
    assert mp["volume_mm3"] == pytest.approx(math.pi * 100 * 50, rel=1e-6)
    izz = 0.5 * mp["mass_kg"] * (10e-3) ** 2
    assert mp["inertia_kg_m2_about_com"][2][2] == pytest.approx(izz, rel=1e-5)
    assert out["result"]["verified"], out["result"]["checks"]


@cad
def test_plate_with_holes_and_fillets_is_exact_and_exports(
    runner: ForgeRunner, tmp_path: Path
) -> None:
    part = {
        "name": "plate",
        "material": "al6061-t6",
        "features": [
            {"op": "box", "x": 120, "y": 80, "z": 6},
            {"op": "hole", "diameter": 8, "points": [[-30, -30], [30, -30], [-30, 30], [30, 30]]},
            {"op": "fillet", "radius": 5, "edges": "|Z"},
        ],
    }
    out = run(runner, "cad.part", {"part": part, "exports": ["step", "stl", "3mf"]})
    res = out["result"]
    exact = 120 * 80 * 6 - 4 * math.pi * 16 * 6 - 4 * (25 - math.pi * 25 / 4) * 6
    assert res["mass_properties"]["volume_mm3"] == pytest.approx(exact, rel=1e-9)
    assert res["verified"], res["checks"]
    names = {a["name"] for a in out["artifacts"]}
    assert names == {"plate.step", "plate.stl", "plate.3mf"}
    job = out["job"]
    assert runner.artifacts.path(job, "plate.step") is not None
    assert runner.artifacts.path(job, "../plate.step") is None
    assert res["mesh"]["triangles"] > 0


@cad
def test_features_revolve_loft_sweep_shell_pattern(runner: ForgeRunner) -> None:
    part = {
        "name": "mix",
        "features": [
            {"op": "box", "x": 40, "y": 40, "z": 30},
            {"op": "shell", "thickness": -2, "faces": ">Z"},
            {
                "op": "pattern",
                "kind": "polar",
                "count": 4,
                "mode": "cut",
                "tool": [
                    {"op": "cylinder", "radius": 3, "height": 50, "axis": "X", "centered": True}
                ],
            },
        ],
    }
    out = run(runner, "cad.part", {"part": part, "exports": []})
    assert out["ok"], out
    assert out["result"]["verified"], out["result"]["checks"]
    # open box: 40x40x30 minus the 36x36x28 cavity, minus one r=3 hole through each 2 mm wall
    # (the polar copies at 0/180 and 90/270 deg overlap, so 4 wall holes of pi*r^2*t each)
    expected = 40 * 40 * 30 - 36 * 36 * 28 - 4 * math.pi * 9 * 2
    assert out["result"]["mass_properties"]["volume_mm3"] == pytest.approx(expected, rel=1e-6)
    loft = {
        "name": "transition",
        "features": [
            {
                "op": "loft",
                "sections": [
                    {"profile": {"kind": "rect", "width": 40, "height": 40}, "offset": 0},
                    {"profile": {"kind": "circle", "radius": 12}, "offset": 30},
                ],
            }
        ],
    }
    out = run(runner, "cad.part", {"part": loft, "exports": []})
    assert out["result"]["verified"], out["result"]["checks"]
    v = out["result"]["mass_properties"]["volume_mm3"]
    assert math.pi * 144 * 30 < v < 1600 * 30  # between the end sections' prisms
    rev = {
        "name": "ring",
        "features": [
            {
                "op": "revolve",
                "profile": {"kind": "polyline", "points": [[20, 0], [25, 0], [25, 10], [20, 10]]},
            }
        ],
    }
    out = run(runner, "cad.part", {"part": rev, "exports": []})
    assert out["result"]["mass_properties"]["volume_mm3"] == pytest.approx(
        math.pi * (25**2 - 20**2) * 10, rel=1e-6
    )
    spring = {
        "name": "spring",
        "features": [
            {
                "op": "sweep",
                "profile": {"kind": "circle", "radius": 1},
                "path": {"kind": "helix", "pitch": 8, "height": 32, "radius": 10},
            }
        ],
    }
    out = run(runner, "cad.part", {"part": spring, "exports": []})
    v = out["result"]["mass_properties"]["volume_mm3"]
    wire = math.pi * 1**2 * 4 * math.hypot(2 * math.pi * 10, 8)  # area x helix length
    assert v == pytest.approx(wire, rel=0.02)


@cad
def test_failed_feature_is_reported_not_crashing(runner: ForgeRunner) -> None:
    part = {
        "name": "x",
        "features": [{"op": "box", "x": 10, "y": 10, "z": 2}, {"op": "fillet", "radius": 5}],
    }
    out = run(runner, "cad.part", {"part": part, "exports": []})
    assert not out["ok"] and out["error"]["code"] == "feature_failed"


@cad
def test_two_bar_linkage_is_interference_free_over_its_range(runner: ForgeRunner) -> None:
    out = run(runner, "cad.assembly", {"assembly": two_bar_linkage(), "sweep_samples": 5})
    res = out["result"]
    assert res["verified"], [c for c in res["checks"] if c["status"] != "passed"]
    assert {a["name"] for a in out["artifacts"]} == {"two_bar_linkage.step"}
    total = sum(p["mass_properties"]["mass_kg"] for p in res["parts"].values())
    assert res["mass_properties"]["mass_kg"] == pytest.approx(total)
    (sweep,) = res["joint_ranges"]
    assert sweep["joint"] == "bar_b" and all(s["clear"] for s in sweep["samples"])
    bar_b = next(j for j in res["joints"] if j["child"] == "bar_b")
    assert bar_b["type"] == "revolute" and bar_b["upper"] == 150.0


@cad
def test_robot_arm_three_joint_chain(runner: ForgeRunner) -> None:
    out = run(runner, "cad.assembly", {"assembly": robot_arm(), "sweep_samples": 3})
    res = out["result"]
    assert res["verified"], [c for c in res["checks"] if c["status"] != "passed"]
    assert {r["joint"] for r in res["joint_ranges"]} == {"turret", "upper_arm", "forearm"}
    assert all(s["clear"] for r in res["joint_ranges"] for s in r["samples"])
    assert len(res["parts"]) == 5


@cad
def test_interference_is_detected(runner: ForgeRunner) -> None:
    spec = two_bar_linkage()
    pin = next(i for i in spec["instances"] if i["name"] == "pin")
    pin["part"]["features"][0]["radius"] = 6  # larger than the 8 mm bore: presses into bar_b
    out = run(runner, "cad.assembly", {"assembly": spec, "sweep_samples": 0})
    hits = out["result"]["interference"][0]["overlaps"]
    assert any({h["a"], h["b"]} == {"pin", "bar_b"} for h in hits)
    assert not out["result"]["verified"]
    # the oversized pin also presses into its own parent: parent-child pairs are compared
    assert any({h["a"], h["b"]} == {"pin", "bar_a"} for h in hits)


@cad
def test_overlapping_parent_and_child_are_not_called_clear(runner: ForgeRunner) -> None:
    """Coplanar bars (bar_b's joint moved onto bar_a's plane) overlap along their length."""
    spec = two_bar_linkage()
    bar_b = next(i for i in spec["instances"] if i["name"] == "bar_b")
    bar_b["joint"]["origin"] = [bar_b["joint"]["origin"][0], 0.0, 0.0]
    out = run(runner, "cad.assembly", {"assembly": spec, "sweep_samples": 5})
    res = out["result"]
    assert not res["verified"]
    hits = res["interference"][0]["overlaps"]
    assert any({h["a"], h["b"]} == {"bar_a", "bar_b"} for h in hits)
    (sweep,) = res["joint_ranges"]
    assert not all(s["clear"] for s in sweep["samples"])


@cad
def test_assembly_centroid_matches_opencascade_placement(runner: ForgeRunner) -> None:
    out = run(runner, "cad.assembly", {"assembly": robot_arm(), "sweep_samples": 0})
    chk = next(c for c in out["result"]["checks"] if c["name"] == "assembly_centroid")
    assert chk["status"] == "passed", chk


def test_check_pose_outside_joint_limits_is_refused() -> None:
    from vector.forge.cad_spec import AssemblySpec

    spec = two_bar_linkage()
    spec["check_poses"] = [{"bar_b": 170.0}]
    with pytest.raises(ValueError, match="outside the joint limits"):
        AssemblySpec.model_validate(spec)


def test_artifact_store_evicts_oldest_jobs_and_refuses_links(tmp_path: Path) -> None:
    import os
    import time as _t

    from vector.forge.runner import ArtifactStore

    store = ArtifactStore(tmp_path / "store", max_total_mb=1)
    work = tmp_path / "work"
    work.mkdir()
    (work / "a.stl").write_bytes(b"x" * 600_000)
    first = store.keep("fj_" + "1" * 16, str(work), ["a.stl"], 10, {})
    assert first[0]["bytes"] == 600_000
    _t.sleep(0.01)
    store.keep("fj_" + "2" * 16, str(work), ["a.stl"], 10, {})
    # the second job did not fit next to the first: the oldest job was removed
    assert not (tmp_path / "store" / ("fj_" + "1" * 16)).exists()
    assert store.usage_bytes() <= 1024 * 1024
    outside = tmp_path / "secret.txt"
    outside.write_text("owner data")
    os.link(outside, work / "b.csv")
    kept = store.keep("fj_" + "3" * 16, str(work), ["b.csv"], 10, {})
    assert kept == [] and not (tmp_path / "store" / ("fj_" + "3" * 16) / "b.csv").exists()


def test_frontend_fixtures_match_the_engine() -> None:
    """The HUD fixtures hold the engine's transforms; regenerate: python tests/forge_fixtures.py"""
    import json

    np = pytest.importorskip("numpy")  # forge extra; the base CI job does not install it

    from tests.forge_fixtures import FRONTEND, fixtures

    for name, fresh in fixtures().items():
        stored = json.loads((FRONTEND / name).read_text())
        assert stored["joints"] == fresh["joints"], name
        for a, b in zip(stored["instances"], fresh["instances"], strict=True):
            assert np.allclose(a["transform"], b["transform"], atol=1e-9), name
        for k, m in fresh["pose2"]["transforms"].items():
            assert np.allclose(stored["pose2"]["transforms"][k], m, atol=1e-9), (name, k)


def test_solver_jobs_reserve_twice_their_memory(tmp_path: Path) -> None:
    """Security audit: ccx inherits the worker's address-space limit, so an FEA job reserves
    2 x memory_mb against the aggregate budget (one FEA at a time beside a CAD job)."""
    runner = ForgeRunner(ArtifactStore(tmp_path / "a"))
    seen: list[Any] = []

    async def fake(request: dict[str, Any], limits: Any) -> dict[str, Any]:
        seen.append(limits)
        return {"ok": True, "outputs": []}

    runner.executor.run = fake  # type: ignore[method-assign]
    asyncio.run(runner.run("fea.solve", {}, "standard"))
    asyncio.run(runner.run("cad.part", {}, "standard"))
    assert seen[0].reserve_memory_mb == 2 * seen[0].memory_mb
    assert seen[1].reserve_memory_mb is None
    assert runner.executor.aggregate_memory_mb is not None
    assert 2 * seen[0].reserve_memory_mb > runner.executor.aggregate_memory_mb
