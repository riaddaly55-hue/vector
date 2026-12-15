"""Scientific Simulation Engine v0 (Day 14). Offline and deterministic.

End-to-end tests run every simulation in the real isolated worker process; ``in_process``
tests call the same code through ``worker.handle(..., arm_hook=False)`` so that coverage
measures the simulation logic. Tests that need NumPy/SciPy skip without them; the base-install
tests run everywhere.
"""

from __future__ import annotations

import asyncio
import json
import math
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Any

import pytest

from tests.test_core import make_rig
from tests.test_research import QUESTION, make
from tests.test_tools import make_env
from vector.api.app import planning_tools
from vector.persistence import Database
from vector.scientific import (
    LOW_MEMORY,
    STANDARD,
    ComputationRecord,
    ComputeEngine,
    ComputeError,
    worker,
)
from vector.scientific import availability as avail
from vector.simulation import OPERATION, SimulationSpec
from vector.simulation.understand import interpret
from vector.tools import ComputeService, ToolContext

HAS_NUM = avail.installed("numpy") and avail.installed("scipy")
needs_scipy = pytest.mark.skipif(not HAS_NUM, reason="optional extra 'numerical' missing")

DECAY: dict[str, Any] = {
    "name": "radioactive decay",
    "states": [{"name": "N", "initial": 1000, "unit": "count"}],
    "equations": {"N": "-lam*N"},
    "parameters": [{"name": "lam", "value": 0.3, "unit": "1/s"}],
    "t_span": [0, 10],
    "independent_unit": "s",
    "reference": [{"state": "N", "expression": "1000*exp(-lam*t)"}],
}
GROWTH: dict[str, Any] = {
    "name": "exponential growth",
    "states": [{"name": "P", "initial": 2}],
    "equations": {"P": "r*P"},
    "parameters": [{"name": "r", "value": 0.4}],
    "t_span": [0, 5],
    "rtol": 1e-9,
    "atol": 1e-12,
    "reference": [{"state": "P", "expression": "2*exp(r*t)"}],
}
OSCILLATOR: dict[str, Any] = {
    "name": "harmonic oscillator",
    "states": [{"name": "x", "initial": 1}, {"name": "v", "initial": 0}],
    "equations": {"x": "v", "v": "-w^2*x"},
    "parameters": [{"name": "w", "value": 2}],
    "t_span": [0, 20],
    "rtol": 1e-8,
    "atol": 1e-10,
    "invariants": [{"name": "energy", "expression": "v^2/2 + w^2*x^2/2", "tolerance": 1e-5}],
    "reference": [
        {"state": "x", "expression": "cos(w*t)"},
        {"state": "v", "expression": "-w*sin(w*t)"},
    ],
}
# two-compartment chain a -> b -> (out): coupled linear system with a closed form
CHAIN: dict[str, Any] = {
    "name": "two-compartment chain",
    "states": [{"name": "a", "initial": 1}, {"name": "b", "initial": 0}],
    "equations": {"a": "-k1*a", "b": "k1*a - k2*b"},
    "parameters": [{"name": "k1", "value": 1.0}, {"name": "k2", "value": 0.25}],
    "t_span": [0, 12],
    "solver": "LSODA",
    "rtol": 1e-8,
    "atol": 1e-11,
    "invariants": [],
    "reference": [
        {"state": "a", "expression": "exp(-k1*t)"},
        {"state": "b", "expression": "k1/(k2 - k1)*(exp(-k1*t) - exp(-k2*t))"},
    ],
}
LOTKA: dict[str, Any] = {
    "name": "predator-prey",
    "states": [{"name": "prey", "initial": 10}, {"name": "pred", "initial": 5}],
    "equations": {"prey": "a*prey - b*prey*pred", "pred": "d*prey*pred - c*pred"},
    "parameters": [
        {"name": "a", "value": 1.1},
        {"name": "b", "value": 0.4},
        {"name": "c", "value": 0.4},
        {"name": "d", "value": 0.1},
    ],
    "t_span": [0, 30],
    "rtol": 1e-8,
    "atol": 1e-10,
    "invariants": [
        {
            "name": "Lotka-Volterra integral",
            "expression": "d*prey - c*log(prey) + b*pred - a*log(pred)",
            "tolerance": 1e-5,
        }
    ],
}


@pytest.fixture(scope="module")
def engine() -> ComputeEngine:
    return ComputeEngine()


def simulate(engine: ComputeEngine, spec: dict[str, Any], **kw: Any) -> ComputationRecord:
    return asyncio.run(engine.compute(OPERATION, spec, origin={"actor": "user:test"}, **kw))


