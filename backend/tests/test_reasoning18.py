"""Scientific Reasoning & Hypothesis Intelligence V1 (Day 18). Offline and deterministic.

Covers semantic understanding (English and Arabic), causal reasoning (no causation from
correlation, explicit assumptions, confounders, a Guardian-checked confounding check),
hypothesis competition, refinement with version history, the critic (library, tool and
agent), model-assisted hypotheses through the Model Router with mock providers (valid,
repaired, invalid, refused, unavailable, confidential), the REST routes and base install.
No test calls a real model or the network.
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

from tests.test_core import Script, Scripted, cloud_model, make_rig
from tests.test_discovery import ALL_TOOLS, build, disc_env, hyp, spec_dict
from vector.api.app import planning_tools
from vector.discovery import (
    REASONING_TOOL_IDS,
    causal,
    compete,
    critic,
    lifecycle,
    modelassist,
    project,
    refine,
    report,
    semantics,
)
from vector.discovery.spec import DiscoverySpec
from vector.persistence import Database
from vector.providers import ErrorKind
from vector.tools import DiscoveryService

OWNER = "user:owner"
CONF_X = [2.5, 0.5, 4.5, 2.5, 5, 6, 8.5, 6.5, 10.5, 8.5]  # x = z + e1
CONF_Y = [2.5, 3.5, 1.5, 2.5, 5, 6, 5.5, 6.5, 10.5, 11.5]  # y = z + e2, e1 ⟂ e2


def fert(design: str | None) -> dict[str, Any]:
    """Fertiliser and growth both rise with rainfall; the data's partial r is ~0."""
    return {
        "objective": "Does fertiliser raise plant growth?",
        "domain": "biology",
        "knowledge": [
            {
                "id": "K1",
                "kind": "source_supported",
                "statement": "growth increases with fertiliser",
                "variables": ["fertiliser", "growth"],
                "design": design,
                "provenance": [{"source": "user", "ref": "plot study"}],
            },
            {
                "id": "K2",
                "kind": "source_supported",
                "statement": "growth increases with rainfall",
                "variables": ["rainfall", "growth"],
                "provenance": [{"source": "user", "ref": "survey"}],
            },
            {
                "id": "K3",
                "kind": "source_supported",
                "statement": "fertiliser use increases with rainfall",
                "variables": ["rainfall", "fertiliser"],
                "provenance": [{"source": "user", "ref": "survey"}],
            },
        ],
        "datasets": [
            {
                "id": "D1",
                "name": "plots",
                "columns": {
                    "fertiliser": CONF_X,
                    "growth": CONF_Y,
                    "rainfall": list(range(1, 11)),
                },
                "provenance": [{"source": "user", "note": "field notebook"}],
            }
        ],
    }


def fert_state(design: str | None) -> dict[str, Any]:
    return project.build(DiscoverySpec.model_validate(fert(design)), available=ALL_TOOLS)


def pair(st: dict[str, Any], a: str, b: str) -> dict[str, Any]:
    return next(p for p in st["causal"]["pairs"] if p["pair"] == sorted([a, b]))


# ---- 1. semantic understanding ---------------------------------------------------------------


def test_semantic_frame_in_english() -> None:
    f = semantics.understand(
        "Higher temperature increases the reaction yield. Stirring is correlated with yield. "
        "Does pressure affect yield?"
    )
    assert f["schema"] == "discovery.semantics.v1" and f["language"] == "en"
    roles = {v["label"]: v["role"] for v in f["variables"]}
    assert roles["temperature"] == "factor" and roles["pressure"] == "factor"
    rels = {(r["source_label"], r["target_label"]): r for r in f["relationships"]}
    t = rels[("temperature", "reaction yield")]
    assert (t["direction"], t["claim_type"], t["asserted_as"]) == (
        "increase",
        "causal",
        "observation",
    )
    assert t["grounding"]["sentence"] == 0 and t["origin"] == "rules"
    s = rels[("stirring", "yield")]
    assert s["claim_type"] == "associational"  # correlation wording is not causal
    assert rels[("pressure", "yield")]["asserted_as"] == "question"
    kinds = {m["kind"] for m in f["missing_information"]}
    assert {"no_data", "no_conditions"} <= kinds
    assert "causal_language" in {a["kind"] for a in f["ambiguities"]}
    draft = semantics.draft_spec(f, domain="chemistry")
    spec = DiscoverySpec.model_validate(draft)
    # stated relationships enter as assumptions with user provenance, never as established
    assert {k.kind for k in spec.knowledge} == {"assumption"}
    assert all(k.provenance[0].source == "user" for k in spec.knowledge)
    assert len(spec.open_questions) == 1


