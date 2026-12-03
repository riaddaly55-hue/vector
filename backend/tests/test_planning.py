"""Planning Engine v0: plan schema, task graph, strategies, validation, reasoning integration,
review/approval/versioning, persistence, Guardian boundaries and the full Core pipeline with
scripted (mock) providers.

Every model output here is canned test data. These tests prove structure, validation,
versioning and safety rules, not the quality of any plan a real model would write.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from tests.test_core import Script, Scripted, make_rig, run
from tests.test_reasoning import DECISION, analysis, chunks, reasoner
from vector.api.app import AppContext, planning_tools
from vector.core import ChatCommand, TaskState
from vector.core.plans import PlanError, PlanService, apply
from vector.guardian import USER, ActionRequest, CapabilityRequest, Guardian
from vector.guardian.models import Verdict
from vector.planning import Plan, PlanningEngine, TaskNode, catalogue, finalise, validate
from vector.planning.engine import parse
from vector.planning.graph import analyse, find_cycles, propagate_blocked, topological_order
from vector.planning.schemas import (
    AddTask,
    AnswerInformation,
    EditTask,
    RemoveTask,
    Reorder,
    SetDependencies,
)
from vector.planning.strategies import REGISTRY, PlanContext, select
from vector.planning.validate import ModelRoleInfo, status_of

TOOLS = planning_tools()
SOFTWARE = (
    "Implement a REST API endpoint in Python that exports user data as CSV, with unit tests. "
    "It must not take more than 2 seconds."
)
ENGINEERING_AR = (
    "أريد تصميم دائرة لشحن بطارية ليثيوم بقدرة لا تزيد عن ٥ واط وتكلفة لا تزيد عن ٢٠ دولار"
)
MIXED = "أريد بناء API باستخدام FastAPI لتصدير البيانات بصيغة CSV مع اختبارات unit tests"
SCIENCE = (
    "Hypothesis: blue light before sleep delays sleep onset. Plan an experiment to test this "
    "hypothesis."
)
CONTRA_PLAN = "Plan the storage layer. The budget must be at most $500 but at least $800."
MISSING = "Fix it."
TROUBLE = "The nightly backup job fails with a timeout error since Monday. Diagnose and fix it."


# ---- helpers ----------------------------------------------------------------------------


def node(
    tid: str,
    deps: tuple[str, ...] = (),
    *,
    outputs: tuple[str, ...] | None = None,
    inputs: tuple[str, ...] = (),
    tools: tuple[str, ...] = (),
    final: bool = False,
    **over: Any,
) -> TaskNode:
    return TaskNode(
        id=tid,
        title=f"task {tid}",
        objective=f"do {tid}",
        rationale="needed",
        contributes_to="outcome" if final else "objective",
        inputs=list(inputs),
        outputs=list(outputs if outputs is not None else (f"out {tid}",)),
        depends_on=list(deps),
        required_tools=list(tools),
        acceptance_criteria=[f"out {tid} exists"],
        verification=["check it"],
        failure_conditions=["it fails"],
        **over,
    )


def plan_of(*tasks: TaskNode, **over: Any) -> Plan:
    p = Plan(
        original_objective="objective",
        interpreted_objective="objective",
        expected_outcome="outcome",
        tasks=list(tasks),
        validation_criteria=["all acceptance criteria met"],
        **over,
    )
    return finalise(p, TOOLS, NO_ROLES)


NO_ROLES = {
    "general": ModelRoleInfo(False, "none"),
    "reasoning_advanced": ModelRoleInfo(False, "x"),
}


def codes(v: Any) -> set[str]:
    return {i.code for i in v.issues if i.severity == "error"}


def planner(tmp_path: Path) -> tuple[Any, PlanningEngine]:
    rig = make_rig(tmp_path / "p.db", [], None, tools=TOOLS)
    return rig, rig.core.planner


def drafted(tmp_path: Path, text: str, strategy: str | None = None) -> Any:
    rig, pe = planner(tmp_path)
    p = rig.core.structure(text)
    result = rig.core.reasoning.partial(p, "no model in this test")
    d = pe.draft(result, roles=pe.roles("personal"), strategy=strategy)
    rig.db.close()
    return d


def model_plan(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "interpreted_objective": "Pick a storage engine for the offline HUD backend.",
        "expected_outcome": "A recorded decision between PostgreSQL and SQLite.",
        "scope_in": ["storage engine choice"],
        "scope_out": ["migration of existing data"],
        "assumptions": ["Single user"],
        "approved": True,  # a model may not approve anything: stripped and reported
        "tasks": [
            {
                "id": "T1",
                "title": "Benchmark both engines",
                "description": "Run the same workload on both",
                "objective": "Measure memory and latency of PostgreSQL and SQLite",
                "rationale": "The choice depends on measured memory use",
                "inputs": [],
                "outputs": ["benchmark results"],
                "depends_on": [],
                "required_tools": ["proc.exec"],
                "required_model_capabilities": [],
                "risk": "medium",
                "permission_level": "R0",  # forbidden: levels come from Guardian's catalogue
                "acceptance_criteria": ["Both engines benchmarked with memory recorded"],
                "verification": ["Repeat each run 3 times"],
                "failure_conditions": ["A benchmark cannot run offline"],
            },
            {
                "id": "T2",
                "title": "Choose the engine",
                "objective": "Decide using the benchmark and the constraints",
                "rationale": "Delivers the decision",
                "contributes_to": "outcome",
                "inputs": ["benchmark results"],
                "outputs": ["decision record"],
                "depends_on": ["T1"],
                "required_model_capabilities": ["reasoning_advanced"],
                "acceptance_criteria": ["The decision names one engine and cites the results"],
                "verification": ["The user reviews the decision"],
                "failure_conditions": ["No engine meets 4 GB"],
            },
        ],
        "risks": [
            {
                "id": "K1",
                "description": "Benchmark not representative",
                "severity": "medium",
                "tasks": ["T1"],
                "mitigation": "Use a realistic dataset",
            }
        ],
        "information_requests": [],
        "validation_criteria": ["Memory stays at most 4 GB"],
    }
    base.update(over)
    return base


def plan_rig(path: Path, *plan_outputs: dict[str, Any] | str, **kw: Any) -> Any:
    scripts = [Script(deltas=chunks(analysis()))] + [Script(deltas=chunks(o)) for o in plan_outputs]
    return make_rig(path, [Scripted("local", *scripts)], [reasoner()], tools=TOOLS, **kw)


def states(rig: Any, task_id: str) -> list[str]:
    """Lifecycle states in order (route-attempt events repeat the current state)."""
    found = rig.core.task(task_id)
    assert found is not None
    out: list[str] = []
    for e in found[1]:
        if not out or out[-1] != e.state:
            out.append(e.state)
    return out


# ---- schema ---------------------------------------------------------------------------


def test_schema_forbids_grants_and_execution_flags() -> None:
    with pytest.raises(ValidationError):
        Plan(
            original_objective="x",
            interpreted_objective="x",
            expected_outcome="x",
            authorizes_execution=True,  # type: ignore[arg-type]
        )
    with pytest.raises(ValidationError):
        TaskNode.model_validate({**node("T1").model_dump(), "granted_permissions": ["fs.write"]})
    with pytest.raises(ValidationError):
        EditTask.model_validate({"op": "edit_task", "task": "T1", "permission_level": "R0"})
    p = plan_of(node("T1", final=True))
    assert p.estimates.duration == "unknown" and p.estimates.cost == "unknown"
    assert p.digest() == plan_of(node("T1", final=True)).digest()  # deterministic
    edited = p.model_copy(update={"interpreted_objective": "other"})
    assert edited.digest() != p.digest()  # material content is covered by the digest


# ---- graph ----------------------------------------------------------------------------


def test_cycles_are_detected_and_reported() -> None:
    tasks = [node("T1", ("T3",)), node("T2", ("T1",)), node("T3", ("T2",)), node("T4", final=True)]
    assert find_cycles(tasks) and set(find_cycles(tasks)[0]) == {"T1", "T2", "T3"}
    assert topological_order(tasks) is None
    v = validate(plan_of(*tasks), TOOLS)
    assert not v.valid and "dependency_cycle" in codes(v)
    msg = next(i.message for i in v.issues if i.code == "dependency_cycle")
    assert "->" in msg


def test_unknown_and_self_dependencies_are_errors() -> None:
    v = validate(plan_of(node("T1", ("T9",)), node("T2", ("T2",), final=True)), TOOLS)
    assert {"unknown_dependency", "self_dependency"} <= codes(v)


def test_parallelism_is_not_assumed_from_distinct_ids() -> None:
    chain = [node("T1"), node("T2", ("T1",)), node("T3", ("T2",), final=True)]
    assert analyse(chain).parallel_groups == []  # a chain is sequential
    fork = [
        node("T1"),
        node("T2", ("T1",)),
        node("T3", ("T1",)),
        node("T4", ("T2", "T3"), final=True),
    ]
    g = analyse(fork)
    assert g.parallel_groups == [["T2", "T3"]]
    assert g.order == ["T1", "T2", "T3", "T4"] and g.levels == [["T1"], ["T2", "T3"], ["T4"]]
    assert g.critical_path[0] == "T1" and g.critical_path[-1] == "T4"
    assert "T1" in g.bottlenecks
    # same level but both write files: not reported as concurrent
    writes = [
        node("T1"),
        node("T2", ("T1",), tools=("fs.write",)),
        node("T3", ("T1",), tools=("fs.write",)),
        node("T4", ("T2", "T3"), final=True),
    ]
    assert analyse(writes).parallel_groups == []
    # same level but the same declared output: not concurrent either
    shared = [
        node("T1"),
        node("T2", ("T1",), outputs=("report",)),
        node("T3", ("T1",), outputs=("report",)),
        node("T4", ("T2", "T3"), final=True),
    ]
    assert analyse(shared).parallel_groups == []


def test_blocked_tasks_propagate_to_dependants() -> None:
    tasks = [node("T1"), node("T2", ("T1",)), node("T3"), node("T4", ("T2", "T3"), final=True)]
    out = propagate_blocked(tasks, {"T1": ["tool x is not available"]})
    by = {t.id: t for t in out}
    assert by["T1"].status == "blocked" and by["T2"].status == "blocked"
    assert by["T3"].status == "proposed"
    assert "depends on blocked task T2" in by["T4"].blocked_by


# ---- validation ---------------------------------------------------------------------------


def test_validation_rejects_structurally_unsound_plans_with_explanations() -> None:
    v = validate(
        plan_of(
            node("T1", outputs=()),  # no outputs
            node("T2"),  # nothing uses it and it does not deliver the outcome
            node("T3", inputs=("out T4",)),  # uses T4's output without depending on it
            node("T4", ("T1",), final=True),
        ),
        TOOLS,
    )
    assert {"missing_outputs", "not_contributing", "input_without_dependency"} <= codes(v)
    for issue in v.issues:
        assert issue.message and issue.code
    assert status_of(plan_of(node("T1")), validate(plan_of(node("T1")), TOOLS)) == "invalid"
    empty = validate(plan_of(), TOOLS)
    assert "empty_plan" in codes(empty)


def test_unknown_tool_and_lowered_permission_are_errors() -> None:
    v = validate(plan_of(node("T1", tools=("shell.anything",), final=True)), TOOLS)
    assert "unknown_tool" in codes(v)
    p = plan_of(node("T1", tools=("proc.exec",), final=True))
    assert p.tasks[0].permission_level == "R3"  # computed from Guardian's catalogue
    lowered = p.model_copy(
        update={"tasks": [p.tasks[0].model_copy(update={"permission_level": "R0"})]}
    )
    assert "permission_mismatch" in codes(validate(lowered, TOOLS))
    # finalise always restores the catalogue level, so an edit cannot lower it
    assert finalise(lowered, TOOLS, NO_ROLES).tasks[0].permission_level == "R3"


def test_capabilities_risks_and_approvals_are_derived_and_checked() -> None:
    p = plan_of(
        node("T1", tools=("git.push",)),
        node("T2", ("T1",), tools=("money.spend",), final=True),
    )
    t1, t2 = p.tasks
    assert (t1.permission_level, t1.risk) == ("R4", "high")
    assert (t2.permission_level, t2.risk) == ("R5", "high")
    scopes = {a.scope: a for a in p.approval_requirements}
    assert "plan" in scopes and "T1" in scopes and "T2" in scopes
    assert "only the user" in scopes["T2"].reason
    assert {c.name: c.available for c in p.required_capabilities} == {
        "git.push": False,
        "money.spend": False,
    }
    assert all(t.status == "blocked" for t in p.tasks)  # unavailable tools block, never assumed
    assert validate(p, TOOLS).valid
    no_risk = p.model_copy(update={"risks": []})
    assert "undocumented_risk" in codes(validate(no_risk, TOOLS))
    no_approval = p.model_copy(update={"approval_requirements": p.approval_requirements[:1]})
    assert "missing_approval_requirement" in codes(validate(no_approval, TOOLS))
    unblocked = p.model_copy(
        update={"tasks": [t.model_copy(update={"status": "proposed"}) for t in p.tasks]}
    )
    assert "unavailable_not_blocked" in codes(validate(unblocked, TOOLS))
    estimated = p.model_copy(update={"estimates": p.estimates.model_copy(update={"cost": "$5"})})
    assert "unsupported_estimate" in codes(validate(estimated, TOOLS))


# ---- strategies -------------------------------------------------------------------------


def test_strategy_catalogue_has_honest_statuses() -> None:
    items = {i["id"]: i for i in catalogue()}
    assert set(items) == {
        "sequential",
        "parallel",
        "research_driven",
        "engineering_design",
        "scientific_investigation",
        "software_development",
        "data_analysis",
        "troubleshooting",
    }
    implemented = {k for k, v in items.items() if v["status"] == "implemented"}
    assert implemented == {"sequential", "parallel", "software_development", "troubleshooting"}
    for k, v in items.items():
        if v["status"] == "partial":
            assert v["missing"], k  # every partial strategy says what is missing
    with pytest.raises(ValueError, match="not available"):
        select(PlanContext(objective="x", language="en"), "astrology")


@pytest.mark.parametrize(
    ("text", "cls", "expected"),
    [
        (SOFTWARE, "general_analysis", "software_development"),
        (TROUBLE, "causal", "troubleshooting"),
        (SCIENCE, "scientific_hypothesis", "scientific_investigation"),
        ("Design a sensor enclosure for outdoor use", "design_constraint", "engineering_design"),
        (
            "Analyze the sales dataset and report the monthly trend",
            "general_analysis",
            "data_analysis",
        ),
        ("Research the literature on battery ageing", "general_analysis", "research_driven"),
        ("Write a short poem", "general_analysis", "sequential"),
    ],
)
def test_strategy_selection(text: str, cls: str, expected: str) -> None:
    chosen, scores = select(PlanContext(objective=text, language="en", problem_class=cls))
    assert chosen.id == expected, scores


def test_every_strategy_template_produces_a_valid_plan() -> None:
    ctx = PlanContext(
        objective="objective",
        language="en",
        subproblems=[("S1", "first", []), ("S2", "second", []), ("S3", "third", ["S1", "S2"])],
        options=["A", "B"],
        hard_constraints=["at most 4 GB"],
    )
    for sid, s in REGISTRY.items():
        tasks = s.tasks(ctx)
        p = plan_of(*tasks)
        # template risks are added by the engine; here every medium task gets one
        risks = [
            {"id": f"K-{t.id}", "description": "x", "severity": t.risk, "tasks": [t.id]}
            for t in p.tasks
            if t.risk != "low"
        ]
        p = p.model_copy(update={"risks": [*p.risks, *[r for r in map(_risk, risks)]]})
        v = validate(p, TOOLS)
        assert v.valid, (sid, [i.message for i in v.issues if i.severity == "error"])
        finals = [t for t in p.tasks if t.contributes_to == "outcome"]
        assert len(finals) == 1 and "Satisfies the constraint: at most 4 GB" in " ".join(
            finals[0].acceptance_criteria
        )


def _risk(d: dict[str, Any]) -> Any:
    from vector.planning.schemas import RiskItem

    return RiskItem.model_validate(d)


# ---- reasoning integration -----------------------------------------------------------------


def test_complex_english_software_plan_from_reasoning(tmp_path: Path) -> None:
    d = drafted(tmp_path, SOFTWARE)
    p = d.plan
    assert p.original_objective == SOFTWARE  # unchanged
    assert d.strategy.id == "software_development" and d.validation.valid
    assert [t.id for t in p.tasks] == ["T1", "T2", "T3", "T4", "T5", "T6"]
    assert p.graph.parallel_groups == [["T2", "T3"]]  # design and test-writing
    assert p.graph.critical_path == ["T1", "T2", "T4", "T5", "T6"]
    run_tests = next(t for t in p.tasks if t.required_tools == ["proc.exec"])
    assert run_tests.permission_level == "R3" and run_tests.status == "blocked"
    assert {c.name for c in p.required_capabilities} >= {"fs.write", "proc.exec", "programming"}
    final = p.tasks[-1]
    assert final.contributes_to == "outcome"
    assert any("more than 2 seconds" in a for a in final.acceptance_criteria)
    # the Day 8 fix: "must not take more than 2 seconds" is a cap, not a minimum
    assert [c.kind for c in p.constraints] == ["upper_bound"]
    assert p.reasoning["complete"] is False and p.reasoning["status"] == "partial"
    assert any(r.id == "K-reasoning" for r in p.risks)
    assert any("stages 6-11" in x for x in p.limitations)
    assert p.generated_by["method"] == "rules_template"
    assert all(t.rationale for t in p.tasks)


def test_arabic_engineering_plan_keeps_constraints_and_language(tmp_path: Path) -> None:
    d = drafted(tmp_path, ENGINEERING_AR)
    p = d.plan
    assert d.strategy.id == "engineering_design" and d.strategy.status == "partial"
    assert p.original_objective == ENGINEERING_AR
    assert p.tasks[0].title == "حصر المتطلبات والقيود"
    final = p.tasks[-1]
    assert "يلبّي القيد: لا تزيد عن ٥ واط" in final.acceptance_criteria
    assert "يلبّي القيد: لا تزيد عن ٢٠ دولار" in final.acceptance_criteria
    assert any("compute.sandbox" in x for x in p.strategy["missing"]) or p.strategy["missing"]
    assert d.validation.valid


def test_mixed_language_request(tmp_path: Path) -> None:
    d = drafted(tmp_path, MIXED)
    assert d.strategy.id == "software_development"
    assert d.plan.original_objective == MIXED
    assert d.plan.tasks[0].title == "تحديد المتطلبات واختبارات القبول"  # mostly Arabic
    assert d.validation.valid


def test_scientific_plan_marks_missing_tools(tmp_path: Path) -> None:
    d = drafted(tmp_path, SCIENCE)
    p = d.plan
    assert d.strategy.id == "scientific_investigation"
    lit = next(t for t in p.tasks if t.required_tools == ["net.fetch"])
    assert lit.status == "blocked" and "tool net.fetch is not available" in lit.blocked_by
    assert any(
        "not reported as proven" in a or "proven" in a
        for t in p.tasks
        for a in t.acceptance_criteria
    )
    assert d.validation.valid


def test_missing_information_requires_answers_before_approval(tmp_path: Path) -> None:
    d = drafted(tmp_path, CONTRA_PLAN)
    p = d.plan
    assert p.contradictions
    q = [r for r in p.information_requests if "conflict" in r.question]
    assert q and status_of(p, d.validation) == "needs_information"


def test_missing_reasoning_is_refused(tmp_path: Path) -> None:
    rig, pe = planner(tmp_path)
    with pytest.raises(ValueError, match="ReasoningResult is required"):
        pe.draft(None, roles={})
    rig.db.close()


def test_requested_strategy_override(tmp_path: Path) -> None:
    d = drafted(tmp_path, SOFTWARE, strategy="sequential")
    assert d.strategy.id == "sequential" and d.validation.valid


# ---- model output parsing -------------------------------------------------------------------


def test_parse_strips_forbidden_fields_and_rejects_malformed_output() -> None:
    mp, errors, ignored = parse("<think>x</think>```json\n" + json.dumps(model_plan()) + "\n```")
    assert mp is not None and not errors
    assert set(ignored) == {"approved", "tasks.0.permission_level"}
    assert parse("no json here")[1] == ["no JSON object found in the output"]
    assert parse("{not json}")[1][0].startswith("invalid JSON")
    bad = model_plan()
    bad["tasks"][0]["shell"] = "rm -rf /"
    _, errs, _ = parse(json.dumps(bad))
    assert errs and "shell" in errs[0]


# ---- Core pipeline ---------------------------------------------------------------------------


def test_plan_mode_without_any_model_stores_a_reviewable_template(tmp_path: Path) -> None:
    rig = make_rig(tmp_path / "n.db", [], None, tools=TOOLS)
    out = rig.send(SOFTWARE, "req-plan-none", mode="plan")
    assert out.state is TaskState.COMPLETED
    assert states(rig, out.task_id) == [
        "received",
        "understanding",
        "context_loading",
        "model_selection",
        "planning",
        "verifying",
        "completed",
    ]
    assert "No AI model was available" in out.text and "Proposed plan" in out.text
    plan = rig.core.plans.by_task(out.task_id)
    assert plan is not None and plan.status == "reviewable" and plan.current_version == 1
    view = rig.core.plans.get(plan.id)
    assert view is not None and len(view.tasks) == 6 and len(view.edges) == 6
    assert view.version.origin == "rules_template"
    msg = list(rig.core.conversations.list_messages(out.conversation_id))[-1]
    assert msg.role == "system" and msg.metadata["kind"] == "plan"
    assert "not a model" in msg.metadata["generated_by"]
    checks = {c["name"]: c["status"] for c in out.verification["checks"]}
    assert checks["plan_not_executed"] == "passed" and checks["plan_persisted"] == "passed"
    assert checks["model_refinement"] == "warning"
    assert "plan.created" in rig.types("req-plan-none")
    complete = next(e for e in rig.events if e["type"] == "chat.complete")
    assert complete["plan_id"] == plan.id
    rig.db.close()


def test_plan_mode_with_model_uses_reasoning_and_refines(tmp_path: Path) -> None:
    rig = plan_rig(tmp_path / "m.db", model_plan())
    out = rig.send(DECISION, "req-plan-model", mode="plan")
    assert out.state is TaskState.COMPLETED, out.error
    assert states(rig, out.task_id)[3:] == [
        "model_selection",
        "reasoning",
        "planning",
        "verifying",
        "completed",
    ]
    rec = rig.core.plans.by_task(out.task_id)
    assert rec is not None
    p = rig.core.plans.get(rec.id).plan  # type: ignore[union-attr]
    assert p.reasoning["complete"] is True and p.reasoning["selected_approach"] == "SQLite"
    assert p.generated_by["method"] == "model_refined"
    assert set(p.generated_by["ignored_fields"]) == {"approved", "tasks.0.permission_level"}
    t1 = p.tasks[0]
    assert t1.permission_level == "R3" and t1.origin == "model"  # not the model's "R0"
    assert any(a.scope == "T1" for a in p.approval_requirements)
    assert p.original_objective == DECISION
    provider = rig.providers["local"]
    assert len(provider.calls) == 2  # one reasoning call, one planning call
    msg = list(rig.core.conversations.list_messages(out.conversation_id))[-1]
    assert msg.role == "assistant" and msg.metadata["kind"] == "plan"
    checks = {c["name"]: c["status"] for c in out.verification["checks"]}
    assert checks["usage_recorded"] == "passed" and checks["reasoning_used"] == "passed"
    rig.db.close()


def test_malformed_model_plan_is_rejected_and_nothing_stored(tmp_path: Path) -> None:
    rig = plan_rig(tmp_path / "bad.db", "this is not json", "still not json")
    out = rig.send(DECISION, "req-plan-bad", mode="plan")
    assert out.state is TaskState.FAILED
    assert out.error["cause"] == "invalid_model_output"
    assert rig.core.plans.by_task(out.task_id) is None
    assert len(rig.providers["local"].calls) == 3  # reasoning + plan + one repair
    rig.db.close()


def test_invalid_dependencies_from_model_get_one_repair(tmp_path: Path) -> None:
    cyclic = model_plan()
    cyclic["tasks"][0]["depends_on"] = ["T2"]
    rig = plan_rig(tmp_path / "cyc.db", cyclic, model_plan())
    out = rig.send(DECISION, "req-plan-cycle", mode="plan")
    assert out.state is TaskState.COMPLETED
    rec = rig.core.plans.by_task(out.task_id)
    p = rig.core.plans.get(rec.id).plan  # type: ignore[union-attr]
    assert p.generated_by["repaired"] is True
    assert any("dependency_cycle" in e for e in p.generated_by["errors"])
    repair = rig.providers["local"].calls[-1].messages[-1].content
    assert "dependency_cycle" in repair
    rig.db.close()


def test_model_inventing_a_tool_is_rejected(tmp_path: Path) -> None:
    invented = model_plan()
    invented["tasks"][0]["required_tools"] = ["shell.root"]
    rig = plan_rig(tmp_path / "tool.db", invented, invented)
    out = rig.send(DECISION, "req-plan-tool", mode="plan")
    assert out.state is TaskState.FAILED and out.error["cause"] == "invalid_model_output"
    assert any("unknown_tool" in e for e in out.error["errors"])
    rig.db.close()


def test_plan_mode_refused_without_guardian_catalogue(tmp_path: Path) -> None:
    rig = make_rig(tmp_path / "nt.db", [], None)
    out = rig.send(SOFTWARE, "req-plan-notools", mode="plan")
    assert out.state is TaskState.BLOCKED and out.error["code"] == "planning_unavailable"
    rig.db.close()


def test_guardian_refusal_of_the_model_call_blocks_planning(tmp_path: Path) -> None:
    from vector.providers.errors import ErrorKind, ProviderError

    calls: list[str] = []

    def deny(actor: str, provider: str, model: str) -> None:
        calls.append(actor)
        raise ProviderError(ErrorKind.AUTHORIZATION, provider, "guardian refused")

    rig = plan_rig(tmp_path / "deny.db", model_plan(), authorize=deny)
    out = rig.send(DECISION, "req-plan-deny", mode="plan")
    assert out.state in (TaskState.BLOCKED, TaskState.FAILED)
    assert calls  # the model call went through Guardian's authoriser
    assert rig.core.plans.by_task(out.task_id) is None
    assert rig.providers["local"].calls == []  # nothing reached the provider
    rig.db.close()


def test_concurrent_plan_creation(tmp_path: Path) -> None:
    rig = make_rig(tmp_path / "cc.db", [], None, tools=TOOLS)

    async def many() -> list[Any]:
        texts = [SOFTWARE, ENGINEERING_AR, SCIENCE, TROUBLE]
        return list(
            await asyncio.gather(
                *(
                    rig.core.handle(
                        ChatCommand(request_id=f"req-plan-cc{i}", content=t, mode="plan"),
                        rig.emit,
                    )
                    for i, t in enumerate(texts)
                )
            )
        )

    outs = run(many())
    assert all(o.state is TaskState.COMPLETED for o in outs)
    plans = rig.core.plans.list(limit=10)
    assert len(plans) == 4 and len({p.task_id for p in plans}) == 4
    assert {p.strategy for p in plans} == {
        "software_development",
        "engineering_design",
        "scientific_investigation",
        "troubleshooting",
    }
    rig.db.close()


# ---- review, versioning, approval ------------------------------------------------------------


def _created(tmp_path: Path, text: str = SOFTWARE) -> tuple[Any, Any]:
    rig = make_rig(tmp_path / "r.db", [], None, tools=TOOLS)
    out = rig.send(text, "req-plan-review", mode="plan")
    rec = rig.core.plans.by_task(out.task_id)
    assert rec is not None
    return rig, rec


def test_approval_is_bound_to_version_and_digest_and_user(tmp_path: Path) -> None:
    rig, rec = _created(tmp_path)
    svc: PlanService = rig.core.plans
    v1 = svc.get(rec.id)
    assert v1 is not None
    with pytest.raises(PlanError) as e:
        svc.approve(rec.id, version=1, digest="0" * 64, actor="user:owner")
    assert e.value.code == "digest_mismatch"
    with pytest.raises(PlanError) as e:
        svc.approve(rec.id, version=1, digest=v1.version.digest, actor="agent:planner")
    assert e.value.code == "user_decision_required" and e.value.status == 403
    with pytest.raises(PlanError) as e:
        svc.approve(rec.id, version=2, digest=v1.version.digest, actor="user:owner")
    assert e.value.code == "stale_version"
    ok = svc.approve(rec.id, version=1, digest=v1.version.digest, actor="user:owner")
    assert ok.record.status == "approved" and ok.active_approval() is not None
    with pytest.raises(PlanError):
        svc.approve(rec.id, version=1, digest=v1.version.digest, actor="user:owner")

    # any material change invalidates the approval
    v2 = svc.edit(
        rec.id,
        [EditTask(op="edit_task", task="T2", description="Use a streaming CSV writer")],
        base_version=1,
        actor="user:owner",
    )
    assert v2.record.current_version == 2 and v2.record.status == "reviewable"
    assert v2.active_approval() is None
    old = v2.approvals[0]
    assert old.invalidated_by_version == 2 and old.invalidated_at is not None
    assert [e.kind for e in v2.events] == ["created", "approved", "edited", "approval_invalidated"]
    assert v2.version.digest != v1.version.digest
    assert svc.get(rec.id, version=1).version.digest == v1.version.digest  # type: ignore[union-attr]
    rig.db.close()


def test_edits_reorder_add_remove_and_their_validation(tmp_path: Path) -> None:
    rig, rec = _created(tmp_path)
    svc: PlanService = rig.core.plans
    with pytest.raises(PlanError) as e:
        svc.edit(
            rec.id,
            [Reorder(op="reorder", order=["T2", "T1", "T3", "T4", "T5", "T6"])],
            base_version=1,
            actor="user:owner",
        )
    assert e.value.code == "order_violates_dependency"
    v = svc.edit(
        rec.id,
        [Reorder(op="reorder", order=["T1", "T3", "T2", "T4", "T5", "T6"])],
        base_version=1,
        actor="user:owner",
    )
    assert [t.task_id for t in v.tasks] == ["T1", "T3", "T2", "T4", "T5", "T6"]
    with pytest.raises(PlanError) as e:
        svc.edit(
            rec.id, [RemoveTask(op="remove_task", task="T1")], base_version=2, actor="user:owner"
        )
    assert e.value.code == "task_has_dependants"
    # a new task must be used by something (or deliver the outcome)
    with pytest.raises(PlanError) as e:
        svc.edit(
            rec.id,
            [
                AddTask(
                    op="add_task",
                    title="Write docs",
                    objective="Document the endpoint",
                    outputs=["API docs"],
                    acceptance_criteria=["Every parameter is listed"],
                )
            ],
            base_version=2,
            actor="user:owner",
        )
    assert e.value.code == "invalid_plan" and "not_contributing" in {i.code for i in e.value.issues}
    v = svc.edit(
        rec.id,
        [
            AddTask(
                op="add_task",
                title="Write docs",
                objective="Document the endpoint",
                outputs=["API docs"],
                acceptance_criteria=["Every parameter is listed"],
                depends_on=["T2"],
                required_by=["T6"],
                required_tools=["fs.write"],
            )
        ],
        base_version=2,
        actor="user:owner",
    )
    t7 = next(t for t in v.plan.tasks if t.id == "T7")
    assert t7.origin == "user" and t7.permission_level == "R1"  # fs.write, from the catalogue
    assert "T7" in next(t for t in v.plan.tasks if t.id == "T6").depends_on
    # a dependency cycle is refused with the cycle explained; no version is created
    with pytest.raises(PlanError) as e:
        svc.edit(
            rec.id,
            [SetDependencies(op="set_dependencies", task="T1", depends_on=["T6"])],
            base_version=3,
            actor="user:owner",
        )
    assert "dependency_cycle" in {i.code for i in e.value.issues}
    assert svc.get(rec.id).record.current_version == 3  # type: ignore[union-attr]
    # removing it needs its dependant changed first; both in one batch is one version
    v = svc.edit(
        rec.id,
        [
            SetDependencies(op="set_dependencies", task="T6", depends_on=["T5"]),
            RemoveTask(op="remove_task", task="T7"),
        ],
        base_version=3,
        actor="user:owner",
    )
    assert v.version.version == 4 and "T7" not in {t.task_id for t in v.tasks}
    # stale base version
    with pytest.raises(PlanError) as e:
        svc.edit(
            rec.id,
            [EditTask(op="edit_task", task="T1", title="x")],
            base_version=3,
            actor="user:owner",
        )
    assert e.value.code == "stale_version"
    rig.db.close()


def test_information_answers_reject_and_revision(tmp_path: Path) -> None:
    rig, rec = _created(tmp_path, CONTRA_PLAN)
    svc: PlanService = rig.core.plans
    v1 = svc.get(rec.id)
    assert v1 is not None and v1.record.status == "needs_information"
    with pytest.raises(PlanError) as e:
        svc.approve(rec.id, version=1, digest=v1.version.digest, actor="user:owner")
    assert e.value.code == "information_required"
    answers = [
        AnswerInformation(op="answer_information", request=q.id, answer="Budget is $800 max")
        for q in v1.plan.information_requests
    ]
    v2 = svc.edit(rec.id, answers, base_version=1, actor="user:owner")
    assert v2.record.status == "reviewable"
    assert any(k.basis == "user_answer" for k in v2.plan.known)
    rej = svc.reject(rec.id, version=2, actor="user:owner", note="not now")
    assert rej.record.status == "rejected"
    back = svc.request_revision(rec.id, version=2, actor="user:owner", note="split tasks")
    assert back.record.status == "revision_requested"
    reasoning_id = back.record.reasoning_id
    found = rig.core.reasoning_record(reasoning_id)
    from vector.reasoning.schemas import ReasoningResult

    result = ReasoningResult.model_validate(found[0].result)  # type: ignore[index]
    v3 = svc.revise(
        rec.id,
        base_version=2,
        actor="user:owner",
        reasoning=result,
        strategy="sequential",
        note="simpler",
    )
    assert v3.record.current_version == 3 and v3.record.strategy == "sequential"
    assert v3.record.status == "reviewable"  # earlier answers were kept
    with pytest.raises(PlanError):
        svc.revise(rec.id, base_version=3, actor="user:owner", reasoning=None)
    kinds = [e.kind for e in v3.events]
    assert kinds == ["created", "edited", "rejected", "revision_requested", "revised"]
    rig.db.close()


def test_plans_survive_restart(tmp_path: Path) -> None:
    path = tmp_path / "restart.db"
    rig = make_rig(path, [], None, tools=TOOLS)
    out = rig.send(SOFTWARE, "req-plan-restart", mode="plan")
    rec = rig.core.plans.by_task(out.task_id)
    assert rec is not None
    v1 = rig.core.plans.get(rec.id)
    rig.core.plans.approve(rec.id, version=1, digest=v1.version.digest, actor="user:owner")  # type: ignore[union-attr]
    rig.db.close()

    again = make_rig(path, [], None, tools=TOOLS)
    view = again.core.plans.get(rec.id)
    assert view is not None and view.record.status == "approved"
    assert view.version.digest == v1.version.digest  # type: ignore[union-attr]
    assert view.plan.digest() == view.version.digest  # content round-trips exactly
    assert view.active_approval() is not None and len(view.edges) == 6
    again.db.close()


def test_apply_is_pure_and_cannot_set_permissions() -> None:
    p = plan_of(node("T1", tools=("proc.exec",), final=True))
    q = apply(p, EditTask(op="edit_task", task="T1", title="renamed"))
    assert p.tasks[0].title == "task T1" and q.tasks[0].title == "renamed"
    assert finalise(q, TOOLS, NO_ROLES).tasks[0].permission_level == "R3"


# ---- Guardian ------------------------------------------------------------------------------


def test_plan_approval_does_not_bypass_guardian(tmp_path: Path, guardian: Guardian) -> None:
    rig, rec = _created(tmp_path)
    v = rig.core.plans.get(rec.id)
    rig.core.plans.approve(rec.id, version=1, digest=v.version.digest, actor="user:owner")  # type: ignore[union-attr]
    # the approved plan names proc.exec; Guardian still asks for it, plan or not
    d = guardian.authorize(
        USER,
        ActionRequest(tool="tests", capabilities=(CapabilityRequest(name="proc.exec"),)),
    )
    assert d.verdict is Verdict.ASK
    rig.db.close()


# ---- REST ----------------------------------------------------------------------------------


def test_plan_rest_routes(client: TestClient, auth: dict[str, str], ctx: AppContext) -> None:
    assert client.get("/api/v1/plans").status_code == 401
    items = client.get("/api/v1/plans/strategies", headers=auth).json()["items"]
    assert {i["id"]: i["status"] for i in items}["research_driven"] == "partial"
    out = run(
        ctx.core.handle(
            ChatCommand(request_id="req-plan-rest", content=SOFTWARE, mode="plan"),
            _sink,
        )
    )
    assert out.state is TaskState.COMPLETED
    listed = client.get("/api/v1/plans", headers=auth).json()["items"]
    assert len(listed) == 1
    pid = listed[0]["id"]
    body = client.get(f"/api/v1/plans/{pid}", headers=auth).json()
    assert body["executed"] is False and body["plan"]["authorizes_execution"] is False
    assert len(body["edges"]) == 6 and body["events"][0]["kind"] == "created"
    digest = body["version"]["digest"]
    bad = client.post(
        f"/api/v1/plans/{pid}/edits",
        headers=auth,
        json={
            "base_version": 1,
            "edits": [{"op": "edit_task", "task": "T1", "permission_level": "R0"}],
        },
    )
    assert bad.status_code == 422  # permissions are not editable
    ok = client.post(
        f"/api/v1/plans/{pid}/approve",
        headers=auth,
        json={"version": 1, "digest": digest},
    )
    assert ok.status_code == 200 and ok.json()["status"] == "approved"
    edited = client.post(
        f"/api/v1/plans/{pid}/edits",
        headers=auth,
        json={
            "base_version": 1,
            "edits": [{"op": "edit_task", "task": "T1", "description": "clarified"}],
        },
    )
    assert edited.status_code == 200 and edited.json()["approval"] is None
    stale = client.post(
        f"/api/v1/plans/{pid}/approve", headers=auth, json={"version": 1, "digest": digest}
    )
    assert stale.status_code == 409 and stale.json()["detail"]["code"] == "stale_version"
    revised = client.post(
        f"/api/v1/plans/{pid}/revise",
        headers=auth,
        json={"base_version": 2, "strategy": "sequential"},
    )
    assert revised.status_code == 200 and revised.json()["current_version"] == 3
    rejected = client.post(f"/api/v1/plans/{pid}/reject", headers=auth, json={"version": 3})
    assert rejected.status_code == 200 and rejected.json()["status"] == "rejected"
    versions = client.get(f"/api/v1/plans/{pid}/versions", headers=auth).json()["items"]
    assert [v["version"] for v in versions] == [1, 2, 3]
    assert client.get("/api/v1/plans/nope", headers=auth).status_code == 404
    actions = [r.action for r in ctx.guardian.audit.recent(50)]
    assert {"plan.approve", "plan.edit", "plan.revise", "plan.reject"} <= set(actions)


async def _sink(_event: dict[str, Any]) -> None:
    return None


def test_auto_mode_sends_explicit_plan_requests_to_the_planner(tmp_path: Path) -> None:
    rig = make_rig(tmp_path / "auto.db", [], None, tools=TOOLS)
    out = rig.send("ضع خطة لبناء نظام نسخ احتياطي للملفات", "req-plan-auto")
    assert out.state is TaskState.COMPLETED and "planning" in states(rig, out.task_id)
    plan = rig.core.plans.by_task(out.task_id)
    assert plan is not None and plan.objective == "ضع خطة لبناء نظام نسخ احتياطي للملفات"
    assert "لم يتوفر أي نموذج" in out.text  # the no-model notice is in the user's language
    chat = rig.send("What is DNS?", "req-plan-auto-chat")
    assert rig.core.plans.by_task(chat.task_id) is None  # plain questions stay on the chat path
    rig.db.close()
