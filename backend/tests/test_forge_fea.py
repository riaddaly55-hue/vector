"""3D FEA (Directive #4 capability 2): gmsh + CalculiX against closed-form textbook results.

Every case runs the real mesher and solver in the isolated forge worker. Skipped when the
``forge`` extra or the ``ccx`` binary is missing.
"""

from __future__ import annotations

import asyncio
import base64
import importlib.util
import math
import shutil
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from vector.forge.fea_spec import FeaSpec
from vector.forge.runner import ArtifactStore, ForgeRunner

HAS_FEA = (
    importlib.util.find_spec("cadquery") is not None
    and importlib.util.find_spec("gmsh") is not None
    and shutil.which("ccx") is not None
)
fea = pytest.mark.skipif(not HAS_FEA, reason="forge extra (CadQuery, gmsh) or ccx not installed")


@pytest.fixture
def runner(tmp_path: Path) -> ForgeRunner:
    return ForgeRunner(ArtifactStore(tmp_path / "artifacts"))


def solve(runner: ForgeRunner, spec: dict[str, Any]) -> dict[str, Any]:
    out = asyncio.run(runner.run("fea.solve", {"fea": spec}, "standard"))
    assert out["ok"], out.get("error")
    return out["result"]  # type: ignore[no-any-return]


def check(res: dict[str, Any], name: str) -> dict[str, Any]:
    return next(c for c in res["checks"] if c["name"] == name)


@fea
def test_cantilever_matches_beam_theory(runner: ForgeRunner) -> None:
    res = solve(runner, {"template": "cantilever"})
    assert res["verified"], [c for c in res["checks"] if c["status"] != "passed"]
    ref = res["reference"]
    # independent here as well: Timoshenko for a 200 x 20 x 20 mm steel-1018 beam, 1 kN tip load
    e, nu, p, length, b, h = 205_000.0, 0.29, 1000.0, 200.0, 20.0, 20.0
    i = b * h**3 / 12
    timo = p * length**3 / (3 * e * i) + p * length / (5 / 6 * e / (2 * (1 + nu)) * b * h)
    assert ref["expected"] == pytest.approx(timo, rel=1e-12)
    assert ref["computed"] == pytest.approx(timo, rel=0.02)
    assert ref["stress_computed_mpa"] == pytest.approx(75.0, rel=0.02)
    # peak away from the clamp: bending stress P (L - x) c / I at the reported location
    x = res["max_von_mises_away_at_mm"][0]
    assert res["max_von_mises_away_from_supports_mpa"] == pytest.approx(
        p * (length - x) * (h / 2) / i, rel=0.03
    )
    assert res["max_von_mises_at_support"] is True  # the clamped corner singularity is flagged
    assert res["support_reaction_n"][2] == pytest.approx(1000.0, rel=1e-6)
    assert check(res, "mesh_convergence")["status"] == "passed"
    disp = res["display"]
    assert disp["triangles"] > 0 and disp["von_mises_b64"] and disp["displacement_b64"]
    # the HUD draws the engine's own surface values: sizes agree and the drawn peaks are the
    # reported peaks (surface nodes carry the extremes of a cantilever)

    import numpy as np

    pos = np.frombuffer(base64.b64decode(disp["positions_b64"]), "<f4").reshape(-1, 3)
    idx = np.frombuffer(base64.b64decode(disp["indices_b64"]), "<u4")
    u = np.frombuffer(base64.b64decode(disp["displacement_b64"]), "<f4").reshape(-1, 3)
    vm = np.frombuffer(base64.b64decode(disp["von_mises_b64"]), "<f4")
    assert len(pos) == len(u) == len(vm) == disp["vertices"] and len(idx) == 3 * disp["triangles"]
    assert int(idx.max()) < disp["vertices"]
    assert float(np.linalg.norm(u, axis=1).max()) == pytest.approx(
        res["max_displacement_mm"], rel=1e-5
    )
    assert float(vm.max()) == pytest.approx(res["max_von_mises_mpa"], rel=1e-5)


