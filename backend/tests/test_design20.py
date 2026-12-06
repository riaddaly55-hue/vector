"""Day 20: parametric engineering design and optimization (``vector.design``).

The library is pure: it declares parameters, equations, constraints and configurations and
reads results; every number is computed by ``science.evaluate_model`` or
``science.simulate_ode`` through the Guardian-checked tool service. These tests cover the
specification and its provenance rules, dimensional checks, bounded configuration generation,
evaluation, simulation, sensitivity, Pareto comparison and refinement limits, the verification
record (whose levels are never merged), version history, persistence, Guardian and the API,
the base install, and the environmental-monitor challenge end to end.
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from tests.test_concepts19 import concept_env, needs_scipy
from vector.design import TOOL_IDS, convert, model, optimize, sensitivity, verify
from vector.design import configs as d_configs
from vector.design import project as d_project
from vector.design import report as d_report
from vector.design.spec import DesignSpec, Parameter
from vector.tools import DesignService, ToolError

OWNER = "user:owner"
AGENT = "agent:engineering"
SYN = {"kind": "synthetic", "note": "synthetic test value; not data about a real part"}
MONITOR = (
    "A compact environmental monitoring device that measures air temperature and humidity "
    "outdoors and transmits data by radio. It must weigh no more than 300 g and operate for 12 "
    "months without battery replacement."
)


def P(name: str, value: Any, unit: str | None, origin: str = "assumed", **kw: Any) -> dict:
    return {"name": name, "value": value, "unit": unit, "origin": origin, "source": SYN, **kw}


def bracket(**over: Any) -> dict[str, Any]:
    """A small stand-alone design: a bracket's stress and mass over width and thickness."""
    s: dict[str, Any] = {
        "title": "Bracket",
        "parameters": [P("load", 100, "N"), P("density", 2700, "kg/m^3"), P("length", 0.2, "m")],
        "variables": [
            {"name": "width", "kind": "continuous", "unit": "mm", "lower": 10, "upper": 50,
             "points": 3},
            {"name": "thick", "kind": "discrete", "unit": "mm", "levels": [2, 4]},
        ],
        "equations": [
            {"id": "E1", "name": "stress", "expression": "load / (width * thick)", "unit": "MPa"},
            {"id": "E2", "name": "mass", "expression": "density * length * width * thick",
             "unit": "g"},
        ],
        "constraints": [
            {"id": "K1", "quantity": "stress", "operator": "<=", "value": 1, "unit": "MPa",
             "requirement": "R1"},
        ],
        "objectives": [
            {"id": "O1", "quantity": "mass", "direction": "minimize"},
            {"id": "O2", "quantity": "stress", "direction": "minimize"},
        ],
    }  # fmt: skip
    s.update(over)
    return s


def challenge_changes() -> dict[str, Any]:
    """The environmental monitor's synthetic energy and mass model (every value labelled)."""
    ru = {"kind": "relative", "value": 0.3, "basis": "assumed"}
    return {
        "add": {
            "parameters": [
                P("temp_sensor_power", 0.0002, "W", uncertainty=ru),
                P("hum_sensor_power", 0.0003, "W", uncertainty=ru),
                P("mcu_power", 0.0003, "W", range=[0.0001, 0.0006]),
                P("radio_energy", 0.05, "J",
                  uncertainty={"kind": "interval", "low": 0.03, "high": 0.08, "basis": "assumed"}),
                {"name": "day", "value": 86400, "unit": "s", "origin": "user_supplied",
                 "source": {"kind": "user", "note": "definition of a day"}},
                P("enclosure_mass", 120, "g"),
                P("electronics_mass", 40, "g"),
                P("floor_power", 1e-6, "W", description="lower bound on net power"),
                P("self_discharge_tau", 300000000, "s"),
                {"name": "battery_energy", "unit": "J", "origin": "unknown",
                 "required_source": "datasheet of the selected cell"},
                {"name": "battery_mass", "unit": "g", "origin": "unknown",
                 "required_source": "datasheet of the selected cell"},
                {"name": "harvest_power", "unit": "W", "origin": "unknown",
                 "required_source": "site irradiance measurement and harvester datasheet"},
                {"name": "harvester_mass", "unit": "g", "origin": "unknown",
                 "required_source": "harvester datasheet"},
            ],
            "variables": [
                {"name": "msgs_per_day", "kind": "discrete", "unit": "1", "levels": [24, 48, 96]},
                {"name": "battery", "kind": "choice", "options": [
                    {"label": "cell_small", "component": "battery",
                     "sets": [P("battery_energy", 20000, "J"), P("battery_mass", 25, "g")]},
                    {"label": "cell_medium", "component": "battery",
                     "sets": [P("battery_energy", 40000, "J"), P("battery_mass", 50, "g")]},
                    {"label": "cell_large", "component": "battery",
                     "sets": [P("battery_energy", 80000, "J"), P("battery_mass", 110, "g")]},
                ]},
                {"name": "harvesting", "kind": "choice", "options": [
                    {"label": "none",
                     "sets": [P("harvest_power", 0, "W"), P("harvester_mass", 0, "g")]},
                    {"label": "small_pv",
                     "sets": [P("harvest_power", 0.0004, "W"), P("harvester_mass", 30, "g")]},
                ]},
            ],
            "equations": [
                {"id": "E1", "name": "avg_power", "unit": "W", "expression":
                 "temp_sensor_power + hum_sensor_power + mcu_power + radio_energy * msgs_per_day "
                 "/ day"},
                {"id": "E2", "name": "net_power", "unit": "W",
                 "expression": "max(avg_power - harvest_power, floor_power)"},
                {"id": "E3", "name": "lifetime", "unit": "month",
                 "expression": "battery_energy / net_power"},
                {"id": "E4", "name": "mass", "unit": "g", "expression":
                 "enclosure_mass + electronics_mass + battery_mass + harvester_mass"},
                {"id": "E5", "name": "operating_time", "unit": "month", "expression": "lifetime"},
            ],
            "objectives": [
                {"id": "O1", "quantity": "lifetime", "direction": "maximize", "unit": "month"},
                {"id": "O2", "quantity": "mass", "direction": "minimize", "unit": "g"},
                {"id": "O3", "quantity": "msgs_per_day", "direction": "maximize"},
            ],
            "dynamics": {
                "name": "stored energy", "independent_variable": "t", "time_unit": "s",
                "states": [{"name": "stored", "initial": "battery_energy", "unit": "J"}],
                "equations": {"stored": "harvest_power - avg_power - stored / self_discharge_tau"},
                "horizon": [0, 31557600],
            },
        }
    }  # fmt: skip