def completed(engine: ComputeEngine, spec: dict[str, Any]) -> ComputationRecord:
    rec = simulate(engine, spec)
    assert rec.status == "completed", rec.errors
    return rec


def failed(engine: ComputeEngine, spec: dict[str, Any], code: str) -> ComputationRecord:
    rec = simulate(engine, spec)
    assert rec.status in ("failed", "timed_out", "cancelled"), rec.output
    assert rec.errors[0]["code"] == code, rec.errors
    assert rec.verification.status == "not_verified" and rec.output is None
    return rec


def invalid(spec: dict[str, Any], fragment: str) -> None:
    with pytest.raises(ComputeError) as exc:
        simulate(ComputeEngine(), spec)
    assert exc.value.code == "invalid_request"
    assert fragment in json.dumps(exc.value.detail, ensure_ascii=False), exc.value.detail


def methods(rec: ComputationRecord) -> dict[str, str]:
    return {c.method: c.outcome for c in rec.verification.checks}


# ---- 1-4: known systems against analytical solutions ------------------------------------


@needs_scipy
def test_exponential_decay_matches_the_analytical_solution(engine: ComputeEngine) -> None:
    rec = completed(engine, DECAY)
    out = rec.output
    for t, n in zip(out["t"], out["states"]["N"], strict=True):
        assert abs(n - 1000 * math.exp(-0.3 * t)) <= 1e-6 * 1000 * 5  # rtol 1e-6, generous
    assert out["points"] == 101 and out["t"][0] == 0 and out["t"][-1] == 10
    assert rec.verification.status == "numerically_verified"
    assert methods(rec) == {
        "solver_status": "passed",
        "finite_values": "passed",
        "initial_conditions": "passed",
        "tolerance_refinement": "passed",
        "analytical_comparison": "passed",
    }
    assert rec.input_units == {"N": "count", "lam": "1/s", "t": "s"}
    assert "represent reality" in " ".join(rec.limitations)
    assert out["solver"]["method"] == "RK45" and out["solver"]["success"] is True
    assert out["solver"]["nfev"] > 0 and out["diagnostics"]["estimated_global_error"] < 1e-3


@needs_scipy
def test_exponential_growth_matches_the_analytical_solution(engine: ComputeEngine) -> None:
    rec = completed(engine, GROWTH)
    final = rec.output["final"]["P"]
    assert abs(final - 2 * math.exp(2.0)) / (2 * math.exp(2.0)) < 1e-7
    assert rec.verification.status == "numerically_verified"
    assert rec.output["tolerances"] == {"rtol": 1e-9, "atol": 1e-12}


@needs_scipy
def test_harmonic_oscillator_conserves_energy_and_follows_cosine(engine: ComputeEngine) -> None:
    rec = completed(engine, OSCILLATOR)
    out = rec.output
    for t, x in zip(out["t"], out["states"]["x"], strict=True):
        assert abs(x - math.cos(2 * t)) < 1e-5
    assert out["range"]["x"]["max"] <= 1 + 1e-6 and out["range"]["x"]["min"] >= -1 - 1e-6
    m = methods(rec)
    assert m["invariant"] == "passed" and m["analytical_comparison"] == "passed"
    assert out["diagnostics"]["invariants"]["energy"]["max_drift"] < 1e-5
    assert rec.verification.status == "numerically_verified"
    # never labelled symbolic: no symbolic verification is performed for simulations
    assert all(c.kind == "numerical" for c in rec.verification.checks)


@needs_scipy
@pytest.mark.parametrize("spec", [CHAIN, LOTKA], ids=["chain", "lotka-volterra"])
def test_coupled_systems(engine: ComputeEngine, spec: dict[str, Any]) -> None:
    rec = completed(engine, spec)
    assert rec.verification.status == "numerically_verified", rec.verification.summary
    assert set(rec.output["states"]) == {s["name"] for s in spec["states"]}
    if spec is CHAIN:
        b_max = rec.output["range"]["b"]["max"]
        # b peaks at t* = ln(k1/k2)/(k1-k2) with value (k2/k1)^(k2/(k1-k2))
        assert abs(b_max - 0.25 ** (0.25 / 0.75)) < 1e-2  # sampled on the output grid
        assert rec.output["solver"]["method"] == "LSODA"


