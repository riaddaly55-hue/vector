"""Forge foundation, materials database and parametric CAD (Directive #4, capabilities 1 and 7).

CAD tests run the real OpenCascade kernel in the isolated forge worker; they are skipped when
the ``forge`` extra is not installed (the base CI image).
"""

from __future__ import annotations

import asyncio
import importlib.util
import math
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