def test_semantic_frame_in_arabic() -> None:
    f = semantics.understand("كلما زادت درجة الحرارة زاد المردود. هل يؤثر الضغط على المردود؟")
    assert f["language"] == "ar"
    labels = {v["id"]: v["label"] for v in f["variables"]}
    assert set(labels.values()) == {"درجة الحرارة", "المردود", "الضغط"}
    rels = [
        (labels[r["source"]], labels[r["target"]], r["direction"], r["asserted_as"])
        for r in f["relationships"]
    ]
    assert ("درجة الحرارة", "المردود", "increase", "observation") in rels
    assert ("الضغط", "المردود", "unspecified", "question") in rels
    assert all(any("؀" <= ch <= "ۿ" for ch in m["text"]) for m in f["missing_information"])
    spec = DiscoverySpec.model_validate(semantics.draft_spec(f, domain="chemistry"))
    assert spec.glossary and set(spec.glossary.values()) >= {"درجة الحرارة", "المردود"}


def test_ambiguity_and_missing_information() -> None:
    f = semantics.understand("Some catalysts work much better.")
    kinds = {a["kind"] for a in f["ambiguities"]}
    assert "vague_quantity" in kinds or "comparison_without_baseline" in kinds
    assert {m["kind"] for m in f["missing_information"]} & {"no_relationship", "no_outcome"}


# ---- 2. causal reasoning ---------------------------------------------------------------------


def test_correlation_never_yields_causation() -> None:
    for design in ("observational", None):
        p = pair(fert_state(design), "fertiliser", "growth")
        assert p["causal_status"] == "association_only" and p["causal_claim_allowed"] is False
        assert p["association"]["status"] == "present"
        ca = {a["id"]: a["status"] for a in p["assumptions"]}
        assert ca["CA1"] == "assumed" and ca["CA3"] == "assumed"  # stated, not satisfied
        assert [c["variable"] for c in p["potential_confounders"]] == ["rainfall"]
    exp = pair(fert_state("experimental"), "fertiliser", "growth")
    assert exp["causal_status"] == "interventional_support" and exp["causal_claim_allowed"]
    assert {a["id"]: a["status"] for a in exp["assumptions"]}["CA3"] == "addressed"
    # unmeasured confounding is never fully addressed, even by an experiment
    assert {a["id"]: a["status"] for a in exp["assumptions"]}["CA2"] != "addressed"
    assert len(causal.ASSUMPTIONS) == 6


def test_confounding_plan_and_interpretation() -> None:
    st = fert_state("observational")
    plan = causal.confounding_steps(st["spec"], "fertiliser", "growth", "rainfall")
    assert plan["reason"] is None and plan["dataset"] == "D1" and plan["rows"] == 10
    assert set(plan["correlations"]) == {"rab", "rac", "rbc"}
    nope = causal.confounding_steps(st["spec"], "fertiliser", "growth", "soil")
    assert nope["reason"] and "no dataset" in nope["reason"]
    out = {causal.interpret_confounding(0.81, p, "rainfall")["outcome"] for p in (0.0, 0.7, -0.6)}
    assert out == {
        "explained_by_third_variable",
        "persists_after_adjustment",
        "reverses_after_adjustment",
    }
    assert causal.interpret_confounding(0.1, 0.0, "x")["outcome"] == "no_association_to_explain"
    assert causal.interpret_confounding(0.81, None, "x")["outcome"] == "inconclusive"


def test_causal_check_runs_nested_guardian_checked_computations(tmp_path: Path) -> None:
    e, svc = disc_env(tmp_path)
    did = e.run("discovery.start", {"spec": fert("observational")}).result["output"]["discovery_id"]
    rec = e.run(
        "discovery.causal_check",
        {"discovery_id": did, "factor": "fertiliser", "outcome": "growth", "third": "rainfall"},
    )
    assert rec.status == "completed", rec.error
    chk = rec.result["output"]["check"]
    assert chk["outcome"] == "explained_by_third_variable"
    assert chk["r"]["rab"] == pytest.approx(0.8112, abs=1e-3)
    assert abs(chk["partial_r"]) < 1e-6 and chk["computational"] is True
    assert "never establishes causation" in chk["note"]
    # four separate tool executions, each nested under the causal check and Guardian-audited
    children = [e.svc.get_record(x) for x in chk["executions"].values()]
    assert len(children) == 4 and all(c.origin["parent_execution"] == rec.id for c in children)
    assert {c.tool_id for c in children} == {"science.statistics", "science.evaluate_model"}
    actions = [r.action for r in e.guardian.audit.recent(200)]
    assert actions.count("execute:science.statistics") >= 3
    assert svc.require(did).state["causal_checks"][0]["id"] == "CC1"
    bad = e.run(
        "discovery.causal_check",
        {"discovery_id": did, "factor": "fertiliser", "outcome": "growth", "third": "soil"},
    )
    assert bad.status == "failed" and bad.error["code"] == "not_executable"
    inj = e.run(
        "discovery.causal_check",
        {"discovery_id": did, "factor": "x; rm -rf /", "outcome": "growth", "third": "soil"},
    )
    assert inj.status == "refused" and inj.error["code"] == "invalid_arguments"
    an = e.run("discovery.causal_analysis", {"discovery_id": did, "pair": ["growth", "fertiliser"]})
    pairs = an.result["output"]["analysis"]["pairs"]
    assert [p["pair"] for p in pairs] == [["fertiliser", "growth"]]
    e.db.close()


