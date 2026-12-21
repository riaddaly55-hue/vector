"""Structural optimization (Directive #4 capability 3) against published and closed-form optima.

The truss and topology cases run in the real forge worker with NumPy/SciPy; FEA sizing also
needs the ``forge`` extra and ``ccx``.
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

from vector.forge.opt_spec import OptSpec
from vector.forge.runner import ArtifactStore, ForgeRunner

scipy_only = pytest.mark.skipif(
    importlib.util.find_spec("scipy") is None, reason="SciPy (numerical extra) not installed"
)
fea = pytest.mark.skipif(
    importlib.util.find_spec("cadquery") is None
    or importlib.util.find_spec("gmsh") is None
    or shutil.which("ccx") is None,
    reason="forge extra (CadQuery, gmsh) or ccx not installed",
)


@pytest.fixture
def runner(tmp_path: Path) -> ForgeRunner:
    return ForgeRunner(ArtifactStore(tmp_path / "artifacts"))


def solve(runner: ForgeRunner, spec: dict[str, Any]) -> dict[str, Any]:
    out = asyncio.run(runner.run("opt.solve", {"opt": spec}, "standard"))
    assert out["ok"], out.get("error")
    return out["result"]  # type: ignore[no-any-return]


def failed(res: dict[str, Any]) -> list[dict[str, Any]]:
    return [c for c in res["checks"] if c["status"] != "passed"]


@scipy_only
def test_three_bar_truss_matches_the_closed_form(runner: ForgeRunner) -> None:
    res = solve(runner, {"kind": "truss"})
    assert res["verified"], failed(res)
    # independent closed form: A1 = A3 = (1 + 1/√3)/2, A2 = √(2/3)/2, V = (2√2 A1 + A2) L
    a1, a2 = (1 + 1 / math.sqrt(3)) / 2, math.sqrt(2 / 3) / 2
    assert res["objective"]["value"] == pytest.approx((2 * math.sqrt(2) * a1 + a2) * 100, 1e-5)
    assert res["areas"] == pytest.approx([a1, a2, a1], rel=1e-4)
    # the outer bars are fully stressed in their governing load case
    assert max(max(r) for r in res["stress_ratio"]) == pytest.approx(1.0, abs=1e-6)


@scipy_only
def test_ten_bar_truss_reaches_the_published_optimum(runner: ForgeRunner) -> None:
    res = solve(runner, {"kind": "truss", "truss": {"benchmark": "ten_bar"}})
    assert res["verified"], failed(res)
    assert res["objective"]["value"] == pytest.approx(5060.85, rel=1e-3)
    # recomputed weight from the returned areas (ρ Σ L A); diagonals are 360√2 in long
    lengths = [360.0] * 6 + [360.0 * math.sqrt(2)] * 4
    assert 0.1 * sum(a * ln for a, ln in zip(res["areas"], lengths, strict=True)) == pytest.approx(
        res["objective"]["value"], rel=1e-9
    )
    # the displacement limit is active: the largest deflection is the 2 in limit
    umax = max(abs(c) for node in res["displacements"][0] for c in node)
    assert umax == pytest.approx(2.0, rel=1e-4)
    assert next(c for c in res["checks"] if c["name"] == "optimality")["status"] == "passed"


@scipy_only
def test_ten_bar_truss_with_stress_limits_only(runner: ForgeRunner) -> None:
    res = solve(runner, {"kind": "truss", "truss": {"benchmark": "ten_bar_stress"}})
    assert res["verified"], failed(res)
    assert res["objective"]["value"] == pytest.approx(1593.2, rel=1e-3)
    # published areas (Haftka & Gürdal), to their two decimals
    assert res["areas"] == pytest.approx(
        [7.94, 0.1, 8.06, 3.94, 0.1, 0.1, 5.74, 5.57, 5.57, 0.1], abs=0.006
    )


@scipy_only
def test_custom_truss_and_its_validation(runner: ForgeRunner) -> None:
    # a two-bar bracket: horizontal tie and a 45° strut carrying a vertical load at the tip
    spec = {
        "kind": "truss",
        "truss": {
            "nodes": [(0, 0), (0, -1000), (1000, 0)],
            "members": [(0, 2), (1, 2)],
            "supports": [{"node": 0}, {"node": 1}],
            "load_cases": [[{"node": 2, "fy": -10_000}]],
            "youngs_modulus": 200_000,
            "density": 7.85e-6,
            "allowable_stress": 100,
            "area_min": 1,
            "area_max": 1000,
        },
    }
    res = solve(runner, spec)
    assert res["verified"], failed(res)
    # statics: tie force P (tension), strut force P√2 (compression); fully stressed areas
    assert res["areas"] == pytest.approx([100.0, 100.0 * math.sqrt(2)], rel=1e-4)
    assert res["reference"] is None  # a custom truss has no published optimum
    with pytest.raises(ValidationError):
        OptSpec.model_validate({"kind": "truss", "truss": {"nodes": [(0, 0)], "members": []}})
    with pytest.raises(ValidationError):
        OptSpec.model_validate(
            {"kind": "truss", "truss": {"benchmark": "ten_bar", "nodes": [(0, 0)]}}
        )
    # a mechanism (one support) is refused by the solver, not optimized
    bad = {**spec["truss"], "supports": [{"node": 0}]}  # type: ignore[dict-item]
    out = asyncio.run(runner.run("opt.solve", {"opt": {"kind": "truss", "truss": bad}}))
    assert not out["ok"] and out["error"]["code"] == "unstable"


@scipy_only
def test_tie_bar_topology_matches_bar_theory(runner: ForgeRunner) -> None:
    res = solve(
        runner,
        {
            "kind": "topology",
            "topology": {"problem": "tie_bar", "nelx": 60, "nely": 30, "volume_fraction": 0.3},
        },
    )
    assert res["verified"], failed(res)
    # C = F² L / (E h t) with h = 0.3 × 30 = 9 elements, L = 60
    assert res["objective"]["value"] == pytest.approx(60 / 9, rel=0.02)
    d = res["density"]
    import numpy as np

    rho = np.frombuffer(base64.b64decode(d["b64"]), dtype=np.float32).reshape(d["nely"], d["nelx"])
    assert rho.mean() == pytest.approx(0.3, abs=0.005)
    # a straight bar: the middle rows are solid, the top and bottom rows empty
    assert rho[d["nely"] // 2].min() > 0.9 and rho[0].max() < 0.1 and rho[-1].max() < 0.1


@scipy_only
def test_mbb_topology_converges_to_a_black_and_white_design(runner: ForgeRunner) -> None:
    res = solve(runner, {"kind": "topology"})
    assert res["verified"], failed(res)
    assert res["volume_fraction"] == pytest.approx(0.5, abs=0.005)
    assert res["grey_fraction"] < 0.05
    # a regression band around this implementation's value (189.5, with projection), not a
    # published number: the published top88 figures use other filters and no projection
    assert res["objective"]["value"] == pytest.approx(189.5, rel=0.03)
    names = {c["name"] for c in res["checks"]}
    assert {"volume", "convergence", "load_path", "sensitivity"} <= names
    assert res["history"][-1] < res["history"][0]


@fea
def test_fea_sizing_finds_the_timoshenko_height(runner: ForgeRunner) -> None:
    res = solve(runner, {"kind": "fea_sizing"})
    assert res["verified"], failed(res)
    ref = res["reference"]
    # independent: 200 mm steel-1018 beam, 20 mm wide, 1 kN tip load, 1 mm tip deflection
    e, nu, p, length, b = 205_000.0, 0.29, 1000.0, 200.0, 20.0
    g = e / (2 * (1 + nu))

    def tip(h: float) -> float:
        return p * length**3 / (3 * e * b * h**3 / 12) + p * length / (5 / 6 * g * b * h)

    lo, hi = 5.0, 100.0
    for _ in range(80):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if tip(mid) > 1.0 else (lo, mid)
    assert ref["expected"] == pytest.approx(lo, rel=1e-6)
    assert res["objective"]["value"] == pytest.approx(lo, rel=0.02)
    assert len(res["runs"]) <= 8 and all(r["verified"] for r in res["runs"])


def test_opt_spec_validation() -> None:
    assert OptSpec.model_validate({"kind": "topology"}).topology is not None
    with pytest.raises(ValidationError):
        OptSpec.model_validate({"kind": "topology", "truss": {"benchmark": "three_bar"}})
    with pytest.raises(ValidationError):
        OptSpec.model_validate({"kind": "topology", "topology": {"nelx": 240, "nely": 120}})
    with pytest.raises(ValidationError):
        OptSpec.model_validate({"kind": "fea_sizing", "sizing": {"lower": 50, "upper": 10}})
    with pytest.raises(ValidationError):
        OptSpec.model_validate({"kind": "fea_sizing", "sizing": {"params": {"height": 10}}})


@scipy_only
def test_extreme_inputs_are_refused_or_fail_cleanly(runner: ForgeRunner) -> None:
    with pytest.raises(ValidationError):
        OptSpec.model_validate({"kind": "truss", "truss": {"benchmark": None, "area_min": 1e-300}})
    base = {
        "nodes": [(0, 0), (0, -1000), (1000, 0)],
        "members": [(0, 2), (1, 2)],
        "supports": [{"node": 0}, {"node": 1}],
        "load_cases": [[{"node": 2, "fy": -1e6}]],
        "allowable_stress": 1e9,
        "area_min": 1e-9,
        "area_max": 1e-2,
    }
    with pytest.raises(ValidationError):  # an area range wider than 1e8
        OptSpec.model_validate({"kind": "truss", "truss": {**base, "area_max": 1e3}})
    out = asyncio.run(
        runner.run(
            "opt.solve",
            {"opt": {"kind": "truss", "truss": {**base, "youngs_modulus": 1e-9}}},
        )
    )
    # whatever the numbers do, the job ends with a labelled answer, never a worker crash
    assert out["ok"] or out["error"]["code"] in ("ill_conditioned", "non_finite_result"), out


@scipy_only
def test_chat_tie_bar_arguments_are_verified(runner: ForgeRunner) -> None:
    from vector.core.engines import read_intent

    got = read_intent("topology optimization of a tie bar")
    assert got is not None
    res = solve(runner, got.arguments)
    assert res["verified"], failed(res)
    with pytest.raises(ValidationError):  # 20 x 0.5 = 10 is whole; 25 x 0.3 = 7.5 is not
        OptSpec.model_validate(
            {
                "kind": "topology",
                "topology": {"problem": "tie_bar", "nely": 25, "volume_fraction": 0.3},
            }
        )


@scipy_only
@pytest.mark.parametrize(("problem", "vf"), [("cantilever", 0.15), ("mbb", 0.05)])
def test_a_design_without_a_load_path_is_not_verified(
    runner: ForgeRunner, problem: str, vf: float
) -> None:
    # too little material for the 60 x 20 grid: the optimizer must not crash, and the result
    # must fail its load-path check rather than come back verified
    res = solve(
        runner, {"kind": "topology", "topology": {"problem": problem, "volume_fraction": vf}}
    )
    assert not res["verified"]
    path = next(c for c in res["checks"] if c["name"] == "load_path")
    assert path["status"] == "failed", path
