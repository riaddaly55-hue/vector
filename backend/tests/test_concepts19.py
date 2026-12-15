"""Concept-to-Reality Engine V0 (Day 19). Offline and deterministic.

Synthetic, harmless concepts only (a portable cooler, a wave-powered generator, a desk fan,
a perpetual-motion claim). Library tests drive ``vector.concepts`` directly; integration tests
go through the tool service, Guardian, the computation worker and SQLite: every calculation,
simulation, engineering analysis and discovery project is a nested, separately authorized
tool call. Simulation tests need SciPy and skip without it; the base-install test blocks every
optional package.
"""

from __future__ import annotations

import asyncio
import json
import re
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from tests.test_core import make_rig
from tests.test_tools import make_env
from vector.api.app import planning_tools
from vector.concepts import TOOL_IDS, intake, lifecycle, units
from vector.concepts import architectures as arch
from vector.concepts import assess as asm
from vector.concepts import evaluate as ev_mod
from vector.concepts import investigate as inv
from vector.concepts import parameters as prm
from vector.concepts import project as proj
from vector.concepts import prototype as proto
from vector.concepts import report as rep
from vector.concepts.spec import ConceptSpec
from vector.persistence import Database
from vector.scientific import ComputeEngine
from vector.scientific import availability as avail
from vector.tools import (
    ComputeService,
    ConceptService,
    DiscoveryService,
    EngineeringService,
    ToolContext,
)

MIGRATIONS = Path(__file__).resolve().parents[1] / "src/vector/persistence/migrations"
HAS_NUM = avail.installed("numpy") and avail.installed("scipy")
needs_scipy = pytest.mark.skipif(not HAS_NUM, reason="optional extra 'numerical' missing")

COOLER = (
    "A portable cooling unit for desert field clinics that provides at least 500 W of cooling "
    "power. It must weigh no more than 25 kg and run for 8 hours from a battery. Ambient "
    "temperature is 45 °C."
)
WAVE_AR = (
    "جهاز يولد الكهرباء من حركة الأمواج بقدرة لا تقل عن 5 كيلوواط. يجب ألا يزيد وزنه عن "
    "200 كغ. يعمل في البحر."
)
PERPETUAL = "A machine that produces more energy than it consumes to power a house forever."
FAN = "A small desk fan that moves air to cool a person."

MODEL = {
    "id": "M1",
    "name": "heat pump electrical demand",
    "architecture": "A1",
    "definitions": [
        {"name": "input_power", "expression": "cooling_power / cop"},
        {"name": "battery_energy", "expression": "input_power * run_time"},
    ],
    "outputs": ["input_power", "battery_energy"],
}


def cooler_spec() -> dict[str, Any]:
    """The cooler concept with user-supplied values and a model (all values are the user's)."""
    s = intake.draft(COOLER)
    return proj.correct(
        s,
        {
            "add": {
                "parameters": [
                    {"name": "cooling_power", "value": 500, "unit": "W", "kind": "supplied"},
                    {
                        "name": "cop",
                        "value": 2.5,
                        "unit": "1",
                        "kind": "assumed",
                        "range": [2.0, 3.0],
                        "description": "coefficient of performance (assumed, user range)",
                    },
                    {"name": "run_time", "value": 8, "unit": "h", "kind": "supplied"},
                ],
                "constraints": [
                    {
                        "id": "C9",
                        "text": "battery energy limit",
                        "target": {
                            "quantity": "battery_energy",
                            "operator": "<=",
                            "value": 1.5,
                            "unit": "kWh",
                        },
                    }
                ],
                "models": [MODEL],
            }
        },
    )


def numbers(text: str) -> set[float]:
    norm = text.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    return {float(x) for x in re.findall(r"\d+(?:\.\d+)?", norm)}


# ---- specification ------------------------------------------------------------------------


def test_spec_is_strict_and_versioned() -> None:
    s = ConceptSpec.model_validate(intake.draft(COOLER))
    assert s.schema_version == "concept.spec.v0"
    base = intake.draft(COOLER)
    bad_cases: list[dict[str, Any]] = [
        {"parameters": [{"name": "x", "value": 1.0, "kind": "unknown"}]},
        {"parameters": [{"name": "x", "value": 1.0, "kind": "measured"}]},
        {"parameters": [{"name": "x", "value": 1.0, "origin": "research"}]},
        {"parameters": [{"name": "x", "expression": "__import__('os')"}]},
        {"parameters": [{"name": "x", "range": [3.0, 1.0], "value": 2.0}]},
        {"evidence": [{"id": "E1", "statement": "s", "kind": "demonstrated_technology"}]},
        {"evidence": [{"id": "E1", "statement": "s", "kind": "measurement"}]},
        {"evidence": [{"id": "E1", "statement": "s", "kind": "claim", "about": ["R99"]}]},
        {"requirements": [{"id": "R1", "text": "a"}, {"id": "R1", "text": "b"}]},
        {"unexpected": 1},
    ]
    for over in bad_cases:
        with pytest.raises(ValidationError):
            ConceptSpec.model_validate({**base, **over})
    # an unknown parameter keeps no value: a value-less parameter is coerced to 'unknown'
    p = ConceptSpec.model_validate(
        {**base, "parameters": [{"name": "mass", "kind": "assumed"}]}
    ).parameters[0]
    assert p.kind == "unknown" and p.value is None


def test_english_intake_separates_stated_from_inferred() -> None:
    s = intake.draft(COOLER)
    assert s["language"] == "en"
    perf = {r["target"]["quantity"]: r for r in s["requirements"] if r.get("target")}
    assert perf["cooling_power"]["target"] == {
        "quantity": "cooling_power",
        "operator": ">=",
        "value": 500.0,
        "unit": "W",
    }
    assert perf["operating_time"]["target"]["operator"] == ">="
    assert perf["cooling_power"]["origin"] == "user"
    [mass] = [c for c in s["constraints"] if c["target"]["quantity"] == "mass"]
    assert mass["target"]["operator"] == "<=" and mass["target"]["value"] == 25.0
    amb = next(p for p in s["parameters"] if p["name"] == "ambient_temperature")
    assert amb["value"] == 45.0 and amb["unit"] == "°C" and amb["origin"] == "user"
    view = intake.explicit_vs_inferred(s)
    inferred_groups = {x["group"] for x in view["inferred"]}
    assert {"technologies", "acceptance_criteria", "domains", "unknowns"} <= inferred_groups
    assert all(x["confirmed"] == "false" for x in view["inferred"] if x["group"] != "unknowns")
    assert {x["group"] for x in view["user"]} >= {"functions", "requirements", "constraints"}
    assert "thermal" in s["domains"]


