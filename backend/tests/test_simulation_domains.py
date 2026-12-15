"""Simulation domains: structural (2D frame/truss FE) and thermal (1D/2D conduction).

Pure Python (no optional package). Results are checked against independent references:
closed-form beam-theory and heat-conduction solutions computed here in the test, global
equilibrium and energy balance. ``in-process`` tests call the operation through
``worker.handle(..., arm_hook=False)``; end-to-end tests run the real isolated worker, the
tool service (Guardian) and the REST routes.
"""

from __future__ import annotations

import asyncio
import math
from pathlib import Path
from typing import Any

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from pydantic import ValidationError

from tests.test_simulation import compute_env
from vector.api import simulation_domains
from vector.api.app import API, create_app, require_token
from vector.persistence import Database
from vector.scientific import LOW_MEMORY, STANDARD, ComputeEngine, worker
from vector.scientific.catalog import OPERATIONS
from vector.simulation import STRUCTURAL, THERMAL
from vector.simulation.linalg import Band, Cholesky, NotPositiveDefinite
from vector.simulation.structural_spec import StructuralSpec
from vector.simulation.thermal import poisson_rectangle, steady_1d
from vector.simulation.thermal_spec import ThermalSpec
from vector.tools import ComputeService

E, I, A, C, FY = 200e9, 8e-6, 0.01, 0.1, 250e6  # noqa: E741


def handle(op: str, spec: dict[str, Any], limits: Any = STANDARD) -> dict[str, Any]:
    return worker.handle(
        {"operation": op, "params": spec, "limits": limits.model_dump(mode="json")},
        {},
        arm_hook=False,
    )


def ok(op: str, spec: dict[str, Any]) -> dict[str, Any]:
    r = handle(op, spec)
    assert r["ok"], r.get("error")
    return r


def methods(r: dict[str, Any]) -> dict[str, str]:
    return {c["method"]: c["outcome"] for c in r["verification"]["checks"]}


def beam(
    n: int,
    length: float,
    supports: list[dict[str, Any]],
    point: list[dict[str, Any]] | None = None,
    dist: list[dict[str, Any]] | None = None,
    name: str = "beam",
) -> dict[str, Any]:
    return {
        "name": name,
        "nodes": [{"id": f"n{i}", "x": length * i / n, "y": 0.0} for i in range(n + 1)],
        "materials": [{"id": "steel", "elastic_modulus": E, "yield_strength": FY}],
        "sections": [{"id": "s", "area": A, "second_moment": I, "extreme_fibre": C}],
        "elements": [
            {
                "id": f"e{i}",
                "type": "beam",
                "start": f"n{i}",
                "end": f"n{i + 1}",
                "material": "steel",
                "section": "s",
            }
            for i in range(n)
        ],
        "supports": supports,
        "point_loads": point or [],
        "distributed_loads": dist or [],
    }


FIXED = {"ux": True, "uy": True, "rz": True}
CANTILEVER = beam(
    4, 2.0, [{"node": "n0", **FIXED}], [{"node": "n4", "fy": -1000.0}], name="cantilever"
)
SS_UDL = beam(
    6,
    3.0,
    [{"node": "n0", "ux": True, "uy": True}, {"node": "n6", "uy": True}],
    dist=[{"element": f"e{i}", "w": -500.0} for i in range(6)],
    name="simply supported UDL",
)
TRUSS: dict[str, Any] = {
    "name": "three-bar truss",
    "nodes": [
        {"id": "a", "x": 0, "y": 0},
        {"id": "b", "x": 4, "y": 0},
        {"id": "c", "x": 2, "y": 2},
    ],
    "materials": [{"id": "s", "elastic_modulus": E, "yield_strength": FY}],
    "sections": [{"id": "r", "area": 1e-4}],
    "elements": [
        {"id": "ab", "type": "bar", "start": "a", "end": "b", "material": "s", "section": "r"},
        {"id": "ac", "type": "bar", "start": "a", "end": "c", "material": "s", "section": "r"},
        {"id": "bc", "type": "bar", "start": "b", "end": "c", "material": "s", "section": "r"},
    ],
    "supports": [{"node": "a", "ux": True, "uy": True}, {"node": "b", "uy": True}],
    "point_loads": [{"node": "c", "fy": -10000}],
}
STEEL = {"conductivity": 50.0, "density": 7800.0, "specific_heat": 500.0}
ALPHA = 50.0 / (7800.0 * 500.0)
WALL: dict[str, Any] = {
    "name": "plane wall",
    "length": 0.5,
    "nx": 11,
    "material": {"conductivity": 2.0},
    "boundaries": {
        "left": {"type": "temperature", "temperature": 400},
        "right": {"type": "temperature", "temperature": 300},
    },
}