def design_env(tmp: Path) -> tuple[Any, Any, DesignService]:
    e, csvc = concept_env(tmp)
    d = DesignService(e.db)
    d.tools = e.svc
    e.svc.base.design = d
    return e, csvc, d


def monitor_concept(csvc: Any) -> str:
    row = csvc.create(text=MONITOR, spec=None, title=None, actor=OWNER, execution_id=None)
    asyncio.run(csvc.assess(row.id, actor=OWNER, execution_id=None))
    csvc.generate_architectures(row.id, actor=OWNER)
    return str(row.id)


def ok(rec: Any) -> dict[str, Any]:
    assert rec.status == "completed", rec.error
    out: dict[str, Any] = rec.result["output"]
    return out


# ---- specification, provenance and unknowns ---------------------------------------------------


def test_parameter_provenance_rules() -> None:
    p = Parameter.model_validate({"name": "x", "unit": "m", "origin": "assumed"})
    assert p.value is None and p.origin == "unknown"  # no value means unknown, never assumed
    with pytest.raises(ValidationError, match="unknown"):
        Parameter.model_validate({"name": "x", "value": 1, "unit": "m", "origin": "unknown"})
    for origin in ("measured", "manufacturer_specified", "source_derived", "calculated"):
        with pytest.raises(ValidationError):  # these need a reference to their source
            Parameter.model_validate(
                {"name": "x", "value": 1, "unit": "m", "origin": origin,
                 "source": {"kind": "datasheet"}}
            )  # fmt: skip
    ok_ = Parameter.model_validate(
        {"name": "x", "value": 1, "unit": "m", "origin": "manufacturer_specified",
         "source": {"kind": "datasheet", "ref": "DS-123 rev B"}}
    )  # fmt: skip
    assert ok_.source.ref == "DS-123 rev B"
    with pytest.raises(ValidationError):  # an estimate must say how it was estimated
        Parameter.model_validate({"name": "x", "value": 1, "unit": "m", "origin": "estimated"})
    with pytest.raises(ValidationError):  # a measured uncertainty needs a measured value
        Parameter.model_validate(
            {"name": "x", "value": 1, "unit": "m", "origin": "assumed", "source": SYN,
             "uncertainty": {"kind": "relative", "value": 0.1, "basis": "measured"}}
        )  # fmt: skip
    for bad in ("pi", "sin", "1x", "a" * 30):
        with pytest.raises(ValidationError):
            Parameter.model_validate({"name": bad, "value": 1, "unit": "m", "origin": "assumed",
                                      "source": SYN})  # fmt: skip


def test_spec_structure_validation() -> None:
    DesignSpec.model_validate(bracket())
    with pytest.raises(ValidationError, match="more than once"):
        DesignSpec.model_validate(bracket(parameters=[P("load", 1, "N"), P("load", 2, "N")]))
    with pytest.raises(ValidationError):  # interface between unknown components
        DesignSpec.model_validate(
            bracket(interfaces=[{"id": "I1", "source": "X", "target": "Y", "kind": "mechanical"}])
        )
    with pytest.raises(ValidationError):  # an option may only set a declared parameter
        DesignSpec.model_validate(
            bracket(variables=[{"name": "mat", "kind": "choice", "options": [
                {"label": "a", "sets": [P("ghost", 1, "m")]},
                {"label": "b", "sets": [P("ghost", 2, "m")]}]}])
        )  # fmt: skip
    with pytest.raises(ValidationError):  # forbidden expression content
        DesignSpec.model_validate(
            bracket(equations=[{"id": "E1", "name": "stress", "unit": "MPa",
                                "expression": "__import__('os')"}])
        )  # fmt: skip
    with pytest.raises(ValidationError):  # bounded: at most 8 variables
        DesignSpec.model_validate(
            bracket(variables=[{"name": f"v{i}", "kind": "discrete", "levels": [1, 2]}
                               for i in range(9)])
        )  # fmt: skip