@fea
def test_plate_with_hole_stress_concentration(runner: ForgeRunner) -> None:
    res = solve(runner, {"template": "plate_with_hole"})
    assert res["verified"], [c for c in res["checks"] if c["status"] != "passed"]
    w, d = 100.0, 20.0
    assert res["reference"]["expected"] == pytest.approx(2 + (1 - d / w) ** 3)
    assert abs(res["reference"]["difference_pct"]) < 5
    # the peak sits on the hole edge, across the load direction
    x, y, _ = res["max_von_mises_away_at_mm"]
    assert math.hypot(x, y) == pytest.approx(d / 2, abs=0.5)
    assert abs(x) < 2.0


@fea
def test_nafems_le1_elliptic_membrane(runner: ForgeRunner) -> None:
    """NAFEMS LE1 (R0015, 1990): σyy at point D (2000, 0) must reach the 92.7 MPa target.
    The elliptic faces also exercise the MeshAdapt surface path (Delaunay scrambles them)."""
    res = solve(runner, {"template": "nafems_le1"})
    assert res["verified"], [c for c in res["checks"] if c["status"] != "passed"]
    ref = res["reference"]
    assert ref["expected"] == 92.7 and ref["basis"] == "NAFEMS reference value"
    assert abs(ref["difference_pct"]) < 3
    assert check(res, "mesh_volume")["status"] == "passed"
    assert res["material"]["youngs_modulus_mpa"] == 210_000


@fea
def test_cantilever_first_bending_frequency(runner: ForgeRunner) -> None:
    res = solve(runner, {"template": "cantilever", "analysis": "modal", "modes": 4})
    assert res["verified"], [c for c in res["checks"] if c["status"] != "passed"]
    f = res["frequencies_hz"]
    assert len(f) == 4 and f[0] == pytest.approx(f[1], rel=1e-3)  # square section: y and z equal
    e, rho, length, h = 205_000.0, 7870e-12, 200.0, 20.0
    f1 = 1.8751041**2 / (2 * math.pi) * math.sqrt(e * h**2 / 12 / (rho * length**4))
    assert f[0] == pytest.approx(f1, rel=0.03)
    assert len(res["display"]["modes_b64"]) == 4


@fea
def test_thick_cylinder_pressure_matches_lame(runner: ForgeRunner) -> None:
    """A user part (quarter tube, symmetry supports, inner pressure): Lamé's thick-cylinder
    solution, plane stress (free ends). No template reference: the test does the comparison."""
    a, b, p, e, nu = 30.0, 50.0, 10.0, 205_000.0, 0.29
    spec = {
        "part": {
            "name": "tube_quarter",
            "material": "steel-1018",
            "features": [
                {"op": "extrude", "profile": {"kind": "circle", "radius": b}, "distance": 20},
                {
                    "op": "extrude",
                    "profile": {"kind": "circle", "radius": a},
                    "distance": 20,
                    "mode": "cut",
                },
                {
                    "op": "boolean",
                    "kind": "intersect",
                    "other": {
                        "features": [{"op": "box", "x": 100, "y": 100, "z": 20, "centered": False}]
                    },
                },
            ],
        },
        "supports": [
            {"faces": "<X", "dofs": "x"},
            {"faces": "<Y", "dofs": "y"},
            {"faces": "<Z", "dofs": "z"},
        ],
        "loads": [{"kind": "pressure", "faces": "%CYLINDER then <X", "value": p}],
        "mesh_size_mm": 4,
    }
    res = solve(runner, spec)
    assert res["verified"], [c for c in res["checks"] if c["status"] != "passed"]
    assert res["reference"] is None and "numerical checks only" in res["evidence"]
    hoop = p * (b * b + a * a) / (b * b - a * a)
    vm_inner = math.sqrt(hoop**2 + p**2 + hoop * p)  # sigma_r = -p, sigma_z = 0
    u_inner = a * p / e * ((1 - nu) * a * a + (1 + nu) * b * b) / (b * b - a * a)
    assert res["max_von_mises_away_from_supports_mpa"] == pytest.approx(vm_inner, rel=0.02)
    assert res["max_displacement_mm"] == pytest.approx(u_inner, rel=0.02)
    # the resultant of the pressure on a quarter bore is p * a * h in x and in y
    assert res["applied_force_n"][:2] == pytest.approx([p * a * 20, p * a * 20], rel=1e-9)
    assert res["support_reaction_n"][:2] == pytest.approx([-p * a * 20, -p * a * 20], rel=1e-6)