def rel(a: float, b: float) -> float:
    return abs(a - b) / max(abs(b), 1e-300)


# ---- linear algebra ---------------------------------------------------------------------------


def test_banded_cholesky_solves_and_detects_singularity() -> None:
    n = 30
    a = Band(n, 2)
    for i in range(n):
        a.add(i, i, 6.0)
        if i + 1 < n:
            a.add(i, i + 1, -2.0)
        if i + 2 < n:
            a.add(i + 2, i, -1.0)
    x = [math.sin(i) + 2 for i in range(n)]
    y = Cholesky(a).solve(a.matvec(x))
    assert max(abs(p - q) for p, q in zip(x, y, strict=True)) < 1e-12
    s = Band(2, 1)
    for i, j, v in ((0, 0, 1.0), (1, 1, 1.0), (0, 1, -1.0)):  # [[1,-1],[-1,1]] is singular
        s.add(i, j, v)
    with pytest.raises(NotPositiveDefinite):
        Cholesky(s)


# ---- structural: textbook cases ---------------------------------------------------------------


def test_cantilever_tip_load_matches_pl3_over_3ei() -> None:
    r = ok(STRUCTURAL, CANTILEVER)
    out = r["output"]
    P, L = -1000.0, 2.0
    tip = out["displacements"]["n4"]
    assert rel(tip["uy"], P * L**3 / (3 * E * I)) < 1e-10
    assert rel(tip["rz"], P * L**2 / (2 * E * I)) < 1e-10
    assert rel(out["reactions"]["n0"]["fy"], 1000.0) < 1e-12
    assert rel(out["reactions"]["n0"]["mz"], 2000.0) < 1e-12  # = |P| L
    m = out["members"]["e0"]
    assert rel(m["max_abs_moment"], 2000.0) < 1e-12
    sigma = 2000.0 * C / I
    assert rel(out["max"]["stress"]["value"], sigma) < 1e-10
    assert rel(out["max"]["min_safety_factor"]["value"], FY / sigma) < 1e-10
    assert r["verification"]["status"] == "numerically_verified"
    assert methods(r) == {
        "residual": "passed",
        "invariant": "passed",
        "analytical_comparison": "passed",
    }
    assert out["analytic"][0]["case"] == "cantilever, tip point load"
    assert out["analytic"][0]["relative_difference"] < 1e-12


def test_simply_supported_udl_matches_5wl4_over_384ei() -> None:
    r = ok(STRUCTURAL, SS_UDL)
    out = r["output"]
    w, L = -500.0, 3.0
    assert rel(out["displacements"]["n3"]["uy"], 5 * w * L**4 / (384 * E * I)) < 1e-10
    # deflection at every node against the elastic curve
    for i in range(7):
        x = L * i / 6
        v = w * x * (L**3 - 2 * L * x * x + x**3) / (24 * E * I)
        assert abs(out["displacements"][f"n{i}"]["uy"] - v) <= 1e-10 * abs(
            5 * w * L**4 / 384 / E / I
        )
    assert rel(out["reactions"]["n0"]["fy"], 750.0) < 1e-12
    assert rel(out["reactions"]["n6"]["fy"], 750.0) < 1e-12
    mmax = max(m["max_abs_moment"] for m in out["members"].values())
    assert rel(mmax, abs(w) * L**2 / 8) < 1e-12
    assert out["analytic"][0]["case"] == "simply supported beam, uniform load"
    assert r["verification"]["status"] == "numerically_verified"


def test_cantilever_udl_and_central_point_load() -> None:
    cant = beam(
        5,
        2.5,
        [{"node": "n5", **FIXED}],
        dist=[{"element": f"e{i}", "w": -300.0} for i in range(5)],
    )
    out = ok(STRUCTURAL, cant)["output"]  # fixed at the right end
    assert rel(out["displacements"]["n0"]["uy"], -300.0 * 2.5**4 / (8 * E * I)) < 1e-10
    ss = beam(
        4,
        4.0,
        [{"node": "n0", "ux": True, "uy": True}, {"node": "n4", "uy": True}],
        [{"node": "n2", "fy": -800.0}],
    )
    r = ok(STRUCTURAL, ss)
    assert rel(r["output"]["displacements"]["n2"]["uy"], -800.0 * 4.0**3 / (48 * E * I)) < 1e-10
    assert r["output"]["analytic"][0]["case"] == "simply supported beam, central point load"


