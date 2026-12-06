"""Concept Intelligence Enhancement (Day 19.1). Offline and deterministic.

Synthetic, harmless concepts only (a compact environmental monitoring device, a portable
cooler, a perpetual-motion claim). Model assistance runs through the real Model Router with
scripted mock providers; research runs through the real research engine against a local
fixture server (synthetic pages labelled as fixtures; no external network). Every calculation
and simulation is a nested, Guardian-checked tool call.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import subprocess
import sys
import textwrap
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest
from pydantic import Field

from tests.test_concepts19 import concept_env
from tests.test_core import Script, Scripted, cloud_model, make_rig
from tests.test_research import make as research_rig
from tests.test_tools import make_env
from vector.concepts import architectures as arch
from vector.concepts import assess as asm
from vector.concepts import dimensions as dims
from vector.concepts import evaluate as ev_mod
from vector.concepts import evidence as ev_tiers
from vector.concepts import intake, modelassist
from vector.concepts import project as proj
from vector.concepts import report as rep
from vector.concepts import research as c_research
from vector.providers import ErrorKind
from vector.tools import ConceptService, ToolError
from vector.tools.base import Args, Out, Tool, ToolContext, define
from vector.tools.models import Limits

OWNER = "user:owner"
AGENT = "agent:engineering"
MONITOR = (
    "A compact environmental monitoring device that measures air temperature and humidity "
    "outdoors and transmits data by radio. It must weigh no more than 300 g and operate for 12 "
    "months without battery replacement."
)
PERPETUAL = "A machine that produces more energy than it consumes to power a house forever."
FIXTURE = "SYNTHETIC TEST FIXTURE (not research data)."

GOOD_INTERPRETATION = {
    "schema": "concept.model.v1",
    "task": "interpretation",
    "functions": [
        {
            "text": "measure air temperature and humidity",
            "quote": "measures air temperature and humidity outdoors",
        },
        {"text": "run forever", "quote": "runs forever"},
    ],
    "requirements": [
        {
            "text": "Transmit the measurements by radio",
            "kind": "interface",
            "quote": "transmits data by radio",
        },
        {
            "text": "Transmit every 15 minutes",
            "kind": "performance",
            "quote": "transmits data by radio",
            "target": {"quantity": "interval", "operator": "<=", "value": 15, "unit": "min"},
        },
    ],
    "domains": ["communication", "astrology"],
    "missing_parameters": [
        {"name": "sensor_power", "why": "average sensor consumption is not given"},
        {"name": "tx_energy", "why": "about 50 mJ per message"},
    ],
    "assumptions": [
        {"text": "The device sees some daylight", "basis": "'outdoors' is stated"},
        {"text": "This is a novel design", "basis": "nothing like it exists"},
    ],
    "ambiguities": [{"text": "How often must data be transmitted?"}],
}
GOOD_ARCHS = {
    "schema": "concept.model.v1",
    "task": "architectures",
    "architectures": [
        {
            "name": "Thermal-gradient harvesting node",
            "description": "Harvest the soil-air temperature difference and buffer in storage",
            "rationale": "outdoor installations often have a ground-air gradient (unquantified)",
            "subsystems": [
                {
                    "name": "energy",
                    "components": [
                        {"name": "Thermoelectric generator", "function": "harvest_energy"},
                        {"name": "supercapacitor", "function": "store_energy"},
                    ],
                },
                {
                    "name": "sensing",
                    "components": [
                        {"name": "temperature sensor", "function": "sense"},
                        {
                            "name": "self-calibrating quantum hygrometer",
                            "function": "sense",
                            "principle": "hypothetical",
                        },
                        {"name": "low-power wide-area radio", "function": "communicate"},
                    ],
                },
            ],
            "principles": ["Seebeck effect"],
            "assumptions": ["a usable ground-air temperature difference exists"],
        },
        {
            "name": "Over-unity node",
            "description": "It does not violate energy conservation and is proven to work",
            "rationale": "breakthrough design",
            "subsystems": [{"name": "x", "components": [{"name": "magic box"}]}],
        },
    ],
}


def monitor_spec() -> dict[str, Any]:
    return intake.draft(MONITOR)


# ---- Part 4: dimensional consistency -----------------------------------------------------------


def energy_model_spec() -> dict[str, Any]:
    s = monitor_spec()
    return proj.correct(
        s,
        {
            "add": {
                "parameters": [
                    {"name": "avg_power", "value": 0.002, "unit": "W"},
                    {"name": "run_time", "value": 12, "unit": "month"},
                    {"name": "duty", "value": 0.01, "unit": "1"},
                    {"name": "k_loss"},  # no unit: unknown dimension, never guessed
                ],
                "models": [
                    {
                        "id": "M1",
                        "name": "energy budget",
                        "definitions": [
                            {
                                "name": "energy_needed",
                                "expression": "avg_power * run_time",
                                "unit": "Wh",
                            },
                            {"name": "wrong_sum", "expression": "avg_power + run_time"},
                            {
                                "name": "with_unknown",
                                "expression": "avg_power * k_loss",
                                "unit": "W",
                            },
                            {"name": "implicit", "expression": "2run_time"},
                            {"name": "bad_exp", "expression": "exp(avg_power)"},
                            {"name": "inferred_only", "expression": "duty * avg_power"},
                        ],
                    }
                ],
                "constraints": [
                    {
                        "id": "C9",
                        "text": "energy limit",
                        "target": {
                            "quantity": "energy_needed",
                            "operator": "<=",
                            "value": 20,
                            "unit": "Wh",
                        },
                    },
                    {
                        "id": "C10",
                        "text": "a mistaken limit",
                        "target": {
                            "quantity": "avg_power",
                            "operator": "<=",
                            "value": 1,
                            "unit": "kg",
                        },
                    },
                ],
            }
        },
    )


def test_dimensional_checks_and_statuses() -> None:
    r = dims.check(energy_model_spec())
    by = {e["name"]: e for e in r["equations"]}
    assert by["energy_needed"]["status"] == "consistent"
    assert by["wrong_sum"]["status"] == "inconsistent" and "power" in by["wrong_sum"]["reason"]
    assert by["with_unknown"]["status"] == "partially_checked"
    assert "k_loss" in by["with_unknown"]["unknown"]
    assert by["implicit"]["status"] == "not_checkable"
    assert by["bad_exp"]["status"] == "inconsistent"
    assert by["inferred_only"]["status"] == "no_reference"
    t = {x["id"]: x for x in r["targets"]}
    assert t["C9"]["status"] == "consistent" and t["C10"]["status"] == "inconsistent"
    # unknown dimensions stay unknown and partial checks are never called full verification
    assert "k_loss" in r["unknown_dimensions"]
    kl = next(v for v in r["variables"] if v["name"] == "k_loss")
    assert kl["dims"] == "unknown" and kl["unit"] is None
    assert r["coverage"] == "partial" and "not a full verification" in r["statement"]


def test_dimensions_full_coverage_dynamics_and_safety() -> None:
    s = monitor_spec()
    s = proj.correct(
        s,
        {
            "add": {
                "parameters": [
                    {"name": "harvest", "value": 0.003, "unit": "W"},
                    {"name": "load", "value": 0.002, "unit": "W"},
                    {"name": "e0", "value": 100, "unit": "J"},
                    {"name": "tau", "value": 10, "unit": "s"},
                ],
                "models": [
                    {
                        "id": "M1",
                        "name": "storage",
                        "dynamics": {
                            "states": [{"name": "stored", "initial": "e0", "unit": "J"}],
                            "equations": {"stored": "harvest - load"},
                            "horizon": [0, 100],
                            "time_unit": "s",
                        },
                    },
                    {
                        "id": "M2",
                        "name": "decay",
                        "dynamics": {
                            "states": [{"name": "level", "initial": "e0", "unit": "J"}],
                            "equations": {"level": "-(level - 5) / tau"},
                            "horizon": [0, 100],
                        },
                    },
                ],
            }
        },
    )
    r = dims.check(s)
    by = {e["name"]: e for e in r["equations"]}
    assert by["dstored/dt"]["status"] == "consistent"
    # no time unit declared: not compared, and the literal 5 has an implied unit
    assert by["dlevel/dt"]["status"] in ("no_reference", "partially_checked")
    assert r["coverage"] == "partial"
    only = proj.correct(s, {"remove": ["M2"]})
    assert dims.check(only)["coverage"] == "full"
    # the checker only walks a parsed tree: code is never evaluated
    for evil in ("__import__('os').system('x')", "open('f')", "lambda: 1", "a.b"):
        assert dims.infer(evil, {"a": dims.DIMLESS})["status"] == "not_checkable"
    assert dims.infer("sqrt(a^2)", {"a": (1, 0, 0, 0, 0, 0, 0)})["dims"] == (1, 0, 0, 0, 0, 0, 0)
    assert dims.infer("a^0.5", {"a": (1, 0, 0, 0, 0, 0, 0)})["status"] == "inconsistent"


# ---- Part 2: structured engineering architectures ---------------------------------------------


def test_structured_architectures_for_the_challenge_concept() -> None:
    s = monitor_spec()
    archs = arch.generate(s)
    assert len(archs) >= 3 and all(a["selected"] is False for a in archs)
    a1 = archs[0]
    st = a1["structure"]
    assert st["schema_version"] == "concept.architecture.v1"
    names = [c["name"] for c in st["components"]]
    # one class per named need: both sensors, a radio, a controller, storage
    for n in ("temperature sensor", "humidity sensor", "microcontroller", "battery"):
        assert n in names, names
    assert {x["id"] for x in st["subsystems"]} >= {"energy", "information_and_control", "structure"}
    for c in st["components"]:
        assert c["status"] in (
            "established",
            "emerging",
            "research",
            "hypothetical",
            "to_be_selected",
        )
        assert c["established"] == (c["status"] == "established")
        for p in c["parameters"]:  # nothing is filled in
            assert p["value"] is None and p["status"] == "unknown"
    mcu = next(c for c in st["components"] if c["name"] == "microcontroller")
    assert "engineering convention" in mcu["basis"]
    kinds = {i["kind"] for i in st["interfaces"]}
    assert kinds == {"energy", "information"}
    assert all(i["status"] == "specification unknown" for i in st["interfaces"])
    assert st["flows"]["information"] and st["flows"]["energy"]
    assert any(b["direction"] == "out" and "radio" in b["what"] for b in st["boundary_flows"])
    mass = [c for c in st["engineering_constraints"] if c["dimension"] == "mass"]
    assert mass and mass[0]["binds"][0] == "structure"
    assert st["failure_modes"] and st["unresolved_questions"]
    # competing energy topologies, the harvesting one tied to what the idea says
    topo = {a["energy_topology"] for a in archs}
    assert {"stored energy only", "harvesting with storage buffer"} <= topo
    h = next(a for a in archs if a["energy_topology"] == "harvesting with storage buffer")
    assert "outdoor" in h["description"] and "not stated" in h["description"]
    assert any("ambient or primary energy" in q for q in h["structure"]["unresolved_questions"])
    # the comparison declares no winner
    assert all("winner" not in json.dumps(r) for r in arch.compare(s, archs))


def test_material_flows_and_hypothetical_user_components() -> None:
    s = intake.draft("A desalination unit that purifies seawater using membrane filtration.")
    s = proj.correct(
        s,
        {
            "add": {
                "architectures": [
                    {
                        "id": "UA1",
                        "name": "user",
                        "components": {
                            "R1": ["membrane filtration", "graphene sieve of unknown design"]
                        },
                    }
                ]
            }
        },
    )
    archs = arch.generate(s)
    u = next(a for a in archs if a["id"] == "UA1")
    st = u["structure"]
    assert st["flows"]["material"]
    hyp = [c for c in st["components"] if c["status"] == "hypothetical"]
    assert [c["name"] for c in hyp] == ["graphene sieve of unknown design"]
    assert st["hypothetical_components"] == [hyp[0]["id"]]


# ---- Part 5: evidence tiers ---------------------------------------------------------------------


def test_evidence_tiers_and_conservative_verdicts() -> None:
    s = monitor_spec()
    archs = arch.generate(s)
    a = archs[0]
    p = ev_tiers.profile(s, a, asm.assess(s))
    assert p["verdict"] == "insufficient_evidence"
    tiers = {i["name"]: i for i in p["items"] if i["kind"] == "component"}
    assert tiers["battery"]["tier"] == "demonstrated_technology"
    assert tiers["battery"]["evidence_status"] == "catalogue_only"
    assert tiers["structure and enclosure"]["evidence_status"] == "convention"
    assert any(i["tier"] == "unsupported_assumption" for i in p["items"])
    # cite every working component: support for the classes, still not a demonstration
    working = [
        i["name"]
        for i in p["items"]
        if i["kind"] == "component" and i["evidence_status"] == "catalogue_only"
    ]
    cited = proj.correct(
        s,
        {
            "add": {
                "evidence": [
                    {
                        "id": f"E{n}",
                        "statement": f"{w} class demonstrated (synthetic)",
                        "kind": "demonstrated_technology",
                        "technology": w,
                        "source": {"kind": "research", "ref": f"fixture:{n}"},
                    }
                    for n, w in enumerate(working, 1)
                ]
            }
        },
    )
    p2 = ev_tiers.profile(cited, a)
    assert p2["verdict"] == "supported_by_cited_evidence"
    assert "not a demonstration" in p2["reasoning"]
    impl = proj.correct(
        s,
        {
            "add": {
                "evidence": [
                    {
                        "id": "E1",
                        "statement": "an existing node (synthetic)",
                        "kind": "existing_implementation",
                        "technology": "battery",
                        "source": {"kind": "research", "ref": "fixture:x"},
                    },
                    {
                        "id": "E2",
                        "statement": "radio failed (synthetic)",
                        "kind": "contradicting",
                        "technology": "radio link",
                        "source": {"kind": "user"},
                    },
                ]
            }
        },
    )
    p3 = ev_tiers.profile(impl, a)
    t3 = {i["name"]: i for i in p3["items"] if i["kind"] == "component"}
    assert t3["battery"]["tier"] == "existing_implementation"
    assert p3["verdict"] == "contested"
    # research-stage class, hypothetical component, conflict
    hyd = intake.draft("A soft robot that moves using hydrogel actuators.")
    assert any(
        i["tier"] == "theoretical_extension"
        for x in arch.generate(hyd)
        for i in ev_tiers.profile(hyd, x)["items"]
    )
    perp = intake.draft(PERPETUAL)
    # reframes drop the conflicting claim; a candidate that keeps it inherits the conflict
    assert all(x["origin"] == "reframe" for x in arch.generate(perp))
    pa = {**arch.generate(perp)[0], "conflicts": ["P1"]}
    assert ev_tiers.profile(perp, pa)["verdict"] == "conflicts_with_established_principles"
    # the evaluation keeps five levels and never reads missing evidence as feasibility
    out = ev_mod.evaluate(s, archs, [], asm.assess(s))
    for e in out["architectures"].values():
        assert set(e["levels"]) == {
            "conceptual",
            "mathematical",
            "numerical",
            "engineering",
            "experimental",
        }
        assert e["summary"]["overall"] == "insufficient_evidence"
        assert e["levels"]["experimental"]["status"] == "not_demonstrated"
        assert e["levels"]["engineering"]["evidence_verdict"] == "insufficient_evidence"


# ---- Part 1: model output validation (library) ---------------------------------------------------


def test_model_interpretation_validation_rules() -> None:
    s = monitor_spec()
    r = modelassist.parse("interpretation", json.dumps(GOOD_INTERPRETATION), s)
    acc = r["accepted"]
    assert [f["text"] for f in acc["functions"]] == ["measure air temperature and humidity"]
    assert [x["text"] for x in acc["requirements"]] == ["Transmit the measurements by radio"]
    assert acc["domains"] == ["communication"]
    assert [m["name"] for m in acc["missing_parameters"]] == ["sensor_power"]
    reasons = {x["text"]: " ".join(x["reasons"]) for x in r["rejected"]}
    assert "not grounded" in reasons["run forever"]
    assert "unsupported numerical claim" in reasons["Transmit every 15 minutes"]
    assert "unknown domain" in reasons["astrology"]
    assert "unsupported numerical claim" in reasons["tx_energy"]
    assert "novel" in reasons["This is a novel design"]
    add = modelassist.merge(s, acc, {"decision_id": "dec-1", "provider": "p", "model": "m"})
    s2 = proj.correct(s, {"add": add})
    new = [
        x
        for g in ("functions", "requirements", "assumptions", "unknowns")
        for x in s2[g]
        if x["id"].startswith("M")
    ]
    assert new and all(x["origin"] == "inferred" and x["confirmed"] is False for x in new)
    assert all(x["source"]["kind"] == "model" and x["source"]["ref"] == "dec-1" for x in new)
    sp = next(p for p in s2["parameters"] if p["name"] == "sensor_power")
    assert sp["value"] is None and sp["unit"] is None and sp["kind"] == "unknown"
    # user statements stay user statements
    assert all(x["origin"] == "user" for x in s2["requirements"] if not x["id"].startswith("M"))


def test_model_schema_violations_and_override_attempts() -> None:
    s = monitor_spec()
    for bad, needle in (
        ("no json here", "no JSON object"),
        (json.dumps({**GOOD_INTERPRETATION, "schema": "concept.model.v0"}), "schema"),
        (json.dumps({**GOOD_INTERPRETATION, "verdict": "feasible"}), "Extra inputs"),
        (json.dumps({**GOOD_INTERPRETATION, "task": "architectures"}), "interpretation"),
        (
            json.dumps(
                {
                    "schema": "concept.model.v1",
                    "task": "interpretation",
                    "missing_parameters": [{"name": "x", "why": "y", "value": 3}],
                }
            ),
            "Extra inputs",
        ),
        (
            json.dumps(
                {
                    "schema": "concept.model.v1",
                    "task": "interpretation",
                    "functions": [{"text": "it is proven to work", "quote": "measures"}],
                }
            ),
            "nothing usable",
        ),
    ):
        with pytest.raises(modelassist.ModelOutputError) as exc:
            modelassist.parse("interpretation", bad, s)
        assert needle in " ".join(exc.value.errors), (needle, exc.value.errors)
    perp = intake.draft(PERPETUAL)
    r = modelassist.parse("architectures", json.dumps(GOOD_ARCHS), perp)
    assert [a["name"] for a in r["accepted"]] == ["Thermal-gradient harvesting node"]
    why = " ".join(r["rejected"][0]["reasons"])
    assert "override" in why and "proven" in why
    comps = {c["name"]: c for c in r["accepted"][0]["components"]}
    assert comps["thermoelectric generator"]["catalogue"] is True  # mapped to the catalogue
    assert comps["self-calibrating quantum hygrometer"]["catalogue"] is False
    # a model proposal never removes the rule-based conflict
    base = arch.generate(perp)
    added = arch.from_model(perp, r["accepted"], base, {"decision_id": "d"})
    assert added[0]["origin"] == "model" and added[0]["conflicts"] == ["P1"]
    st = added[0]["structure"]
    hyp = [c for c in st["components"] if c["status"] == "hypothetical"]
    assert [c["name"] for c in hyp] == ["self-calibrating quantum hygrometer"]
    assert ev_tiers.profile(perp, added[0])["verdict"] == "conflicts_with_established_principles"


# ---- Part 1: model assistance through the Model Router (mock providers) -------------------------


def model_concepts(
    tmp: Path, *scripts: Script, providers: list[Scripted] | None = None, catalog: Any = None
) -> tuple[Any, Any, ConceptService, list[Scripted]]:
    provs = providers if providers is not None else [Scripted("local", *scripts)]
    rig = make_rig(tmp / "core.db", provs, catalog)
    e, svc = concept_env(tmp, db=rig.db)
    svc.router = rig.core.router
    return rig, e, svc, provs


def test_model_assisted_create_through_the_router(tmp_path: Path) -> None:
    rig, e, svc, (prov,) = model_concepts(
        tmp_path, Script(deltas=[json.dumps(GOOD_INTERPRETATION)])
    )
    rec = e.run("concepts.create", {"text": MONITOR, "mode": "auto"})
    assert rec.status == "completed", rec.error
    out = rec.result["output"]
    ma = out["model_assist"]
    assert ma["status"] == "completed" and ma["provider"] == "local" and ma["decision_ids"]
    assert ma["accepted"] >= 4 and ma["rejected"] == 5
    assert "accepted" in out["text"]
    spec = out["spec"]
    model_items = [x for x in spec["requirements"] + spec["functions"] if x["id"].startswith("M")]
    assert model_items and all(x["source"]["ref"] == ma["decision_ids"][-1] for x in model_items)
    row = svc.require(out["concept_id"])
    assert row.state["model_runs"][0]["status"] == "completed"
    assert "communication" in spec["domains"]
    # the provider saw the system prompt that forbids invented numbers and certainty
    assert prov.calls and "never add numbers" in (prov.calls[0].system or "").lower()
    # explicit vs inferred: the model never produces user statements
    evi = out["explicit_vs_inferred"]
    assert all(not str(x.get("id", "")).startswith("M") for x in evi.get("explicit", []))
    rig.db.close()


def test_invalid_output_is_repaired_once_then_falls_back(tmp_path: Path) -> None:
    rig, e, svc, (prov,) = model_concepts(
        tmp_path, Script(deltas=["not json"]), Script(deltas=[json.dumps(GOOD_INTERPRETATION)])
    )
    rec = e.run("concepts.create", {"text": MONITOR, "mode": "model"})
    ma = rec.result["output"]["model_assist"]
    assert ma["status"] == "completed" and ma["attempts"] == 2 and len(prov.calls) == 2
    rig.db.close()
    rig, e, svc, _ = model_concepts(tmp_path / "b", Script(deltas=["still {not json"]))
    rule = intake.draft(MONITOR)
    rec = e.run("concepts.create", {"text": MONITOR, "mode": "auto"})
    out = rec.result["output"]
    assert out["model_assist"]["status"] == "invalid_output"
    assert "rule-based result kept" in out["text"]
    # deterministic fallback: exactly the rule-based draft
    assert [r["text"] for r in out["spec"]["requirements"]] == [
        r["text"] for r in rule["requirements"]
    ]
    assert svc.require(out["concept_id"]).state["model_runs"][0]["fallback"]
    rig.db.close()


def test_unavailable_refused_and_private_model_paths(tmp_path: Path) -> None:
    rig, e, svc, _ = model_concepts(tmp_path, Script(error_before=ErrorKind.FORBIDDEN))
    out = e.run("concepts.create", {"text": MONITOR, "mode": "auto"}).result["output"]
    assert out["model_assist"]["status"] == "refused"
    rig.db.close()
    (tmp_path / "plain").mkdir()
    e2, _plain = concept_env(tmp_path / "plain")
    out = e2.run("concepts.create", {"text": MONITOR, "mode": "auto"}).result["output"]
    assert out["model_assist"]["status"] == "unavailable"
    assert "no model router" in out["model_assist"]["reason"]
    assert out["spec"]["requirements"]  # rules still work
    rules = e2.run("concepts.create", {"text": MONITOR}).result["output"]
    assert rules["model_assist"] == {"status": "not_requested"}
    e2.db.close()
    cloud = Scripted("cloud", Script(deltas=[json.dumps(GOOD_INTERPRETATION)]))
    rig, e, svc, _ = model_concepts(
        tmp_path / "c", providers=[cloud], catalog=[cloud_model(math_science=2)]
    )
    res, meta = asyncio.run(
        svc._model_json("interpretation", "x", lambda raw: raw, privacy="confidential", actor=OWNER)
    )
    assert res is None and meta["status"] == "unavailable" and cloud.calls == []
    rig.db.close()


def test_oversized_model_answer_is_bounded(tmp_path: Path) -> None:
    huge = ["{" + "x" * 1000] * 60
    rig, e, _svc, _ = model_concepts(tmp_path, Script(deltas=huge))
    out = e.run("concepts.create", {"text": MONITOR, "mode": "auto"}).result["output"]
    assert out["model_assist"]["status"] == "invalid_output"
    rig.db.close()


def test_assist_tool_proposals_apply_and_architectures(tmp_path: Path) -> None:
    rig, e, svc, _ = model_concepts(
        tmp_path,
        Script(deltas=[json.dumps(GOOD_INTERPRETATION)]),
        Script(deltas=[json.dumps(GOOD_ARCHS)]),
    )
    cid = e.run("concepts.create", {"text": MONITOR}).result["output"]["concept_id"]
    rec = e.run("concepts.assist", {"concept_id": cid, "tasks": ["interpretation"]})
    assert rec.status == "completed", rec.error
    out = rec.result["output"]
    assert out["model_assist"]["interpretation"]["status"] == "completed"
    assert out["spec_version"] == 1  # proposals only: the specification is unchanged
    st = svc.require(cid).state
    assert st["model_proposals"]["interpretation"]["applied"] is False
    # applying needs the user
    denied = e.run("concepts.assist", {"concept_id": cid, "action": "apply"})
    assert denied.status == "failed" and denied.error["code"] == "user_decision_required"
    ok = e.run("concepts.assist", {"concept_id": cid, "action": "apply"}, actor=OWNER)
    assert ok.status == "completed" and ok.result["output"]["change"] == "major"
    s = svc.require(cid).state["spec"]
    assert any(r["id"].startswith("MR") and r["confirmed"] is False for r in s["requirements"])
    again = e.run("concepts.assist", {"concept_id": cid, "action": "apply"}, actor=OWNER)
    assert again.status == "failed" and again.error["code"] == "not_found"
    # model architectures join the candidates (agent allowed), and survive regeneration
    r2 = e.run("concepts.assist", {"concept_id": cid, "tasks": ["architectures"]})
    assert r2.status == "completed", r2.error
    added = r2.result["output"]["model_assist"]["architectures"]["architectures_added"]
    assert len(added) == 1
    archs = svc.require(cid).state["architectures"]
    m = next(a for a in archs if a["id"] == added[0])
    assert m["origin"] == "model" and m["provenance"]["decision_id"] and m["selected"] is False
    assert "model-proposed: unverified" in m["assumptions"]
    regen = e.run("concepts.generate_architectures", {"concept_id": cid})
    assert any(a["origin"] == "model" for a in regen.result["output"]["architectures"])
    md = svc.report(cid)["markdown"]
    assert "model-proposed, unverified" in md and "Model assistance (architectures)" in md
    rig.db.close()


# ---- Part 7: nesting limits ---------------------------------------------------------------------


class NestArgs(Args):
    chain: list[str] = Field(default_factory=list)


class NestOut(Out):
    ok: bool
    child: dict[str, Any] | None = None


def nest_tool(tid: str) -> Tool:
    """A test tool that calls the next tool of ``chain`` as a nested call."""

    async def handler(a: NestArgs, ctx: ToolContext) -> NestOut:
        if not a.chain:
            return NestOut(ok=True)
        svc = ctx.concepts  # the test puts the ToolService here
        try:
            rec = await svc.submit(
                a.chain[0], {"chain": a.chain[1:]}, actor=ctx.actor, within=ctx.execution_id
            )
        except ToolError as exc:
            return NestOut(ok=False, child={"status": "refused", "error": {"code": exc.code}})
        out = (rec.result or {}).get("output", {})
        return NestOut(
            ok=rec.status == "completed" and out.get("ok") is True,
            child={"status": rec.status, "error": rec.error or out.get("child")},
        )

    d = define(
        id=tid,
        name=tid,
        description="nesting test tool",
        category="concepts",
        input_model=NestArgs,
        output_model=NestOut,
        capabilities=("concepts.analysis",),
        risk=0,
        side_effect="none",
        status="implemented",
        timeout_s=20.0,
        limits=Limits(max_input_bytes=10_000, max_output_bytes=100_000),
        idempotent=False,
        documentation="test",
    )
    return Tool(
        d,
        NestArgs,
        NestOut,
        handler,
        lambda a, c: [("concepts.analysis", tid)],
        lambda a, o: ("tool", tid, None, []),
        lambda c: ("available", []),
    )


def test_nested_calls_are_bounded_and_never_recursive(tmp_path: Path) -> None:
    ids = [f"test.nest_{c}" for c in "abcdef"]
    e = make_env(tmp_path, extra=[nest_tool(t) for t in ids])
    e.svc.base = ToolContext(workspace=e.svc.base.workspace, concepts=e.svc)
    # a bounded chain within the limit completes
    ok = e.run(ids[0], {"chain": ids[1:3]})
    assert ok.status == "completed" and ok.result["output"]["ok"] is True
    # a tool reached again through another tool is refused
    rec = e.run(ids[0], {"chain": [ids[1], ids[0]]})
    assert "recursive_call" in json.dumps(rec.model_dump(mode="json"))
    assert rec.status == "failed" or rec.result["output"]["ok"] is False
    # a chain deeper than MAX_NESTING_DEPTH is stopped
    deep = e.run(ids[0], {"chain": ids[1:]})
    text = json.dumps(deep.model_dump(mode="json"))
    assert "nesting_limit" in text and "recursive_call" not in text
    e.db.close()


def test_research_start_limits_and_permissions(tmp_path: Path) -> None:
    e, svc = concept_env(tmp_path)
    cid = e.run("concepts.create", {"text": MONITOR}).result["output"]["concept_id"]
    e.run("concepts.generate_architectures", {"concept_id": cid})
    plan = e.run("concepts.research", {"concept_id": cid, "action": "plan"})
    assert plan.status == "completed", plan.error
    tasks = plan.result["output"]["research_tasks"]
    assert {t["category"] for t in tasks} >= {
        "existing_technologies",
        "similar_systems",
        "known_limitations",
    }
    assert all(t["status"] == "proposed" and "not evidence" in t["novelty_note"] for t in tasks)
    ids = [t["id"] for t in tasks]
    agent = e.run("concepts.research", {"concept_id": cid, "action": "start", "tasks": ids[:1]})
    assert agent.status == "failed" and agent.error["code"] == "user_decision_required"
    nores = e.run(
        "concepts.research", {"concept_id": cid, "action": "start", "tasks": ids[:1]}, actor=OWNER
    )
    assert nores.status == "failed" and nores.error["code"] == "unavailable"
    svc.research = object()
    many = e.run(
        "concepts.research", {"concept_id": cid, "action": "start", "tasks": ids[:4]}, actor=OWNER
    )
    assert many.status == "failed" and many.error["code"] == "limit_exceeded"
    svc.research_enabled = False
    off = e.run(
        "concepts.research", {"concept_id": cid, "action": "start", "tasks": ids[:1]}, actor=OWNER
    )
    assert off.status == "failed" and off.error["code"] == "research_disabled"
    e.db.close()


# ---- Part 3: research integration (real research engine, local fixture server) ------------------

PAGE = (
    f"{FIXTURE} In a twelve-month field deployment, outdoor environmental monitoring nodes "
    "with a temperature sensor and a humidity sensor transmitted data by low-power radio from "
    "a primary battery. A limitation is that only five nodes were deployed at one site."
)


class FixtureHandler(BaseHTTPRequestHandler):
    def log_message(self, *a: Any) -> None:
        pass

    def _send(self, body: bytes, ctype: str, code: int = 200) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        u = urlsplit(self.path)
        base = f"http://public.test:{self.server.server_address[1]}"
        if u.path in ("/node-study", "/node-paper"):
            html = f"<html><head><title>Node study</title></head><body><p>{PAGE}</p></body></html>"
            self._send(html.encode(), "text/html; charset=utf-8")
        elif u.path == "/search":
            res = [{"url": f"{base}/node-study", "title": "Node study", "content": PAGE[:300]}]
            self._send(json.dumps({"results": res}).encode(), "application/json")
        elif u.path == "/works":
            body = {
                "results": [
                    {
                        "id": "https://openalex.example/W42",
                        "display_name": "Temperature and humidity sensor nodes: a field study",
                        "type": "article",
                        "publication_date": "2025-03-01",
                        "doi": "https://doi.org/10.0000/fixture.42",
                        "open_access": {"oa_url": f"{base}/node-paper"},
                        "authorships": [{"author": {"display_name": "Fixture Author"}}],
                    }
                ]
            }
            self._send(json.dumps(body).encode(), "application/json")
        else:
            self._send(b"not found", "text/plain", 404)


@pytest.fixture(scope="module")
def fixture_server() -> Iterator[int]:
    srv = ThreadingHTTPServer(("127.0.0.1", 0), FixtureHandler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield srv.server_address[1]
    srv.shutdown()


def run_research(r: Any, research_id: str) -> None:
    for _ in range(3):
        if not r.approve_all(research_id):
            break
        r.cont(research_id)


def test_research_tasks_preserve_source_provenance(tmp_path: Path, fixture_server: int) -> None:
    r = research_rig(tmp_path, fixture_server)
    svc = ConceptService(r.db, research=r.engine)
    row = svc.create(text=MONITOR, spec=None, title=None, actor=OWNER, execution_id=None)
    cid = row.id
    asyncio.run(svc.assess(cid, actor=OWNER, execution_id=None))
    svc.generate_architectures(cid, actor=OWNER)
    tasks = svc.research_plan(cid, actor=AGENT).state["research_tasks"]
    rt = next(t for t in tasks if t["category"] == "existing_technologies")
    with pytest.raises(ToolError) as exc:
        asyncio.run(svc.research_start(cid, [rt["id"]], actor=AGENT))
    assert exc.value.code == "user_decision_required"
    row = asyncio.run(svc.research_start(cid, [rt["id"]], actor=OWNER))
    t = next(x for x in row.state["research_tasks"] if x["id"] == rt["id"])
    assert t["status"] == "research_started" and t["research_id"]
    rid = t["research_id"]
    assert rid in row.state["links"]["research"]
    # retrievals waited for the user's approval in the research engine (Guardian)
    assert r.engine.pending_executions(rid)
    run_research(r, rid)
    row, imported = svc.research_import(cid, None, actor=AGENT)
    ids = imported[rt["id"]]
    assert ids, "the fixture study yields evidence"
    ev = {e["id"]: e for e in row.state["spec"]["evidence"]}
    e1 = ev[ids[0]]
    assert e1["kind"] == "research_finding" and e1["origin"] == "research"
    assert e1["source"]["ref"].startswith("research_evidence:")
    c = e1["citation"]
    assert c["research_id"] == rid and c["run_id"] and c["source_id"] and c["evidence_id"]
    assert c["url"] and c["provider"]
    assert e1["task"] == rt["id"] and e1["relevance"] in (
        "direct",
        "related_background",
        "indirect",
        "unclassified",
    )
    scholarly = [e for e in ev.values() if (e.get("citation") or {}).get("doi")]
    assert scholarly  # publication metadata copied from the provider record, never invented
    if scholarly:
        sc = scholarly[0]["citation"]
        assert sc["authors"] == ["Fixture Author"] and sc["published"].startswith("2025")
    # importing again adds nothing (deduplicated by research evidence id)
    _row, again = svc.research_import(cid, None, actor=AGENT)
    assert again[rt["id"]] == []
    md = svc.report(cid)["markdown"]
    assert "Research task RT" in md and "Novelty is not assessed" in md
    assert ids[0] in md
    assert row.state["assessment"]["novelty_assessed"] is False
    r.db.close()


def test_research_relevance_classes() -> None:
    task = {"relevance_terms": c_research.terms("battery humidity sensor radio outdoor")}
    assert (
        c_research.relevance(task, "a humidity sensor and battery radio outdoor", None)[0]
        == "direct"
    )
    assert c_research.relevance(task, "unrelated cooking recipe", None)[0] == "indirect"
    assert c_research.relevance(task, "battery", "related_background")[0] == "related_background"
    assert c_research.relevance(task, "battery radio humidity", "irrelevant")[0] == "indirect"
    perp = intake.draft(PERPETUAL)
    tasks = c_research.tasks(perp, asm.assess(perp))
    assert any(
        t["category"] == "scientific_principles" and "P1" in t["links"].get("principles", [])
        for t in tasks
    )
    ar = intake.draft("جهاز يقيس درجة الحرارة والرطوبة ويرسل البيانات لاسلكيا.")
    tasks_ar = c_research.tasks(ar, asm.assess(ar))
    templated = [t for t in tasks_ar if t["category"] != "open_questions"]
    assert templated and all(t["question"].startswith("ما ") for t in templated)


# ---- Part 6: end-to-end validation challenge ---------------------------------------------------


CHALLENGE_PARAMS = [
    # synthetic, user-supplied values for the exercise (not data about real products)
    {
        "name": "sensor_power",
        "value": 0.0005,
        "unit": "W",
        "kind": "assumed",
        "range": [0.0003, 0.0008],
        "description": "average sensing power (synthetic)",
    },
    {
        "name": "radio_energy",
        "value": 0.05,
        "unit": "J",
        "kind": "assumed",
        "range": [0.03, 0.08],
        "description": "energy per transmission (synthetic)",
    },
    {"name": "messages_per_day", "value": 96, "unit": "1", "kind": "supplied"},
    {"name": "mcu_power", "value": 0.0003, "unit": "W", "kind": "assumed"},
    {"name": "run_time", "value": 12, "unit": "month", "kind": "supplied"},
    {
        "name": "battery_capacity",
        "value": 30000,
        "unit": "J",
        "kind": "assumed",
        "description": "usable stored energy (synthetic)",
    },
    {
        "name": "harvest_power",
        "value": 0.0004,
        "unit": "W",
        "kind": "assumed",
        "description": "average harvested power (synthetic)",
    },
    {"name": "day", "value": 86400, "unit": "s", "kind": "supplied"},
]
CHALLENGE_MODELS = [
    {
        "id": "M1",
        "name": "average power and energy budget",
        "definitions": [
            {
                "name": "avg_power",
                "expression": "sensor_power + mcu_power + radio_energy * messages_per_day / day",
                "unit": "W",
            },
            {"name": "energy_needed", "expression": "avg_power * run_time", "unit": "J"},
        ],
        "outputs": ["avg_power", "energy_needed"],
    },
    {
        "id": "M2",
        "name": "stored energy with harvesting",
        "architecture": "A3",
        "dynamics": {
            "states": [{"name": "stored", "initial": "battery_capacity", "unit": "J"}],
            "equations": {"stored": "harvest_power - sensor_power - mcu_power"},
            "horizon": [0, 2592000],
            "time_unit": "s",
        },
    },
]


def test_end_to_end_environmental_monitor_challenge(tmp_path: Path, fixture_server: int) -> None:
    """Interpret -> requirements -> missing information -> competing architectures ->
    existing technologies -> research tasks -> engineering requirements -> calculations ->
    simulation (when SciPy is present) -> comparison -> prototype roadmap -> report."""
    rig = make_rig(
        tmp_path / "core.db",
        [
            Scripted(
                "local",
                Script(deltas=[json.dumps(GOOD_INTERPRETATION)]),
                Script(deltas=[json.dumps(GOOD_ARCHS)]),
            )
        ],
    )
    e, svc = concept_env(tmp_path, db=rig.db)
    svc.router = rig.core.router
    (tmp_path / "r").mkdir()
    rr = research_rig(tmp_path / "r", fixture_server, db=rig.db, guardian=e.guardian)
    svc.research = rr.engine
    # 1-3. interpret (rules + mock model), requirements, missing information
    out = e.run("concepts.create", {"text": MONITOR, "mode": "auto"}, actor=OWNER).result["output"]
    cid = out["concept_id"]
    assert out["model_assist"]["status"] == "completed"
    targets = {
        r["target"]["quantity"]: r["target"]
        for r in out["spec"]["requirements"] + out["spec"]["constraints"]
        if r.get("target")
    }
    assert targets["mass"]["value"] == 300 and targets["operating_time"]["unit"] == "month"
    assert out["unknowns"]
    # the user supplies synthetic values and models (a major, user-made change)
    dec = e.run(
        "concepts.decompose",
        {
            "concept_id": cid,
            "corrections": {"add": {"parameters": CHALLENGE_PARAMS, "models": CHALLENGE_MODELS}},
            "reason": "synthetic values for the challenge",
        },
        actor=OWNER,
    )
    assert dec.status == "completed" and dec.result["output"]["change"] == "major", dec.error
    # 4-5. assessment, competing architectures, existing technologies
    a = e.run("concepts.assess", {"concept_id": cid}, actor=OWNER).result["output"]
    assert a["classification"]["classification"]
    archs = e.run("concepts.generate_architectures", {"concept_id": cid}, actor=OWNER)
    alist = archs.result["output"]["architectures"]
    assert len(alist) >= 3 and all(x["selected"] is False for x in alist)
    assert any(x["energy_topology"] == "harvesting with storage buffer" for x in alist)
    m = e.run("concepts.assist", {"concept_id": cid, "tasks": ["architectures"]})
    assert m.result["output"]["model_assist"]["architectures"]["status"] == "completed"
    # 6. research tasks (mock research adapter: local fixture server, Guardian approvals)
    tasks = e.run("concepts.research", {"concept_id": cid, "action": "plan"}).result["output"][
        "research_tasks"
    ]
    first = next(t for t in tasks if t["category"] == "existing_technologies")
    st = e.run(
        "concepts.research",
        {"concept_id": cid, "action": "start", "tasks": [first["id"]]},
        actor=OWNER,
    )
    assert st.status == "completed", st.error
    rid = next(t for t in st.result["output"]["research_tasks"] if t["id"] == first["id"])[
        "research_id"
    ]
    run_research(rr, rid)
    imp = e.run("concepts.research", {"concept_id": cid, "action": "import"})
    assert imp.status == "completed" and imp.result["output"]["imported"][first["id"]]
    # 7. structured engineering requirements: constraints allocated to subsystems
    s = svc.require(cid).state
    a1 = s["architectures"][0]["structure"]
    assert any(c["dimension"] == "mass" for c in a1["engineering_constraints"])
    assert any(c["dimension"] == "time" for c in a1["engineering_constraints"])
    # 8-9. calculations and (if available) the simulation, nested and Guardian-checked
    ev = e.run("concepts.evaluate", {"concept_id": cid}, actor=OWNER)
    assert ev.status == "completed", ev.error
    results = ev.result["output"]["results"]
    calc = [r for r in results if r["method"] == "calculation"]
    assert calc and all(r["execution_id"] for r in calc)
    child = e.svc.get_record(calc[0]["execution_id"])
    assert child.origin.get("parent_execution") == ev.id
    rng = ev.result["output"]["evaluation"]["architectures"]["A1"]["ranges"]
    assert rng["energy_needed"]["min"] < rng["energy_needed"]["max"]
    sims = [r for r in results if r["method"] == "simulation"]
    if importlib.util.find_spec("scipy"):  # the battery-state ODE of the harvesting candidate
        assert [(r["architecture"], r["outcome"]) for r in sims] == [("A3", "simulated")]
        assert sims[0]["execution_id"]
    else:
        assert all(r["outcome"] != "simulated" for r in sims)
    # the dimensional check of the user's models ran and stays honest
    d = svc.require(cid).state["assessment"]["dimensions"]
    assert {e["name"]: e["status"] for e in d["equations"]}["avg_power"] == "consistent"
    # 10. comparison: five levels, evidence basis, no winner
    evaluation = ev.result["output"]["evaluation"]
    assert evaluation["selected"] is None
    for x in evaluation["architectures"].values():
        assert x["levels"]["experimental"]["status"] == "not_demonstrated"
        assert x["summary"]["overall"] in (
            "insufficient_evidence",
            "speculative",
            "targets_not_met_in_model",
            "conflicts_with_established_principles",
        )
    # 11. prototype roadmap (documents only)
    p = e.run("concepts.plan_prototype", {"concept_id": cid}, actor=OWNER).result["output"]
    assert p["prototype"]["status"] == "proposed"
    assert p["prototype"]["construction_instructions"] is False
    # 12. traceable report
    r = svc.report(cid)
    assert len(r["sections"]) == 18
    md = r["markdown"]
    for needle in (
        "Research task",
        "Units:",
        "evidence basis",
        "energy:",
        "Model assistance",
        "Not demonstrated",
    ):
        assert needle in md, needle
    final = svc.require(cid).state["status"]
    assert final not in ("demonstrated_in_scope",)
    assert e.guardian.audit.verify().ok
    rig.db.close()


# ---- API, inspection and base install -------------------------------------------------------


def test_concepts_api_assist_research_and_inspect(client: Any, auth: dict[str, str]) -> None:
    caps = client.get("/api/v1/concepts/capabilities", headers=auth).json()
    assert "concepts.assist" in caps["tools"] and "concepts.research" in caps["tools"]
    assert caps["model_assistance"]["schema"] == "concept.model.v1"
    assert caps["evidence_tiers"][0] == "established_principle"
    made = client.post("/api/v1/concepts/projects", headers=auth, json={"text": MONITOR})
    cid = made.json()["output"]["concept_id"]
    a = client.post(f"/api/v1/concepts/projects/{cid}/assist", headers=auth, json={})
    assert a.status_code == 200
    ma = a.json()["output"]["model_assist"]["interpretation"]
    assert ma["status"] in ("unavailable", "failed", "refused", "invalid_output", "completed")
    rs = client.post(
        f"/api/v1/concepts/projects/{cid}/research", headers=auth, json={"action": "plan"}
    )
    assert rs.status_code == 200 and rs.json()["output"]["research_tasks"]
    for section in ("dimensions", "evidence", "research_tasks", "model_runs"):
        from vector.tools.concepts import SECTIONS

        assert section in SECTIONS


def test_new_library_modules_without_optional_packages(tmp_path: Path) -> None:
    code = textwrap.dedent(
        f"""
        import importlib.abc, sys, json
        BLOCK = {{"sympy", "mpmath", "numpy", "scipy", "pint"}}
        class Block(importlib.abc.MetaPathFinder):
            def find_spec(self, name, path=None, target=None):
                if name.split(".")[0] in BLOCK:
                    raise ImportError("blocked " + name)
        sys.meta_path.insert(0, Block())
        from vector.concepts import intake, architectures, dimensions, evidence, research
        from vector.concepts import modelassist, assess, report
        s = intake.draft({MONITOR!r})
        a = architectures.generate(s)
        d = dimensions.check(s)
        p = evidence.profile(s, a[0])
        t = research.tasks(s, assess.assess(s), a)
        print(json.dumps([len(a), d["coverage"], p["verdict"], len(t)]))
        """
    )
    out = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=60
    )
    assert out.returncode == 0, out.stderr
    n, coverage, verdict, nt = json.loads(out.stdout.strip().splitlines()[-1])
    assert n >= 3 and coverage == "none" and verdict == "insufficient_evidence" and nt >= 3


def test_report_prints_unknown_dimensions_and_structure() -> None:
    s = energy_model_spec()
    st = proj.new(s, actor=OWNER, at="t")
    st["assessment"] = asm.assess(s)
    st["architectures"] = arch.generate(s)
    md = rep.markdown(st)
    assert "Units: wrong_sum = avg_power + run_time — inconsistent" in md
    assert "not a full verification" in md
    assert "all specifications unknown" in md