def test_components_subsystems_interfaces_from_concept_architecture() -> None:
    from vector.concepts import architectures as arch
    from vector.concepts import intake

    s = intake.draft(MONITOR)
    st = {"spec": s, "version": 1, "architectures": arch.generate(s)}
    spec, _notes = convert.draft("c1", st, "A3")
    assert spec["concept_id"] == "c1" and spec["architecture_id"] == "A3"
    assert len(spec["components"]) >= 6 and spec["interfaces"] and spec["subsystems"]
    names = {p["name"] for p in spec["parameters"]}
    for c in spec["components"]:
        assert set(c["properties"]) <= names
    unknown = [p for p in spec["parameters"] if p["origin"] == "unknown"]
    assert unknown and all(p["required_source"] for p in unknown)  # never invented
    assert all(p.get("value") is None for p in unknown)
    assert {c["category"] for c in spec["constraints"]} >= {"mass"}
    state = d_project.new(spec, actor=OWNER, at="t", reason="draft", links={})
    # the concept's targets name quantities no equation defines yet: an honest draft
    assert state["status"] == "draft" and not state["structure"]["valid"]
    assert any("operating_time" in p for p in state["structure"]["problems"])
    with pytest.raises(KeyError):
        convert.draft("c1", st, "A9")


def test_concept_models_become_equations_with_provenance() -> None:
    from tests.test_concepts191 import energy_model_spec
    from vector.concepts import architectures as arch

    s = energy_model_spec()
    st = {"spec": s, "version": 3, "architectures": arch.generate(s)}
    spec, _notes = convert.draft("c1", st, "A1")
    assert spec["concept_version"] == 3
    eqs = {e["name"]: e for e in spec["equations"]}
    assert eqs["energy_needed"]["origin"] == "concept_model"
    assert "model M1" in eqs["energy_needed"]["source"]["ref"]
    params = {p["name"]: p for p in spec["parameters"]}
    assert params["k_loss"]["origin"] == "unknown" and params["k_loss"]["value"] is None
    assert params["avg_power"]["source"]["ref"].startswith("concept c1 v3")
    cons = {c["id"]: c for c in spec["constraints"]}
    assert cons["C9"]["quantity"] == "energy_needed" and cons["C9"]["requirement"] == "C9"
    state = d_project.new(spec, actor=OWNER, at="t", reason="draft", links={})
    problems = " | ".join(state["structure"]["problems"])
    assert "wrong_sum: dimensionally inconsistent" in problems
    assert "C10: avg_power is power but the limit is in kg" in problems
    assert state["status"] == "draft"


# ---- equations, dimensions and constraints ----------------------------------------------------


def test_dimensional_checks_and_constraint_units() -> None:
    st = d_project.new(bracket(), actor=OWNER, at="t", reason="r", links={})
    assert st["checks"]["coverage"] == "full"
    assert {e["status"] for e in st["checks"]["equations"]} == {"consistent"}
    bad = bracket(
        equations=[
            {"id": "E1", "name": "stress", "expression": "load / (width * thick)", "unit": "MPa"},
            {"id": "E2", "name": "mass", "expression": "density * length + width", "unit": "g"},
            {"id": "E3", "name": "ghosted", "expression": "phantom * 2", "unit": "m"},
            {"id": "E4", "name": "ratio", "expression": "width / thick"},
        ],
        constraints=[
            {"id": "K1", "quantity": "stress", "operator": "<=", "value": 1, "unit": "kg"},
            {"id": "K2", "quantity": "nothing", "operator": "<=", "value": 1},
            {"id": "K3", "quantity": "stress", "operator": "<=", "value": 1, "unit": "furlongs"},
        ],
        objectives=[],
    )
    c = model.check(DesignSpec.model_validate(bad).model_dump(mode="json", by_alias=True))
    by = {e["name"]: e["status"] for e in c["equations"]}
    assert by["mass"] == "inconsistent" and by["ghosted"] == "not_checkable"
    assert by["stress"] == "consistent" and by["ratio"] in ("consistent", "no_reference")
    units = {u["id"]: u["status"] for u in c["constraint_units"]}
    assert units == {"K1": "incompatible", "K2": "undefined_quantity", "K3": "unit_unverified"}
    assert c["coverage"] != "full"
    st2 = {"spec": DesignSpec.model_validate(bad).model_dump(mode="json", by_alias=True),
           "checks": c}  # fmt: skip
    assert not model.structure(st2["spec"], c)["valid"]


def test_circular_equations_are_a_structural_problem() -> None:
    s = bracket(
        equations=[
            {"id": "E1", "name": "a1", "expression": "b1 + load", "unit": "N"},
            {"id": "E2", "name": "b1", "expression": "a1 - load", "unit": "N"},
        ],
        constraints=[],
        objectives=[],
    )
    st = d_project.new(s, actor=OWNER, at="t", reason="r", links={})
    assert not st["structure"]["valid"] and st["status"] == "draft"
    assert any("circular" in p for p in st["structure"]["problems"])