def test_axial_bar_matches_pl_over_ea() -> None:
    spec: dict[str, Any] = {
        "name": "stepped bar",
        "nodes": [
            {"id": "a", "x": 0, "y": 0},
            {"id": "b", "x": 1.5, "y": 0},
            {"id": "c", "x": 2.5, "y": 0},
        ],
        "materials": [{"id": "s", "elastic_modulus": E}],
        "sections": [{"id": "big", "area": 2e-4}, {"id": "small", "area": 1e-4}],
        "elements": [
            {
                "id": "ab",
                "type": "bar",
                "start": "a",
                "end": "b",
                "material": "s",
                "section": "big",
            },
            {
                "id": "bc",
                "type": "bar",
                "start": "b",
                "end": "c",
                "material": "s",
                "section": "small",
            },
        ],
        "supports": [
            {"node": "a", "ux": True, "uy": True},
            {"node": "b", "uy": True},
            {"node": "c", "uy": True},
        ],
        "point_loads": [{"node": "c", "fx": 5000.0}],
    }
    r = ok(STRUCTURAL, spec)
    out = r["output"]
    expected = 5000.0 * (1.5 / (E * 2e-4) + 1.0 / (E * 1e-4))
    assert rel(out["displacements"]["c"]["ux"], expected) < 1e-12
    assert rel(out["members"]["bc"]["axial_force_end"], 5000.0) < 1e-12
    assert out["members"]["bc"]["state"] == "tension"
    assert rel(out["members"]["bc"]["max_stress"], 5000.0 / 1e-4) < 1e-12
    assert out["analytic"][0]["case"] == "axial bar, end load"
    assert out["members"]["ab"]["safety_factor"] is None  # no yield strength given
    assert any("no yield_strength" in w for w in r["warnings"])


def test_truss_member_forces_and_equilibrium() -> None:
    r = ok(STRUCTURAL, TRUSS)
    out = r["output"]
    # method of joints: diagonals carry P / (2 sin 45) in compression, the tie P/2 / tan 45
    diag = 10000.0 / (2 * math.sin(math.pi / 4))
    assert rel(out["members"]["ac"]["axial_force_start"], -diag) < 1e-10
    assert rel(out["members"]["bc"]["axial_force_start"], -diag) < 1e-10
    assert rel(out["members"]["ab"]["axial_force_start"], 5000.0) < 1e-10
    assert rel(out["reactions"]["a"]["fy"], 5000.0) < 1e-12
    eq = out["equilibrium"]
    assert abs(eq["applied"]["fy"] + eq["reactions"]["fy"]) < 1e-8
    assert abs(eq["applied"]["m_origin"] + eq["reactions"]["m_origin"]) < 1e-8
    assert out["analytic"] == []  # not a textbook case: residual + equilibrium only
    assert r["verification"]["status"] == "numerically_verified"
    assert out["members"]["ac"]["state"] == "compression"
    assert "euler_buckling_load" not in out["members"]["ac"]  # no I given: not assessed