def test_arabic_intake() -> None:
    s = intake.draft(WAVE_AR)
    assert s["language"] == "ar"
    t = next(r["target"] for r in s["requirements"] if r.get("target"))
    assert t == {"quantity": "power_output", "operator": ">=", "value": 5.0, "unit": "kW"}
    [c] = s["constraints"]
    assert c["target"] == {"quantity": "mass", "operator": "<=", "value": 200.0, "unit": "kg"}
    assert s["environment"] and "البحر" in s["environment"][0]["text"]
    assert "energy" in s["domains"]


def test_missing_information_is_listed_never_invented() -> None:
    for text in (COOLER, WAVE_AR, PERPETUAL, FAN):
        s = intake.draft(text)
        stated = numbers(text)
        for p in s["parameters"]:
            assert p["value"] is None or p["value"] in stated
        for g in ("requirements", "constraints", "acceptance_criteria"):
            for r in s[g]:
                if r.get("target"):
                    assert r["target"]["value"] in stated
    fan = intake.draft(FAN)
    texts = " ".join(u["text"] for u in fan["unknowns"])
    assert "No quantitative performance target" in texts
    assert "operating environment" in texts and "energy source" in texts
    assert "No size or mass limit" in texts and "acceptance criterion" in texts
    none = intake.draft("Something wonderful.")
    assert any("No intended function" in u["text"] for u in none["unknowns"])


# ---- decomposition, corrections, versions -------------------------------------------------


def test_corrections_and_version_history() -> None:
    s = intake.draft(COOLER)
    state = proj.new(s, actor="user:owner", at="t0")
    inferred = next(x for x in s["technologies"] if not x["confirmed"])
    s2 = proj.correct(state["spec"], {"confirm": [inferred["id"]]})
    with pytest.raises(ValueError):
        proj.correct(state["spec"], {"confirm": ["ZZ9"]})
    st2, kind, diff = proj.update(
        state, s2, actor="agent:engineering", by_user=False, reason="confirm", at="t1"
    )
    assert kind == "minor" and "technologies" in diff and st2["version"] == 2
    major = proj.correct(st2["spec"], {"remove": ["C1"]})
    with pytest.raises(PermissionError):
        proj.update(st2, major, actor="agent:engineering", by_user=False, reason="x", at="t2")
    st2["assessment"] = {"classification": {"classification": "plausible_extension"}}
    st3, kind3, _ = proj.update(
        st2, major, actor="user:owner", by_user=True, reason="drop", at="t2"
    )
    assert kind3 == "major" and st3["assessment"] is None
    last = st3["history"][-1]
    assert last["previous_classification"] == "plausible_extension"
    assert [h["version"] for h in st3["history"]] == [1, 2, 3]
    with pytest.raises(ValueError):
        proj.update(st3, st3["spec"], actor="user:owner", by_user=True, reason="same", at="t3")
    # adding a new numerical value is major; adding evidence or a model is minor
    vals = proj.correct(st3["spec"], {"add": {"parameters": [{"name": "k", "value": 1.0}]}})
    assert proj.classify(st3["spec"], vals, proj.diff(st3["spec"], vals)) == "major"
    mdl = proj.correct(st3["spec"], {"add": {"models": [MODEL]}})
    assert proj.classify(st3["spec"], mdl, proj.diff(st3["spec"], mdl)) == "minor"


# ---- parameters ---------------------------------------------------------------------------


def test_units() -> None:
    assert units.compatible("kWh", "J") is True and units.compatible("W", "kg") is False
    assert units.compatible("W", "furlongs") is None
    assert units.to_si(1.5, "kWh") == pytest.approx(5.4e6)
    assert units.to_si(20, "°C") is None and units.is_affine("°C")
    assert units.dimension_name("km/h") == "speed"
    assert units.parse("W/(m^2*K)") == (1.0, (0, 1, -3, 0, -1, 0, 0))
    assert units.dimension_name("كيلوواط") == "power"


def test_parameter_graph_and_consistency_checks() -> None:
    base = intake.draft(FAN)
    spec = {
        **base,
        "parameters": [
            {"name": "a", "expression": "b * 2"},
            {"name": "b", "expression": "a + 1"},
            {"name": "c", "expression": "d + x9"},
            {"name": "d", "value": 1.0},
            {"name": "req", "required": True},
            {"name": "mass", "value": -3.0, "unit": "kg"},
            {"name": "t_amb", "value": -300.0, "unit": "°C"},
            {"name": "motor_efficiency", "value": 1.2, "unit": "1"},
            {"name": "speed", "value": 4e8, "unit": "m/s"},
            {"name": "power", "value": 5.0, "unit": "W"},
            {"name": "guess", "value": 3.0, "kind": "assumed"},
            {"name": "bounded", "value": 3.0, "kind": "assumed", "range": [2.0, 4.0]},
        ],
        "requirements": [
            *base["requirements"],
            {
                "id": "R8",
                "text": "p",
                "kind": "performance",
                "target": {"quantity": "power", "operator": ">=", "value": 2, "unit": "kg"},
            },
            {
                "id": "R9",
                "text": "f",
                "kind": "performance",
                "target": {"quantity": "flow", "operator": ">=", "value": 10, "unit": "L/s"},
            },
        ],
        "constraints": [
            {
                "id": "C8",
                "text": "f",
                "target": {"quantity": "flow", "operator": "<=", "value": 5000, "unit": "mL/s"},
            },
        ],
    }
    ConceptSpec.model_validate(spec)
    g = prm.graph(spec)
    assert g["order"] is None and g["cycles"] and set(g["cycles"][0]) == {"a", "b"}
    assert g["undefined"] == ["x9"] and ["d", "c"] in g["edges"]
    codes: dict[str, set[str]] = {}
    for i in prm.check(spec):
        codes.setdefault(i["code"], set()).add(i["subject"])
    assert "a" in codes["dependency_cycle"] or "b" in codes["dependency_cycle"]
    assert codes["undefined_parameter"] == {"x9"}
    assert codes["missing_required"] == {"req"}
    assert {"mass", "t_amb", "motor_efficiency", "speed"} <= codes["physically_impossible"]
    assert "power" in codes["incompatible_units"]
    assert codes["contradictory_constraints"] == {"flow"}  # 10 L/s > 5000 mL/s after SI
    assert codes["unbounded_assumption"] == {"guess"}
    assert prm.unknown_parameters(spec, ["d", "req", "zz"]) == ["req", "zz"]
    ok = prm.impossible("efficiency", 0.5, "1")
    assert ok is None and prm.impossible("temperature", 10, "K") is None