# ---- 3. hypothesis competition ---------------------------------------------------------------


def test_competition_finds_discriminating_predictions_and_tests() -> None:
    st = build()
    g = next(g for g in st["groups"] if {"H1", "H2"} <= set(g["members"]))
    out = compete.compare_group(st, g["id"])
    assert out["schema"] == "discovery.competition.v1" and out["resolved"] is False
    p12 = next(p for p in out["pairs"] if p["pair"] == ["H1", "H2"])
    assert p12["distinguishable"]
    d = p12["discriminating_predictions"][0]
    assert d["observable"] == ["sign", "temperature", "yield_"]
    assert d["H1"]["expected"] != d["H2"]["expected"]
    t = p12["tests"][0]
    assert {o["favours"] for o in t["outcomes"]} == {"H1", "H2"}
    assert "does not establish" in t["note"]
    for row in out["hypotheses"]:
        assert set(row["evidence"]) == {"computational", "empirical"}  # kept apart
        assert "coverage_ratio" in row["coverage"]
    # pairs whose predictions don't differ are reported, not forced apart
    assert all(
        not p["distinguishable"]
        for p in out["pairs"]
        if p["pair"] in out["undistinguishable_pairs"]
    )
    with pytest.raises(KeyError):
        compete.compare_group(st, "HG99")


def test_model_discrimination_scan_arguments() -> None:
    st = build()
    scan = compete.model_discrimination(st["spec"], ["M1", "M2"])
    assert scan["reason"] is None and scan["input"] == "temperature"
    assert scan["range"] == [20, 70] and len(scan["args"]["cases"]) == 25
    fake = {
        "cases": [
            {"id": c["id"], "values": {"p_M1": 0.5 * x + 1, "p_M2": 0.01 * x * x}}
            for c in scan["args"]["cases"]
            for x in [c["values"]["temperature"]]
        ]
    }
    res = compete.interpret_discrimination(fake, scan)
    assert res["distinguishable_within_range"] and res["discriminating_range"]
    assert compete.model_discrimination(st["spec"], ["M1"])["reason"]


def test_compare_tool_scans_models_through_guardian(tmp_path: Path) -> None:
    e, _svc = disc_env(tmp_path)
    did = e.run("discovery.start", {"spec": spec_dict()}).result["output"]["discovery_id"]
    rec = e.run(
        "discovery.compare_hypotheses",
        {"discovery_id": did, "hypotheses": ["H21", "H22"], "scan_models": True},
    )
    assert rec.status == "completed", rec.error
    cmp = rec.result["output"]["comparison"]
    assert cmp["pairs"][0]["pair"] == ["H21", "H22"]
    scan = cmp["model_discrimination"]  # M1 vs M2 evaluated over the recorded range
    assert scan["status"] == "completed", scan
    assert scan["distinguishable_within_range"] and scan["discriminating_range"]
    child = e.svc.get_record(scan["execution_id"])
    assert child.tool_id == "science.evaluate_model" and child.origin["parent_execution"] == rec.id
    e.db.close()


# ---- 4. refinement ---------------------------------------------------------------------------