def test_inclined_portal_frame_is_in_equilibrium() -> None:
    frame: dict[str, Any] = {
        "name": "portal frame",
        "nodes": [
            {"id": "a", "x": 0, "y": 0},
            {"id": "b", "x": 0, "y": 3},
            {"id": "c", "x": 3, "y": 4},
            {"id": "d", "x": 6, "y": 3},
            {"id": "e", "x": 6, "y": 0},
        ],
        "materials": [{"id": "s", "elastic_modulus": E, "yield_strength": FY}],
        "sections": [{"id": "s", "area": A, "second_moment": I, "extreme_fibre": C}],
        "elements": [
            {"id": f"m{k}", "type": "beam", "start": s, "end": t, "material": "s", "section": "s"}
            for k, (s, t) in enumerate([("a", "b"), ("b", "c"), ("c", "d"), ("d", "e")])
        ],
        "supports": [{"node": "a", **FIXED}, {"node": "e", "ux": True, "uy": True}],
        "point_loads": [{"node": "b", "fx": 2000.0, "mz": 500.0}],
        "distributed_loads": [
            {"element": "m1", "w": -1200.0, "direction": "global_y"},
            {"element": "m2", "w": -800.0, "direction": "local_y"},
            {"element": "m3", "w": 300.0, "direction": "global_x"},
        ],
    }
    r = ok(STRUCTURAL, frame)
    out = r["output"]
    # independent resultants: m1 and m2 have length sqrt(10)
    L = math.sqrt(10)
    s, c = -1 / L, 3 / L  # m2 direction (3, -1)/L; local y = (-s, c)
    fx = 2000.0 + (-800.0 * L) * (-s) + 300.0 * 3
    fy = -1200.0 * L + (-800.0 * L) * c
    assert abs(out["equilibrium"]["reactions"]["fx"] + fx) < 1e-7 * abs(fx)
    assert abs(out["equilibrium"]["reactions"]["fy"] + fy) < 1e-7 * abs(fy)
    assert methods(r)["invariant"] == "passed" and methods(r)["residual"] == "passed"


# ---- structural: rejection and limits -----------------------------------------------------------


@pytest.mark.parametrize(
    ("patch", "fragment"),
    [
        ({"elements": [{**CANTILEVER["elements"][0], "start": "zz"}]}, "unknown node"),
        ({"nodes": CANTILEVER["nodes"] + [{"id": "n0", "x": 9, "y": 9}]}, "duplicate node"),
        ({"point_loads": [], "distributed_loads": []}, "no loads"),
        ({"supports": [{"node": "n0"}]}, "restrains nothing"),
        ({"sections": [{"id": "s", "area": A}]}, "second_moment"),
        ({"materials": [{"id": "steel", "elastic_modulus": -1}]}, "greater than 0"),
        ({"code": "import os"}, "Extra inputs"),
    ],
)
def test_invalid_structural_specs_are_rejected(patch: dict[str, Any], fragment: str) -> None:
    with pytest.raises(ValidationError) as exc:
        StructuralSpec.model_validate({**CANTILEVER, **patch})
    assert fragment in str(exc.value)
    r = handle(STRUCTURAL, {**CANTILEVER, **patch})
    assert not r["ok"] and r["error"]["code"] == "invalid_request"


def test_distributed_load_on_a_bar_and_mechanisms_are_refused() -> None:
    with pytest.raises(ValidationError, match="bar element"):
        StructuralSpec.model_validate(
            {**TRUSS, "distributed_loads": [{"element": "ab", "w": -1.0}]}
        )
    loose = {**TRUSS, "supports": [{"node": "a", "uy": True}, {"node": "b", "uy": True}]}
    r = handle(STRUCTURAL, loose)  # nothing restrains x: a mechanism
    assert not r["ok"] and r["error"]["reason"] == "mechanism"
    assert "mechanism" in r["error"]["message"]
    moment = {**TRUSS, "point_loads": [{"node": "c", "mz": 10.0}]}
    r = handle(STRUCTURAL, moment)
    assert not r["ok"] and "cannot carry" in r["error"]["message"]


def test_structural_limits() -> None:
    big = beam(200, 20.0, [{"node": "n0", **FIXED}], [{"node": "n200", "fy": -1.0}])
    assert ok(STRUCTURAL, big)["output"]["analytic"][0]["outcome"] == "passed"
    r = handle(STRUCTURAL, big, LOW_MEMORY)  # 201 nodes > 150 on the low-memory profile
    assert not r["ok"] and r["error"]["code"] == "limit_exceeded"
    with pytest.raises(ValidationError):  # the schema bound applies everywhere
        StructuralSpec.model_validate(
            beam(400, 1.0, [{"node": "n0", **FIXED}], [{"node": "n1", "fy": 1.0}])
        )


def test_overstressed_member_is_flagged() -> None:
    weak = {**CANTILEVER, "point_loads": [{"node": "n4", "fy": -1e6}]}
    r = ok(STRUCTURAL, weak)
    assert r["output"]["max"]["min_safety_factor"]["value"] < 1
    assert any("exceeds the yield strength" in w for w in r["warnings"])


# ---- thermal: analytic cases ------------------------------------------------------------------