@fea
def test_load_on_a_held_face_is_not_verified(runner: ForgeRunner) -> None:
    """Independent review: a force on the clamped face deforms nothing; zero response must
    fail the load-path check instead of reading as verified."""
    res = solve(
        runner,
        {
            "part": {
                "name": "blk",
                "material": "al6061-t6",
                "features": [{"op": "box", "x": 40, "y": 10, "z": 10}],
            },
            "supports": [{"faces": "<X", "dofs": "xyz"}],
            "loads": [{"kind": "force", "faces": "<X", "vector": [0, 0, -1000]}],
            "convergence": False,
        },
    )
    assert not res["verified"]
    assert check(res, "load_path")["status"] == "failed"


@fea
def test_round_part_volume_uses_curved_elements(runner: ForgeRunner) -> None:
    """Independent review: straight-sided tets made a default-meshed rod 11.7 % short."""
    res = solve(
        runner,
        {
            "part": {
                "name": "rod",
                "material": "al6061-t6",
                "features": [{"op": "cylinder", "radius": 10, "height": 100}],
            },
            "supports": [{"faces": "<Z", "dofs": "xyz"}],
            "loads": [{"kind": "force", "faces": ">Z", "vector": [100, 0, 0]}],
            "convergence": False,
        },
    )
    assert check(res, "mesh_volume")["status"] == "passed"
    assert res["mesh"]["volume_mm3"] == pytest.approx(math.pi * 100 * 100, rel=0.01)
    assert check(res, "load_path")["status"] == "passed"


@fea
def test_hopeless_mesh_is_refused_before_meshing(runner: ForgeRunner) -> None:
    """Security audit: a tiny mesh size on a large part fails at once, not after the budget."""
    import time

    t0 = time.monotonic()
    out = asyncio.run(
        runner.run(
            "fea.solve",
            {"fea": {"template": "cantilever", "mesh_size_mm": 0.05, "convergence": False}},
            "standard",
        )
    )
    assert not out["ok"] and out["error"]["code"] == "too_large", out.get("error")
    assert time.monotonic() - t0 < 30


@fea
def test_unrestrained_or_bad_selector_fails_cleanly(runner: ForgeRunner) -> None:
    spec = {
        "part": {
            "name": "blk",
            "material": "al6061-t6",
            "features": [{"op": "box", "x": 10, "y": 10, "z": 10}],
        },
        "supports": [{"faces": ">Q", "dofs": "xyz"}],
        "loads": [{"kind": "force", "faces": "<Z", "vector": [0, 0, -10]}],
        "convergence": False,
    }
    out = asyncio.run(runner.run("fea.solve", {"fea": spec}, "standard"))
    assert not out["ok"]


def test_fea_spec_validation() -> None:
    with pytest.raises(ValidationError):
        FeaSpec.model_validate({})  # neither part nor template
    with pytest.raises(ValidationError):
        FeaSpec.model_validate({"template": "cantilever", "params": {"length": -1}})
    with pytest.raises(ValidationError):
        FeaSpec.model_validate({"template": "plate_with_hole", "params": {"hole_diameter": 90}})
    with pytest.raises(ValidationError):  # the benchmark geometry is fixed
        FeaSpec.model_validate({"template": "nafems_le1", "params": {"length": 10}})
    with pytest.raises(ValidationError):  # LE1 is a static benchmark
        FeaSpec.model_validate({"template": "nafems_le1", "analysis": "modal"})
    with pytest.raises(ValidationError):  # selectors are data, not code
        FeaSpec.model_validate(
            {
                "part": {"features": [{"op": "box", "x": 1, "y": 1, "z": 1}], "material": "ss304"},
                "supports": [{"faces": "__import__('os')"}],
                "loads": [{"kind": "force", "faces": ">Z", "vector": [0, 0, 1]}],
            }
        )
    with pytest.raises(ValidationError):  # a part needs supports
        FeaSpec.model_validate(
            {"part": {"features": [{"op": "box", "x": 1, "y": 1, "z": 1}], "material": "ss304"}}
        )