# ---- configuration generation ---------------------------------------------------------------


def test_config_generation_full_reduced_and_rejection() -> None:
    st = d_project.new(bracket(), actor=OWNER, at="t", reason="r", links={})
    g = d_configs.generate(st["spec"], st["checks"])
    assert g["strategy"] == "full_factorial" and g["generated"] == 6
    assert g["configurations"][0]["inputs_si"]["width"] == pytest.approx(0.01)
    big = bracket(
        variables=[
            {"name": n, "kind": "continuous", "unit": "mm", "lower": 1, "upper": 7, "points": 7}
            for n in ("width", "thick", "w3", "w4")
        ],
        equations=[{"id": "E1", "name": "stress", "expression": "load / (width * thick)",
                    "unit": "MPa"}],
        objectives=[],
    )  # fmt: skip
    st2 = d_project.new(big, actor=OWNER, at="t", reason="r", links={})
    g2 = d_configs.generate(st2["spec"], st2["checks"])
    assert g2["design_space"] == 7**4 and g2["strategy"] != "full_factorial"
    assert g2["generated"] <= d_configs.MAX_CONFIGS and g2["left_out"] > 0
    # a hard constraint on a fixed quantity rejects configurations before any evaluation
    rej = bracket(constraints=[{"id": "K9", "quantity": "width", "operator": "<=", "value": 20,
                                "unit": "mm"}])  # fmt: skip
    st3 = d_project.new(rej, actor=OWNER, at="t", reason="r", links={})
    g3 = d_configs.generate(st3["spec"], st3["checks"])
    rejected = [c for c in g3["configurations"] if c["status"] == "rejected"]
    assert g3["rejected_before_evaluation"] == len(rejected) == 4  # widths 30 and 50 mm
    assert rejected[0]["rejections"][0]["id"] == "K9"
    lim = d_configs.generate(st["spec"], st["checks"], limit=2)
    assert lim["generated"] == 2 and lim["left_out"] == 4


# ---- evaluation, sensitivity, comparison and verification through the tool service ---------


def test_bracket_flow_through_tools_and_refinement_limits(tmp_path: Path) -> None:
    e, _c, d = design_env(tmp_path)
    did = ok(e.run("design.create", {"spec": bracket()}, actor=OWNER))["design_id"]
    ok(e.run("design.generate", {"design_id": did}))
    ev_rec = e.run("design.evaluate", {"design_id": did})
    ev = ok(ev_rec)
    configs = ev["data"]["configurations"]
    assert all(c["status"] == "evaluated" for c in configs)
    k1 = configs[0]  # width 10 mm, thick 2 mm: 100 N / 20 mm^2 = 5 MPa; 2700*0.2*1e-5*... g
    assert k1["outputs"]["stress"]["value"] == pytest.approx(5.0)
    assert k1["outputs"]["mass"]["value"] == pytest.approx(2700 * 0.2 * 0.01 * 0.002 * 1000)
    assert k1["eligibility"] == "violates"
    calc = ev["data"]["calculations"][0]
    assert calc["tool"] == "science.evaluate_model" and calc["status"] == "completed"
    nested = e.svc.get_record(calc["execution_id"])
    assert nested.origin["parent_execution"] == ev_rec.id
    op = ok(e.run("design.optimize", {"design_id": did, "rounds": 2}))
    comp = op["data"]["comparison"]
    assert comp["selection"]["status"] in ("not_selected", "tie", "sole_eligible", "selected")
    if len(comp["eligible"]) > 1:
        assert comp["selection"]["status"] != "selected"  # no weights, no winner
    refined = [c for c in d.require(did).state["configurations"] if c.get("round") == "refinement"]
    assert refined and len(d.require(did).state["configurations"]) <= d_configs.MAX_TOTAL
    assert all(c["status"] == "evaluated" for c in refined)
    bad = e.run("design.optimize", {"design_id": did, "rounds": 5})
    assert bad.status == "refused" and bad.error["code"] == "invalid_arguments"