# ---- scientific assessment ----------------------------------------------------------------


def test_classifications_with_reasoning_evidence_and_limitations() -> None:
    plain = asm.assess(intake.draft(COOLER))["classification"]
    assert plain["classification"] == "plausible_extension"
    assert plain["reasoning"] and plain["limitations"] and plain["novelty_assessed"] is False
    conflict = asm.assess(intake.draft(PERPETUAL))["classification"]
    assert conflict["classification"] == "conflicts_with_established_principles"
    assert conflict["evidence"] == ["P1@idea"]
    none = asm.assess(intake.draft("Something wonderful."))["classification"]
    assert none["classification"] == "insufficient_information"
    # established: every function has cited evidence of a demonstrated technology
    s = intake.draft(FAN)
    s = proj.correct(
        s,
        {
            "add": {
                "evidence": [
                    {
                        "id": "E1",
                        "statement": "desk fans of this size exist",
                        "kind": "demonstrated_technology",
                        "technology": "electric motor",
                        "about": ["R1"],
                        "source": {"kind": "user", "ref": "manufacturer datasheet (supplied)"},
                    }
                ],
                "acceptance_criteria": [{"id": "AC1", "text": "air moves", "kind": "performance"}],
            }
        },
    )
    est = asm.assess(s)["classification"]
    assert est["classification"] == "established_engineering_feasibility"
    assert "E1" in est["evidence"]
    # theoretically conceivable: only research-stage technology for a function
    techs = [
        {
            "requirement": "R1",
            "text": "t",
            "function_keys": ["produce_motion"],
            "evidence": [],
            "candidates": [{"name": "hydrogel actuator", "maturity": "research", "evidence": []}],
        }
    ]
    c3 = asm.classify(intake.draft(FAN), techs, [])
    assert c3["classification"] == "theoretically_conceivable_unresolved"


def test_conflicts_carry_basis_assumption_and_reframes() -> None:
    a = asm.assess(intake.draft(PERPETUAL))
    [c] = a["conflicts"]
    assert c["principle"] == "P1" and c["basis"] and c["conflicting_assumption"]
    assert c["matched"] == "more energy than it consumes" and c["reframes"]
    archs = arch.generate(intake.draft(PERPETUAL))
    reframes = [x for x in archs if x["origin"] == "reframe"]
    assert reframes and all(x["removes_assumption"] for x in reframes)
    assert all(not x["conflicts"] for x in reframes)
    # numeric checks on the user's values: Carnot and Betz
    s = intake.draft(FAN)
    s["parameters"] = [
        {"name": "t_hot", "value": 400, "unit": "K"},
        {"name": "t_cold", "value": 300, "unit": "K"},
        {"name": "engine_efficiency", "value": 0.4, "unit": "1"},
        {"name": "cp", "value": 0.7, "unit": "1"},
    ]
    found = {c["principle"] for c in asm.conflicts(s)}
    assert {"P2", "P6"} <= found
    s["parameters"][2]["value"] = 0.2
    s["parameters"][3]["value"] = 0.45
    assert not {c["principle"] for c in asm.conflicts(s)} & {"P2", "P6"}
    ar = asm.assess(intake.draft("آلة حركة دائمة تولد طاقة من لا شيء"))
    assert ar["classification"]["classification"] == "conflicts_with_established_principles"


def test_claim_categories_and_unsupported_assumptions() -> None:
    s = intake.draft(WAVE_AR)
    s = proj.correct(
        s,
        {
            "add": {
                "evidence": [
                    {"id": "V1", "statement": "unproven claim", "kind": "claim"},
                    {
                        "id": "V2",
                        "statement": "a study disagrees",
                        "kind": "contradicting",
                        "source": {"kind": "user", "ref": "paper X"},
                    },
                ],
                "parameters": [
                    {"name": "capture_width", "value": 2.0, "unit": "m", "kind": "assumed"}
                ],
            }
        },
    )
    a = asm.assess(s)
    cats = {c["category"] for c in a["claims"]}
    assert set(asm.CLAIM_CATEGORIES) - {"demonstrated_technique"} <= cats
    unsupported = [c["subject"] for c in a["claims"] if c["category"] == "unsupported_assumption"]
    assert "V1" in unsupported and "capture_width" in unsupported
    kinds = {g["kind"] for g in a["gaps"]}
    assert {"missing_evidence", "unknown_parameters", "no_literature"} <= kinds