def test_1d_steady_linear_profile() -> None:
    r = ok(THERMAL, WALL)
    out = r["output"]
    for x, t in zip(out["grid"]["x"], out["temperature"], strict=True):
        assert abs(t - (400 - 200 * x)) < 1e-9
    # Fourier's law: q = k dT/L = 2 * 100 / 0.5 = 400 W/m^2 in at the left, out at the right
    assert rel(out["heat_flows"]["left"], 400.0) < 1e-10
    assert rel(out["heat_flows"]["right"], -400.0) < 1e-10
    assert methods(r) == {
        "residual": "passed",
        "invariant": "passed",
        "analytical_comparison": "passed",
        "tolerance_refinement": "passed",
    }
    assert r["verification"]["status"] == "numerically_verified"
    assert out["analytic"]["case"] == "1D steady, linear profile"


def test_1d_steady_with_generation_is_parabolic() -> None:
    k, q, L, h, tinf, t0 = 20.0, 1e6, 0.1, 100.0, 290.0, 300.0
    spec = {
        "name": "heated plate",
        "length": L,
        "nx": 21,
        "material": {"conductivity": k},
        "heat_generation": q,
        "boundaries": {
            "left": {"type": "temperature", "temperature": t0},
            "right": {"type": "convection", "h": h, "ambient": tinf},
        },
    }
    out = ok(THERMAL, spec)["output"]
    # independent closed form: T = t0 + C1 x - q x^2 / 2k with k T'(L) = h (tinf - T(L))
    c1 = (h * tinf + q * L + h * q * L * L / (2 * k) - h * t0) / (k + h * L)
    for x, t in zip(out["grid"]["x"], out["temperature"], strict=True):
        assert abs(t - (t0 + c1 * x - q * x * x / (2 * k))) < 1e-8
    assert out["analytic"]["case"].endswith("parabolic profile (uniform generation)")
    # all generated heat leaves through the boundaries
    assert rel(-(out["heat_flows"]["left"] + out["heat_flows"]["right"]), q * L) < 1e-10
    c = steady_1d(
        L,
        k,
        q,
        ThermalSpec.model_validate(spec).boundaries.left,
        ThermalSpec.model_validate(spec).boundaries.right,
    )
    assert c is not None and rel(c[0], c1) < 1e-12 and c[1] == t0


def test_1d_symmetric_generation_peak() -> None:
    k, q, L = 15.0, 2e5, 0.04
    spec = {
        "name": "wall with generation",
        "length": L,
        "nx": 9,
        "material": {"conductivity": k},
        "heat_generation": q,
        "boundaries": {
            "left": {"type": "temperature", "temperature": 50},
            "right": {"type": "temperature", "temperature": 50},
        },
    }
    out = ok(THERMAL, spec)["output"]
    assert rel(out["summary"]["max"], 50 + q * L * L / (8 * k)) < 1e-12


def test_1d_transient_semi_infinite_erfc() -> None:
    ts, ti, dt, steps = 400.0, 300.0, 1.0, 200
    spec = {
        "name": "surface step",
        "length": 1.0,
        "nx": 1001,
        "material": STEEL,
        "analysis": "transient",
        "initial_temperature": ti,
        "time_step": dt,
        "steps": steps,
        "boundaries": {
            "left": {"type": "temperature", "temperature": ts},
            "right": {"type": "heat_flux", "flux": 0},
        },
        "probes": [{"x": 0.01}],
        "check_tolerance": 0.005,
    }
    r = ok(THERMAL, spec)
    out = r["output"]
    t = dt * steps
    for x, temp in zip(out["grid"]["x"][:80], out["temperature"][:80], strict=True):
        exact = ts + (ti - ts) * math.erf(x / (2 * math.sqrt(ALPHA * t)))
        assert abs(temp - exact) < 0.005 * (ts - ti)
    assert "erfc" in out["analytic"]["case"]
    probe = out["probes"][0]
    assert probe["node"]["x"] == pytest.approx(0.01)
    assert len(out["history"]) == 50 and out["history"][0]["t"] == 0
    assert out["history"][-1]["probes"] == [probe["temperature"]]
    assert r["verification"]["status"] == "numerically_verified"  # analytic check is full
    assert methods(r)["analytical_comparison"] == "passed"
    assert out["energy_balance"]["relative_imbalance"] < 1e-9
    # no closed form (convection + generation): residual-free transient checks are partial
    other = {
        **spec,
        "nx": 101,
        "heat_generation": 1e5,
        "boundaries": {
            "left": {"type": "convection", "h": 50, "ambient": 300},
            "right": {"type": "heat_flux", "flux": 0},
        },
    }
    r = ok(THERMAL, other)
    assert r["output"]["analytic"] is None
    assert set(methods(r)) == {"invariant", "tolerance_refinement"}
    assert r["verification"]["status"] == "partially_verified"