def test_weights_justify_a_selection_and_unknowns_block_evaluation(tmp_path: Path) -> None:
    e, _c, _d = design_env(tmp_path)
    weighted = bracket(
        objectives=[
            {"id": "O1", "quantity": "mass", "direction": "minimize", "weight": 0.9},
            {"id": "O2", "quantity": "stress", "direction": "minimize", "weight": 0.1},
        ]
    )
    did = ok(e.run("design.create", {"spec": weighted}, actor=OWNER))["design_id"]
    ok(e.run("design.generate", {"design_id": did}))
    ok(e.run("design.evaluate", {"design_id": did}))
    comp = ok(e.run("design.optimize", {"design_id": did, "rounds": 0}))["data"]["comparison"]
    assert comp["selection"]["status"] in ("selected", "sole_eligible", "tie")
    # an unknown input: nothing is assumed, the configurations are not evaluable
    blank = bracket(parameters=[{"name": "load", "unit": "N", "origin": "unknown",
                                 "required_source": "load case from the application"},
                                P("density", 2700, "kg/m^3"), P("length", 0.2, "m")])  # fmt: skip
    did2 = ok(e.run("design.create", {"spec": blank}, actor=OWNER))["design_id"]
    ok(e.run("design.generate", {"design_id": did2}))
    ev = ok(e.run("design.evaluate", {"design_id": did2}))
    stress = [c for c in ev["data"]["configurations"]]
    assert all("stress" not in (c.get("outputs") or {}) for c in stress)
    assert any("load" in c.get("missing_inputs", []) for c in stress)
    sens = ok(e.run("design.sensitivity", {"design_id": did2, "outputs": ["stress"]}))
    res = sens["data"]["sensitivity"]
    assert res and all(r["status"] == "cannot_be_performed_responsibly" for r in res)
    v = ok(e.run("design.verify", {"design_id": did2}))["data"]["verification"]
    assert v["levels"]["engineering_constraints_satisfied"] in ("unknown", "not_satisfied")
    assert any("load" in m["name"] for m in v["missing_information"])
    assert v["levels"]["experimentally_demonstrated"] == "not_demonstrated"


def test_verification_levels_are_never_merged() -> None:
    st = d_project.new(bracket(), actor=OWNER, at="t", reason="r", links={})
    v = verify.record(st)
    assert v["levels"]["structurally_valid"] == "passed"
    assert v["levels"]["mathematically_evaluated"] == "not_run"
    assert v["levels"]["numerically_verified"] == "not_run"
    assert v["levels"]["engineering_constraints_satisfied"] == "unknown"
    assert v["levels"]["manufacturing_readiness"] == "not_assessed"
    st["configurations"] = [
        {"id": "K01", "status": "evaluated", "eligibility": "violates", "constraints": [
            {"id": "K1", "status": "violated", "hard": True}]},
    ]  # fmt: skip
    st["calculations"] = [
        {"status": "completed", "verification_status": "not_verified", "execution_id": "x1"},
        {"status": "failed", "execution_id": "x2"},
    ]
    st["simulations"] = [{"configuration": "K01", "outcome": "unavailable", "basis": "no scipy"}]
    assert verify.record(st)["levels"]["simulation"] == "not_run"
    st["simulations"] = [
        {"configuration": "K01", "outcome": "simulated"},
        {"configuration": "K01", "outcome": "failed", "basis": "solver"},
    ]
    v2 = verify.record(st)
    assert v2["levels"]["mathematically_evaluated"] == "passed"
    assert v2["levels"]["numerically_verified"] == "failed"
    assert v2["levels"]["engineering_constraints_satisfied"] == "not_satisfied"
    assert v2["levels"]["simulation"] == "partial"
    assert v2["levels"]["experimentally_demonstrated"] == "not_demonstrated"
    f = " | ".join(v2["failures"])
    assert "independent verification failed" in f and "x2 ended failed" in f
    assert "simulation of K01 failed" in f and "no evaluated configuration" in f
    assert v2["requirements_checked"]["R1"]["results"] == {"violated": 1}
    assert "not assessed as ready" in v2["statement"]


def test_sensitivity_library_plan_and_analysis() -> None:
    st = d_project.new(bracket(), actor=OWNER, at="t", reason="r", links={})
    cfg = d_configs.generate(st["spec"], st["checks"])["configurations"][0]
    not_yet = sensitivity.plan(st["spec"], st["checks"], cfg, ["stress"])
    assert not_yet["status"] == "cannot_be_performed_responsibly"
    cfg["status"] = "evaluated"
    plan = sensitivity.plan(st["spec"], st["checks"], cfg, ["stress"])
    ids = [c["id"] for b in plan["batches"] for c in b["cases"]]
    assert ids[0] == "base" and "load.plus" in ids and "width.minus" in ids
    # stress = load / (width*thick): coefficients +1, -1, -1 computed from the plan's cases
    vals: dict[str, dict[str, float]] = {}
    for b in plan["batches"]:
        for c in b["cases"]:
            x = c["values"]
            vals[c["id"]] = {"stress": x["load"] / (x["width"] * x["thick"])}
    res = sensitivity.analyse(plan, vals)
    co = {r["input"]: r["coefficient"] for r in res["outputs"]["stress"]["ranking"]}
    assert co["load"] == pytest.approx(1, abs=0.01)
    assert co["width"] == pytest.approx(-1, abs=0.01) and co["thick"] == pytest.approx(-1, abs=0.01)
    assert co.get("density", 0) == pytest.approx(0)
    assert sensitivity.NOT_RELIABILITY in json.dumps(res) or res.get("limitations")