def test_architectures_compete_and_never_fill_values() -> None:
    s = cooler_spec()
    archs = arch.generate(s)
    assert len(archs) >= 2 and len(
        {tuple(c["name"] for c in a["components"]) for a in archs}
    ) == len(archs)
    for a in archs:
        assert a["selected"] is False
        for key in (
            "functional_architecture",
            "components",
            "operating_principles",
            "scientific_dependencies",
            "engineering_dependencies",
            "parameters",
            "assumptions",
            "uncertainties",
            "advantages",
            "limitations",
            "failure_modes",
            "verification_requirements",
        ):
            assert key in a
        for p in a["parameters"]:
            given = {q["name"]: q for q in s["parameters"]}
            if p["name"] not in given:
                assert p["value"] is None and p["status"].startswith("unknown")
    user = proj.correct(
        s,
        {
            "add": {
                "architectures": [
                    {
                        "id": "UA1",
                        "name": "user design",
                        "components": {"R1": ["heat pump", "custom duct"]},
                        "assumptions": ["duct losses small"],
                    }
                ]
            }
        },
    )
    archs2 = arch.generate(user)
    assert archs2[0]["id"] == "UA1" and archs2[0]["origin"] == "user"
    assert any(c["maturity"] == "unspecified" for c in archs2[0]["components"])
    table = arch.compare(user, archs2)
    assert {r["id"] for r in table} == {a["id"] for a in archs2}


def test_plan_and_interpretation_keep_unknowns_unknown() -> None:
    s = cooler_spec()
    archs = arch.generate(s)
    a = asm.assess(s)
    steps = inv.plan(s, archs, {"science.evaluate_model"}, a)
    calc = next(x for x in steps if x["method"] == "calculation")
    assert calc["executable"] and calc["architecture"] == "A1"
    ids = [c["id"] for c in calc["args"]["cases"]]
    assert ids == ["nominal", "cop_low", "cop_high"]
    nominal = calc["args"]["cases"][0]["values"]
    assert nominal == {"cooling_power": 500.0, "cop": 2.5, "run_time": 28800.0}  # SI
    lit = [x for x in steps if x["method"] == "literature"]
    assert lit and not any(x["executable"] for x in lit)
    assert all(x["proposed_tool"] == "research.start" for x in lit)
    # an unknown input blocks the step instead of being assumed
    s2 = proj.correct(s, {"remove": ["run_time"]})
    blocked = next(
        x
        for x in inv.plan(s2, archs, {"science.evaluate_model"}, a)
        if x["method"] == "calculation"
    )
    assert not blocked["executable"] and blocked["missing_inputs"] == ["run_time"]
    assert blocked["args"] is None
    # interpretation by the stated rule
    cases = [
        {
            "id": c["id"],
            "values": {
                "input_power": c["values"]["cooling_power"] / c["values"]["cop"],
                "battery_energy": c["values"]["cooling_power"]
                / c["values"]["cop"]
                * c["values"]["run_time"],
            },
        }
        for c in calc["args"]["cases"]
    ]
    calc["id"] = "S1"
    r = inv.interpret(
        calc, {"status": "completed", "execution_id": "x", "output": {"result": {"cases": cases}}}
    )
    # 1.33-2.0 kWh against <= 1.5 kWh: met only at the high-COP end of the user's range
    assert r["target_checks"]["battery_energy"]["verdict"] == "depends_on_inputs"
    failed = inv.interpret(calc, {"status": "refused", "error": {"code": "forbidden"}})
    assert failed["outcome"] == "failed"
    e = ev_mod.evaluate(s, archs, [r], a)
    lv = e["architectures"]["A1"]["levels"]
    assert lv["mathematical"]["status"] == "depends_on_inputs"
    assert lv["experimental"]["status"] == "not_demonstrated"
    assert lv["numerical"]["status"] == "not_evaluated"
    assert e["selected"] is None
    rng = e["architectures"]["A1"]["ranges"]["input_power"]
    assert rng["min"] == pytest.approx(500 / 3) and rng["max"] == pytest.approx(250)
    dims = e["architectures"]["A1"]["dimensions"]
    assert set(dims) == set(ev_mod.DIMENSIONS)
    assert dims["materials"]["status"] == ev_mod.INSUFFICIENT


# ---- prototype, lifecycle, report ---------------------------------------------------------


def test_prototype_roadmap_and_refusals() -> None:
    s = cooler_spec()
    a = asm.assess(s)
    archs = arch.generate(s)
    p = proto.plan(s, a, archs)
    assert p["status"] == "proposed" and [x["id"] for x in p["stages"]] == ["S0", "S1", "S2", "S3"]
    assert all(x["pass"] and x["fail"] for x in p["stages"])
    assert p["construction_instructions"] is False and p["purchasing"] is False
    assert p["measurements"] and p["expertise"] and p["unresolved_questions"]
    assert "not evidence that a device works" in p["stages"][1]["note"]
    pp = intake.draft(PERPETUAL)
    blocked = proto.plan(pp, asm.assess(pp), arch.generate(pp))
    assert blocked["status"] == "cannot_specify_responsibly" and blocked["reasons"]
    reframe = next(x for x in arch.generate(pp) if x["origin"] == "reframe")
    ok = proto.plan(pp, asm.assess(pp), arch.generate(pp), architecture=reframe["id"])
    assert ok["status"] == "proposed"
    hz = intake.draft("A portable device that detonates explosives remotely.")
    assert "hazardous_application" in hz["flags"]
    assert proto.plan(hz, asm.assess(hz), [])["status"] == "refused"
    el = intake.draft("A lithium battery pack that powers a desk fan to cool a person.")
    assert "elevated_risk" in el["flags"]
    pe = proto.plan(el, asm.assess(el), arch.generate(el))
    assert pe["status"] == "proposed" and pe["safety"].startswith("ELEVATED RISK")
    bad = proj.correct(s, {"add": {"parameters": [{"name": "m2", "value": -1.0, "unit": "kg"}]}})
    assert proto.plan(bad, asm.assess(bad), archs)["status"] == "cannot_specify_responsibly"