@needs_scipy
def test_stiff_system_with_an_implicit_solver(engine: ComputeEngine) -> None:
    robertson = {
        "name": "Robertson kinetics",
        "states": [
            {"name": "a", "initial": 1},
            {"name": "b", "initial": 0},
            {"name": "c", "initial": 0},
        ],
        "equations": {
            "a": "-0.04*a + 10000*b*c",
            "b": "0.04*a - 10000*b*c - 30000000*b^2",
            "c": "30000000*b^2",
        },
        "t_span": [0, 40],
        "solver": "BDF",
        "atol": 1e-10,
        "invariants": [{"name": "mass", "expression": "a + b + c", "tolerance": 1e-6}],
    }
    rec = completed(engine, robertson)
    assert rec.verification.status == "numerically_verified"
    assert methods(rec)["invariant"] == "passed"


# ---- 5-8: validation of the specification --------------------------------------------------


@pytest.mark.parametrize(
    "expr",
    ["__import__('os')", "y.__class__", "open(1)", "lambda: y", "y; y", "foo(y)", "y +"],
)
def test_invalid_expressions_are_rejected(expr: str) -> None:
    invalid({**DECAY, "equations": {"N": expr}, "reference": []}, "equation dN/dt")


def test_unknown_symbols_are_rejected() -> None:
    invalid({**DECAY, "parameters": [], "reference": []}, "unknown symbol(s) lam")
    invalid({**DECAY, "equations": {"N": "-lam*M"}, "reference": []}, "unknown symbol(s) M")
    invalid(
        {**DECAY, "reference": [{"state": "N", "expression": "N*exp(-lam*t)"}]},
        "reference solution of N",
    )
    invalid({**OSCILLATOR, "invariants": [{"name": "E", "expression": "q^2"}]}, "invariant 'E'")


@pytest.mark.parametrize(
    ("states", "fragment"),
    [
        ([{"name": "N", "initial": float("nan")}], "finite"),
        ([{"name": "N", "initial": "ten"}], "valid number"),
        ([{"name": "N"}], "initial"),
        ([{"name": "N", "initial": 1e400}], "finite"),
    ],
)
def test_invalid_initial_conditions_are_rejected(states: list[Any], fragment: str) -> None:
    with pytest.raises(ComputeError) as exc:
        asyncio.run(
            ComputeEngine().compute(
                OPERATION, {**DECAY, "states": states, "reference": []}, origin={}
            )
        )
    assert exc.value.code == "invalid_request"
    assert fragment in json.dumps(exc.value.detail).lower() or fragment == "finite"


def test_duplicate_missing_and_extra_names_are_rejected() -> None:
    two = [{"name": "N", "initial": 1}, {"name": "N", "initial": 2}]
    invalid({**DECAY, "states": two, "reference": []}, "duplicate name 'N'")
    invalid({**DECAY, "parameters": [{"name": "N", "value": 1}], "reference": []}, "duplicate")
    invalid(
        {
            **DECAY,
            "states": [{"name": "t", "initial": 1}],
            "equations": {"t": "1"},
            "reference": [],
        },
        "duplicate name 't'",
    )
    invalid({**OSCILLATOR, "equations": {"x": "v"}}, "without an equation: v")
    invalid({**DECAY, "equations": {"N": "-N", "Q": "1"}, "reference": []}, "unknown state(s): Q")
    invalid({**DECAY, "t_span": [5, 5]}, "t1 > t0")
    invalid({**DECAY, "t_eval": [0, 2, 1]}, "strictly increasing")
    invalid({**DECAY, "t_eval": [0, 20]}, "inside t_span")
    invalid({**DECAY, "solver": "Euler"}, "solver")
    invalid({**DECAY, "states": [{"name": "sin", "initial": 1}]}, "not a valid variable name")
    invalid({**DECAY, "code": "print(1)"}, "Extra inputs are not permitted")


# ---- 9-13: numerical failure modes ---------------------------------------------------------


@needs_scipy
def test_non_finite_results_stop_the_simulation(engine: ComputeEngine) -> None:
    spec = {
        "name": "log of a vanishing state",
        "states": [{"name": "y", "initial": 1}, {"name": "z", "initial": 0}],
        "equations": {"y": "-1", "z": "log(y)"},
        "t_span": [0, 2],
    }
    rec = failed(engine, spec, "non_finite")
    assert rec.errors[0]["state"] == "z" and 0.9 < rec.errors[0]["at"] <= 1.01


@needs_scipy
def test_solver_failure_is_reported(engine: ComputeEngine) -> None:
    blowup = {
        "name": "finite-time blow-up",
        "states": [{"name": "y", "initial": 1}],
        "equations": {"y": "y^2"},
        "t_span": [0, 2],
    }
    rec = simulate(engine, blowup)
    assert rec.status == "failed"
    assert rec.errors[0]["code"] in ("solver_failed", "non_finite")
    if rec.errors[0]["code"] == "solver_failed":
        assert 0.99 < rec.errors[0]["reached"] <= 1.0001  # the solution blows up at t = 1