def _slab_series(x: float, L: float, t: float) -> float:
    s = 0.0
    for m in range(400):
        n = 2 * m + 1
        s += (
            4
            / (n * math.pi)
            * math.sin(n * math.pi * x / L)
            * math.exp(-((n * math.pi / L) ** 2) * ALPHA * t)
        )
    return s


@pytest.mark.parametrize("scheme", ["implicit_euler", "crank_nicolson"])
def test_1d_transient_slab_series(scheme: str) -> None:
    L, ts, ti, dt, steps = 0.05, 100.0, 20.0, 0.5, 120
    spec = {
        "name": "quenched slab",
        "length": L,
        "nx": 101,
        "material": STEEL,
        "analysis": "transient",
        "scheme": scheme,
        "initial_temperature": ti,
        "time_step": dt,
        "steps": steps,
        "boundaries": {
            "left": {"type": "temperature", "temperature": ts},
            "right": {"type": "temperature", "temperature": ts},
        },
    }
    out = ok(THERMAL, spec)["output"]
    t = dt * steps
    worst = max(
        abs(temp - (ts + (ti - ts) * _slab_series(x, L, t)))
        for x, temp in zip(out["grid"]["x"], out["temperature"], strict=True)
    )
    bound = 0.01 if scheme == "implicit_euler" else 0.002
    assert worst < bound * (ts - ti)
    assert "Fourier series" in out["analytic"]["case"]
    assert out["refinement"]["order"] == (1 if scheme == "implicit_euler" else 2)


def test_explicit_scheme_stability_is_enforced() -> None:
    base = {
        "name": "explicit",
        "length": 0.05,
        "nx": 51,
        "material": STEEL,
        "analysis": "transient",
        "scheme": "explicit_euler",
        "initial_temperature": 300.0,
        "steps": 1000,
        "boundaries": {
            "left": {"type": "temperature", "temperature": 400},
            "right": {"type": "heat_flux", "flux": 0},
        },
    }
    dx = 0.05 / 50
    limit = dx * dx / (2 * ALPHA)  # interior node: C/K_ii = rho c dx / (2k/dx)
    r = handle(THERMAL, {**base, "time_step": 1.1 * limit})
    assert not r["ok"] and "unstable" in r["error"]["message"]
    assert rel(r["error"]["stability_limit"], limit) < 1e-9
    r = ok(THERMAL, {**base, "time_step": 0.9 * limit})
    st = r["output"]["diagnostics"]["stability"]
    assert st["ratio"] == pytest.approx(0.9) and not st["unconditionally_stable"]
    assert methods(r)["analytical_comparison"] == "passed"


def test_2d_steady_poisson_rectangle_series_and_grid_refinement() -> None:
    spec = {
        "name": "heated bar cross-section",
        "dimension": 2,
        "length": 1.0,
        "height": 0.5,
        "nx": 41,
        "ny": 21,
        "material": {"conductivity": 1.0},
        "heat_generation": 100.0,
        "boundaries": {
            s: {"type": "temperature", "temperature": 0.0}
            for s in ("left", "right", "bottom", "top")
        },
    }
    r = ok(THERMAL, spec)
    out = r["output"]
    centre = out["temperature"][10][20]
    exact = poisson_rectangle(1.0, 0.5, 1.0, 100.0, 0.0, [0.5], [0.25], terms=2001)[0][0]
    assert abs(centre - exact) < 2e-3 * exact
    assert out["refinement"]["kind"] == "grid" and out["refinement"]["coarse_grid"] == [21, 11]
    assert r["verification"]["status"] == "numerically_verified"
    assert rel(-sum(v for k, v in out["heat_flows"].items() if k != "generation"), 50.0) < 1e-10