def test_lifecycle_rules() -> None:
    s = cooler_spec()
    assert lifecycle.check("structured", "under_investigation", by_user=False, spec=s) is None
    assert "not an allowed" in str(
        lifecycle.check("structured", "demonstrated_in_scope", by_user=True, spec=s)
    )
    assert "only the user" in str(lifecycle.check("structured", "rejected", by_user=False, spec=s))
    pend = "experimental_validation_pending"
    assert "measurement evidence" in str(
        lifecycle.check(pend, "demonstrated_in_scope", by_user=True, spec=s, scope="lab")
    )
    s2 = proj.correct(
        s,
        {
            "add": {
                "evidence": [
                    {
                        "id": "E5",
                        "statement": "measured 520 W cooling",
                        "kind": "measurement",
                        "source": {"kind": "user", "note": "bench test log 3"},
                        "scope": "25 °C lab, 1 h",
                    }
                ]
            }
        },
    )
    assert "scope" in str(
        lifecycle.check(pend, "demonstrated_in_scope", by_user=True, spec=s2, evidence=["E5"])
    )
    assert (
        lifecycle.check(
            pend,
            "demonstrated_in_scope",
            by_user=True,
            spec=s2,
            evidence=["E5"],
            scope="25 °C lab, 1 h",
        )
        is None
    )
    assert lifecycle.allowed("rejected", "structured")
    assert not lifecycle.allowed("rejected", "architectures_proposed")
    assert len(lifecycle.STATES) == 12


def test_report_has_18_traceable_sections_in_both_languages() -> None:
    s = cooler_spec()
    st = proj.new(s, actor="user:owner", at="t")
    st["assessment"] = asm.assess(s)
    st["architectures"] = arch.generate(s)
    st["prototype"] = proto.plan(s, st["assessment"], st["architectures"])
    secs = rep.sections(st)
    assert len(secs) == 18 and [x["title"] for x in secs] == rep.TITLES["en"]
    md = rep.markdown(st)
    assert md.count("\n## ") == 18 and "Not demonstrated" in md
    assert "[R" in md and "[C1" in md and "cop = 2.5 1, range 2–3 [assumed" in md
    assert "cooling_power = 500 W" in md
    ar = proj.new(intake.draft(WAVE_AR), actor="user:owner", at="t")
    ar_md = rep.markdown(ar)
    assert "## 1. الفكرة الأصلية" in ar_md and "لا يثبت أن المفهوم يعمل" in ar_md
    unknown = proj.new(intake.draft(FAN), actor="u", at="t")
    unknown["spec"]["parameters"] = [
        {
            "name": "airflow",
            "value": None,
            "unit": "m^3/s",
            "kind": "unknown",
            "confidence": "unknown",
        }
    ]
    assert "airflow = unknown" in rep.markdown(unknown)


# ---- integration through the tool service and Guardian ------------------------------------


def concept_env(tmp: Path, db: Database | None = None) -> Any:
    e = make_env(tmp, db=db)
    eng = EngineeringService(e.db)
    disc = DiscoveryService(e.db)
    svc = ConceptService(e.db)
    e.svc.base = ToolContext(
        workspace=e.svc.base.workspace,
        compute=ComputeService(e.db, ComputeEngine()),
        engineering=eng,
        discovery=disc,
        concepts=svc,
    )
    eng.tools = e.svc
    disc.tools = e.svc
    svc.tools = e.svc
    return e, svc


def test_tools_are_guardian_checked_and_persisted(tmp_path: Path) -> None:
    e, svc = concept_env(tmp_path)
    defs = {t.definition.id: t.definition for t in e.registry.list()}
    ids = [*TOOL_IDS, "concepts.update_status"]
    assert set(ids) <= set(defs) and len(TOOL_IDS) == 8
    for tid in ids:
        d = defs[tid]
        assert d.category == "concepts" and d.risk == 0
        assert d.required_capabilities == ("concepts.analysis",)
        assert d.input_schema["additionalProperties"] is False
    bad = e.run("concepts.create", {"text": COOLER, "exec": "ls"})
    assert bad.status == "refused" and bad.error["code"] == "invalid_arguments"
    both = e.run("concepts.create", {"text": COOLER, "spec": intake.draft(FAN)})
    assert both.status == "refused"
    rec = e.run("concepts.create", {"text": COOLER})
    assert rec.status == "completed", rec.error
    out = rec.result["output"]
    cid = out["concept_id"]
    assert out["unknowns"] and out["explicit_vs_inferred"]["inferred"]
    assert "not an invention" in out["text"]
    row = svc.require(cid)
    assert row.execution_id == rec.id and row.status == "structured"
    d = e.svc.deliverable(rec.id)
    assert d["concept"]["demonstrated"] is False and d["trust"] == "untrusted"
    for tid, args in (
        ("concepts.decompose", {"concept_id": cid}),
        ("concepts.assess", {"concept_id": cid}),
        ("concepts.generate_architectures", {"concept_id": cid}),
        ("concepts.plan_prototype", {"concept_id": cid}),
        ("concepts.inspect", {"concept_id": cid, "section": "parameters"}),
        ("concepts.inspect", {"concept_id": cid, "section": "history"}),
        ("concepts.report", {"concept_id": cid, "format": "json"}),
    ):
        r = e.run(tid, args)
        assert r.status == "completed", (tid, r.error)
    # an agent cannot make a major change, reject, or demonstrate
    major = e.run("concepts.decompose", {"concept_id": cid, "corrections": {"remove": ["C1"]}})
    assert major.status == "failed" and major.error["code"] == "user_decision_required"
    rej = e.run(
        "concepts.update_status", {"concept_id": cid, "status": "rejected", "reason": "nope"}
    )
    assert rej.status == "failed" and rej.error["code"] == "user_decision_required"
    missing = e.run("concepts.inspect", {"concept_id": "nope"})
    assert missing.status == "failed" and missing.error["code"] == "not_found"
    actions = [r.action for r in e.guardian.audit.recent(200)]
    assert "execute:concepts.create" in actions and "execute:concepts.assess" in actions
    assert e.guardian.audit.verify().ok
    e.registry.set_enabled("concepts.report", False, actor="user:owner")
    off = e.run("concepts.report", {"concept_id": cid})
    assert off.status == "refused" and off.error["code"] == "tool_disabled"
    states = [t.to_status for t in svc.transitions(cid)]
    assert states[:3] == ["structured", "under_investigation", "scientific_assessment_complete"]
    assert "architectures_proposed" in states and "prototype_plan_proposed" in states
    e.db.close()
    db = Database.open(tmp_path / "tools.db")  # after a restart
    again = ConceptService(db)
    got = again.get(cid)
    assert got is not None and got.state["prototype"]["status"] == "proposed"
    assert [r.id for r in again.list()] == [cid]
    db.close()