@needs_scipy
def test_resource_limits(engine: ComputeEngine) -> None:
    low = ComputeEngine(LOW_MEMORY)
    nine = [{"name": f"s{i}", "initial": 1} for i in range(9)]
    failed(
        low,
        {
            "name": "many",
            "states": nine,
            "equations": {f"s{i}": "-1" for i in range(9)},
            "t_span": [0, 1],
        },
        "limit_exceeded",
    )
    failed(low, {**DECAY, "output_points": 501}, "limit_exceeded")
    many_params = [{"name": f"p{i}", "value": 1} for i in range(16)]
    failed(low, {**DECAY, "parameters": [*DECAY["parameters"], *many_params]}, "limit_exceeded")
    # output size: points x states over the byte limit
    eight = [{"name": f"s{i}", "initial": 1} for i in range(8)]
    rec = failed(
        engine,
        {
            "name": "wide output",
            "states": eight,
            "equations": {f"s{i}": "-s0" for i in range(8)},
            "t_span": [0, 1],
            "output_points": 2000,
        },
        "limit_exceeded",
    )
    assert rec.errors[0]["estimated_bytes"] > STANDARD.max_output_bytes
    # expression size over the total budget
    big = "+".join(["lam*N"] * 60)
    tight = ComputeEngine(STANDARD.model_copy(update={"sim_max_total_nodes": 200}))
    failed(tight, {**DECAY, "equations": {"N": big}, "reference": []}, "limit_exceeded")
    # solver evaluations, counted independently of SciPy
    stiff = {
        "name": "stiff with an explicit solver",
        "states": [{"name": "y", "initial": 1}],
        "equations": {"y": "-100000*(y - cos(t))"},
        "t_span": [0, 10],
        "solver": "RK45",
    }
    budget = ComputeEngine(STANDARD.model_copy(update={"sim_max_evaluations": 2000}))
    rec = failed(budget, stiff, "limit_exceeded")
    assert "stiff" in rec.errors[0]["message"] and rec.errors[0]["evaluations"] == 2000


LONG = {
    "name": "long oscillation",
    "states": [{"name": "x", "initial": 1}, {"name": "v", "initial": 0}],
    "equations": {"x": "v", "v": "-x"},
    "t_span": [0, 100000],
    "rtol": 1e-12,
    "atol": 1e-14,
    "solver": "DOP853",
}


@needs_scipy
def test_timeout_and_cancellation() -> None:
    lim = STANDARD.model_copy(update={"timeout_s": 2.0, "sim_max_evaluations": 10_000_000})
    rec = simulate(ComputeEngine(lim), LONG)
    assert rec.status == "timed_out" and rec.errors[0]["code"] == "timeout"
    cpu = STANDARD.model_copy(update={"cpu_s": 2, "timeout_s": 30, "sim_max_evaluations": 10**7})
    rec = simulate(ComputeEngine(cpu), LONG)
    assert rec.status == "failed" and rec.errors[0]["code"] == "cpu_limit"

    async def cancelled() -> ComputationRecord:
        ev = asyncio.Event()
        asyncio.get_running_loop().call_later(1.0, ev.set)
        eng = ComputeEngine(STANDARD.model_copy(update={"sim_max_evaluations": 10_000_000}))
        return await eng.compute(OPERATION, LONG, origin={}, cancel=ev)

    rec = asyncio.run(cancelled())
    assert rec.status == "cancelled" and rec.verification.status == "not_verified"


@needs_scipy
def test_verification_failures_are_not_presented_as_verified(engine: ComputeEngine) -> None:
    wrong_invariant = {**DECAY, "invariants": [{"name": "N is constant", "expression": "N"}]}
    rec = completed(engine, wrong_invariant)
    assert rec.verification.status == "not_verified"
    assert methods(rec)["invariant"] == "failed"
    assert "Verification failed" in rec.verification.summary
    wrong_reference = {**DECAY, "reference": [{"state": "N", "expression": "1000*exp(-2*lam*t)"}]}
    rec = completed(engine, wrong_reference)
    assert rec.verification.status == "not_verified"
    assert methods(rec)["analytical_comparison"] == "failed"
    # with no evaluation budget left for the refinement run, that check is inconclusive and
    # the result is only partially verified (never numerically verified)
    tiny = ComputeEngine(STANDARD.model_copy(update={"sim_max_evaluations": 150}))
    rec = completed(tiny, {**DECAY, "reference": []})
    assert methods(rec)["tolerance_refinement"] == "inconclusive"
    assert rec.verification.status == "partially_verified"


