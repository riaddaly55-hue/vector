"""Discovery & Innovation Engine V0 (Day 17). Offline and deterministic.

Library tests drive ``vector.discovery`` directly (and interpret synthetic tool records).
Integration tests go through the tool service, Guardian, the computation worker and SQLite:
every calculation an investigation makes is a nested, separately authorized tool call.
Simulation and symbolic-equivalence tests need SciPy/SymPy and skip without them; the
base-install test blocks every optional package.
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import textwrap
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from tests.test_core import make_rig
from tests.test_research import QUESTION, add_project, make
from tests.test_tools import make_env
from vector.api.app import planning_tools
from vector.discovery import (
    LOCAL_NOVELTY,
    NOT_A_DISCOVERY,
    TOOL_IDS,
    knowledge,
    lifecycle,
    project,
    report,
)
from vector.discovery import contradictions as contra
from vector.discovery import evaluate as ev_mod
from vector.discovery import evidence as evid
from vector.discovery import gaps as gaps_mod
from vector.discovery.investigate import Planner
from vector.discovery.spec import DiscoverySpec, KnowledgeItem
from vector.discovery.understand import draft_spec, is_discovery_request, language
from vector.persistence import Database
from vector.persistence.models import (
    ResearchEvidenceRow,
    ResearchItemRow,
    ResearchProjectRow,
    ResearchRunRow,
    ResearchSourceRow,
    ResearchStageRow,
)
from vector.scientific import ComputeEngine
from vector.scientific import availability as avail
from vector.scientific.ops.statistics import NO_SCIPY
from vector.tools import ComputeService, DiscoveryService, EngineeringService, ToolContext
from vector.tools.models import ToolError

MIGRATIONS = Path(__file__).resolve().parents[1] / "src/vector/persistence/migrations"
HAS_NUM = avail.installed("numpy") and avail.installed("scipy")
HAS_SYMPY = avail.installed("sympy")
needs_scipy = pytest.mark.skipif(not HAS_NUM, reason="optional extra 'numerical' missing")
needs_sympy = pytest.mark.skipif(not HAS_SYMPY, reason="optional extra 'symbolic' missing")
USER = [{"source": "user"}]
ALL_TOOLS = {
    "science.statistics",
    "science.evaluate_model",
    "math.equivalent",
    "science.simulate_ode",
    "engineering.analyze",
    "programming.inspect_project",
}


def spec_dict(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "objective": "Why does catalyst yield vary with temperature?",
        "domain": "chemistry",
        "knowledge": [
            {
                "id": "K1",
                "kind": "source_supported",
                "statement": "yield increases with temperature",
                "variables": ["temperature", "yield_"],
                "conditions": "pH 7",
                "provenance": [{"source": "user", "ref": "Smith 2020, table 2"}],
            },
            {
                "id": "K2",
                "kind": "source_supported",
                "statement": "yield decreases with temperature",
                "variables": ["temperature", "yield_"],
                "conditions": "pH 4",
                "provenance": [{"source": "research_evidence", "ref": "ev-1"}],
            },
            {
                "id": "K3",
                "kind": "assumption",
                "statement": "pressure is constant",
                "variables": ["pressure"],
                "provenance": USER,
            },
            {
                "id": "K4",
                "kind": "established",
                "statement": "the rate constant was measured",
                "measurements": [{"quantity": "k", "value": 2.0, "uncertainty": 0.1}],
                "provenance": USER,
            },
            {
                "id": "K5",
                "kind": "source_supported",
                "statement": "a second rate constant value",
                "measurements": [{"quantity": "k", "value": 3.0, "uncertainty": 0.1}],
                "provenance": [{"source": "user", "ref": "Lee 2019"}],
            },
            {
                "id": "K6",
                "kind": "unknown",
                "statement": "the activation energy Ea is unknown",
                "variables": ["Ea"],
                "provenance": USER,
            },
            {
                "id": "K7",
                "kind": "hypothesis",
                "statement": "a side reaction consumes product",
                "provenance": USER,
            },
            {
                "id": "K8",
                "kind": "derived",
                "statement": "yield is limited by pressure",
                "variables": ["pressure", "yield_"],
                "derived_from": ["K3"],
                "provenance": USER,
            },
        ],
        "open_questions": [
            {
                "id": "Q1",
                "text": "Does stirring affect yield_?",
                "variables": ["stirring", "yield_"],
            }
        ],
        "models": [
            {
                "id": "M1",
                "name": "linear",
                "target": "yield_",
                "expression": "a*temperature + b",
                "parameters": {"a": 0.5, "b": 1},
                "limitations": ["valid between 20 and 80 C only"],
                "provenance": USER,
            },
            {
                "id": "M2",
                "name": "quadratic",
                "target": "yield_",
                "expression": "c*temperature^2",
                "parameters": {"c": 0.01},
                "provenance": USER,
            },
        ],
        "datasets": [
            {
                "id": "D1",
                "name": "lab series",
                "columns": {
                    "temperature": [20, 30, 40, 50, 60, 70],
                    "yield_": [11, 16, 21, 26, 31, 36],
                    "stirring": [1, 2, 3, 4, 5, 6],
                },
                "provenance": [{"source": "user", "note": "lab notebook p. 12"}],
            }
        ],
    }
    base.update(over)
    return base


def build(**over: Any) -> dict[str, Any]:
    return project.build(DiscoverySpec.model_validate(spec_dict(**over)), available=ALL_TOOLS)


def hyp(state: dict[str, Any], text: str) -> dict[str, Any]:
    return next(h for h in state["hypotheses"] if text in h["statement"])


# ---- specification -----------------------------------------------------------------------------


def test_spec_validation_and_epistemic_kinds() -> None:
    s = DiscoverySpec.model_validate(spec_dict())
    assert s.schema_version == "discovery.problem.v0"
    kinds = {k.kind for k in s.knowledge}
    assert kinds == {
        "established",
        "source_supported",
        "derived",
        "assumption",
        "hypothesis",
        "unknown",
    }

    def bad(item: dict[str, Any]) -> str:
        with pytest.raises(ValidationError) as exc:
            KnowledgeItem.model_validate(item)
        return str(exc.value)

    assert "needs the user" in bad(
        {"id": "K9", "kind": "established", "statement": "x", "provenance": [{"source": "memory"}]}
    )
    assert "cited source" in bad(
        {"id": "K9", "kind": "source_supported", "statement": "x", "provenance": USER}
    )
    assert "derived_from" in bad(
        {"id": "K9", "kind": "derived", "statement": "x", "provenance": USER}
    )
    assert "provenance" in bad({"id": "K9", "kind": "assumption", "statement": "x"})
    # a memory the user confirmed may establish an item; a model claim may not
    ok = KnowledgeItem.model_validate(
        {
            "id": "K9",
            "kind": "established",
            "statement": "x",
            "provenance": [{"source": "memory", "ref": "m1", "epistemic": "user_confirmed"}],
        }
    )
    assert ok.kind == "established"
    assert "needs the user" in bad(
        {
            "id": "K9",
            "kind": "established",
            "statement": "x",
            "provenance": [{"source": "memory", "ref": "m1", "epistemic": "model_claim"}],
        }
    )
    for over, msg in (
        ({"schema_version": "discovery.problem.v9"}, "discovery.problem.v0"),
        ({"run": "rm -rf /"}, "Extra inputs"),
        ({"knowledge": [spec_dict()["knowledge"][0]] * 2}, "duplicate ids"),
        (
            {
                "knowledge": [
                    {**spec_dict()["knowledge"][7], "derived_from": ["K99"]},
                ]
            },
            "unknown items",
        ),
        (
            {
                "datasets": [
                    {
                        "id": "D1",
                        "name": "x",
                        "columns": {"a": [1, 2], "b": [1]},
                        "provenance": USER,
                    }
                ]
            },
            "same length",
        ),
        (
            {
                "models": [
                    {
                        "id": "M1",
                        "name": "ode",
                        "kind": "ode",
                        "target": "x",
                        "equations": {"x": "-x"},
                        "provenance": USER,
                    }
                ]
            },
            "initial values missing",
        ),
        ({"knowledge": [{**spec_dict()["knowledge"][0], "variables": ["2bad"]}]}, "identifier"),
    ):
        with pytest.raises(ValidationError) as exc:
            DiscoverySpec.model_validate(spec_dict(**over))
        assert msg in str(exc.value), (over, str(exc.value)[:300])


def test_knowledge_map_preserves_provenance_and_layers() -> None:
    s = DiscoverySpec.model_validate(spec_dict())
    k = knowledge.build(s)
    assert k["layers"]["established"] == ["K4"] and k["layers"]["hypothesis"] == ["K7"]
    items = {i["id"]: i for i in k["items"]}
    assert items["K1"]["provenance"] == [
        {"source": "user", "ref": "Smith 2020, table 2", "note": ""}
    ]
    assert items["K2"]["provenance"][0]["source"] == "research_evidence"
    assert items["K6"]["variables"] == ["Ea"]  # declared
    assert "temperature" in k["variables"] and k["variables"]["k"]["measured_in"] == ["K4", "K5"]
    assert k["variables"]["yield_"]["models"] == ["M1", "M2"]
    rel = {tuple(r["variables"]): r for r in k["relations"]}
    assert rel[("temperature", "yield_")]["quantitatively_covered"] is True
    assert rel[("pressure", "yield_")]["quantitatively_covered"] is False
    assert k["coverage"]["by_kind"]["source_supported"] == 3
    assert set(k["coverage"]["unsupported_variables"]) == {"Ea", "stirring"}
    assert "outside this project" in k["note"]


def test_contradiction_identification() -> None:
    s = DiscoverySpec.model_validate(spec_dict())
    k = knowledge.build(s)
    cs = contra.find(s, k)
    by_basis = {c["basis"]: c for c in cs}
    assert by_basis["opposite_direction"]["items"] == ["K1", "K2"]
    assert by_basis["opposite_direction"]["severity"] == "direct"
    m = by_basis["measurement_disagreement"]
    assert m["items"] == ["K4", "K5"] and "combined standard uncertainties" in m["detail"]
    assert m["provenance"]  # both items' provenance travels with it
    # effect vs null, and different units are never compared
    s2 = DiscoverySpec.model_validate(
        spec_dict(
            knowledge=[
                {
                    "id": "K1",
                    "kind": "source_supported",
                    "statement": "x increases y",
                    "variables": ["x", "y"],
                    "provenance": [{"source": "user", "ref": "A"}],
                },
                {
                    "id": "K2",
                    "kind": "assumption",
                    "statement": "x has no effect on y",
                    "variables": ["x", "y"],
                    "provenance": USER,
                },
                {
                    "id": "K3",
                    "kind": "established",
                    "statement": "length",
                    "measurements": [{"quantity": "L", "value": 1, "unit": "m"}],
                    "provenance": USER,
                },
                {
                    "id": "K4",
                    "kind": "established",
                    "statement": "length",
                    "measurements": [{"quantity": "L", "value": 100, "unit": "cm"}],
                    "provenance": USER,
                },
            ],
            models=[],
        )
    )
    cs2 = contra.find(s2, knowledge.build(s2))
    assert [(c["basis"], c["severity"]) for c in cs2] == [("effect_vs_null", "partial")]


def test_gap_detection_with_provenance_and_local_novelty() -> None:
    st = build()
    kinds = {g["kind"] for g in st["gaps"]}
    assert kinds == set(gaps_mod.KINDS)  # all seven kinds are detected on this problem
    for g in st["gaps"]:
        assert g["novelty"] == "local_only" and g["basis"]
        assert g["provenance"] or g["items"] or g["models"], g
    unanswered = next(g for g in st["gaps"] if g["kind"] == "unanswered_question")
    assert unanswered["question"] == "Q1" and unanswered["provenance"][0]["source"] == "user"
    weak = next(g for g in st["gaps"] if g["kind"] == "weak_assumption" and "K3" in g["items"])
    assert "K8" in weak["items"]  # K8 is derived from the assumption
    insufficient = [g for g in st["gaps"] if g["kind"] == "insufficient_evidence"]
    assert any("unsupported premises" in g["statement"] for g in insufficient)
    missing = next(g for g in st["gaps"] if g["kind"] == "missing_measurement")
    assert missing["variables"] == ["Ea"]
    # imported research gaps keep their provenance and map to the local kinds
    s = DiscoverySpec.model_validate(spec_dict())
    k = knowledge.build(s)
    imported = gaps_mod.find(
        s,
        k,
        [],
        [
            {
                "kind": "missing_corroboration",
                "statement": "only one source",
                "provenance": [{"source": "research_gap", "ref": "gap1"}],
            }
        ],
    )
    g = next(g for g in imported if g.get("imported"))
    assert g["kind"] == "insufficient_evidence" and g["provenance"][0]["ref"] == "gap1"
    assert "not claimed to be globally new" in LOCAL_NOVELTY


def test_multiple_competing_hypotheses_without_consensus() -> None:
    st = build()
    hs = st["hypotheses"]
    assert all(h["status"] == "proposed" and "not a finding" in h["label"] for h in hs)
    conflict = [h for h in hs if h["group"] == hyp({"hypotheses": hs}, "K1 is correct")["group"]]
    assert len(conflict) == 4  # K1 holds / K2 holds / moderator / artifact
    group = conflict[0]["group"]
    for h in conflict:
        assert h["group"] == group and set(h["competing_with"]) == {
            x["id"] for x in conflict if x is not h
        }
    moderator = hyp(st, "Both K1 and K2 hold")
    assert moderator["supporting"] == [] and moderator["compatible_with"] == ["K1", "K2"]
    rel = [h for h in hs if h["rule"] == "relationship_direction" and "stirring" in h["statement"]]
    assert sorted(h["predictions"][0]["expected"] for h in rel) == ["negative", "none", "positive"]
    models = [h for h in hs if h["rule"] == "competing_models"]
    assert {tuple(h["models"]) for h in models} == {("M1",), ("M2",), ("M1", "M2")}
    assert any(n["kind"] == "missing_measurement" for n in st["not_generated"])
    text = " ".join(h["statement"] for h in hs).lower()
    for word in ("breakthrough", "discovered", " proven", "we found", "novel"):
        assert word not in text
    # the group stays open: ranking never declares a winner
    for g in st["ranking"]["groups"].values():
        assert g["resolved"] is False


def test_hypothesis_never_silently_becomes_a_fact() -> None:
    st = build()
    kinds = {k["id"]: k["kind"] for k in st["spec"]["knowledge"]}
    assert kinds["K7"] == "hypothesis" and kinds["K3"] == "assumption"
    rep = report.build(st, project_id="p", generated_at="t")
    facts = {f["id"] for f in rep["sections"]["known_facts"]}
    assert facts == {"K1", "K2", "K4", "K5", "K8"}  # no assumption, hypothesis or unknown
    assert rep["sections"]["conclusions_and_limitations"]["findings"] == []
    assert rep["sections"]["conclusions_and_limitations"]["statement"].startswith(
        "No breakthrough or discovery is claimed"
    )


def test_evaluation_criteria_and_heuristic_ranking() -> None:
    st = build()
    e = st["evaluations"]["H1"]
    assert e["is_probability"] is False and "not a calibrated probability" in e["method"]
    assert [c["criterion"] for c in e["criteria"]] == list(ev_mod.WEIGHTS)
    assert e["cost"]["assessed"] is False
    assert all(c["basis"] for c in e["criteria"])
    assert 0 <= e["heuristic_score"] <= e["max_score"] == ev_mod.MAX_SCORE
    assert st["evaluations"][hyp(st, "Both K1 and K2")["id"]]["classification"] == "speculative"
    k4 = st["evaluations"][hyp(st, "K4 is correct")["id"]]
    lv = {c["criterion"]: c["level"] for c in k4["criteria"]}
    assert lv["evidence_strength"] == "strong" and lv["contradicting_evidence"] == "some"
    k5 = st["evaluations"][hyp(st, "K5 is correct")["id"]]
    assert k5["classification"] == "contested"  # conflicts with the established K4
    # equal scores share a rank; a tie at the top is reported, not broken
    rel = [h["id"] for h in st["hypotheses"] if "stirring" in h["statement"]]
    grp = st["ranking"]["groups"][hyp(st, "stirring")["group"]]
    scores = {r["hypothesis"]: r["heuristic_score"] for r in grp["ranking"]}
    if len({scores[i] for i in rel}) == 1:
        assert grp["state"] == "tied_at_top"
    # costs are reported only from supplied data
    costed = build(costs=[{"method": "computation", "value": 2, "unit": "CPU-s", "source": "lab"}])
    c = costed["evaluations"]["H1"]["cost"]
    assert c["assessed"] is True and c["totals"].get("CPU-s", 0) > 0
    assert c["basis"].startswith("sum of the per-method costs")


def test_testability_and_investigation_planning() -> None:
    s = DiscoverySpec.model_validate(spec_dict())
    st = build()
    plan = st["plans"][hyp(st, "yield_ increases as stirring")["id"]]
    [stat] = [x for x in plan["steps"] if x["method"] == "statistics"]
    assert stat["tool"] == "science.statistics" and stat["executable"] is True
    assert stat["args"]["analysis"] == "correlation" and stat["agent"] == "data_analysis"
    assert "r > 0" in stat["supports_if"] and plan["executed"] is False
    assert plan["testable_by_computation"] is True
    # without the tool (base install) the step is planned but not executable
    limited = Planner(s, st["knowledge_map"], available=set()).plan(
        hyp(st, "yield_ increases as stirring")
    )
    assert limited["steps"][0]["executable"] is False and "scientific extra" in str(
        limited["steps"][0]["reason"]
    )
    # the specification may restrict capabilities
    restricted = Planner(
        DiscoverySpec.model_validate(spec_dict(capabilities=["science.evaluate_model"])),
        st["knowledge_map"],
        ALL_TOOLS,
    ).plan(hyp(st, "yield_ increases as stirring"))
    assert "not among the capabilities" in str(restricted["steps"][0]["reason"])
    # no data: evidence requests that are never executed
    p = st["plans"][hyp(st, "assumption holds")["id"]]
    assert all(not x["executable"] for x in p["steps"]) and p["evidence_needed"]
    assert all(x["tool"] is None for x in p["steps"])
    lit = [
        x
        for x in st["plans"][hyp(st, "K1 replicates")["id"]]["steps"]
        if x["method"] == "literature"
    ]
    assert lit and lit[0]["proposed_tool"] == "research.start" and not lit[0]["executable"]
    # model fit: model evaluation with the dataset's rows and the model's parameters
    fit = st["plans"][hyp(st, "linear (M1)")["id"]]
    ev_step = next(x for x in fit["steps"] if x["method"] == "model_evaluation")
    assert ev_step["args"]["definitions"] == [{"name": "vpred", "expression": "a*temperature + b"}]
    assert ev_step["args"]["cases"][0]["values"] == {"a": 0.5, "b": 1, "temperature": 20.0}
    assert ev_step["observed"]["D1_r0"] == 11.0
    eq = next(x for x in fit["steps"] if x["method"] == "symbolic_equivalence")
    assert eq["args"]["left"] == "(0.5)*temperature + (1.0)" and eq["agent"] == "mathematics"
    # measurement disagreement: a context calculation of its size, plus a measurement request
    art = st["plans"][hyp(st, "between K4 and K5 is an artifact")["id"]]
    calc = next(x for x in art["steps"] if x["method"] == "calculation")
    assert calc["role"] == "context" and calc["args"]["cases"][0]["values"]["va"] == 2.0


def _stat(
    r: float, p: float | None = 0.001, status: str = "numerically_verified"
) -> dict[str, Any]:
    return {
        "execution_id": "x1",
        "status": "completed",
        "output": {
            "computation_id": "c1",
            "verification": {"status": status},
            "result": {
                "descriptive": {"pearson_r": r, "spearman_rho": r, "n_pairs": 6},
                # without SciPy the statistics tool returns a note string, not a dict
                "inference": {"pearson_p_value": p} if p is not None else NO_SCIPY,
            },
        },
    }


def test_evidence_interpretation_rules() -> None:
    st = build()
    pos = hyp(st, "yield_ increases as stirring")
    step = next(x for x in st["plans"][pos["id"]]["steps"] if x["method"] == "statistics")
    step = {**step, "id": "S1"}
    assert evid.interpret(step, _stat(0.9))["outcome"] == "supports"
    assert evid.interpret(step, _stat(-0.9))["outcome"] == "contradicts"
    assert evid.interpret(step, _stat(0.1))["outcome"] == "inconclusive"
    weak = evid.interpret(step, _stat(0.9, p=0.4))
    assert weak["outcome"] == "inconclusive"
    no_p = evid.interpret(step, _stat(0.9, p=None, status="computed"))
    assert no_p["outcome"] == "supports" and "not independently verified" in no_p["basis"]
    failed = evid.interpret(
        step, {"execution_id": "x", "status": "refused", "error": {"code": "guardian_denied"}}
    )
    assert failed["outcome"] == "failed" and "guardian_denied" in failed["basis"]
    assert all(e["computational"] and "real-world truth" in e["note"] for e in (weak, no_p, failed))
    fit_step = next(
        x
        for x in st["plans"][hyp(st, "linear (M1)")["id"]]["steps"]
        if x["method"] == "model_evaluation"
    )
    fit_step = {**fit_step, "id": "S2"}
    good = {
        "status": "completed",
        "output": {
            "verification": {"status": "numerically_verified"},
            "result": {
                "cases": [
                    {"id": cid, "values": {"vpred": obs}}
                    for cid, obs in fit_step["observed"].items()
                ]
            },
        },
    }
    r = evid.interpret(fit_step, good)
    assert r["outcome"] == "supports" and r["values"]["share_within"] == 1.0
    bad = {
        "status": "completed",
        "output": {
            "verification": {"status": "numerically_verified"},
            "result": {
                "cases": [
                    {"id": cid, "values": {"vpred": obs * 2}}
                    for cid, obs in fit_step["observed"].items()
                ]
            },
        },
    }
    assert evid.interpret(fit_step, bad)["outcome"] == "contradicts"
    eq_step = next(
        x
        for x in st["plans"][hyp(st, "linear (M1)")["id"]]["steps"]
        if x["method"] == "symbolic_equivalence"
    )
    same = {
        "status": "completed",
        "output": {
            "verification": {"status": "symbolically_verified"},
            "result": {"equivalent": True},
        },
    }
    assert evid.interpret({**eq_step, "id": "S3"}, same)["outcome"] == "contradicts"


def test_lifecycle_transitions_and_verification_failures() -> None:
    h = {"id": "H1", "status": "proposed"}
    at = "2026-12-04T00:00:00Z"

    def refused(target: str, **kw: Any) -> lifecycle.TransitionRefused:
        args: dict[str, Any] = {
            "actor": "agent:scientific",
            "evidence": [],
            "has_plan": True,
            "at": at,
        }
        args.update(kw)
        with pytest.raises(lifecycle.TransitionRefused) as exc:
            lifecycle.transition(h, target, **args)
        return exc.value

    assert refused("supported").code == "transition_not_allowed"
    assert refused("under_investigation", has_plan=False).code == "verification_failed"
    t = lifecycle.transition(
        h, "under_investigation", actor="agent:x", evidence=[], has_plan=True, at=at
    )
    assert t["from"] == "proposed" and t["checks"][0]["passed"]
    h["status"] = "under_investigation"
    unverified = {
        "id": "E1",
        "outcome": "supports",
        "computational": True,
        "tool_status": "completed",
        "verification_status": "computed",
    }
    assert refused("supported", evidence=[unverified]).code == "verification_failed"
    verified = {**unverified, "id": "E2", "verification_status": "numerically_verified"}
    against = {**verified, "id": "E3", "outcome": "contradicts"}
    r = refused("supported", evidence=[verified, against])
    assert r.code == "verification_failed" and "inconclusive" in r.message
    t = lifecycle.transition(
        h, "supported", actor="agent:x", evidence=[verified], has_plan=True, at=at
    )
    assert t["evidence"] == ["E2"]
    h["status"] = "supported"
    # confirmation: user only, scope, limitations, non-computational evidence
    assert refused("confirmed_in_scope", evidence=[verified]).code == "user_decision_required"
    no_scope = refused("confirmed_in_scope", actor="user:owner", evidence=[verified])
    assert no_scope.code == "verification_failed"
    comp_only = refused(
        "confirmed_in_scope",
        actor="user:owner",
        evidence=[verified],
        scope="20-80 C, pH 7",
        limitations=["one catalyst"],
    )
    assert comp_only.code == "computational_only" and "real-world truth" in comp_only.message
    measured = {"id": "E4", "outcome": "supports", "computational": False, "source": "measurement"}
    t = lifecycle.transition(
        h,
        "confirmed_in_scope",
        actor="user:owner",
        evidence=[verified, measured],
        has_plan=True,
        scope="20-80 C",
        limitations=["one catalyst"],
        at=at,
    )
    assert t["scope"] == "20-80 C" and t["limitations"] == ["one catalyst"]
    h["status"] = "confirmed_in_scope"
    # only the user may re-open; rejection needs the user and a reason
    assert refused("under_investigation").code == "user_decision_required"
    h["status"] = "inconclusive"
    assert refused("rejected").code == "user_decision_required"
    assert refused("rejected", actor="user:owner").code == "verification_failed"
    assert refused("contradicted").code == "verification_failed"
    with pytest.raises(lifecycle.TransitionRefused):
        lifecycle.transition(h, "nonsense", actor="user:owner", evidence=[], has_plan=True, at=at)


def test_report_sections_and_arabic_handling() -> None:
    st = build()
    rep = report.build(st, project_id="p1", generated_at="t")
    assert tuple(rep["sections"]) == report.SECTIONS and len(report.SECTIONS) == 14
    md = report.markdown(rep)
    for title in report.TITLES["en"].values():
        assert f"## {title}" in md
    assert "[hypothesis: proposed]" in md and "[recorded: established]" in md
    assert "not a calibrated probability" in md
    ar = build(
        objective="ما الذي يفسر تغير المردود مع درجة الحرارة؟",
        language="ar",
        knowledge=[
            {
                "id": "K1",
                "kind": "source_supported",
                "statement": "زيادة temperature تؤدي إلى ارتفاع yield_",
                "provenance": [{"source": "user", "ref": "مرجع ١"}],
            },
            {
                "id": "K2",
                "kind": "source_supported",
                "statement": "انخفاض yield_ عند temperature المرتفعة",
                "provenance": [{"source": "user", "ref": "مرجع ٢"}],
            },
        ],
        open_questions=[],
    )
    items = {i["id"]: i for i in ar["knowledge_map"]["items"]}
    assert items["K1"]["polarity"] == "increase" and items["K2"]["polarity"] == "decrease"
    assert set(items["K1"]["variables"]) == {"temperature", "yield_"}  # found in the text
    assert any(c["basis"] == "opposite_direction" for c in ar["contradictions"])
    md_ar = report.markdown(report.build(ar, project_id="p", generated_at="t"))
    assert "## الفرضيات المتنافسة" in md_ar and "## الفجوات المعرفية" in md_ar
    assert language("ما الذي يفسر هذه الظاهرة؟") == "ar" and language("why?") == "en"
    assert is_discovery_request("Generate competing hypotheses for this anomaly")
    assert is_discovery_request("ما هي الفجوات المعرفية في هذا المجال")
    assert not is_discovery_request("solve x^2 = 4")
    d = draft_spec("ما الذي يفسر هذه الظاهرة؟")
    assert d["language"] == "ar" and d["knowledge"] == [] and d["open_questions"][0]["id"] == "Q1"
    DiscoverySpec.model_validate(d)


def test_add_knowledge_keeps_hypotheses_and_regenerate_appends() -> None:
    st = build()
    n = len(st["hypotheses"])
    ids = [h["id"] for h in st["hypotheses"]]
    item = KnowledgeItem.model_validate(
        {
            "id": "K20",
            "kind": "source_supported",
            "statement": "stirring increases yield_",
            "variables": ["stirring", "yield_"],
            "provenance": [{"source": "user", "ref": "R"}],
        }
    )
    target = hyp(st, "yield_ increases as stirring")["id"]
    rec = project.add_knowledge(
        st,
        item,
        available=ALL_TOOLS,
        evidence={
            "hypothesis": target,
            "outcome": "supports",
            "source": "source",
            "actor": "user:owner",
            "id": "E1",
        },
    )
    assert rec is not None and rec["computational"] is False and rec["item"] == "K20"
    assert [h["id"] for h in st["hypotheses"]] == ids and "K20" in hyp(
        st, "yield_ increases as stirring"
    )["supporting"]
    assert any(i["id"] == "K20" for i in st["knowledge_map"]["items"])
    with pytest.raises(ValueError):
        project.add_knowledge(st, item, available=ALL_TOOLS)  # duplicate id is re-validated
    added = project.regenerate(st, ALL_TOOLS)
    assert [h["id"] for h in st["hypotheses"][:n]] == ids  # existing ids are never renumbered
    assert all(int(a[1:]) > n for a in added)


# ---- integration: tools, Guardian, worker, persistence ----------------------------------------


def disc_env(tmp: Path, db: Database | None = None, *, memory: Any = None) -> Any:
    e = make_env(tmp, db=db)
    eng = EngineeringService(e.db)
    svc = DiscoveryService(e.db, memory=memory)
    e.svc.base = ToolContext(
        workspace=e.svc.base.workspace,
        compute=ComputeService(e.db, ComputeEngine()),
        engineering=eng,
        discovery=svc,
    )
    eng.tools = e.svc
    svc.tools = e.svc
    return e, svc


def test_tools_go_through_guardian_and_persist(tmp_path: Path) -> None:
    e, svc = disc_env(tmp_path)
    defs = {t.definition.id: t.definition for t in e.registry.list()}
    ids = [*TOOL_IDS, "discovery.update_status"]
    assert set(ids) <= set(defs) and len(ids) == 11
    for tid in ids:
        d = defs[tid]
        assert d.category == "discovery" and d.risk == 0
        assert d.required_capabilities == ("discovery.analysis",)
        assert d.input_schema["additionalProperties"] is False
    bad = e.run("discovery.start", {"spec": spec_dict(), "exec": "ls"})
    assert bad.status == "refused" and bad.error["code"] == "invalid_arguments"
    rec = e.run("discovery.start", {"spec": spec_dict()})
    assert rec.status == "completed", rec.error
    out = rec.result["output"]
    did = out["discovery_id"]
    assert out["overview"]["gaps"] > 0 and NOT_A_DISCOVERY in out["text"]
    row = svc.require(did)
    assert row.execution_id == rec.id and row.actor == "agent:research" and row.version == 1
    d = e.svc.deliverable(rec.id)
    assert d["discovery"]["hypotheses_are_findings"] is False and d["trust"] == "untrusted"
    for tid, args in (
        ("discovery.map_knowledge", {"discovery_id": did}),
        ("discovery.find_gaps", {"discovery_id": did, "kinds": ["weak_assumption"]}),
        ("discovery.evaluate_hypothesis", {"discovery_id": did, "hypothesis": "H1"}),
        ("discovery.plan_investigation", {"discovery_id": did, "hypothesis": "H1"}),
        ("discovery.inspect", {"discovery_id": did, "section": "plans", "hypothesis": "H1"}),
        ("discovery.inspect", {"discovery_id": did, "section": "gaps"}),
        ("discovery.report", {"discovery_id": did, "format": "json"}),
        ("discovery.generate_hypotheses", {"discovery_id": did}),
    ):
        r = e.run(tid, args)
        assert r.status == "completed", (tid, r.error)
    gaps = e.run("discovery.find_gaps", {"discovery_id": did, "kinds": ["weak_assumption"]})
    out = gaps.result["output"]
    assert out["novelty"] == "local_only" and {g["kind"] for g in out["gaps"]} == {
        "weak_assumption"
    }
    ev = e.run("discovery.evaluate_hypothesis", {"discovery_id": did, "hypothesis": "H1"})
    assert ev.result["output"]["is_probability"] is False
    missing = e.run("discovery.evaluate_hypothesis", {"discovery_id": did, "hypothesis": "H999"})
    assert missing.status == "failed" and missing.error["code"] == "not_found"
    # user-only actions refuse agents
    k = e.run(
        "discovery.add_knowledge",
        {
            "discovery_id": did,
            "item": {"id": "K30", "kind": "assumption", "statement": "x", "provenance": USER},
        },
    )
    assert k.status == "failed" and k.error["code"] == "forbidden"
    rej = e.run(
        "discovery.update_status",
        {"discovery_id": did, "hypothesis": "H1", "status": "rejected", "reason": "no"},
    )
    assert rej.status == "failed" and rej.error["code"] == "user_decision_required"
    actions = [r.action for r in e.guardian.audit.recent(200)]
    assert "execute:discovery.start" in actions and "execute:discovery.find_gaps" in actions
    assert e.guardian.audit.verify().ok
    e.registry.set_enabled("discovery.report", False, actor="user:owner")
    off = e.run("discovery.report", {"discovery_id": did})
    assert off.status == "refused" and off.error["code"] == "tool_disabled"
    e.db.close()
    db = Database.open(tmp_path / "tools.db")  # after a restart
    again = DiscoveryService(db)
    assert again.get(did) is not None and [r.id for r in again.list()] == [did]
    db.close()


def test_investigation_runs_nested_guardian_checked_computations(tmp_path: Path) -> None:
    e, svc = disc_env(tmp_path)
    did = e.run("discovery.start", {"spec": spec_dict()}, actor="user:owner").result["output"][
        "discovery_id"
    ]
    st = svc.require(did).state
    target = hyp(st, "yield_ increases as stirring")["id"]
    rec = e.run(
        "discovery.investigate",
        {"discovery_id": did, "hypothesis": target},
        actor="user:owner",
    )
    assert rec.status == "completed", rec.error
    out = rec.result["output"]
    assert out["status"] == "under_investigation"
    [stat] = [x for x in out["evidence"] if x["method"] == "statistics"]
    assert stat["outcome"] == "supports" and stat["values"]["pearson_r"] == pytest.approx(1.0)
    child = e.svc.get_record(stat["execution_id"])
    assert child is not None and child.tool_id == "science.statistics"
    assert child.origin["parent_execution"] == rec.id and child.origin["hypothesis"] == target
    assert child.actor == "user:owner"
    comp = ComputeService(e.db).get(stat["computation_id"])
    assert comp is not None and comp.execution_id == child.id
    actions = [r.action for r in e.guardian.audit.recent(200)]
    assert "authorize:tool:science.statistics" in " ".join(actions) or any(
        "science.statistics" in a for a in actions
    )
    # status changes are explicit and evidence-gated
    sup = e.run(
        "discovery.update_status",
        {"discovery_id": did, "hypothesis": target, "status": "supported"},
        actor="user:owner",
    )
    assert stat["verification_status"] in evid.VERIFIED, stat
    assert sup.status == "completed", sup.error
    conf = e.run(
        "discovery.update_status",
        {
            "discovery_id": did,
            "hypothesis": target,
            "status": "confirmed_in_scope",
            "scope": "lab series D1",
            "limitations": ["six points"],
        },
        actor="user:owner",
    )
    assert conf.status == "failed" and conf.error["code"] == "computational_only"
    add = asyncio.run(
        e.svc.submit(
            "discovery.add_knowledge",
            {
                "discovery_id": did,
                "item": {
                    "id": "K40",
                    "kind": "established",
                    "statement": "stirring raised yield_ in the pilot plant",
                    "variables": ["stirring", "yield_"],
                    "provenance": [{"source": "user", "note": "pilot run 3"}],
                },
                "evidence_for": target,
                "outcome": "supports",
                "source": "measurement",
            },
            actor="user:owner",
        )
    )
    assert add.status == "completed", add.error
    conf = e.run(
        "discovery.update_status",
        {
            "discovery_id": did,
            "hypothesis": target,
            "status": "confirmed_in_scope",
            "scope": "lab series D1 and pilot run 3",
            "limitations": ["six points"],
        },
        actor="user:owner",
    )
    assert conf.status == "completed", conf.error
    rep = svc.report(did)
    [f] = rep["sections"]["conclusions_and_limitations"]["findings"]
    assert f["hypothesis"] == target and f["label"] == "verified"
    assert f["scope"] == "lab series D1 and pilot run 3"
    hist = svc.transitions(did)
    assert hist[0].from_status == "proposed" and hist[0].to_status == "under_investigation"
    assert all(t.record["checks"] for t in hist)
    # a step that cannot run is refused, with the reason
    no_data = hyp(st, "assumption holds")["id"]
    r2 = e.run(
        "discovery.investigate", {"discovery_id": did, "hypothesis": no_data}, actor="user:owner"
    )
    assert r2.status == "failed" and r2.error["code"] == "not_executable"
    # a disabled tool cannot be reached through discovery either
    e.registry.set_enabled("science.statistics", False, actor="user:owner")
    other = hyp(st, "yield_ decreases as stirring")["id"]
    r3 = e.run(
        "discovery.investigate", {"discovery_id": did, "hypothesis": other}, actor="user:owner"
    )
    assert r3.status == "failed" and r3.error["code"] == "not_executable"
    assert svc.require(did).state["hypotheses"][int(other[1:]) - 1]["status"] == "proposed"
    e.db.close()


def test_model_evaluation_and_concurrent_update_conflict(tmp_path: Path) -> None:
    e, svc = disc_env(tmp_path)
    did = e.run("discovery.start", {"spec": spec_dict()}, actor="user:owner").result["output"][
        "discovery_id"
    ]
    st = svc.require(did).state
    m1 = hyp(st, "linear (M1)")
    step = next(x for x in st["plans"][m1["id"]]["steps"] if x["method"] == "model_evaluation")
    rec = e.run(
        "discovery.investigate",
        {"discovery_id": did, "hypothesis": m1["id"], "steps": [step["id"]]},
        actor="user:owner",
    )
    assert rec.status == "completed", rec.error
    [ev] = rec.result["output"]["evidence"]
    assert ev["tool"] == "science.evaluate_model" and ev["outcome"] == "supports"
    assert ev["values"]["share_within"] == 1.0  # 0.5*T + 1 reproduces the series exactly
    stale = svc.require(did)
    svc.plan(did, m1["id"])  # someone else saved meanwhile
    with pytest.raises(ToolError) as exc:
        svc._save(stale, stale.state)
    assert exc.value.status == 409
    e.db.close()


@needs_scipy
def test_simulation_comparison_through_guardian(tmp_path: Path) -> None:
    e, svc = disc_env(tmp_path)
    t = [0, 1, 2, 3, 4]
    spec = spec_dict(
        objective="Does the concentration decay exponentially?",
        knowledge=[],
        open_questions=[],
        models=[
            {
                "id": "M1",
                "name": "first-order decay",
                "kind": "ode",
                "target": "x",
                "equations": {"x": "-k*x"},
                "initial": {"x": 1.0},
                "parameters": {"k": 0.5},
                "provenance": USER,
            }
        ],
        datasets=[
            {
                "id": "D1",
                "name": "series",
                "columns": {"t": t, "x": [1.0, 0.60653066, 0.36787944, 0.22313016, 0.13533528]},
                "provenance": USER,
            }
        ],
    )
    did = e.run("discovery.start", {"spec": spec}, actor="user:owner").result["output"][
        "discovery_id"
    ]
    st = svc.require(did).state
    h = hyp(st, "first-order decay (M1) describes x")
    sim = next(x for x in st["plans"][h["id"]]["steps"] if x["method"] == "simulation")
    assert sim["executable"] and sim["args"]["t_eval"] == [0.0, 1.0, 2.0, 3.0, 4.0]
    rec = e.run(
        "discovery.investigate", {"discovery_id": did, "hypothesis": h["id"]}, actor="user:owner"
    )
    assert rec.status == "completed", rec.error
    [ev] = rec.result["output"]["evidence"]
    assert ev["tool"] == "science.simulate_ode" and ev["outcome"] == "supports", ev
    assert "real-world truth" in ev["note"]
    child = e.svc.get_record(ev["execution_id"])
    assert child is not None and child.origin["parent_execution"] == rec.id
    none_h = hyp(st, "None of the candidate models")
    rec2 = e.run(
        "discovery.investigate",
        {"discovery_id": did, "hypothesis": none_h["id"]},
        actor="user:owner",
    )
    assert rec2.result["output"]["evidence"][0]["outcome"] == "contradicts"
    e.db.close()


@needs_sympy
def test_symbolic_model_comparison(tmp_path: Path) -> None:
    e, svc = disc_env(tmp_path)
    spec = spec_dict(
        models=[
            {
                "id": "M1",
                "name": "expanded",
                "target": "yield_",
                "expression": "a*temperature + a",
                "parameters": {"a": 2},
                "provenance": USER,
            },
            {
                "id": "M2",
                "name": "factored",
                "target": "yield_",
                "expression": "2*(temperature + 1)",
                "provenance": USER,
            },
        ]
    )
    did = e.run("discovery.start", {"spec": spec}, actor="user:owner").result["output"][
        "discovery_id"
    ]
    st = svc.require(did).state
    h = hyp(st, "expanded (M1)")
    step = next(x for x in st["plans"][h["id"]]["steps"] if x["method"] == "symbolic_equivalence")
    rec = e.run(
        "discovery.investigate",
        {"discovery_id": did, "hypothesis": h["id"], "steps": [step["id"]]},
        actor="user:owner",
    )
    [ev] = rec.result["output"]["evidence"]
    assert ev["tool"] == "math.equivalent" and ev["outcome"] == "contradicts"  # indistinguishable
    e.db.close()


def test_engineering_and_programming_integration(tmp_path: Path) -> None:
    from tests.test_engineering import ENERGY
    from vector.tools import ProgrammingService

    e, svc = disc_env(tmp_path)
    (e.ws / "proj").mkdir()
    (e.ws / "proj" / "main.py").write_text("def f(x):\n    return x + 1\n")
    e.svc.base = ToolContext(
        workspace=e.svc.base.workspace,
        compute=e.svc.base.compute,
        engineering=e.svc.base.engineering,
        programming=ProgrammingService(e.db),
        discovery=svc,
    )
    spec = spec_dict(domain="engineering", engineering_problem=ENERGY)
    did = e.run("discovery.start", {"spec": spec}, actor="user:owner").result["output"][
        "discovery_id"
    ]
    st = svc.require(did).state
    h = hyp(st, "linear (M1)")
    eng = next(x for x in st["plans"][h["id"]]["steps"] if x["method"] == "engineering_analysis")
    assert eng["role"] == "context" and eng["agent"] == "engineering" and eng["executable"]
    rec = e.run(
        "discovery.investigate",
        {"discovery_id": did, "hypothesis": h["id"], "steps": [eng["id"]]},
        actor="user:owner",
    )
    assert rec.status == "completed", rec.error
    [ev] = rec.result["output"]["evidence"]
    assert ev["outcome"] == "context" and ev["values"]["analysis_id"]
    child = e.svc.get_record(ev["execution_id"])
    assert child is not None and child.tool_id == "engineering.analyze"
    assert child.origin["parent_execution"] == rec.id
    sw = spec_dict(domain="software", programming_path="proj", objective="Why is f slow?")
    did2 = e.run("discovery.start", {"spec": sw}, actor="user:owner").result["output"][
        "discovery_id"
    ]
    st2 = svc.require(did2).state
    h2 = st2["hypotheses"][0]
    prog = next(
        x for x in st2["plans"][h2["id"]]["steps"] if x["method"] == "programming_inspection"
    )
    rec2 = e.run(
        "discovery.investigate",
        {"discovery_id": did2, "hypothesis": h2["id"], "steps": [prog["id"]]},
        actor="user:owner",
    )
    assert rec2.status == "completed", rec2.error
    [ev2] = rec2.result["output"]["evidence"]
    assert ev2["outcome"] == "context" and ev2["tool"] == "programming.inspect_project"
    child2 = e.svc.get_record(ev2["execution_id"])
    assert child2 is not None and child2.status == "completed"  # fs.read checked by Guardian
    e.db.close()


def _seed_research(db: Database) -> tuple[str, str]:
    now = datetime.now(UTC)
    rid, run = str(uuid.uuid4()), str(uuid.uuid4())
    with db.transaction() as uow:
        uow.research.insert_research(
            ResearchProjectRow(
                id=rid,
                title="t",
                question=QUESTION,
                language="en",
                privacy="personal",
                status="completed",
                created_at=now,
                updated_at=now,
            )
        )
        uow.research.insert_research_run(
            ResearchRunRow(
                id=run,
                research_id=rid,
                seq=1,
                status="completed",
                mode="full",
                created_at=now,
                updated_at=now,
            )
        )
        for i in (1, 2):
            uow.research.insert_source(
                ResearchSourceRow(
                    id=f"s{i}",
                    research_id=rid,
                    kind="upload",
                    ref=f"doc{i}.txt",
                    title=f"doc {i}",
                    provider="upload",
                    status="extracted",
                    trust="untrusted",
                    created_at=now,
                    updated_at=now,
                )
            )
        for i, (claim, pol) in enumerate(
            (
                ("graphene anodes increase capacity", "increase"),
                ("graphene anodes decrease capacity", "decrease"),
            ),
            1,
        ):
            uow.research.insert_evidence(
                ResearchEvidenceRow(
                    id=f"ev{i}",
                    research_id=rid,
                    run_id=run,
                    source_id=f"s{i}",
                    evidence_type="experimental",
                    verification_status="unverified",
                    trust="untrusted",
                    body={"claim": claim, "polarity": pol, "conditions": [f"cell {i}"]},
                    created_at=now,
                    updated_at=now,
                )
            )
        uow.research.insert_item(
            "research_contradiction",
            ResearchItemRow(
                id="c1",
                research_id=rid,
                run_id=run,
                status="unresolved",
                body={"evidence_a": "ev1", "evidence_b": "ev2"},
                created_at=now,
            ),
        )
        uow.research.insert_item(
            "research_hypothesis",
            ResearchItemRow(
                id="h1",
                research_id=rid,
                run_id=run,
                status="proposed",
                body={"statement": "HYPOTHESIS: electrolyte differences explain it"},
                created_at=now,
            ),
        )
        uow.research.put_stage(
            ResearchStageRow(
                run_id=run,
                stage="gaps",
                seq=1,
                status="completed",
                output={
                    "gaps": [
                        {
                            "id": "gap1",
                            "kind": "unanswered_question",
                            "description": "cycle life is not reported",
                        }
                    ]
                },
                started_at=now,
            )
        )
    return rid, run


def test_research_import_and_link(tmp_path: Path) -> None:
    r = make(tmp_path, None)
    svc = DiscoveryService(r.db, memory=r.memory)
    r.tools.base = ToolContext(
        workspace=r.tools.base.workspace,
        compute=ComputeService(r.db, ComputeEngine()),
        discovery=svc,
    )
    svc.tools = r.tools
    rid, run = _seed_research(r.db)
    spec = {
        "objective": "Do graphene anodes change capacity?",
        "domain": "materials",
        "knowledge": [],
    }
    rec = asyncio.run(
        r.tools.submit("discovery.start", {"spec": spec, "research_id": rid}, actor="user:owner")
    )
    assert rec.status == "completed", rec.error
    did = rec.result["output"]["discovery_id"]
    st = svc.require(did).state
    items = {i["id"]: i for i in st["knowledge_map"]["items"]}
    assert set(items) == {"KR.1", "KR.2"}
    assert items["KR.1"]["kind"] == "source_supported"
    assert items["KR.1"]["provenance"][0] == {
        "source": "research_evidence",
        "ref": "ev1",
        "note": f"research {rid}, run {run}, source s1, experimental, verification unverified",
    }
    assert any(c["items"] == ["KR.1", "KR.2"] for c in st["contradictions"])
    imported_gap = next(g for g in st["gaps"] if g.get("imported"))
    assert imported_gap["provenance"][0]["ref"] == "gap1"
    imported_h = next(h for h in st["hypotheses"] if h["rule"] == "research_import")
    assert imported_h["provenance"][0]["source"] == "research_hypothesis"
    assert imported_h["status"] == "proposed"
    view = r.engine.get(rid)
    assert [d["discovery_id"] for d in view["discovery_projects"]] == [did]
    linked = r.engine.discovery_projects(rid)
    assert linked[0]["hypotheses_are_findings"] is False and linked[0]["gaps"] >= 1
    from vector.research import report as research_report

    md = "\n".join(research_report._discovery_md(linked))
    assert "## Discovery projects" in md and "not findings" in md
    unknown = asyncio.run(
        r.tools.submit("discovery.start", {"spec": spec, "research_id": "nope"}, actor="user:owner")
    )
    assert unknown.status == "failed" and unknown.error["code"] == "not_found"
    r.db.close()


def test_memory_integration_with_user_control(tmp_path: Path) -> None:
    r = make(tmp_path, None)
    svc = DiscoveryService(r.db, memory=r.memory)
    r.tools.base = ToolContext(
        workspace=r.tools.base.workspace,
        compute=ComputeService(r.db, ComputeEngine()),
        discovery=svc,
    )
    svc.tools = r.tools
    add_project(r.db, "P1", "confidential")
    row = asyncio.run(svc.start(DiscoverySpec.model_validate(spec_dict()), actor="user:owner"))
    st = row.state
    target = hyp(st, "yield_ increases as stirring")["id"]
    row, _ = asyncio.run(
        svc.investigate(row.id, target, steps=None, actor="user:owner", execution_id=None)
    )
    with pytest.raises(ToolError) as exc:
        svc.remember(row.id, project_id="P1", actor="agent:scientific")
    assert exc.value.status == 403
    out = svc.remember(row.id, project_id="P1", actor="user:owner")
    [ref_id] = out["created"]
    ref = r.memory.get(ref_id)
    assert ref is not None and ref.status == "active" and ref.epistemic == "system_record"
    assert ref.privacy == "confidential" and "not findings" in ref.content
    cands = [r.memory.get(c) for c in out["candidates"]]
    assert cands and all(
        c is not None and c.status == "candidate" and c.epistemic == "hypothesis" for c in cands
    )
    assert out["confirmed"] == []
    refs = svc.memory_references(row.id, project_id="P1")
    assert ref_id in {m["memory_id"] for m in refs}
    assert refs[0]["references"]["discovery_project"] == row.id
    # a user-confirmed-in-scope hypothesis becomes the user's confirmed knowledge
    ev = row.state["evidence"][0]
    assert ev["verification_status"] in evid.VERIFIED, ev
    svc.update_status(row.id, target, "supported", actor="user:owner")
    svc.add_knowledge(
        row.id,
        KnowledgeItem.model_validate(
            {
                "id": "K50",
                "kind": "source_supported",
                "statement": "stirring raises yield_",
                "variables": ["stirring", "yield_"],
                "provenance": [{"source": "user", "ref": "Doe 2021"}],
            }
        ),
        actor="user:owner",
        evidence_for=target,
        outcome="supports",
        source="source",
    )
    svc.update_status(
        row.id,
        target,
        "confirmed_in_scope",
        actor="user:owner",
        scope="stirred batch reactor",
        limitations=["one catalyst"],
    )
    out2 = svc.remember(row.id, project_id="P1", actor="user:owner")
    [conf] = out2["confirmed"]
    m = r.memory.get(conf["created"][0])
    assert m is not None and m.epistemic == "user_confirmed" and m.status == "active"
    assert "Scope: stirred batch reactor" in m.content and "one catalyst" in m.content
    r.db.close()


def test_discovery_api(client: Any, auth: dict[str, str], ctx: Any) -> None:
    assert client.get("/api/v1/discovery/capabilities").status_code == 401
    caps = client.get("/api/v1/discovery/capabilities", headers=auth).json()
    assert (
        caps["runs_experiments"] is False and len(caps["tools"]) == 17
    )  # 11 + 6 reasoning tools (Day 18)
    pre = client.post(
        "/api/v1/discovery/interpret", json={"text": "ما الذي يفسر هذه الظاهرة؟"}, headers=auth
    ).json()
    assert pre["is_discovery_request"] and pre["language"] == "ar"
    made = client.post("/api/v1/discovery/projects", json={"spec": spec_dict()}, headers=auth)
    assert made.status_code == 201, made.text
    out = made.json()
    assert out["execution"]["status"] == "completed", out
    did = out["output"]["discovery_id"]
    got = client.get(f"/api/v1/discovery/projects/{did}", headers=auth).json()
    assert got["overview"]["hypotheses"] == len(got["state"]["hypotheses"])
    st = got["state"]
    target = hyp(st, "yield_ increases as stirring")["id"]
    plan = client.post(
        f"/api/v1/discovery/projects/{did}/hypotheses/{target}/plan", headers=auth
    ).json()
    assert plan["output"]["plan"]["executed"] is False
    inv = client.post(
        f"/api/v1/discovery/projects/{did}/hypotheses/{target}/investigate", json={}, headers=auth
    ).json()
    assert inv["execution"]["status"] == "completed", inv
    bad = client.post(
        f"/api/v1/discovery/projects/{did}/hypotheses/{target}/status",
        json={"status": "confirmed_in_scope"},
        headers=auth,
    ).json()
    assert bad["execution"]["status"] == "failed"
    kn = client.post(
        f"/api/v1/discovery/projects/{did}/knowledge",
        json={
            "item": {
                "id": "K60",
                "kind": "assumption",
                "statement": "the reactor is well mixed",
                "provenance": USER,
            }
        },
        headers=auth,
    )
    assert kn.status_code == 201 and kn.json()["execution"]["status"] == "completed"
    gen = client.post(f"/api/v1/discovery/projects/{did}/hypotheses", headers=auth).json()
    assert gen["execution"]["status"] == "completed"
    md = client.get(f"/api/v1/discovery/projects/{did}/report", headers=auth)
    assert md.headers["content-type"].startswith("text/markdown")
    assert "## Competing hypotheses" in md.text and "No breakthrough" in md.text
    js = client.get(
        f"/api/v1/discovery/projects/{did}/report", params={"format": "json"}, headers=auth
    ).json()
    assert js["schema"] == "discovery.report.v0" and "markdown" not in js
    tr = client.get(f"/api/v1/discovery/projects/{did}/transitions", headers=auth).json()
    assert tr["items"][0]["to_status"] == "under_investigation"
    listed = client.get("/api/v1/discovery/projects", headers=auth).json()
    assert [i["discovery_id"] for i in listed["items"]] == [did]
    add_project(ctx.db, "P1")
    mem = client.post(
        f"/api/v1/discovery/projects/{did}/memory", json={"project_id": "P1"}, headers=auth
    )
    assert mem.status_code == 201, mem.text
    refs = client.get(f"/api/v1/discovery/projects/{did}/memory", headers=auth).json()
    assert refs["items"]
    assert client.get("/api/v1/discovery/projects/nope", headers=auth).status_code == 404
    assert client.post("/api/v1/discovery/projects", json={"spec": spec_dict()}).status_code == 401
    assert client.delete(f"/api/v1/discovery/projects/{did}", headers=auth).status_code == 204
    assert client.get(f"/api/v1/discovery/projects/{did}", headers=auth).status_code == 404
    actions = [r.action for r in ctx.guardian.audit.recent(300)]
    assert "discovery.delete" in actions and "discovery.memory_reference" in actions


def test_agent_proposes_discovery_and_verification_flags_it(tmp_path: Path) -> None:
    rig = make_rig(tmp_path / "core.db", tools=planning_tools())
    e, _svc = disc_env(tmp_path, db=rig.db)
    co = rig.core.coordinator
    co.tools = e.svc
    defn = rig.core.agents.get("scientific").definition  # type: ignore[union-attr]
    assert "discovery.start" in defn.tools and "discovery.add_knowledge" not in defn.tools
    assert "discovery.update_status" not in defn.tools
    run = asyncio.run(
        co.run("Generate competing hypotheses: what explains the anomaly in the reaction yield?")
    )
    view = co.get(run.id)
    agents = {a["agent_id"] for a in view["assignments"]}
    assert "scientific" in agents and "verification" in agents
    proposed = {x["detail"]["tool_id"] for x in view["events"] if x["kind"] == "tool_proposed"}
    assert "discovery.start" in proposed
    computed = [
        f for r in view["results"] for f in r["body"]["findings"] if f["epistemic"] == "computed"
    ]
    assert computed and "hypotheses are proposals" in computed[0]["statement"]
    ver = [r["body"] for r in view["results"] if r["agent_id"] == "verification"]
    assert any(
        "relies on a discovery project" in f["statement"] for r in ver for f in r["findings"]
    )
    projs = view["run"]["report"]["tools"]["discovery_projects"]
    assert projs and projs[0]["hypotheses_are_findings"] is False
    rig.db.close()


def test_migration_down_removes_the_tables(tmp_path: Path) -> None:
    import sqlite3

    from vector.persistence.migrator import Migrator

    assert "CREATE TABLE discovery_project" in (MIGRATIONS / "0014_discovery.up.sql").read_text()
    conn = sqlite3.connect(tmp_path / "m.db", isolation_level=None)
    m = Migrator(conn)
    m.migrate()

    def tables() -> set[str]:
        return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}

    assert {"discovery_project", "discovery_transition"} <= tables()
    m.migrate(13)
    assert not {"discovery_project", "discovery_transition"} & tables()
    assert "programming_record" in tables()
    m.migrate()
    assert "discovery_project" in tables()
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
        from vector.discovery import project, report
        from vector.discovery.spec import DiscoverySpec
        spec = DiscoverySpec.model_validate(json.loads(sys.argv[1]))
        st = project.build(spec, available={"science.statistics", "science.evaluate_model"})
        md = report.markdown(report.build(st, project_id="p", generated_at="t"))
        steps = [s for p in st["plans"].values() for s in p["steps"]]
        sim = [s for s in steps if s["tool"] in ("science.simulate_ode", "math.equivalent")]
        assert sim and not any(s["executable"] for s in sim)
        assert "## Competing hypotheses" in md
        print("ok", len(st["hypotheses"]))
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