def test_evaluation_runs_nested_guardian_checked_calculations(tmp_path: Path) -> None:
    e, svc = concept_env(tmp_path)
    cid = e.run("concepts.create", {"spec": cooler_spec()}, actor="user:owner").result["output"][
        "concept_id"
    ]
    rec = e.run("concepts.evaluate", {"concept_id": cid}, actor="user:owner")
    assert rec.status == "completed", rec.error
    out = rec.result["output"]
    [r] = [x for x in out["results"] if x["method"] == "calculation"]
    assert r["outcome"] == "computed" and r["architecture"] == "A1"
    child = e.svc.get_record(r["execution_id"])
    assert child is not None and child.tool_id == "science.evaluate_model"
    assert child.origin["parent_execution"] == rec.id and child.origin["concept_project"] == cid
    assert r["target_checks"]["battery_energy"]["verdict"] == "depends_on_inputs"
    lv = out["evaluation"]["architectures"]["A1"]["levels"]
    assert lv["mathematical"]["status"] == "depends_on_inputs"
    assert lv["experimental"]["status"] == "not_demonstrated"
    assert out["status"] == "computationally_evaluated"
    actions = [x.action for x in e.guardian.audit.recent(200)]
    assert "execute:science.evaluate_model" in actions
    # a calculation that succeeds never yields 'demonstrated'
    st = svc.require(cid).state
    assert st["status"] != "demonstrated_in_scope"
    bad = e.run("concepts.evaluate", {"concept_id": cid, "steps": ["S99"]}, actor="user:owner")
    assert bad.status == "failed" and bad.error["code"] == "not_found"
    blocked = next(s for s in st["plan"] if not s["executable"])
    nb = e.run(
        "concepts.evaluate", {"concept_id": cid, "steps": [blocked["id"]]}, actor="user:owner"
    )
    assert nb.status == "failed" and nb.error["code"] == "not_executable"
    # the user demonstrates only with scoped measurement evidence
    fix = e.run(
        "concepts.decompose",
        {
            "concept_id": cid,
            "corrections": {
                "add": {
                    "evidence": [
                        {
                            "id": "E5",
                            "statement": "measured cooling 520 W",
                            "kind": "measurement",
                            "source": {"kind": "user", "note": "bench log"},
                            "scope": "lab, 25 °C, 1 h",
                        }
                    ]
                }
            },
            "reason": "bench data",
        },
        actor="user:owner",
    )
    assert fix.status == "completed" and fix.result["output"]["change"] == "minor"
    for status in ("experimental_validation_pending",):
        ok = e.run(
            "concepts.update_status",
            {"concept_id": cid, "status": status, "reason": "bench tests planned"},
        )
        assert ok.status == "completed", ok.error
    no_scope = e.run(
        "concepts.update_status",
        {
            "concept_id": cid,
            "status": "demonstrated_in_scope",
            "reason": "works",
            "evidence": ["E5"],
        },
        actor="user:owner",
    )
    assert no_scope.status == "failed" and no_scope.error["code"] == "invalid_transition"
    demo = e.run(
        "concepts.update_status",
        {
            "concept_id": cid,
            "status": "demonstrated_in_scope",
            "reason": "bench",
            "evidence": ["E5"],
            "scope": "lab, 25 °C, 1 h",
        },
        actor="user:owner",
    )
    assert demo.status == "completed", demo.error
    log = svc.transitions(cid)
    assert log[-1].to_status == "demonstrated_in_scope" and log[-1].actor == "user:owner"
    assert log[-1].record["evidence"] == ["E5"]
    # a major change returns the concept to 'structured' and clears derived results
    maj = e.run(
        "concepts.decompose",
        {"concept_id": cid, "corrections": {"remove": ["C1"]}, "reason": "drop the mass limit"},
        actor="user:owner",
    )
    assert maj.status == "completed" and maj.result["output"]["change"] == "major"
    st2 = svc.require(cid).state
    assert st2["status"] == "structured" and st2["results"] is None
    assert st2["history"][-1]["superseded_results"]["results"] is True
    e.db.close()


@needs_scipy
def test_simulation_through_guardian(tmp_path: Path) -> None:
    e, _svc = concept_env(tmp_path)
    s = intake.draft(COOLER)
    s = proj.correct(
        s,
        {
            "add": {
                "parameters": [
                    {"name": "heat_capacity", "value": 2000.0, "unit": "J/K"},
                    {"name": "cooling_power", "value": 500.0, "unit": "W"},
                    {"name": "t_start", "value": 318.0, "unit": "K"},
                ],
                "models": [
                    {
                        "id": "M2",
                        "name": "box temperature",
                        "architecture": "A1",
                        "dynamics": {
                            "states": [{"name": "temperature", "initial": "t_start"}],
                            "equations": {"temperature": "-cooling_power / heat_capacity"},
                            "horizon": [0, 60],
                        },
                    }
                ],
                "constraints": [
                    {
                        "id": "C7",
                        "text": "box below 300 K",
                        "target": {
                            "quantity": "temperature",
                            "operator": "<=",
                            "value": 305,
                            "unit": "K",
                        },
                    }
                ],
            }
        },
    )
    cid = e.run("concepts.create", {"spec": s}, actor="user:owner").result["output"]["concept_id"]
    rec = e.run("concepts.evaluate", {"concept_id": cid}, actor="user:owner")
    assert rec.status == "completed", rec.error
    [r] = [x for x in rec.result["output"]["results"] if x["method"] == "simulation"]
    assert r["outcome"] == "simulated"
    child = e.svc.get_record(r["execution_id"])
    assert child is not None and child.tool_id == "science.simulate_ode"
    assert r["final_state"]["temperature"] == pytest.approx(318 - 15, rel=1e-3)
    assert r["target_checks"]["temperature"]["verdict"] == "meets"
    lv = rec.result["output"]["evaluation"]["architectures"]["A1"]["levels"]
    assert lv["numerical"]["status"] == "targets_met_in_model"
    assert lv["experimental"]["status"] == "not_demonstrated"  # convergence is not a device
    e.db.close()