def test_refinement_keeps_history_and_supersedes() -> None:
    st = build()
    h = hyp(st, "yield_ increases as stirring")
    old_id, n_before = h["id"], len(st["hypotheses"])
    new, t = refine.refine(
        st,
        old_id,
        changes={"conditions": "pH 7 only", "statement": h["statement"] + " at pH 7"},
        reason="supporting and conflicting records differ by pH",
        actor=OWNER,
        at="2026-12-06T00:00:00Z",
        evidence=["K1"],
    )
    assert len(st["hypotheses"]) == n_before + 1  # nothing is deleted
    assert h["status"] == "superseded" and h["superseded_by"] == new["id"]
    assert new["version"] == 2 and new["refines"] == old_id and new["status"] == "proposed"
    rec = new["refinement"]
    assert rec["reason"].startswith("supporting") and rec["evidence"] == ["K1"]
    assert set(rec["changes"]) == {"conditions", "statement"}
    assert rec["changes"]["statement"]["from"] == h["statement"]
    assert t["to"] == "superseded" and st["history"][-1] is t
    chain = refine.lineage(st, new["id"])
    assert [c["id"] for c in chain] == [old_id, new["id"]] and chain == refine.lineage(st, old_id)
    for code, kw in (
        ("not_found", {"hid": "H999", "changes": {"conditions": "x"}}),
        ("invalid_change", {"hid": new["id"], "changes": {"status": "confirmed_in_scope"}}),
        ("no_change", {"hid": new["id"], "changes": {"conditions": "pH 7 only"}}),
        (
            "invalid_evidence",
            {"hid": new["id"], "changes": {"conditions": "y"}, "evidence": ["E9"]},
        ),
    ):
        with pytest.raises(refine.RefinementError) as err:
            refine.refine(st, reason="r", actor=OWNER, at="t", **kw)
        assert err.value.code == code
    # superseded hypotheses leave the ranking but stay in the report
    project.reevaluate(st)
    ranked = {r["hypothesis"] for r in st["ranking"]["overall"]}
    assert old_id not in ranked and new["id"] in ranked
    rep = report.build(st, project_id="p", generated_at="t")
    sr = rep["sections"]["scientific_reasoning"]
    assert sr["superseded"][0]["id"] == old_id and sr["refinements"][0]["to"] == new["id"]
    assert "superseded" in rep["sections"]["conclusions_and_limitations"]["status_counts"]


def test_confirmed_hypothesis_refinement_needs_the_user() -> None:
    st = build()
    h = st["hypotheses"][0]
    h["status"] = "confirmed_in_scope"
    with pytest.raises(lifecycle.TransitionRefused):
        refine.refine(
            st, h["id"], changes={"conditions": "x"}, reason="r", actor="agent:scientific", at="t"
        )
    new, _ = refine.refine(
        st, h["id"], changes={"conditions": "x"}, reason="r", actor=OWNER, at="t"
    )
    assert h["status"] == "superseded" and new["status"] == "proposed"


def test_refinement_proposals_are_not_applied() -> None:
    st = build()
    props = st["refinement_proposals"]
    assert any(p["kind"] == "restrict_scope" for p in props)
    assert all(st_h["status"] != "superseded" for st_h in st["hypotheses"])
    causal_st = fert_state("observational")
    h = {
        **causal_st["hypotheses"][0],
        "id": "H90",
        "statement": "fertiliser causes growth",
        "variables": ["fertiliser", "growth"],
    }
    causal_st["hypotheses"].append(h)
    props = refine.proposals(causal_st, causal_st["causal"])
    rw = next(p for p in props if p["hypothesis"] == "H90")
    assert (
        rw["kind"] == "reword_associational" and "not established" in rw["suggested"]["statement"]
    )


# ---- 5. critic -------------------------------------------------------------------------------


def test_critic_on_project_and_on_text() -> None:
    st = build()
    out = critic.critique(st, st["causal"])
    assert out["schema"] == "discovery.critique.v1"
    assert out["verdict"] in ("issues_found", "serious_issues")
    assert set(out["counts"]) <= set(critic.CATEGORIES)
    assert [c["id"] for c in out["criticisms"]][:2] == ["C1", "C2"]
    claim = (
        "This proves that temperature causes yield_ to rise by 42 percent, a breakthrough. "
        "H1 shows it."
    )
    t = critic.critique_text(claim, st, st["causal"])
    assert {
        "causal_overreach",
        "novelty_claim",
        "overconfidence",
        "unsupported_conclusion",
        "unverified_number",
    } <= set(t["counts"])
    assert t["verdict"] == "serious_issues"
    obs = fert_state("observational")
    assert (
        "causal_overreach"
        in critic.critique_text("Fertiliser causes growth.", obs, obs["causal"])["counts"]
    )
    exp = fert_state("experimental")
    assert critic.critique_text("Fertiliser causes growth.", exp, exp["causal"])["counts"] == {}
    ar = critic.critique_text("هذا يثبت قطعا أن السماد يسبب النمو، وهو اكتشاف جديد")
    assert {"overconfidence", "novelty_claim", "causal_overreach"} <= set(ar["counts"])
    assert critic.critique_text("Growth was measured in ten plots.")["verdict"] == "no_issues_found"