def test_comparison_never_estimates_cost() -> None:
    spec = DesignSpec.model_validate(
        bracket(objectives=[{"id": "O1", "quantity": "cost", "direction": "minimize"},
                            {"id": "O2", "quantity": "mass", "direction": "minimize"}])
    ).model_dump(mode="json", by_alias=True)  # fmt: skip
    cfgs = [
        {"id": "K01", "eligibility": "eligible", "outputs": {"mass": {"si": 0.1, "value": 100}},
         "inputs_si": {}},
        {"id": "K02", "eligibility": "eligible", "outputs": {"mass": {"si": 0.2, "value": 200}},
         "inputs_si": {}},
    ]  # fmt: skip
    res = optimize.compare(spec, cfgs)
    assert "cost" not in json.dumps(res["scores"]) or all(
        res["scores"][k].get("cost") is None for k in res["scores"]
    )
    assert res["counts"] == {"eligible": 2}
    none = optimize.compare(spec, [{**cfgs[0], "eligibility": "violates"}])
    assert not none["eligible"] and "no design is recommended" in none["statement"]


def test_change_operations_and_their_refusals() -> None:
    spec = d_project.validate(bracket())
    new = d_project.apply_changes(
        spec,
        {
            "replace": {"constraints": [{"id": "K1", "quantity": "stress", "operator": "<=",
                                         "value": 2, "unit": "MPa"}]},
            "remove": ["O2"],
            "title": "Bracket v2",
        },
    )  # fmt: skip
    assert new["constraints"][0]["value"] == 2 and [o["id"] for o in new["objectives"]] == ["O1"]
    d = d_project.diff(spec, new)
    assert d["constraints"]["changed"] == ["K1"] and d["objectives"]["removed"] == ["O2"]
    for bad, needle in (
        ({"set": {"ghost": {"value": 1}}}, "no parameter"),
        ({"replace": {"widgets": []}}, "unknown group"),
        ({"replace": {"constraints": [{"id": "K7"}]}}, "no constraints item"),
        ({"add": {"widgets": [{}]}}, "unknown group"),
    ):
        with pytest.raises(ValueError, match=needle):
            d_project.apply_changes(spec, bad)
    with pytest.raises(ValidationError):  # the result is validated as a whole
        d_project.apply_changes(spec, {"add": {"parameters": [P("w2", "heavy", "N")]}})
    # removing a parameter an equation needs is a structural problem, reported by the checks
    gone = d_project.apply_changes(spec, {"remove": ["load"]})
    assert any(e["status"] == "not_checkable" for e in model.check(gone)["equations"])


# ---- versions, persistence and Guardian -----------------------------------------------------


def test_versions_are_new_rows_and_derived_results_reset(tmp_path: Path) -> None:
    e, _c, d = design_env(tmp_path)
    did = ok(e.run("design.create", {"spec": bracket()}, actor=OWNER))["design_id"]
    ok(e.run("design.generate", {"design_id": did}))
    ok(e.run("design.evaluate", {"design_id": did}))
    up = e.run(
        "design.update",
        {"design_id": did, "reason": "measured load",
         "changes": {"set": {"load": {"value": 120, "origin": "measured",
                                      "source": {"kind": "measurement", "ref": "bench log 7"}}}}},
        actor=OWNER,
    )  # fmt: skip
    out = ok(up)
    assert out["spec_version"] == 2 and out["status"] == "specified"
    row = d.require(did)
    assert "configurations" not in row.state  # results belong to version 1
    v1 = row.state["versions"][0]
    assert v1["results"]["configurations"] == 6
    assert row.state["versions"][1]["diff"]["parameters"]["changed"] == ["load"]
    rows = d.versions(did)
    assert [r.spec_version for r in rows] == [1, 2] and rows[0].spec != rows[1].spec
    same = e.run(
        "design.update",
        {"design_id": did, "reason": "again",
         "changes": {"set": {"load": {"value": 120, "origin": "measured",
                                      "source": {"kind": "measurement", "ref": "bench log 7"}}}}},
        actor=OWNER,
    )  # fmt: skip
    assert same.status == "failed" and "unchanged" in same.error["message"]
    nosrc = e.run(
        "design.update",
        {"design_id": did, "reason": "x", "changes": {"set": {"load": {"value": 9}}}},
        actor=OWNER,
    )
    assert nosrc.status == "failed" and "origin" in nosrc.error["message"]
    # persistence: a fresh service over the same database reads the same design and history
    d2 = DesignService(e.db)
    assert d2.require(did).state["version"] == 2 and len(d2.versions(did)) == 2
    with pytest.raises(ToolError):
        d2.delete(did, actor=AGENT)
    d2.delete(did, actor=OWNER)
    assert d2.get(did) is None
    with e.db.read() as uow:
        assert list(uow.design.versions(did)) == []  # the version log is deleted with it


