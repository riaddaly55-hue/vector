"""Engineering Intelligence V0 (Day 15). Offline and deterministic.

Library tests drive ``EngineeringEngine`` with a ``submit`` that runs the computation worker
in-process (``worker.handle(..., arm_hook=False)``), so coverage measures the engineering and
model-evaluation code. Integration tests go through the tool service, Guardian, the real
isolated worker and SQLite. Tests that simulate need NumPy/SciPy and skip without them; the
energy-use template needs no optional package, and the base-install test blocks them all.
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import textwrap
import uuid
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from tests.test_core import make_rig
from tests.test_research import QUESTION, make
from tests.test_tools import make_env
from vector.api.app import planning_tools
from vector.engineering import FEASIBILITY, EngineeringProblem
from vector.engineering import report as eng_report
from vector.engineering.analysis import EngineeringEngine, candidates
from vector.engineering.compare import compare
from vector.engineering.constraints import collect, evaluate
from vector.engineering.model import resolve
from vector.engineering.requirements import extract
from vector.engineering.spec import Condition
from vector.engineering.understand import interpret
from vector.engineering.verify import Claim, check_claim, verify
from vector.persistence import Database
from vector.scientific import STANDARD, ComputeEngine, worker
from vector.scientific import availability as avail
from vector.tools import ComputeService, EngineeringService, ToolContext

MIGRATIONS = Path(__file__).resolve().parents[1] / "src/vector/persistence/migrations"
HAS_NUM = avail.installed("numpy") and avail.installed("scipy")
HAS_SYMPY = avail.installed("sympy")
needs_scipy = pytest.mark.skipif(not HAS_NUM, reason="optional extra 'numerical' missing")

MSD: dict[str, Any] = {
    "name": "Damper selection for a test mass",
    "domain": "mechanical_vibration",
    "statement": "Choose a damper for a 1 kg mass on a 100 N/m spring released from 0.1 m. "
    "The max_displacement must stay below 0.12 m. It should minimise settling_time_estimate.",
    "model": {"template": "mass_spring_damper", "horizon": [0, 20]},
    "parameters": [
        {"name": "m", "value": 1, "unit": "kg"},
        {"name": "k", "value": 100, "unit": "N/m"},
        {"name": "F", "value": 0, "unit": "N"},
        {"name": "x0", "value": 0.1, "unit": "m"},
        {"name": "v0", "value": 0, "unit": "m/s"},
    ],
    "design_variables": [{"name": "c", "unit": "N*s/m", "lower": 1, "upper": 15}],
    "objectives": [{"id": "O1", "quantity": "settling_time_estimate", "direction": "minimize"}],
    "requirements": [
        {
            "id": "R1",
            "text": "Residual motion must be small",
            "criterion": {
                "quantity": "final_displacement",
                "operator": "between",
                "value": -0.005,
                "upper": 0.005,
                "unit": "m",
            },
        }
    ],
    "candidates": [
        {"id": "A", "name": "light damper", "values": {"c": 2}},
        {"id": "B", "name": "medium damper", "values": {"c": 8}},
    ],
}
ENERGY: dict[str, Any] = {
    "name": "Pump motor efficiency",
    "domain": "energy",
    "statement": "Compare two motors for a 750 W pump. "
    "Annual energy_in_kwh must be at most 2500 kWh.",
    "model": {"template": "energy_use"},
    "parameters": [
        {"name": "P_out", "value": 750, "unit": "W"},
        {"name": "hours", "value": 8, "unit": "h/day"},
        {"name": "days", "value": 300, "unit": "day"},
    ],
    "design_variables": [{"name": "eta", "unit": "1"}],
    "objectives": [{"id": "O1", "quantity": "energy_in_kwh", "direction": "minimize"}],
    "candidates": [
        {"id": "M1", "name": "IE2 motor", "values": {"eta": 0.84}},
        {"id": "M2", "name": "IE3 motor", "values": {"eta": 0.89}},
    ],
}
THERMAL: dict[str, Any] = {
    "name": "Cooling of a steel block",
    "domain": "thermal",
    "statement": "A block cools in air.",
    "model": {"template": "lumped_thermal", "horizon": [0, 20000]},
    "parameters": [
        {"name": "m", "value": 2, "unit": "kg"},
        {"name": "cp", "value": 500, "unit": "J/(kg*K)"},
        {"name": "h", "value": 10, "unit": "W/(m^2*K)"},
        {"name": "A", "value": 0.1, "unit": "m^2"},
        {"name": "T_inf", "value": 293, "unit": "K"},
        {"name": "T0", "value": 393, "unit": "K"},
        {"name": "Q", "value": 0, "unit": "W"},
        {"name": "k_s", "value": 45, "unit": "W/(m*K)"},
        {"name": "L_c", "value": 0.01, "unit": "m"},
    ],
    "constraints": [
        {
            "id": "K1",
            "condition": {
                "quantity": "final_temperature",
                "operator": "<=",
                "value": 300,
                "unit": "K",
            },
        }
    ],
}
AXIAL: dict[str, Any] = {
    "name": "Tie rod check",
    "domain": "mechanical",
    "statement": "A steel tie rod carries a tensile load.",
    "model": {"template": "axial_member"},
    "parameters": [
        {"name": "F", "value": 10000, "unit": "N"},
        {"name": "L", "value": 1, "unit": "m"},
        {"name": "E", "value": 2.0e11, "unit": "Pa", "source": "supplied"},
        {"name": "sigma_y", "value": 2.5e8, "unit": "Pa"},
    ],
    "design_variables": [{"name": "A", "unit": "m^2"}],
    "constraints": [
        {
            "id": "K1",
            "condition": {"quantity": "stress", "operator": "<=", "value": 1.5e8, "unit": "Pa"},
        }
    ],
    "objectives": [{"id": "O1", "quantity": "elongation", "direction": "minimize"}],
    "candidates": [
        {"id": "S", "name": "small section", "values": {"A": 5e-5}},
        {"id": "L", "name": "large section", "values": {"A": 2e-4}},
    ],
}


def run_local(tool: str, args: dict[str, Any]) -> dict[str, Any]:
    r = worker.handle(
        {"operation": tool, "params": args, "limits": STANDARD.model_dump(mode="json")},
        {},
        arm_hook=False,
    )
    if not r["ok"]:
        return {
            "execution_id": "x-" + uuid.uuid4().hex[:6],
            "status": "failed",
            "error": r["error"],
        }
    return {
        "execution_id": "x-" + uuid.uuid4().hex[:6],
        "status": "completed",
        "output": {
            "computation_id": "c-" + uuid.uuid4().hex[:6],
            "operation": tool,
            "result": r["output"],
            "verification": r["verification"],
        },
    }


async def submit_local(tool: str, args: dict[str, Any]) -> dict[str, Any]:
    return run_local(tool, args)


def analyze(problem: dict[str, Any], submit: Any = submit_local) -> dict[str, Any]:
    p = EngineeringProblem.model_validate(problem)
    return asyncio.run(EngineeringEngine().analyze(p, analysis_id="E-test", submit=submit))


STAGES = [
    "understanding",
    "requirements",
    "information",
    "constraints",
    "models",
    "candidates",
    "evaluation_plan",
    "calculations",
    "simulations",
    "comparison",
    "verification",
    "assessment",
]


# ---- 1: specification -----------------------------------------------------------------------


def test_specification_is_strict_and_versioned() -> None:
    p = EngineeringProblem.model_validate(MSD)
    assert p.schema_version == "engineering.problem.v0"
    with pytest.raises(ValidationError):
        EngineeringProblem.model_validate({**MSD, "code": "import os"})  # extra keys refused
    with pytest.raises(ValidationError):
        EngineeringProblem.model_validate({**MSD, "schema_version": "engineering.problem.v9"})
    bad: list[tuple[dict[str, Any], str]] = [
        ({"parameters": [*MSD["parameters"], {"name": "m", "value": 2}]}, "declared twice"),
        (
            {"candidates": [{"id": "A", "name": "x", "values": {"zeta": 1}}]},
            "undeclared design variables",
        ),
        (
            {"candidates": [{"id": "A", "name": "x"}, {"id": "A", "name": "y"}]},
            "unique",
        ),
        (
            {
                "constraints": [
                    {"id": "O1", "condition": {"quantity": "x", "operator": "<", "value": 1}}
                ]
            },
            "duplicate ids",
        ),
        (
            {
                "constraints": [
                    {
                        "id": "K1",
                        "requirement": "R9",
                        "condition": {"quantity": "x", "operator": "<", "value": 1},
                    }
                ]
            },
            "unknown requirement",
        ),
        (
            {"model": {"definitions": [{"name": "y", "expression": "__import__('os')"}]}},
            "y:",
        ),
        (
            {
                "candidates": [
                    {
                        "id": "A",
                        "name": "x",
                        "attributes": {"k": 1},
                        "attribute_source": "catalogue",
                    }
                ]
            },
            "reuse declared names",
        ),
    ]
    for patch, fragment in bad:
        with pytest.raises(ValidationError) as exc:
            EngineeringProblem.model_validate({**MSD, **patch})
        assert fragment in str(exc.value), (patch, str(exc.value))
    # an assumed value must name its assumption; a cost and attributes must name their source
    with pytest.raises(ValidationError):
        EngineeringProblem.model_validate(
            {**MSD, "parameters": [{"name": "m", "value": 1, "source": "assumed"}]}
        )
    with pytest.raises(ValidationError):
        EngineeringProblem.model_validate(
            {
                **MSD,
                "candidates": [{"id": "A", "name": "x", "cost": {"value": 1, "currency": "EUR"}}],
            }
        )
    with pytest.raises(ValidationError):
        Condition(quantity="x", operator="between", value=2, upper=1)


# ---- 2: requirements ------------------------------------------------------------------------


def test_requirements_are_extracted_in_english_and_arabic() -> None:
    q = {"max_displacement", "final_displacement", "m", "k"}
    en = extract(
        "The max_displacement must not exceed 0.05 m. It should be cheap. "
        "Displacement may be anything. The design must be quiet.",
        q,
    )
    assert [e.priority for e in en] == ["must", "should", "may", "must"]
    first = en[0].criterion
    assert first is not None and first.quantity == "max_displacement"
    assert (first.operator, first.value, first.unit) == ("<=", 0.05, "m")
    assert en[1].criterion is None and en[3].criterion is None and not en[3].linked
    ar = extract(
        "يجب أن لا يتجاوز max_displacement ٠٫٠٢ m. ينبغي أن يكون final_displacement أقل من 0.01", q
    )
    assert [e.language for e in ar] == ["ar", "ar"] and [e.priority for e in ar] == [
        "must",
        "should",
    ]
    assert ar[0].criterion is not None and ar[0].criterion.text() == "max_displacement <= 0.02 m"
    assert ar[1].criterion is not None and ar[1].criterion.operator == "<"
    between = extract("final_displacement must be between -0.01 and 0.01 m", q)[0].criterion
    assert between is not None and between.operator == "between" and between.upper == 0.01
    # a number with no named model quantity stays unlinked: nothing is guessed
    loose = extract("The deflection must be below 3 mm", q)[0]
    assert loose.criterion is None and loose.phrase


def test_requirement_coverage_and_normalisation() -> None:
    rec = analyze(ENERGY)
    reqs = {r["id"]: r for r in rec["requirements"]}
    assert reqs["RX1"]["origin"] == "extracted" and reqs["RX1"]["coverage"] == "verifiable"
    assert reqs["RX1"]["criterion"] == "energy_in_kwh <= 2500 kWh"
    vague = analyze(
        {**ENERGY, "statement": "The motor must be quiet. Noise must stay below 60 dB."}
    )
    cov = {r["id"]: r["coverage"] for r in vague["requirements"]}
    assert set(cov.values()) == {"not_verifiable"}
    check = {c["check"]: c for c in vague["verification"]["checks"]}
    assert check["requirement_coverage"]["outcome"] == "failed"


# ---- 3: constraints and missing information ------------------------------------------------


def test_constraint_evaluation() -> None:
    le = Condition(quantity="x", operator="<=", value=10, unit="m")
    assert evaluate(le, 9, "m")["status"] == "satisfied"
    assert evaluate(le, 9.8, "m")["near_limit"] is True
    v = evaluate(le, 12, "m")
    assert v["status"] == "violated" and v["margin"] == -2
    assert evaluate(le, None, "m")["status"] == "unknown"
    assert evaluate(le, 1, "mm")["status"] == "unit_mismatch"
    assert evaluate(Condition(quantity="x", operator=">", value=1), 1, None)["status"] == "violated"
    assert evaluate(Condition(quantity="x", operator="<", value=1), 1, None)["status"] == "violated"
    eq = Condition(quantity="x", operator="==", value=5, tolerance=0.01)
    assert evaluate(eq, 5.04, None)["status"] == "satisfied"
    assert evaluate(eq, 5.2, None)["status"] == "violated"
    bw = Condition(quantity="x", operator="between", value=0, upper=1)
    assert (
        evaluate(bw, 0.5, None)["status"] == "satisfied"
        and evaluate(bw, 2, None)["status"] == "violated"
    )
    ids = {c.id: c for c in collect(EngineeringProblem.model_validate(MSD))}
    assert set(ids) == {"R1.criterion", "bound.c"} and ids["R1.criterion"].hard


def test_missing_information_is_reported_never_invented() -> None:
    problem = {
        **ENERGY,
        "parameters": [p for p in ENERGY["parameters"] if p["name"] != "hours"],
        "objectives": [
            *ENERGY["objectives"],
            {"id": "O2", "quantity": "noise", "direction": "minimize"},
        ],
    }
    rec = analyze(problem)
    missing = {m["name"]: m["reason"] for m in rec["information"]["missing"]}
    assert missing["hours"] == "template_input" and missing["noise"] == "objective_not_produced"
    assert rec["status"] == "incomplete" and rec["assessment"]["overall"] == "incomplete"
    res = rec["results"]["M1"]
    assert "hours" not in res or res["hours"].get("value") is None
    assert res["energy_in_kwh"].get("value") is None and "missing" in res["energy_in_kwh"]["error"]
    assert res["P_in"]["basis"] == "calculated" and res["P_in"]["value"] == pytest.approx(
        750 / 0.84
    )
    stage = {s["stage"]: s["status"] for s in rec["stages"]}
    assert stage["information"] == "incomplete"
    check = {c["check"]: c["outcome"] for c in rec["verification"]["checks"]}
    assert check["missing_parameters"] == "failed"
    assert rec["verification"]["status"] == "checks_failed"
    assert rec["feasibility"]["status"] == "engineering_feasibility_not_established"
    # the optional energy price is not needed by anything asked for: listed, not missing
    assert [m["name"] for m in rec["information"]["optional_not_supplied"]] == ["price"]
    priced = analyze(
        {**ENERGY, "objectives": [{"id": "O1", "quantity": "energy_cost", "direction": "minimize"}]}
    )
    assert [m["name"] for m in priced["information"]["missing"]] == ["price"]  # now it is needed


def test_model_resolution() -> None:
    m = resolve(EngineeringProblem.model_validate(MSD))
    assert m.template is not None and m.dynamics is not None
    assert {d.name for d in m.definitions} >= {"omega_n", "zeta", "settling_time_estimate"}
    assert not m.missing  # c is a design variable; every other input is supplied
    assert m.cross_checks and m.uses["dv/dt"]
    no_mass = resolve(
        EngineeringProblem.model_validate(
            {**MSD, "parameters": [p for p in MSD["parameters"] if p["name"] != "m"]}
        )
    )
    gap = next(x for x in no_mass.missing if x.name == "m")
    assert gap.reason == "template_input" and "omega_n" in gap.needed_by
    custom = resolve(
        EngineeringProblem.model_validate(
            {
                "name": "custom",
                "statement": "a custom model",
                "model": {"definitions": [{"name": "y", "expression": "a*q + 1"}]},
                "parameters": [{"name": "a", "value": 2}, {"name": "q", "value": None}],
            }
        )
    )
    assert {(x.name, x.reason) for x in custom.missing} == {("q", "no_value")}
    gen, notes = candidates(
        EngineeringProblem.model_validate(
            {**MSD, "candidates": [], "generation": {"levels": 3, "max_candidates": 12}}
        )
    )
    assert [g.id for g in gen] == ["G1", "G2", "G3"] and [g.values["c"] for g in gen] == [1, 8, 15]
    assert all(g.origin == "generated" for g in gen) and notes == []


# ---- 4: comparison --------------------------------------------------------------------------


def test_comparison_selects_only_when_justified() -> None:
    o1 = {"id": "O1", "quantity": "a", "direction": "minimize", "weight": None}
    o2 = {"id": "O2", "quantity": "b", "direction": "maximize", "weight": None}
    vals: dict[str, dict[str, float | None]] = {
        "X": {"a": 1, "b": 1},
        "Y": {"a": 2, "b": 3},
        "Z": {"a": 3, "b": 2},
    }
    ok = {"X": "eligible", "Y": "eligible", "Z": "eligible"}
    single = compare([o1], ["X", "Y", "Z"], vals, ok)
    assert single["selection"]["status"] == "selected" and single["selection"]["candidate"] == "X"
    unweighted = compare([o1, o2], ["X", "Y", "Z"], vals, ok)
    assert unweighted["selection"]["status"] == "not_selected"
    assert set(unweighted["pareto"]) == {"X", "Y"}  # Z is dominated by Y
    assert {(t["a"], t["b"]) for t in unweighted["trade_offs"]} >= {("X", "Y")}
    weighted = compare([{**o1, "weight": 1}, {**o2, "weight": 1}], ["X", "Y"], vals, ok)
    assert weighted["selection"]["status"] == "tie"  # equal normalised scores
    leaning = compare([{**o1, "weight": 1}, {**o2, "weight": 3}], ["X", "Y"], vals, ok)
    assert leaning["selection"] == {**leaning["selection"], "status": "selected", "candidate": "Y"}
    zero = compare([{**o1, "weight": 0}, {**o2, "weight": 0}], ["X", "Y"], vals, ok)
    assert zero["selection"]["status"] == "not_selected"
    sole = compare([o1], ["X", "Y"], vals, {"X": "violates_hard_condition", "Y": "eligible"})
    assert sole["selection"]["status"] == "sole_eligible" and sole["excluded"] == {
        "X": "violates_hard_condition"
    }
    none = compare([o1], ["X"], vals, {"X": "unknown"})
    assert none["selection"]["status"] == "not_selected"
    assert compare([], ["X"], vals, ok)["selection"]["status"] == "not_selected"
    cost = {"id": "O3", "quantity": "cost", "direction": "minimize", "weight": None}
    mixed = compare(
        [o1, cost],
        ["X", "Y"],
        {"X": {"a": 1, "cost": 10}, "Y": {"a": 2, "cost": 5}},
        ok,
        currencies={"X": "EUR", "Y": "USD"},
    )
    assert [c["quantity"] for c in mixed["criteria"]] == ["a"]
    assert any("cost is not compared" in n for n in mixed["notes"])
    assert "feasible" in mixed["scope"]


# ---- 5: calculations: science.evaluate_model ----------------------------------------------------


def test_evaluate_model_in_process() -> None:
    spec = {
        "definitions": [
            {"name": "w", "expression": "sqrt(k/m)"},
            {"name": "f", "expression": "w/(2*pi)"},
            {"name": "bad", "expression": "log(z)"},
        ],
        "cases": [
            {"id": "a", "values": {"k": 100, "m": 1, "z": -1}},
            {"id": "b", "values": {"k": 4}},
        ],
    }
    r = worker.handle(
        {
            "operation": "science.evaluate_model",
            "params": spec,
            "limits": STANDARD.model_dump(mode="json"),
        },
        {},
        arm_hook=False,
    )
    assert r["ok"], r.get("error")
    out = r["output"]
    assert out["order"][:2] == ["w", "f"]
    a, b = out["cases"]
    assert a["values"]["w"] == pytest.approx(10) and a["values"]["f"] == pytest.approx(
        10 / (2 * 3.141592653589793)
    )
    assert "bad" in a["errors"] and b["values"].get("w") is None
    assert "missing input" in b["errors"]["w"] and "depends on" in b["errors"]["f"]
    expected = "numerically_verified" if HAS_SYMPY else "computed"
    assert r["verification"]["status"] in (expected, "partially_verified")
    cyc = worker.handle(
        {
            "operation": "science.evaluate_model",
            "params": {
                "definitions": [
                    {"name": "p", "expression": "q+1"},
                    {"name": "q", "expression": "p+1"},
                ],
                "cases": [{"id": "a"}],
            },
            "limits": STANDARD.model_dump(mode="json"),
        },
        {},
        arm_hook=False,
    )
    assert not cyc["ok"] and "circular" in cyc["error"]["message"]


def test_evaluate_model_spec_is_strict() -> None:
    from vector.scientific.specs import ModelSpec

    with pytest.raises(ValidationError):
        ModelSpec.model_validate({"definitions": [], "cases": [{"id": "a"}]})
    with pytest.raises(ValidationError):
        ModelSpec.model_validate(
            {
                "definitions": [{"name": "x", "expression": "1"}, {"name": "x", "expression": "2"}],
                "cases": [{"id": "a"}],
            }
        )
    with pytest.raises(ValidationError):
        ModelSpec.model_validate(
            {
                "definitions": [{"name": "x", "expression": "1"}],
                "cases": [{"id": "a", "values": {"x": 1}}],
            }
        )


# ---- 6: full analyses (library, in-process worker) ------------------------------------------


def test_energy_analysis_without_optional_packages_needed() -> None:
    rec = analyze(ENERGY)
    assert [s["stage"] for s in rec["stages"]] == STAGES
    assert {s["number"] for s in rec["stages"]} == set(range(1, 13))
    assert rec["schema"] == "engineering.analysis.v0" and rec["problem_digest"]
    m1, m2 = rec["results"]["M1"], rec["results"]["M2"]
    assert m1["energy_in_kwh"]["value"] == pytest.approx(750 / 0.84 * 8 * 300 / 1000)
    assert m1["energy_in_kwh"]["basis"] == "calculated" and m1["eta"]["basis"] == "supplied"
    assert m1["energy_in_kwh"]["computation_id"] == rec["computations"][0]["computation_id"]
    assert m2["energy_in_kwh"]["value"] < m1["energy_in_kwh"]["value"]
    assert rec["comparison"]["selection"]["status"] == "selected"
    assert rec["comparison"]["selection"]["candidate"] == "M2"
    assert rec["status"] == "completed"
    assert rec["feasibility"]["status"] == "engineering_feasibility_not_established"
    assert {s["stage"]: s["status"] for s in rec["stages"]}["simulations"] == "not_applicable"
    if HAS_SYMPY:
        assert rec["verification"]["status"] == "checks_passed_in_model"
    md = eng_report.markdown(rec)
    for heading in (
        "## Requirements",
        "## Results",
        "## Comparison",
        "## Verification",
        "## Provenance",
    ):
        assert heading in md
    assert md.count(FEASIBILITY) >= 2 and "calculated" in md
    assert len(eng_report.text(rec)) <= 3000 and FEASIBILITY in eng_report.text(rec)


@needs_scipy
def test_mass_spring_damper_analysis_calculates_and_simulates() -> None:
    rec = analyze(MSD)
    assert [s["status"] for s in rec["stages"]] == ["completed"] * 12 or rec["status"] != "failed"
    kinds = [c["kind"] for c in rec["computations"]]
    assert kinds == ["calculation", "simulation", "simulation"]
    sims = [c for c in rec["computations"] if c["kind"] == "simulation"]
    assert all(c["status"] == "completed" and c["computation_id"] for c in sims)
    a = rec["results"]["A"]
    assert a["zeta"]["value"] == pytest.approx(0.1) and a["zeta"]["basis"] == "calculated"
    assert a["max_displacement"]["basis"] == "simulated"
    assert a["max_displacement"]["value"] == pytest.approx(0.1, rel=1e-3)
    assert abs(a["final_displacement"]["value"]) < 0.005
    xc = [x for x in rec["cross_checks"] if x["outcome"] != "not_applicable"]
    assert xc and all(x["outcome"] == "passed" for x in xc)
    sel = rec["comparison"]["selection"]
    assert sel["status"] == "selected" and sel["candidate"] == "B"  # shorter settling time
    assert rec["assessment"]["candidates"]["A"]["status"] == "meets_stated_criteria_in_model"
    assert all(c["support"] for c in rec["assessment"]["conclusions"])
    # "It should minimise settling_time_estimate" has no numeric criterion: not verifiable
    assert rec["verification"]["status"] == "incomplete"
    check = {c["check"]: c["outcome"] for c in rec["verification"]["checks"]}
    assert check["requirement_coverage"] == "inconclusive"
    assert check["mathematical_consistency"] == "passed"
    assert check["simulation_verification"] == "passed"
    labels = rec["epistemic"]
    assert "calculated" in json.dumps(labels) and "simulated" in json.dumps(labels)


@needs_scipy
def test_thermal_analysis_and_assumption_validity() -> None:
    rec = analyze(THERMAL)
    base = rec["results"]["baseline"]
    tau = 2 * 500 / (10 * 0.1)
    assert base["tau"]["value"] == pytest.approx(tau)
    assert base["final_temperature"]["value"] == pytest.approx(
        293 + 100 * 2.718281828 ** (-20000 / tau), abs=1e-3
    )
    checks = rec["assumption_checks"]["baseline"]
    assert checks["LT-1"]["status"] == "satisfied"  # Biot = 10*0.01/45 < 0.1
    hot = analyze(
        {
            **THERMAL,
            "parameters": [
                *THERMAL["parameters"][:7],
                {"name": "k_s", "value": 0.2},
                THERMAL["parameters"][8],
            ],
        }
    )
    assert hot["assumption_checks"]["baseline"]["LT-1"]["status"] == "violated"
    assert hot["assessment"]["candidates"]["baseline"]["status"] == "model_assumption_violated"
    assert {c["check"]: c["outcome"] for c in hot["verification"]["checks"]}[
        "assumption_validity"
    ] == "failed"


def test_axial_member_constraints_exclude_a_candidate() -> None:
    rec = analyze(AXIAL)
    s, big = rec["results"]["S"], rec["results"]["L"]
    assert s["stress"]["value"] == pytest.approx(2e8) and big["stress"]["value"] == pytest.approx(
        5e7
    )
    assert rec["evaluation"]["S"]["K1"]["status"] == "violated"
    assert rec["comparison"]["eligibility"]["S"] != "eligible"
    assert rec["comparison"]["selection"]["status"] == "sole_eligible"
    assert rec["comparison"]["selection"]["candidate"] == "L"
    assert rec["assessment"]["candidates"]["S"]["status"] == "violates_criteria"
    assert any("buckling" in x["text"].lower() for x in rec["information"]["assumptions"])


def test_failed_and_refused_computations_are_reported() -> None:
    async def refusing(tool: str, args: dict[str, Any]) -> dict[str, Any]:
        return {
            "execution_id": "x1",
            "status": "refused",
            "error": {"code": "capability_denied", "message": "denied"},
        }

    rec = analyze(ENERGY, refusing)
    assert rec["status"] == "failed"
    assert rec["computations"][0]["status"] == "refused"
    assert rec["results"]["M1"]["energy_in_kwh"].get("value") is None
    assert rec["comparison"]["selection"]["status"] == "not_selected"
    check = {c["check"]: c["outcome"] for c in rec["verification"]["checks"]}
    assert (
        check["calculation_verification"] == "failed"
        or check["mathematical_consistency"] == "inconclusive"
    )


# ---- 7: verification and claims -------------------------------------------------------------


def test_verification_never_supports_feasibility_or_safety() -> None:
    rec = analyze(AXIAL)
    claims = [
        Claim(kind="feasible", candidate="L"),
        Claim(kind="safe", candidate="L"),
        Claim(kind="satisfies_condition", candidate="L", ref="K1"),
        Claim(kind="satisfies_condition", candidate="S", ref="K1"),
        Claim(kind="best_candidate", candidate="S"),
        Claim(kind="meets_requirement", candidate="L", ref="R404"),
    ]
    verdicts = [check_claim(rec, c)["verdict"] for c in claims]
    assert verdicts[:4] == ["unsupported", "unsupported", "supported", "contradicted"]
    assert verdicts[4] in ("contradicted", "unsupported") and verdicts[5] == "unsupported"
    out = verify(rec, claims)
    check = {c["check"]: c for c in out["checks"]}
    assert check["unsupported_conclusions"]["outcome"] == "failed"
    assert out["status"] == "checks_failed"
    assert check["uncertainty_disclosure"]["outcome"] == "passed"
    tampered = {**rec, "limitations": [], "uncertainties": []}
    assert {c["check"]: c["outcome"] for c in verify(tampered)["checks"]}[
        "uncertainty_disclosure"
    ] == "failed"


# ---- 8: understanding requests --------------------------------------------------------------


def test_interpret_english_and_arabic_engineering_requests() -> None:
    en = interpret(
        "Design a mass-spring-damper with m = 1 kg, k = 100 N/m, c in {2, 8}, F = 0, x0 = 0.1, "
        "v0 = 0 from t = 0 to 20; max_displacement must be below 0.12 m"
    )
    assert en is not None and en.tool_id == "engineering.analyze" and en.language == "en"
    p = EngineeringProblem.model_validate(en.arguments["problem"])
    assert p.model.template == "mass_spring_damper" and [c.values["c"] for c in p.candidates] == [
        2,
        8,
    ]
    assert p.constraints[0].condition.text() == "max_displacement < 0.12 m"
    ar = interpret(
        "صمم نظام كتلة ونابض ومخمد مع m = 1 و k = 100 و c في {2, 8} و F = 0 و x0 = 0.1 و v0 = 0 "
        "من 0 إلى 20 ويجب أن لا يتجاوز max_displacement 0.12"
    )
    assert ar is not None and ar.language == "ar"
    pa = EngineeringProblem.model_validate(ar.arguments["problem"])
    assert pa.model.horizon == (0, 20) or list(pa.model.horizon or []) == [0, 20]
    assert pa.constraints[0].condition.operator == "<="
    energy = interpret(
        "Analyse energy use of a pump with P_out = 750 W, eta in {0.84, 0.89}, hours = 8, "
        "days = 300; minimise energy_in_kwh"
    )
    assert energy is not None and energy.rule == "engineering_energy_use"
    assert interpret("What is the weather today?") is None
    assert interpret("Design something nice") is None  # no template: nothing is guessed


# ---- 9: tool service, Guardian, persistence -------------------------------------------------


def eng_env(tmp: Path, db: Database | None = None) -> Any:
    e = make_env(tmp, db=db)
    svc = EngineeringService(e.db)
    e.svc.base = ToolContext(
        workspace=e.svc.base.workspace,
        compute=ComputeService(e.db, ComputeEngine()),
        engineering=svc,
    )
    svc.tools = e.svc
    return e


def test_engineering_tools_go_through_guardian_and_persist(tmp_path: Path) -> None:
    e = eng_env(tmp_path)
    defs = {t.definition.id: t.definition for t in e.registry.list()}
    for tid in (
        "engineering.analyze",
        "engineering.compare",
        "engineering.inspect",
        "engineering.verify",
    ):
        d = defs[tid]
        assert d.required_capabilities == ("engineering.analysis",) and d.risk == 0
        assert d.category == "engineering" and d.input_schema["additionalProperties"] is False
    bad = e.run("engineering.analyze", {"problem": {**ENERGY, "code": "import os"}})
    assert bad.status == "refused" and bad.error["code"] == "invalid_arguments"
    rec = e.run("engineering.analyze", {"problem": ENERGY})
    assert rec.status == "completed", rec.error
    out = rec.result["output"]
    aid = out["analysis_id"]
    assert out["feasibility"] == FEASIBILITY and out["selection"]["candidate"] == "M2"
    # the calculation was a nested, Guardian-checked tool call linked to the analysis
    calc = out["computations"][0]
    child = e.svc.get_record(calc["execution_id"])
    assert child.tool_id == "science.evaluate_model" and child.status == "completed"
    assert (
        child.origin["parent_execution"] == rec.id and child.origin["engineering_analysis"] == aid
    )
    actions = [r.action for r in e.guardian.audit.recent(100)]
    assert "execute:science.evaluate_model" in actions and "execute:engineering.analyze" in actions
    comp = ComputeService(e.db).get(calc["computation_id"])
    assert comp is not None and comp.execution_id == child.id
    d = e.svc.deliverable(rec.id)
    assert d["engineering"]["analysis_id"] == aid and d["trust"] == "untrusted"
    insp = e.run("engineering.inspect", {"analysis_id": aid, "section": "provenance"})
    assert insp.status == "completed" and calc["computation_id"] in json.dumps(
        insp.result["output"]
    )
    report = e.run("engineering.inspect", {"analysis_id": aid, "section": "report"})
    assert FEASIBILITY in json.dumps(report.result["output"])
    cmp_ = e.run("engineering.compare", {"analysis_id": aid, "exclude": ["M2"]})
    assert cmp_.status == "completed"
    assert cmp_.result["output"]["comparison"]["selection"]["status"] == "sole_eligible"
    ver = e.run(
        "engineering.verify",
        {"analysis_id": aid, "claims": [{"kind": "feasible", "candidate": "M2"}]},
    )
    assert ver.status == "completed"
    assert ver.result["output"]["claims"][0]["verdict"] == "unsupported"
    missing = e.run("engineering.inspect", {"analysis_id": "nope"})
    assert missing.status == "failed" and missing.error["code"] == "not_found"
    # a disabled calculation tool is refused inside the analysis, and reported, not bypassed
    e.registry.set_enabled("science.evaluate_model", False, actor="user:owner")
    blocked = e.run("engineering.analyze", {"problem": ENERGY})
    assert blocked.status == "completed"
    assert blocked.result["output"]["status"] == "failed"
    assert blocked.result["output"]["computations"][0]["status"] == "refused"
    e.registry.set_enabled("engineering.analyze", False, actor="user:owner")
    off = e.run("engineering.analyze", {"problem": ENERGY})
    assert off.status == "refused" and off.error["code"] == "tool_disabled"
    assert e.guardian.audit.verify().ok
    e.db.close()
    db = Database.open(tmp_path / "tools.db")  # after a restart
    svc = EngineeringService(db)
    row = svc.get(aid)
    assert row is not None and row.execution_id == rec.id and row.record["results"]["M1"]
    assert {r.id for r in svc.list()} >= {aid} and svc.list(status="failed")
    db.close()


def test_nested_calls_need_a_running_parent(tmp_path: Path) -> None:
    e = eng_env(tmp_path)
    from vector.tools import ToolError

    with pytest.raises(ToolError):
        e.run(
            "science.evaluate_model",
            {"definitions": [{"name": "y", "expression": "1"}], "cases": [{"id": "a"}]},
            within="not-running",
        )
    e.db.close()


@needs_scipy
def test_simulations_in_an_analysis_are_guardian_checked(tmp_path: Path) -> None:
    e = eng_env(tmp_path)
    rec = e.run("engineering.analyze", {"problem": MSD})
    assert rec.status == "completed", rec.error
    comps = rec.result["output"]["computations"]
    sims = [c for c in comps if c["kind"] == "simulation"]
    assert len(sims) == 2 and all(c["status"] == "completed" for c in sims)
    for c in sims:
        child = e.svc.get_record(c["execution_id"])
        assert (
            child.tool_id == "science.simulate_ode" and child.origin["parent_execution"] == rec.id
        )
    e.registry.set_enabled("science.simulate_ode", False, actor="user:owner")
    blocked = e.run("engineering.analyze", {"problem": MSD})
    out = blocked.result["output"]
    assert [c["status"] for c in out["computations"] if c["kind"] == "simulation"] == [
        "refused"
    ] * 2
    assert out["status"] == "incomplete"
    e.db.close()


# ---- 10: API ----------------------------------------------------------------------------------


def test_engineering_api(client: Any, auth: dict[str, str]) -> None:
    assert client.get("/api/v1/engineering/templates").status_code == 401
    t = client.get("/api/v1/engineering/templates", headers=auth).json()
    assert {x["name"] for x in t["templates"]} == {
        "mass_spring_damper",
        "lumped_thermal",
        "axial_member",
        "energy_use",
    }
    pre = client.post(
        "/api/v1/engineering/interpret",
        json={
            "text": "Analyse energy use with P_out = 750 W, eta in {0.84, 0.89}, hours = 8, days = 300"
        },
        headers=auth,
    ).json()
    assert pre["recognised"] and pre["problem"]["model"]["template"] == "energy_use"
    created = client.post("/api/v1/engineering/analyses", json={"problem": ENERGY}, headers=auth)
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["execution"]["status"] == "completed"
    aid = body["analysis"]["analysis_id"]
    assert body["analysis"]["feasibility"] == FEASIBILITY
    got = client.get(f"/api/v1/engineering/analyses/{aid}", headers=auth).json()
    assert len(got["stages"]) == 12 and "results" in got["sections"]
    sec = client.get(
        f"/api/v1/engineering/analyses/{aid}/sections/results",
        params={"candidate": "M1"},
        headers=auth,
    )
    assert sec.status_code == 200 and "energy_in_kwh" in json.dumps(sec.json()["data"])
    md = client.get(f"/api/v1/engineering/analyses/{aid}/report", headers=auth)
    assert md.headers["content-type"].startswith("text/markdown") and FEASIBILITY in md.text
    js = client.get(
        f"/api/v1/engineering/analyses/{aid}/report", params={"format": "json"}, headers=auth
    )
    assert js.json()["record"]["id"] == aid
    listed = client.get("/api/v1/engineering/analyses", headers=auth).json()["items"]
    assert [i["analysis_id"] for i in listed] == [aid]
    cmp_ = client.post(
        f"/api/v1/engineering/analyses/{aid}/compare", json={"exclude": ["M2"]}, headers=auth
    ).json()
    assert cmp_["output"]["comparison"]["selection"]["status"] == "sole_eligible"
    ver = client.post(
        f"/api/v1/engineering/analyses/{aid}/verify",
        json={"claims": [{"kind": "safe", "candidate": "M1"}]},
        headers=auth,
    ).json()
    assert ver["output"]["claims"][0]["verdict"] == "unsupported"
    assert client.get("/api/v1/engineering/analyses/nope", headers=auth).status_code == 404
    bad = client.post(
        "/api/v1/engineering/analyses", json={"problem": {**ENERGY, "code": "x"}}, headers=auth
    )
    assert bad.status_code == 201 and bad.json()["execution"]["status"] == "refused"
    assert client.post("/api/v1/engineering/analyses", json={"problem": ENERGY}).status_code == 401


def test_engineering_api_respects_disabled_tools(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from vector.api.app import build_context, create_app
    from vector.kernel.config import load_settings

    settings = load_settings(
        profile="test", data_dir=str(tmp_path / "d"), frontend_dist=str(tmp_path / "x")
    ).model_copy(update={"tools_enabled": False})
    ctx = build_context(settings)
    with TestClient(create_app(settings, ctx), base_url="http://127.0.0.1:8765") as c:
        h = {"Authorization": f"Bearer {ctx.token}"}
        assert (
            c.post("/api/v1/engineering/analyses", json={"problem": ENERGY}, headers=h).status_code
            == 403
        )
        assert c.get("/api/v1/engineering/analyses", headers=h).status_code == 200
    ctx.close()


# ---- 11: agents, research ---------------------------------------------------------------------


def test_agents_propose_and_report_engineering_analyses(tmp_path: Path) -> None:
    rig = make_rig(tmp_path / "core.db", tools=planning_tools())
    e = eng_env(tmp_path, db=rig.db)
    co = rig.core.coordinator
    co.tools = e.svc
    run = asyncio.run(
        co.run(
            "Analyse energy use of a pump with P_out = 750 W, eta in {0.84, 0.89}, hours = 8, "
            "days = 300; minimise energy_in_kwh"
        )
    )
    view = co.get(run.id)
    agents = {a["agent_id"] for a in view["assignments"]}
    assert "engineering" in agents and "verification" in agents
    proposed = [x for x in view["events"] if x["kind"] == "tool_proposed"]
    assert {p["detail"]["tool_id"] for p in proposed} == {"engineering.analyze"}
    findings = [
        f for r in view["results"] for f in r["body"]["findings"] if f["epistemic"] == "computed"
    ]
    assert findings and findings[0]["statement"].startswith("Engineering analysis")
    eng_results = [r["body"] for r in view["results"] if r["agent_id"] == "engineering"]
    assert any("feasibility not established" in u for r in eng_results for u in r["uncertainties"])
    ver = [r["body"] for r in view["results"] if r["agent_id"] == "verification"]
    assert any("engineering analysis" in f["statement"] for r in ver for f in r["findings"])
    analyses = view["run"]["report"]["tools"]["engineering_analyses"]
    assert analyses and analyses[0]["feasibility"] == "engineering_feasibility_not_established"
    rows = EngineeringService(rig.db).list()
    assert [r.id for r in rows] == [analyses[0]["analysis_id"]]
    rig.db.close()


def test_research_lists_linked_analyses(tmp_path: Path) -> None:
    r = make(tmp_path, None)
    svc = EngineeringService(r.db)
    r.tools.base = ToolContext(
        workspace=r.tools.base.workspace,
        compute=ComputeService(r.db, ComputeEngine()),
        engineering=svc,
    )
    svc.tools = r.tools
    rid = r.create(QUESTION)["run"]["research_id"]
    rec = asyncio.run(
        r.tools.submit(
            "engineering.analyze", {"problem": ENERGY, "research_id": rid}, actor="user:owner"
        )
    )
    assert rec.status == "completed", rec.error
    view = r.engine.get(rid)
    linked = view["engineering_analyses"]
    assert [a["analysis_id"] for a in linked] == [rec.result["output"]["analysis_id"]]
    assert linked[0]["feasibility"] == "engineering_feasibility_not_established"
    # its calculation is linked to the research too, as a calculation, never as evidence
    assert len(view["calculations"]) == 1
    unknown = asyncio.run(
        r.tools.submit(
            "engineering.analyze", {"problem": ENERGY, "research_id": "nope"}, actor="user:owner"
        )
    )
    assert unknown.status == "failed" and unknown.error["code"] == "not_found"
    r.db.close()


def test_migration_down_removes_the_table(tmp_path: Path) -> None:
    import sqlite3

    from vector.persistence.migrator import Migrator

    up = (MIGRATIONS / "0012_engineering.up.sql").read_text()
    assert "CREATE TABLE engineering_analysis" in up
    conn = sqlite3.connect(tmp_path / "m.db", isolation_level=None)
    m = Migrator(conn)
    m.migrate()

    def tables() -> set[str]:
        rows = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
        return {r[0] for r in rows}

    assert "engineering_analysis" in tables()
    assert m.migrate(11) == [("down", v) for v in range(m.latest, 11, -1)]
    assert "engineering_analysis" not in tables() and "scientific_computation" in tables()
    m.migrate()
    assert "engineering_analysis" in tables()
    conn.close()
    db = Database.open(tmp_path / "d.db")
    with db.read() as uow:
        assert list(uow.engineering.analyses()) == []
    db.close()


# ---- 12: base installation --------------------------------------------------------------------


def test_base_install_without_scientific_packages(tmp_path: Path) -> None:
    script = textwrap.dedent(
        """
        import asyncio, importlib.abc, json, sys
        class Block(importlib.abc.MetaPathFinder):
            def find_spec(self, name, path=None, target=None):
                if name.split(".")[0] in {"sympy", "mpmath", "numpy", "scipy", "pint"}:
                    raise ImportError("blocked: " + name)
        sys.meta_path.insert(0, Block())
        import vector.api.app, vector.engineering, vector.tools
        from vector.scientific import availability
        availability.installed = lambda name: name not in {"numpy", "scipy", "sympy", "pint"}
        from vector.engineering import EngineeringProblem
        from vector.engineering.analysis import EngineeringEngine
        from vector.scientific import STANDARD, worker
        async def submit(tool, args):
            r = worker.handle({"operation": tool, "params": args,
                               "limits": STANDARD.model_dump(mode="json")}, {}, arm_hook=False)
            if not r["ok"]:
                return {"execution_id": "x", "status": "failed", "error": r["error"]}
            return {"execution_id": "x", "status": "completed",
                    "output": {"computation_id": "c", "result": r["output"],
                               "verification": r["verification"]}}
        problems = json.loads(sys.argv[1])
        eng = EngineeringEngine()
        energy = asyncio.run(eng.analyze(EngineeringProblem.model_validate(problems[0]),
                                         analysis_id="a", submit=submit))
        assert energy["computations"][0]["status"] == "completed", energy["computations"]
        assert energy["computations"][0]["verification_status"] == "computed"
        assert energy["comparison"]["selection"]["candidate"] == "M2"
        msd = asyncio.run(eng.analyze(EngineeringProblem.model_validate(problems[1]),
                                      analysis_id="b", submit=submit))
        sims = [c for c in msd["computations"] if c["kind"] == "simulation"]
        assert sims and all(c["status"] == "failed" for c in sims), sims
        assert all(c["error"]["code"] == "dependency_unavailable" for c in sims), sims
        assert msd["status"] != "completed"
        bad = [m for m in sys.modules if m.split(".")[0] in {"numpy", "scipy", "sympy", "pint"}]
        assert not bad, bad
        print("ok")
        """
    )
    out = subprocess.run(  # noqa: S603
        [sys.executable, "-c", script, json.dumps([ENERGY, MSD])],
        capture_output=True,
        text=True,
        timeout=120,
        cwd=tmp_path,
    )
    assert out.returncode == 0, out.stderr[-2000:]
    assert out.stdout.strip().endswith("ok")


# ---- Day 15.1: memory ---------------------------------------------------------------------------


def research_env(tmp: Path) -> Any:
    from tests.test_research import add_project

    r = make(tmp, None)
    svc = EngineeringService(r.db, memory=r.memory)
    r.tools.base = ToolContext(
        workspace=r.tools.base.workspace,
        compute=ComputeService(r.db, ComputeEngine()),
        engineering=svc,
    )
    svc.tools = r.tools
    add_project(r.db, "P1", "confidential")
    add_project(r.db, "P2")
    return r, svc


def analysis_in(r: Any, rid: str | None = None) -> str:
    args: dict[str, Any] = {"problem": ENERGY, **({"research_id": rid} if rid else {})}
    rec = asyncio.run(r.tools.submit("engineering.analyze", args, actor="user:owner"))
    assert rec.status == "completed", rec.error
    return str(rec.result["output"]["analysis_id"])


def test_memory_references_engineering_analyses(tmp_path: Path) -> None:
    from vector.memory import MemoryQuery
    from vector.memory.service import MemoryServiceError
    from vector.tools import ToolError

    r, svc = research_env(tmp_path)
    rid = r.create(QUESTION, project_id="P1")["run"]["research_id"]
    aid = analysis_in(r, rid)
    row = svc.require(aid)
    out = svc.remember(aid, project_id="P1", actor="user:owner")
    assert len(out["created"]) == 1 and out["candidates"]
    items = {i["memory_id"]: i for i in svc.memory_references(aid, project_id="P1")}
    ref = items[out["created"][0]]
    assert ref["status"] == "active" and ref["epistemic"] == "system_record"
    assert ref["kind"] == "completed_work" and ref["project_id"] == "P1"
    assert ref["references"] == {
        "engineering_analysis": aid,
        "problem_digest": row.problem_digest,
        "execution_id": row.execution_id,
        "research_id": rid,
    }
    assert "feasibility not established" in ref["content"]
    assert ref["privacy"] == "confidential"  # the project's privacy is kept
    # conclusions are candidates (inferences), never confirmed facts
    conclusions = [items[c] for c in out["candidates"]]
    assert all(c["status"] == "candidate" and c["epistemic"] == "inference" for c in conclusions)
    assert all("Unverified conclusion" in c["content"] for c in conclusions)
    # retrieval: the reference is retrievable in its project, candidates are not
    found = r.memory.search(MemoryQuery(text="engineering analysis", project_id="P1", limit=20))
    assert [f.id for f in found] == [ref["memory_id"]]
    assert not r.memory.search(MemoryQuery(text="engineering analysis", project_id="P2"))
    assert svc.memory_references(aid, project_id="P2") == []
    # referencing again is idempotent; only the user may add; unknown projects refused
    again = svc.remember(aid, project_id="P1", actor="user:owner")
    assert again["created"] == [] and again["candidates"] == []
    with pytest.raises(ToolError) as exc:
        svc.remember(aid, project_id="P1", actor="agent:engineering")
    assert exc.value.status == 403
    with pytest.raises(ToolError):
        svc.remember(aid, project_id="nope", actor="user:owner")
    # confirmation and rejection only by the user
    first, *rest = out["candidates"]
    with pytest.raises(MemoryServiceError):
        r.memory.set_status(first, "active", actor="system")
    confirmed = r.memory.set_status(first, "active", actor="user:owner")
    assert confirmed.epistemic == "user_confirmed" and confirmed.status == "active"
    assert confirmed.provenance["references"]["engineering_analysis"] == aid
    if rest:
        rejected = r.memory.set_status(rest[0], "rejected", actor="user:owner")
        assert rejected.status == "rejected" and rejected.content == ""
    # deletion leaves a content-free tombstone that keeps the ids; it is not re-learned
    deleted = r.memory.delete(ref["memory_id"], actor="user:owner", reason="not needed")
    assert deleted.status == "deleted" and deleted.content == ""
    assert deleted.provenance["references"]["engineering_analysis"] == aid
    relearn = svc.remember(aid, project_id="P1", actor="user:owner")
    assert relearn["created"] == []
    assert any("deleted or rejected" in " ".join(s["reasons"]) for s in relearn["skipped"])
    assert svc.get(aid) is not None  # the analysis itself is untouched by memory deletion
    r.db.close()
    from vector.memory import MemoryService

    db = Database.open(tmp_path / "research.db")  # after a restart the references remain
    kept = MemoryService(db).referencing("engineering_analysis", aid, project_id="P1")
    assert {m.status for m in kept} >= {"active", "deleted"}
    db.close()


def test_engineering_memory_api(client: Any, auth: dict[str, str], ctx: Any) -> None:
    from tests.test_research import add_project

    add_project(ctx.db, "P1")
    aid = client.post(
        "/api/v1/engineering/analyses", json={"problem": ENERGY}, headers=auth
    ).json()["analysis"]["analysis_id"]
    made = client.post(
        f"/api/v1/engineering/analyses/{aid}/memory", json={"project_id": "P1"}, headers=auth
    )
    assert made.status_code == 201, made.text
    listed = client.get(
        f"/api/v1/engineering/analyses/{aid}/memory", params={"project_id": "P1"}, headers=auth
    ).json()
    assert {i["status"] for i in listed["items"]} == {"active", "candidate"}
    cand = next(i for i in listed["items"] if i["status"] == "candidate")
    # the ordinary memory API manages them (confirmation, rejection, deletion)
    detail = client.get(f"/api/v1/memory/{cand['memory_id']}", headers=auth).json()
    assert detail["memory"]["provenance"]["references"]["engineering_analysis"] == aid
    assert (
        client.post(f"/api/v1/memory/{cand['memory_id']}/reject", json={}, headers=auth).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/engineering/analyses/{aid}/memory", json={"project_id": "nope"}, headers=auth
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/engineering/analyses/{aid}/memory", json={"project_id": "P1"}
        ).status_code
        == 401
    )
    actions = [r.action for r in ctx.guardian.audit.recent(50)]
    assert "engineering.memory_reference" in actions


# ---- Day 15.1: research report section -------------------------------------------------------


def test_research_report_has_an_engineering_section(tmp_path: Path) -> None:
    r, _svc = research_env(tmp_path)
    rid = r.create(QUESTION)["run"]["research_id"]
    aid = analysis_in(r, rid)
    rep = r.cont(rid)["report"]
    body = rep["body"]
    [eng] = body["engineering"]
    assert (
        eng["analysis_id"] == aid
        and eng["feasibility"] == "engineering_feasibility_not_established"
    )
    assert eng["execution_id"] and eng["problem_digest"]
    assert [q["id"] for q in eng["requirements"]] == ["RX1"]
    assert {a["id"] for a in eng["assumptions"]} >= {"EU-1"}
    assert [c["id"] for c in eng["candidates"]] == ["M1", "M2"]
    assert eng["calculations"][0]["computation_id"] and eng["simulations"] == []
    assert {v["check"] for v in eng["verification"]} >= {
        "requirement_coverage",
        "missing_parameters",
    }
    assert eng["uncertainties"]
    assert any("feasible" in u["statement"] for u in eng["unsupported_conclusions"])
    # never evidence: findings, evidence and hypotheses do not cite the analysis
    for key in ("findings", "hypotheses", "evidence_comparison", "contradictions"):
        assert aid not in json.dumps(body.get(key, [])), key
    # its calculation stays a calculation, linked back to the analysis
    calc = [
        c
        for c in body["calculations"]
        if c["computation_id"] == eng["calculations"][0]["computation_id"]
    ]
    assert calc and calc[0]["engineering_analysis"] == aid
    assert any("engineering analysis" in x for x in body["limitations"])
    md = rep["markdown"]
    section = md[md.index("## Engineering analyses") : md.index("## Hypotheses")]
    for title in (
        "Engineering requirements",
        "Assumptions",
        "Candidate designs",
        "Calculations",
        "Simulations",
        "Verification results",
        "Uncertainties",
        "Unsupported conclusions",
    ):
        assert f"**{title}" in section, title
    assert aid[:12] in section and "feasibility not established" in section
    assert f"part of engineering analysis {aid[:12]}" in md
    r.db.close()


# ---- Day 15.1: agents carry computed results forward ------------------------------------------


def test_engineering_and_planning_agents_relay_computed_results() -> None:
    from vector.agents.behaviours import RunContext, engineering, planning
    from vector.agents.protocol import AgentResult, Assignment, Evidence, Finding
    from vector.agents.verification import verify as verify_agent

    upstream = AgentResult(
        agent_id="engineering",
        assignment_id="A1",
        status="completed",
        findings=(
            Finding(
                id="F1",
                kind="observation",
                statement="Engineering analysis E1 with engineering.analyze (status completed; "
                "verification: checks_passed_in_model): ...",
                epistemic="computed",
                evidence=(Evidence(source_kind="tool", ref="exec-1"),),
            ),
            Finding(id="F2", kind="observation", statement="plain note", epistemic="rule_derived"),
        ),
    )

    def assignment(agent: str, outputs: tuple[str, ...]) -> Assignment:
        return Assignment(
            assignment_id="B1",
            run_id="R1",
            agent_id=agent,
            agent_version="0.3.0",
            objective="plan the pump selection",
            instructions=("x",),
            required_outputs=outputs,
            acceptance_criteria=("y",),
            timeout_s=30,
        )

    ctx = RunContext()
    for res in (
        planning(assignment("planning", ("plan",)), {"A1": upstream}, ctx),
        engineering(
            assignment("engineering", ("requirements", "design_evaluation")), {"A1": upstream}, ctx
        ),
    ):
        relayed = [f for f in res.findings if f.epistemic == "computed"]
        assert len(relayed) == 1  # the plain note is not relayed as computed
        f = relayed[0]
        assert f.statement.startswith("From engineering: Engineering analysis E1")
        assert "verification: checks_passed_in_model" in f.statement
        assert [(e.source_kind, e.ref) for e in f.evidence] == [
            ("agent_result", "A1"),
            ("tool", "exec-1"),
        ]
        # the verification agent still sees the relayed analysis and asks for review
        v = verify_agent(assignment("verification", ("verdict",)), {"B1": res}, ctx)
        assert any("engineering analysis" in x.statement for x in v.findings)