def test_critic_flags_affirming_the_consequent_and_overconfidence() -> None:
    st = build()
    h1 = next(h for h in st["hypotheses"] if h["id"] == "H1")
    h1["status"] = "supported"
    st["evidence"].append(
        {
            "id": "E1",
            "hypothesis": h1["id"],
            "step": "S1",
            "outcome": "supports",
            "computational": True,
            "tool_status": "completed",
            "verification_status": "numerically_verified",
            "basis": "r = 0.99",
            "values": {"pearson_r": 0.99, "n_pairs": 6},
        }
    )
    out = critic.critique(st, st["causal"], targets=[h1["id"]])
    cats = {c["category"] for c in out["criticisms"] if c["target"] == h1["id"]}
    assert "overconfidence" in cats  # computation-only support, one record, n < 10
    assert out["criticisms"] and all(c["origin"] == "rules" for c in out["criticisms"])


# ---- 6. model assistance (validated, labelled, never established) ------------------------------


GOOD = {
    "hypotheses": [
        {
            "statement": "Stirring improves mass transfer, which raises yield_",
            "rationale": "K1 shows yield rising; mixing increases contact between reactants",
            "variables": ["stirring", "yield_"],
            "predictions": [
                {
                    "statement": "yield_ rises with stirring",
                    "variables": ["stirring", "yield_"],
                    "direction": "increase",
                }
            ],
            "assumptions": ["mass transfer limits the rate"],
            "uncertainty": "medium",
            "cites": ["K1"],
            "causal": True,
        },
        {
            "statement": "This definitely proves everything",
            "rationale": "because",
            "assumptions": [],
            "uncertainty": "x",
            "predictions": [],
        },
    ]
}


def test_model_output_validation_rules() -> None:
    st = build()
    res = modelassist.parse_hypotheses(json.dumps(GOOD), st)
    [ok] = res["accepted"]
    [bad] = res["rejected"]
    assert "no assumptions stated" in bad["reasons"]
    assert any("certainty or novelty" in r for r in bad["reasons"])
    # causal model hypotheses get the causal assumptions added
    assert "no unmeasured common cause of factor and outcome" in ok["assumptions"]
    assert ok["model_citations"] == [{"item": "K1", "rule_check": "not_checkable"}]
    assert "K1" not in ok.get("supporting", [])  # a citation is not support without a rule check
    with pytest.raises(modelassist.ModelOutputError):
        modelassist.parse_hypotheses("not json", st)
    with pytest.raises(modelassist.ModelOutputError):
        modelassist.parse_hypotheses(json.dumps({"hypotheses": [{"statement": "unknown K99"}]}), st)
    ids = project.add_model_hypotheses(
        st,
        res["accepted"],
        available=ALL_TOOLS,
        model={"provider": "local", "model": "m"},
        question="q",
    )
    new = next(h for h in st["hypotheses"] if h["id"] == ids[0])
    assert new["origin"] == "model" and new["status"] == "proposed"
    assert new["provenance"][0]["source"] == "model"
    assert st["evaluations"][ids[0]]["classification"] != "established"
    with pytest.raises(modelassist.ModelOutputError):
        modelassist.parse_understanding(
            json.dumps({"variables": [{"label": "dark matter", "role": "factor"}]}),
            "temperature raises yield",
        )


def model_svc(
    tmp: Path, *scripts: Script, providers: list[Scripted] | None = None, catalog: Any = None
) -> tuple[Any, DiscoveryService, list[Scripted]]:
    provs = providers if providers is not None else [Scripted("local", *scripts)]
    rig = make_rig(tmp / "core.db", provs, catalog)
    svc = DiscoveryService(rig.db, router=rig.core.router)
    return rig, svc, provs


def started(svc: DiscoveryService, spec: dict[str, Any] | None = None) -> str:
    row = asyncio.run(svc.start(DiscoverySpec.model_validate(spec or spec_dict()), actor=OWNER))
    return row.id


def test_model_hypotheses_through_the_router(tmp_path: Path) -> None:
    rig, svc, (prov,) = model_svc(tmp_path, Script(deltas=[json.dumps(GOOD)]))
    did = started(svc)
    n0 = len(svc.require(did).state["hypotheses"])
    row, added, meta = asyncio.run(svc.generate_model(did, actor=OWNER))
    assert meta["status"] == "completed" and meta["provider"] == "local"
    assert len(added) == 1 and len(meta["rejected"]) == 1 and meta["decision_ids"]
    st = row.state
    assert len(st["hypotheses"]) == n0 + 1
    h = next(x for x in st["hypotheses"] if x["id"] == added[0])
    assert h["origin"] == "model" and h["provenance"][0]["ref"] == meta["decision_ids"][-1]
    assert st["model_runs"][-1]["status"] == "completed"
    md = report.markdown(report.build(st, project_id="p", generated_at="t"))
    assert "model-proposed, unverified" in md
    # the provider saw the system prompt that forbids certainty and asks for JSON only
    assert prov.calls and "unverified" in (prov.calls[0].system or "")
    rig.db.close()