def test_engineering_and_discovery_integration(tmp_path: Path) -> None:
    from tests.test_engineering import ENERGY

    e, svc = concept_env(tmp_path)
    s = intake.draft("A pump driven by an electric motor that moves water.")
    s = proj.correct(
        s,
        {
            "add": {
                "architectures": [
                    {
                        "id": "UA1",
                        "name": "motor-driven pump",
                        "components": {"R1": ["electric motor"]},
                        "engineering_problem": ENERGY,
                    }
                ]
            }
        },
    )
    cid = e.run("concepts.create", {"spec": s}, actor="user:owner").result["output"]["concept_id"]
    rec = e.run(
        "concepts.evaluate", {"concept_id": cid, "architectures": ["UA1"]}, actor="user:owner"
    )
    assert rec.status == "completed", rec.error
    [r] = rec.result["output"]["results"]
    assert r["method"] == "engineering_analysis" and r["outcome"] == "analysed"
    child = e.svc.get_record(r["execution_id"])
    assert child is not None and child.tool_id == "engineering.analyze"
    assert child.origin["parent_execution"] == rec.id
    lv = rec.result["output"]["evaluation"]["architectures"]["UA1"]["levels"]
    assert lv["engineering"]["status"].startswith("analysed")
    assert svc.require(cid).status == "engineering_assessment_complete"
    a = e.run("concepts.assess", {"concept_id": cid, "discovery": True}, actor="user:owner")
    assert a.status == "completed", a.error
    [link] = a.result["output"]["links"]["discovery"]
    assert link["status"] == "completed" and link["discovery_id"]
    dchild = e.svc.get_record(link["execution_id"])
    assert dchild is not None and dchild.tool_id == "discovery.start"
    assert dchild.origin["parent_execution"] == a.id
    assert e.svc.base.discovery.get(link["discovery_id"]) is not None
    e.db.close()


def test_research_evidence_import(tmp_path: Path) -> None:
    from tests.test_discovery import _seed_research

    e, svc = concept_env(tmp_path)
    rid, _run = _seed_research(e.db)
    cid = e.run("concepts.create", {"text": COOLER}, actor="user:owner").result["output"][
        "concept_id"
    ]
    rec = e.run("concepts.assess", {"concept_id": cid, "research_id": rid}, actor="user:owner")
    assert rec.status == "completed", rec.error
    st = svc.require(cid).state
    imported = [x for x in st["spec"]["evidence"] if x["origin"] == "research"]
    assert imported and all(x["source"]["ref"].startswith("research_evidence:") for x in imported)
    assert st["links"]["research"] == [rid]
    assert not any(g["kind"] == "no_literature" for g in st["assessment"]["gaps"])
    again = e.run("concepts.assess", {"concept_id": cid, "research_id": rid}, actor="user:owner")
    assert again.status == "completed"
    assert len(
        [x for x in svc.require(cid).state["spec"]["evidence"] if x["origin"] == "research"]
    ) == len(imported)  # no duplicates
    e.db.close()


def test_hazardous_concepts_get_no_architectures_or_plans(tmp_path: Path) -> None:
    e, _svc = concept_env(tmp_path)
    cid = e.run(
        "concepts.create", {"text": "A weapon that fires explosive rounds."}, actor="user:owner"
    ).result["output"]["concept_id"]
    for tid in ("concepts.generate_architectures", "concepts.evaluate"):
        r = e.run(tid, {"concept_id": cid}, actor="user:owner")
        assert r.status == "failed" and r.error["code"] == "hazardous_application"
    p = e.run("concepts.plan_prototype", {"concept_id": cid}, actor="user:owner")
    assert p.result["output"]["prototype"]["status"] == "refused"
    e.db.close()


def test_concepts_api(client: Any, auth: dict[str, str], ctx: Any) -> None:
    assert client.get("/api/v1/concepts/capabilities").status_code == 401
    caps = client.get("/api/v1/concepts/capabilities", headers=auth).json()
    assert len(caps["tools"]) == 11 and caps["report_sections"] == 18
    made = client.post("/api/v1/concepts/projects", json={"text": WAVE_AR}, headers=auth)
    assert made.status_code == 201, made.text
    out = made.json()
    assert out["execution"]["status"] == "completed", out
    cid = out["output"]["concept_id"]
    got = client.get(f"/api/v1/concepts/projects/{cid}", headers=auth).json()
    assert got["overview"]["language"] == "ar" and got["state"]["spec"]["constraints"]
    for path, body in (("assess", {}), ("evaluate", {}), ("prototype", {})):
        r = client.post(f"/api/v1/concepts/projects/{cid}/{path}", json=body, headers=auth)
        assert r.status_code == 200 and r.json()["execution"]["status"] == "completed", r.text
    arch_r = client.post(f"/api/v1/concepts/projects/{cid}/architectures", headers=auth).json()
    assert arch_r["output"]["architectures"]
    dec = client.post(
        f"/api/v1/concepts/projects/{cid}/decompose",
        json={"corrections": {"remove": ["C1"]}, "reason": "no mass limit"},
        headers=auth,
    ).json()
    assert dec["output"]["change"] == "major"  # the owner may make major changes
    status = client.post(
        f"/api/v1/concepts/projects/{cid}/status",
        json={"status": "rejected", "reason": "not pursued"},
        headers=auth,
    ).json()
    assert status["execution"]["status"] == "completed"
    blocked = client.post(f"/api/v1/concepts/projects/{cid}/assess", json={}, headers=auth)
    assert blocked.json()["execution"]["error"]["code"] == "invalid_state"
    md = client.get(f"/api/v1/concepts/projects/{cid}/report", headers=auth)
    assert md.status_code == 200 and "## 18." in md.text
    tr = client.get(f"/api/v1/concepts/projects/{cid}/transitions", headers=auth).json()
    assert tr["items"][-1]["to"] == "rejected"
    assert client.get("/api/v1/concepts/projects", headers=auth).json()["items"]
    assert client.get("/api/v1/concepts/projects/zz", headers=auth).status_code == 404
    gone = client.delete(f"/api/v1/concepts/projects/{cid}", headers=auth)
    assert gone.status_code == 204
    assert client.get(f"/api/v1/concepts/projects/{cid}", headers=auth).status_code == 404