def test_guardian_agent_limits_and_tool_definitions(tmp_path: Path) -> None:
    e, _c, d = design_env(tmp_path)
    defs = {t.definition.id: t.definition for t in e.registry.list()}
    assert set(TOOL_IDS) <= set(defs) and len(TOOL_IDS) == 9
    for tid in TOOL_IDS:
        df = defs[tid]
        assert df.category == "design" and df.risk == 0
        assert df.required_capabilities == ("design.analysis",)
        assert df.input_schema["additionalProperties"] is False
    bad = e.run("design.create", {"spec": bracket(), "exec": "ls"})
    assert bad.status == "refused" and bad.error["code"] == "invalid_arguments"
    # an agent may not enter values attributed to the user, a measurement or a manufacturer
    claimed = bracket(parameters=[
        {"name": "load", "value": 100, "unit": "N", "origin": "user_supplied",
         "source": {"kind": "user"}},
        P("density", 2700, "kg/m^3"), P("length", 0.2, "m")])  # fmt: skip
    r = e.run("design.create", {"spec": claimed}, actor=AGENT)
    assert r.status == "failed" and r.error["code"] == "user_decision_required"
    did = ok(e.run("design.create", {"spec": bracket()}, actor=AGENT))["design_id"]
    meas = e.run(
        "design.update",
        {"design_id": did, "reason": "x",
         "changes": {"set": {"load": {"value": 1, "origin": "measured",
                                      "source": {"kind": "measurement", "ref": "r"}}}}},
    )  # fmt: skip
    assert meas.status == "failed" and meas.error["code"] == "user_decision_required"
    big = e.run("design.generate", {"design_id": did, "limit": 500})
    assert big.status == "refused"
    # evaluating before generating, and an unknown design
    early = e.run("design.evaluate", {"design_id": did})
    assert early.status == "failed"
    missing = e.run("design.inspect", {"design_id": "nope"})
    assert missing.status == "failed" and missing.error["code"] == "not_found"
    # nested-call budget and cancellation are enforced by the service
    svc = d

    async def drive() -> list[str]:
        codes = []
        for budget, cancel in (([0], None), ([3], asyncio.Event())):
            if cancel is not None:
                cancel.set()
            try:
                await svc._call("science.evaluate_model", {}, actor=OWNER, execution_id=None,
                                origin={}, budget=budget, cancel=cancel)  # fmt: skip
            except ToolError as exc:
                codes.append(exc.code)
        return codes

    assert asyncio.run(drive()) == ["limit_exceeded", "cancelled"]


def test_hazardous_and_unknown_architecture_refused(tmp_path: Path) -> None:
    e, csvc, _d = design_env(tmp_path)
    cid = monitor_concept(csvc)
    r = e.run("design.create", {"concept_id": cid, "architecture_id": "A9"}, actor=OWNER)
    assert r.status == "failed" and r.error["code"] == "not_found"
    r2 = e.run("design.create", {"concept_id": "nope", "architecture_id": "A1"}, actor=OWNER)
    assert r2.status == "failed" and r2.error["code"] == "not_found"
    row = csvc.require(cid)
    st = dict(row.state)
    st["spec"] = {**st["spec"], "flags": [*st["spec"].get("flags", []), "hazardous_application"]}
    with e.db.transaction() as uow:
        uow.concepts.update_project(
            row.model_copy(update={"state": st, "version": row.version + 1}),
            expected_version=row.version,
        )
    r3 = e.run("design.create", {"concept_id": cid, "architecture_id": "A1"}, actor=OWNER)
    assert r3.status == "failed" and r3.error["code"] == "hazardous_application"


# ---- the environmental-monitor challenge, end to end ----------------------------------------


@needs_scipy
def test_environmental_monitor_challenge_end_to_end(tmp_path: Path) -> None:
    e, csvc, d = design_env(tmp_path)
    cid = monitor_concept(csvc)
    made = ok(e.run("design.create", {"concept_id": cid, "architecture_id": "A3"}, actor=OWNER))
    did = made["design_id"]
    assert made["overview"]["concept_id"] == cid and made["overview"]["architecture_id"] == "A3"
    assert made["overview"]["concept_version"] == csvc.require(cid).state["version"]
    up = ok(
        e.run(
            "design.update",
            {
                "design_id": did,
                "changes": challenge_changes(),
                "reason": "synthetic energy and mass model",
            },
            actor=OWNER,
        )
    )
    assert up["spec_version"] == 2 and up["overview"]["dimensional_coverage"] == "full"
    gen = ok(e.run("design.generate", {"design_id": did}))
    assert gen["overview"]["configurations"] == 18  # 3 cells x 2 harvesting x 3 rates
    ev = ok(e.run("design.evaluate", {"design_id": did}))
    cf = {c["id"]: c for c in ev["data"]["configurations"]}
    k01 = cf["K01"]  # small cell, no harvesting, 24 messages a day
    p = 0.0002 + 0.0003 + 0.0003 + 0.05 * 24 / 86400
    assert k01["outputs"]["avg_power"]["si"] == pytest.approx(p)
    assert k01["outputs"]["lifetime"]["value"] == pytest.approx(20000 / p / (86400 * 365.25 / 12),
                                                                rel=1e-6)  # fmt: skip
    assert k01["outputs"]["mass"]["value"] == pytest.approx(185)
    assert k01["eligibility"] == "violates"  # under 12 months
    assert sum(c["eligibility"] == "eligible" for c in cf.values()) == 15
    sims = ev["data"]["simulations"]
    assert len(sims) == 3 and all(s["outcome"] == "simulated" for s in sims)
    assert all(cf[s["configuration"]]["eligibility"] == "eligible" for s in sims)
    sens = ok(e.run("design.sensitivity", {"design_id": did}))["data"]["sensitivity"]
    top = sens[0]["outputs"]["lifetime"]["most_influential"]
    assert top[0] == "battery_energy"
    assert sens[0]["outputs"]["lifetime"]["high_impact_assumptions"]
    comp = ok(e.run("design.optimize", {"design_id": did}))["data"]["comparison"]
    assert comp["selection"]["status"] == "not_selected" and comp["pareto"]
    assert "K01" not in comp["pareto"] and comp["trade_offs"]
    ver = ok(e.run("design.verify", {"design_id": did}))
    lv = ver["data"]["verification"]["levels"]
    assert lv["structurally_valid"] == "passed" and lv["mathematically_evaluated"] == "passed"
    assert lv["numerically_verified"] == "verified" and lv["simulation"] == "completed"
    assert lv["engineering_constraints_satisfied"].startswith("satisfied_in_model_by_15")
    assert lv["experimentally_demonstrated"] == "not_demonstrated"
    assert lv["manufacturing_readiness"] == "not_assessed"
    assert ver["status"] == "verification_recorded"
    assert "battery_energy" in ver["data"]["verification"]["synthetic_values"]
    md = ok(e.run("design.report", {"design_id": did}))["data"]["markdown"]
    for title in d_report.TITLES:
        assert title in md
    assert "not readiness for manufacturing" in md and "synthetic" in md
    for word in ("manufactured", "validated device", "ready for production"):
        assert word not in md.replace("not been built", "")
    # every number came from a Guardian-checked nested tool call recorded in the store
    st = d.require(did).state
    for ref in [c["execution_id"] for c in st["calculations"]] + [
        s["execution_id"] for s in st["simulations"]
    ]:
        rec = e.svc.get_record(ref)
        assert rec.status == "completed" and rec.origin["parent_execution"]
    hist = ok(e.run("design.inspect", {"design_id": did, "section": "versions"}))["data"]
    assert [h["spec_version"] for h in hist] == [1, 2]