def test_invalid_model_output_is_repaired_once_then_rejected(tmp_path: Path) -> None:
    rig, svc, (prov,) = model_svc(
        tmp_path, Script(deltas=["no json here"]), Script(deltas=[json.dumps(GOOD)])
    )
    did = started(svc)
    _row, added, meta = asyncio.run(svc.generate_model(did, actor=OWNER))
    assert meta["status"] == "completed" and meta["attempts"] == 2 and added
    assert len(prov.calls) == 2
    rig.db.close()
    rig, svc, _ = model_svc(tmp_path / "b", Script(deltas=["still not json"]))
    did = started(svc)
    n0 = len(svc.require(did).state["hypotheses"])
    row, added, meta = asyncio.run(svc.generate_model(did, actor=OWNER))
    assert meta["status"] == "invalid_output" and added == []
    assert len(row.state["hypotheses"]) == n0  # rules results stand, nothing invented
    rig.db.close()


def test_guardian_refusal_and_unavailable_router_degrade_gracefully(tmp_path: Path) -> None:
    rig, svc, _ = model_svc(tmp_path, Script(error_before=ErrorKind.FORBIDDEN))
    did = started(svc)
    _row, added, meta = asyncio.run(svc.generate_model(did, actor=OWNER))
    assert meta["status"] == "refused" and added == []
    rig.db.close()
    db = Database.open(tmp_path / "plain.db")
    plain = DiscoveryService(db)
    did = started(plain)
    _row, added, meta = asyncio.run(plain.generate_model(did, actor=OWNER))
    assert meta["status"] == "unavailable" and "no model router" in meta["reason"]
    out = asyncio.run(
        plain.understand("Heat increases yield.", domain="chemistry", mode="auto", actor=OWNER)
    )
    assert out["model_assist"]["status"] == "unavailable" and out["frame"]["relationships"]
    db.close()


def test_confidential_data_is_not_sent_to_a_cloud_model(tmp_path: Path) -> None:
    cloud = Scripted("cloud", Script(deltas=[json.dumps(GOOD)]))
    rig, svc, _ = model_svc(tmp_path, providers=[cloud], catalog=[cloud_model(math_science=2)])
    res, meta = asyncio.run(
        svc._model_json(
            "hypotheses",
            "x",
            lambda raw: raw,
            privacy="confidential",
            actor=OWNER,
        )
    )
    assert res is None and meta["status"] == "unavailable" and cloud.calls == []
    rig.db.close()


# ---- 7. tools, API and agents ----------------------------------------------------------------


def test_reasoning_tools_are_guardian_checked(tmp_path: Path) -> None:
    e, _svc = disc_env(tmp_path)
    defs = {t.definition.id: t.definition for t in e.registry.list()}
    assert set(REASONING_TOOL_IDS) <= set(defs) and len(REASONING_TOOL_IDS) == 6
    for tid in REASONING_TOOL_IDS:
        d = defs[tid]
        assert d.category == "discovery" and d.required_capabilities == ("discovery.analysis",)
        assert d.input_schema["additionalProperties"] is False
    did = e.run("discovery.start", {"spec": spec_dict()}).result["output"]["discovery_id"]
    u = e.run("discovery.understand", {"text": "Heat increases yield.", "domain": "chemistry"})
    assert (
        u.status == "completed" and u.result["output"]["model_assist"]["status"] == "not_requested"
    )
    c = e.run("discovery.critique", {"discovery_id": did})
    assert c.status == "completed" and c.result["output"]["critique"]["criticisms"]
    # an agent may refine an open hypothesis; the actor is recorded and the old version kept
    r = e.run(
        "discovery.refine_hypothesis",
        {"discovery_id": did, "hypothesis": "H1", "reason": "scope", "conditions": "pH 7"},
    )
    assert r.status == "completed", r.error
    assert r.result["output"]["superseded"] == "H1"
    assert r.result["output"]["hypothesis"]["refinement"]["actor"] == "agent:research"
    missing = e.run(
        "discovery.refine_hypothesis",
        {"discovery_id": did, "hypothesis": "H999", "reason": "scope", "conditions": "pH 7"},
    )
    assert missing.status == "failed" and missing.error["code"] == "not_found"
    gen = e.run("discovery.generate_hypotheses", {"discovery_id": did, "mode": "model"})
    assert gen.status == "completed"
    assert gen.result["output"]["model_assist"]["status"] == "unavailable"  # no router here
    bad = e.run("discovery.understand", {"text": "x", "mode": "free"})
    assert bad.status == "refused"
    actions = [x.action for x in e.guardian.audit.recent(200)]
    assert "execute:discovery.understand" in actions and "execute:discovery.critique" in actions
    assert e.guardian.audit.verify().ok
    e.db.close()