def test_2d_steady_reduces_to_1d_and_2d_transient_product_solution() -> None:
    red = {
        "name": "fin section",
        "dimension": 2,
        "length": 1.0,
        "height": 0.5,
        "nx": 21,
        "ny": 11,
        "material": {"conductivity": 1.0},
        "heat_generation": 100.0,
        "boundaries": {
            "left": {"type": "temperature", "temperature": 10},
            "right": {"type": "convection", "h": 5, "ambient": 0},
            "bottom": {"type": "heat_flux"},
            "top": {"type": "heat_flux"},
        },
    }
    out = ok(THERMAL, red)["output"]
    assert out["analytic"]["case"].startswith("2D reducing to 1D steady")
    assert out["analytic"]["relative_difference"] < 1e-10
    assert all(row == out["temperature"][0] for row in out["temperature"])  # y-independent
    tr = {
        "name": "quenched square",
        "dimension": 2,
        "length": 0.1,
        "height": 0.1,
        "nx": 31,
        "ny": 31,
        "material": STEEL,
        "analysis": "transient",
        "initial_temperature": 20.0,
        "time_step": 2.0,
        "steps": 60,
        "boundaries": {
            s: {"type": "temperature", "temperature": 100.0}
            for s in ("left", "right", "bottom", "top")
        },
        "probes": [{"x": 0.05, "y": 0.05}],
    }
    out = ok(THERMAL, tr)["output"]
    t = 120.0
    exact = 100.0 + (20.0 - 100.0) * _slab_series(0.05, 0.1, t) ** 2
    assert abs(out["probes"][0]["temperature"] - exact) < 0.01 * 80
    assert out["analytic"]["case"].startswith("2D transient rectangle")


# ---- thermal: rejection and limits ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("patch", "fragment"),
    [
        (
            {
                "boundaries": {
                    "left": {"type": "heat_flux", "flux": 5},
                    "right": {"type": "heat_flux"},
                }
            },
            "undetermined",
        ),
        ({"analysis": "transient"}, "needs"),
        ({"dimension": 2}, "height and ny"),
        ({"nx": 2}, "greater than or equal to 3"),
        (
            {"boundaries": {"left": {"type": "magic"}, "right": WALL["boundaries"]["right"]}},
            "does not match",
        ),
        ({"probes": [{"x": 2.0}]}, "outside"),
        ({"time_step": 1.0}, "transient"),
        ({"material": {"conductivity": float("nan")}}, "finite"),
    ],
)
def test_invalid_thermal_specs_are_rejected(patch: dict[str, Any], fragment: str) -> None:
    with pytest.raises(ValidationError) as exc:
        ThermalSpec.model_validate({**WALL, **patch})
    assert fragment in str(exc.value)


def test_thermal_limits() -> None:
    big = {
        **WALL,
        "dimension": 2,
        "height": 1.0,
        "nx": 101,
        "ny": 101,
        "boundaries": {
            **WALL["boundaries"],
            "bottom": {"type": "heat_flux"},
            "top": {"type": "heat_flux"},
        },
        "refinement_check": False,
    }
    r = handle(THERMAL, big, LOW_MEMORY)
    assert not r["ok"] and r["error"]["code"] == "limit_exceeded"
    long = {
        **WALL,
        "nx": 2001,
        "analysis": "transient",
        "material": STEEL,
        "initial_temperature": 0.0,
        "time_step": 1.0,
        "steps": 100_000,
    }
    r = handle(THERMAL, long)
    assert not r["ok"] and r["error"]["code"] == "limit_exceeded"
    with pytest.raises(ValidationError):
        ThermalSpec.model_validate({**big, "nx": 200, "ny": 200})


# ---- isolated worker, tool service, Guardian, persistence, API ------------------------------


def test_operations_are_catalogued_without_optional_packages() -> None:
    for op in (STRUCTURAL, THERMAL):
        assert OPERATIONS[op].requires == ()
    engine = ComputeEngine()
    assert engine.missing_packages(STRUCTURAL) == []


def test_domains_run_in_the_isolated_worker() -> None:
    engine = ComputeEngine()
    rec = asyncio.run(engine.compute(STRUCTURAL, CANTILEVER, origin={"actor": "user:test"}))
    assert rec.status == "completed", rec.errors
    assert rec.verification.status == "numerically_verified"
    assert rec.isolation.get("file_writes")
    rec = asyncio.run(engine.compute(THERMAL, WALL, origin={"actor": "user:test"}))
    assert rec.status == "completed" and rec.output["schema"] == "simulation.thermal.result.v0"