@needs_scipy
def test_simulation_is_reproducible(engine: ComputeEngine) -> None:
    a, b = completed(engine, DECAY), completed(engine, DECAY)
    assert a.output["states"] == b.output["states"] and a.output["t"] == b.output["t"]
    assert a.reproducibility.request_digest == b.reproducibility.request_digest
    assert a.libraries.get("scipy") and a.libraries.get("numpy")


# ---- in-process: the same logic, measured by coverage ----------------------------------------


@needs_scipy
@pytest.mark.parametrize("spec", [DECAY, GROWTH, OSCILLATOR, CHAIN, LOTKA])
def test_ode_in_process(spec: dict[str, Any]) -> None:
    r = worker.handle(
        {"operation": OPERATION, "params": spec, "limits": STANDARD.model_dump(mode="json")},
        {},
        arm_hook=False,
    )
    assert r["ok"], r.get("error")
    assert r["verification"]["status"] == "numerically_verified"
    assert r["normalized"]["equations"]


@needs_scipy
def test_ode_errors_in_process() -> None:
    def run(spec: dict[str, Any], limits: Any = STANDARD) -> dict[str, Any]:
        return worker.handle(
            {"operation": OPERATION, "params": spec, "limits": limits.model_dump(mode="json")},
            {},
            arm_hook=False,
        )

    assert run({**DECAY, "equations": {"N": "-N/(t-t)"}, "reference": []})["error"]["code"] == (
        "non_finite"
    )
    assert run({**DECAY, "equations": {"N": "exp(exp(N))"}, "reference": []})["error"]["code"] in (
        "non_finite",
        "solver_failed",
    )
    tight = STANDARD.model_copy(update={"sim_max_evaluations": 100})
    assert run({**LONG, "t_span": [0, 1000]}, tight)["error"]["code"] == "limit_exceeded"
    out = run({**DECAY, "t_eval": [0, 1, 2.5, 10], "max_step": 0.5})
    assert out["ok"] and out["output"]["t"] == [0, 1, 2.5, 10]


# ---- understanding requests ---------------------------------------------------------------


def test_interpret_english_and_arabic_simulation_requests() -> None:
    en = interpret("Simulate dy/dt = -k*y with y(0) = 10 and k = 0.5 from t = 0 to 10")
    assert en is not None and en.tool_id == OPERATION and en.language == "en"
    assert en.arguments["equations"] == {"y": "-k*y"}
    assert en.arguments["parameters"][0]["value"] == 0.5
    ar = interpret("حاكِ dN/dt = r*N*(1 - N/K) مع N(0) = ١٠ و r = 0.3 و K = 100 من 0 إلى 50")
    assert ar is not None and ar.language == "ar" and ar.arguments["t_span"] == [0.0, 50.0]
    SimulationSpec.model_validate(ar.arguments)
    # nothing is guessed: a missing parameter, an unsafe expression or no span gives None
    assert interpret("simulate dy/dt = -k*y with y(0)=1 from 0 to 5") is None
    assert interpret('simulate dy/dt = __import__("os") with y(0)=1 from 0 to 5') is None
    assert interpret("simulate dy/dt = -y with y(0)=1") is None
    assert interpret("dy/dt = -y with y(0)=1 from 0 to 5") is None  # not asked to simulate


# ---- 14, 17: tools, Guardian, persistence, API ---------------------------------------------


def compute_env(tmp: Path) -> Any:
    e = make_env(tmp)
    e.svc.base = ToolContext(
        workspace=e.svc.base.workspace, compute=ComputeService(e.db, ComputeEngine())
    )
    return e


def test_simulation_tool_definition_and_guardian(tmp_path: Path) -> None:
    e = compute_env(tmp_path)
    d = next(t.definition for t in e.registry.list() if t.definition.id == OPERATION)
    assert d.required_capabilities == ("compute.structured",) and d.risk == 0
    assert d.side_effect == "compute" and d.input_schema["additionalProperties"] is False
    assert d.timeout_s > STANDARD.timeout_s + 0  # the worker's own timeout fires first
    # arguments outside the schema (code, paths) are refused before anything runs; without
    # NumPy/SciPy the tool is unavailable and refused even earlier
    expected = "invalid_arguments" if HAS_NUM else "tool_unavailable"
    bad = e.run(OPERATION, {**DECAY, "code": "import os"})
    assert bad.status == "refused" and bad.error["code"] == expected
    bad = e.run(OPERATION, {**DECAY, "equations": {"N": "open('/etc/passwd')"}})
    assert bad.status == "refused" and bad.error["code"] == expected
    # the user can switch the tool off
    e.registry.set_enabled(OPERATION, False, actor="user:owner")
    off = e.run(OPERATION, DECAY)
    assert off.status == "refused" and off.error["code"] == "tool_disabled"
    health = {h["tool_id"]: h for h in e.svc.health()}
    assert health[OPERATION]["state"] == "disabled"
    e.registry.set_enabled(OPERATION, True, actor="user:owner")
    if not HAS_NUM:
        assert health[OPERATION]["state"] in ("disabled", "unavailable")
    assert e.guardian.audit.verify().ok
    e.db.close()