@fea
def test_no_pose_of_the_arm_needs_more_than_the_strength_load() -> None:
    import itertools

    import vector.forge.catalog  # noqa: F401  (loads the operations first)
    from vector.forge.designs import arm6
    from vector.forge.ops.design import twin_model
    from vector.forge.ops.fea import farthest
    from vector.machine import studio

    for size, kg in (({}, 0.5), ({"upper_arm_length": 320.0, "forearm_length": 315.0}, 3.0)):
        design = arm6.build(size)
        bound = farthest(design, kg)[0] / 1000
        model = studio.loaded(twin_model(design)["model"], kg)
        lim = {j.name: (j.lower, j.upper) for j in design.joints}
        grid = [
            [a + (b - a) * k / 12 for k in range(13)] for a, b in (lim["J2"], lim["J3"], lim["J5"])
        ]
        worst = max(
            abs(studio.gravity(model, {"J2": a, "J3": b, "J4": r, "J5": c})["J2"])
            for a, b, c in itertools.product(*grid) for r in (0.0, 90.0)
        )  # fmt: skip
        assert worst <= bound <= 1.2 * worst


@fea
def test_arm_link_with_fillets_and_holes_converges_on_three_meshes(runner: ForgeRunner) -> None:
    res = solve(runner, {"template": "arm6_upper_arm"})
    assert res["verified"], [c for c in res["checks"] if c["status"] != "passed"]
    conv = res["convergence"]
    assert len(conv["nodes"]) == 3 and conv["nodes"][0] < conv["nodes"][1] < conv["nodes"][2]
    assert all(r["change_pct"] < 5.0 for r in conv["rows"])
    assert res["material"]["id"] == "al6061-t6"
    # the load comes from the built design's own masses (an upper bound, stated)
    assert "from the built design" in res["load_case"] and "upper bound" in res["load_case"]
    assert 2.0 < res["load_basis"]["distal_mass_kg"] < 8.0
    # the peak away from the supports is on a web-to-hub junction fillet, not a sharp corner
    x, _, z = res["max_von_mises_away_at_mm"]
    assert 15.0 < z < 40.0 and 25.0 < abs(x) < 40.0
    assert res["safety_factor_yield_incl_support"] <= res["safety_factor_yield"]
    # independent order-of-magnitude check: an Euler-Bernoulli cantilever of the web section
    # (63.6 mm deep, 40 mm thick, less the 26 mm lightening hole) under the same end force. The
    # solid is stiffer at the hubs but adds shear and bore compliance, so it must land in 1-2.5x.
    force = res["applied_force_n"][0]
    inertia = 40.0 * (63.6**3 - 26.0**3) / 12.0
    beam = force * 220.0**3 / (3 * 68_900.0 * inertia)
    assert beam <= res["max_displacement_mm"] <= 2.5 * beam
    sf = res["safety_factor_yield"]
    assert sf == pytest.approx(276.0 / max(conv["rows"][1]["values"]), rel=1e-9)
    # the picture shows the lightening hole round, on its true radius
    disp = res["display"]
    assert disp["triangles_per_element_face"] == 4
    import numpy as np

    p = np.frombuffer(base64.b64decode(disp["positions_b64"]), "<f4").reshape(-1, 3)
    r = np.hypot(p[:, 0], p[:, 2] - 0.38 * 220)
    wall = r[(np.abs(p[:, 1]) < 18.5) & (r < 14)]
    assert len(wall) > 100 and np.allclose(wall, 13.0, atol=0.02)