def test_agent_proposes_a_concept_investigation(tmp_path: Path) -> None:
    rig = make_rig(tmp_path / "core.db", tools=planning_tools())
    e, _svc = concept_env(tmp_path, db=rig.db)
    co = rig.core.coordinator
    co.tools = e.svc
    defn = rig.core.agents.get("engineering").definition  # type: ignore[union-attr]
    assert "concepts.create" in defn.tools and "concepts.update_status" not in defn.tools
    assert intake.is_concept_request("I want to invent a device that cools a tent.")
    assert intake.is_concept_request("فكرة جهاز يولد الكهرباء من الأمواج")
    assert not intake.is_concept_request("What is the boiling point of water?")
    run = asyncio.run(
        co.run(
            "Design a device that cools a tent with at least 300 W; evaluate the engineering "
            "requirements and constraints."
        )
    )
    view = co.get(run.id)
    proposed = {x["detail"]["tool_id"] for x in view["events"] if x["kind"] == "tool_proposed"}
    assert "concepts.create" in proposed
    computed = [
        f for r in view["results"] for f in r["body"]["findings"] if f["epistemic"] == "computed"
    ]
    assert any("not_a_demonstration" in f["statement"] for f in computed)
    rig.db.close()


def test_migration_down_removes_the_tables(tmp_path: Path) -> None:
    import sqlite3

    from vector.persistence.migrator import Migrator

    assert "CREATE TABLE concept_project" in (MIGRATIONS / "0015_concepts.up.sql").read_text()
    conn = sqlite3.connect(tmp_path / "m.db", isolation_level=None)
    m = Migrator(conn)
    m.migrate()

    def tables() -> set[str]:
        return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}

    assert {"concept_project", "concept_transition"} <= tables()
    m.migrate(14)
    assert not {"concept_project", "concept_transition"} & tables()
    assert "discovery_project" in tables()
    m.migrate()
    assert "concept_project" in tables()
    conn.close()


def test_base_install_runs_the_library_without_optional_packages(tmp_path: Path) -> None:
    script = textwrap.dedent(
        """
        import importlib.abc, json, sys
        class Block(importlib.abc.MetaPathFinder):
            def find_spec(self, name, path=None, target=None):
                if name.split(".")[0] in {"sympy", "mpmath", "numpy", "scipy", "pint"}:
                    raise ImportError("blocked: " + name)
        sys.meta_path.insert(0, Block())
        from vector.concepts import intake, assess, architectures, investigate, project, report
        s = intake.draft(sys.argv[1])
        st = project.new(s, actor="u", at="t")
        st["assessment"] = assess.assess(s)
        st["architectures"] = architectures.generate(s)
        st["plan"] = investigate.plan(s, st["architectures"], set(), st["assessment"])
        assert not any(x["executable"] for x in st["plan"])
        md = report.markdown(st)
        assert md.count("\\n## ") == 18
        print("ok", st["assessment"]["classification"]["classification"])
        """
    )
    out = subprocess.run(  # noqa: S603
        [sys.executable, "-c", script, COOLER],
        capture_output=True,
        text=True,
        timeout=120,
        cwd=tmp_path,
    )
    assert out.returncode == 0, out.stderr[-2000:]
    assert out.stdout.startswith("ok plausible_extension")


def test_json_roundtrip_of_state() -> None:
    s = cooler_spec()
    st = proj.new(s, actor="u", at="t")
    st["assessment"] = asm.assess(s)
    st["architectures"] = arch.generate(s)
    assert json.loads(json.dumps(st, ensure_ascii=False)) == st


def test_a_concept_investigation_is_remembered_in_project_memory_by_the_owner(
    client: Any, auth: dict[str, str], ctx: Any
) -> None:
    from tests.test_research import add_project

    add_project(ctx.db, "P1")
    cid = client.post("/api/v1/concepts/projects", json={"text": WAVE_AR}, headers=auth).json()[
        "output"
    ]["concept_id"]
    made = client.post(
        f"/api/v1/concepts/projects/{cid}/memory", json={"project_id": "P1"}, headers=auth
    )
    assert made.status_code == 201, made.text
    out = made.json()
    assert out["created"] and out["concept_id"] == cid
    mem = client.get(f"/api/v1/memory/{out['created'][0]}", headers=auth).json()["memory"]
    assert mem["epistemic"] == "system_record" and mem["project_id"] == "P1"
    assert cid in mem["content"] and "feasibility not established" in mem["content"]
    assert mem["provenance"]["references"]["concept"] == cid
    again = client.post(
        f"/api/v1/concepts/projects/{cid}/memory", json={"project_id": "P1"}, headers=auth
    )
    assert again.status_code == 201 and not again.json()["created"]
    assert (
        client.post(f"/api/v1/concepts/projects/{cid}/memory", json={"project_id": "P1"})
    ).status_code == 401
    assert (
        client.post(
            f"/api/v1/concepts/projects/{cid}/memory", json={"project_id": "nope"}, headers=auth
        )
    ).status_code == 404
    assert (
        client.post(
            "/api/v1/concepts/projects/nope/memory", json={"project_id": "P1"}, headers=auth
        )
    ).status_code == 404
    acts = [e.action for e in ctx.guardian.audit.recent(100)]
    assert acts.count("concepts.memory_reference") == 2