def test_domain_tools_through_guardian_are_persisted(tmp_path: Path) -> None:
    e = compute_env(tmp_path)
    for op in (STRUCTURAL, THERMAL):
        d = next(t.definition for t in e.registry.list() if t.definition.id == op)
        assert d.required_capabilities == ("compute.structured",) and d.risk == 0
        assert d.side_effect == "compute" and d.input_schema["additionalProperties"] is False
    bad = e.run(STRUCTURAL, {**CANTILEVER, "code": "import os"})
    assert bad.status == "refused" and bad.error["code"] == "invalid_arguments"
    rec = e.run(STRUCTURAL, SS_UDL)
    assert rec.status == "completed", rec.error
    out = rec.result["output"]
    sid = out["computation_id"]
    assert out["verification"]["status"] == "numerically_verified"
    assert "structural simulation" in out["text"] and "represents the real" in out["text"]
    assert len(out["text"]) <= 3000
    trec = e.run(THERMAL, WALL)
    assert trec.status == "completed", trec.error
    tid = trec.result["output"]["computation_id"]
    mech = e.run(
        STRUCTURAL, {**TRUSS, "supports": [{"node": "a", "uy": True}, {"node": "b", "uy": True}]}
    )
    assert mech.status == "failed" and mech.error["code"] == "invalid_request"
    assert any(r.action == f"execute:{STRUCTURAL}" for r in e.guardian.audit.recent(50))
    assert e.guardian.audit.verify().ok
    e.db.close()
    db = Database.open(tmp_path / "tools.db")  # after a restart
    svc = ComputeService(db)
    row = svc.get(sid)
    assert row is not None and row.operation == STRUCTURAL and row.execution_id == rec.id
    assert row.record["output"]["displacements"]["n3"] == out["result"]["displacements"]["n3"]
    assert svc.get(tid).operation == THERMAL  # type: ignore[union-attr]
    db.close()


def test_simulation_domains_api(settings: Any, ctx: Any) -> None:
    app = create_app(settings, ctx)
    app.include_router(simulation_domains.build_router(API, [Depends(require_token)]))
    auth = {"Authorization": f"Bearer {ctx.token}"}
    with TestClient(app, base_url="http://127.0.0.1:8765") as c:
        r = c.post(
            "/api/v1/simulation-domains/structural",
            json={"specification": CANTILEVER},
            headers=auth,
        )
        assert r.status_code == 201, r.text
        body = r.json()
        assert body["execution"]["status"] == "completed"
        sid = body["simulation"]["simulation_id"]
        assert body["simulation"]["domain"] == "structural"
        assert body["simulation"]["verification_status"] == "numerically_verified"
        r = c.post("/api/v1/simulation-domains/thermal", json={"specification": WALL}, headers=auth)
        tid = r.json()["simulation"]["simulation_id"]
        got = c.get(f"/api/v1/simulation-domains/{tid}", headers=auth).json()
        assert got["summary"]["max"] == 400 and "represents the real" in got["note"]
        res = c.get(f"/api/v1/simulation-domains/{sid}/result", headers=auth).json()
        assert res["result"]["displacements"]["n4"]["uy"] == pytest.approx(
            -1000 * 8 / (3 * E * I), rel=1e-10
        )
        ver = c.get(f"/api/v1/simulation-domains/{tid}/verification", headers=auth).json()
        assert {ch["method"] for ch in ver["verification"]["checks"]} >= {"invariant"}
        spec = c.get(f"/api/v1/simulation-domains/{sid}/specification", headers=auth).json()
        assert spec["specification"]["name"] == "cantilever" and spec["request_digest"]
        items = c.get("/api/v1/simulation-domains", headers=auth).json()["items"]
        assert {i["simulation_id"] for i in items} == {sid, tid}
        only = c.get(
            "/api/v1/simulation-domains", params={"domain": "thermal"}, headers=auth
        ).json()["items"]
        assert [i["simulation_id"] for i in only] == [tid]
        assert c.get("/api/v1/simulation-domains/nope", headers=auth).status_code == 404
        assert c.get("/api/v1/simulation-domains").status_code == 401
        bad = c.post(
            "/api/v1/simulation-domains/thermal",
            json={"specification": {**WALL, "nx": 1}},
            headers=auth,
        )
        assert bad.status_code == 201 and bad.json()["execution"]["status"] == "refused"
        assert bad.json()["simulation"] is None