@needs_scipy
def test_simulation_through_guardian_is_persisted(tmp_path: Path) -> None:
    e = compute_env(tmp_path)
    rec = e.run(OPERATION, DECAY)  # agent actor; R0 compute.structured
    assert rec.status == "completed", rec.error
    out = rec.result["output"]
    sid = out["computation_id"]
    assert out["verification"]["status"] == "numerically_verified"
    assert "represent reality" in out["text"] and len(out["text"]) <= 3000
    assert any(r.action == f"execute:{OPERATION}" for r in e.guardian.audit.recent(50))
    d = e.svc.deliverable(rec.id)
    assert d["simulation"]["simulation_id"] == sid and d["simulation"]["specification_digest"]
    assert d["verification_status"] == "numerically_verified" and d["trust"] == "untrusted"
    failing = e.run(OPERATION, {**DECAY, "equations": {"N": "log(N - 2000)"}, "reference": []})
    assert failing.status == "failed" and failing.error["code"] == "non_finite"
    fid = failing.error["computation_id"]
    e.db.close()
    db = Database.open(tmp_path / "tools.db")  # after a restart
    svc = ComputeService(db)
    row = svc.get(sid)
    assert row is not None and row.operation == OPERATION and row.execution_id == rec.id
    assert row.record["parameters"]["name"] == "radioactive decay"
    assert row.record["output"]["final"]["N"] == out["result"]["final"]["N"]
    assert svc.get(fid).status == "failed"  # type: ignore[union-attr]
    assert {r.id for r in svc.list(operation=OPERATION)} == {sid, fid}
    db.close()


@needs_scipy
def test_simulation_api(client: Any, auth: dict[str, str]) -> None:
    created = client.post("/api/v1/simulations", json={"specification": OSCILLATOR}, headers=auth)
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["execution"]["status"] == "completed"
    sid = body["simulation"]["simulation_id"]
    assert body["simulation"]["verification_status"] == "numerically_verified"
    got = client.get(f"/api/v1/simulations/{sid}", headers=auth).json()
    assert got["name"] == "harmonic oscillator" and got["parameters"] == {"w": 2}
    assert "represent reality" in got["note"] and "states" in got
    spec = client.get(f"/api/v1/simulations/{sid}/specification", headers=auth).json()
    assert spec["specification"]["equations"] == {"x": "v", "v": "-w^2*x"}
    assert spec["request_digest"]
    data = client.get(
        f"/api/v1/simulations/{sid}/data",
        params={"offset": 10, "limit": 5, "states": "x"},
        headers=auth,
    ).json()
    assert data["count"] == 5 and list(data["states"]) == ["x"] and data["total_points"] == 101
    assert (
        client.get(
            f"/api/v1/simulations/{sid}/data", params={"limit": 5000}, headers=auth
        ).status_code
        == 422
    )
    ver = client.get(f"/api/v1/simulations/{sid}/verification", headers=auth).json()
    assert {c["method"] for c in ver["verification"]["checks"]} >= {"tolerance_refinement"}
    listed = client.get("/api/v1/simulations", headers=auth).json()["items"]
    assert [i["simulation_id"] for i in listed] == [sid]
    assert client.get("/api/v1/simulations/nope", headers=auth).status_code == 404
    assert client.get("/api/v1/simulations").status_code == 401
    bad = client.post(
        "/api/v1/simulations",
        json={"specification": {**OSCILLATOR, "equations": {"x": "v"}}},
        headers=auth,
    )
    assert bad.status_code == 201 and bad.json()["execution"]["status"] == "refused"
    assert bad.json()["simulation"] is None