def test_reasoning_api(client: Any, auth: dict[str, str]) -> None:
    base = "/api/v1/discovery"
    assert client.post(f"{base}/understand", json={"text": "x"}).status_code == 401
    u = client.post(f"{base}/understand", json={"text": "Heat increases yield."}, headers=auth)
    assert u.status_code == 200 and u.json()["output"]["frame"]["relationships"]
    did = client.post(f"{base}/projects", json={"spec": spec_dict()}, headers=auth).json()[
        "output"
    ]["discovery_id"]
    ca = client.get(f"{base}/projects/{did}/causal", headers=auth).json()
    assert ca["output"]["analysis"]["schema"] == "discovery.causal.v1"
    assert (
        client.get(f"{base}/projects/{did}/causal", params={"pair": "x"}, headers=auth).status_code
        == 422
    )
    cmp = client.post(
        f"{base}/projects/{did}/compare", json={"hypotheses": ["H1", "H2"]}, headers=auth
    ).json()
    assert cmp["output"]["comparison"]["pairs"][0]["pair"] == ["H1", "H2"]
    ref = client.post(
        f"{base}/projects/{did}/hypotheses/H1/refine",
        json={"reason": "restrict to pH 7", "conditions": "pH 7"},
        headers=auth,
    )
    assert ref.status_code == 201 and ref.json()["execution"]["status"] == "completed", ref.text
    new = ref.json()["output"]["hypothesis"]["id"]
    lin = client.get(f"{base}/projects/{did}/hypotheses/{new}/lineage", headers=auth).json()
    assert [x["id"] for x in lin["lineage"]] == ["H1", new]
    assert (
        client.get(f"{base}/projects/{did}/hypotheses/H999/lineage", headers=auth).status_code
        == 404
    )
    cr = client.post(f"{base}/projects/{did}/critique", json={}, headers=auth).json()
    assert cr["output"]["critique"]["schema"] == "discovery.critique.v1"
    ct = client.post(
        f"{base}/critique", json={"claim": "This proves X causes Y."}, headers=auth
    ).json()
    assert {"overconfidence", "causal_overreach"} <= set(ct["output"]["critique"]["counts"])
    assert client.post(f"{base}/critique", json={}, headers=auth).status_code == 422
    cc = client.post(
        f"{base}/projects/{did}/causal-checks",
        json={"factor": "temperature", "outcome": "yield_", "third": "nothing"},
        headers=auth,
    ).json()
    assert (
        cc["execution"]["status"] == "failed"
        and cc["execution"]["error"]["code"] == "not_executable"
    )
    gen = client.post(
        f"{base}/projects/{did}/hypotheses", json={"mode": "auto"}, headers=auth
    ).json()
    assert gen["execution"]["status"] == "completed"
    md = client.get(f"{base}/projects/{did}/report", headers=auth).text
    assert "## Scientific reasoning" in md and "superseded" in md


def test_critic_agent_runs_after_science_and_challenges_it(tmp_path: Path) -> None:
    rig = make_rig(tmp_path / "core.db", tools=planning_tools())
    co = rig.core.coordinator
    run = asyncio.run(
        co.run(
            "Research the evidence on whether caffeine improves memory. "
            "Caffeine causes better recall. Form a hypothesis."
        )
    )
    view = co.get(run.id)
    assert [a["agent_id"] for a in view["assignments"]][-2:] == [
        "scientific_critic",
        "verification",
    ]
    crit = next(r["body"] for r in view["results"] if r["agent_id"] == "scientific_critic")
    assert crit["executor"] == "rules" and crit["status"] in ("completed", "partial")
    issues = [f for f in crit["findings"] if f["kind"] == "issue"]
    assert issues and all(f["evidence"] for f in issues)
    assert any("unstated assumptions" in f["statement"] for f in issues)
    verdict = next(f for f in crit["findings"] if f["kind"] == "verdict")
    assert verdict["value"] in ("issues_found", "serious_issues")
    # a critique-only objective: the critic challenges the user's own assertion
    only = asyncio.run(
        co.run("This definitely proves coffee causes longevity.", agents=["scientific_critic"])
    )
    v2 = co.get(only.id)
    body = next(r["body"] for r in v2["results"] if r["agent_id"] == "scientific_critic")
    cats = {f["topic"] for f in body["findings"] if f["kind"] == "issue"}
    assert {"critique.overconfidence", "critique.causal_overreach"} <= cats
    # disabled critic: the run still works and says so
    rig.core.agents.set_enabled("scientific_critic", False, actor=OWNER)
    r3 = co.create_run("Form a hypothesis about the reaction mechanism")
    assert r3.selection["critic"].startswith("unavailable")
    rig.db.close()


