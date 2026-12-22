"""Reasoning Engine v0: deterministic stages, model stage validation, and the full pipeline
through the real Core, Model Router and ModelClient with scripted (mock) providers.

Every model output here is canned test data. These tests prove structure, routing,
validation, labelling, persistence and failure handling, not the quality of any model.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from tests.test_core import (
    NOW,
    Script,
    Scripted,
    cloud_model,
    guardian_authorizer,
    local_model,
    make_rig,
    run,
)
from vector.core import ChatCommand, TaskState
from vector.guardian import Guardian
from vector.persistence.models import ConversationCreate, CoreTaskRecord, ReasoningRecord
from vector.reasoning import REGISTRY, ProblemInput, structure
from vector.reasoning.analysis import parse, references
from vector.reasoning.mathcheck import NotArithmetic, check_claims, evaluate, expressions
from vector.reasoning.schemas import RecommendedAction, Subproblem
from vector.reasoning.strategies import applied_strategies
from vector.reasoning.structure import order_subproblems

DECISION = (
    "Should we use PostgreSQL or SQLite for the HUD backend? It must run offline. "
    "Memory at most 4 GB."
)
ARABIC = "أيهما أفضل للتخزين: PostgreSQL أم SQLite؟ يجب أن يعمل بدون إنترنت والذاكرة لا تزيد عن ٤ جيجابايت."
CONTRA = "Design the storage layer. The budget must be at most $500 but at least $800. It must run offline."
SCIENCE = (
    "Hypothesis: blue light before sleep delays sleep onset. How could we test this hypothesis?"
)
MATH = "Solve x^2 - 5x + 6 = 0 and check that 12 * (3 + 4) = 84."


def reasoner(mid: str = "reasoner-1", pid: str = "local") -> Any:
    m = local_model(mid, reasoning_advanced=3, general=3, math_science=3)
    return m.model_copy(update={"provider": pid})


def analysis(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "interpretation": "Choose a storage engine for an offline HUD backend.",
        "subproblems": [],
        "known": [{"text": "It must run offline", "quote": "It must run offline"}],
        "inferences": [
            {"text": "An embedded database avoids a server process", "based_on": ["C2"]}
        ],
        "assumptions": [{"text": "Single user", "why": "a personal assistant"}],
        "unknowns": ["Expected data volume"],
        "hypotheses": [],
        "approaches": [
            {
                "id": "A1",
                "name": "PostgreSQL",
                "description": "server database",
                "pros": ["concurrency"],
                "cons": ["needs a server process"],
                "satisfies": ["C2"],
                "violates": [],
                "evidence_needed": [],
            },
            {
                "id": "A2",
                "name": "SQLite",
                "description": "embedded database",
                "pros": ["no server"],
                "cons": ["single writer"],
                "satisfies": ["C1", "C2"],
                "violates": [],
                "evidence_needed": [],
            },
        ],
        "selected_approach": "A2",
        "rationale": "Meets both constraints with the least resources.",
        "conclusion": "Use SQLite.",
        "uncertainties": [{"text": "Future multi-user needs", "impact": "medium"}],
        "verification": ["Measure memory use under load"],
        "confidence": "high",
        "confidence_reason": "clear constraints",
        "recommended_actions": [{"action": "Benchmark both engines", "kind": "experiment"}],
    }
    base.update(over)
    return base


def chunks(obj: dict[str, Any] | str, n: int = 4) -> list[str]:
    text = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)
    size = max(1, len(text) // n)
    return [text[i : i + size] for i in range(0, len(text), size)]


def reasoning_rig(path: Path, *scripts: Script, catalog: list[Any] | None = None, **kw: Any) -> Any:
    provider = Scripted("local", *(scripts or (Script(deltas=chunks(analysis())),)))
    return make_rig(path, [provider], catalog or [reasoner()], **kw)


def stored(rig: Any, conversation_id: str) -> list[Any]:
    return list(rig.core.conversations.list_messages(conversation_id))


def record_of(rig: Any, task_id: str) -> ReasoningRecord:
    with rig.db.read() as uow:
        r = uow.reasoning.by_task(task_id)
    assert r is not None
    return r


# ---- stages 1-5: deterministic ----------------------------------------------------------


def test_english_decision_is_structured_and_request_preserved() -> None:
    rep, stages = structure(ProblemInput(text=DECISION))
    assert rep.original_request == DECISION  # verbatim, never rewritten
    assert rep.classification.primary == "decision"
    assert rep.options == ["PostgreSQL", "SQLite"]
    kinds = [(c.id, c.kind) for c in rep.constraints]
    assert kinds == [("C1", "must"), ("C2", "upper_bound")]
    assert rep.constraints[1].text == "at most 4 GB" and rep.constraints[1].canonical_value == 4e9
    texts = [s.text for s in rep.subproblems]
    assert texts[1:3] == ["Assess option: PostgreSQL", "Assess option: SQLite"]
    assert rep.subproblems[3].depends_on == ["S2", "S3"]  # select after both assessments
    assert rep.order == ["S1", "S2", "S3", "S4", "S5"]
    assert [s.index for s in stages] == [1, 2, 3, 4, 5]
    assert all(s.method == "deterministic_rules" and s.status == "completed" for s in stages)
    # every stated sentence is a quote from the request
    assert all(i.quote and i.quote in DECISION for i in rep.known_information)
    assert any("criteria" in u.text for u in rep.unknown_information)


def test_arabic_request_keeps_digits_and_uses_arabic_labels() -> None:
    rep, _ = structure(ProblemInput(text=ARABIC))
    assert rep.original_request == ARABIC
    assert rep.classification.primary == "decision" and rep.options == ["PostgreSQL", "SQLite"]
    c = next(c for c in rep.constraints if c.kind == "upper_bound")
    assert c.text == "لا تزيد عن ٤ جيجابايت"  # quoted with the user's own digits
    assert c.value == 4 and c.dimension == "data"
    assert any(c.kind == "must" for c in rep.constraints)
    assert rep.subproblems[0].text == "تحديد القيود الصارمة والتحقق من اتساقها"
    assert rep.unknown_information[-1].text == "لم تُذكر معايير القرار وأولوياتها"


def test_mixed_language_math_and_terms_are_preserved() -> None:
    text = "احسب قيمة 12 × (3 + 4) باستخدام Python 3.12 وتحقق من x^2 ≥ 0"
    rep, _ = structure(ProblemInput(text=text))
    assert rep.original_request == text
    assert rep.classification.primary == "mathematical"
    assert "12 × (3 + 4)" in rep.expressions and "x^2 ≥ 0" in rep.expressions
    assert evaluate("12 × (3 + 4)") == 84


def test_complex_enumerated_problem_gets_sequential_dependencies() -> None:
    text = (
        "Analyse the migration:\n1. Export the data\n2. Then transform it to the new schema\n"
        "3. Then import it and verify counts\n4. Measure downtime"
    )
    rep, stages = structure(ProblemInput(text=text))
    deps = {s.id: s.depends_on for s in rep.subproblems}
    assert deps["S1"] == [] and deps["S2"] == ["S1"] and deps["S3"] == ["S2"] and deps["S4"] == []
    final = rep.subproblems[-1]
    assert final.depends_on == ["S3", "S4"]  # the conclusion waits for every leaf
    assert rep.order.index("S1") < rep.order.index("S2") < rep.order.index("S3")
    assert stages[3].output["problems"] == []


def test_dependency_cycles_and_unknown_references_are_rejected() -> None:
    subs = [
        Subproblem(id="S1", text="a", depends_on=["S2"]),
        Subproblem(id="S2", text="b", depends_on=["S1"]),
        Subproblem(id="S3", text="c", depends_on=["S9"]),
    ]
    _, problems = order_subproblems(subs)
    assert "S3 depends on unknown S9" in problems
    assert any("cycle among S1, S2" in p for p in problems)


def test_missing_information_is_listed_not_guessed() -> None:
    rep, _ = structure(ProblemInput(text="Why does it keep failing?"))
    assert rep.classification.primary == "causal"
    assert any("No observations" in u.text for u in rep.unknown_information)
    rep2, _ = structure(ProblemInput(text=SCIENCE))
    assert any("No experimental data" in u.text for u in rep2.unknown_information)
    rep3, _ = structure(ProblemInput(text=SCIENCE, missing_information=["What is 'this'?"]))
    assert "What is 'this'?" in [u.text for u in rep3.unknown_information]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (CONTRA, ["C1", "C2"]),
        ("الميزانية لا تزيد عن ٥٠٠ دولار ولا تقل عن ٨٠٠ دولار.", ["C1", "C2"]),
        ("Total time at most 2 hours and at least 150 minutes.", ["C1", "C2"]),
        ("It must use the cloud. It must not use the cloud.", ["C1", "C2"]),
    ],
)
def test_contradictory_constraints_are_detected(text: str, expected: list[str]) -> None:
    rep, _ = structure(ProblemInput(text=text))
    assert rep.contradictions[0].constraints == expected
    assert any("contradict" in u.text or "المتعارضة" in u.text for u in rep.unknown_information)


def test_consistent_or_incomparable_bounds_are_not_contradictions() -> None:
    for text in (
        "RAM at most 4 GB, disk at least 20 GB.",  # different subjects
        "Cost at most $500 and at least 400 euros.",  # currencies are never converted
        "Latency at most 2 seconds and at least 500 ms.",  # consistent
    ):
        rep, _ = structure(ProblemInput(text=text))
        assert rep.contradictions == [], text


def test_strategy_statuses_are_honest() -> None:
    by = {s.id: s.status for s in REGISTRY.values()}
    assert {k for k, v in by.items() if v == "implemented"} == {
        "analytical",
        "comparative",
        "constraint_based",
    }
    assert {k for k, v in by.items() if v == "partial"} == {
        "mathematical",
        "scientific_hypothesis",
        "causal",
    }
    assert {k for k, v in by.items() if v == "planned"} == {"deductive", "inductive", "abductive"}
    for s in REGISTRY.values():
        assert s.status == "implemented" or s.missing, f"{s.id} must list what is missing"
    rep, _ = structure(ProblemInput(text=CONTRA))
    applied = {s.id for s in applied_strategies(rep, "abductive")}
    assert "abductive" not in applied  # a planned strategy is never applied


def test_safe_arithmetic_checker() -> None:
    assert evaluate("2 ^ 10 / 4") == 256
    assert evaluate("١٢ * (٣ + ٤)") == 84  # Arabic-Indic digits
    for bad in ("__import__('os')", "2 ** 1000", "a + 1", "1 / 0"):
        with pytest.raises(NotArithmetic):
            evaluate(bad)
    claims = check_claims("So 12 * (3 + 4) = 84 and 7 / 3 = 2.33 but 2 + 2 = 5.")
    assert [(c[0], c[2]) for c in claims] == [
        ("12 * (3 + 4)", True),
        ("7 / 3", True),
        ("2 + 2", False),
    ]
    assert expressions(MATH) == ["x^2 - 5x + 6 = 0", "12 * (3 + 4) = 84"]


# ---- model output validation ------------------------------------------------------------


def test_output_parsing_accepts_fences_and_strips_think_blocks() -> None:
    raw = "<think>private notes</think>\nHere:\n```json\n" + json.dumps(analysis()) + "\n```"
    a, errors = parse(raw)
    assert errors == [] and a is not None and a.selected_approach == "A2"
    assert parse("no json here")[1] == ["no JSON object found in the output"]
    assert parse("{bad json}")[1][0].startswith("invalid JSON")
    missing = parse(json.dumps({"interpretation": "x"}))[1]
    assert any(e.startswith("conclusion") for e in missing)
    assert any(e.startswith("confidence") for e in missing)


def test_reference_checks() -> None:
    rep, _ = structure(ProblemInput(text=DECISION))
    bad = analysis(
        selected_approach="A9",
        approaches=[{**analysis()["approaches"][0], "satisfies": ["C7"], "violates": ["C7"]}],
        subproblems=[
            {"id": "M1", "text": "x", "depends_on": ["M2"]},
            {"id": "M2", "text": "y", "depends_on": ["M1"]},
        ],
    )
    a, _ = parse(json.dumps(bad))
    assert a is not None
    errors = references(a, rep)
    assert "selected_approach 'A9' is not an approach id" in errors
    assert any("unknown constraint id(s) C7" in e for e in errors)
    assert any("both satisfies and violates" in e for e in errors)
    assert any("cycle among M1, M2" in e for e in errors)


def test_recommended_actions_can_never_be_marked_executed() -> None:
    with pytest.raises(ValidationError):
        RecommendedAction(action="rm -rf /", executed=True)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        RecommendedAction(action="x", requires_authorization=False)  # type: ignore[arg-type]


# ---- the full pipeline: Core -> Reasoning Engine -> Router -> ModelClient ----------------


def test_decision_analysis_end_to_end(tmp_path: Path) -> None:
    rig = reasoning_rig(tmp_path / "r.db")
    out = rig.send(DECISION, "req-reason-01")
    assert out.state is TaskState.COMPLETED, out.error
    states = [e["state"] for e in rig.events if e["type"] == "task.state"]
    assert states == [
        "received",
        "understanding",
        "context_loading",
        "model_selection",
        "reasoning",
        "verifying",
        "completed",
    ]
    types = rig.types("req-reason-01")
    assert "chat.delta" not in types  # raw model JSON is never streamed as an answer
    assert "task.route" in types and types[-1] == "chat.complete"
    stage_events = [e["stage"] for e in rig.events if e["type"] == "reasoning.stage"]
    assert [s["index"] for s in stage_events] == list(range(1, 12))
    assert all(s["output"] is not None for s in stage_events)

    call = rig.providers["local"].calls[0]
    assert len(rig.providers["local"].calls) == 1
    assert DECISION in call.messages[-1].content  # the original request, verbatim
    assert "Return ONE JSON object" in (call.system or "")
    assert "You have no tools" in (call.system or "")  # Core ground rules still apply

    msgs = stored(rig, out.conversation_id)
    answer = msgs[-1]
    assert answer.role == "assistant" and answer.metadata["kind"] == "analysis"
    assert answer.metadata["provider"] == "local" and answer.metadata["reasoning_id"]
    # the stored analysis says where it was produced, like a plain answer (this device here)
    assert answer.metadata["leaves_device"] is False
    assert DECISION in answer.content and "Selected approach" in answer.content
    assert "not executed; each needs your authorization" in answer.content

    r = record_of(rig, out.task_id)
    assert r.status == "completed" and r.problem_class == "decision"
    assert r.strategy == "comparative" and r.selected_approach == "A2"
    assert r.provider == "local" and r.model == "reasoner-1" and r.routing_decision_id
    res = r.result
    assert res["problem"]["original_request"] == DECISION
    assert {f["basis"] for f in res["facts"]} == {"user_statement"}
    assert res["recommended_actions"] == [
        {
            "action": "Benchmark both engines",
            "kind": "experiment",
            "executed": False,
            "requires_authorization": True,
        },
    ]
    # the model said "high"; missing criteria cap the rule rating at medium
    assert res["confidence"]["model_level"] == "high"
    assert res["confidence"]["level"] == "medium"
    assert "missing" in res["confidence"]["explanation"]
    found = rig.core.reasoning_record(r.id)
    assert found is not None and [s.idx for s in found[1]] == list(range(1, 12))
    v = {c["name"]: c["status"] for c in rig.core.task(out.task_id)[0].verification["checks"]}
    assert v["structured_output"] == "passed" and v["persistence"] == "passed"
    assert v["usage_recorded"] == "passed" and v["final_state"] == "passed"
    rig.db.close()


def test_arabic_analysis_end_to_end(tmp_path: Path) -> None:
    body = analysis(
        interpretation="اختيار قاعدة بيانات تعمل دون اتصال.",
        known=[{"text": "يجب أن يعمل بدون إنترنت", "quote": "يجب أن يعمل بدون إنترنت"}],
        conclusion="استخدم SQLite.",
        rationale="يحقق القيدين بأقل موارد.",
    )
    rig = reasoning_rig(tmp_path / "ar.db", Script(deltas=chunks(body)))
    out = rig.send(ARABIC, "req-reason-ar1")
    assert out.state is TaskState.COMPLETED, out.error
    msg = stored(rig, out.conversation_id)[-1]
    assert "تحليل منظم" in msg.content and "طلبك (كما كُتب)" in msg.content
    assert ARABIC in msg.content and "٤ جيجابايت" in msg.content
    assert "Write the text fields in Arabic" in (rig.providers["local"].calls[0].system or "")
    res = record_of(rig, out.task_id).result
    assert any(f["quote"] == "يجب أن يعمل بدون إنترنت" for f in res["facts"])
    rig.db.close()


def test_unquoted_model_facts_are_kept_as_unverified_claims(tmp_path: Path) -> None:
    body = analysis(known=[{"text": "SQLite handles 1M writes/s", "quote": "benchmark shows 1M"}])
    rig = reasoning_rig(tmp_path / "q.db", Script(deltas=chunks(body)))
    out = rig.send(DECISION, "req-reason-q1")
    res = record_of(rig, out.task_id).result
    assert [u["basis"] for u in res["unverified_claims"]] == ["model_claim_unverified"]
    assert all(f["text"] != "SQLite handles 1M writes/s" for f in res["facts"])
    checks = {c["name"]: c["status"] for c in rig.core.task(out.task_id)[0].verification["checks"]}
    assert checks["facts_quoted"] == "warning"
    rig.db.close()


def test_contradiction_caps_confidence_and_is_reported(tmp_path: Path) -> None:
    body = analysis(
        interpretation="Design storage under contradictory budget bounds.",
        known=[],
        approaches=[
            {
                "id": "A1",
                "name": "Local SQLite",
                "pros": ["cheap"],
                "cons": ["limited"],
                "satisfies": ["C1", "C3"],
                "violates": ["C2"],
            }
        ],
        selected_approach="A1",
        conclusion="No design can meet both budget bounds; clarify the budget first.",
    )
    rig = reasoning_rig(tmp_path / "c.db", Script(deltas=chunks(body)))
    out = rig.send(CONTRA, "req-reason-c1", mode="reason")
    assert out.state is TaskState.COMPLETED, out.error
    res = record_of(rig, out.task_id).result
    assert res["confidence"]["level"] == "low" and res["confidence"]["model_level"] == "high"
    assert res["uncertainties"][0]["impact"] == "high"
    assert "cannot both hold" in res["uncertainties"][0]["text"]
    assert any("Resolve the contradiction" in v for v in res["verification_requirements"])
    msg = stored(rig, out.conversation_id)[-1]
    assert "Contradictions found by rules" in msg.content
    rig.db.close()


def test_hypotheses_are_never_presented_as_established(tmp_path: Path) -> None:
    body = analysis(
        interpretation="Assess a sleep hypothesis.",
        known=[],
        approaches=[],
        selected_approach=None,
        hypotheses=[
            {
                "id": "H1",
                "statement": "Blue light delays sleep onset",
                "prediction": "Later onset after blue-light exposure",
                "test": "Randomised crossover with actigraphy",
            }
        ],
        conclusion="This proves that blue light delays sleep.",
        recommended_actions=[],
    )
    rig = reasoning_rig(tmp_path / "h.db", Script(deltas=chunks(body)))
    out = rig.send(SCIENCE, "req-reason-h1")
    assert out.state is TaskState.COMPLETED, out.error
    r = record_of(rig, out.task_id)
    assert r.problem_class == "scientific_hypothesis" and r.strategy == "scientific_hypothesis"
    res = r.result
    assert res["hypotheses"][0]["status"] == "hypothesis"
    finding = next(
        f for f in res["findings"] if f["check"] == "hypotheses.not_presented_as_established"
    )
    assert finding["status"] == "warning" and "proves" in finding["detail"]
    assert res["confidence"]["level"] in ("low", "medium")
    msg = stored(rig, out.conversation_id)[-1].content
    assert "Hypotheses — untested" in msg and "H1 (hypothesis)" in msg
    # routed by capability: a scientific problem needs the math/science role
    task = rig.core.task(out.task_id)[0]
    decision = rig.core.router.decision(task.routing_decision_id)
    assert decision is not None and decision.task_category == "math_science"
    rig.db.close()


def test_wrong_arithmetic_fails_verification(tmp_path: Path) -> None:
    body = analysis(
        interpretation="Solve and check.",
        known=[],
        approaches=[],
        selected_approach=None,
        conclusion="x = 2 or x = 3, and 12 * (3 + 4) = 74.",
        recommended_actions=[],
    )
    rig = reasoning_rig(tmp_path / "m.db", Script(deltas=chunks(body)))
    out = rig.send(MATH, "req-reason-m1", mode="reason")
    assert out.state is TaskState.FAILED and out.error["code"] == "verification_failed"
    msg = stored(rig, out.conversation_id)[-1]
    assert msg.metadata["status"] == "failed_verification"
    res = record_of(rig, out.task_id).result
    math = next(f for f in res["findings"] if f["check"] == "math.arithmetic")
    assert math["status"] == "failed" and "computed 84" in math["detail"]
    assert record_of(rig, out.task_id).status == "failed"
    rig.db.close()


def test_invalid_output_is_repaired_once(tmp_path: Path) -> None:
    rig = reasoning_rig(
        tmp_path / "rp.db",
        Script(deltas=["Sure! Here is my analysis: {not json"]),
        Script(deltas=chunks(analysis())),
    )
    out = rig.send(DECISION, "req-reason-rp1")
    assert out.state is TaskState.COMPLETED, out.error
    calls = rig.providers["local"].calls
    assert len(calls) == 2
    assert "could not be accepted" in calls[1].messages[-1].content
    assert calls[1].messages[-2].role == "assistant"
    res = record_of(rig, out.task_id).result
    assert res["model"]["repaired"] is True and res["model"]["attempts"] == 2
    assert res["model"]["errors"][0].startswith("attempt 1: ")
    checks = {c["name"]: c["status"] for c in rig.core.task(out.task_id)[0].verification["checks"]}
    assert checks["structured_output"] == "warning"
    rig.db.close()


def test_invalid_output_twice_fails_without_fabrication(tmp_path: Path) -> None:
    bad_ref = analysis(selected_approach="A9")
    rig = reasoning_rig(
        tmp_path / "bad.db", Script(deltas=chunks(bad_ref)), Script(deltas=["I think SQLite."])
    )
    out = rig.send(DECISION, "req-reason-bad1")
    assert out.state is TaskState.FAILED
    assert out.error["cause"] == "invalid_model_output"
    assert any("A9" in e for e in out.error["errors"])
    msgs = stored(rig, out.conversation_id)
    assert [m.role for m in msgs] == ["user", "system"]  # no model answer was stored
    assert "none of it was used" in msgs[-1].content
    assert "SQLite." not in msgs[-1].content.split("Your request (verbatim):")[0]
    r = record_of(rig, out.task_id)
    assert r.status == "failed" and r.result["conclusion"] is None
    assert r.result["approaches"] == [] and r.result["confidence"] is None
    stages = rig.core.reasoning_record(r.id)[1]
    assert [s.status for s in stages[5:]] == ["failed"] * 6
    assert "chat.failed" in rig.types("req-reason-bad1")
    rig.db.close()


def test_no_eligible_model_returns_rule_structure_with_a_clear_limitation(tmp_path: Path) -> None:
    # the default test model has no reasoning role: a reasoning task has no eligible model
    rig = make_rig(tmp_path / "nm.db")
    out = rig.send(DECISION, "req-reason-nm1", mode="reason")
    assert out.state is TaskState.BLOCKED and out.error["code"] == "no_eligible_model"
    assert rig.providers["local"].calls == []  # no model was consulted
    msgs = stored(rig, out.conversation_id)
    assert msgs[-1].role == "system"
    assert "No AI model is available for this request" in msgs[-1].content
    assert "Stages 6-11 were not performed" in msgs[-1].content
    assert "Candidate approaches" not in msgs[-1].content
    r = record_of(rig, out.task_id)
    assert r.status == "partial" and r.provider is None
    stages = rig.core.reasoning_record(r.id)[1]
    assert [s.status for s in stages] == ["completed"] * 5 + ["not_run"] * 6
    assert r.result["conclusion"] is None and r.result["hypotheses"] == []
    rig.db.close()


def test_no_provider_configured_cause(tmp_path: Path) -> None:
    rig = make_rig(tmp_path / "np.db", [], [reasoner()])
    out = rig.send(DECISION, "req-reason-np1")
    assert out.state is TaskState.BLOCKED and out.error["cause"] == "no_model_configured"
    assert record_of(rig, out.task_id).status == "partial"
    rig.db.close()


def test_router_privacy_restriction_is_respected(tmp_path: Path) -> None:
    cloud = Scripted("cloud", Script(deltas=chunks(analysis())))
    rig = make_rig(tmp_path / "pv.db", [cloud], [cloud_model(reasoning_advanced=3, general=3)])
    out = rig.send(DECISION, "req-reason-pv1", privacy="confidential")
    assert out.state is TaskState.BLOCKED and cloud.calls == []
    assert record_of(rig, out.task_id).status == "partial"
    rig.db.close()


def test_capability_selection_follows_the_problem(tmp_path: Path) -> None:
    math_body = analysis(
        interpretation="Solve.",
        known=[],
        approaches=[],
        selected_approach=None,
        conclusion="x = 2 or x = 3; 12 * (3 + 4) = 84.",
        recommended_actions=[],
    )
    general = Scripted("local", Script(deltas=chunks(analysis())))
    mathy = Scripted("local2", Script(deltas=chunks(math_body)))
    catalog = [
        local_model("reasoner", reasoning_advanced=3).model_copy(update={"provider": "local"}),
        local_model("mathy", math_science=3).model_copy(update={"provider": "local2"}),
    ]
    rig = make_rig(tmp_path / "cap.db", [general, mathy], catalog)
    a = rig.send(DECISION, "req-reason-cap1")
    b = rig.send(MATH, "req-reason-cap2", mode="reason")
    assert a.state is TaskState.COMPLETED and b.state is TaskState.COMPLETED, (a.error, b.error)
    assert len(general.calls) == 1 and len(mathy.calls) == 1
    assert record_of(rig, a.task_id).model == "reasoner"
    assert record_of(rig, b.task_id).model == "mathy"
    checks = {f["check"]: f["status"] for f in record_of(rig, b.task_id).result["findings"]}
    assert checks["math.arithmetic"] == "passed"
    rig.db.close()


def test_auto_mode_keeps_plain_questions_on_the_chat_path(tmp_path: Path) -> None:
    rig = reasoning_rig(tmp_path / "auto.db", Script())
    out = rig.send("What is DNS?", "req-auto-chat1")
    assert out.state is TaskState.COMPLETED and "executing" in [
        e["state"] for e in rig.events if e["type"] == "task.state"
    ]
    with rig.db.read() as uow:
        assert uow.reasoning.by_task(out.task_id) is None
    forced = rig.send(DECISION, "req-auto-chat2", mode="chat")
    with rig.db.read() as uow:
        assert uow.reasoning.by_task(forced.task_id) is None
    rig.db.close()


def test_guardian_refusal_blocks_reasoning(tmp_path: Path, guardian: Guardian) -> None:
    provider = Scripted("local", Script(deltas=chunks(analysis())))
    rig = make_rig(
        tmp_path / "g.db", [provider], [reasoner()], authorize=guardian_authorizer(guardian)
    )
    out = run(
        rig.core.handle(
            ChatCommand(request_id="req-reason-g1", content=DECISION),
            rig.emit,
            actor="agent:research",
        )
    )
    assert out.state is TaskState.BLOCKED and out.error["cause"] == "guardian_refused"
    assert provider.calls == []
    assert record_of(rig, out.task_id).status == "failed"
    rig.db.close()


def test_stream_failure_keeps_no_partial_json(tmp_path: Path) -> None:
    rig = reasoning_rig(tmp_path / "sf.db", Script(deltas=chunks(analysis(), 6), fail_after=2))
    out = rig.send(DECISION, "req-reason-sf1")
    assert out.state is TaskState.FAILED and out.error["code"] == "stream_incomplete"
    assert [m.role for m in stored(rig, out.conversation_id)] == ["user"]
    assert record_of(rig, out.task_id).status == "failed"
    rig.db.close()


def test_cancellation_marks_the_analysis_cancelled(tmp_path: Path) -> None:
    provider = Scripted("local", Script(deltas=chunks(analysis()), hang_after=2))
    rig = make_rig(tmp_path / "cx.db", [provider], [reasoner()])

    async def go() -> None:
        task = asyncio.create_task(
            rig.core.handle(ChatCommand(request_id="req-reason-cx1", content=DECISION), rig.emit)
        )
        await provider.hanging.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    run(go())
    with rig.db.read() as uow:
        task = uow.tasks.by_request("req-reason-cx1")
        assert task is not None and task.state == "cancelled"
        r = uow.reasoning.by_task(task.id)
    assert r is not None and r.status == "cancelled" and r.result["conclusion"] is None
    assert [m.role for m in stored(rig, task.conversation_id)] == ["user"]
    rig.db.close()


def test_concurrent_reasoning_tasks_stay_separate(tmp_path: Path) -> None:
    provider = Scripted(
        "local",
        Script(deltas=chunks(analysis()), delay=0.01),
        Script(deltas=chunks(analysis(conclusion="Use SQLite (second).")), delay=0.01),
    )
    rig = make_rig(tmp_path / "cc.db", [provider], [reasoner()])

    async def both() -> list[Any]:
        return list(
            await asyncio.gather(
                rig.core.handle(
                    ChatCommand(request_id="req-reason-cc1", content=DECISION), rig.emit
                ),
                rig.core.handle(ChatCommand(request_id="req-reason-cc2", content=ARABIC), rig.emit),
            )
        )

    a, b = run(both())
    assert a.state is TaskState.COMPLETED and b.state is TaskState.COMPLETED
    ra, rb = record_of(rig, a.task_id), record_of(rig, b.task_id)
    assert ra.id != rb.id and ra.conversation_id != rb.conversation_id
    assert {ra.result["conclusion"], rb.result["conclusion"]} == {
        "Use SQLite.",
        "Use SQLite (second).",
    }
    assert len(rig.core.reasoning_records(conversation_id=None, limit=10, offset=0)) == 2
    rig.db.close()


def test_results_survive_restart_and_replay(tmp_path: Path) -> None:
    path = tmp_path / "persist.db"
    rig = reasoning_rig(path)
    out = rig.send(DECISION, "req-reason-rs1")
    rid = record_of(rig, out.task_id).id
    rig.db.close()
    rig2 = reasoning_rig(path)
    found = rig2.core.reasoning_record(rid)
    assert found is not None
    rec, stages = found
    assert rec.status == "completed" and rec.result["conclusion"] == "Use SQLite."
    assert rec.problem["original_request"] == DECISION and len(stages) == 11
    again = rig2.send(DECISION, "req-reason-rs1")  # same request id: replayed, not re-run
    assert again.duplicate and rig2.providers["local"].calls == []
    rig2.db.close()


def test_interrupted_analysis_is_marked_on_restart(tmp_path: Path) -> None:
    path = tmp_path / "crash.db"
    rig = make_rig(path)
    conv = rig.core.conversations.create_conversation(ConversationCreate())
    with rig.db.transaction() as uow:
        uow.tasks.insert(
            CoreTaskRecord(
                id="t-r",
                conversation_id=conv.id,
                request_id="req-reason-crash",
                state="reasoning",
                created_at=NOW,
                updated_at=NOW,
            )
        )
        uow.reasoning.insert(
            ReasoningRecord(
                id="r-1",
                task_id="t-r",
                conversation_id=conv.id,
                status="running",
                problem_class="decision",
                strategy="comparative",
                created_at=NOW,
                updated_at=NOW,
            )
        )
    rig.db.close()
    rig2 = make_rig(path)
    assert rig2.core.recover_interrupted() == 1
    assert rig2.core.task("t-r")[0].state == "failed"
    rec = rig2.core.reasoning_record("r-1")[0]
    assert rec.status == "interrupted" and rec.error["code"] == "interrupted"
    rig2.db.close()


# ---- REST --------------------------------------------------------------------------------


def test_reasoning_api(client: TestClient, auth: dict[str, str]) -> None:
    assert client.get("/api/v1/reasoning/strategies").status_code == 401
    items = client.get("/api/v1/reasoning/strategies", headers=auth).json()["items"]
    assert {i["id"]: i["status"] for i in items}["deductive"] == "planned"
    r = client.post("/api/v1/reasoning/structure", headers=auth, json={"content": CONTRA})
    body = r.json()
    assert r.status_code == 200 and body["model_called"] is False
    assert body["problem"]["original_request"] == CONTRA
    assert len(body["problem"]["contradictions"]) == 1 and len(body["stages"]) == 5
    assert client.get("/api/v1/reasoning", headers=auth).json()["items"] == []  # nothing stored
    assert client.get("/api/v1/reasoning/nope", headers=auth).status_code == 404
    bad = client.post("/api/v1/reasoning/structure", headers=auth, json={"content": "x", "run": 1})
    assert bad.status_code == 422


@pytest.mark.parametrize(
    ("text", "kinds", "subject"),
    [
        ("It must not take more than 2 seconds.", [("upper_bound", "more than 2 seconds")], None),
        ("The budget is more than 500 dollars.", [("lower_bound", "more than 500 dollars")], None),
        ("يجب ألا تزيد المدة عن ٣ ساعات", [("upper_bound", "ألا تزيد المدة عن ٣ ساعات")], "مدة"),
    ],
)
def test_negated_and_split_bounds(
    text: str, kinds: list[tuple[str, str]], subject: str | None
) -> None:
    """Day 8 fix: "must not ... more than" caps a value (it was read as a minimum), and an
    Arabic bound with its subject between the verb and عن is recognised."""
    from vector.reasoning.constraints import extract

    found, _ = extract(text)
    assert [(c.kind, c.text) for c in found] == kinds
    if subject is not None:
        assert found[0].subject == subject


def test_a_reasoning_result_reaches_memory_linked_to_its_analysis(tmp_path: Path) -> None:
    """The task outcome and the model's conclusion are kept in memory with the reasoning
    record, strategy and routing decision in provenance; the conclusion stays an unconfirmed
    candidate (the user confirms it before it is used as knowledge)."""
    rig = reasoning_rig(tmp_path / "r.db")
    out = rig.send(DECISION, "req-reason-mem")
    assert out.state is TaskState.COMPLETED, out.error
    r = record_of(rig, out.task_id)
    mem = rig.core.memory
    linked = mem.referencing("reasoning", r.id, project_id=None)
    assert linked, "no memory refers to the reasoning record"
    by_rule = {m.provenance.get("rule") or m.kind: m for m in linked}
    for m in linked:
        refs = m.provenance["references"]
        assert refs["reasoning"] == r.id and refs["strategy"] == r.strategy
        assert refs["routing_decision"] == r.routing_decision_id
    outcome = [m for m in linked if m.epistemic == "system_record"]
    assert len(outcome) == 1 and "analysed successfully" in outcome[0].content
    claims = [m for m in linked if m.epistemic != "system_record"]
    assert claims and all(m.status == "candidate" for m in claims), by_rule
    assert all(m.epistemic in ("hypothesis", "model_claim") for m in claims)
    rig.db.close()