def test_simulation_api_respects_disabled_tools(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from vector.api.app import build_context, create_app
    from vector.kernel.config import load_settings

    settings = load_settings(
        profile="test", data_dir=str(tmp_path / "d"), frontend_dist=str(tmp_path / "x")
    ).model_copy(update={"tools_enabled": False})
    ctx = build_context(settings)
    with TestClient(create_app(settings, ctx), base_url="http://127.0.0.1:8765") as c:
        r = c.post(
            "/api/v1/simulations",
            json={"specification": DECAY},
            headers={"Authorization": f"Bearer {ctx.token}"},
        )
        assert r.status_code == 403
    ctx.close()


# ---- 15: agents ---------------------------------------------------------------------------


@needs_scipy
def test_agents_propose_and_inspect_simulations(tmp_path: Path) -> None:
    rig = make_rig(tmp_path / "core.db", tools=planning_tools())
    e = make_env(tmp_path, db=rig.db)
    e.svc.base = ToolContext(
        workspace=e.svc.base.workspace, compute=ComputeService(rig.db, ComputeEngine())
    )
    co = rig.core.coordinator
    co.tools = e.svc
    run = asyncio.run(co.run("Simulate dy/dt = -k*y with y(0) = 10 and k = 0.5 from t = 0 to 10"))
    view = co.get(run.id)
    agents = {a["agent_id"] for a in view["assignments"]}
    assert "mathematics" in agents and "verification" in agents
    proposed = [x for x in view["events"] if x["kind"] == "tool_proposed"]
    assert proposed and {p["detail"]["tool_id"] for p in proposed} == {OPERATION}
    assert all(p["detail"]["status"] == "completed" for p in proposed)
    findings = [
        f for r in view["results"] for f in r["body"]["findings"] if f["epistemic"] == "computed"
    ]
    assert findings and findings[0]["statement"].startswith("Simulated with science.simulate_ode")
    assert "simulation " in findings[0]["statement"] and "verification:" in findings[0]["statement"]
    assert findings[0]["evidence"][0]["source_kind"] == "tool"
    results = [r["body"] for r in view["results"] if r["agent_id"] == "mathematics"]
    assert any("represent reality" in u for r in results for u in r["uncertainties"])
    comps = view["run"]["report"]["tools"]["computations"]
    assert comps and comps[0]["simulation_id"] and comps[0]["specification_digest"]
    assert comps[0]["verification_status"] in ("numerically_verified", "partially_verified")
    # the agents proposed a structured specification, never code
    msgs = [m for m in view["messages"] if m["kind"] == "tool_result"]
    assert msgs and all("simulation" in m["body"] for m in msgs)
    rows = ComputeService(rig.db).list(operation=OPERATION)
    assert len(rows) == len(proposed)
    assert rows[0].record["parameters"]["equations"] == {"y": "-k*y"}
    rig.db.close()


def test_verification_agent_flags_simulations_that_are_not_numerically_verified() -> None:
    from vector.agents.behaviours import RunContext
    from vector.agents.protocol import AgentResult, Assignment, Finding
    from vector.agents.verification import verify

    def result(status: str) -> AgentResult:
        return AgentResult(
            agent_id="mathematics",
            assignment_id="A1",
            status="completed",
            findings=(
                Finding(
                    id="F1",
                    kind="observation",
                    statement=f"Simulated with science.simulate_ode (simulation s1, "
                    f"specification abc; verification: {status}): ...",
                    epistemic="computed",
                ),
            ),
        )

    a = Assignment(
        assignment_id="V1",
        run_id="R1",
        agent_id="verification",
        agent_version="0.4.0",
        objective="verify",
        instructions=("verify",),
        required_outputs=("verdict",),
        acceptance_criteria=("checked",),
        timeout_s=30,
    )
    ctx = RunContext()
    flagged = verify(a, {"A1": result("partially_verified")}, ctx)
    assert any("simulation" in f.statement for f in flagged.findings)
    clean = verify(a, {"A1": result("numerically_verified")}, ctx)
    assert not any("relies on a simulation" in f.statement for f in clean.findings)


# ---- 16: research --------------------------------------------------------------------------


@needs_scipy
def test_research_report_keeps_simulations_apart(tmp_path: Path) -> None:
    r = make(tmp_path, None)
    r.tools.base = ToolContext(
        workspace=r.tools.base.workspace, compute=ComputeService(r.db, ComputeEngine())
    )
    rid = r.create(QUESTION)["run"]["research_id"]
    out = asyncio.run(
        r.engine.compute(
            rid,
            OPERATION,
            DECAY,
            actor="user:owner",
            purpose="what a 0.3/s decay constant implies over 10 s",
        )
    )
    assert out["execution"]["status"] == "completed"
    sim = out["simulation"]
    assert sim and sim["verification_status"] == "numerically_verified"
    assert out["calculation"] is None  # a simulation is not listed as a calculation
    view = r.engine.get(rid)
    assert [s["simulation_id"] for s in view["simulations"]] == [out["computation_id"]]
    assert view["calculations"] == []
    rep = r.cont(rid)["report"]
    body = rep["body"]
    assert len(body["simulations"]) == 1 and body["calculations"] == []
    assert "data" not in json.dumps(body["simulations"])  # bounded: no trajectory arrays
    assert all(f.get("claim_id") for f in body["findings"])
    assert not any(out["computation_id"] in json.dumps(f) for f in body["findings"])
    assert any(
        "do not establish that those models represent reality" in x for x in body["limitations"]
    )
    md = rep["markdown"]
    assert "## Simulations" in md and "A simulation cannot independently establish" in md
    assert md.index("## Simulations") < md.index("## Hypotheses")
    assert "radioactive decay" in md and "dN/dt = -lam*N" in md
    r.db.close()


# ---- 18: base installation -----------------------------------------------------------------


def test_base_install_without_scientific_packages(tmp_path: Path) -> None:
    script = textwrap.dedent(
        """
        import asyncio, importlib.abc, json, sys
        class Block(importlib.abc.MetaPathFinder):
            def find_spec(self, name, path=None, target=None):
                if name.split(".")[0] in {"sympy", "mpmath", "numpy", "scipy", "pint"}:
                    raise ImportError("blocked: " + name)
        sys.meta_path.insert(0, Block())
        import vector.api.app, vector.simulation, vector.tools
        from vector.scientific import ComputeEngine
        from vector.scientific import availability
        from vector.simulation import OPERATION, SimulationSpec
        from vector.simulation.understand import interpret
        availability.installed = lambda name: name not in {"numpy", "scipy", "sympy", "pint"}
        spec = json.loads(sys.argv[1])
        SimulationSpec.model_validate(spec)  # validation needs no optional package
        assert interpret("simulate dy/dt = -y with y(0)=1 from 0 to 1") is not None
        rec = asyncio.run(ComputeEngine().compute(OPERATION, spec, origin={}))
        assert rec.status == "failed", rec.status
        assert rec.errors[0]["code"] == "dependency_unavailable", rec.errors
        bad = [m for m in sys.modules if m.split(".")[0] in {"numpy", "scipy", "sympy", "pint"}]
        assert not bad, bad
        print("ok")
        """
    )
    out = subprocess.run(  # noqa: S603
        [sys.executable, "-c", script, json.dumps(DECAY)],
        capture_output=True,
        text=True,
        timeout=120,
        cwd=tmp_path,
    )
    assert out.returncode == 0, out.stderr[-2000:]
    assert out.stdout.strip().endswith("ok")


@needs_scipy
def test_a_simulation_is_remembered_in_project_memory_by_the_owner(
    client: Any, auth: dict[str, str], ctx: Any
) -> None:
    from tests.test_research import add_project

    add_project(ctx.db, "P1")
    sid = client.post(
        "/api/v1/simulations", json={"specification": OSCILLATOR}, headers=auth
    ).json()["simulation"]["simulation_id"]
    made = client.post(f"/api/v1/simulations/{sid}/memory", json={"project_id": "P1"}, headers=auth)
    assert made.status_code == 201, made.text
    assert made.json()["created"]
    listed = client.get(
        f"/api/v1/science/computations/{sid}/memory", params={"project_id": "P1"}, headers=auth
    ).json()["items"]
    assert len(listed) == 1 and listed[0]["status"] == "active"
    rec = listed[0]
    assert rec["epistemic"] == "system_record" and rec["project_id"] == "P1"
    assert "harmonic oscillator" in rec["content"] and sid in rec["content"]
    assert "numerically verified" in rec["content"]
    assert "truth is not established" in rec["content"]
    detail = client.get(f"/api/v1/memory/{rec['memory_id']}", headers=auth).json()
    refs = detail["memory"]["provenance"]["references"]
    assert refs["computation"] == sid and refs["request_digest"] and refs["execution_id"]
    # the same simulation twice is one memory (reinforced, not duplicated)
    again = client.post(
        f"/api/v1/simulations/{sid}/memory", json={"project_id": "P1"}, headers=auth
    )
    assert again.status_code == 201 and not again.json()["created"]
    # owner only, existing project, existing simulation; every reference is audited
    assert (
        client.post(f"/api/v1/simulations/{sid}/memory", json={"project_id": "P1"}).status_code
        == 401
    )
    nope = client.post(
        f"/api/v1/simulations/{sid}/memory", json={"project_id": "nope"}, headers=auth
    )
    assert nope.status_code == 404
    gone = client.post("/api/v1/simulations/nope/memory", json={"project_id": "P1"}, headers=auth)
    assert gone.status_code == 404
    acts = [e.action for e in ctx.guardian.audit.recent(100)]
    assert acts.count("computation.memory_reference") == 2