# ---- API, memory and base install ---------------------------------------------------------


def test_design_api_and_memory(client: Any, auth: dict[str, str], ctx: Any) -> None:
    caps = client.get("/api/v1/design/capabilities", headers=auth).json()
    assert caps["tools"] == list(TOOL_IDS) and caps["report_sections"] == len(d_report.TITLES)
    assert "experimentally_demonstrated" in caps["verification_levels"]
    made = client.post("/api/v1/design/projects", headers=auth, json={"spec": bracket()})
    assert made.status_code == 201, made.text
    did = made.json()["output"]["design_id"]
    for path, body in (("generate", {}), ("evaluate", {}), ("optimize", {"rounds": 0}),
                       ("verify", None)):  # fmt: skip
        r = client.post(f"/api/v1/design/projects/{did}/{path}", headers=auth, json=body or {})
        assert r.status_code == 200 and r.json()["execution"]["status"] == "completed", r.text
    got = client.get(f"/api/v1/design/projects/{did}", headers=auth).json()
    assert got["status"] == "verification_recorded"
    assert client.get(f"/api/v1/design/projects/{did}/versions", headers=auth).json()["items"]
    rep = client.get(f"/api/v1/design/projects/{did}/report", headers=auth)
    assert rep.status_code == 200 and "## 14. Verification status" in rep.text
    assert client.get("/api/v1/design/projects/zz", headers=auth).status_code == 404
    project = client.post("/api/v1/projects", headers=auth, json={"name": "P"}).json()
    mem = client.post(
        f"/api/v1/design/projects/{did}/memory", headers=auth, json={"project_id": project["id"]}
    )
    assert mem.status_code == 200, mem.text
    assert mem.json()["design_id"] == did
    actions = [a.action for a in ctx.guardian.audit.recent(50)]
    assert "design.create.request" in actions and "design.memory" in actions
    gone = client.delete(f"/api/v1/design/projects/{did}", headers=auth)
    assert gone.status_code == 204
    assert client.get("/api/v1/design/projects", headers=auth).json()["items"] == []


def test_design_library_without_optional_packages(tmp_path: Path) -> None:
    code = textwrap.dedent(
        f"""
        import importlib.abc, sys, json
        BLOCK = {{"sympy", "mpmath", "numpy", "scipy", "pint"}}
        class Block(importlib.abc.MetaPathFinder):
            def find_spec(self, name, path=None, target=None):
                if name.split(".")[0] in BLOCK:
                    raise ImportError("blocked " + name)
        sys.meta_path.insert(0, Block())
        from vector.design import project, configs, verify, report
        spec = {json.dumps(bracket())!r}
        st = project.new(json.loads(spec), actor="user:owner", at="t", reason="r", links={{}})
        g = configs.generate(st["spec"], st["checks"])
        st["configurations"] = g["configurations"]
        st["verification"] = verify.record(st)
        md = report.markdown(st)
        print(json.dumps([st["status"], st["checks"]["coverage"], g["generated"], len(md) > 0]))
        """
    )
    out = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=60
    )
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout.strip().splitlines()[-1]) == ["specified", "full", 6, True]