def test_agent_proposes_critique_for_assertive_objectives(tmp_path: Path) -> None:
    rig = make_rig(tmp_path / "core.db", tools=planning_tools())
    e, _svc = disc_env(tmp_path, db=rig.db)
    co = rig.core.coordinator
    co.tools = e.svc
    run = asyncio.run(
        co.run("This proves that fertiliser causes growth.", agents=["scientific_critic"])
    )
    view = co.get(run.id)
    proposed = [x["detail"] for x in view["events"] if x["kind"] == "tool_proposed"]
    assert any(p["tool_id"] == "discovery.critique" for p in proposed)
    hedged = asyncio.run(
        co.run("Test whether fertiliser causes growth?", agents=["scientific_critic"])
    )
    v2 = co.get(hedged.id)
    assert not any(x["kind"] == "tool_proposed" for x in v2["events"])
    rig.db.close()


# ---- 8. base install -------------------------------------------------------------------------


def test_reasoning_library_without_optional_packages(tmp_path: Path) -> None:
    script = textwrap.dedent(
        """
        import importlib.abc, json, sys
        class Block(importlib.abc.MetaPathFinder):
            def find_spec(self, name, path=None, target=None):
                if name.split(".")[0] in {"sympy", "mpmath", "numpy", "scipy", "pint"}:
                    raise ImportError("blocked: " + name)
        sys.meta_path.insert(0, Block())
        from vector.discovery import project, semantics, causal, compete, critic, refine, report
        from vector.discovery.spec import DiscoverySpec
        st = project.build(DiscoverySpec.model_validate(json.loads(sys.argv[1])), available=set())
        f = semantics.understand("كلما زادت درجة الحرارة زاد المردود")
        assert f["relationships"]
        assert st["causal"]["pairs"]
        c = compete.compare(st, [h["id"] for h in st["hypotheses"][:3]])
        k = critic.critique(st, st["causal"])
        new, _ = refine.refine(st, st["hypotheses"][0]["id"], changes={"conditions": "x"},
                               reason="r", actor="user:owner", at="t")
        md = report.markdown(report.build(st, project_id="p", generated_at="t"))
        assert "Scientific reasoning" in md
        print("ok", len(c["pairs"]), k["verdict"])
        """
    )
    out = subprocess.run(  # noqa: S603
        [sys.executable, "-c", script, json.dumps(spec_dict())],
        capture_output=True,
        text=True,
        timeout=120,
        cwd=tmp_path,
    )
    assert out.returncode == 0, out.stderr[-2000:]
    assert out.stdout.startswith("ok")


def test_model_understanding_and_critique_validators() -> None:
    text = "Higher temperature increases the reaction yield."
    raw = json.dumps(
        {
            "variables": [
                {"label": "temperature", "role": "factor"},
                {"label": "dark matter", "role": "factor"},  # not in the text
            ],
            "relationships": [
                {
                    "source": "temperature",
                    "target": "reaction yield",
                    "direction": "increase",
                    "claim_type": "causal",
                    "asserted_as": "observation",
                },
                {"source": "dark matter", "target": "reaction yield"},
            ],
            "ambiguities": [{"kind": "range", "text": "the temperature range is not stated"}],
        }
    )
    u = modelassist.parse_understanding("```json\n" + raw + "\n```", text)
    assert [v["label"] for v in u["variables"]] == ["temperature"]
    assert len(u["relationships"]) == 1 and u["relationships"][0]["direction"] == "increase"
    assert len(u["rejected"]) == 2  # the ungrounded variable and its relationship
    assert u["ambiguities"][0]["origin"] == "model"
    st = build()
    crit = modelassist.parse_critique(
        json.dumps(
            {
                "criticisms": [
                    {
                        "category": "alternative_explanation",
                        "severity": "medium",
                        "target": "H1",
                        "message": "catalyst ageing could explain the trend",
                    },
                    {"category": "vibes", "severity": "high", "target": "H1", "message": "x"},
                    {"category": "scope", "severity": "low", "target": "H999", "message": "y"},
                ]
            }
        ),
        st,
    )
    assert [c["target"] for c in crit] == ["H1"]
    merged = critic.merge_model(critic.critique(st, st["causal"]), crit)
    assert [c for c in merged["criticisms"] if c["origin"] == "model"]
    for bad in ('{"criticisms": "no"}', json.dumps({"criticisms": [{"category": "vibes"}]})):
        with pytest.raises(modelassist.ModelOutputError):
            modelassist.parse_critique(bad, st)
    assert "Return" in modelassist.prompt("critique", state=st, language="en")
    assert "- bad thing" in modelassist.repair_prompt(["bad thing"])
